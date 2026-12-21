import { ShieldAlert, X, Loader2 } from 'lucide-react';

export interface ConfirmDetailRow {
  label: string;
  value: string;
  mono?: boolean;
}

interface ConfirmModalProps {
  open: boolean;
  title: string;
  description: string;
  details: ConfirmDetailRow[];
  warningNote?: string;
  confirmLabel: string;
  isSubmitting?: boolean;
  verificationCode?: string;
  verificationInput?: string;
  onVerificationInputChange?: (value: string) => void;
  verificationError?: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmModal({
  open,
  title,
  description,
  details,
  warningNote,
  confirmLabel,
  isSubmitting = false,
  verificationCode,
  verificationInput = '',
  onVerificationInputChange,
  verificationError,
  onCancel,
  onConfirm,
}: ConfirmModalProps) {
  if (!open) return null;

  const requiresCode = Boolean(verificationCode);
  const codeMatches =
    !requiresCode ||
    verificationInput.replace(/\s+/g, '') === (verificationCode || '').replace(/\s+/g, '');

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-[1px]"
    >
      <div className="w-full max-w-lg max-h-[92dvh] overflow-y-auto rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl">
        <div className="flex items-start justify-between gap-4 border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 rounded-md bg-blue-50 dark:bg-blue-950/50 p-2 text-[#172554] dark:text-[#60A5FA]">
              <ShieldAlert className="w-4 h-4" />
            </div>
            <div>
              <h2
                id="confirm-modal-title"
                className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]"
              >
                {title}
              </h2>
              <p className="mt-0.5 text-xs text-[#64748B] dark:text-[#94A3B8]">{description}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            aria-label="Close confirmation dialog"
            className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC] rounded"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="px-5 py-4 space-y-4">
          <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-y border-[#E2E8F0] dark:border-[#273449]">
            {details.map((row) => (
              <div
                key={row.label}
                className="flex items-baseline justify-between gap-4 py-2.5 text-sm"
              >
                <dt className="text-[#64748B] dark:text-[#94A3B8] shrink-0">{row.label}</dt>
                <dd
                  className={`text-right text-[#0F172A] dark:text-[#F8FAFC] break-all ${
                    row.mono ? 'font-mono tabular-nums text-xs' : 'font-medium'
                  }`}
                >
                  {row.value}
                </dd>
              </div>
            ))}
          </dl>

          {requiresCode && (
            <div className="rounded-md border border-blue-200 dark:border-blue-900/60 bg-blue-50/60 dark:bg-blue-950/30 p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-3">
                <span className="text-xs font-medium text-[#172554] dark:text-blue-200">
                  Step 2 Verification — Enter approval code to send
                </span>
                <span className="rounded bg-white dark:bg-[#0B1120] border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1 font-mono text-sm font-bold tracking-[0.2em] text-[#172554] dark:text-[#60A5FA] select-all">
                  {verificationCode}
                </span>
              </div>
              <input
                type="text"
                inputMode="numeric"
                maxLength={6}
                value={verificationInput}
                onChange={(e) =>
                  onVerificationInputChange?.(e.target.value.replace(/[^0-9]/g, '').slice(0, 6))
                }
                disabled={isSubmitting}
                placeholder="Enter 6-digit approval code"
                aria-label="Approval verification code"
                className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-3 py-2 font-mono text-sm tracking-[0.2em] text-[#0F172A] dark:text-[#F8FAFC] placeholder:tracking-normal placeholder:text-xs placeholder:text-[#64748B] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
              />
              {verificationError && (
                <p className="text-xs text-[#DC2626] dark:text-[#F87171]">{verificationError}</p>
              )}
            </div>
          )}

          {warningNote && (
            <p className="text-xs leading-relaxed text-[#64748B] dark:text-[#94A3B8]">
              {warningNote}
            </p>
          )}
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-[#E2E8F0] dark:border-[#273449] px-5 py-3.5">
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-4 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={isSubmitting || !codeMatches}
            className="inline-flex items-center gap-2 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors disabled:opacity-60"
          >
            {isSubmitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
