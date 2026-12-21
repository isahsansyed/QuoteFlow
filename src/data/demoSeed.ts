import type {
  AuditEntry,
  ClientRecord,
  PortalSettings,
  RateCardService,
} from '../types';
import { syncHighWaterMarks, type IdHighWaterMarks } from '../utils/ids';

export interface BaseQuoteStored {
  quote_id: string;
  created_at: string;
  client_id: string;
  service_id: string;
  units: number;
  discount_pct: number;
  market_adj_usd: number;
  subtotal_usd: number;
  tax_usd: number;
  total_usd: number;
  status: 'Draft' | 'Sent' | 'Approved';
  valid_until: string;
  doc_url: string;
  notes: string;
  market_notes?: string;
  sent_at?: string;
  approved_at?: string;
  execution_mode: 'demo' | 'n8n_live';
}

export interface BaseBookingStored {
  booking_id: string;
  quote_id: string;
  client_id: string;
  calendar_event_id: string;
  start_iso: string;
  end_iso: string;
  timezone: string;
  meeting_type: string;
  status: 'Confirmed' | 'Pending' | 'Cancelled';
  deposit_paid: boolean;
  notes: string;
  created_at: string;
  execution_mode: 'demo' | 'n8n_live';
}

export interface StoredDemoState {
  version: 1;
  services: RateCardService[];
  clients: ClientRecord[];
  quotes: BaseQuoteStored[];
  bookings: BaseBookingStored[];
  settings: PortalSettings;
  auditLogs: AuditEntry[];
  idHighWater?: IdHighWaterMarks;
}

const BUNDLED_SERVICES: RateCardService[] = [
  {
    service_id: 'SRV-01',
    service_name: 'Full-Stack Web MVP',
    category: 'Development',
    unit: 'project',
    base_rate_usd: 2400,
    min_units: 1,
    tax_rate_pct: 10,
    default_duration_hrs: 40,
    active: true,
  },
  {
    service_id: 'SRV-02',
    service_name: 'AI Automation Workflow (n8n/MCP)',
    category: 'Automation',
    unit: 'project',
    base_rate_usd: 1200,
    min_units: 1,
    tax_rate_pct: 10,
    default_duration_hrs: 16,
    active: true,
  },
  {
    service_id: 'SRV-03',
    service_name: 'UI/UX Design System',
    category: 'Design',
    unit: 'screen_pack',
    base_rate_usd: 650,
    min_units: 1,
    tax_rate_pct: 10,
    default_duration_hrs: 12,
    active: true,
  },
  {
    service_id: 'SRV-04',
    service_name: 'API & Database Audit',
    category: 'Consulting',
    unit: 'hour',
    base_rate_usd: 95,
    min_units: 2,
    tax_rate_pct: 10,
    default_duration_hrs: 4,
    active: true,
  },
  {
    service_id: 'SRV-05',
    service_name: 'Monthly Retainer Support',
    category: 'Support',
    unit: 'month',
    base_rate_usd: 800,
    min_units: 1,
    tax_rate_pct: 10,
    default_duration_hrs: 10,
    active: true,
  },
  {
    service_id: 'SRV-06',
    service_name: 'Legacy Monolith Migration Plan',
    category: 'Consulting',
    unit: 'project',
    base_rate_usd: 1850,
    min_units: 1,
    tax_rate_pct: 10,
    default_duration_hrs: 24,
    active: false,
  },
];

