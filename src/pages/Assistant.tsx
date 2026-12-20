import { ShieldCheck, Wrench, Lock } from 'lucide-react';
import { ChatPanel } from '../components/assistant/ChatPanel';

const ACTIVE_MCP_TOOLS = [
  { name: 'get_rate_card', description: 'Retrieve service rates, units, minimums, and tax rates.' },
  { name: 'get_client', description: 'Look up client contact details, timezone, and status.' },
  { name: 'calculate_quote', description: 'Compute quote totals, discounts, and tax deterministically.' },
  {
    name: 'research_market_rate',
    description: 'Run live Tavily research with structured range & adjustment markers.',
  },
  { name: 'create_quote', description: 'Persist a draft quote row in Google Sheets with an exact quote ID.' },
  {
    name: 'book_calendar_slot',
    description: 'Schedule a Google Calendar event and return a verified EVENT_ID.',
  },
  { name: 'send_quote_email', description: 'Send a quote proposal email via Gmail upon explicit confirmation.' },
];

export function Assistant() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
          AI Operations Assistant
        </h1>
        <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
          Communicate with the QuoteFlow n8n MCP Client Agent through the server-side proxy.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
        <div className="lg:col-span-8 h-[680px] rounded-lg border border-[#E2E8F0] dark:border-[#273449] overflow-hidden flex flex-col">
          <ChatPanel />
        </div>

        <aside className="lg:col-span-4 space-y-4">
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Wrench className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Active n8n MCP Tools (7)
              </h2>
            </div>
            <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
              {ACTIVE_MCP_TOOLS.map((tool) => (
                <li key={tool.name} className="py-2.5">
                  <p className="font-mono text-xs font-medium text-[#172554] dark:text-[#60A5FA]">
                    {tool.name}
                  </p>
                  <p className="mt-0.5 text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
                    {tool.description}
                  </p>
                </li>
              ))}
            </ul>
            <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8] pt-1 border-t border-[#E2E8F0] dark:border-[#273449]">
              Note: There is no <code className="font-mono">generate_proposal_doc</code> tool in n8n.
              Proposal documents require direct Google Docs API credentials.
            </p>
          </section>

          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-[#16A34A]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Safety Guardrails
              </h2>
            </div>
            <ul className="space-y-2 text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
              <li className="flex items-start gap-2">
                <Lock className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
                <span>
                  Write actions are only accepted as live when n8n explicitly ends its reply with{' '}
                  <code className="font-mono">RESULT: SUCCESS</code>.
                </span>
              </li>
              <li className="flex items-start gap-2">
                <Lock className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
                <span>
                  Email dispatch and calendar booking require single-use human confirmation tokens
                  from Quote Builder, Quotes, or Bookings.
                </span>
              </li>
              <li className="flex items-start gap-2">
                <Lock className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
                <span>
                  User-supplied prompt fields are sanitized, truncated, and quoted as untrusted data.
                </span>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
