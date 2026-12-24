import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRound, Loader2, Save, ShieldCheck, Sun, Moon, Monitor } from 'lucide-react';
import { api, extractApiError, getRuntimeAdminKey, setRuntimeAdminKey } from '../services/api';
import type { AuditEntry, PortalSettings } from '../types';
import { useTheme, type ThemePreference } from '../context/ThemeContext';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { StatusLabel } from '../components/common/StatusLabel';
import { formatDateTime } from '../utils/date';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { ProfileWorkspace } from '../components/settings/ProfileWorkspace';
import { lastCheckedLabel } from '../utils/integrationStatus';

export function Settings() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { preference, setPreference } = useTheme();
  const {
    isDemoMode,
    demoModeEnforced,
    liveModeAvailable,
    settings: demoSettings,
    updateSettings: updateDemoSettings,
  } = useDemo();
  const showAdminHeader = !demoModeEnforced && liveModeAvailable;
  const { integrations } = useIntegrationStatus();

  const [adminKeyInput, setAdminKeyInput] = useState<string>(() => getRuntimeAdminKey());
  const [draft, setDraft] = useState<PortalSettings | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);

  const { data: settingsRes, isLoading } = useQuery({
    queryKey: ['settings'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{ settings: PortalSettings }>('/settings');
      return res.data.settings;
    },
  });

  const {
    data: auditLogs,
    refetch: refetchAudit,
    isError: auditError,
  } = useQuery({
    queryKey: ['audit-logs'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{ logs: AuditEntry[] }>('/audit-logs');
      return res.data.logs;
    },
  });

  const effectiveSettings = isDemoMode ? demoSettings : settingsRes;
  const displayedAuditLogs = auditLogs || [];

  useEffect(() => {
    if (effectiveSettings && !draft) {
      setDraft(effectiveSettings);
    }
  }, [effectiveSettings, draft]);

  const handleSaveSettings = async () => {
    if (!draft) return;
    if (isDemoMode) {
      const updated = updateDemoSettings({
        general: draft.general,
        quotes: draft.quotes,
        ai: draft.ai,
        security: {
          require_email_confirmation: draft.security.require_email_confirmation,
          require_booking_confirmation: draft.security.require_booking_confirmation,
          audit_logging_enabled: draft.security.audit_logging_enabled,
        },
      });
      if (updated) setDraft(updated);
      toast('success', 'Settings saved (demo session)', 'Preferences updated in browser session only.');
      return;
    }

    setIsSaving(true);
    try {
      const res = await api.patch<{ ok: boolean; settings: PortalSettings }>('/settings', {
        general: draft.general,
        quotes: draft.quotes,
        ai: draft.ai,
        security: {
          require_email_confirmation: draft.security.require_email_confirmation,
          require_booking_confirmation: draft.security.require_booking_confirmation,
          audit_logging_enabled: draft.security.audit_logging_enabled,
        },
      });
      setDraft(res.data.settings);
      queryClient.invalidateQueries({ queryKey: ['settings'] });
      refetchAudit();
      toast('success', 'Settings saved', 'Portal preferences updated on the server.');
    } catch (err) {
      toast('error', 'Failed to save settings', extractApiError(err));
    } finally {
      setIsSaving(false);
    }
  };

  const handleApplyAdminKey = () => {
    setRuntimeAdminKey(adminKeyInput);
    setDraft(null);
    queryClient.invalidateQueries();
    toast(
      'info',
      adminKeyInput.trim() ? 'Admin header set in memory' : 'Admin header cleared',
      'Stored only in page memory (never written to localStorage).'
    );
  };

  const themeOptions: Array<{ value: ThemePreference; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { value: 'light', label: 'Light', icon: Sun },
    { value: 'dark', label: 'Dark', icon: Moon },
    { value: 'system', label: 'System', icon: Monitor },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Settings
          </h1>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            {isDemoMode
              ? 'Manage workspace defaults, quote guardrails, and appearance.'
              : 'Manage workspace defaults, quote guardrails, appearance, and operational audit logs.'}
          </p>
        </div>
        <button
          type="button"
          onClick={handleSaveSettings}
          disabled={isSaving || !draft}
          className="inline-flex items-center gap-1.5 self-start sm:self-auto rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors"
        >
          {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
          Save Settings
        </button>
      </div>

      <ProfileWorkspace />

      {/* Appearance */}
      <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
        <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">Appearance</h2>
        <div className="flex flex-wrap gap-2">
          {themeOptions.map((opt) => {
            const Icon = opt.icon;
            const active = preference === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => setPreference(opt.value)}
                className={`inline-flex items-center gap-2 rounded-md border px-3.5 py-2 text-xs font-medium transition-colors ${
                  active
                    ? 'border-[#172554] bg-[#172554] text-white dark:border-[#3B82F6] dark:bg-[#3B82F6]'
                    : 'border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] text-[#0F172A] dark:text-[#F8FAFC]'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {opt.label}
              </button>
            );
          })}
        </div>
      </section>

      {(!isDemoMode && isLoading) || !draft ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-6 text-sm text-[#64748B] dark:text-[#94A3B8]">
          Loading portal settings…
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* General */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4">
            <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">General</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Application Name
                </label>
                <input
                  type="text"
                  value={draft.general.app_name}
                  onChange={(e) =>
                    setDraft((p) => p && { ...p, general: { ...p.general, app_name: e.target.value } })
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Default Currency
                </label>
                <input
                  type="text"
                  value={draft.general.default_currency}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && { ...p, general: { ...p.general, default_currency: e.target.value } }
                    )
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Default Timezone
                </label>
                <input
                  type="text"
                  value={draft.general.default_timezone}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && { ...p, general: { ...p.general, default_timezone: e.target.value } }
                    )
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Quote Validity (days)
                </label>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={draft.general.default_quote_validity_days}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && {
                          ...p,
                          general: {
                            ...p.general,
                            default_quote_validity_days: Number(e.target.value),
                          },
                        }
                    )
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
            </div>
          </section>

          {/* Quote Limits */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4">
            <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              Quote Guardrails
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Max Positive Adjustment (USD)
                </label>
                <input
                  type="number"
                  value={draft.quotes.max_positive_market_adj_usd}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && {
                          ...p,
                          quotes: {
                            ...p.quotes,
                            max_positive_market_adj_usd: Number(e.target.value),
                          },
                        }
                    )
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Max Negative Adjustment (USD)
                </label>
                <input
                  type="number"
                  value={draft.quotes.max_negative_market_adj_usd}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && {
                          ...p,
                          quotes: {
                            ...p.quotes,
                            max_negative_market_adj_usd: Number(e.target.value),
                          },
                        }
                    )
                  }
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <label className="sm:col-span-2 inline-flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                <input
                  type="checkbox"
                  checked={draft.quotes.auto_flag_expired}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && {
                          ...p,
                          quotes: { ...p.quotes, auto_flag_expired: e.target.checked },
                        }
                    )
                  }
                  className="rounded border-slate-300"
                />
                Automatically flag unapproved quotes past their validity date
              </label>
            </div>
          </section>

          {/* AI Assistant */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              AI Assistant
            </h2>
            <label className="flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
              <input
                type="checkbox"
                checked={draft.ai.assistant_enabled}
                onChange={(e) =>
                  setDraft(
                    (p) => p && { ...p, ai: { ...p.ai, assistant_enabled: e.target.checked } }
                  )
                }
                className="rounded border-slate-300"
              />
              Enable AI Assistant
            </label>
            {!isDemoMode && (
              <label className="flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                <input
                  type="checkbox"
                  checked={draft.ai.persist_session_in_browser}
                  onChange={(e) =>
                    setDraft(
                      (p) =>
                        p && {
                          ...p,
                          ai: { ...p.ai, persist_session_in_browser: e.target.checked },
                        }
                    )
                  }
                  className="rounded border-slate-300"
                />
                Remember assistant conversation in this browser
              </label>
            )}
            <label className="flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
              <input
                type="checkbox"
                checked={draft.ai.allow_drawer_shortcut}
                onChange={(e) =>
                  setDraft(
                    (p) =>
                      p && { ...p, ai: { ...p.ai, allow_drawer_shortcut: e.target.checked } }
                  )
                }
                className="rounded border-slate-300"
              />
              Allow floating Assistant drawer shortcut in top bar
            </label>
          </section>

          {/* Integration status — same shared model as everywhere else */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
            <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              Integrations
            </h2>
            <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
              {integrations.map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                  <span className="text-xs text-[#0F172A] dark:text-[#F8FAFC]">{item.name}</span>
                  <span className="flex items-center gap-3">
                    <span className="hidden sm:inline text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                      {lastCheckedLabel(item)}
                    </span>
                    <StatusLabel label={item.status} />
                  </span>
                </li>
              ))}
            </ul>
          </section>

          {/* Runtime Admin Header (owner/live only) or calm demo workspace notice */}
          {showAdminHeader ? (
            <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <KeyRound className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
                  <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                    Runtime Admin Header
                  </h2>
                </div>
                <StatusLabel label={draft.security.admin_key_enforced ? 'Active' : 'Inactive'} />
              </div>
              <p className="text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
                Live mode requires <code className="font-mono">DEMO_MODE=false</code> and{' '}
                <code className="font-mono">ADMIN_API_KEY</code> on the server, plus a matching{' '}
                <code className="font-mono">X-Admin-Key</code> entered here (memory only).
              </p>
              <div className="flex items-center gap-2">
                <input
                  type="password"
                  value={adminKeyInput}
                  onChange={(e) => setAdminKeyInput(e.target.value)}
                  placeholder="X-Admin-Key (in memory only)"
                  className="flex-1 min-w-0 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
                <button
                  type="button"
                  onClick={handleApplyAdminKey}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6]"
                >
                  Apply
                </button>
              </div>
            </section>
          ) : (
            <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 flex items-start gap-3">
              <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-[#3B82F6] dark:text-[#60A5FA]" />
              <div className="space-y-1">
                <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                  Demo Workspace
                </h2>
                <p className="text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
                  Demo workspace — live integrations and owner settings are not available in the
                  public demo.
                </p>
              </div>
            </section>
          )}
        </div>
      )}

      {/* Operational Audit Log (live owner workspace only) */}
      {!isDemoMode && (
        <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
          <div className="flex items-center justify-between px-5 py-4 border-b border-[#E2E8F0] dark:border-[#273449]">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Operational Audit Log
              </h2>
            </div>
            <button
              type="button"
              onClick={() => refetchAudit()}
              className="text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
            >
              Refresh
            </button>
          </div>

          {auditError ? (
            <p className="p-5 text-xs text-[#DC2626] dark:text-[#F87171]">
              Unable to load audit log. Provide the runtime admin key if required by the server.
            </p>
          ) : displayedAuditLogs.length === 0 ? (
            <p className="p-5 text-xs text-[#64748B] dark:text-[#94A3B8]">
              No audit events recorded yet.
            </p>
          ) : (
            <div className="qf-table-wrap overflow-x-auto">
              <table className="qf-table w-full min-w-[760px] text-left border-collapse">
                <thead>
                  <tr className="border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] text-[11px] font-semibold uppercase tracking-wide text-[#64748B] dark:text-[#94A3B8]">
                    <th className="px-4 py-2.5">Timestamp</th>
                    <th className="px-4 py-2.5">Action</th>
                    <th className="px-4 py-2.5">Resource</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5">Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-xs">
                  {displayedAuditLogs.map((entry) => (
                    <tr key={entry.id}>
                      <td className="px-4 py-2.5 font-mono text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {formatDateTime(entry.timestamp)}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                        {entry.action}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {entry.resource_id}
                      </td>
                      <td className="px-4 py-2.5 whitespace-nowrap">
                        <StatusLabel
                          label={
                            entry.status === 'success'
                              ? 'Confirmed'
                              : entry.status === 'rejected'
                                ? 'Pending'
                                : 'Failed'
                          }
                        />
                      </td>
                      <td className="px-4 py-2.5 text-[#0F172A] dark:text-[#F8FAFC]">
                        {entry.summary}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
