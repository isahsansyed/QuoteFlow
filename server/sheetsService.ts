import crypto from 'crypto';
import fs from 'fs';
import {
  demoBookings,
  demoClients,
  demoQuotes,
  demoServices,
  getLastSheetsSyncedAt,
  persistStore,
  setLastSheetsSyncedAt,
  syncIdHighWaterMarks,
  type BookingRecord,
  type ClientRecord,
  type IntegrationState,
  type QuoteRecord,
  type RateCardService,
} from './store.ts';
import { normalizeToIso, toDateInputValue } from '../src/utils/date.ts';

export interface ServiceAccountCreds {
  client_email: string;
  private_key: string;
  token_uri?: string;
}

export interface SheetsWriteResult {
  ok: boolean;
  synced: boolean;
  skipped?: boolean;
  action?: 'appended' | 'updated';
  tab?: string;
  error?: string;
}

export interface SheetsSyncResult {
  ok: boolean;
  status: IntegrationState['status'];
  from_cache: boolean;
  fallback?: 'store_json';
  last_synced_at: string | null;
  counts: {
    services: number;
    clients: number;
    quotes: number;
    bookings: number;
  };
  tabs_synced: string[];
  latency_ms?: number;
  error?: string;
  message: string;
}

const SHEETS_SCOPE = 'https://www.googleapis.com/auth/spreadsheets';
const DEFAULT_TOKEN_URI = 'https://oauth2.googleapis.com/token';
const DEFAULT_CACHE_TTL_MS = 90_000;
const REQUEST_TIMEOUT_MS = 15_000;

const CANONICAL_HEADERS = {
  services: [
    'service_id',
    'service_name',
    'category',
    'unit',
    'base_rate_usd',
    'min_units',
    'tax_rate_pct',
    'default_duration_hrs',
    'active',
  ],
  clients: [
    'client_id',
    'full_name',
    'company',
    'email',
    'phone',
    'timezone',
    'preferred_currency',
    'status',
    'notes',
    'created_at',
  ],
  quotes: [
    'quote_id',
    'created_at',
    'client_id',
    'service_id',
    'units',
    'discount_pct',
    'market_adj_usd',
    'subtotal_usd',
    'tax_usd',
    'total_usd',
    'status',
    'valid_until',
    'doc_url',
    'notes',
    'market_notes',
    'sent_at',
    'approved_at',
    'execution_mode',
  ],
  bookings: [
    'booking_id',
    'quote_id',
    'client_id',
    'calendar_event_id',
    'start_iso',
    'end_iso',
    'timezone',
    'meeting_type',
    'status',
    'deposit_paid',
    'notes',
    'created_at',
    'execution_mode',
  ],
} as const;

const TAB_ALIASES: Record<keyof typeof CANONICAL_HEADERS, string[]> = {
  services: ['Rate_Card', 'Rate Card', 'RateCard', 'Services', 'Service_Pricing', 'Service Pricing'],
  clients: ['Clients', 'Client', 'Leads_CRM', 'Leads CRM', 'Leads'],
  quotes: ['Quotes', 'Quote'],
  bookings: ['Bookings', 'Booking'],
};

const cachedTokensByScope = new Map<string, { accessToken: string; expiresAt: number; email: string }>();
let cachedTabTitles: { titles: string[]; fetchedAt: number; spreadsheetId: string } | null = null;
let lastSyncFetchedAtMs = 0;
let inFlightSync: Promise<SheetsSyncResult> | null = null;

let lastSheetsCheck: {
  status: IntegrationState['status'];
  checkedAt: string | null;
  latencyMs?: number;
  error?: string;
} = {
  status: 'Checking…',
  checkedAt: null,
};

let lastTabHeaders: Record<string, string[]> = {};

function getCacheTtlMs(): number {
  const envVal = Number(process.env.SHEETS_CACHE_TTL_MS);
  if (Number.isFinite(envVal) && envVal >= 5_000 && envVal <= 600_000) {
    return Math.round(envVal);
  }
  return DEFAULT_CACHE_TTL_MS;
}

export function getSpreadsheetId(): string {
  return (process.env.GOOGLE_SPREADSHEET_ID || '').trim();
}

export function getMaskedSpreadsheetId(): string {
  const id = getSpreadsheetId();
  if (!id) return 'Not configured';
  if (id.length <= 8) return '••••';
  return `••••${id.slice(-6)}`;
}

