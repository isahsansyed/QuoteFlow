import {
  getSeedSnapshot,
  type BookingRecord,
  type ClientRecord,
  type QuoteRecord,
  type RateCardService,
} from './store.ts';
import {
  formatDate,
  formatDateTime,
  getTimestamp,
  isDateExpired,
} from '../src/utils/date.ts';

export interface SnapshotQuote extends Partial<QuoteRecord> {
  quote_id: string;
  client_name?: string;
  client_company?: string;
  client_email?: string;
  service_name?: string;
  service_unit?: string;
  base_rate_usd?: number;
  tax_rate_pct?: number;
  is_expired?: boolean;
}

export interface SnapshotBooking extends Partial<BookingRecord> {
  booking_id: string;
  quote_id: string;
  client_name?: string;
  client_email?: string;
}

export interface DemoSnapshotInput {
  services?: RateCardService[];
  clients?: ClientRecord[];
  quotes?: SnapshotQuote[];
  bookings?: SnapshotBooking[];
}

function toFiniteNumber(val: unknown): number | null {
  if (val === null || val === undefined || val === '') return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function fmtUsd(amount: unknown): string {
  const n = toFiniteNumber(amount);
  const safe = n === null ? 0 : n;
  return `$${safe.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function roundMoney(value: number): number {
  return Math.round(value * 100) / 100;
}

function nonEmpty(val: unknown): string | undefined {
  if (typeof val !== 'string') return undefined;
  const trimmed = val.trim();
  if (!trimmed || trimmed.toLowerCase() === 'undefined' || trimmed.toLowerCase() === 'null') {
    return undefined;
  }
  return trimmed;
}

function sanitizeArray<T>(input: unknown, fallback: T[], maxItems = 100): T[] {
  if (!Array.isArray(input) || input.length === 0) return fallback;
  return input.slice(0, maxItems) as T[];
}

function safeSnapshot(raw?: DemoSnapshotInput) {
  const seed = getSeedSnapshot();
  return {
    services: sanitizeArray<RateCardService>(raw?.services, seed.services, 60),
    clients: sanitizeArray<ClientRecord>(raw?.clients, seed.clients, 100),
    quotes: sanitizeArray<SnapshotQuote>(raw?.quotes, seed.quotes, 150),
    bookings: Array.isArray(raw?.bookings)
      ? (raw.bookings.slice(0, 100) as SnapshotBooking[])
      : (seed.bookings as SnapshotBooking[]),
  };
}

interface ResolvedClient {
  client_id: string;
  full_name: string;
  company: string;
  email: string;
}

interface ResolvedService {
  service_id: string;
  service_name: string;
  unit: string;
  base_rate_usd: number;
  tax_rate_pct: number;
}

interface ResolvedQuoteMoney {
  units: number;
  subtotal: number;
  tax: number;
  total: number;
  taxRatePct: number;
}

function resolveClientForQuote(
  quote: SnapshotQuote,
  clientMap: Map<string, ClientRecord>,
  clients: ClientRecord[]
): ResolvedClient {
  const byId = quote.client_id ? clientMap.get(quote.client_id) : undefined;
  if (byId) {
    return {
      client_id: byId.client_id,
      full_name: nonEmpty(byId.full_name) || nonEmpty(quote.client_name) || 'Client',
      company: nonEmpty(byId.company) || nonEmpty(quote.client_company) || '',
      email: nonEmpty(byId.email) || nonEmpty(quote.client_email) || 'client@example',
    };
  }

  const targetName = nonEmpty(quote.client_name)?.toLowerCase();
  const targetEmail = nonEmpty(quote.client_email)?.toLowerCase();
  const byMeta = clients.find(
    (c) =>
      (targetEmail && c.email.toLowerCase() === targetEmail) ||
      (targetName && c.full_name.toLowerCase() === targetName)
  );
  if (byMeta) {
    return {
      client_id: byMeta.client_id,
      full_name: nonEmpty(byMeta.full_name) || 'Client',
      company: nonEmpty(byMeta.company) || '',
      email: nonEmpty(byMeta.email) || 'client@example',
    };
  }

  return {
    client_id: nonEmpty(quote.client_id) || 'CLI',
    full_name: nonEmpty(quote.client_name) || nonEmpty(quote.client_id) || 'Client',
    company: nonEmpty(quote.client_company) || '',
    email: nonEmpty(quote.client_email) || 'client@example',
  };
}

function resolveServiceForQuote(
  quote: SnapshotQuote,
  serviceMap: Map<string, RateCardService>,
  services: RateCardService[]
): ResolvedService {
  const byId = quote.service_id ? serviceMap.get(quote.service_id) : undefined;
  if (byId) {
    return {
      service_id: byId.service_id,
      service_name: nonEmpty(byId.service_name) || nonEmpty(quote.service_name) || 'Service',
      unit: nonEmpty(byId.unit) || nonEmpty(quote.service_unit) || 'unit',
      base_rate_usd: toFiniteNumber(byId.base_rate_usd) ?? toFiniteNumber(quote.base_rate_usd) ?? 0,
      tax_rate_pct: toFiniteNumber(byId.tax_rate_pct) ?? toFiniteNumber(quote.tax_rate_pct) ?? 10,
    };
  }

  const targetName = nonEmpty(quote.service_name)?.toLowerCase();
  const byName = targetName
    ? services.find((s) => s.service_name.toLowerCase() === targetName)
    : undefined;
  if (byName) {
    return {
      service_id: byName.service_id,
      service_name: nonEmpty(byName.service_name) || 'Service',
      unit: nonEmpty(byName.unit) || nonEmpty(quote.service_unit) || 'unit',
      base_rate_usd: toFiniteNumber(byName.base_rate_usd) ?? toFiniteNumber(quote.base_rate_usd) ?? 0,
      tax_rate_pct: toFiniteNumber(byName.tax_rate_pct) ?? toFiniteNumber(quote.tax_rate_pct) ?? 10,
    };
  }

  return {
    service_id: nonEmpty(quote.service_id) || 'SRV',
    service_name: nonEmpty(quote.service_name) || nonEmpty(quote.service_id) || 'Custom Service',
    unit: nonEmpty(quote.service_unit) || 'unit',
    base_rate_usd: toFiniteNumber(quote.base_rate_usd) ?? 0,
    tax_rate_pct: toFiniteNumber(quote.tax_rate_pct) ?? 10,
  };
}

function resolveQuoteMoney(quote: SnapshotQuote, service: ResolvedService): ResolvedQuoteMoney {
  const unitsRaw = toFiniteNumber(quote.units);
  const units = unitsRaw !== null && unitsRaw > 0 ? unitsRaw : 1;
  const taxRateRaw = toFiniteNumber(quote.tax_rate_pct);
  const taxRatePct = taxRateRaw !== null && taxRateRaw >= 0 ? taxRateRaw : service.tax_rate_pct;

  let subtotal = toFiniteNumber(quote.subtotal_usd);
  let tax = toFiniteNumber(quote.tax_usd);
  let total = toFiniteNumber(quote.total_usd);

  // If total is positive but subtotal/tax were omitted or 0, derive cleanly from total & tax rate.
  if (total !== null && total > 0 && (subtotal === null || subtotal <= 0)) {
    const divisor = 1 + taxRatePct / 100;
    subtotal = roundMoney(divisor > 0 ? total / divisor : total);
    tax = roundMoney(total - subtotal);
  } else if (subtotal !== null && subtotal > 0) {
    if (tax === null) {
      tax = roundMoney(subtotal * (taxRatePct / 100));
    }
    if (total === null || total <= 0) {
      total = roundMoney(subtotal + tax);
    }
  } else if (service.base_rate_usd > 0) {
    const discountPct = toFiniteNumber(quote.discount_pct) ?? 0;
    const marketAdj = toFiniteNumber(quote.market_adj_usd) ?? 0;
    const base = service.base_rate_usd * units;
    const discounted = base * (1 - discountPct / 100);
    subtotal = roundMoney(Math.max(0, discounted + marketAdj));
    tax = roundMoney(subtotal * (taxRatePct / 100));
    total = roundMoney(subtotal + tax);
  }

  return {
    units,
    subtotal: roundMoney(subtotal ?? 0),
    tax: roundMoney(tax ?? 0),
    total: roundMoney(total ?? 0),
    taxRatePct,
  };
}

function findMostRecentQuote(quotes: SnapshotQuote[]): SnapshotQuote | undefined {
  if (quotes.length === 0) return undefined;
  return [...quotes].sort((a, b) => {
    const tA = getTimestamp(a.created_at) ?? 0;
    const tB = getTimestamp(b.created_at) ?? 0;
    if (tA !== tB) return tB - tA;
    return b.quote_id.localeCompare(a.quote_id);
  })[0];
}

function formatQuoteLine(
  quote: SnapshotQuote,
  clientMap: Map<string, ClientRecord>,
  clients: ClientRecord[],
  serviceMap: Map<string, RateCardService>,
  services: RateCardService[]
): string {
  const c = resolveClientForQuote(quote, clientMap, clients);
  const s = resolveServiceForQuote(quote, serviceMap, services);
  const m = resolveQuoteMoney(quote, s);
  const companySuffix = c.company ? ` (${c.company})` : '';
  return `- **${quote.quote_id}** [${quote.status || 'Draft'}] — ${c.full_name}${companySuffix} · ${s.service_name} (${m.units} unit${m.units === 1 ? '' : 's'}) — Subtotal: ${fmtUsd(m.subtotal)}, Tax: ${fmtUsd(m.tax)}, **Total: ${fmtUsd(m.total)}**`;
}

/**
 * Local deterministic assistant used exclusively in DEMO_MODE.
 * Never calls n8n, Gmail, Google Calendar, or Google Sheets.
 */
export function answerDemoAssistant(
  sessionId: string,
  message: string,
  rawSnapshot?: DemoSnapshotInput
): {
  ok: true;
  session_id: string;
  reply: string;
  latency_ms: number;
  mode: 'demo';
} {
  const start = Date.now();
  const q = message.trim().toLowerCase();
  const { services, clients, quotes, bookings } = safeSnapshot(rawSnapshot);

  const clientMap = new Map(clients.map((c) => [c.client_id, c]));
  const serviceMap = new Map(services.map((s) => [s.service_id, s]));

  const resolvedQuotes = quotes.map((quote) => {
    const client = resolveClientForQuote(quote, clientMap, clients);
    const service = resolveServiceForQuote(quote, serviceMap, services);
    const money = resolveQuoteMoney(quote, service);
    return { quote, client, service, money };
  });

  const approved = resolvedQuotes.filter((x) => x.quote.status === 'Approved');
  const sent = resolvedQuotes.filter((x) => x.quote.status === 'Sent');
  const draft = resolvedQuotes.filter((x) => x.quote.status === 'Draft');
  const approvedRevenue = roundMoney(approved.reduce((sum, x) => sum + x.money.total, 0));
  const pipelineValue = roundMoney([...sent, ...draft].reduce((sum, x) => sum + x.money.total, 0));
  const now = Date.now();
  const upcomingBookings = bookings
    .filter((b) => {
      const startTs = getTimestamp(b.start_iso);
      return b.status !== 'Cancelled' && startTs !== null && startTs >= now;
    })
    .sort((a, b) => (getTimestamp(a.start_iso) ?? 0) - (getTimestamp(b.start_iso) ?? 0));

  const demoDisclaimer =
    '\n\n_Demo mode: answered locally from your current sample workspace without calling n8n, Gmail, Calendar, or Google Sheets._';

  // Block / simulate external action requests
  const asksToSendOrBook =
    /\b(send|email|dispatch|mail|book|schedule|create event|delete|sync)\b/.test(q) &&
    !/\b(draft|write|compose|template|follow[- ]?up|sample)\b/.test(q);

  if (asksToSendOrBook && /\b(send|book|schedule|create event|sync)\b/.test(q)) {
    const matched = resolvedQuotes.find((x) => q.includes(x.quote.quote_id.toLowerCase()));
    const targetLabel = matched ? ` for **${matched.quote.quote_id}**` : '';
    const fallbackQuoteId = matched?.quote.quote_id || findMostRecentQuote(quotes)?.quote_id || 'a quote';
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(12, Date.now() - start),
      reply:
        `Demo simulation — no real email will be sent, no real calendar event will be created, and no real record, document, or workflow call will be made${targetLabel}.\n\n` +
        `You can try the full simulated flow right in the UI:\n` +
        `- Go to **Quotes Pipeline** or **Quote Builder** and click **Simulate Send** to inspect the exact formatted proposal email preview.\n` +
        `- Go to **Bookings & Calendar** and click **Schedule Meeting** to simulate a calendar booking.\n` +
        `- Ask me to **"draft a follow-up email for ${fallbackQuoteId}"** and I will write it for you here.` +
        demoDisclaimer,
    };
  }

  // Draft follow-up email
  if (/\b(draft|write|compose|follow[- ]?up|template)\b/.test(q)) {
    const explicitMatch = resolvedQuotes.find((x) => q.includes(x.quote.quote_id.toLowerCase()));
    const clientMatch = !explicitMatch
      ? resolvedQuotes.find(
          (x) =>
            (x.client.full_name && q.includes(x.client.full_name.toLowerCase())) ||
            (x.client.company && q.includes(x.client.company.toLowerCase()))
        )
      : undefined;
    const newestQuote = findMostRecentQuote(quotes);
    const newestEntry = newestQuote
      ? resolvedQuotes.find((x) => x.quote.quote_id === newestQuote.quote_id)
      : undefined;
    const asksLatest = /\b(latest|newest|recent|just created|new quote|last quote)\b/.test(q);

    const target =
      explicitMatch ||
      clientMatch ||
      (asksLatest ? newestEntry : undefined) ||
      newestEntry ||
      sent[0] ||
      draft[0] ||
      resolvedQuotes[0];

    if (target) {
      const { quote: mq, client: mc, service: ms, money: mm } = target;
      const firstName = mc.full_name.split(/\s+/)[0] || 'Client';
      const booking = bookings.find(
        (b) => b.quote_id === mq.quote_id && b.status !== 'Cancelled'
      );
      const bookingLine =
        booking && booking.start_iso
          ? `\n\nAs a reminder, we also have **${booking.meeting_type || 'a kickoff call'}** penciled in for ${formatDateTime(
              booking.start_iso,
              { timeZone: booking.timezone }
            )} (${booking.timezone || 'UTC'}).`
          : `\n\nWould you like to schedule a quick 20-minute walkthrough call this week?`;

      return {
        ok: true,
        session_id: sessionId,
        mode: 'demo',
        latency_ms: Math.max(15, Date.now() - start),
        reply:
          `Here is a drafted follow-up email for **${mq.quote_id}** (not sent):\n\n` +
          `**To:** ${mc.full_name} <${mc.email}>\n` +
          `**Subject:** Following up on Quote Proposal ${mq.quote_id} - ${ms.service_name}\n\n` +
          `---\n\n` +
          `Dear ${firstName},\n\n` +
          `I wanted to follow up on proposal **${mq.quote_id}** for **${ms.service_name}** (${mm.units} unit${mm.units === 1 ? '' : 's'}):\n` +
          `- **Subtotal:** ${fmtUsd(mm.subtotal)}\n` +
          `- **Tax (${mm.taxRatePct}%):** ${fmtUsd(mm.tax)}\n` +
          `- **Total:** **${fmtUsd(mm.total)} USD**\n` +
          `- **Valid Until:** ${formatDate(mq.valid_until)}` +
          bookingLine +
          `\n\nPlease let me know if you have any questions or would like to adjust scope.\n\n` +
          `Best regards,\nQuoteFlow Team` +
          demoDisclaimer,
      };
    }
  }

  // Specific quote lookup
  const explicitQuoteEntry = resolvedQuotes.find((x) => q.includes(x.quote.quote_id.toLowerCase()));
  if (explicitQuoteEntry) {
    const { quote: eq, client: c, service: s, money: m } = explicitQuoteEntry;
    const b = bookings.find((bk) => bk.quote_id === eq.quote_id);
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply:
        `**Quote ${eq.quote_id}** (${eq.status || 'Draft'})\n` +
        `- **Client:** ${c.full_name}${c.company ? ` (${c.company})` : ` (${c.email})`}\n` +
        `- **Service:** ${s.service_name} × ${m.units}\n` +
        `- **Subtotal:** ${fmtUsd(m.subtotal)} | **Tax (${m.taxRatePct}%):** ${fmtUsd(m.tax)} | **Total:** **${fmtUsd(m.total)}**\n` +
        `- **Valid Until:** ${formatDate(eq.valid_until)}\n` +
        (b ? `- **Linked Booking:** ${b.meeting_type || 'Meeting'} (${b.status || 'Confirmed'}, ${b.timezone || 'UTC'})\n` : '') +
        (nonEmpty(eq.notes) ? `- **Notes:** ${eq.notes}\n` : '') +
        demoDisclaimer,
    };
  }

  // Specific client lookup
  const explicitClient = clients.find(
    (c) =>
      q.includes(c.client_id.toLowerCase()) ||
      q.includes(c.full_name.toLowerCase()) ||
      (c.company && q.includes(c.company.toLowerCase()))
  );
  if (explicitClient) {
    const cQuotes = resolvedQuotes.filter(
      (x) =>
        x.client.client_id === explicitClient.client_id ||
        x.client.email.toLowerCase() === explicitClient.email.toLowerCase()
    );
    const cBookings = bookings.filter((b) => b.client_id === explicitClient.client_id);
    const totalVal = roundMoney(cQuotes.reduce((sum, x) => sum + x.money.total, 0));
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply:
        `**${explicitClient.full_name}** (${explicitClient.client_id} — ${explicitClient.status})\n` +
        `- **Company:** ${explicitClient.company || '—'}\n` +
        `- **Email:** ${explicitClient.email}\n` +
        `- **Timezone:** ${explicitClient.timezone} | **Currency:** ${explicitClient.preferred_currency}\n` +
        `- **Quotes (${cQuotes.length}):** ${
          cQuotes.length
            ? cQuotes
                .map(
                  (x) =>
                    `${x.quote.quote_id} (${x.service.service_name}, ${x.quote.status}, ${fmtUsd(x.money.total)})`
                )
                .join(', ')
            : 'None yet'
        } — total ${fmtUsd(totalVal)}\n` +
        `- **Bookings (${cBookings.length}):** ${
          cBookings.length
            ? cBookings.map((b) => `${b.meeting_type || 'Meeting'} (${b.status || 'Confirmed'})`).join(', ')
            : 'None yet'
        }` +
        demoDisclaimer,
    };
  }

  // Rate card / services
  if (/\b(rate|service|pricing|price|catalog|card|cost|hour)\b/.test(q)) {
    const rows = services.map(
      (s) =>
        `- **${s.service_id}** ${s.service_name} — ${fmtUsd(s.base_rate_usd)} / ${s.unit} (min ${s.min_units}, tax ${s.tax_rate_pct}%, ${s.active ? 'Active' : 'Inactive'})`
    );
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply: `**Current Demo Rate Card (${services.length} services)**\n${rows.join('\n')}` + demoDisclaimer,
    };
  }

  // Bookings / calendar
  if (/\b(booking|meeting|calendar|upcoming|call|kickoff|schedule)\b/.test(q)) {
    const list = (upcomingBookings.length ? upcomingBookings : bookings).slice(0, 6);
    const rows = list.map((b) => {
      const c = b.client_id ? clientMap.get(b.client_id) : undefined;
      const clientLabel = nonEmpty(c?.full_name) || nonEmpty(b.client_name) || nonEmpty(b.client_id) || 'Client';
      const when = formatDateTime(b.start_iso, { timeZone: b.timezone });
      return `- **${b.booking_id}** ${b.meeting_type || 'Meeting'} with ${clientLabel} (${b.quote_id}) — ${when} ${b.timezone || 'UTC'} · *${b.status || 'Confirmed'}*`;
    });
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply:
        `**Demo Bookings (${upcomingBookings.length} upcoming, ${bookings.length} total)**\n` +
        (rows.length ? rows.join('\n') : 'No bookings in the current demo session.') +
        demoDisclaimer,
    };
  }

  // Clients list
  if (/\b(client|lead|customer|account|contact)\b/.test(q)) {
    const rows = clients.slice(0, 10).map((c) => {
      const count = resolvedQuotes.filter((x) => x.client.client_id === c.client_id).length;
      return `- **${c.full_name}** (${c.client_id}, ${c.status}) — ${c.company || 'Independent'} · ${count} quote(s)`;
    });
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply: `**Demo Clients (${clients.length} total)**\n${rows.join('\n')}` + demoDisclaimer,
    };
  }

  // Expired / expiring quotes
  if (/\b(expire|expired|expiring|overdue|valid|pending)\b/.test(q)) {
    const expired = resolvedQuotes.filter(
      (x) => x.quote.status !== 'Approved' && isDateExpired(x.quote.valid_until, now)
    );
    const awaiting = resolvedQuotes.filter(
      (x) => x.quote.status === 'Sent' || x.quote.status === 'Draft'
    );
    return {
      ok: true,
      session_id: sessionId,
      mode: 'demo',
      latency_ms: Math.max(10, Date.now() - start),
      reply:
        `**Open & Expired Quotes**\n` +
        `- **Expired (${expired.length}):** ${
          expired.length
            ? expired
                .map(
                  (x) =>
                    `${x.quote.quote_id} (${x.client.full_name}, ${formatDate(x.quote.valid_until)} · Expired, ${fmtUsd(x.money.total)})`
                )
                .join(', ')
            : 'None'
        }\n` +
        `- **Draft / Sent awaiting approval (${awaiting.length}):** ${
          awaiting.length
            ? awaiting
                .slice(0, 8)
                .map(
                  (x) =>
                    `${x.quote.quote_id} [${x.quote.status}] ${x.client.full_name} — ${x.service.service_name} (${fmtUsd(x.money.total)})`
                )
                .join(', ')
            : 'None'
        }` +
        demoDisclaimer,
    };
  }

  // Revenue / KPI / Pipeline summary (default fallback too!)
  const activeServicesCount = services.filter((s) => s.active).length;
  const topEntry = [...resolvedQuotes].sort((a, b) => b.money.total - a.money.total)[0];
  const openQuotes = [...draft, ...sent].sort((a, b) => {
    const tA = getTimestamp(a.quote.created_at) ?? 0;
    const tB = getTimestamp(b.quote.created_at) ?? 0;
    if (tA !== tB) return tB - tA;
    return b.quote.quote_id.localeCompare(a.quote.quote_id);
  });
  const recentOpenLines = openQuotes
    .slice(0, 6)
    .map((x) => formatQuoteLine(x.quote, clientMap, clients, serviceMap, services));
  const latestQuoteId = openQuotes[0]?.quote.quote_id || findMostRecentQuote(quotes)?.quote_id || 'QT-2026-004';

  return {
    ok: true,
    session_id: sessionId,
    mode: 'demo',
    latency_ms: Math.max(10, Date.now() - start),
    reply:
      `**Current Demo Workspace Summary**\n` +
      `- **Approved Revenue:** **${fmtUsd(approvedRevenue)}** across ${approved.length} approved quote(s)\n` +
      `- **Open Pipeline (Draft + Sent):** **${fmtUsd(pipelineValue)}** (${draft.length} Draft, ${sent.length} Sent)\n` +
      `- **Active Services:** ${activeServicesCount} of ${services.length}\n` +
      `- **Clients:** ${clients.length} (${clients.filter((c) => c.status === 'Active').length} Active, ${clients.filter((c) => c.status === 'Lead').length} Lead)\n` +
      `- **Upcoming Bookings:** ${upcomingBookings.length}\n` +
      (topEntry
        ? `- **Largest Quote:** ${topEntry.quote.quote_id} (${fmtUsd(topEntry.money.total)}) for ${topEntry.client.full_name} — ${topEntry.service.service_name}\n`
        : '') +
      (recentOpenLines.length
        ? `\n**Open Pipeline Quotes (${openQuotes.length}):**\n${recentOpenLines.join('\n')}\n`
        : '') +
      `\nTry asking: *"List the rate card"*, *"Which quotes are expired?"*, *"Show upcoming bookings"*, or *"Draft a follow-up email for ${latestQuoteId}"*.` +
      demoDisclaimer,
  };
}