const BUNDLED_CLIENTS: ClientRecord[] = [
  {
    client_id: 'CLI-001',
    full_name: 'Elena Rostova',
    company: 'Northstar Logistics',
    email: 'elena@northstarlogistics.example',
    phone: '+1 (415) 555-0142',
    timezone: 'America/Los_Angeles',
    preferred_currency: 'USD',
    status: 'Active',
    notes: 'Priority Q4 workflow automation partner. Prefers weekly async summaries.',
    created_at: '2026-09-14T15:30:00.000Z',
  },
  {
    client_id: 'CLI-002',
    full_name: 'Marcus Chen',
    company: 'Veridian Health Systems',
    email: 'm.chen@veridianhealth.example',
    phone: '+1 (212) 555-0198',
    timezone: 'America/New_York',
    preferred_currency: 'USD',
    status: 'Active',
    notes: 'Requires SOC-2 aligned architecture review before milestone sign-off.',
    created_at: '2026-10-03T11:15:00.000Z',
  },
  {
    client_id: 'CLI-003',
    full_name: 'Hannah Lindqvist',
    company: 'Klara Studio AB',
    email: 'hannah@klarastudio.example',
    phone: '+46 8 555 0134',
    timezone: 'Europe/Stockholm',
    preferred_currency: 'EUR',
    status: 'Lead',
    notes: 'Requested UI/UX Design System scope for B2B client portal redesign.',
    created_at: '2026-11-11T09:05:00.000Z',
  },
  {
    client_id: 'CLI-004',
    full_name: 'Devon Brooks',
    company: 'Cinder Analytics',
    email: 'devon@cinderanalytics.example',
    phone: '+1 (512) 555-0171',
    timezone: 'America/Chicago',
    preferred_currency: 'USD',
    status: 'Active',
    notes: 'Monthly retainer account for API monitoring and n8n maintenance.',
    created_at: '2026-11-24T17:40:00.000Z',
  },
  {
    client_id: 'CLI-005',
    full_name: 'Priya Nair',
    company: 'Solstice Commerce',
    email: 'priya@solsticecommerce.example',
    phone: '+44 20 7946 0182',
    timezone: 'Europe/London',
    preferred_currency: 'GBP',
    status: 'Lead',
    notes: 'Exploring Full-Stack Web MVP for vendor onboarding portal.',
    created_at: '2026-12-08T13:20:00.000Z',
  },
];