function parseServiceAccountJson(raw: string): ServiceAccountCreds {
  const trimmed = raw.trim();
  let jsonText = trimmed;
  if (!trimmed.startsWith('{')) {
    try {
      jsonText = Buffer.from(trimmed, 'base64').toString('utf8');
    } catch {
      throw new Error('GOOGLE_SERVICE_ACCOUNT_JSON is neither valid JSON nor base64-encoded JSON.');
    }
  }
  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(jsonText) as Record<string, unknown>;
  } catch {
    throw new Error('GOOGLE_SERVICE_ACCOUNT_JSON contains invalid JSON.');
  }
  const client_email = typeof parsed.client_email === 'string' ? parsed.client_email.trim() : '';
  const private_key_raw = typeof parsed.private_key === 'string' ? parsed.private_key : '';
  const private_key = private_key_raw.replace(/\\n/g, '\n').trim();
  const token_uri = typeof parsed.token_uri === 'string' ? parsed.token_uri.trim() : DEFAULT_TOKEN_URI;

  if (!client_email || !private_key) {
    throw new Error('Service account credentials are missing client_email or private_key.');
  }
  return { client_email, private_key, token_uri };
}

export function hasServiceAccountEnv(): boolean {
  return Boolean(
    process.env.GOOGLE_SERVICE_ACCOUNT_JSON?.trim() ||
      process.env.GOOGLE_SERVICE_ACCOUNT_FILE?.trim()
  );
}

export function isSheetsIntegrationConfigured(): boolean {
  return Boolean(getSpreadsheetId() && hasServiceAccountEnv());
}

export function loadServiceAccountCreds(): ServiceAccountCreds {
  const inlineJson = (process.env.GOOGLE_SERVICE_ACCOUNT_JSON || '').trim();
  if (inlineJson) {
    return parseServiceAccountJson(inlineJson);
  }
  const filePath = (process.env.GOOGLE_SERVICE_ACCOUNT_FILE || '').trim();
  if (filePath) {
    if (!fs.existsSync(filePath)) {
      throw new Error('GOOGLE_SERVICE_ACCOUNT_FILE path does not exist on the server.');
    }
    const content = fs.readFileSync(filePath, 'utf8');
    return parseServiceAccountJson(content);
  }
  throw new Error(
    'Google Service Account credentials not configured. Set GOOGLE_SERVICE_ACCOUNT_JSON (or GOOGLE_SERVICE_ACCOUNT_FILE).'
  );
}

function base64UrlEncode(input: string | Buffer): string {
  return Buffer.from(input)
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');
}

async function fetchWithTimeout(url: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      throw new Error(`Google Sheets API request timed out after ${REQUEST_TIMEOUT_MS / 1000}s.`);
    }
    throw new Error('Network error reaching Google Sheets API.');
  } finally {
    clearTimeout(timer);
  }
}

export async function getGoogleAccessToken(scope: string): Promise<string> {
  const creds = loadServiceAccountCreds();
  const nowSec = Math.floor(Date.now() / 1000);
  const cached = cachedTokensByScope.get(scope);
  if (cached && cached.email === creds.client_email && cached.expiresAt > nowSec + 60) {
    return cached.accessToken;
  }

  const header = base64UrlEncode(JSON.stringify({ alg: 'RS256', typ: 'JWT' }));
  const claim = base64UrlEncode(
    JSON.stringify({
      iss: creds.client_email,
      scope,
      aud: creds.token_uri || DEFAULT_TOKEN_URI,
      iat: nowSec,
      exp: nowSec + 3600,
    })
  );
  const signingInput = `${header}.${claim}`;
  const signer = crypto.createSign('RSA-SHA256');
  signer.update(signingInput);
  signer.end();
  const signature = base64UrlEncode(signer.sign(creds.private_key));
  const assertion = `${signingInput}.${signature}`;

  const tokenRes = await fetchWithTimeout(creds.token_uri || DEFAULT_TOKEN_URI, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'urn:ietf:params:oauth:grant-type:jwt-bearer',
      assertion,
    }).toString(),
  });

  const text = await tokenRes.text();
  if (!tokenRes.ok) {
    throw new Error(`Google OAuth token exchange failed (HTTP ${tokenRes.status}). Verify service account key.`);
  }
  const data = JSON.parse(text) as { access_token?: string; expires_in?: number };
  if (!data.access_token) {
    throw new Error('Google OAuth token endpoint did not return an access_token.');
  }

  cachedTokensByScope.set(scope, {
    accessToken: data.access_token,
    expiresAt: nowSec + (Number(data.expires_in) || 3600),
    email: creds.client_email,
  });
  return data.access_token;
}

