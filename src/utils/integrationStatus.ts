import { formatDateTime } from './date.ts';

/**
 * Single source of truth for integration status (Step 4).
 *
 * Every surface — top status pill, Integrations page, Settings, AI
 * Assistant, and every action form/button — derives from the model in
 * this file (frontend) and from the server list built with the same
 * vocabulary and derivation rules (server/n8nService.ts).
 *
 * Truthful vocabulary only:
 * - "Demo Mode"        public demo; simulated, no live connection checked
 * - "Connected"        live, and only after a successful health check/probe
 * - "Not configured"   live, required configuration is missing
 * - "Checking…"        live, configured but no successful check yet
 *                      (or a check is currently running)
 * - "Connection error" live, configured but the last check failed
 *
 * "Connected" is never claimed merely because an env var/URL exists.
 */

export type IntegrationStatus =
  | 'Demo Mode'
  | 'Connected'
  | 'Not configured'
  | 'Checking…'
  | 'Not checked'
  | 'Via n8n'
  | 'Connection error';

export interface IntegrationState {
  id: string;
  name: string;
  description: string;
  status: IntegrationStatus;
  /** ISO time of the last successful live check; null when never checked. */
  last_checked_at: string | null;
  config_summary: string;
  supports_test: boolean;
  configured?: boolean;
  latency_ms?: number;
  last_error?: string;
}

