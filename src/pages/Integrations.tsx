import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Plug, RefreshCw, Info } from 'lucide-react';
import { api, extractApiError } from '../services/api';
import type { IntegrationState } from '../types';
import { StatusLabel } from '../components/common/StatusLabel';
import { ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { createBundledDemoIntegrations } from '../data/demoSeed';
import { formatDateTime } from '../utils/date';

export function Integrations() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { isDemoMode, openSheetsSyncSimulation } = useDemo();
  const [testingId, setTestingId] = useState<string | null>(null);
  const [syncingSheets, setSyncingSheets] = useState(false);

  const [demoIntegrations] = useState<IntegrationState[]>(() =>
    createBundledDemoIntegrations()
  );

  const sheetsStatusQuery = useQuery({
    queryKey: ['sheets-status'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{
        ok: boolean;
        configured: boolean;
        status: string;
        last_synced_at: string | null;
      }>('/sheets/status');
      return res.data;
    },
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['integrations-status'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{
        ok: boolean;
        data_mode: 'live' | 'demo';
        integrations: IntegrationState[];
        checked_at: string;
      }>('/integrations/status');
      return res.data;
    },
  });

  const integrationsList: IntegrationState[] = isDemoMode
    ? demoIntegrations
    : data?.integrations || [];

  const handleSyncSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation();
      return;
    }
    if (syncingSheets) return;
    setSyncingSheets(true);
    try {
      const res = await api.post<{ ok: boolean; message: string; last_synced_at: string | null }>(
        '/sheets/sync'
      );
      await queryClient.invalidateQueries();
      toast('success', 'Google Sheets synced', res.data.message);
    } catch (err) {
      await queryClient.invalidateQueries({ queryKey: ['integrations-status'] });
      await queryClient.invalidateQueries({ queryKey: ['sheets-status'] });
      toast('error', 'Sheets sync failed', extractApiError(err));
    } finally {
      setSyncingSheets(false);
    }
  };

  const handleTestConnection = async (integration: IntegrationState) => {
    if (isDemoMode) {
      toast(
        'info',
        `${integration.name}: Demo Mode`,
        'External connection tests are disabled for public demo visitors. Your live services remain untouched.'
      );
      return;
    }
    setTestingId(integration.id);
    try {
      const res = await api.post<{
        ok: boolean;
        status: string;
        message: string;
        latency_ms?: number;
      }>(`/integrations/test/${integration.id}`);

      if (res.data.ok) {
        toast('success', `${integration.name}: ${res.data.status}`, res.data.message);
      } else {
        toast('warning', `${integration.name}: ${res.data.status}`, res.data.message);
      }
      queryClient.invalidateQueries({ queryKey: ['integrations-status'] });
    } catch (err) {
      toast('error', `Test failed for ${integration.name}`, extractApiError(err));
    } finally {
      setTestingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Integrations
          </h1>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            Live connection status for the server-side n8n webhook, MCP tools, and Google Workspace
            services.
          </p>
          {sheetsStatusQuery.data?.last_synced_at && (
            <p className="mt-1 text-[11px] font-mono text-[#64748B] dark:text-[#94A3B8]">
              Last Sheets sync: {formatDateTime(sheetsStatusQuery.data.last_synced_at)}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <button
            type="button"
            onClick={handleSyncSheets}
            disabled={syncingSheets}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors"
          >
            {syncingSheets ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            {syncingSheets ? 'Syncing Sheets...' : 'Refresh from Sheets'}
          </button>
          <button
            type="button"
            onClick={() => {
              refetch();
              sheetsStatusQuery.refetch();
            }}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh Status
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-blue-50/40 dark:bg-blue-950/20 px-4 py-3 flex items-start gap-2.5 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
        <Info className="w-4 h-4 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
        <p className="leading-relaxed">
          All n8n webhook requests execute strictly server-side — the webhook URL and credentials are
          never exposed in browser code. The connected n8n workflow exposes 7 tools (
          <code className="font-mono">get_rate_card</code>,{' '}
          <code className="font-mono">get_client</code>,{' '}
          <code className="font-mono">calculate_quote</code>,{' '}
          <code className="font-mono">research_market_rate</code>,{' '}
          <code className="font-mono">create_quote</code>,{' '}
          <code className="font-mono">book_calendar_slot</code>,{' '}
          <code className="font-mono">send_quote_email</code>). There is no{' '}
          <code className="font-mono">generate_proposal_doc</code> tool in n8n.
        </p>
      </div>

      {!isDemoMode && isLoading ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033]">
          <TableSkeleton rows={6} cols={3} />
        </div>
      ) : !isDemoMode && isError ? (
        <ErrorPanel message={extractApiError(error)} onRetry={() => refetch()} />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {integrationsList.map((item) => (
            <div
              key={item.id}
              className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 flex flex-col justify-between gap-4"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <Plug className="w-4 h-4 shrink-0 text-[#3B82F6] dark:text-[#60A5FA]" />
                    <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC] truncate">
                      {item.name}
                    </h2>
                  </div>
                  <StatusLabel label={item.status} />
                </div>

                <p className="text-xs leading-relaxed text-[#64748B] dark:text-[#94A3B8]">
                  {item.description}
                </p>

                <div className="pt-1 space-y-1 text-[11px] font-mono text-[#64748B] dark:text-[#94A3B8]">
                  <p className="truncate" title={item.config_summary}>
                    {item.config_summary}
                  </p>
                  {typeof item.latency_ms === 'number' && <p>Last latency: {item.latency_ms}ms</p>}
                  {item.last_checked_at && (
                    <p>Checked: {formatDateTime(item.last_checked_at)}</p>
                  )}
                </div>

                {item.last_error && (
                  <p className="text-xs text-[#DC2626] dark:text-[#F87171] leading-relaxed">
                    {item.last_error}
                  </p>
                )}
              </div>

              <div className="flex items-center justify-end pt-2 border-t border-[#E2E8F0] dark:border-[#273449]">
                {item.supports_test ? (
                  <button
                    type="button"
                    onClick={() => handleTestConnection(item)}
                    disabled={testingId === item.id}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6] disabled:opacity-50 transition-colors"
                  >
                    {testingId === item.id && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    {testingId === item.id ? 'Testing...' : 'Test Connection'}
                  </button>
                ) : (
                  <span className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                    Managed via server environment / n8n
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