async function getAccessToken(): Promise<string> {
  return getGoogleAccessToken(SHEETS_SCOPE);
}

function escapeA1SheetName(name: string): string {
  return `'${name.replace(/'/g, "''")}'`;
}

function colIndexToLetter(index: number): string {
  let n = index + 1;
  let result = '';
  while (n > 0) {
    const rem = (n - 1) % 26;
    result = String.fromCharCode(65 + rem) + result;
    n = Math.floor((n - 1) / 26);
  }
  return result || 'A';
}

function normalizeHeader(raw: string): string {
  return raw
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_')
    .replace(/[^a-z0-9_]/g, '');
}

function parseNumber(val: unknown, fallback = 0): number {
  if (typeof val === 'number' && Number.isFinite(val)) return val;
  const cleaned = String(val ?? '').replace(/[$,\s%]/g, '');
  if (!cleaned) return fallback;
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : fallback;
}

function parseBool(val: unknown, fallback = false): boolean {
  if (typeof val === 'boolean') return val;
  const s = String(val ?? '').trim().toLowerCase();
  if (!s) return fallback;
  if (['true', 'yes', '1', 'active', 'y', 'paid'].includes(s)) return true;
  if (['false', 'no', '0', 'inactive', 'n', 'unpaid'].includes(s)) return false;
  return fallback;
}

function extractGoogleApiError(status: number, rawBody: string): string {
  try {
    const parsed = JSON.parse(rawBody) as { error?: { message?: string } };
    const msg = parsed.error?.message;
    if (msg) {
      if (status === 403) {
        return `Google Sheets permission denied (403): ${msg}. Share the spreadsheet with the service account email.`;
      }
      if (status === 404) {
        return `Spreadsheet not found (404): verify GOOGLE_SPREADSHEET_ID.`;
      }
      if (status === 429) {
        return `Google Sheets API rate limit exceeded (429): ${msg}`;
      }
      return `Google Sheets API error (${status}): ${msg}`;
    }
  } catch {
    // ignore JSON parse failure
  }
  return `Google Sheets API returned HTTP ${status}.`;
}

async function getSheetTitles(spreadsheetId: string, token: string, force = false): Promise<string[]> {
  if (
    !force &&
    cachedTabTitles &&
    cachedTabTitles.spreadsheetId === spreadsheetId &&
    Date.now() - cachedTabTitles.fetchedAt < 5 * 60_000
  ) {
    return cachedTabTitles.titles;
  }

  const url = `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(
    spreadsheetId
  )}?fields=sheets.properties.title`;
  const res = await fetchWithTimeout(url, {
    headers: { Authorization: `Bearer ${token}` },
  });
  const body = await res.text();
  if (!res.ok) {
    throw new Error(extractGoogleApiError(res.status, body));
  }
  const parsed = JSON.parse(body) as {
    sheets?: Array<{ properties?: { title?: string } }>;
  };
  const titles = (parsed.sheets || [])
    .map((s) => s.properties?.title || '')
    .filter(Boolean);
  cachedTabTitles = { titles, fetchedAt: Date.now(), spreadsheetId };
  return titles;
}

function findMatchingTabTitle(
  titles: string[],
  kind: keyof typeof CANONICAL_HEADERS
): string | null {
  const aliases = TAB_ALIASES[kind].map((a) => normalizeHeader(a));
  for (const title of titles) {
    if (aliases.includes(normalizeHeader(title))) {
      return title;
    }
  }
  return null;
}

function rowsToObjects(rows: string[][]): Array<Record<string, string>> {
  if (!rows || rows.length === 0) return [];
  const headers = rows[0].map((h) => normalizeHeader(String(h || '')));
  if (headers.every((h) => !h)) return [];
  const out: Array<Record<string, string>> = [];
  for (let i = 1; i < rows.length; i++) {
    const row = rows[i];
    if (!row || row.every((cell) => !String(cell ?? '').trim())) continue;
    const obj: Record<string, string> = {};
    for (let c = 0; c < headers.length; c++) {
      if (headers[c]) {
        obj[headers[c]] = String(row[c] ?? '').trim();
      }
    }
    out.push(obj);
  }
  return out;
}

