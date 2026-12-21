import {
  getGoogleAccessToken,
  hasServiceAccountEnv,
  loadServiceAccountCreds,
} from './sheetsService.ts';
import type { IntegrationState } from './store.ts';

const CALENDAR_SCOPE = 'https://www.googleapis.com/auth/calendar.readonly';
const REQUEST_TIMEOUT_MS = 12_000;

let lastCalendarCheck: {
  status: IntegrationState['status'];
  checkedAt: string | null;
  latencyMs?: number;
  error?: string;
  summary?: string;
} = {
  status: 'Checking…',
  checkedAt: null,
};

export function getCalendarId(): string {
  return (process.env.GOOGLE_CALENDAR_ID || '').trim();
}

export function getMaskedCalendarId(): string {
  const id = getCalendarId();
  if (!id) return 'Not configured';
  if (id === 'primary') return 'primary';
  const atIdx = id.indexOf('@');
  if (atIdx > 4) {
    return `${id.slice(0, 3)}••••${id.slice(atIdx)}`;
  }
  if (id.length <= 8) return '••••';
  return `••••${id.slice(-6)}`;
}

export function isCalendarConfigured(): boolean {
  return Boolean(getCalendarId() && hasServiceAccountEnv());
}

async function fetchCalendarWithTimeout(url: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      throw new Error(`Google Calendar API request timed out after ${REQUEST_TIMEOUT_MS / 1000}s.`);
    }
    throw new Error('Network error reaching Google Calendar API.');
  } finally {
    clearTimeout(timer);
  }
}

function extractCalendarApiError(status: number, rawBody: string): string {
  try {
    const parsed = JSON.parse(rawBody) as { error?: { message?: string } };
    const msg = parsed.error?.message;
    if (msg) {
      if (status === 403) {
        return `Google Calendar permission denied (403): ${msg}. Enable the Google Calendar API in Google Cloud and share the calendar with the service account email.`;
      }
      if (status === 404) {
        return 'Calendar not found (404): verify GOOGLE_CALENDAR_ID and share that calendar with the service account email.';
      }
      return `Google Calendar API error (${status}): ${msg}`;
    }
  } catch {
    // ignore JSON parse errors
  }
  return `Google Calendar API returned HTTP ${status}.`;
}

export function getCalendarStatus() {
  const configured = isCalendarConfigured();
  const hasCreds = hasServiceAccountEnv();
  const hasCalendarId = Boolean(getCalendarId());

  const status: IntegrationState['status'] = !configured
    ? 'Not configured'
    : lastCalendarCheck.status;

  let configSummary: string;
  if (configured) {
    configSummary = lastCalendarCheck.summary
      ? `Calendar ${getMaskedCalendarId()} (${lastCalendarCheck.summary})`
      : `Calendar ${getMaskedCalendarId()} via Service Account`;
  } else if (!hasCreds) {
    configSummary =
      'Set GOOGLE_CALENDAR_ID and the Google service account for direct Calendar checks; bookings can also run through n8n.';
  } else if (!hasCalendarId) {
    configSummary =
      'Set GOOGLE_CALENDAR_ID in Secrets and share the calendar with your service account email (bookings also route via n8n)';
  } else {
    configSummary = 'GOOGLE_CALENDAR_ID missing';
  }

  return {
    configured,
    has_service_account: hasCreds,
    status,
    calendar_id_masked: getMaskedCalendarId(),
    // Only a successful check earns a "Last checked" time.
    last_checked_at: status === 'Connected' ? lastCalendarCheck.checkedAt : null,
    latency_ms: lastCalendarCheck.latencyMs,
    last_error: status === 'Connection error' ? lastCalendarCheck.error : undefined,
    config_summary: configSummary,
  };
}

