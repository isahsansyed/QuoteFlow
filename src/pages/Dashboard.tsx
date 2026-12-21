import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Layers,
  Users,
  FileText,
  Send,
  CheckCircle2,
  CalendarDays,
  Plus,
  UserPlus,
  TrendingUp,
  CalendarPlus,
  Bot,
  ArrowUpRight,
  RefreshCw,
} from 'lucide-react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  AreaChart,
  Area,
  PieChart,
  Pie,
  Cell,
} from 'recharts';
import { api, extractApiError } from '../services/api';
import { formatCurrency } from '../utils/calculator';
import { formatDateTime, formatRelativeTime } from '../utils/date';
import { useTheme } from '../context/ThemeContext';
import { useDemo } from '../context/DemoContext';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { useAssistant } from '../context/AssistantContext';
import { useToast } from '../context/ToastContext';
import { ErrorPanel } from '../components/common/StateViews';
import type { ActivityEvent, DashboardSummary, MonthlyPerformancePoint } from '../types';

const STATUS_COLORS: Record<string, string> = {
  Draft: '#64748B',
  Sent: '#3B82F6',
  Approved: '#16A34A',
};

export function Dashboard() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { resolved } = useTheme();
  const { setDrawerOpen } = useAssistant();
  const {
    isDemoMode,
    isDemoReady,
    summary: demoSummary,
    analytics: demoAnalytics,
    activity: demoActivity,
    openSheetsSyncSimulation,
  } = useDemo();
  const { gate, get: getIntegration } = useIntegrationStatus();
  const sheetsIntegration = getIntegration('google_sheets');
  const sheetsGate = gate('google_sheets');
  const isDark = resolved === 'dark';
  const [syncingSheets, setSyncingSheets] = useState(false);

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
    staleTime: 30_000,
  });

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
      const res = await api.post<{
        ok: boolean;
        message: string;
        last_synced_at: string | null;
      }>('/sheets/sync');
      await queryClient.invalidateQueries();
      toast('success', 'Refreshed from Google Sheets', res.data.message);
    } catch (err) {
      await queryClient.invalidateQueries({ queryKey: ['sheets-status'] });
      await queryClient.invalidateQueries({ queryKey: ['integrations-status'] });
      toast('error', 'Sheets sync failed', extractApiError(err));
    } finally {
      setSyncingSheets(false);
    }
  };

  const summaryQuery = useQuery({
    queryKey: ['dashboard-summary'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/dashboard/summary');
      return res.data as { summary: DashboardSummary; data_mode: 'live' | 'demo' };
    },
  });

  const analyticsQuery = useQuery({
    queryKey: ['dashboard-analytics'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/dashboard/analytics');
      return res.data as {
        monthly_performance: MonthlyPerformancePoint[];
        status_distribution: Array<{ status: string; count: number }>;
        total_approved_revenue_usd: number;
      };
    },
  });

  const activityQuery = useQuery({
    queryKey: ['dashboard-activity'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/dashboard/activity');
      return res.data as {
        activity: ActivityEvent[];
        derived_from_records: boolean;
      };
    },
  });

  const isError = !isDemoMode && (summaryQuery.isError || analyticsQuery.isError);
  const errorMsg = extractApiError(summaryQuery.error || analyticsQuery.error);

  const summary = isDemoMode ? (isDemoReady ? demoSummary : undefined) : summaryQuery.data?.summary;
  const analyticsData = isDemoMode ? demoAnalytics : analyticsQuery.data;
  const activityList = isDemoMode ? demoActivity : activityQuery.data?.activity || [];
  const monthlyPerformance = analyticsData?.monthly_performance || [];
  const hasMultiplePeriods = monthlyPerformance.length > 1;
  const statusTotal = (analyticsData?.status_distribution || []).reduce(
    (sum, item) => sum + item.count,
    0
  );
  const summaryLoading = isDemoMode ? !isDemoReady : summaryQuery.isLoading;
  const analyticsLoading = isDemoMode ? !isDemoReady : analyticsQuery.isLoading;
  const activityLoading = isDemoMode ? !isDemoReady : activityQuery.isLoading;

  const kpis = [
    {
      label: 'Active Services',
      value: summary ? String(summary.active_services) : '—',
      subtext: summary ? `${summary.total_services} total in rate card` : 'Loading rate card',
      icon: Layers,
      to: '/services',
    },
    {
      label: 'Total Clients',
      value: summary ? String(summary.total_clients) : '—',
      subtext: 'Active accounts & leads',
      icon: Users,
      to: '/clients',
    },
    {
      label: 'Total Quotes',
      value: summary ? String(summary.total_quotes) : '—',
      subtext: 'All pipeline stages',
      icon: FileText,
      to: '/quotes',
    },
    {
      label: 'Quotes Sent',
      value: summary ? String(summary.quotes_sent) : '—',
      subtext: 'Awaiting client sign-off',
      icon: Send,
      to: '/quotes',
    },
    {
      label: 'Approved Quotes',
      value: summary ? String(summary.approved_quotes) : '—',
      subtext: summary ? `${formatCurrency(summary.approved_revenue_usd)} total value` : 'Calculating',
      icon: CheckCircle2,
      to: '/quotes',
    },
    {
      label: 'Upcoming Bookings',
      value: summary ? String(summary.upcoming_bookings) : '—',
      subtext: 'Scheduled client calls',
      icon: CalendarDays,
      to: '/bookings',
    },
  ];

  const gridStroke = isDark ? '#273449' : '#E2E8F0';
  const tickFill = isDark ? '#A8B8CC' : '#52657C';
  const tooltipStyle = {
    backgroundColor: isDark ? '#172033' : '#FFFFFF',
    borderColor: isDark ? '#273449' : '#E2E8F0',
    color: isDark ? '#F8FAFC' : '#0F172A',
    borderRadius: '8px',
    fontSize: '12px',
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-2xl font-bold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Operations Overview
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            {isDemoMode
              ? 'Sample quote pipeline, approved revenue, and scheduled client engagements.'
              : 'Live quote pipeline, approved revenue, and scheduled client engagements.'}
          </p>
          {isDemoMode ? (
            <p className="mt-1 text-[11px] font-mono text-[#64748B] dark:text-[#94A3B8]">
              Demo session storage — changes update KPIs, charts, and Recent Activity in this session.
            </p>
          ) : (
            sheetsIntegration && (
              <p className="mt-1 text-[11px] font-mono text-[#64748B] dark:text-[#94A3B8]">
                Google Sheets: {sheetsIntegration.status}
                {sheetsStatusQuery.data?.last_synced_at
                  ? ` · Sheets last synced: ${formatDateTime(sheetsStatusQuery.data.last_synced_at)}`
                  : ''}
              </p>
            )
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleSyncSheets}
            disabled={(!isDemoMode && !sheetsGate.allowed) || syncingSheets}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 disabled:opacity-50 transition-colors whitespace-nowrap"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncingSheets ? 'animate-spin' : ''}`} />
            {syncingSheets ? 'Syncing…' : isDemoMode ? 'Simulate Sheets Sync (demo)' : 'Refresh from Sheets'}
          </button>
          <button
            type="button"
            onClick={() => navigate('/quote-builder')}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap"
          >
            <Plus className="w-3.5 h-3.5" />
            Create New Quote
          </button>
          <button
            type="button"
            onClick={() => navigate('/clients?new=1')}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap"
          >
            <UserPlus className="w-3.5 h-3.5 text-[#64748B] dark:text-[#94A3B8]" />
            Add Client
          </button>
          <button
            type="button"
            onClick={() => navigate('/quote-builder?research=1')}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap"
          >
            <TrendingUp className="w-3.5 h-3.5 text-[#64748B] dark:text-[#94A3B8]" />
            Research Market Rates
          </button>
          <button
            type="button"
            onClick={() => navigate('/bookings?new=1')}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap"
          >
            <CalendarPlus className="w-3.5 h-3.5 text-[#64748B] dark:text-[#94A3B8]" />
            Book a Meeting
          </button>
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap"
          >
            <Bot className="w-3.5 h-3.5 text-[#3B82F6] dark:text-[#60A5FA]" />
            Open AI Assistant
          </button>
        </div>
      </div>

      {isError && (
        <ErrorPanel
          message={errorMsg}
          onRetry={() => {
            summaryQuery.refetch();
            analyticsQuery.refetch();
            activityQuery.refetch();
          }}
        />
      )}

      <section
        aria-label="Key Performance Indicators"
        className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4"
      >
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <button
              key={kpi.label}
              type="button"
              onClick={() => navigate(kpi.to)}
              className="group text-left rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-4 hover:border-[#3B82F6]/60 dark:hover:border-[#60A5FA]/60 transition-colors"
            >
              <div className="flex items-center justify-between text-[#64748B] dark:text-[#94A3B8]">
                <span className="text-xs font-medium">{kpi.label}</span>
                <Icon className="w-4 h-4 shrink-0" />
              </div>
              <div className="mt-2.5 font-mono text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC] tabular-nums">
                {summaryLoading ? (
                  <div className="h-7 w-14 rounded bg-slate-200 dark:bg-slate-800 animate-pulse" />
                ) : (
                  kpi.value
                )}
              </div>
              <p className="mt-1 text-xs text-[#64748B] dark:text-[#94A3B8]">
                {kpi.subtext}
              </p>
            </button>
          );
        })}
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5">
          <div className="flex items-center justify-between gap-2 mb-4">
            <div>
              <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Quote Performance
              </h3>
              <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                {isDemoMode
                  ? 'Monthly quotes created, sent, and approved in the sample data'
                  : 'Monthly quotes created, sent, and approved in this workspace'}
              </p>
            </div>
            <div className="flex items-center gap-3 text-xs text-[#64748B] dark:text-[#94A3B8]">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-xs bg-[#172554] dark:bg-[#60A5FA]" />
                Created
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-xs bg-[#3B82F6]" />
                Sent
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-xs bg-[#16A34A]" />
                Approved
              </span>
            </div>
          </div>

          <div className="h-64 w-full">
            {analyticsLoading ? (
              <div className="h-full w-full rounded bg-slate-100 dark:bg-slate-800/50 animate-pulse" />
            ) : !hasMultiplePeriods ? (
              <div className="h-full flex flex-col items-center justify-center text-center px-4">
                {monthlyPerformance.length === 1 && (
                  <p className="text-sm text-[#0F172A] dark:text-[#F8FAFC]">
                    {monthlyPerformance[0].month}: {monthlyPerformance[0].created} created ·{' '}
                    {monthlyPerformance[0].sent} sent · {monthlyPerformance[0].approved} approved
                  </p>
                )}
                <p className="mt-1 text-xs text-[#64748B] dark:text-[#94A3B8]">
                  More data will appear here as quotes are created.
                </p>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <BarChart
                  data={monthlyPerformance}
                  margin={{ top: 8, right: 8, left: -18, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                  <XAxis
                    dataKey="month"
                    tick={{ fill: tickFill, fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fill: tickFill, fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Bar
                    dataKey="created"
                    name="Created"
                    fill={isDark ? '#60A5FA' : '#172554'}
                    radius={[3, 3, 0, 0]}
                    maxBarSize={24}
                  />
                  <Bar dataKey="sent" name="Sent" fill="#3B82F6" radius={[3, 3, 0, 0]} maxBarSize={24} />
                  <Bar
                    dataKey="approved"
                    name="Approved"
                    fill="#16A34A"
                    radius={[3, 3, 0, 0]}
                    maxBarSize={24}
                  />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="lg:col-span-5 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5">
          <div className="flex items-start justify-between gap-2 mb-4">
            <div>
              <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Revenue Overview
              </h3>
              <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                Approved quote value over available periods
              </p>
            </div>
            <div className="text-right">
              <p className="font-mono text-lg font-semibold text-[#0F172A] dark:text-[#F8FAFC] tabular-nums">
                {formatCurrency(analyticsData?.total_approved_revenue_usd ?? 0)}
              </p>
              <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">Total Approved</p>
            </div>
          </div>

          <div className="h-64 w-full">
            {analyticsLoading ? (
              <div className="h-full w-full rounded bg-slate-100 dark:bg-slate-800/50 animate-pulse" />
            ) : !hasMultiplePeriods ? (
              <div className="h-full flex flex-col items-center justify-center text-center px-4">
                <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                  More data will appear here as quotes are created.
                </p>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <AreaChart
                  data={monthlyPerformance}
                  margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                  <XAxis
                    dataKey="month"
                    tick={{ fill: tickFill, fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: tickFill, fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(v) => `$${v}`}
                  />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    formatter={(val: unknown) => [formatCurrency(Number(val)), 'Approved Revenue']}
                  />
                  <Area
                    type="linear"
                    dataKey="revenue_usd"
                    stroke={isDark ? '#60A5FA' : '#3B82F6'}
                    fill={isDark ? '#60A5FA' : '#3B82F6'}
                    fillOpacity={0.14}
                    strokeWidth={2}
                  />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-4 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 flex flex-col">
          <div>
            <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              Quote Status Distribution
            </h3>
            <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
              Breakdown across Draft, Sent, and Approved
            </p>
          </div>

          <div className="h-48 w-full my-2">
            {analyticsLoading ? (
              <div className="h-full w-full rounded bg-slate-100 dark:bg-slate-800/50 animate-pulse" />
            ) : statusTotal === 0 ? (
              <div className="h-full flex items-center justify-center text-center px-4">
                <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                  No quotes yet. More data will appear here as quotes are created.
                </p>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <PieChart>
                  <Pie
                    data={analyticsData?.status_distribution || []}
                    dataKey="count"
                    nameKey="status"
                    cx="50%"
                    cy="50%"
                    innerRadius={48}
                    outerRadius={72}
                    paddingAngle={2}
                  >
                    {(analyticsData?.status_distribution || []).map((entry) => (
                      <Cell key={entry.status} fill={STATUS_COLORS[entry.status] || '#64748B'} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={tooltipStyle} />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>

          <div className="mt-auto divide-y divide-[#E2E8F0] dark:divide-[#273449] border-t border-[#E2E8F0] dark:border-[#273449]">
            {(analyticsData?.status_distribution || []).map((item) => (
              <div key={item.status} className="flex items-center justify-between py-2 text-xs">
                <span className="inline-flex items-center gap-2 text-[#0F172A] dark:text-[#F8FAFC] font-medium">
                  <span
                    className="w-2.5 h-2.5 rounded-xs"
                    style={{ backgroundColor: STATUS_COLORS[item.status] || '#64748B' }}
                  />
                  {item.status}
                </span>
                <span className="font-mono tabular-nums text-[#64748B] dark:text-[#94A3B8]">
                  {item.count}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5">
          <div className="flex items-start justify-between gap-4 mb-4">
            <div>
              <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                Recent Activity
              </h3>
              <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                {isDemoMode || activityQuery.data?.derived_from_records
                  ? 'Derived chronologically from Clients, Quotes, and Bookings timestamps.'
                  : 'Latest workspace events.'}
              </p>
            </div>
            <button
              type="button"
              onClick={() => navigate('/quotes')}
              className="inline-flex items-center gap-1 text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
            >
              View Pipeline
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>

          {activityLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <div
                  key={i}
                  className="h-11 rounded bg-slate-100 dark:bg-slate-800/60 animate-pulse"
                />
              ))}
            </div>
          ) : activityList.length === 0 ? (
            <p className="py-10 text-center text-sm text-[#64748B] dark:text-[#94A3B8]">
              No activity yet. Create a quote or booking and it will appear here.
            </p>
          ) : (
            <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449]">
              {activityList.slice(0, 8).map((ev) => (
                <li key={ev.id}>
                  <button
                    type="button"
                    onClick={() => navigate(ev.route)}
                    className="w-full py-2.5 flex items-center justify-between gap-4 text-left hover:bg-slate-50/80 dark:hover:bg-slate-800/40 px-2 -mx-2 rounded transition-colors"
                  >
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-[#0F172A] dark:text-[#F8FAFC] truncate">
                        {ev.title}
                      </p>
                      <p className="text-xs text-[#64748B] dark:text-[#94A3B8] truncate">
                        {ev.detail}
                      </p>
                    </div>
                    <span className="text-xs text-[#64748B] dark:text-[#94A3B8] font-mono tabular-nums whitespace-nowrap shrink-0">
                      {formatRelativeTime(ev.timestamp)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
