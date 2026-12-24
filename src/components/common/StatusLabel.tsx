import React from 'react';
import {
  CheckCircle2,
  Clock,
  AlertCircle,
  CircleDashed,
  XCircle,
  MinusCircle,
} from 'lucide-react';

type StatusTone = 'success' | 'warning' | 'error' | 'info' | 'neutral';

const STATUS_MAP: Record<
  string,
  { tone: StatusTone; icon: React.ComponentType<{ className?: string }> }
> = {
  Active: { tone: 'success', icon: CheckCircle2 },
  Approved: { tone: 'success', icon: CheckCircle2 },
  Confirmed: { tone: 'success', icon: CheckCircle2 },
  Connected: { tone: 'success', icon: CheckCircle2 },
  Paid: { tone: 'success', icon: CheckCircle2 },
  Sent: { tone: 'info', icon: Clock },
  Lead: { tone: 'info', icon: Clock },
  Pending: { tone: 'warning', icon: Clock },
  Expired: { tone: 'warning', icon: AlertCircle },
  Draft: { tone: 'neutral', icon: CircleDashed },
  Inactive: { tone: 'neutral', icon: MinusCircle },
  'Not configured': { tone: 'neutral', icon: MinusCircle },
  'Checking…': { tone: 'warning', icon: Clock },
  'Not checked': { tone: 'neutral', icon: CircleDashed },
  'Via n8n': { tone: 'info', icon: Clock },
  'Connection error': { tone: 'error', icon: XCircle },
  'Demo Mode': { tone: 'info', icon: CircleDashed },
  Failed: { tone: 'error', icon: AlertCircle },
  Cancelled: { tone: 'error', icon: XCircle },
  Unpaid: { tone: 'neutral', icon: CircleDashed },
};

const TONE_CLASSES: Record<StatusTone, string> = {
  success: 'text-[#16A34A] dark:text-[#4ADE80]',
  warning: 'text-[#D97706] dark:text-[#FBBF24]',
  error: 'text-[#DC2626] dark:text-[#F87171]',
  info: 'text-[#3B82F6] dark:text-[#60A5FA]',
  neutral: 'text-[#64748B] dark:text-[#94A3B8]',
};

export function StatusLabel({ label, className = '' }: { label: string; className?: string }) {
  const meta = STATUS_MAP[label] || { tone: 'neutral' as StatusTone, icon: CircleDashed };
  const Icon = meta.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap ${TONE_CLASSES[meta.tone]} ${className}`}
    >
      <Icon className="w-3.5 h-3.5 shrink-0" />
      <span>{label}</span>
    </span>
  );
}