function pick(obj: Record<string, string>, ...keys: string[]): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === 'string' && v.trim()) return v.trim();
  }
  return '';
}

function parseServicesRows(rows: string[][]): RateCardService[] | null {
  if (!rows || rows.length === 0) return null;
  const objects = rowsToObjects(rows);
  const parsed: RateCardService[] = [];
  for (const obj of objects) {
    const name = pick(obj, 'service_name', 'name', 'service', 'package', 'tier', 'item');
    const id =
      pick(obj, 'service_id', 'id', 'sku', 'code') ||
      (name ? `SRV-${String(parsed.length + 1).padStart(2, '0')}` : '');
    if (!id || !name) continue;
    const rawActive = obj.active ?? obj.status ?? 'true';
    parsed.push({
      service_id: id,
      service_name: name,
      category: pick(obj, 'category', 'type', 'group') || 'General',
      unit: pick(obj, 'unit', 'billing_unit', 'pricing_model') || 'project',
      base_rate_usd: parseNumber(
        pick(
          obj,
          'base_rate_usd',
          'base_rate',
          'rate_usd',
          'rate',
          'price_usd',
          'price',
          'starting_price',
          'starting_price_usd',
          'min_price',
          'standard_price'
        ),
        0
      ),
      min_units: Math.max(1, parseNumber(pick(obj, 'min_units', 'minimum_units', 'min_qty'), 1)),
      tax_rate_pct: parseNumber(pick(obj, 'tax_rate_pct', 'tax_rate', 'tax_pct', 'tax'), 0),
      default_duration_hrs: parseNumber(
        pick(obj, 'default_duration_hrs', 'duration_hrs', 'hours', 'estimated_hours'),
        1
      ),
      active: parseBool(rawActive, true),
    });
  }
  return parsed;
}

function parseClientsRows(rows: string[][]): ClientRecord[] | null {
  if (!rows || rows.length === 0) return null;
  const objects = rowsToObjects(rows);
  const parsed: ClientRecord[] = [];
  for (const obj of objects) {
    const rawId = pick(obj, 'client_id', 'lead_id', 'id');
    const fullName = pick(obj, 'full_name', 'name', 'client_name', 'lead_name', 'contact_name', 'contact');
    const email = pick(obj, 'email', 'client_email', 'lead_email', 'contact_email');
    if (!rawId && !fullName && !email) continue;
    const rawStatus = pick(obj, 'status', 'stage', 'lead_status').toLowerCase();
    parsed.push({
      client_id: rawId || `CLI-${String(parsed.length + 1).padStart(3, '0')}`,
      full_name: fullName || email || rawId,
      company: pick(obj, 'company', 'business_name', 'organization', 'company_name'),
      email,
      phone: pick(obj, 'phone', 'phone_number', 'whatsapp'),
      timezone: pick(obj, 'timezone', 'tz') || 'UTC',
      preferred_currency: pick(obj, 'preferred_currency', 'currency') || 'USD',
      status: rawStatus.includes('active') || rawStatus.includes('won') || rawStatus.includes('closed') ? 'Active' : rawStatus ? 'Lead' : 'Active',
      notes: pick(obj, 'notes', 'summary', 'project_notes', 'service_interest', 'requirements'),
      created_at:
        normalizeToIso(pick(obj, 'created_at', 'created', 'date', 'timestamp')) ||
        new Date().toISOString(),
    });
  }
  return parsed;
}

