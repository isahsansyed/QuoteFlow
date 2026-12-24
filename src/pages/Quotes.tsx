import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Search,
  LayoutList,
  Columns3,
  ArrowUpDown,
  Plus,
  ExternalLink,
  Eye,
  Mail,
  CheckCircle2,
  CalendarDays,
  X,
  AlertTriangle,
  RefreshCw,
} from 'lucide-react';
import { api, extractApiError, generateIdempotencyKey } from '../services/api';
import { formatCurrency } from '../utils/calculator';
import { formatDate, getTimestamp } from '../utils/date';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { StatusLabel } from '../components/common/StatusLabel';
import { ConfirmModal } from '../components/common/ConfirmModal';
import { EmptyState, ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import type { QuoteRecord } from '../types';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';

const STATUS_COLUMNS: Array<QuoteRecord['status']> = ['Draft', 'Sent', 'Approved'];

export function Quotes() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    isDemoMode,
    isDemoReady,
    quotes: demoQuotes,
    updateQuoteStatus: updateDemoQuoteStatus,
    openEmailSimulation,
    openSheetsSyncSimulation,
  } = useDemo();
  const { gate } = useIntegrationStatus();
  const gmailGate = gate('gmail');
  const sheetsGate = gate('google_sheets');

  const [viewMode, setViewMode] = useState<'table' | 'kanban'>('table');
  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [statusFilter, setStatusFilter] = useState<'all' | 'Draft' | 'Sent' | 'Approved'>('all');
  const [dateFilter, setDateFilter] = useState<'all' | 'last30' | 'expired'>('all');
  const [sortDir, setSortDir] = useState<'desc' | 'asc'>('desc');

  const [selectedQuote, setSelectedQuote] = useState<QuoteRecord | null>(null);

  const [emailTarget, setEmailTarget] = useState<QuoteRecord | null>(null);
  const [emailToken, setEmailToken] = useState<string | null>(null);
  const [emailVerificationCode, setEmailVerificationCode] = useState<string>('');
  const [emailCodeInput, setEmailCodeInput] = useState<string>('');
  const [emailCodeError, setEmailCodeError] = useState<string | null>(null);
  const [emailSubject, setEmailSubject] = useState('');
  const [preparingQuoteId, setPreparingQuoteId] = useState<string | null>(null);
  const [sendingEmail, setSendingEmail] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const quotesQuery = useQuery({
    queryKey: ['quotes'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/quotes');
      return res.data as { quotes: QuoteRecord[]; data_mode: 'live' | 'demo' };
    },
  });

  const activeQuotes = useMemo(
    () => (isDemoMode ? demoQuotes : quotesQuery.data?.quotes || []),
    [isDemoMode, demoQuotes, quotesQuery.data?.quotes]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const thirtyDaysAgo = Date.now() - 30 * 24 * 60 * 60 * 1000;

    return activeQuotes
      .filter((item) => {
        if (
          q &&
          !item.quote_id.toLowerCase().includes(q) &&
          !item.client_name.toLowerCase().includes(q) &&
          !item.client_company.toLowerCase().includes(q) &&
          !item.service_name.toLowerCase().includes(q)
        ) {
          return false;
        }
        if (statusFilter !== 'all' && item.status !== statusFilter) return false;
        if (dateFilter === 'last30') {
          const ts = getTimestamp(item.created_at);
          if (ts === null || ts < thirtyDaysAgo) return false;
        }
        if (dateFilter === 'expired' && !item.is_expired) {
          return false;
        }
        return true;
      })
      .sort((a, b) => (sortDir === 'desc' ? b.total_usd - a.total_usd : a.total_usd - b.total_usd));
  }, [activeQuotes, search, statusFilter, dateFilter, sortDir]);

  const handleStatusTransition = async (quote: QuoteRecord, nextStatus: QuoteRecord['status']) => {
    if (isDemoMode) {
      const res = updateDemoQuoteStatus(quote.quote_id, nextStatus);
      if (!res.ok) {
        toast('error', 'Status update rejected', res.error);
        return;
      }
      if (selectedQuote?.quote_id === quote.quote_id) {
        setSelectedQuote(res.quote);
      }
      toast('success', `Quote ${quote.quote_id} updated (demo)`, `Status changed to ${nextStatus}.`);
      return;
    }

    try {
      const res = await api.patch(`/quotes/${encodeURIComponent(quote.quote_id)}/status`, {
        status: nextStatus,
      });
      queryClient.invalidateQueries({ queryKey: ['quotes'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-analytics'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });
      if (selectedQuote?.quote_id === quote.quote_id) {
        setSelectedQuote(res.data.quote);
      }
      if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
        toast('warning', `Quote ${quote.quote_id} updated locally only`, res.data.notice || res.data.sheets_sync.error);
      } else {
        toast('success', `Quote ${quote.quote_id} updated`, `Status changed to ${nextStatus}.`);
      }
    } catch (err) {
      toast('error', 'Status update rejected', extractApiError(err));
    }
  };

  const handlePrepareSendDraft = async (quote: QuoteRecord) => {
    const subject = `Quote Proposal ${quote.quote_id} - ${quote.service_name}`;
    if (isDemoMode) {
      openEmailSimulation({ quote, recipientEmail: quote.client_email, subject });
      return;
    }
    if (preparingQuoteId) return;
    setEmailSubject(subject);
    setPreparingQuoteId(quote.quote_id);
    try {
      const tokenRes = await api.post('/confirmations', {
        action: 'send_quote_email',
        payload: {
          quote_id: quote.quote_id,
          recipient_email: quote.client_email,
          total_usd: quote.total_usd,
          subject,
          custom_message: null,
          dispatch_to_n8n: true,
        },
      });
      setEmailTarget(quote);
      setEmailToken(tokenRes.data.confirmation_token);
      setEmailVerificationCode(tokenRes.data.verification_code || '');
      setEmailCodeInput('');
      setEmailCodeError(null);
    } catch (err) {
      toast('error', 'Cannot prepare email confirmation', extractApiError(err));
    } finally {
      setPreparingQuoteId(null);
    }
  };

  const resetEmailModal = () => {
    setEmailTarget(null);
    setEmailToken(null);
    setEmailVerificationCode('');
    setEmailCodeInput('');
    setEmailCodeError(null);
  };

  const handleConfirmSend = async () => {
    if (!emailTarget || !emailToken) return;
    setSendingEmail(true);
    setEmailCodeError(null);
    try {
      const res = await api.post(
        `/quotes/${encodeURIComponent(emailTarget.quote_id)}/send`,
        {
          confirmation_token: emailToken,
          verification_code: emailCodeInput.trim(),
          recipient_email: emailTarget.client_email,
          subject: emailSubject,
          dispatch_to_n8n: true,
        },
        {
          headers: { 'Idempotency-Key': generateIdempotencyKey(`send_${emailTarget.quote_id}`) },
        }
      );
      queryClient.invalidateQueries({ queryKey: ['quotes'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
      if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
        toast('warning', 'Quote sent (Sheets sync failed)', res.data.message);
      } else {
        toast('success', 'Quote email sent', res.data.message);
      }
      resetEmailModal();
    } catch (err) {
      const resp = (err as { response?: { status?: number; data?: { code?: string; error?: string } } })?.response;
      const errCode = resp?.data?.code;
      if (errCode === 'VERIFICATION_CODE_INVALID' || errCode === 'VERIFICATION_CODE_REQUIRED') {
        setEmailCodeError(resp?.data?.error || extractApiError(err));
        return;
      }
      toast('error', 'Email failed', extractApiError(err));
      resetEmailModal();
    } finally {
      setSendingEmail(false);
    }
  };

  const handleRefreshFromSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation('Google Sheets Quotes Sync Preview');
      return;
    }
    if (syncing) return;
    if (!sheetsGate.allowed) {
      toast('warning', 'Google Sheets sync unavailable', sheetsGate.reason ?? undefined);
      return;
    }
    setSyncing(true);
    try {
      const res = await api.post('/sheets/sync');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['quotes'] }),
        queryClient.invalidateQueries({ queryKey: ['sheets-status'] }),
        queryClient.invalidateQueries({ queryKey: ['integrations-status'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ]);
      if (res.data?.ok) {
        toast('success', 'Quotes synced', res.data.message || 'Pulled latest quotes from Google Sheets.');
      } else {
        toast('warning', 'Sync issue', res.data?.message || res.data?.error || 'Could not sync from Google Sheets.');
      }
    } catch (err) {
      toast('error', 'Refresh failed', extractApiError(err));
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-2xl font-bold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Quotes Pipeline
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            Track quotes from Draft through Sent and Approved with validated stage transitions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <div className="inline-flex items-center rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-0.5">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded transition-colors whitespace-nowrap ${
                viewMode === 'table'
                  ? 'bg-[#172554] dark:bg-[#3B82F6] text-white'
                  : 'text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
              }`}
            >
              <LayoutList className="w-3.5 h-3.5" />
              Table View
            </button>
            <button
              type="button"
              onClick={() => setViewMode('kanban')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded transition-colors whitespace-nowrap ${
                viewMode === 'kanban'
                  ? 'bg-[#172554] dark:bg-[#3B82F6] text-white'
                  : 'text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
              }`}
            >
              <Columns3 className="w-3.5 h-3.5" />
              Kanban Board
            </button>
          </div>

          <button
            type="button"
            onClick={handleRefreshFromSheets}
            disabled={syncing || quotesQuery.isFetching || (!isDemoMode && !sheetsGate.allowed)}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing || quotesQuery.isFetching ? 'animate-spin' : ''}`} />
            {syncing ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Refresh'}
          </button>

          <button
            type="button"
            onClick={() => navigate('/quote-builder')}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap"
          >
            <Plus className="w-3.5 h-3.5" />
            New Quote
          </button>
        </div>
      </div>

      <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-3 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-3">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-[#64748B] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by quote ID (QT-...), client, or service..."
            className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] pl-9 pr-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}
            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]"
          >
            <option value="all">All Statuses</option>
            <option value="Draft">Draft</option>
            <option value="Sent">Sent</option>
            <option value="Approved">Approved</option>
          </select>

          <select
            aria-label="Filter by date"
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value as typeof dateFilter)}
            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]"
          >
            <option value="all">All Dates</option>
            <option value="last30">Last 30 Days</option>
            <option value="expired">Expired Quotes Only</option>
          </select>
        </div>
      </div>

      {!isDemoMode && quotesQuery.isError ? (
        <ErrorPanel
          message={extractApiError(quotesQuery.error)}
          onRetry={() => quotesQuery.refetch()}
        />
      ) : (isDemoMode ? !isDemoReady : quotesQuery.isLoading) ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033]">
          <TableSkeleton rows={5} cols={8} />
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No quotes match your search"
          description="No quotes matched your current search or filters. Clear them to see the full pipeline, or create a new quote."
          actionLabel={
            search || statusFilter !== 'all' || dateFilter !== 'all'
              ? 'Clear Search & Filters'
              : 'Open Quote Builder'
          }
          onAction={
            search || statusFilter !== 'all' || dateFilter !== 'all'
              ? () => {
                  setSearch('');
                  setStatusFilter('all');
                  setDateFilter('all');
                }
              : () => navigate('/quote-builder')
          }
        />
      ) : viewMode === 'table' ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
          <div className="qf-table-wrap overflow-x-auto">
            <table className="qf-table w-full min-w-[1240px] text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120]/60 text-xs font-semibold text-[#64748B] dark:text-[#94A3B8]">
                  <th className="py-3 px-4">Quote ID</th>
                  <th className="py-3 px-3">Client</th>
                  <th className="py-3 px-3">Service</th>
                  <th className="py-3 px-3">Created</th>
                  <th className="py-3 px-3">Valid Until</th>
                  <th className="py-3 px-3 text-right">Subtotal</th>
                  <th className="py-3 px-3 text-right">Tax</th>
                  <th className="py-3 px-3 text-right">
                    <button
                      type="button"
                      onClick={() => setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                    >
                      Total
                      <ArrowUpDown className="w-3 h-3" />
                    </button>
                  </th>
                  <th className="py-3 px-3">Status</th>
                  <th className="py-3 px-3">Proposal</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm">
                {filtered.map((q, idx) => (
                  <tr
                    key={`${q.quote_id}-${idx}`}
                    className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                  >
                    <td className="py-3 px-4 font-mono text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                      {q.quote_id}
                    </td>
                    <td className="py-3 px-3 whitespace-nowrap">
                      <p className="text-sm font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                        {q.client_name || '—'}
                      </p>
                      <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                        {q.client_company || q.client_email || '—'}
                      </p>
                    </td>
                    <td className="py-3 px-3 text-xs text-[#0F172A] dark:text-[#F8FAFC] max-w-[200px] truncate">
                      {q.service_name || '—'}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {formatDate(q.created_at)}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs whitespace-nowrap">
                      <span
                        className={
                          q.is_expired
                            ? 'text-[#D97706] dark:text-[#FBBF24] font-medium'
                            : 'text-[#64748B] dark:text-[#94A3B8]'
                        }
                      >
                        {formatDate(q.valid_until)}
                      </span>
                      {q.is_expired && (
                        <span className="ml-1.5 text-[11px] font-medium text-[#D97706] dark:text-[#FBBF24]">
                          · Expired
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-xs text-[#64748B] dark:text-[#94A3B8]">
                      {formatCurrency(q.subtotal_usd)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-xs text-[#64748B] dark:text-[#94A3B8]">
                      {formatCurrency(q.tax_usd)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                      {formatCurrency(q.total_usd)}
                    </td>
                    <td className="py-3 px-3">
                      <StatusLabel label={q.status} />
                    </td>
                    <td className="py-3 px-3 whitespace-nowrap text-xs">
                      {q.doc_url ? (
                        <a
                          href={q.doc_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
                        >
                          Open Doc
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      ) : q.status === 'Sent' || q.status === 'Approved' ? (
                        <span className="text-[#0F172A] dark:text-[#F8FAFC]">
                          Generated
                          <span className="text-[#64748B] dark:text-[#94A3B8] font-mono">
                            {' · '}
                            {formatDate(q.sent_at || q.approved_at || q.created_at)}
                          </span>
                        </span>
                      ) : (
                        <span className="italic text-[#94A3B8] dark:text-[#64748B]">
                          Not generated yet
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setSelectedQuote(q)}
                          className="inline-flex items-center gap-1 rounded border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                          <Eye className="w-3 h-3" />
                          Details
                        </button>
                        {q.status === 'Draft' && (
                          <button
                            type="button"
                            disabled={preparingQuoteId === q.quote_id || (!isDemoMode && !gmailGate.allowed)}
                            title={!isDemoMode && !gmailGate.allowed ? (gmailGate.reason ?? undefined) : isDemoMode ? 'Demo simulation — no real email will be sent.' : undefined}
                            onClick={() => handlePrepareSendDraft(q)}
                            className="inline-flex items-center gap-1 rounded bg-[#172554] dark:bg-[#3B82F6] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-60"
                          >
                            <Mail className="w-3 h-3" />
                            {preparingQuoteId === q.quote_id ? 'Preparing…' : isDemoMode ? 'Simulate Send' : 'Send'}
                          </button>
                        )}
                        {q.status === 'Sent' && (
                          <button
                            type="button"
                            onClick={() => handleStatusTransition(q, 'Approved')}
                            className="inline-flex items-center gap-1 rounded border border-[#16A34A]/50 px-2.5 py-1 text-xs font-medium text-[#16A34A] dark:text-[#4ADE80] hover:bg-green-50 dark:hover:bg-green-950/30"
                          >
                            <CheckCircle2 className="w-3 h-3" />
                            Approve
                          </button>
                        )}
                        {q.booking_id && (
                          <button
                            type="button"
                            onClick={() => navigate('/bookings')}
                            title={`Linked booking ${q.booking_id}`}
                            className="p-1.5 rounded border border-[#E2E8F0] dark:border-[#273449] text-[#64748B] dark:text-[#94A3B8] hover:text-[#3B82F6]"
                          >
                            <CalendarDays className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          {STATUS_COLUMNS.map((colStatus) => {
            const items = filtered.filter((q) => q.status === colStatus);
            const colTotal = items.reduce((sum, q) => sum + q.total_usd, 0);
            return (
              <div
                key={colStatus}
                className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] flex flex-col"
              >
                <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-4 py-3">
                  <div className="flex items-center gap-2">
                    <StatusLabel label={colStatus} />
                    <span className="font-mono text-xs text-[#64748B] dark:text-[#94A3B8]">
                      ({items.length})
                    </span>
                  </div>
                  <span className="font-mono text-xs font-semibold tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {formatCurrency(colTotal)}
                  </span>
                </div>

                <div className="divide-y divide-[#E2E8F0] dark:divide-[#273449] flex-1">
                  {items.length === 0 ? (
                    <p className="p-6 text-center text-xs text-[#64748B] dark:text-[#94A3B8]">
                      No {colStatus.toLowerCase()} quotes
                    </p>
                  ) : (
                    items.map((q, idx) => (
                      <div key={`${q.quote_id}-${idx}`} className="p-4 space-y-2.5">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <p className="font-mono text-xs font-semibold text-[#172554] dark:text-[#60A5FA]">
                              {q.quote_id}
                            </p>
                            <p className="text-sm font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                              {q.client_name || '—'}
                            </p>
                            <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                              {q.service_name || '—'}
                            </p>
                          </div>
                          <p className="font-mono text-sm font-semibold tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                            {formatCurrency(q.total_usd)}
                          </p>
                        </div>

                        <div className="flex items-center justify-between gap-2 text-xs text-[#64748B] dark:text-[#94A3B8]">
                          <span className="font-mono">
                            Valid until {formatDate(q.valid_until)}
                          </span>
                          {q.is_expired && (
                            <span className="inline-flex items-center gap-1 text-[#D97706] dark:text-[#FBBF24] font-medium whitespace-nowrap">
                              <AlertTriangle className="w-3 h-3" />
                              Expired
                            </span>
                          )}
                        </div>

                        <div className="flex items-center justify-between pt-2 gap-2">
                          <button
                            type="button"
                            onClick={() => setSelectedQuote(q)}
                            className="text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                          >
                            View details
                          </button>

                          {colStatus === 'Draft' && (
                            <button
                              type="button"
                              disabled={preparingQuoteId === q.quote_id || (!isDemoMode && !gmailGate.allowed)}
                            title={!isDemoMode && !gmailGate.allowed ? (gmailGate.reason ?? undefined) : isDemoMode ? 'Demo simulation — no real email will be sent.' : undefined}
                              onClick={() => handlePrepareSendDraft(q)}
                              className="inline-flex items-center gap-1 rounded bg-[#172554] dark:bg-[#3B82F6] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-60"
                            >
                              <Mail className="w-3 h-3" />
                              {preparingQuoteId === q.quote_id ? 'Preparing…' : isDemoMode ? 'Simulate Send' : 'Send Email'}
                            </button>
                          )}
                          {colStatus === 'Sent' && (
                            <button
                              type="button"
                              onClick={() => handleStatusTransition(q, 'Approved')}
                              className="inline-flex items-center gap-1 rounded border border-[#16A34A]/50 px-2.5 py-1 text-xs font-medium text-[#16A34A] dark:text-[#4ADE80] hover:bg-green-50 dark:hover:bg-green-950/30"
                            >
                              <CheckCircle2 className="w-3 h-3" />
                              Mark Approved
                            </button>
                          )}
                          {colStatus === 'Approved' && (
                            <button
                              type="button"
                              onClick={() =>
                                navigate(`/bookings?new=1&quote=${encodeURIComponent(q.quote_id)}`)
                              }
                              className="inline-flex items-center gap-1 text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
                            >
                              <CalendarDays className="w-3 h-3" />
                              {q.booking_id ? 'View Booking' : 'Schedule Call'}
                            </button>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {selectedQuote && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg max-h-[92dvh] overflow-y-auto rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl">
            <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4">
              <div>
                <h3 className="font-mono text-sm font-bold text-[#0F172A] dark:text-[#F8FAFC]">
                  {selectedQuote.quote_id}
                </h3>
                <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                  {selectedQuote.client_name} · {selectedQuote.service_name}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedQuote(null)}
                className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-y border-[#E2E8F0] dark:border-[#273449] text-sm">
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Status</dt>
                  <dd>
                    <StatusLabel label={selectedQuote.status} />
                  </dd>
                </div>
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Units</dt>
                  <dd className="font-mono tabular-nums">
                    {selectedQuote.units} {selectedQuote.service_unit}
                  </dd>
                </div>
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Market Adjustment</dt>
                  <dd className="font-mono tabular-nums">
                    {formatCurrency(selectedQuote.market_adj_usd)}
                  </dd>
                </div>
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Discount</dt>
                  <dd className="font-mono tabular-nums">{selectedQuote.discount_pct}%</dd>
                </div>
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Subtotal</dt>
                  <dd className="font-mono tabular-nums">
                    {formatCurrency(selectedQuote.subtotal_usd)}
                  </dd>
                </div>
                <div className="py-2 flex justify-between">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Tax</dt>
                  <dd className="font-mono tabular-nums">
                    {formatCurrency(selectedQuote.tax_usd)}
                  </dd>
                </div>
                <div className="py-2.5 flex justify-between font-semibold">
                  <dt>Total (USD)</dt>
                  <dd className="font-mono tabular-nums text-[#172554] dark:text-[#60A5FA]">
                    {formatCurrency(selectedQuote.total_usd)}
                  </dd>
                </div>
              </dl>

              {selectedQuote.notes && (
                <div>
                  <p className="text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Scope Notes
                  </p>
                  <p className="text-xs leading-relaxed text-[#0F172A] dark:text-[#F8FAFC]">
                    {selectedQuote.notes}
                  </p>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-[#E2E8F0] dark:border-[#273449]">
                {selectedQuote.status === 'Sent' && (
                  <button
                    type="button"
                    onClick={() => handleStatusTransition(selectedQuote, 'Approved')}
                    className="rounded-md bg-[#16A34A] px-3.5 py-2 text-xs font-medium text-white hover:bg-green-700"
                  >
                    Mark Approved
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    const qid = selectedQuote.quote_id;
                    setSelectedQuote(null);
                    navigate(`/bookings?new=1&quote=${encodeURIComponent(qid)}`);
                  }}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  Book Meeting
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedQuote(null)}
                  className="rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(emailTarget && emailToken)}
        title="Confirm Quote Email Delivery"
        description="Step 2 of 2: Review details and enter the approval code to send this email through Gmail."
        details={[
          { label: 'Quote ID', value: emailTarget?.quote_id || '—', mono: true },
          { label: 'Recipient', value: emailTarget?.client_email || '—' },
          { label: 'Subject', value: emailSubject },
          {
            label: 'Quote Total',
            value: emailTarget ? formatCurrency(emailTarget.total_usd) : '—',
            mono: true,
          },
          { label: 'Proposal Doc', value: emailTarget?.doc_url || 'Not attached' },
        ]}
        verificationCode={emailVerificationCode}
        verificationInput={emailCodeInput}
        onVerificationInputChange={(val) => {
          setEmailCodeInput(val);
          if (emailCodeError) setEmailCodeError(null);
        }}
        verificationError={emailCodeError}
        warningNote="No email is sent until you enter the 6-digit approval code and confirm. The quote only advances to Sent after Gmail confirms delivery."
        confirmLabel="Confirm & Send"
        isSubmitting={sendingEmail}
        onCancel={resetEmailModal}
        onConfirm={handleConfirmSend}
      />
    </div>
  );
}
