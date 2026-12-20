import { AlertCircle, RefreshCw, Inbox } from 'lucide-react';

export function TableSkeleton({ rows = 5, cols = 6 }: { rows?: number; cols?: number }) {
  return (
    <div className="w-full overflow-x-auto">
      <div className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
        {Array.from({ length: rows }).map((_, rIdx) => (
          <div
            key={rIdx}
            className="grid gap-4 px-4 py-3.5"
            style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}
          >
            {Array.from({ length: cols }).map((__, cIdx) => (
              <div
                key={cIdx}
                className="h-4 rounded bg-slate-200/70 dark:bg-slate-800 animate-pulse"
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function ErrorPanel({
  title = 'Unable to load data',
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-6 text-center">
      <div className="mx-auto w-10 h-10 rounded-lg bg-red-50 dark:bg-red-950/40 flex items-center justify-center text-[#DC2626] dark:text-[#F87171]">
        <AlertCircle className="w-5 h-5" />
      </div>
      <h3 className="mt-3 text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">{title}</h3>
      <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8] max-w-md mx-auto">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-4 inline-flex items-center gap-2 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-6 py-12 text-center">
      <div className="mx-auto w-10 h-10 rounded-lg bg-slate-100 dark:bg-slate-800/80 flex items-center justify-center text-[#64748B] dark:text-[#94A3B8]">
        <Inbox className="w-5 h-5" />
      </div>
      <h3 className="mt-3 text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">{title}</h3>
      <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8] max-w-md mx-auto">
        {description}
      </p>
      {actionLabel && onAction && (
        <button
          type="button"
          onClick={onAction}
          className="mt-4 inline-flex items-center gap-2 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}