function parseQuotesRows(rows: string[][]): QuoteRecord[] | null {
  if (!rows || rows.length === 0) return null;
  const objects = rowsToObjects(rows);
  const parsed: QuoteRecord[] = [];
  for (const obj of objects) {
    const id = pick(obj, 'quote_id', 'id');
    if (!id) continue;
    const rawStatus = pick(obj, 'status').toLowerCase();
    const status: QuoteRecord['status'] =
      rawStatus === 'approved' ? 'Approved' : rawStatus === 'sent' ? 'Sent' : 'Draft';
    const rawMode = pick(obj, 'execution_mode', 'mode').toLowerCase();
    parsed.push({
      quote_id: id,
      created_at:
        normalizeToIso(pick(obj, 'created_at', 'created')) || new Date().toISOString(),
      client_id: pick(obj, 'client_id'),
      service_id: pick(obj, 'service_id'),
      units: Math.max(0.01, parseNumber(pick(obj, 'units', 'quantity'), 1)),
      discount_pct: parseNumber(pick(obj, 'discount_pct', 'discount'), 0),
      market_adj_usd: parseNumber(pick(obj, 'market_adj_usd', 'market_adjustment_usd', 'adjustment'), 0),
      subtotal_usd: parseNumber(pick(obj, 'subtotal_usd', 'subtotal'), 0),
      tax_usd: parseNumber(pick(obj, 'tax_usd', 'tax'), 0),
      total_usd: parseNumber(pick(obj, 'total_usd', 'total'), 0),
      status,
      valid_until: toDateInputValue(pick(obj, 'valid_until', 'expires_at', 'expiry_date')),
      doc_url: pick(obj, 'doc_url', 'proposal_url'),
      notes: pick(obj, 'notes'),
      market_notes: pick(obj, 'market_notes') || undefined,
      sent_at: normalizeToIso(pick(obj, 'sent_at')) || undefined,
      approved_at: normalizeToIso(pick(obj, 'approved_at')) || undefined,
      execution_mode: rawMode === 'n8n_live' ? 'n8n_live' : 'demo',
    });
  }
  return parsed;
}

function parseBookingsRows(rows: string[][]): BookingRecord[] | null {
  if (!rows || rows.length === 0) return null;
  const objects = rowsToObjects(rows);
  const parsed: BookingRecord[] = [];
  for (const obj of objects) {
    const id = pick(obj, 'booking_id', 'id');
    if (!id) continue;
    const rawStatus = pick(obj, 'status').toLowerCase();
    const status: BookingRecord['status'] =
      rawStatus === 'cancelled' || rawStatus === 'canceled'
        ? 'Cancelled'
        : rawStatus === 'pending'
          ? 'Pending'
          : 'Confirmed';
    const rawMode = pick(obj, 'execution_mode', 'mode').toLowerCase();
    parsed.push({
      booking_id: id,
      quote_id: pick(obj, 'quote_id'),
      client_id: pick(obj, 'client_id'),
      calendar_event_id: pick(obj, 'calendar_event_id', 'event_id'),
      start_iso: normalizeToIso(pick(obj, 'start_iso', 'start_time', 'start')),
      end_iso: normalizeToIso(pick(obj, 'end_iso', 'end_time', 'end')),
      timezone: pick(obj, 'timezone', 'tz') || 'UTC',
      meeting_type: pick(obj, 'meeting_type', 'type') || 'Client Meeting',
      status,
      deposit_paid: parseBool(obj.deposit_paid ?? 'false', false),
      notes: pick(obj, 'notes'),
      created_at:
        normalizeToIso(pick(obj, 'created_at', 'created')) || new Date().toISOString(),
      execution_mode: rawMode === 'n8n_live' ? 'n8n_live' : 'demo',
    });
  }
  return parsed;
}

function currentCounts() {
  return {
    services: demoServices.length,
    clients: demoClients.length,
    quotes: demoQuotes.length,
    bookings: demoBookings.length,
  };
}