const BUNDLED_QUOTES: BaseQuoteStored[] = [
  {
    quote_id: 'QT-2026-001',
    created_at: '2026-09-18T14:00:00.000Z',
    client_id: 'CLI-001',
    service_id: 'SRV-02',
    units: 2,
    discount_pct: 5,
    market_adj_usd: 150,
    subtotal_usd: 2422.5,
    tax_usd: 242.25,
    total_usd: 2664.75,
    status: 'Approved',
    valid_until: '2026-10-18',
    doc_url: '',
    notes: 'Two end-to-end n8n MCP client/server intake workflows with Sheets sync.',
    sent_at: '2026-09-19T10:00:00.000Z',
    approved_at: '2026-09-22T16:45:00.000Z',
    execution_mode: 'demo',
  },
  {
    quote_id: 'QT-2026-002',
    created_at: '2026-10-12T10:30:00.000Z',
    client_id: 'CLI-002',
    service_id: 'SRV-01',
    units: 1,
    discount_pct: 0,
    market_adj_usd: 350,
    subtotal_usd: 2750,
    tax_usd: 275,
    total_usd: 3025,
    status: 'Approved',
    valid_until: '2026-11-12',
    doc_url: '',
    notes: 'Full-Stack clinical scheduling MVP with FastAPI proxy and role audit logs.',
    sent_at: '2026-10-13T09:00:00.000Z',
    approved_at: '2026-10-16T18:20:00.000Z',
    execution_mode: 'demo',
  },
  {
    quote_id: 'QT-2026-003',
    created_at: '2026-11-04T16:15:00.000Z',
    client_id: 'CLI-004',
    service_id: 'SRV-05',
    units: 3,
    discount_pct: 10,
    market_adj_usd: 0,
    subtotal_usd: 2160,
    tax_usd: 216,
    total_usd: 2376,
    status: 'Approved',
    valid_until: '2026-12-04',
    doc_url: '',
    notes: 'Quarterly retainer package (3 months) with 10% prepaid commitment discount.',
    sent_at: '2026-11-05T11:10:00.000Z',
    approved_at: '2026-11-07T14:30:00.000Z',
    execution_mode: 'demo',
  },
  {
    quote_id: 'QT-2026-004',
    created_at: '2026-11-19T12:00:00.000Z',
    client_id: 'CLI-003',
    service_id: 'SRV-03',
    units: 2,
    discount_pct: 0,
    market_adj_usd: 100,
    subtotal_usd: 1400,
    tax_usd: 140,
    total_usd: 1540,
    status: 'Sent',
    valid_until: '2026-12-10',
    doc_url: '',
    notes: '2 screen packs covering dark/light design tokens and component library.',
    sent_at: '2026-11-20T08:45:00.000Z',
    execution_mode: 'demo',
  },
  {
    quote_id: 'QT-2026-005',
    created_at: '2026-12-09T15:20:00.000Z',
    client_id: 'CLI-005',
    service_id: 'SRV-01',
    units: 1,
    discount_pct: 5,
    market_adj_usd: 200,
    subtotal_usd: 2470,
    tax_usd: 247,
    total_usd: 2717,
    status: 'Sent',
    valid_until: '2027-01-08',
    doc_url: '',
    notes: 'Vendor onboarding MVP with quote calculator and automated email flow.',
    sent_at: '2026-12-10T11:00:00.000Z',
    execution_mode: 'demo',
  },
  {
    quote_id: 'QT-2026-006',
    created_at: '2026-12-17T09:45:00.000Z',
    client_id: 'CLI-002',
    service_id: 'SRV-04',
    units: 6,
    discount_pct: 0,
    market_adj_usd: 0,
    subtotal_usd: 570,
    tax_usd: 57,
    total_usd: 627,
    status: 'Draft',
    valid_until: '2027-01-16',
    doc_url: '',
    notes: '6-hour PostgreSQL query indexing and REST API latency audit.',
    execution_mode: 'demo',
  },
];

const BUNDLED_BOOKINGS: BaseBookingStored[] = [
  {
    booking_id: 'BK-2026-001',
    quote_id: 'QT-2026-001',
    client_id: 'CLI-001',
    calendar_event_id: 'demo_evt_901a4f',
    start_iso: '2026-12-22T17:00:00.000Z',
    end_iso: '2026-12-22T18:00:00.000Z',
    timezone: 'America/Los_Angeles',
    meeting_type: 'Northstar Logistics — Project Kickoff',
    status: 'Confirmed',
    deposit_paid: true,
    notes: 'Review n8n MCP credentials and Sheets schema mapping.',
    created_at: '2026-12-14T16:10:00.000Z',
    execution_mode: 'demo',
  },
  {
    booking_id: 'BK-2026-002',
    quote_id: 'QT-2026-005',
    client_id: 'CLI-005',
    calendar_event_id: 'demo_evt_482c1d',
    start_iso: '2026-12-24T14:00:00.000Z',
    end_iso: '2026-12-24T14:45:00.000Z',
    timezone: 'Europe/London',
    meeting_type: 'Solstice Commerce — Scope Walkthrough',
    status: 'Pending',
    deposit_paid: false,
    notes: 'Walk through MVP milestones and confirm final pricing.',
    created_at: '2026-12-16T11:30:00.000Z',
    execution_mode: 'demo',
  },
  {
    booking_id: 'BK-2026-003',
    quote_id: 'QT-2026-003',
    client_id: 'CLI-004',
    calendar_event_id: 'demo_evt_773b2e',
    start_iso: '2026-12-29T16:30:00.000Z',
    end_iso: '2026-12-29T17:15:00.000Z',
    timezone: 'America/Chicago',
    meeting_type: 'Cinder Analytics — Monthly Architecture Sync',
    status: 'Confirmed',
    deposit_paid: true,
    notes: 'Review Q1 API throughput metrics and upcoming automation tasks.',
    created_at: '2026-12-18T10:05:00.000Z',
    execution_mode: 'demo',
  },
];

