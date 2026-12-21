import { ShieldCheck, Sparkles, Lock } from 'lucide-react';
import { ChatPanel } from '../components/assistant/ChatPanel';
import { StatusLabel } from '../components/common/StatusLabel';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { lastCheckedLabel } from '../utils/integrationStatus';

const CAPABILITIES = [
  {
    name: 'Answer from this workspace',
    description: 'Look up services, rates, clients, quotes, and bookings.',
  },
  {
    name: 'Draft proposals and follow-ups',
    description: 'Prepare email wording for your review before anything is sent.',
  },
  {
    name: 'Calculate quotes',
    description: 'Work out totals, discounts, and tax from the rate card.',
  },
  {
    name: 'Research market rates',
    description: 'Compare pricing when market research is connected.',
  },
  {
    name: 'Prepare bookings',
    description: 'Get a kickoff call ready for your confirmation.',
  },
];

export function Assistant() {
  const { integrations, isDemoMode } = useIntegrationStatus();
  const relevant = integrations.filter((i) =>
    ['gemini', 'n8n_mcp_client', 'gmail', 'google_calendar'].includes(i.id)
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
          AI Operations Assistant
        </h1>
        <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
          I can answer from this workspace, draft proposals and follow-ups, and prepare
          bookings. Nothing is emailed or created live without your confirmation.
          {isDemoMode ? ' In this demo, actions are simulated.' : ''}
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
        <div className="lg:col-span-8 h-[62dvh] lg:h-[680px] rounded-lg border border-[#E2E8F0] dark:border-[#273449] overflow-hidden flex flex-col">
          <ChatPanel />
        </div>

        <aside className="lg:col-span-4 space-y-4">
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                What I can help with
              </h2>
            </div>
            <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
              {CAPABILITIES.map((capability) => (
                <li key={capability.name} className="py-2.5">
                  <p className="text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                    {capability.name}
                  </p>
                  <p className="mt-0.5 text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
                    {capability.description}
                  </p>
                </li>
              ))}
            </ul>
          </section>

          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-[#16A34A]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Connection status
              </h2>
            </div>
            <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
              {relevant.map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                  <span className="text-xs text-[#0F172A] dark:text-[#F8FAFC]">{item.name}</span>
                  <StatusLabel label={item.status} />
                </li>
              ))}
            </ul>
            <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
              {isDemoMode
                ? 'Simulated in demo — no live connection is checked or called.'
                : relevant
                    .map((item) => `${item.name}: ${lastCheckedLabel(item)}`)
                    .join(' · ')}
            </p>
            <ul className="space-y-2 text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
              <li className="flex items-start gap-2">
                <Lock className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
                <span>
                  {isDemoMode
                    ? 'Demo simulation — no real email will be sent and no real calendar event will be created.'
                    : 'Email and calendar actions need your explicit confirmation, and are only reported as done after the connected service confirms.'}
                </span>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