/** Canonical integration list shared by demo and live modes. */
export const INTEGRATION_DEFINITIONS: Array<{
  id: string;
  name: string;
  description: string;
  supports_test: boolean;
  demo_summary: string;
}> = [
  {
    id: 'google_sheets',
    name: 'Google Sheets',
    description: 'Rate card, clients, quotes, and bookings records.',
    supports_test: true,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'n8n_mcp_client',
    name: 'n8n',
    description: 'Workflow automation for quote, email, and calendar actions.',
    supports_test: true,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'gmail',
    name: 'Gmail',
    description: 'Proposal email delivery after your confirmation.',
    supports_test: false,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'google_calendar',
    name: 'Google Calendar',
    description: 'Kickoff call availability and event scheduling.',
    supports_test: true,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'gemini',
    name: 'AI provider',
    description: 'AI model behind the assistant and automations.',
    supports_test: false,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'google_docs',
    name: 'Google Docs',
    description: 'Template-based proposal document generation.',
    supports_test: false,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
  {
    id: 'tavily',
    name: 'Tavily Market Research',
    description: 'Market rate benchmarking for pricing adjustments.',
    supports_test: false,
    demo_summary: 'Simulated in demo — no live connection is checked or called.',
  },
];

export const DEMO_SIMULATED_WORDING =
  'Simulated in demo — no live connection is checked or called.';

/** Demo list: every integration is Demo Mode with no fabricated check time. */
export function createDemoIntegrations(): IntegrationState[] {
  return INTEGRATION_DEFINITIONS.map((def) => ({
    id: def.id,
    name: def.name,
    description: def.description,
    status: 'Demo Mode' as const,
    last_checked_at: null,
    config_summary: def.demo_summary,
    supports_test: def.supports_test,
    configured: false,
  }));
}

/** Live placeholder while the status request is in flight. */
export function createCheckingIntegrations(): IntegrationState[] {
  return INTEGRATION_DEFINITIONS.map((def) => ({
    id: def.id,
    name: def.name,
    description: def.description,
    status: 'Checking…' as const,
    last_checked_at: null,
    config_summary: 'Checking connection status…',
    supports_test: def.supports_test,
  }));
}

/** Live placeholder when the status request itself failed. */
export function createConnectionErrorIntegrations(message: string): IntegrationState[] {
  return INTEGRATION_DEFINITIONS.map((def) => ({
    id: def.id,
    name: def.name,
    description: def.description,
    status: 'Connection error' as const,
    last_checked_at: null,
    config_summary: 'Could not load integration status.',
    supports_test: def.supports_test,
    last_error: message,
  }));
}

/**
 * Derive a truthful status from configuration + last probe outcome.
 * Connected requires a successful probe; a failed probe is a
 * Connection error; configured-but-never-checked is Checking….
 */
export function deriveIntegrationStatus(input: {
  demo?: boolean;
  configured: boolean;
  checking?: boolean;
  lastCheck?: { ok: boolean; checkedAt: string | null } | null;
}): IntegrationStatus {
  if (input.demo) return 'Demo Mode';
  if (!input.configured) return 'Not configured';
  if (input.checking) return 'Checking…';
  if (input.lastCheck && input.lastCheck.checkedAt) {
    return input.lastCheck.ok ? 'Connected' : 'Connection error';
  }
  return 'Checking…';
}

/** Map any legacy/server status string onto the truthful vocabulary. */
export function normalizeIntegrationStatus(raw: unknown): IntegrationStatus {
  switch (raw) {
    case 'Demo Mode':
      return 'Demo Mode';
    case 'Connected':
      return 'Connected';
    case 'Not configured':
      return 'Not configured';
    case 'Checking…':
      return 'Checking…';
    case 'Not checked':
      // Configured but not yet verified — never claim Connected.
      return 'Not checked';
    case 'Via n8n':
      return 'Via n8n';
    case 'Connection error':
      return 'Connection error';
    default:
      return 'Checking…';
  }
}

/** Normalize a server-provided list onto the canonical definitions. */
export function normalizeIntegrations(raw: unknown): IntegrationState[] {
  const list = Array.isArray(raw) ? (raw as Array<Record<string, unknown>>) : [];
  const byId = new Map(list.map((item) => [String(item.id), item]));
  return INTEGRATION_DEFINITIONS.map((def) => {
    const item = byId.get(def.id);
    if (!item) {
      return {
        id: def.id,
        name: def.name,
        description: def.description,
        status: 'Checking…' as const,
        last_checked_at: null,
        config_summary: 'Checking connection status…',
        supports_test: def.supports_test,
      };
    }
    const status = normalizeIntegrationStatus(item.status);
    return {
      id: def.id,
      name: def.name,
      description: def.description,
      status,
      // A check time is only meaningful after a successful live check.
      last_checked_at:
        status === 'Connected' && typeof item.last_checked_at === 'string'
          ? item.last_checked_at
          : null,
      config_summary:
        typeof item.config_summary === 'string' && item.config_summary
          ? item.config_summary
          : def.demo_summary,
      supports_test: def.supports_test,
      configured: typeof item.configured === 'boolean' ? item.configured : undefined,
      latency_ms: typeof item.latency_ms === 'number' ? item.latency_ms : undefined,
      last_error: typeof item.last_error === 'string' ? item.last_error : undefined,
    };
  });
}

/**
 * Honest last-checked label.
 * Demo never fabricates a live check time; never-checked live
 * integrations say so and are never shown as Connected.
 */
export function lastCheckedLabel(integration: IntegrationState): string {
  if (integration.status === 'Demo Mode') return DEMO_SIMULATED_WORDING;
  if (integration.status === 'Connected' && integration.last_checked_at) {
    return `Last checked ${formatDateTime(integration.last_checked_at)}`;
  }
  if (integration.status === 'Not configured') return 'Not checked yet';
  if (integration.status === 'Connection error') return 'Last check failed';
  return 'Not checked yet';
}

export interface LiveActionGate {
  allowed: boolean;
  status: IntegrationStatus;
  /** Plain explanation shown when the live action is disabled. */
  reason: string | null;
}

const GATE_REASONS: Record<string, { notConfigured: string; connectionError: string }> = {
  gmail: {
    notConfigured: 'Connect Gmail in Integrations to send email.',
    connectionError:
      'Gmail connection failed — test it in Integrations before sending email.',
  },
  google_calendar: {
    notConfigured: 'Connect Google Calendar in Integrations to create calendar events.',
    connectionError:
      'Google Calendar connection failed — test it in Integrations before creating events.',
  },
  google_sheets: {
    notConfigured: 'Connect Google Sheets in Integrations to sync records.',
    connectionError:
      'Google Sheets connection failed — test it in Integrations before syncing.',
  },
  n8n_mcp_client: {
    notConfigured: 'Connect n8n in Integrations to run workflow actions.',
    connectionError: 'n8n connection failed — test it in Integrations before running actions.',
  },
  google_docs: {
    notConfigured: 'Connect Google Docs in Integrations to generate proposal documents.',
    connectionError:
      'Google Docs connection failed — test it in Integrations before generating documents.',
  },
  gemini: {
    notConfigured: 'Connect the AI provider in Integrations to use the assistant.',
    connectionError:
      'AI provider connection failed — test it in Integrations before using the assistant.',
  },
  tavily: {
    notConfigured: 'Connect Tavily Market Research in Integrations to run market research.',
    connectionError:
      'Tavily connection failed — test it in Integrations before running market research.',
  },
};

/**
 * Gate a live external action on the shared status model.
 * Not configured / Connection error disable the action with a plain
 * explanation. Connected, and Checking… (configured, awaiting its
 * first successful check — the action itself is explicitly confirmed
 * and its real result is what gets reported), may proceed.
 */
export function liveActionGate(
  integrations: IntegrationState[],
  integrationId: string
): LiveActionGate {
  const integration = integrations.find((i) => i.id === integrationId);
  const status = integration?.status ?? 'Checking…';
  const reasons = GATE_REASONS[integrationId];
  if (status === 'Not configured') {
    return {
      allowed: false,
      status,
      reason: reasons?.notConfigured ?? 'Connect this integration in Integrations first.',
    };
  }
  if (status === 'Connection error') {
    return {
      allowed: false,
      status,
      reason:
        reasons?.connectionError ??
        'This integration connection failed — test it in Integrations first.',
    };
  }
  return { allowed: true, status, reason: null };
}

export function getIntegration(
  integrations: IntegrationState[],
  integrationId: string
): IntegrationState | undefined {
  return integrations.find((i) => i.id === integrationId);
}
