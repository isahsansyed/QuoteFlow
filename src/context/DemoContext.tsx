import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../services/api';
import { useToast } from './ToastContext';
import { useAuth } from './AuthContext';
import { calculateQuotePreview } from '../utils/calculator';
import {
  formatDate,
  formatDateTime,
  formatMonthYear,
  getTimestamp,
  isDateExpired,
  parseDate,
} from '../utils/date';
import {
  deduplicateAndSortActivity,
  generateBookingId,
  generateClientId,
  generateQuoteId,
  generateServiceId,
  syncHighWaterMarks,
} from '../utils/ids';
import {
  SimulationModal,
  type SimulationPayload,
} from '../components/common/SimulationModal';
import type {
  ActivityEvent,
  AuditEntry,
  BookingRecord,
  ClientRecord,
  DashboardSummary,
  MonthlyPerformancePoint,
  PortalSettings,
  QuoteRecord,
  RateCardService,
} from '../types';

import {
  createBundledDemoSeed,
  type BaseBookingStored,
  type BaseQuoteStored,
  type StoredDemoState,
} from '../data/demoSeed';

const DEMO_STORAGE_KEY = 'quoteflow_demo_state_v1';
const SEED_FETCH_TIMEOUT_MS = 3500;

export interface HealthPayload {
  ok: boolean;
  data_mode: 'live' | 'demo';
  request_mode?: 'live' | 'demo';
  demo_mode_enforced?: boolean;
  live_mode_available?: boolean;
  admin_key_enforced?: boolean;
  sheets_configured?: boolean;
  sheets_status?: string;
  last_sheets_synced_at?: string | null;
}

export interface NewServiceInput {
  service_name: string;
  category: string;
  unit: string;
  base_rate_usd: number;
  min_units: number;
  tax_rate_pct: number;
  default_duration_hrs: number;
  active: boolean;
}

export interface NewClientInput {
  full_name: string;
  company: string;
  email: string;
  phone: string;
  timezone: string;
  preferred_currency: string;
  status: 'Active' | 'Lead';
  notes: string;
}

export interface NewQuoteInput {
  client_id?: string;
  new_client?: NewClientInput;
  service_id: string;
  units: number;
  discount_pct: number;
  market_adj_usd: number;
  valid_until: string;
  notes: string;
  market_notes?: string;
}

export interface NewBookingInput {
  client_id?: string;
  client_email: string;
  quote_id: string;
  start_iso: string;
  end_iso: string;
  timezone: string;
  meeting_type: string;
  deposit_paid?: boolean;
  notes?: string;
}