const BUNDLED_SETTINGS: PortalSettings = {
  general: {
    app_name: 'QuoteFlow',
    default_currency: 'USD',
    default_timezone: 'America/New_York',
    default_quote_validity_days: 30,
    show_tax_breakdown: true,
  },
  quotes: {
    default_discount_pct: 0,
    currency_locale: 'en-US',
    auto_flag_expired: true,
    max_positive_market_adj_usd: 10000,
    max_negative_market_adj_usd: -5000,
  },
  ai: {
    assistant_enabled: true,
    persist_session_in_browser: true,
    allow_drawer_shortcut: true,
  },
  security: {
    admin_key_enforced: false,
    rate_limit_max_per_min: 120,
    require_email_confirmation: true,
    require_booking_confirmation: true,
    audit_logging_enabled: true,
  },
};

export type DemoIntegrationItem = {
  id: string;
  name: string;
  description: string;
  status: 'Demo Mode';
  last_checked_at: string;
  config_summary: string;
  supports_test: boolean;
};

export function createBundledDemoIntegrations(): DemoIntegrationItem[] {
  const checkedAt = new Date().toISOString();
  return [
    {
      id: 'google_sheets',
      name: 'Google Sheets',
      description: 'Rate Card, Clients, Quotes, and Bookings Ledger',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Isolated in-browser sample session (no live spreadsheet access)',
      supports_test: true,
    },
    {
      id: 'n8n_mcp_client',
      name: 'n8n AI Agent Webhook',
      description: 'Server-side workflow automation & AI Assistant',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Local demo assistant active (external webhooks disabled)',
      supports_test: true,
    },
    {
      id: 'gmail',
      name: 'Gmail Proposal Delivery',
      description: 'Itemized proposal email delivery after confirmation',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Simulation preview modal only (no email ever sent)',
      supports_test: false,
    },
    {
      id: 'google_calendar',
      name: 'Google Calendar',
      description: 'Kickoff call availability & event scheduling',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Simulated session bookings (no live calendar events created)',
      supports_test: true,
    },
    {
      id: 'tavily_research',
      name: 'Tavily Market Research',
      description: 'Live market rate benchmarking via n8n',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Simulated sample benchmark ranges in demo mode',
      supports_test: false,
    },
    {
      id: 'google_docs',
      name: 'Google Docs Proposals',
      description: 'Optional template-based proposal doc generation',
      status: 'Demo Mode',
      last_checked_at: checkedAt,
      config_summary: 'Disabled in public demo mode (no external URLs generated)',
      supports_test: false,
    },
  ];
}

export function createBundledDemoSeed(): StoredDemoState {
  const services = BUNDLED_SERVICES.map((s) => ({ ...s }));
  const clients = BUNDLED_CLIENTS.map((c) => ({ ...c }));
  const quotes = BUNDLED_QUOTES.map((q) => ({ ...q }));
  const bookings = BUNDLED_BOOKINGS.map((b) => ({ ...b }));
  const settings: PortalSettings = {
    general: { ...BUNDLED_SETTINGS.general },
    quotes: { ...BUNDLED_SETTINGS.quotes },
    ai: { ...BUNDLED_SETTINGS.ai },
    security: { ...BUNDLED_SETTINGS.security },
  };
  const auditLogs: AuditEntry[] = [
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
  ];

  const idHighWater = syncHighWaterMarks(null, {
    services: services.map((s) => s.service_id),
    clients: clients.map((c) => c.client_id),
    quotes: quotes.map((q) => q.quote_id),
    bookings: bookings.map((b) => b.booking_id),
  });

  return {
    version: 1,
    services,
    clients,
    quotes,
    bookings,
    settings,
    auditLogs,
    idHighWater,
  };
}
