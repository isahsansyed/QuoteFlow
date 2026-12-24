import React, { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  LayoutDashboard,
  Layers,
  Calculator,
  Users,
  FileText,
  CalendarDays,
  Bot,
  Settings,
  Plug,
  Search,
  Sun,
  Moon,
  RefreshCw,
  Menu,
  X,
  PanelLeftClose,
  PanelLeftOpen,
  AlertTriangle,
  RotateCcw,
} from 'lucide-react';
import { api, extractApiError } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import { useTheme } from '../../context/ThemeContext';
import { useDemo } from '../../context/DemoContext';
import { useAssistant } from '../../context/AssistantContext';
import { useAuth } from '../../context/AuthContext';
import { ChatPanel } from '../assistant/ChatPanel';
import { formatDate, formatDateTime } from '../../utils/date';
import { useIntegrationStatus } from '../../hooks/useIntegrationStatus';

interface NavSection {
  title: string;
  items: Array<{
    to: string;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }>;
}

const NAV_SECTIONS: NavSection[] = [
  {
    title: 'Main',
    items: [
      { to: '/', label: 'Overview', icon: LayoutDashboard },
      { to: '/services', label: 'Services & Rate Card', icon: Layers },
      { to: '/quote-builder', label: 'Quote Builder', icon: Calculator },
      { to: '/clients', label: 'Clients', icon: Users },
      { to: '/quotes', label: 'Quotes Pipeline', icon: FileText },
      { to: '/bookings', label: 'Bookings & Calendar', icon: CalendarDays },
    ],
  },
  {
    title: 'AI & Automation',
    items: [{ to: '/assistant', label: 'AI Assistant', icon: Bot }],
  },
  {
    title: 'System',
    items: [
      { to: '/settings', label: 'Settings', icon: Settings },
      { to: '/integrations', label: 'Integrations & Status', icon: Plug },
    ],
  },
];

const ROUTE_TITLES: Record<string, string> = {
  '/': 'Overview',
  '/services': 'Services & Rate Card',
  '/quote-builder': 'Quote Builder',
  '/clients': 'Clients Directory',
  '/quotes': 'Quotes Pipeline',
  '/bookings': 'Bookings & Calendar',
  '/assistant': 'AI Assistant',
  '/settings': 'Settings',
  '/integrations': 'Integrations & Connection Status',
};