function readStoredDemo(): StoredDemoState | null {
  try {
    const raw = sessionStorage.getItem(DEMO_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredDemoState;
    if (
      parsed &&
      parsed.version === 1 &&
      Array.isArray(parsed.services) &&
      Array.isArray(parsed.clients) &&
      Array.isArray(parsed.quotes) &&
      Array.isArray(parsed.bookings) &&
      parsed.settings
    ) {
      const idHighWater = syncHighWaterMarks(parsed.idHighWater, {
        services: parsed.services.map((s) => s.service_id),
        clients: parsed.clients.map((c) => c.client_id),
        quotes: parsed.quotes.map((q) => q.quote_id),
        bookings: parsed.bookings.map((b) => b.booking_id),
      });
      return {
        ...parsed,
        // Step 4 label rename for sessions stored before it (ID unchanged).
        services: parsed.services.map((svc) =>
          svc.service_name === 'AI Automation Workflow (n8n/MCP)'
            ? { ...svc, service_name: 'AI Automation Workflow (n8n)' }
            : svc
        ),
        auditLogs: Array.isArray(parsed.auditLogs) ? parsed.auditLogs : [],
        idHighWater,
      };
    }
    return null;
  } catch {
    return null;
  }
}

function writeStoredDemo(state: StoredDemoState): void {
  try {
    sessionStorage.setItem(DEMO_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore storage quota errors in restricted browsing modes
  }
}

function stripQuoteToBase(q: QuoteRecord | BaseQuoteStored): BaseQuoteStored {
  return {
    quote_id: q.quote_id,
    created_at: q.created_at,
    client_id: q.client_id,
    service_id: q.service_id,
    units: q.units,
    discount_pct: q.discount_pct,
    market_adj_usd: q.market_adj_usd,
    subtotal_usd: q.subtotal_usd,
    tax_usd: q.tax_usd,
    total_usd: q.total_usd,
    status: q.status,
    valid_until: q.valid_until,
    doc_url: q.doc_url,
    notes: q.notes,
    market_notes: q.market_notes,
    sent_at: q.sent_at,
    approved_at: q.approved_at,
    execution_mode: q.execution_mode,
  };
}

function stripBookingToBase(b: BookingRecord | BaseBookingStored): BaseBookingStored {
  return {
    booking_id: b.booking_id,
    quote_id: b.quote_id,
    client_id: b.client_id,
    calendar_event_id: b.calendar_event_id,
    start_iso: b.start_iso,
    end_iso: b.end_iso,
    timezone: b.timezone,
    meeting_type: b.meeting_type,
    status: b.status,
    deposit_paid: b.deposit_paid,
    notes: b.notes,
    created_at: b.created_at,
    execution_mode: b.execution_mode,
  };
}

function formatMonthKey(iso: string): string {
  return formatMonthYear(iso, '—');
}

function fmtUsd(amount: number): string {
  const safe = Number.isFinite(amount) ? amount : 0;
  return `$${safe.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function buildDemoProposalEmailBody(
  quote: QuoteRecord,
  linkedBooking?: BookingRecord | null,
  customMessage?: string
): string {
  const firstName = (quote.client_name || 'Client').trim().split(/\s+/)[0] || 'Client';
  const baseAmount =
    quote.base_rate_usd > 0 ? quote.base_rate_usd * quote.units : quote.subtotal_usd;
  const discountAmount =
    quote.discount_pct > 0 ? baseAmount * (quote.discount_pct / 100) : 0;

  const lines: string[] = [
    `Dear ${firstName},`,
    '',
    `Thank you for your interest in our services. Below is the itemized quote proposal for your ${quote.service_name} project:`,
    '',
    `Service\t\t\tUnits\tAmount (USD)`,
    `--------------------------------------------------------------`,
    `${quote.service_name}\t${quote.units}\t${fmtUsd(baseAmount)}`,
  ];

  if (quote.market_adj_usd !== 0) {
    lines.push(
      `Market Adjustment\t-\t${quote.market_adj_usd > 0 ? '+' : ''}${fmtUsd(quote.market_adj_usd)}`
    );
  }
  if (quote.discount_pct > 0) {
    lines.push(`Discount (${quote.discount_pct}%)\t-\t-${fmtUsd(discountAmount)}`);
  }

  lines.push(
    `--------------------------------------------------------------`,
    `Subtotal:\t${fmtUsd(quote.subtotal_usd)}`,
    `Tax (${quote.tax_rate_pct}%):\t${fmtUsd(quote.tax_usd)}`,
    `Total:\t\t${fmtUsd(quote.total_usd)}`,
    `Valid Until:\t${formatDate(quote.valid_until)}`
  );

  if (customMessage && customMessage.trim()) {
    lines.push('', customMessage.trim());
  }

  if (linkedBooking) {
    const formattedDateTime = `${formatDateTime(linkedBooking.start_iso, { timeZone: linkedBooking.timezone })} (${linkedBooking.timezone})`;
    lines.push(
      '',
      'Kickoff Meeting Details',
      `We have scheduled a ${linkedBooking.meeting_type} for you:`,
      `Date & Time: ${formattedDateTime}`,
      'Meeting Link: Included in your live calendar invite (not fabricated in demo mode).'
    );
  }

  lines.push(
    '',
    'Next Steps: Please review the proposal and reply with any questions to get started.',
    '',
    'Best regards,',
    'QuoteFlow Team'
  );

  return lines.join('\n');
}

interface DemoContextValue {
  health: HealthPayload | undefined;
  isDemoMode: boolean;
  demoModeEnforced: boolean;
  liveModeAvailable: boolean;
  adminKeyEnforced: boolean;
  isDemoReady: boolean;
  services: RateCardService[];
  clients: ClientRecord[];
  quotes: QuoteRecord[];
  bookings: BookingRecord[];
  settings: PortalSettings | null;
  sessionAuditLogs: AuditEntry[];
  summary: DashboardSummary;
  analytics: {
    monthly_performance: MonthlyPerformancePoint[];
    status_distribution: Array<{ status: string; count: number }>;
    total_approved_revenue_usd: number;
  };
  activity: ActivityEvent[];
  getClientDetail: (clientId: string) => {
    client: ClientRecord;
    quotes: QuoteRecord[];
    bookings: BookingRecord[];
  } | null;
  addService: (input: NewServiceInput) => { ok: true; service: RateCardService } | { ok: false; error: string };
  addClient: (input: NewClientInput) => { ok: true; client: ClientRecord } | { ok: false; error: string };
  updateClient: (clientId: string, patch: Partial<NewClientInput>) => { ok: true; client: ClientRecord } | { ok: false; error: string };
  createQuote: (input: NewQuoteInput) => { ok: true; quote: QuoteRecord } | { ok: false; error: string };
  updateQuoteStatus: (quoteId: string, status: 'Draft' | 'Sent' | 'Approved') => { ok: true; quote: QuoteRecord } | { ok: false; error: string };
  markQuoteSentSimulated: (quoteId: string, recipientEmail: string, subject: string) => QuoteRecord | null;
  addBooking: (input: NewBookingInput) => { ok: true; booking: BookingRecord } | { ok: false; error: string };
  checkDemoAvailability: (startIso: string, endIso: string) => {
    available: boolean;
    conflicts: BookingRecord[];
    message: string;
  };
  updateSettings: (patch: Partial<{
    general: Partial<PortalSettings['general']>;
    quotes: Partial<PortalSettings['quotes']>;
    ai: Partial<PortalSettings['ai']>;
    security: Partial<PortalSettings['security']>;
  }>) => PortalSettings | null;
  resetDemo: () => Promise<void>;
  isResetting: boolean;
  registerAssistantReset: (fn: () => void) => void;
  getSnapshotForAssistant: () => {
    services: Array<{
      service_id: string;
      service_name: string;
      category: string;
      unit: string;
      base_rate_usd: number;
      min_units: number;
      tax_rate_pct: number;
      active: boolean;
    }>;
    clients: Array<{
      client_id: string;
      full_name: string;
      company: string;
      email: string;
      timezone: string;
      status: 'Active' | 'Lead';
    }>;
    quotes: Array<{
      quote_id: string;
      created_at: string;
      client_id: string;
      client_name: string;
      client_company: string;
      client_email: string;
      service_id: string;
      service_name: string;
      service_unit: string;
      units: number;
      base_rate_usd: number;
      discount_pct: number;
      market_adj_usd: number;
      subtotal_usd: number;
      tax_rate_pct: number;
      tax_usd: number;
      total_usd: number;
      status: 'Draft' | 'Sent' | 'Approved';
      valid_until: string;
      notes: string;
      is_expired: boolean;
    }>;
    bookings: Array<{
      booking_id: string;
      quote_id: string;
      client_id: string;
      client_name: string;
      client_email: string;
      meeting_type: string;
      start_iso: string;
      end_iso: string;
      timezone: string;
      status: 'Confirmed' | 'Pending' | 'Cancelled';
      deposit_paid: boolean;
      notes: string;
    }>;
  };
  openEmailSimulation: (opts: {
    quote: QuoteRecord;
    recipientEmail?: string;
    subject?: string;
    customMessage?: string;
    onSimulateConfirm?: () => void;
  }) => void;
  openBookingSimulation: (opts: {
    summary: string;
    attendeeName: string;
    attendeeEmail: string;
    quoteId: string;
    startIso: string;
    endIso: string;
    timezone: string;
    depositPaid: boolean;
    notes?: string;
    onSimulateConfirm?: () => void;
  }) => void;
  openSheetsSyncSimulation: (title?: string) => void;
}

const DemoContext = createContext<DemoContextValue | null>(null);

export function DemoProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const { user: authUser } = useAuth();
  const queryClient = useQueryClient();
  const assistantResetRef = useRef<(() => void) | null>(null);
  const [simulation, setSimulation] = useState<SimulationPayload | null>(null);
  const [isResetting, setIsResetting] = useState(false);

  const healthQuery = useQuery<HealthPayload>({
    queryKey: ['health', authUser?.id ?? 'anon'],
    queryFn: async () => (await api.get('/health')).data,
    refetchInterval: 60000,
    staleTime: 15000,
  });

  const health = healthQuery.data;
  const isDemoMode = !authUser && health?.request_mode !== 'live';
  const demoModeEnforced = health?.demo_mode_enforced ?? true;
  const liveModeAvailable = health?.live_mode_available ?? false;
  const adminKeyEnforced = health?.admin_key_enforced ?? false;

  const hadStoredSeedRef = useRef<boolean>(false);
  const hasUserMutatedRef = useRef<boolean>(false);
  const seedFetchStartedRef = useRef<boolean>(false);

  const [demoState, setDemoState] = useState<StoredDemoState>(() => {
    const existing = readStoredDemo();
    if (existing) {
      hadStoredSeedRef.current = true;
      return existing;
    }
    const bundled = createBundledDemoSeed();
    writeStoredDemo(bundled);
    return bundled;
  });

  const fetchServerSeed = useCallback(async (): Promise<StoredDemoState> => {
    const reqOpts = { timeout: SEED_FETCH_TIMEOUT_MS };
    const [svcRes, cliRes, qRes, bRes, setRes] = await Promise.all([
      api.get('/services', reqOpts),
      api.get('/clients', reqOpts),
      api.get('/quotes', reqOpts),
      api.get('/bookings', reqOpts),
      api.get('/settings', reqOpts),
    ]);

    const services = Array.isArray(svcRes.data?.services) ? svcRes.data.services : [];
    const clients = Array.isArray(cliRes.data?.clients) ? cliRes.data.clients : [];
    const quotes = Array.isArray(qRes.data?.quotes) ? qRes.data.quotes : [];
    const bookings = Array.isArray(bRes.data?.bookings) ? bRes.data.bookings : [];
    const settings = setRes.data?.settings;

    if (services.length === 0 || clients.length === 0 || !settings) {
      return createBundledDemoSeed();
    }

    const mappedClients: ClientRecord[] = clients.map((c: ClientRecord) => ({
      client_id: c.client_id,
      full_name: c.full_name,
      company: c.company,
      email: c.email,
      phone: c.phone,
      timezone: c.timezone,
      preferred_currency: c.preferred_currency,
      status: c.status,
      notes: c.notes,
      created_at: c.created_at,
    }));
    const mappedQuotes: BaseQuoteStored[] = quotes.map(stripQuoteToBase);
    const mappedBookings: BaseBookingStored[] = bookings.map(stripBookingToBase);
    const idHighWater = syncHighWaterMarks(null, {
      services: services.map((s: RateCardService) => s.service_id),
      clients: mappedClients.map((c) => c.client_id),
      quotes: mappedQuotes.map((q) => q.quote_id),
      bookings: mappedBookings.map((b) => b.booking_id),
    });

    const seedState: StoredDemoState = {
      version: 1,
      services,
      clients: mappedClients,
      quotes: mappedQuotes,
      bookings: mappedBookings,
      settings,
      auditLogs: [
        {
          id: 'demo-boot',
          timestamp: new Date().toISOString(),
          action: 'demo_session_started',
          resource_type: 'workspace',
          resource_id: 'browser_session',
          status: 'success',
          mode: 'demo',
          summary: 'Loaded fictional QuoteFlow seed data into browser session.',
        },
      ],
      idHighWater,
    };
    return seedState;
  }, []);

  useEffect(() => {
    // Only attempt a single non-blocking refresh on fresh sessions when user hasn't edited yet.
    // Bundled seed data is already rendered immediately on frame 0 so nothing ever hangs.
    if (!isDemoMode || hadStoredSeedRef.current || seedFetchStartedRef.current) return;
    seedFetchStartedRef.current = true;
    fetchServerSeed()
      .then((seed) => {
        if (hasUserMutatedRef.current) return;
        writeStoredDemo(seed);
        setDemoState(seed);
      })
      .catch(() => {
        // Bundled seed data is already active — no user-facing failure needed.
      });
  }, [isDemoMode, fetchServerSeed]);

  const updateDemoState = useCallback(
    (updater: (prev: StoredDemoState) => StoredDemoState) => {
      hasUserMutatedRef.current = true;
      setDemoState((prev) => {
        const updated = updater(prev);
        const raisedHighWater = syncHighWaterMarks(
          updated.idHighWater || prev.idHighWater,
          {
            services: updated.services.map((s) => s.service_id),
            clients: updated.clients.map((c) => c.client_id),
            quotes: updated.quotes.map((q) => q.quote_id),
            bookings: updated.bookings.map((b) => b.booking_id),
          }
        );
        const next: StoredDemoState = {
          ...updated,
          idHighWater: raisedHighWater,
        };
        writeStoredDemo(next);
        return next;
      });
    },
    []
  );

  const appendAudit = useCallback(
    (
      prev: StoredDemoState,
      entry: Omit<AuditEntry, 'id' | 'timestamp' | 'mode'>
    ): AuditEntry[] => {
      const next: AuditEntry = {
        ...entry,
        id: `demo-aud-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        timestamp: new Date().toISOString(),
        mode: 'demo',
      };
      return [next, ...prev.auditLogs].slice(0, 60);
    },
    []
  );

  const enrichedQuotes = useMemo<QuoteRecord[]>(() => {
    if (!demoState) return [];
    const now = Date.now();
    return demoState.quotes.map((q) => {
      const client = demoState.clients.find((c) => c.client_id === q.client_id);
      const service = demoState.services.find((s) => s.service_id === q.service_id);
      const linkedBooking = demoState.bookings.find((b) => b.quote_id === q.quote_id);
      const isExpired = q.status !== 'Approved' && isDateExpired(q.valid_until, now);
      return {
        ...q,
        client_name: client?.full_name || q.client_id,
        client_company: client?.company || '',
        client_email: client?.email || '',
        service_name: service?.service_name || q.service_id,
        service_unit: service?.unit || 'unit',
        base_rate_usd: service?.base_rate_usd ?? 0,
        tax_rate_pct: service?.tax_rate_pct ?? 10,
        is_expired: isExpired,
        booking_id: linkedBooking?.booking_id || null,
      };
    });
  }, [demoState]);

  const enrichedBookings = useMemo<BookingRecord[]>(() => {
    if (!demoState) return [];
    return demoState.bookings
      .map((b) => {
        const client = demoState.clients.find((c) => c.client_id === b.client_id);
        const quote = demoState.quotes.find((q) => q.quote_id === b.quote_id);
        return {
          ...b,
          client_name: client?.full_name || b.client_id,
          client_company: client?.company || '',
          client_email: client?.email || '',
          quote_total_usd: quote?.total_usd ?? null,
          quote_status: quote?.status ?? null,
        };
      })
      .sort((a, b) => (getTimestamp(a.start_iso) ?? 0) - (getTimestamp(b.start_iso) ?? 0));
  }, [demoState]);

  const enrichedClients = useMemo<ClientRecord[]>(() => {
    if (!demoState) return [];
    return demoState.clients.map((c) => ({
      ...c,
      quotes_count: demoState.quotes.filter((q) => q.client_id === c.client_id).length,
      bookings_count: demoState.bookings.filter((b) => b.client_id === c.client_id).length,
    }));
  }, [demoState]);

  const summary = useMemo<DashboardSummary>(() => {
    if (!demoState) {
      return {
        active_services: 0,
        total_services: 0,
        total_clients: 0,
        total_quotes: 0,
        quotes_sent: 0,
        approved_quotes: 0,
        upcoming_bookings: 0,
        approved_revenue_usd: 0,
      };
    }
    const now = Date.now();
    const approvedRevenue = demoState.quotes
      .filter((q) => q.status === 'Approved')
      .reduce((acc, q) => acc + q.total_usd, 0);
    return {
      active_services: demoState.services.filter((s) => s.active).length,
      total_services: demoState.services.length,
      total_clients: demoState.clients.length,
      total_quotes: demoState.quotes.length,
      quotes_sent: demoState.quotes.filter((q) => q.status === 'Sent').length,
      approved_quotes: demoState.quotes.filter((q) => q.status === 'Approved').length,
      upcoming_bookings: demoState.bookings.filter((b) => {
        const startTs = getTimestamp(b.start_iso);
        return b.status !== 'Cancelled' && startTs !== null && startTs >= now;
      }).length,
      approved_revenue_usd: Math.round(approvedRevenue * 100) / 100,
    };
  }, [demoState]);

  const analytics = useMemo(() => {
    if (!demoState) {
      return {
        monthly_performance: [] as MonthlyPerformancePoint[],
        status_distribution: [
          { status: 'Draft', count: 0 },
          { status: 'Sent', count: 0 },
          { status: 'Approved', count: 0 },
        ],
        total_approved_revenue_usd: 0,
      };
    }
    const buckets = new Map<
      string,
      { month: string; sortKey: string; created: number; sent: number; approved: number; revenue_usd: number }
    >();
    for (const q of demoState.quotes) {
      const parsed = parseDate(q.created_at);
      if (!parsed) continue;
      const sortKey = parsed.isDateOnly
        ? `${parsed.year}-${String(parsed.month).padStart(2, '0')}`
        : `${parsed.date.getUTCFullYear()}-${String(parsed.date.getUTCMonth() + 1).padStart(2, '0')}`;
      if (!buckets.has(sortKey)) {
        buckets.set(sortKey, {
          month: formatMonthKey(q.created_at),
          sortKey,
          created: 0,
          sent: 0,
          approved: 0,
          revenue_usd: 0,
        });
      }
      const b = buckets.get(sortKey)!;
      b.created += 1;
      if (q.status === 'Sent' || q.status === 'Approved') b.sent += 1;
      if (q.status === 'Approved') {
        b.approved += 1;
        b.revenue_usd = Math.round((b.revenue_usd + q.total_usd) * 100) / 100;
      }
    }
    const monthly = Array.from(buckets.values())
      .sort((a, b) => a.sortKey.localeCompare(b.sortKey))
      .map(({ sortKey: _sk, ...rest }) => rest);

    return {
      monthly_performance: monthly,
      status_distribution: [
        { status: 'Draft', count: demoState.quotes.filter((q) => q.status === 'Draft').length },
        { status: 'Sent', count: demoState.quotes.filter((q) => q.status === 'Sent').length },
        { status: 'Approved', count: demoState.quotes.filter((q) => q.status === 'Approved').length },
      ],
      total_approved_revenue_usd:
        Math.round(
          demoState.quotes
            .filter((q) => q.status === 'Approved')
            .reduce((acc, q) => acc + q.total_usd, 0) * 100
        ) / 100,
    };
  }, [demoState]);

  const activity = useMemo<ActivityEvent[]>(() => {
    if (!demoState) return [];
    const events: ActivityEvent[] = [];

    for (const c of demoState.clients) {
      events.push({
        id: `act-client-${c.client_id}`,
        type: 'client_added',
        title: `Client added: ${c.full_name}`,
        detail: c.company ? `${c.company} · ${c.status}` : c.status,
        timestamp: c.created_at,
        resource_id: c.client_id,
        route: '/clients',
      });
    }

    for (const q of demoState.quotes) {
      const client = demoState.clients.find((c) => c.client_id === q.client_id);
      const clientLabel = client ? `${client.full_name} (${client.company})` : q.client_id;
      events.push({
        id: `act-qc-${q.quote_id}`,
        type: 'quote_created',
        title: `Quote ${q.quote_id} created`,
        detail: `${clientLabel} · ${fmtUsd(q.total_usd)}`,
        timestamp: q.created_at,
        resource_id: q.quote_id,
        route: '/quotes',
      });
      if (q.sent_at) {
        events.push({
          id: `act-qs-${q.quote_id}`,
          type: 'quote_sent',
          title: `Quote ${q.quote_id} sent (simulated)`,
          detail: `Previewed for ${client?.email || clientLabel}`,
          timestamp: q.sent_at,
          resource_id: q.quote_id,
          route: '/quotes',
        });
      }
      if (q.approved_at) {
        events.push({
          id: `act-qa-${q.quote_id}`,
          type: 'quote_approved',
          title: `Quote ${q.quote_id} approved`,
          detail: `${clientLabel} · ${fmtUsd(q.total_usd)}`,
          timestamp: q.approved_at,
          resource_id: q.quote_id,
          route: '/quotes',
        });
      }
    }

    for (const b of demoState.bookings) {
      const client = demoState.clients.find((c) => c.client_id === b.client_id);
      events.push({
        id: `act-bk-${b.booking_id}`,
        type: 'booking_confirmed',
        title: `${b.meeting_type} (${b.status})`,
        detail: `${client?.full_name || b.client_id} · ${b.quote_id}`,
        timestamp: b.created_at,
        resource_id: b.booking_id,
        route: '/bookings',
      });
    }

    return deduplicateAndSortActivity(events, getTimestamp, 12);
  }, [demoState]);

  const getClientDetail = useCallback(
    (clientId: string) => {
      if (!demoState) return null;
      const client = enrichedClients.find((c) => c.client_id === clientId);
      if (!client) return null;
      return {
        client,
        quotes: enrichedQuotes.filter((q) => q.client_id === clientId),
        bookings: enrichedBookings.filter((b) => b.client_id === clientId),
      };
    },
    [demoState, enrichedClients, enrichedQuotes, enrichedBookings]
  );

  const addService = useCallback(
    (input: NewServiceInput) => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const name = input.service_name.trim();
      if (name.length < 2) {
        return { ok: false as const, error: 'Service name must be at least 2 characters.' };
      }
      if (!Number.isFinite(input.base_rate_usd) || input.base_rate_usd <= 0) {
        return { ok: false as const, error: 'Base rate must be greater than $0.' };
      }
      const generated = generateServiceId(
        demoState.services.map((s) => s.service_id),
        demoState.idHighWater
      );
      const record: RateCardService = {
        service_id: generated.id,
        service_name: name,
        category: input.category.trim() || 'Consulting',
        unit: input.unit.trim() || 'project',
        base_rate_usd: Math.round(input.base_rate_usd * 100) / 100,
        min_units: Math.max(1, Number(input.min_units) || 1),
        tax_rate_pct: Math.max(0, Math.min(100, Number(input.tax_rate_pct) || 0)),
        default_duration_hrs: Math.max(1, Number(input.default_duration_hrs) || 1),
        active: Boolean(input.active),
      };
      updateDemoState((prev) => ({
        ...prev,
        services: [record, ...prev.services],
        idHighWater: generated.highWater,
        auditLogs: appendAudit(prev, {
          action: 'demo_create_service',
          resource_type: 'service',
          resource_id: record.service_id,
          status: 'success',
          summary: `Added demo service ${record.service_name} (${fmtUsd(record.base_rate_usd)}/${record.unit}) in browser session.`,
        }),
      }));
      return { ok: true as const, service: record };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const addClient = useCallback(
    (input: NewClientInput) => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const dup = demoState.clients.find(
        (c) => c.email.toLowerCase() === input.email.trim().toLowerCase()
      );
      if (dup) {
        return {
          ok: false as const,
          error: `A client with email "${input.email}" already exists (${dup.client_id}).`,
        };
      }
      const generated = generateClientId(
        demoState.clients.map((c) => c.client_id),
        demoState.idHighWater
      );
      const record: ClientRecord = {
        client_id: generated.id,
        full_name: input.full_name.trim(),
        company: input.company.trim(),
        email: input.email.trim(),
        phone: input.phone.trim(),
        timezone: input.timezone.trim() || 'UTC',
        preferred_currency: input.preferred_currency.trim() || 'USD',
        status: input.status,
        notes: input.notes.trim(),
        created_at: new Date().toISOString(),
      };
      updateDemoState((prev) => ({
        ...prev,
        clients: [record, ...prev.clients],
        idHighWater: generated.highWater,
        auditLogs: appendAudit(prev, {
          action: 'demo_create_client',
          resource_type: 'client',
          resource_id: record.client_id,
          status: 'success',
          summary: `Added demo client ${record.full_name} in browser session (not synced to live Sheets).`,
        }),
      }));
      return { ok: true as const, client: record };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const updateClient = useCallback(
    (clientId: string, patch: Partial<NewClientInput>) => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const existing = demoState.clients.find((c) => c.client_id === clientId);
      if (!existing) return { ok: false as const, error: `Client "${clientId}" not found.` };
      if (patch.email) {
        const dup = demoState.clients.find(
          (c) => c.client_id !== clientId && c.email.toLowerCase() === patch.email!.trim().toLowerCase()
        );
        if (dup) {
          return {
            ok: false as const,
            error: `Another client (${dup.client_id}) already uses email "${patch.email}".`,
          };
        }
      }
      const updated: ClientRecord = {
        ...existing,
        ...patch,
        full_name: patch.full_name?.trim() ?? existing.full_name,
        company: patch.company?.trim() ?? existing.company,
        email: patch.email?.trim() ?? existing.email,
        phone: patch.phone?.trim() ?? existing.phone,
        timezone: patch.timezone?.trim() ?? existing.timezone,
        notes: patch.notes?.trim() ?? existing.notes,
      };
      updateDemoState((prev) => ({
        ...prev,
        clients: prev.clients.map((c) => (c.client_id === clientId ? updated : c)),
        auditLogs: appendAudit(prev, {
          action: 'demo_update_client',
          resource_type: 'client',
          resource_id: updated.client_id,
          status: 'success',
          summary: `Updated demo client ${updated.full_name} in browser session.`,
        }),
      }));
      return { ok: true as const, client: updated };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const createQuote = useCallback(
    (input: NewQuoteInput) => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const service = demoState.services.find((s) => s.service_id === input.service_id);
      if (!service) return { ok: false as const, error: `Service "${input.service_id}" not found.` };
      if (!service.active) {
        return { ok: false as const, error: `Service "${service.service_id}" is inactive.` };
      }

      const calc = calculateQuotePreview({
        base_rate_usd: service.base_rate_usd,
        units: input.units,
        min_units: service.min_units,
        discount_pct: input.discount_pct,
        market_adj_usd: input.market_adj_usd,
        tax_rate_pct: service.tax_rate_pct,
        max_positive_adj_usd: demoState.settings.quotes.max_positive_market_adj_usd,
        max_negative_adj_usd: demoState.settings.quotes.max_negative_market_adj_usd,
      });
      if (!calc.valid) {
        return { ok: false as const, error: calc.error || 'Quote calculation is invalid.' };
      }

      let clientRecord: ClientRecord | undefined;
      let nextClients = demoState.clients;
      let nextHighWater = demoState.idHighWater;

      if (input.client_id) {
        clientRecord = demoState.clients.find((c) => c.client_id === input.client_id);
        if (!clientRecord) return { ok: false as const, error: 'Selected client not found.' };
      } else if (input.new_client) {
        const dup = demoState.clients.find(
          (c) => c.email.toLowerCase() === input.new_client!.email.trim().toLowerCase()
        );
        if (dup) {
          return {
            ok: false as const,
            error: `Client with email "${input.new_client.email}" already exists (${dup.client_id}).`,
          };
        }
        const generatedClient = generateClientId(
          demoState.clients.map((c) => c.client_id),
          nextHighWater
        );
        nextHighWater = generatedClient.highWater;
        clientRecord = {
          client_id: generatedClient.id,
          full_name: input.new_client.full_name.trim(),
          company: input.new_client.company.trim(),
          email: input.new_client.email.trim(),
          phone: input.new_client.phone.trim(),
          timezone: input.new_client.timezone.trim() || 'UTC',
          preferred_currency: input.new_client.preferred_currency.trim() || 'USD',
          status: input.new_client.status,
          notes: input.new_client.notes.trim(),
          created_at: new Date().toISOString(),
        };
        nextClients = [clientRecord, ...demoState.clients];
      } else {
        return { ok: false as const, error: 'Please select or create a client.' };
      }

      const generatedQuote = generateQuoteId(
        demoState.quotes.map((q) => q.quote_id),
        nextHighWater
      );
      nextHighWater = generatedQuote.highWater;

      const baseQuote: BaseQuoteStored = {
        quote_id: generatedQuote.id,
        created_at: new Date().toISOString(),
        client_id: clientRecord.client_id,
        service_id: service.service_id,
        units: calc.result.units,
        discount_pct: calc.result.discount_pct,
        market_adj_usd: calc.result.market_adj_usd,
        subtotal_usd: calc.result.subtotal_usd,
        tax_usd: calc.result.tax_usd,
        total_usd: calc.result.total_usd,
        status: 'Draft',
        valid_until: input.valid_until,
        doc_url: '',
        notes: input.notes.trim(),
        market_notes: input.market_notes?.trim(),
        execution_mode: 'demo',
      };

      updateDemoState((prev) => ({
        ...prev,
        clients: nextClients,
        quotes: [baseQuote, ...prev.quotes],
        idHighWater: nextHighWater,
        auditLogs: appendAudit(prev, {
          action: 'demo_create_quote',
          resource_type: 'quote',
          resource_id: baseQuote.quote_id,
          status: 'success',
          summary: `Created draft quote ${baseQuote.quote_id} (${fmtUsd(baseQuote.total_usd)}) for ${clientRecord!.full_name} in browser session.`,
        }),
      }));

      const enriched: QuoteRecord = {
        ...baseQuote,
        client_name: clientRecord.full_name,
        client_company: clientRecord.company,
        client_email: clientRecord.email,
        service_name: service.service_name,
        service_unit: service.unit,
        base_rate_usd: service.base_rate_usd,
        tax_rate_pct: service.tax_rate_pct,
        is_expired: false,
        booking_id: null,
      };
      return { ok: true as const, quote: enriched };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const updateQuoteStatus = useCallback(
    (quoteId: string, target: 'Draft' | 'Sent' | 'Approved') => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const current = demoState.quotes.find((q) => q.quote_id === quoteId);
      if (!current) return { ok: false as const, error: `Quote "${quoteId}" not found.` };

      const allowed: Record<'Draft' | 'Sent' | 'Approved', Array<'Draft' | 'Sent' | 'Approved'>> = {
        Draft: ['Sent'],
        Sent: ['Draft', 'Approved'],
        Approved: ['Sent'],
      };
      if (current.status !== target && !allowed[current.status].includes(target)) {
        return {
          ok: false as const,
          error: `Quotes must be marked Sent before Approved.`,
        };
      }

      const now = new Date().toISOString();
      const updatedBase: BaseQuoteStored = {
        ...current,
        status: target,
        sent_at: target === 'Sent' && !current.sent_at ? now : current.sent_at,
        approved_at: target === 'Approved' ? now : current.approved_at,
      };

      updateDemoState((prev) => ({
        ...prev,
        quotes: prev.quotes.map((q) => (q.quote_id === quoteId ? updatedBase : q)),
        auditLogs: appendAudit(prev, {
          action: 'demo_update_quote_status',
          resource_type: 'quote',
          resource_id: quoteId,
          status: 'success',
          summary: `Moved quote ${quoteId} from ${current.status} to ${target} in browser session.`,
        }),
      }));

      const client = demoState.clients.find((c) => c.client_id === updatedBase.client_id);
      const service = demoState.services.find((s) => s.service_id === updatedBase.service_id);
      const linkedBooking = demoState.bookings.find((b) => b.quote_id === quoteId);
      const enriched: QuoteRecord = {
        ...updatedBase,
        client_name: client?.full_name || updatedBase.client_id,
        client_company: client?.company || '',
        client_email: client?.email || '',
        service_name: service?.service_name || updatedBase.service_id,
        service_unit: service?.unit || 'unit',
        base_rate_usd: service?.base_rate_usd ?? 0,
        tax_rate_pct: service?.tax_rate_pct ?? 10,
        is_expired: updatedBase.status !== 'Approved' && isDateExpired(updatedBase.valid_until),
        booking_id: linkedBooking?.booking_id || null,
      };
      return { ok: true as const, quote: enriched };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const markQuoteSentSimulated = useCallback(
    (quoteId: string, recipientEmail: string, subject: string): QuoteRecord | null => {
      if (!demoState) return null;
      const current = demoState.quotes.find((q) => q.quote_id === quoteId);
      if (!current) return null;
      const now = new Date().toISOString();
      const updatedBase: BaseQuoteStored = {
        ...current,
        status: current.status === 'Approved' ? 'Approved' : 'Sent',
        sent_at: now,
      };
      updateDemoState((prev) => ({
        ...prev,
        quotes: prev.quotes.map((q) => (q.quote_id === quoteId ? updatedBase : q)),
        auditLogs: appendAudit(prev, {
          action: 'demo_simulate_send_email',
          resource_type: 'quote',
          resource_id: quoteId,
          status: 'success',
          summary: `Simulated sending "${subject}" to ${recipientEmail} (no email actually dispatched).`,
        }),
      }));
      const client = demoState.clients.find((c) => c.client_id === updatedBase.client_id);
      const service = demoState.services.find((s) => s.service_id === updatedBase.service_id);
      const linkedBooking = demoState.bookings.find((b) => b.quote_id === quoteId);
      return {
        ...updatedBase,
        client_name: client?.full_name || updatedBase.client_id,
        client_company: client?.company || '',
        client_email: client?.email || '',
        service_name: service?.service_name || updatedBase.service_id,
        service_unit: service?.unit || 'unit',
        base_rate_usd: service?.base_rate_usd ?? 0,
        tax_rate_pct: service?.tax_rate_pct ?? 10,
        is_expired: false,
        booking_id: linkedBooking?.booking_id || null,
      };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const checkDemoAvailability = useCallback(
    (startIso: string, endIso: string) => {
      const startMs = getTimestamp(startIso);
      const endMs = getTimestamp(endIso);
      if (startMs === null || endMs === null || endMs <= startMs) {
        return {
          available: false,
          conflicts: [] as BookingRecord[],
          message: 'End date/time must be strictly after start date/time.',
        };
      }
      const conflicts = enrichedBookings.filter((b) => {
        if (b.status === 'Cancelled') return false;
        const bStart = getTimestamp(b.start_iso);
        const bEnd = getTimestamp(b.end_iso);
        if (bStart === null || bEnd === null) return false;
        return startMs < bEnd && endMs > bStart;
      });
      return {
        available: conflicts.length === 0,
        conflicts,
        message:
          conflicts.length === 0
            ? 'Slot is open in the demo calendar (checked against your browser session bookings).'
            : `Found ${conflicts.length} overlapping demo booking(s) in this window.`,
      };
    },
    [enrichedBookings]
  );

  const addBooking = useCallback(
    (input: NewBookingInput) => {
      if (!demoState) return { ok: false as const, error: 'Demo workspace is still loading.' };
      const quote = demoState.quotes.find((q) => q.quote_id === input.quote_id);
      if (!quote) return { ok: false as const, error: `Quote "${input.quote_id}" not found.` };
      const client =
        (input.client_id && demoState.clients.find((c) => c.client_id === input.client_id)) ||
        demoState.clients.find(
          (c) => c.email.toLowerCase() === input.client_email.trim().toLowerCase()
        ) ||
        demoState.clients.find((c) => c.client_id === quote.client_id);
      if (!client) return { ok: false as const, error: 'Matching client not found.' };

      const generated = generateBookingId(
        demoState.bookings.map((b) => b.booking_id),
        demoState.idHighWater
      );
      const baseBooking: BaseBookingStored = {
        booking_id: generated.id,
        quote_id: quote.quote_id,
        client_id: client.client_id,
        calendar_event_id: `demo-event-${Date.now().toString(36)}`,
        start_iso: input.start_iso,
        end_iso: input.end_iso,
        timezone: input.timezone,
        meeting_type: input.meeting_type.trim() || 'Kickoff Call',
        status: 'Confirmed',
        deposit_paid: Boolean(input.deposit_paid),
        notes: (input.notes || '').trim(),
        created_at: new Date().toISOString(),
        execution_mode: 'demo',
      };

      updateDemoState((prev) => ({
        ...prev,
        bookings: [...prev.bookings, baseBooking],
        idHighWater: generated.highWater,
        auditLogs: appendAudit(prev, {
          action: 'demo_simulate_booking',
          resource_type: 'booking',
          resource_id: baseBooking.booking_id,
          status: 'success',
          summary: `Simulated ${baseBooking.meeting_type} for ${client.full_name} (${baseBooking.quote_id}) — no live Calendar event created.`,
        }),
      }));

      const enriched: BookingRecord = {
        ...baseBooking,
        client_name: client.full_name,
        client_company: client.company,
        client_email: client.email,
        quote_total_usd: quote.total_usd,
        quote_status: quote.status,
      };
      return { ok: true as const, booking: enriched };
    },
    [demoState, updateDemoState, appendAudit]
  );

  const updateSettings = useCallback(
    (
      patch: Partial<{
        general: Partial<PortalSettings['general']>;
        quotes: Partial<PortalSettings['quotes']>;
        ai: Partial<PortalSettings['ai']>;
        security: Partial<PortalSettings['security']>;
      }>
    ) => {
      if (!demoState) return null;
      const merged: PortalSettings = {
        general: { ...demoState.settings.general, ...(patch.general || {}) },
        quotes: { ...demoState.settings.quotes, ...(patch.quotes || {}) },
        ai: { ...demoState.settings.ai, ...(patch.ai || {}) },
        security: { ...demoState.settings.security, ...(patch.security || {}) },
      };
      updateDemoState((prev) => ({
        ...prev,
        settings: merged,
        auditLogs: appendAudit(prev, {
          action: 'demo_update_settings',
          resource_type: 'settings',
          resource_id: 'portal_config',
          status: 'success',
          summary: 'Updated portal preferences in browser session only.',
        }),
      }));
      return merged;
    },
    [demoState, updateDemoState, appendAudit]
  );

  const resetDemo = useCallback(async () => {
    setIsResetting(true);
    try {
      sessionStorage.removeItem(DEMO_STORAGE_KEY);
      hasUserMutatedRef.current = false;
      hadStoredSeedRef.current = false;
      let fresh: StoredDemoState;
      try {
        fresh = await fetchServerSeed();
      } catch {
        fresh = createBundledDemoSeed();
      }
      writeStoredDemo(fresh);
      setDemoState(fresh);
      assistantResetRef.current?.();
      await queryClient.invalidateQueries();
      toast('success', 'Demo reset to original sample data.');
    } finally {
      setIsResetting(false);
    }
  }, [fetchServerSeed, queryClient, toast]);

  const registerAssistantReset = useCallback((fn: () => void) => {
    assistantResetRef.current = fn;
  }, []);

  const getSnapshotForAssistant = useCallback(() => {
    return {
      services: demoState.services.map((s) => ({
        service_id: s.service_id,
        service_name: s.service_name,
        category: s.category,
        unit: s.unit,
        base_rate_usd: s.base_rate_usd,
        min_units: s.min_units,
        tax_rate_pct: s.tax_rate_pct,
        active: s.active,
      })),
      clients: demoState.clients.map((c) => ({
        client_id: c.client_id,
        full_name: c.full_name,
        company: c.company,
        email: c.email,
        timezone: c.timezone,
        status: c.status,
      })),
      quotes: enrichedQuotes.map((q) => ({
        quote_id: q.quote_id,
        created_at: q.created_at,
        client_id: q.client_id,
        client_name: q.client_name,
        client_company: q.client_company,
        client_email: q.client_email,
        service_id: q.service_id,
        service_name: q.service_name,
        service_unit: q.service_unit,
        units: q.units,
        base_rate_usd: q.base_rate_usd,
        discount_pct: q.discount_pct,
        market_adj_usd: q.market_adj_usd,
        subtotal_usd: q.subtotal_usd,
        tax_rate_pct: q.tax_rate_pct,
        tax_usd: q.tax_usd,
        total_usd: q.total_usd,
        status: q.status,
        valid_until: q.valid_until,
        notes: q.notes,
        is_expired: q.is_expired,
      })),
      bookings: enrichedBookings.map((b) => ({
        booking_id: b.booking_id,
        quote_id: b.quote_id,
        client_id: b.client_id,
        client_name: b.client_name,
        client_email: b.client_email,
        meeting_type: b.meeting_type,
        start_iso: b.start_iso,
        end_iso: b.end_iso,
        timezone: b.timezone,
        status: b.status,
        deposit_paid: b.deposit_paid,
        notes: b.notes,
      })),
    };
  }, [demoState, enrichedQuotes, enrichedBookings]);

  const openEmailSimulation = useCallback(
    (opts: {
      quote: QuoteRecord;
      recipientEmail?: string;
      subject?: string;
      customMessage?: string;
      onSimulateConfirm?: () => void;
    }) => {
      const to = opts.recipientEmail || opts.quote.client_email;
      const subject =
        opts.subject || `Quote Proposal ${opts.quote.quote_id} - ${opts.quote.service_name}`;
      const linkedBooking =
        [...enrichedBookings]
          .reverse()
          .find((b) => b.quote_id === opts.quote.quote_id && b.status !== 'Cancelled') || null;
      const bodyText = buildDemoProposalEmailBody(opts.quote, linkedBooking, opts.customMessage);
      setSimulation({
        kind: 'email',
        to,
        subject,
        quoteId: opts.quote.quote_id,
        totalLabel: fmtUsd(opts.quote.total_usd),
        bodyText,
        confirmLabel: 'Simulate Send',
        onConfirm: () => {
          markQuoteSentSimulated(opts.quote.quote_id, to, subject);
          opts.onSimulateConfirm?.();
          toast(
            'success',
            `Demo simulation — no real email was sent. Proposal ${opts.quote.quote_id} marked Sent in this demo session.`
          );
        },
      });
    },
    [enrichedBookings, markQuoteSentSimulated, toast]
  );

  const openBookingSimulation = useCallback(
    (opts: {
      summary: string;
      attendeeName: string;
      attendeeEmail: string;
      quoteId: string;
      startIso: string;
      endIso: string;
      timezone: string;
      depositPaid: boolean;
      notes?: string;
      onSimulateConfirm?: () => void;
    }) => {
      const fmt = (iso: string) => formatDateTime(iso, { timeZone: opts.timezone });
      setSimulation({
        kind: 'booking',
        summary: opts.summary,
        attendeeName: opts.attendeeName,
        attendeeEmail: opts.attendeeEmail,
        quoteId: opts.quoteId,
        startLabel: fmt(opts.startIso),
        endLabel: fmt(opts.endIso),
        timezone: opts.timezone,
        depositPaid: opts.depositPaid,
        notes: opts.notes,
        confirmLabel: 'Simulate Booking',
        onConfirm: () => {
          opts.onSimulateConfirm?.();
          toast(
            'success',
            `Demo simulation — no real calendar event was created. Booking saved in this demo session for ${opts.attendeeName}.`
          );
        },
      });
    },
    [toast]
  );

  const openSheetsSyncSimulation = useCallback(
    (title?: string) => {
      setSimulation({
        kind: 'sheets_sync',
        title,
        rowCounts: {
          services: demoState?.services.length || 0,
          clients: demoState?.clients.length || 0,
          quotes: demoState?.quotes.length || 0,
          bookings: demoState?.bookings.length || 0,
        },
        confirmLabel: 'Simulate Sync',
        onConfirm: () => {
          toast(
            'info',
            'Demo simulation — no real record, document, or workflow call was made. Google Sheets untouched.'
          );
        },
      });
    },
    [demoState, toast]
  );

  const value: DemoContextValue = {
    health,
    isDemoMode,
    demoModeEnforced,
    liveModeAvailable,
    adminKeyEnforced,
    isDemoReady: Boolean(demoState),
    services: demoState?.services || [],
    clients: enrichedClients,
    quotes: enrichedQuotes,
    bookings: enrichedBookings,
    settings: demoState?.settings || null,
    sessionAuditLogs: demoState?.auditLogs || [],
    summary,
    analytics,
    activity,
    getClientDetail,
    addService,
    addClient,
    updateClient,
    createQuote,
    updateQuoteStatus,
    markQuoteSentSimulated,
    addBooking,
    checkDemoAvailability,
    updateSettings,
    resetDemo,
    isResetting,
    registerAssistantReset,
    getSnapshotForAssistant,
    openEmailSimulation,
    openBookingSimulation,
    openSheetsSyncSimulation,
  };

  return (
    <DemoContext.Provider value={value}>
      {children}
      <SimulationModal simulation={simulation} onClose={() => setSimulation(null)} />
    </DemoContext.Provider>
  );
}

export function useDemo(): DemoContextValue {
  const ctx = useContext(DemoContext);
  if (!ctx) throw new Error('useDemo must be used inside DemoProvider');
  return ctx;
}
