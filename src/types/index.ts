export type DataMode = 'live' | 'demo';

export interface RateCardService {
  service_id: string;
  service_name: string;
  category: string;
  unit: string;
  base_rate_usd: number;
  min_units: number;
  tax_rate_pct: number;
  default_duration_hrs: number;
  active: boolean;
}

export interface ClientRecord {
  client_id: string;
  full_name: string;
  company: string;
  email: string;
  phone: string;
  timezone: string;
  preferred_currency: string;
  status: 'Active' | 'Lead';
  notes: string;
  created_at: string;
  quotes_count?: number;
  bookings_count?: number;
}

export interface QuoteRecord {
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
  client_name: string;
  client_company: string;
  client_email: string;
  service_name: string;
  service_unit: string;
  base_rate_usd: number;
  tax_rate_pct: number;
  is_expired: boolean;
  booking_id: string | null;
}

export interface BookingRecord {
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
  client_name: string;
  client_company: string;
  client_email: string;
  quote_total_usd: number | null;
  quote_status: string | null;
}

export interface QuoteCalculationResult {
  base_rate_usd: number;
  units: number;
  base_amount_usd: number;
  market_adj_usd: number;
  gross_usd: number;
  discount_pct: number;
  discount_amt_usd: number;
  subtotal_usd: number;
  tax_rate_pct: number;
  tax_usd: number;
  total_usd: number;
}

export interface MarketResearchResult {
  ok: boolean;
  service_id: string;
  service_name: string;
  base_rate_usd: number;
  market_rate_range: string;
  summary: string;
  findings: string[];
  sources: Array<{ title: string; url: string }>;
  suggested_market_adj_usd: number;
  researched_at: string;
  source_mode: 'n8n_tavily_live' | 'unavailable';
  raw_reply?: string;
}

export interface IntegrationState {
  id: string;
  name: string;
  description: string;
  status: 'Connected' | 'Disconnected' | 'Error' | 'Not Configured' | 'Demo Mode' | 'Unknown';
  last_checked_at: string | null;
  config_summary: string;
  supports_test: boolean;
  latency_ms?: number;
  last_error?: string;
}

export interface DashboardSummary {
  active_services: number;
  total_services: number;
  total_clients: number;
  total_quotes: number;
  quotes_sent: number;
  approved_quotes: number;
  upcoming_bookings: number;
  approved_revenue_usd: number;
}

export interface MonthlyPerformancePoint {
  month: string;
  created: number;
  sent: number;
  approved: number;
  revenue_usd: number;
}

export interface ActivityEvent {
  id: string;
  type: 'client_added' | 'quote_created' | 'quote_sent' | 'quote_approved' | 'booking_confirmed';
  title: string;
  detail: string;
  timestamp: string;
  resource_id: string;
  route: string;
}

export interface PortalSettings {
  general: {
    app_name: string;
    default_currency: string;
    default_timezone: string;
    default_quote_validity_days: number;
    show_tax_breakdown: boolean;
  };
  quotes: {
    default_discount_pct: number;
    currency_locale: string;
    auto_flag_expired: boolean;
    max_positive_market_adj_usd: number;
    max_negative_market_adj_usd: number;
  };
  ai: {
    assistant_enabled: boolean;
    persist_session_in_browser: boolean;
    allow_drawer_shortcut: boolean;
  };
  security: {
    admin_key_enforced: boolean;
    rate_limit_max_per_min: number;
    require_email_confirmation: boolean;
    require_booking_confirmation: boolean;
    audit_logging_enabled: boolean;
  };
}

export interface AuditEntry {
  id: string;
  timestamp: string;
  action: string;
  resource_type: string;
  resource_id: string;
  status: 'success' | 'rejected' | 'error';
  mode: 'live' | 'demo';
  summary: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'error';
  content: string;
  timestamp: string;
  latency_ms?: number;
  failedPrompt?: string;
}