export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { resolved, toggleTheme } = useTheme();
  const { drawerOpen, setDrawerOpen } = useAssistant();
  const { user: authUser, logout } = useAuth();
  const {
    health: healthData,
    isDemoMode,
    openSheetsSyncSimulation,
    resetDemo,
    isResetting,
  } = useDemo();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { toast } = useToast();
  const [globalSearch, setGlobalSearch] = useState('');
  const [syncingSheets, setSyncingSheets] = useState(false);

  // Single shared integration-status source (Step 4).
  const { get: getIntegration, gate: integrationGate, isFetching: refreshingStatus } =
    useIntegrationStatus();
  const n8nStatusLabel = getIntegration('n8n_mcp_client')?.status ?? 'Checking…';
  const sheetsGate = integrationGate('google_sheets');
  const pageTitle = ROUTE_TITLES[location.pathname] || 'QuoteFlow';
  const todayLabel = formatDate(new Date());

  const handleGlobalSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const q = globalSearch.trim();
    if (!q) return;
    if (/^SRV-/i.test(q)) {
      navigate(`/services?search=${encodeURIComponent(q)}`);
    } else if (/^QT-/i.test(q)) {
      navigate(`/quotes?search=${encodeURIComponent(q)}`);
    } else if (/^CLI-/i.test(q) || q.includes('@')) {
      navigate(`/clients?search=${encodeURIComponent(q)}`);
    } else {
      navigate(`/quotes?search=${encodeURIComponent(q)}`);
    }
  };

  const handleRefreshAll = async () => {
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
      toast('success', 'Synced from Google Sheets', res.data.message);
    } catch (err) {
      await queryClient.invalidateQueries();
      toast('error', 'Sheets sync failed', extractApiError(err));
    } finally {
      setSyncingSheets(false);
    }
  };

  const renderSidebarContent = (isMobile = false) => (
    <div className="flex flex-col h-full bg-white dark:bg-[#111827] border-r border-[#E2E8F0] dark:border-[#273449]">
      <div className="flex items-center justify-between h-14 px-4 border-b border-[#E2E8F0] dark:border-[#273449] shrink-0">
        <NavLink
          to="/"
          onClick={() => isMobile && setMobileOpen(false)}
          className="flex items-center gap-2.5 min-w-0"
        >
          <div className="w-8 h-8 rounded-md bg-[#172554] dark:bg-[#3B82F6] flex items-center justify-center shrink-0">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              className="w-4.5 h-4.5 text-white"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M4 7h16M4 12h10M4 17h7" />
              <path d="M16 14l2 2 4-4" />
            </svg>
          </div>
          {(!collapsed || isMobile) && (
            <div className="min-w-0">
              <div className="font-display text-sm font-bold tracking-tight text-[#0F172A] dark:text-[#F8FAFC] leading-tight truncate">
                QuoteFlow
              </div>
              <div className="text-[11px] text-[#64748B] dark:text-[#94A3B8] leading-tight truncate">
                Client Operations
              </div>
            </div>
          )}
        </NavLink>

        {isMobile ? (
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation menu"
            className="p-1.5 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC] rounded"
          >
            <X className="w-4 h-4" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="hidden lg:inline-flex p-1.5 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC] rounded"
          >
            {collapsed ? (
              <PanelLeftOpen className="w-4 h-4" />
            ) : (
              <PanelLeftClose className="w-4 h-4" />
            )}
          </button>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-6">
        {NAV_SECTIONS.map((section) => (
          <div key={section.title} className="space-y-1">
            {(!collapsed || isMobile) && (
              <p className="px-2.5 pb-1 text-[11px] font-semibold tracking-wide text-[#64748B] dark:text-[#94A3B8]">
                {section.title}
              </p>
            )}
            {section.items.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  onClick={() => isMobile && setMobileOpen(false)}
                  title={collapsed && !isMobile ? item.label : undefined}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[13.5px] font-medium transition-colors whitespace-nowrap ${
                      isActive
                        ? 'bg-[#172554]/8 dark:bg-[#60A5FA]/15 text-[#172554] dark:text-[#60A5FA]'
                        : 'text-[#64748B] dark:text-[#94A3B8] hover:bg-slate-100/80 dark:hover:bg-slate-800/60 hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {(!collapsed || isMobile) && <span className="truncate">{item.label}</span>}
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      {isMobile && (
        <div className="border-t border-[#E2E8F0] dark:border-[#273449] px-4 py-3 space-y-3">
          <form onSubmit={(e) => { handleGlobalSearch(e); setMobileOpen(false); }}>
            <div className="relative">
              <Search className="w-4 h-4 text-[#64748B] dark:text-[#94A3B8] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="search"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Search quotes, clients, SRV-01..."
                aria-label="Search quotes, clients, and services"
                className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] pl-9 pr-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] placeholder:text-[#64748B] dark:placeholder:text-[#94A3B8] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
              />
            </div>
          </form>
          <div className="flex flex-wrap items-center gap-2">
            <NavLink
              to="/integrations"
              onClick={() => setMobileOpen(false)}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1.5 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap"
              title="View integration connection status"
            >
              <span>n8n:</span>
              <span className={n8nStatusLabel === 'Connected' ? 'text-[#16A34A] dark:text-[#4ADE80]' : n8nStatusLabel === 'Connection error' ? 'text-[#DC2626] dark:text-[#F87171]' : 'text-[#0F172A] dark:text-[#F8FAFC]'}>
                {n8nStatusLabel}
              </span>
            </NavLink>
            <button
              type="button"
              onClick={() => { setMobileOpen(false); handleRefreshAll(); }}
              disabled={syncingSheets || (!isDemoMode && !sheetsGate.allowed)}
              aria-label={isDemoMode ? 'Simulate Sheets sync (demo)' : 'Refresh from Sheets'}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] text-xs font-medium text-[#64748B] dark:text-[#94A3B8] disabled:opacity-50 whitespace-nowrap"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncingSheets || refreshingStatus ? 'animate-spin' : ''}`} />
              {syncingSheets ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Sync Sheets'}
            </button>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] text-xs font-medium text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap"
            >
              {resolved === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
              {resolved === 'dark' ? 'Light' : 'Dark'}
            </button>
          </div>
          <p className="text-xs text-[#64748B] dark:text-[#94A3B8] font-mono tabular-nums">{todayLabel}</p>
        </div>
      )}

      {(!collapsed || isMobile) && (
        <div className="border-t border-[#E2E8F0] dark:border-[#273449] px-4 py-3 text-xs text-[#64748B] dark:text-[#94A3B8]">
          <div className="flex items-center justify-between">
            <span>Workspace Mode</span>
            <span className="font-mono font-medium text-[#0F172A] dark:text-[#F8FAFC]">
              {authUser ? 'Live' : !isDemoMode && healthData?.data_mode === 'live' ? 'Live' : 'Demo Mode'}
            </span>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[#F8FAFC] dark:bg-[#0B1120] text-[#0F172A] dark:text-[#F8FAFC]">
      <aside
        className={`hidden lg:block shrink-0 sticky top-0 h-screen transition-[width] duration-200 ${
          collapsed ? 'w-[68px]' : 'w-[248px]'
        }`}
      >
        {renderSidebarContent(false)}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-950/50" onClick={() => setMobileOpen(false)} />
          <div className="relative z-10 w-[264px] max-w-[85vw] h-full">
            {renderSidebarContent(true)}
          </div>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-[#E2E8F0] dark:border-[#273449] bg-white/95 dark:bg-[#111827]/95 backdrop-blur-sm px-4 lg:px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="lg:hidden p-1.5 -ml-1.5 rounded text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 min-w-0">
              <span className="hidden sm:inline text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                QuoteFlow
              </span>
              <span className="hidden sm:inline text-xs text-[#64748B]/60">/</span>
              <h1 className="text-sm sm:text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC] truncate">
                {pageTitle}
              </h1>
            </div>
          </div>

          <form
            onSubmit={handleGlobalSearch}
            className="hidden md:flex items-center flex-1 max-w-sm"
          >
            <div className="relative w-full">
              <Search className="w-3.5 h-3.5 text-[#64748B] dark:text-[#94A3B8] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="search"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Search quotes, clients, SRV-01..."
                className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] pl-8 pr-3 py-1.5 text-xs text-[#0F172A] dark:text-[#F8FAFC] placeholder:text-[#64748B] dark:placeholder:text-[#94A3B8] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
              />
            </div>
          </form>

          <div className="flex items-center gap-2 shrink-0">
            <span className="hidden xl:inline text-xs text-[#64748B] dark:text-[#94A3B8] font-mono tabular-nums whitespace-nowrap pr-1">
              {todayLabel}
            </span>

            <NavLink
              to="/integrations"
              className="hidden sm:inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1.5 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap"
              title="View integration connection status"
            >
              <span>n8n:</span>
              <span
                className={
                  n8nStatusLabel === 'Connected'
                    ? 'text-[#16A34A] dark:text-[#4ADE80]'
                    : n8nStatusLabel === 'Connection error'
                      ? 'text-[#DC2626] dark:text-[#F87171]'
                      : 'text-[#0F172A] dark:text-[#F8FAFC]'
                }
              >
                {n8nStatusLabel}
              </span>
            </NavLink>

            <button
              type="button"
              onClick={handleRefreshAll}
              disabled={syncingSheets || (!isDemoMode && !sheetsGate.allowed)}
              title={
                isDemoMode
                  ? 'Demo simulation — no real record, document, or workflow call will be made.'
                  : !sheetsGate.allowed
                    ? (sheetsGate.reason ?? 'Google Sheets sync unavailable')
                    : healthData?.last_sheets_synced_at
                      ? `Refresh from Sheets (last synced: ${formatDateTime(healthData.last_sheets_synced_at)})`
                      : 'Refresh from Sheets'
              }
              aria-label={isDemoMode ? 'Simulate Sheets sync (demo)' : 'Refresh from Sheets'}
              className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 disabled:opacity-50 transition-colors whitespace-nowrap"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${syncingSheets || refreshingStatus ? 'animate-spin' : ''}`}
              />
              <span className="hidden md:inline">
                {syncingSheets ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Sync Sheets'}
              </span>
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              title={resolved === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              aria-label="Toggle color theme"
              className="hidden sm:inline-flex p-2 rounded-md border border-[#E2E8F0] dark:border-[#273449] text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors"
            >
              {resolved === 'dark' ? (
                <Sun className="w-3.5 h-3.5" />
              ) : (
                <Moon className="w-3.5 h-3.5" />
              )}
            </button>

            {authUser ? (
              <span className="hidden md:inline-flex items-center gap-2 text-xs text-[#64748B] dark:text-[#94A3B8]">
                <span className="max-w-[160px] truncate" title={authUser.email}>
                  {authUser.display_name || authUser.email}
                  {authUser.role === 'super_admin' ? ' · Admin' : ''}
                </span>
                {authUser.role === 'super_admin' && (
                  <NavLink
                    to="/admin"
                    className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
                  >
                    Admin
                  </NavLink>
                )}
                <button
                  type="button"
                  onClick={() => void logout()}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1.5 font-medium hover:text-[#0F172A] dark:hover:text-[#F8FAFC] whitespace-nowrap"
                >
                  Log out
                </button>
              </span>
            ) : (
              <NavLink
                to="/login"
                className="inline-flex items-center rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1.5 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] whitespace-nowrap"
              >
                Log in
              </NavLink>
            )}

            <button
              type="button"
              aria-label="Open AI Assistant"
              onClick={() => setDrawerOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap shrink-0"
            >
              <Bot className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">AI Assistant</span>
            </button>
          </div>
        </header>

        {isDemoMode ? (
          <div className="border-b border-blue-200/80 dark:border-blue-900/50 bg-blue-50/75 dark:bg-blue-950/30 px-4 lg:px-6 py-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-[#172554] dark:text-blue-200 font-medium">
              Interactive demo with sample data — built by Syed Ahsan Ali Shah.
            </span>
            <button
              type="button"
              onClick={resetDemo}
              disabled={isResetting}
              className="inline-flex items-center gap-1.5 rounded border border-blue-300 dark:border-blue-800 bg-white dark:bg-[#0B1120] px-2.5 py-1 text-[11px] font-medium text-[#172554] dark:text-[#60A5FA] hover:bg-blue-50 dark:hover:bg-blue-950/60 transition-colors disabled:opacity-50 whitespace-nowrap"
            >
              <RotateCcw className={`w-3 h-3 ${isResetting ? 'animate-spin' : ''}`} />
              Reset demo
            </button>
          </div>
        ) : (
          healthData?.data_mode === 'demo' && (
            <div className="border-b border-amber-200/80 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/25 px-4 lg:px-6 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 text-amber-900 dark:text-amber-200">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-[#D97706]" />
                <span>
                  <strong>Local fallback active.</strong> Google Sheets credentials are not set in
                  the live environment.
                </span>
              </div>
              <NavLink
                to="/integrations"
                className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
              >
                Review Integrations →
              </NavLink>
            </div>
          )
        )}

        <main className="flex-1 p-4 lg:p-6 max-w-[1440px] w-full min-w-0 mx-auto">
          <Outlet />
        </main>

        {isDemoMode && (
          <footer
            className={`border-t border-[#E2E8F0] dark:border-[#273449] px-4 lg:px-6 pt-4 text-center text-xs leading-relaxed text-[#52637A] dark:text-[#A8B6C8] ${
              location.pathname === '/quote-builder' ? 'pb-28 xl:pb-5' : 'pb-5'
            }`}
          >
            QuoteFlow — built by Syed Ahsan Ali Shah, AI Engineer. Portfolio:{' '}
            <a
              href="https://isahsansyed.github.io/portfolio/"
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-[#172554] dark:text-[#93C5FD] underline decoration-[#93C5FD] underline-offset-2 hover:text-[#1D4ED8] dark:hover:text-[#BFDBFE] whitespace-nowrap"
            >
              isahsansyed.github.io/portfolio
            </a>
          </footer>
        )}
      </div>

      {drawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="fixed inset-0 bg-slate-950/40" onClick={() => setDrawerOpen(false)} />
          <div className="relative z-10 w-full max-w-md h-full flex flex-col border-l border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-2xl">
            <div className="flex items-center justify-between h-14 px-4 border-b border-[#E2E8F0] dark:border-[#273449] shrink-0">
              <div className="flex items-center gap-2">
                <Bot className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
                <span className="font-display text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                  AI Assistant
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setDrawerOpen(false);
                    navigate('/assistant');
                  }}
                  className="text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline whitespace-nowrap"
                >
                  Full view
                </button>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  aria-label="Close AI Assistant drawer"
                  className="p-1.5 rounded text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="flex-1 min-h-0">
              <ChatPanel compact />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