export async function syncFromGoogleSheets(options: { force?: boolean } = {}): Promise<SheetsSyncResult> {
  const force = Boolean(options.force);
  const spreadsheetId = getSpreadsheetId();

  if (!isSheetsIntegrationConfigured()) {
    const msg = 'Google Sheets is not configured. Set GOOGLE_SPREADSHEET_ID and GOOGLE_SERVICE_ACCOUNT_JSON (or GOOGLE_SERVICE_ACCOUNT_FILE).';
    lastSheetsCheck = {
      status: 'Not configured',
      checkedAt: new Date().toISOString(),
    };
    return {
      ok: false,
      status: 'Not configured',
      from_cache: false,
      last_synced_at: getLastSheetsSyncedAt(),
      counts: currentCounts(),
      tabs_synced: [],
      error: msg,
      message: msg,
    };
  }

  const ttlMs = getCacheTtlMs();
  if (!force && lastSyncFetchedAtMs > 0 && Date.now() - lastSyncFetchedAtMs < ttlMs) {
    return {
      ok: true,
      status: 'Connected',
      from_cache: true,
      last_synced_at: getLastSheetsSyncedAt(),
      counts: currentCounts(),
      tabs_synced: [],
      message: 'Serving cached Google Sheets data.',
    };
  }

  if (inFlightSync) {
    return inFlightSync;
  }

  inFlightSync = (async (): Promise<SheetsSyncResult> => {
    const start = Date.now();
    try {
      const token = await getAccessToken();
      const titles = await getSheetTitles(spreadsheetId, token, force);

      const matched: Array<{ kind: keyof typeof CANONICAL_HEADERS; title: string }> = [];
      (Object.keys(TAB_ALIASES) as Array<keyof typeof CANONICAL_HEADERS>).forEach((kind) => {
        const title = findMatchingTabTitle(titles, kind);
        if (title) matched.push({ kind, title });
      });

      if (matched.length === 0) {
        const errMsg = `No expected tabs found in spreadsheet (expected Rate_Card, Clients, Quotes, or Bookings). Found: ${titles.join(', ') || 'none'}.`;
        lastSheetsCheck = {
          status: 'Connection error',
          checkedAt: new Date().toISOString(),
          latencyMs: Date.now() - start,
          error: errMsg,
        };
        return {
          ok: false,
          status: 'Connection error',
          from_cache: true,
          fallback: 'store_json',
          last_synced_at: getLastSheetsSyncedAt(),
          counts: currentCounts(),
          tabs_synced: [],
          latency_ms: Date.now() - start,
          error: errMsg,
          message: errMsg,
        };
      }

      const params = new URLSearchParams();
      for (const m of matched) {
        params.append('ranges', `${escapeA1SheetName(m.title)}!A1:Z2000`);
      }
      params.set('valueRenderOption', 'UNFORMATTED_VALUE');

      const batchUrl = `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(
        spreadsheetId
      )}/values:batchGet?${params.toString()}`;
      const batchRes = await fetchWithTimeout(batchUrl, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const batchBody = await batchRes.text();
      if (!batchRes.ok) {
        throw new Error(extractGoogleApiError(batchRes.status, batchBody));
      }

      const batchData = JSON.parse(batchBody) as {
        valueRanges?: Array<{ values?: unknown[][] }>;
      };
      const valueRanges = batchData.valueRanges || [];
      const tabsSynced: string[] = [];

      matched.forEach((entry, idx) => {
        const rawRows = (valueRanges[idx]?.values || []).map((row) =>
          Array.isArray(row) ? row.map((c) => String(c ?? '')) : []
        );
        if (rawRows.length === 0) {
          // Optional empty tab: keep existing data safely without crashing
          return;
        }
        lastTabHeaders[entry.title] = rawRows[0].map((h) => String(h ?? '').trim()).filter(Boolean);
        if (entry.kind === 'services') {
          const next = parseServicesRows(rawRows);
          if (next && (next.length > 0 || rawRows.length === 1)) {
            if (next.length > 0) demoServices.splice(0, demoServices.length, ...next);
            tabsSynced.push(entry.title);
          }
        } else if (entry.kind === 'clients') {
          const next = parseClientsRows(rawRows);
          if (next && (next.length > 0 || rawRows.length === 1)) {
            demoClients.splice(0, demoClients.length, ...next);
            tabsSynced.push(entry.title);
          }
        } else if (entry.kind === 'quotes') {
          const next = parseQuotesRows(rawRows);
          if (next && (next.length > 0 || rawRows.length === 1)) {
            demoQuotes.splice(0, demoQuotes.length, ...next);
            tabsSynced.push(entry.title);
          }
        } else if (entry.kind === 'bookings') {
          const next = parseBookingsRows(rawRows);
          if (next && (next.length > 0 || rawRows.length === 1)) {
            demoBookings.splice(0, demoBookings.length, ...next);
            tabsSynced.push(entry.title);
          }
        }
      });

      syncIdHighWaterMarks();
      const syncedAt = new Date().toISOString();
      const latencyMs = Date.now() - start;
      lastSyncFetchedAtMs = Date.now();
      setLastSheetsSyncedAt(syncedAt);
      persistStore();

      lastSheetsCheck = {
        status: 'Connected',
        checkedAt: syncedAt,
        latencyMs,
      };

      return {
        ok: true,
        status: 'Connected',
        from_cache: false,
        last_synced_at: syncedAt,
        counts: currentCounts(),
        tabs_synced: tabsSynced,
        latency_ms: latencyMs,
        message: `Synced ${tabsSynced.length} tab(s) from Google Sheets (${tabsSynced.join(', ') || 'none had rows'}).`,
      };
    } catch (err) {
      const latencyMs = Date.now() - start;
      const errorMsg = err instanceof Error ? err.message : 'Unable to sync with Google Sheets.';
      lastSheetsCheck = {
        status: 'Connection error',
        checkedAt: new Date().toISOString(),
        latencyMs,
        error: errorMsg,
      };
      return {
        ok: false,
        status: 'Connection error',
        from_cache: true,
        fallback: 'store_json',
        last_synced_at: getLastSheetsSyncedAt(),
        counts: currentCounts(),
        tabs_synced: [],
        latency_ms: latencyMs,
        error: errorMsg,
        message: `Google Sheets sync failed (${errorMsg}). Serving cached/local data.`,
      };
    } finally {
      inFlightSync = null;
    }
  })();

  return inFlightSync;
}

/**
 * Lightweight guard called on read routes. Never hits Sheets if within TTL or unconfigured.
 */
export async function ensureFreshSheetsCache(): Promise<void> {
  if (!isSheetsIntegrationConfigured()) return;
  if (lastSyncFetchedAtMs > 0 && Date.now() - lastSyncFetchedAtMs < getCacheTtlMs()) return;
  await syncFromGoogleSheets({ force: false });
}

async function upsertRowById(
  kind: Exclude<keyof typeof CANONICAL_HEADERS, 'services'>,
  idHeader: string,
  idValue: string,
  record: Record<string, string | number | boolean | undefined>,
  mode: 'upsert' | 'append' = 'upsert'
): Promise<SheetsWriteResult> {
  if (!isSheetsIntegrationConfigured()) {
    return { ok: true, synced: false, skipped: true };
  }

  const spreadsheetId = getSpreadsheetId();
  try {
    const token = await getAccessToken();
    const titles = await getSheetTitles(spreadsheetId, token, false);
    const tabTitle = findMatchingTabTitle(titles, kind);
    if (!tabTitle) {
      return {
        ok: false,
        synced: false,
        error: `Tab for "${kind}" not found in spreadsheet (expected one of: ${TAB_ALIASES[kind].join(', ')}).`,
      };
    }

    const escapedTab = escapeA1SheetName(tabTitle);
    const readUrl = `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(
      spreadsheetId
    )}/values/${encodeURIComponent(`${escapedTab}!A1:Z2000`)}`;
    const readRes = await fetchWithTimeout(readUrl, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const readBody = await readRes.text();
    if (!readRes.ok) {
      throw new Error(extractGoogleApiError(readRes.status, readBody));
    }
    const readData = JSON.parse(readBody) as { values?: string[][] };
    const existingRows = readData.values || [];

    let headers: string[];
    let rowIndexToUpdate = -1;
    let nextAppendRow = existingRows.length + 1;

    if (existingRows.length === 0 || existingRows[0].every((h) => !String(h || '').trim())) {
      headers = [...CANONICAL_HEADERS[kind]];
      const headerRange = `${escapedTab}!A1:${colIndexToLetter(headers.length - 1)}1`;
      const headerRes = await fetchWithTimeout(
        `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(
          spreadsheetId
        )}/values/${encodeURIComponent(headerRange)}?valueInputOption=RAW`,
        {
          method: 'PUT',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ values: [headers] }),
        }
      );
      if (!headerRes.ok) {
        throw new Error(extractGoogleApiError(headerRes.status, await headerRes.text()));
      }
      nextAppendRow = 2;
      lastTabHeaders[tabTitle] = headers;
    } else {
      headers = existingRows[0].map((h) => normalizeHeader(String(h || '')));
      lastTabHeaders[tabTitle] = existingRows[0].map((h) => String(h ?? '').trim()).filter(Boolean);
      if (mode === 'upsert') {
        const idCandidates = [normalizeHeader(idHeader), 'lead_id', 'id'];
        const idColIdx = headers.findIndex((h) => idCandidates.includes(h));
        const targetIdCol = idColIdx >= 0 ? idColIdx : 0;
        for (let i = 1; i < existingRows.length; i++) {
          if (String(existingRows[i]?.[targetIdCol] ?? '').trim().toLowerCase() === idValue.toLowerCase()) {
            rowIndexToUpdate = i + 1; // 1-indexed sheet row
            break;
          }
        }
      }
      // Trim trailing completely blank rows if Google returned any
      let lastNonEmpty = existingRows.length;
      while (
        lastNonEmpty > 1 &&
        (!existingRows[lastNonEmpty - 1] ||
          existingRows[lastNonEmpty - 1].every((cell) => !String(cell ?? '').trim()))
      ) {
        lastNonEmpty--;
      }
      nextAppendRow = lastNonEmpty + 1;
    }

    const rowValues: Array<string | number | boolean> = headers.map((h) => {
      const val = record[h];
      if (val === undefined || val === null) return '';
      if (typeof val === 'boolean' || typeof val === 'number') return val;
      return String(val);
    });

    const targetRow = rowIndexToUpdate > 0 ? rowIndexToUpdate : nextAppendRow;
    const targetRange = `${escapedTab}!A${targetRow}:${colIndexToLetter(
      headers.length - 1
    )}${targetRow}`;
    const writeRes = await fetchWithTimeout(
      `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(
        spreadsheetId
      )}/values/${encodeURIComponent(targetRange)}?valueInputOption=RAW`,
      {
        method: 'PUT',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ values: [rowValues] }),
      }
    );
    if (!writeRes.ok) {
      throw new Error(extractGoogleApiError(writeRes.status, await writeRes.text()));
    }

    const syncedAt = new Date().toISOString();
    lastSyncFetchedAtMs = Date.now();
    setLastSheetsSyncedAt(syncedAt);
    persistStore();
    lastSheetsCheck = { status: 'Connected', checkedAt: syncedAt };

    return {
      ok: true,
      synced: true,
      action: rowIndexToUpdate > 0 ? 'updated' : 'appended',
      tab: tabTitle,
    };
  } catch (err) {
    const errorMsg = err instanceof Error ? err.message : 'Google Sheets write-back failed.';
    lastSheetsCheck = {
      status: 'Connection error',
      checkedAt: new Date().toISOString(),
      error: errorMsg,
    };
    return { ok: false, synced: false, error: errorMsg };
  }
}

