import { Calendar, Mail, RefreshCw, ShieldCheck, X } from 'lucide-react';

export interface EmailSimulationData {
  kind: 'email';
  title?: string;
  to: string;
  subject: string;
  quoteId: string;
  totalLabel: string;
  bodyText: string;
  onConfirm?: () => void;
  confirmLabel?: string;
}

export interface BookingSimulationData {
  kind: 'booking';
  title?: string;
  summary: string;
  attendeeEmail: string;
  attendeeName: string;
  quoteId: string;
  startLabel: string;
  endLabel: string;
  timezone: string;
  depositPaid: boolean;
  notes?: string;
  onConfirm?: () => void;
  confirmLabel?: string;
}

export interface SheetsSyncSimulationData {
  kind: 'sheets_sync';
  title?: string;
  rowCounts: {
    services: number;
    clients: number;
    quotes: number;
    bookings: number;
  };
  onConfirm?: () => void;
  confirmLabel?: string;
}

export type SimulationPayload =
  | EmailSimulationData
  | BookingSimulationData
  | SheetsSyncSimulationData;

interface SimulationModalProps {
  simulation: SimulationPayload | null;
  onClose: () => void;
}

export function SimulationModal({ simulation, onClose }: SimulationModalProps) {
  if (!simulation) return null;

  const isEmail = simulation.kind === 'email';
  const isBooking = simulation.kind === 'booking';

  const icon = isEmail ? (
    <Mail className="w-4 h-4" />
  ) : isBooking ? (
    <Calendar className="w-4 h-4" />
  ) : (
    <RefreshCw className="w-4 h-4" />
  );

  const heading =
    simulation.title ||
    (isEmail
      ? 'Email Proposal Preview (Demo Simulation)'
      : isBooking
        ? 'Calendar Event Preview (Demo Simulation)'
        : 'Google Sheets Sync Preview (Demo Simulation)');

  const subtitle = isEmail
    ? 'Preview of the exact proposal email that would be sent in the live workspace.'
    : isBooking
      ? 'Preview of the calendar event that would be booked in the live workspace.'
      : 'Preview of the spreadsheet tabs that would sync with Google Sheets in the live workspace.';

  const noteText = isEmail
    ? 'Demo mode: in the live workspace this is sent via Gmail/n8n after my confirmation.'
    : isBooking
      ? 'Demo mode: in the live workspace this creates a Google Calendar event via book_calendar_slot after my confirmation.'
      : 'Demo mode: in the live workspace this syncs Rate_Card, Clients, Quotes, and Bookings with Google Sheets.';

  const confirmText =
    simulation.confirmLabel ||
    (isEmail ? 'Simulate Send' : isBooking ? 'Simulate Booking' : 'Simulate Sync');

  const handleConfirm = () => {
    simulation.onConfirm?.();
    onClose();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="simulation-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-[1px]"
    >
      <div className="w-full max-w-2xl rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl max-h-[90vh] flex flex-col">
        <div className="flex items-start justify-between gap-4 border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4 shrink-0">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 rounded-md bg-blue-50 dark:bg-blue-950/50 p-2 text-[#172554] dark:text-[#60A5FA]">
              {icon}
            </div>
            <div>
              <h2
                id="simulation-modal-title"
                className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]"
              >
                {heading}
              </h2>
              <p className="mt-0.5 text-xs text-[#64748B] dark:text-[#94A3B8]">{subtitle}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close simulation preview"
            className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC] rounded"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="px-5 py-4 space-y-4 overflow-y-auto">
          <div className="flex items-start gap-2.5 rounded-md border border-amber-200 dark:border-amber-900/60 bg-amber-50/80 dark:bg-amber-950/30 px-3.5 py-2.5 text-xs text-amber-900 dark:text-amber-200">
            <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-amber-700 dark:text-amber-400" />
            <span>{noteText}</span>
          </div>

          {simulation.kind === 'email' && (
            <>
              <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-y border-[#E2E8F0] dark:border-[#273449] text-sm">
                <div className="flex items-baseline justify-between gap-4 py-2">
                  <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">To</dt>
                  <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                    {simulation.to}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-4 py-2">
                  <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Subject</dt>
                  <dd className="text-right font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                    {simulation.subject}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-4 py-2">
                  <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Quote ID</dt>
                  <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                    {simulation.quoteId} · {simulation.totalLabel}
                  </dd>
                </div>
              </dl>

              <div className="space-y-1.5">
                <p className="text-xs font-medium text-[#64748B] dark:text-[#94A3B8]">
                  Email Body Preview
                </p>
                <pre className="whitespace-pre-wrap rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-4 font-mono text-xs leading-relaxed text-[#0F172A] dark:text-[#E2E8F0]">
                  {simulation.bodyText}
                </pre>
              </div>
            </>
          )}

          {simulation.kind === 'booking' && (
            <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-y border-[#E2E8F0] dark:border-[#273449] text-sm">
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Event</dt>
                <dd className="text-right font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.summary}
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Attendee</dt>
                <dd className="text-right text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.attendeeName}{' '}
                  <span className="font-mono text-xs text-[#64748B] dark:text-[#94A3B8]">
                    ({simulation.attendeeEmail})
                  </span>
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Linked Quote</dt>
                <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.quoteId}
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Start</dt>
                <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.startLabel}
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">End</dt>
                <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.endLabel}
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Timezone</dt>
                <dd className="text-right font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.timezone}
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-4 py-2.5">
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Deposit Paid</dt>
                <dd className="text-right text-[#0F172A] dark:text-[#F8FAFC]">
                  {simulation.depositPaid ? 'Yes' : 'No'}
                </dd>
              </div>
              {simulation.notes && (
                <div className="flex items-baseline justify-between gap-4 py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">Notes</dt>
                  <dd className="text-right text-xs text-[#0F172A] dark:text-[#F8FAFC] max-w-sm">
                    {simulation.notes}
                  </dd>
                </div>
              )}
            </dl>
          )}

          {simulation.kind === 'sheets_sync' && (
            <div className="rounded-md border border-[#E2E8F0] dark:border-[#273449] overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-[#F8FAFC] dark:bg-[#0B1120] border-b border-[#E2E8F0] dark:border-[#273449] text-xs text-[#64748B] dark:text-[#94A3B8]">
                  <tr>
                    <th className="px-4 py-2.5 text-left font-medium">Sheet Tab</th>
                    <th className="px-4 py-2.5 text-left font-medium">Mode</th>
                    <th className="px-4 py-2.5 text-right font-medium">Session Rows</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
                  {[
                    { tab: 'Rate_Card', rows: simulation.rowCounts.services },
                    { tab: 'Clients', rows: simulation.rowCounts.clients },
                    { tab: 'Quotes', rows: simulation.rowCounts.quotes },
                    { tab: 'Bookings', rows: simulation.rowCounts.bookings },
                  ].map((item) => (
                    <tr key={item.tab}>
                      <td className="px-4 py-2.5 font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                        {item.tab}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-[#64748B] dark:text-[#94A3B8]">
                        Simulated (no network write)
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono tabular-nums text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                        {item.rows}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-[#E2E8F0] dark:border-[#273449] px-5 py-3.5 shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-4 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors"
          >
            Close
          </button>
          <button
            type="button"
            onClick={handleConfirm}
            className="inline-flex items-center gap-2 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors"
          >
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  );
}
