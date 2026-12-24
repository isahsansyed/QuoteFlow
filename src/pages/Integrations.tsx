import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Loader2, Plug, RefreshCw, Info } from 'lucide-react';
import { api, extractApiError } from '../services/api';
import type { IntegrationState } from '../types';
import { StatusLabel } from '../components/common/StatusLabel';
import { ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { useAuth } from '../context/AuthContext';
import {
  lastCheckedLabel,
  normalizeIntegrationStatus,
} from '../utils/integrationStatus';

interface GoogleStatus {
  configured: boolean;
  connected: boolean;
  linked_email: string | null;
  scopes: string[];
  message: string;
}

export function Integrations() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { isDemoMode, openSheetsSyncSimulation } = useDemo();
  const [testingId, setTestingId] = useState<string | null>(null);
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [google, setGoogle] = useState<GoogleStatus | null>(null);
  const [googleBusy, setGoogleBusy] = useState(false);

  const loadGoogle = async () => {
    try {
      const res = await api.get<{ data: GoogleStatus }>(
        '/v1/integrations/google/status'
      );
      setGoogle(res.data.data);
    } catch {
      setGoogle(null);
    }
  };

  useEffect(() => {
    if (user && !isDemoMode) void loadGoogle();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, isDemoMode]);

  useEffect(() => {
    const result = searchParams.get('google');
    if (result === 'connected') {
      toast('success', 'Google connected', 'Quotes now send from your Gmail.');
    } else if (result === 'error') {
      toast('error', 'Google connection failed', 'Please try connecting again.');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const handleConnectGoogle = async () => {
    setGoogleBusy(true);
    try {
      const res = await api.post<{ data: { authorization_url: string } }>(
        '/v1/integrations/google/connect'
      );
      window.location.href = res.data.data.authorization_url;
    } catch (err) {
      toast('error', 'Google connect failed', extractApiError(err));
      setGoogleBusy(false);
    }
  };

  const handleDisconnectGoogle = async () => {
    setGoogleBusy(true);
    try {
      await api.post('/v1/integrations/google/disconnect');
      await loadGoogle();
      toast('success', 'Google disconnected', 'Your Google access was revoked.');
    } catch (err) {
      toast('error', 'Disconnect failed', extractApiError(err));
    } finally {
      setGoogleBusy(false);
    }
  };
  const [syncingSheets, setSyncingSheets] = useState(false);

  // Single shared integration-status source (Step 4): same model as
  // the top pill, Settings, Assistant, and every action form.
  const {
    integrations: integrationsList,
    isLoading,
    isError,
    error,
    refetch,
    gate,
  } = useIntegrationStatus();
  const sheetsGate = gate('google_sheets');

  const handleSyncSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation();
      return;
    }
    if (syncingSheets) return;
    if (!sheetsGate.allowed) {
      toast('warning', 'Google Sheets sync unavailable', sheetsGate.reason ?? undefined);
      return;
    }
    setSyncingSheets(true);
    try {
      const res = await api.post<{ ok: boolean; message: string; last_synced_at: string | null }>(
        '/sheets/sync'
      );
      await queryClient.invalidateQueries();
      toast('success', 'Google Sheets synced', res.data.message);
    } catch (err) {
      await queryClient.invalidateQueries({ queryKey: ['integrations-status'] });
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
        'Simulated in demo — no live connection is checked or called.'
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

      const statusLabel = normalizeIntegrationStatus(res.data.status);
      if (res.data.ok) {
        toast('success', `${integration.name}: ${statusLabel}`, res.data.message);
      } else {
        toast('warning', `${integration.name}: ${statusLabel}`, res.data.message);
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
            {isDemoMode
              ? 'Simulated in demo — no live connection is checked or called.'
              : 'Connection status for Google Sheets, Gmail, Google Calendar, n8n, and the AI provider. Connected means a check has succeeded.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <button
            type="button"
            onClick={handleSyncSheets}
            disabled={syncingSheets || (!isDemoMode && !sheetsGate.allowed)}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors"
          >
            {syncingSheets ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            {syncingSheets ? 'Syncing Sheets…' : isDemoMode ? 'Simulate Sheets Sync (demo)' : 'Refresh from Sheets'}
          </button>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isDemoMode}
            title={isDemoMode ? 'Simulated in demo — no live connection is checked or called.' : undefined}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {isDemoMode ? 'Demo Mode' : 'Refresh Status'}
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-blue-50/40 dark:bg-blue-950/20 px-4 py-3 flex items-start gap-2.5 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
        <Info className="w-4 h-4 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
        <p className="leading-relaxed">
          {isDemoMode
            ? 'This public demo uses sample data in your browser session. Email, calendar, Sheets, Docs, and workflow actions are simulated — nothing live is checked or called.'
            : 'Connections run server-side; credentials are never exposed in browser code. Email and calendar actions always need your confirmation first.'}
        </p>
      </div>

      {user && !isDemoMode && (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Your Google account
              </h2>
              <p className="text-xs leading-relaxed text-[#64748B] dark:text-[#94A3B8]">
                {google?.connected
                  ? `Connected as ${google.linked_email}. Quotes send from your Gmail and bookings land in your Calendar.`
                  : google && !google.configured
                    ? 'Google integration is not configured on this deployment yet.'
                    : 'Connect your own Gmail and Calendar. QuoteFlow never sees your Google password.'}
              </p>
            </div>
            {google?.connected ? (
              <button
                type="button"
                onClick={handleDisconnectGoogle}
                disabled={googleBusy}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 transition-colors"
              >
                {googleBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Disconnect Google
              </button>
            ) : (
              <button
                type="button"
                onClick={handleConnectGoogle}
                disabled={googleBusy || (google !== null && !google.configured)}
                className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors"
              >
                {googleBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Connect Google
              </button>
            )}
          </div>
        </div>
      )}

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
                    <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC] break-words">
                      {item.name}
                    </h2>
                  </div>
                  <StatusLabel label={testingId === item.id ? 'Checking…' : item.status} />
                </div>

                <p className="text-xs leading-relaxed text-[#64748B] dark:text-[#94A3B8] break-words">
                  {item.description}
                </p>

                <div className="pt-1 space-y-1 text-[11px] font-mono text-[#64748B] dark:text-[#94A3B8]">
                  <p className="break-words" title={item.config_summary}>
                    {item.config_summary}
                  </p>
                  {typeof item.latency_ms === 'number' && item.status === 'Connected' && (
                    <p>Last latency: {item.latency_ms}ms</p>
                  )}
                  {lastCheckedLabel(item) !== item.config_summary && (
                    <p className="break-words">{lastCheckedLabel(item)}</p>
                  )}
                </div>

                {item.last_error && (
                  <p className="text-xs text-[#DC2626] dark:text-[#F87171] leading-relaxed break-words">
                    {item.last_error}
                  </p>
                )}
              </div>

              <div className="flex items-center justify-end pt-2 border-t border-[#E2E8F0] dark:border-[#273449]">
                {item.supports_test || isDemoMode ? (
                  <button
                    type="button"
                    onClick={() => handleTestConnection(item)}
                    disabled={testingId === item.id}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6] disabled:opacity-50 transition-colors"
                  >
                    {testingId === item.id && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    {testingId === item.id ? 'Checking…' : isDemoMode ? 'Simulated in demo' : 'Test Connection'}
                  </button>
                ) : (
                  <span className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                    Configured on the server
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