export async function testGoogleCalendarConnection(): Promise<{
  status: IntegrationState['status'];
  checked_at: string;
  latency_ms?: number;
  message: string;
}> {
  const checkedAt = new Date().toISOString();
  const calendarId = getCalendarId();

  if (!hasServiceAccountEnv()) {
    const msg =
      'Google Calendar direct check is not configured. Add GOOGLE_SERVICE_ACCOUNT_JSON (or GOOGLE_SERVICE_ACCOUNT_FILE) and GOOGLE_CALENDAR_ID in Secrets.';
    lastCalendarCheck = { status: 'Not configured', checkedAt, error: msg };
    return { status: 'Not configured', checked_at: checkedAt, message: msg };
  }

  if (!calendarId) {
    let hint = '';
    try {
      const creds = loadServiceAccountCreds();
      hint = ` Share your calendar with ${creds.client_email} after adding it.`;
    } catch {
      // ignore credential parsing error in hint
    }
    const msg = `GOOGLE_CALENDAR_ID is not set in server Secrets.${hint}`;
    lastCalendarCheck = { status: 'Not configured', checkedAt, error: msg };
    return { status: 'Not configured', checked_at: checkedAt, message: msg };
  }

  const start = Date.now();
  try {
    const token = await getGoogleAccessToken(CALENDAR_SCOPE);
    const url = `https://www.googleapis.com/calendar/v3/calendars/${encodeURIComponent(calendarId)}`;
    const res = await fetchCalendarWithTimeout(url, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const body = await res.text();
    const latencyMs = Date.now() - start;

    if (!res.ok) {
      const errMsg = extractCalendarApiError(res.status, body);
      lastCalendarCheck = { status: 'Connection error', checkedAt, latencyMs, error: errMsg };
      return { status: 'Connection error', checked_at: checkedAt, latency_ms: latencyMs, message: errMsg };
    }

    const data = JSON.parse(body) as { summary?: string; timeZone?: string };
    const summaryLabel = data.summary || getMaskedCalendarId();
    lastCalendarCheck = {
      status: 'Connected',
      checkedAt,
      latencyMs,
      summary: summaryLabel,
    };
    return {
      status: 'Connected',
      checked_at: checkedAt,
      latency_ms: latencyMs,
      message: `Connected to Google Calendar "${summaryLabel}"${data.timeZone ? ` (${data.timeZone})` : ''} in ${latencyMs}ms.`,
    };
  } catch (err) {
    const latencyMs = Date.now() - start;
    const errMsg = err instanceof Error ? err.message : 'Unable to reach Google Calendar API.';
    lastCalendarCheck = { status: 'Connection error', checkedAt, latencyMs, error: errMsg };
    return { status: 'Connection error', checked_at: checkedAt, latency_ms: latencyMs, message: errMsg };
  }
}

export interface CalendarBusyWindow {
  start: string;
  end: string;
}

export async function checkCalendarFreeBusy(
  startIso: string,
  endIso: string,
  timezone: string
): Promise<{
  ok: boolean;
  busy: CalendarBusyWindow[];
  error?: string;
}> {
  const calendarId = getCalendarId();
  if (!isCalendarConfigured() || !calendarId) {
    return { ok: false, busy: [], error: 'Google Calendar is not configured directly.' };
  }

  try {
    const token = await getGoogleAccessToken(CALENDAR_SCOPE);
    const res = await fetchCalendarWithTimeout('https://www.googleapis.com/calendar/v3/freeBusy', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        timeMin: startIso,
        timeMax: endIso,
        timeZone: timezone || 'UTC',
        items: [{ id: calendarId }],
      }),
    });
    const body = await res.text();
    if (!res.ok) {
      return { ok: false, busy: [], error: extractCalendarApiError(res.status, body) };
    }
    const parsed = JSON.parse(body) as {
      calendars?: Record<string, { busy?: CalendarBusyWindow[]; errors?: Array<{ reason?: string }> }>;
    };
    const calEntry = parsed.calendars?.[calendarId];
    if (calEntry?.errors && calEntry.errors.length > 0) {
      return {
        ok: false,
        busy: [],
        error: `Calendar freeBusy error: ${calEntry.errors[0]?.reason || 'unknown'}.`,
      };
    }
    return { ok: true, busy: calEntry?.busy || [] };
  } catch (err) {
    return {
      ok: false,
      busy: [],
      error: err instanceof Error ? err.message : 'Google Calendar freeBusy check failed.',
    };
  }
}