export async function upsertClientRow(
  client: ClientRecord,
  mode: 'upsert' | 'append' = 'upsert'
): Promise<SheetsWriteResult> {
  return upsertRowById('clients', 'client_id', client.client_id, { ...client }, mode);
}

export async function upsertQuoteRow(
  quote: QuoteRecord,
  mode: 'upsert' | 'append' = 'upsert'
): Promise<SheetsWriteResult> {
  return upsertRowById('quotes', 'quote_id', quote.quote_id, { ...quote }, mode);
}

export async function upsertBookingRow(
  booking: BookingRecord,
  mode: 'upsert' | 'append' = 'upsert'
): Promise<SheetsWriteResult> {
  return upsertRowById('bookings', 'booking_id', booking.booking_id, { ...booking }, mode);
}

export function getSheetsStatus() {
  const configured = isSheetsIntegrationConfigured();
  const status: IntegrationState['status'] = !configured
    ? 'Not configured'
    : lastSheetsCheck.status;

  return {
    configured,
    status,
    spreadsheet_id_masked: getMaskedSpreadsheetId(),
    last_synced_at: getLastSheetsSyncedAt(),
    // Only a successful check earns a "Last checked" time.
    last_checked_at:
      status === 'Connected'
        ? lastSheetsCheck.checkedAt || getLastSheetsSyncedAt()
        : null,
    latency_ms: lastSheetsCheck.latencyMs,
    last_error: status === 'Connection error' ? lastSheetsCheck.error : undefined,
    cache_ttl_ms: getCacheTtlMs(),
    tab_headers: lastTabHeaders,
    credential_source: process.env.GOOGLE_SERVICE_ACCOUNT_JSON?.trim()
      ? 'GOOGLE_SERVICE_ACCOUNT_JSON'
      : process.env.GOOGLE_SERVICE_ACCOUNT_FILE?.trim()
        ? 'GOOGLE_SERVICE_ACCOUNT_FILE'
        : 'none',
  };
}

export async function testGoogleSheetsConnection(): Promise<{
  status: IntegrationState['status'];
  checked_at: string;
  latency_ms?: number;
  last_synced_at: string | null;
  message: string;
}> {
  const res = await syncFromGoogleSheets({ force: true });
  return {
    status: res.status,
    checked_at: new Date().toISOString(),
    latency_ms: res.latency_ms,
    last_synced_at: res.last_synced_at,
    message: res.message,
  };
}
