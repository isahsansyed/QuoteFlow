import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Search,
  UserPlus,
  ArrowUpDown,
  Pencil,
  Eye,
  X,
  Loader2,
  Calculator,
  RefreshCw,
} from 'lucide-react';
import { api, extractApiError } from '../services/api';
import { formatCurrency } from '../utils/calculator';
import { formatDateTime } from '../utils/date';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { StatusLabel } from '../components/common/StatusLabel';
import { EmptyState, ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import type { BookingRecord, ClientRecord, QuoteRecord } from '../types';

const TIMEZONES = [
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Stockholm',
  'Europe/Berlin',
  'Asia/Singapore',
  'UTC',
];

const EMPTY_FORM = {
  full_name: '',
  company: '',
  email: '',
  phone: '',
  timezone: 'America/New_York',
  preferred_currency: 'USD',
  status: 'Lead' as 'Active' | 'Lead',
  notes: '',
};

export function Clients() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    isDemoMode,
    isDemoReady,
    clients: demoClients,
    getClientDetail,
    addClient: addDemoClient,
    updateClient: updateDemoClient,
    openSheetsSyncSimulation,
  } = useDemo();
  const { gate } = useIntegrationStatus();
  const sheetsGate = gate('google_sheets');

  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [statusFilter, setStatusFilter] = useState<'all' | 'Active' | 'Lead'>('all');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');

  const [formModalOpen, setFormModalOpen] = useState(false);
  const [editingClient, setEditingClient] = useState<ClientRecord | null>(null);
  const [formState, setFormState] = useState(EMPTY_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const [detailClientId, setDetailClientId] = useState<string | null>(null);

  useEffect(() => {
    if (searchParams.get('new') === '1') {
      setEditingClient(null);
      setFormState(EMPTY_FORM);
      setFormModalOpen(true);
      searchParams.delete('new');
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const clientsQuery = useQuery({
    queryKey: ['clients'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/clients');
      return res.data as { clients: ClientRecord[]; data_mode: 'live' | 'demo' };
    },
  });

  const detailQuery = useQuery({
    queryKey: ['client-detail', detailClientId],
    enabled: !isDemoMode && Boolean(detailClientId),
    queryFn: async () => {
      const res = await api.get(`/clients/${encodeURIComponent(detailClientId!)}`);
      return res.data as {
        client: ClientRecord;
        quotes: QuoteRecord[];
        bookings: BookingRecord[];
      };
    },
  });

  const activeClients = useMemo(
    () => (isDemoMode ? demoClients : clientsQuery.data?.clients || []),
    [isDemoMode, demoClients, clientsQuery.data?.clients]
  );

  const detailData = isDemoMode
    ? detailClientId
      ? getClientDetail(detailClientId)
      : null
    : detailQuery.data || null;
  const detailLoading = isDemoMode ? false : detailQuery.isLoading;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return activeClients
      .filter((c) => {
        if (
          q &&
          !c.full_name.toLowerCase().includes(q) &&
          !c.company.toLowerCase().includes(q) &&
          !c.email.toLowerCase().includes(q) &&
          !c.client_id.toLowerCase().includes(q)
        ) {
          return false;
        }
        if (statusFilter !== 'all' && c.status !== statusFilter) return false;
        return true;
      })
      .sort((a, b) => {
        const cmp = a.full_name.localeCompare(b.full_name);
        return sortDir === 'asc' ? cmp : -cmp;
      });
  }, [activeClients, search, statusFilter, sortDir]);

  const openCreateModal = () => {
    setEditingClient(null);
    setFormState(EMPTY_FORM);
    setFormModalOpen(true);
  };

  const openEditModal = (client: ClientRecord) => {
    setEditingClient(client);
    setFormState({
      full_name: client.full_name,
      company: client.company,
      email: client.email,
      phone: client.phone,
      timezone: client.timezone,
      preferred_currency: client.preferred_currency,
      status: client.status,
      notes: client.notes,
    });
    setFormModalOpen(true);
  };

  const handleSaveClient = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formState.full_name.trim().length < 2) {
      toast('error', 'Validation error', 'Full name must be at least 2 characters.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(formState.email.trim())) {
      toast('error', 'Validation error', 'Please enter a valid email address.');
      return;
    }

    if (isDemoMode) {
      if (editingClient) {
        const res = updateDemoClient(editingClient.client_id, formState);
        if (!res.ok) {
          toast('error', 'Could not update client', res.error);
          return;
        }
        toast('success', 'Client updated (demo session)', `${res.client.full_name} saved in browser session.`);
      } else {
        const res = addDemoClient(formState);
        if (!res.ok) {
          toast('error', 'Could not add client', res.error);
          return;
        }
        toast('success', 'Client added (demo session)', `${res.client.full_name} saved in browser session.`);
      }
      setFormModalOpen(false);
      return;
    }

    setSubmitting(true);
    try {
      if (editingClient) {
        const res = await api.patch(`/clients/${encodeURIComponent(editingClient.client_id)}`, formState);
        if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
          toast('warning', 'Client saved locally — Sheets failed', res.data.notice || res.data.sheets_sync.error);
        } else {
          toast('success', 'Client updated', res.data.notice || `${formState.full_name} saved successfully.`);
        }
      } else {
        const res = await api.post('/clients', formState);
        if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
          toast('warning', 'Client saved locally — Sheets failed', res.data.notice || res.data.sheets_sync.error);
        } else {
          toast('success', 'Client created', res.data.notice || `${formState.full_name} added.`);
        }
      }
      queryClient.invalidateQueries({ queryKey: ['clients'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });
      if (detailClientId) {
        queryClient.invalidateQueries({ queryKey: ['client-detail', detailClientId] });
      }
      setFormModalOpen(false);
    } catch (err) {
      toast('error', 'Could not save client', extractApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRefreshFromSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation('Google Sheets Clients Sync Preview');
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
        queryClient.invalidateQueries({ queryKey: ['clients'] }),
        queryClient.invalidateQueries({ queryKey: ['sheets-status'] }),
        queryClient.invalidateQueries({ queryKey: ['integrations-status'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ]);
      if (res.data?.ok) {
        toast('success', 'Clients synced', res.data.message || 'Pulled latest clients from Google Sheets.');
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
            Clients Directory
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
{isDemoMode ? (
              'Sample client accounts and inbound leads for this demo session.'
            ) : (
              <>
                Manage active client accounts and inbound leads backed by the{' '}
                <span className="font-mono text-xs">Clients</span> sheet.
              </>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2 self-start sm:self-auto">
          <button
            type="button"
            onClick={handleRefreshFromSheets}
            disabled={(!isDemoMode && !sheetsGate.allowed) || syncing || clientsQuery.isFetching}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing || clientsQuery.isFetching ? 'animate-spin' : ''}`} />
            {syncing ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Refresh'}
          </button>
          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap"
          >
            <UserPlus className="w-3.5 h-3.5" />
            Add Client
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
            placeholder="Search by name, company, email, or client ID..."
            className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] pl-9 pr-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
          />
        </div>

        <div className="inline-flex items-center rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-0.5 self-start md:self-auto">
          {(['all', 'Active', 'Lead'] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setStatusFilter(tab)}
              className={`px-3 py-1.5 text-xs font-medium rounded transition-colors whitespace-nowrap ${
                statusFilter === tab
                  ? 'bg-white dark:bg-[#172033] text-[#0F172A] dark:text-[#F8FAFC] shadow-xs'
                  : 'text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
              }`}
            >
              {tab === 'all' ? 'All Clients' : tab}
            </button>
          ))}
        </div>
      </div>

      {!isDemoMode && clientsQuery.isError ? (
        <ErrorPanel
          message={extractApiError(clientsQuery.error)}
          onRetry={() => clientsQuery.refetch()}
        />
      ) : (isDemoMode ? !isDemoReady : clientsQuery.isLoading) ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033]">
          <TableSkeleton rows={5} cols={7} />
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No clients match your search"
          description="No client records matched your current search or filter. Clear them to see every client, or add a new one."
          actionLabel={search || statusFilter !== 'all' ? 'Clear Search & Filters' : 'Add Client'}
          onAction={
            search || statusFilter !== 'all'
              ? () => {
                  setSearch('');
                  setStatusFilter('all');
                }
              : openCreateModal
          }
        />
      ) : (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
          <div className="qf-table-wrap overflow-x-auto">
            <table className="qf-table w-full min-w-[1080px] text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120]/60 text-xs font-semibold text-[#64748B] dark:text-[#94A3B8]">
                  <th className="py-3 px-4">Client ID</th>
                  <th className="py-3 px-3">
                    <button
                      type="button"
                      onClick={() => setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                    >
                      Full Name
                      <ArrowUpDown className="w-3 h-3" />
                    </button>
                  </th>
                  <th className="py-3 px-3">Company</th>
                  <th className="py-3 px-3">Email</th>
                  <th className="py-3 px-3">Phone</th>
                  <th className="py-3 px-3">Timezone</th>
                  <th className="py-3 px-3">Currency</th>
                  <th className="py-3 px-3">Status</th>
                  <th className="py-3 px-3">Notes</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm">
                {filtered.map((client, idx) => (
                  <tr
                    key={`${client.client_id}-${idx}`}
                    className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                  >
                    <td className="py-3 px-4 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {client.client_id}
                    </td>
                    <td className="py-3 px-3 font-medium text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                      {client.full_name || '—'}
                    </td>
                    <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {client.company || '—'}
                    </td>
                    <td className="py-3 px-3 text-xs text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                      {client.email || '—'}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {client.phone || '—'}
                    </td>
                    <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {client.timezone || '—'}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8]">
                      {client.preferred_currency || '—'}
                    </td>
                    <td className="py-3 px-3">
                      <StatusLabel label={client.status} />
                    </td>
                    <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] max-w-[200px] truncate">
                      {client.notes || '—'}
                    </td>
                    <td className="py-3 px-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setDetailClientId(client.client_id)}
                          title="View client details"
                          className="inline-flex items-center gap-1 rounded border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                          <Eye className="w-3 h-3" />
                          View
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditModal(client)}
                          title="Edit client"
                          className="inline-flex items-center gap-1 rounded border border-[#E2E8F0] dark:border-[#273449] px-2.5 py-1 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                          <Pencil className="w-3 h-3" />
                          Edit
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {formModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg max-h-[92dvh] overflow-y-auto rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl">
            <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4">
              <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                {editingClient ? `Edit ${editingClient.client_id}` : 'Add New Client'}
              </h3>
              <button
                type="button"
                onClick={() => setFormModalOpen(false)}
                className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSaveClient} className="p-5 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Full Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={formState.full_name}
                    onChange={(e) => setFormState({ ...formState, full_name: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Company
                  </label>
                  <input
                    type="text"
                    value={formState.company}
                    onChange={(e) => setFormState({ ...formState, company: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Email *
                  </label>
                  <input
                    type="email"
                    required
                    value={formState.email}
                    onChange={(e) => setFormState({ ...formState, email: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Phone
                  </label>
                  <input
                    type="tel"
                    value={formState.phone}
                    onChange={(e) => setFormState({ ...formState, phone: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Timezone *
                  </label>
                  <select
                    value={formState.timezone}
                    onChange={(e) => setFormState({ ...formState, timezone: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                      Currency
                    </label>
                    <select
                      value={formState.preferred_currency}
                      onChange={(e) =>
                        setFormState({ ...formState, preferred_currency: e.target.value })
                      }
                      className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-2.5 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                    >
                      <option value="USD">USD</option>
                      <option value="EUR">EUR</option>
                      <option value="GBP">GBP</option>
                      <option value="CAD">CAD</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                      Status
                    </label>
                    <select
                      value={formState.status}
                      onChange={(e) =>
                        setFormState({
                          ...formState,
                          status: e.target.value as 'Active' | 'Lead',
                        })
                      }
                      className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-2.5 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                    >
                      <option value="Active">Active</option>
                      <option value="Lead">Lead</option>
                    </select>
                  </div>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Notes
                </label>
                <textarea
                  rows={3}
                  value={formState.notes}
                  onChange={(e) => setFormState({ ...formState, notes: e.target.value })}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-[#E2E8F0] dark:border-[#273449]">
                <button
                  type="button"
                  onClick={() => setFormModalOpen(false)}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-4 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-60"
                >
                  {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {editingClient ? 'Save Changes' : 'Create Client'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {detailClientId && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="fixed inset-0 bg-slate-950/40" onClick={() => setDetailClientId(null)} />
          <div className="relative z-10 w-full max-w-lg h-full flex flex-col border-l border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-2xl">
            <div className="flex items-center justify-between h-14 px-5 border-b border-[#E2E8F0] dark:border-[#273449] shrink-0">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs text-[#64748B] dark:text-[#94A3B8]">
                  {detailClientId}
                </span>
                <span aria-hidden="true">·</span>
                <h3 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                  {detailData?.client.full_name || 'Client Details'}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setDetailClientId(null)}
                className="p-1.5 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-6">
              {detailLoading ? (
                <div className="space-y-3">
                  <div className="h-24 rounded bg-slate-100 dark:bg-slate-800 animate-pulse" />
                  <div className="h-32 rounded bg-slate-100 dark:bg-slate-800 animate-pulse" />
                </div>
              ) : detailData ? (
                <>
                  <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm border-y border-[#E2E8F0] dark:border-[#273449]">
                    <div className="py-2.5 flex justify-between gap-4">
                      <dt className="text-[#64748B] dark:text-[#94A3B8]">Company</dt>
                      <dd className="font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                        {detailData.client.company || '—'}
                      </dd>
                    </div>
                    <div className="py-2.5 flex justify-between gap-4">
                      <dt className="text-[#64748B] dark:text-[#94A3B8]">Email</dt>
                      <dd className="text-[#0F172A] dark:text-[#F8FAFC]">
                        {detailData.client.email || '—'}
                      </dd>
                    </div>
                    <div className="py-2.5 flex justify-between gap-4">
                      <dt className="text-[#64748B] dark:text-[#94A3B8]">Phone</dt>
                      <dd className="font-mono text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                        {detailData.client.phone || '—'}
                      </dd>
                    </div>
                    <div className="py-2.5 flex justify-between gap-4">
                      <dt className="text-[#64748B] dark:text-[#94A3B8]">Timezone</dt>
                      <dd className="text-[#0F172A] dark:text-[#F8FAFC]">
                        {detailData.client.timezone || '—'}
                      </dd>
                    </div>
                    <div className="py-2.5 flex justify-between gap-4">
                      <dt className="text-[#64748B] dark:text-[#94A3B8]">Status</dt>
                      <dd>
                        <StatusLabel label={detailData.client.status} />
                      </dd>
                    </div>
                  </dl>

                  {detailData.client.notes && (
                    <div>
                      <h4 className="text-xs font-semibold text-[#64748B] dark:text-[#94A3B8] mb-1">
                        Notes
                      </h4>
                      <p className="text-sm text-[#0F172A] dark:text-[#F8FAFC] leading-relaxed">
                        {detailData.client.notes}
                      </p>
                    </div>
                  )}

                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <h4 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                        Associated Quotes ({detailData.quotes.length})
                      </h4>
                      <button
                        type="button"
                        onClick={() => navigate(`/quote-builder?client=${encodeURIComponent(detailClientId)}`)}
                        className="inline-flex items-center gap-1 text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
                      >
                        <Calculator className="w-3 h-3" />
                        New Quote
                      </button>
                    </div>
                    {detailData.quotes.length === 0 ? (
                      <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                        No quotes created for this client yet.
                      </p>
                    ) : (
                      <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-t border-[#E2E8F0] dark:border-[#273449]">
                        {detailData.quotes.map((q, idx) => (
                          <li
                            key={`${q.quote_id}-${idx}`}
                            className="py-2.5 flex items-center justify-between gap-3"
                          >
                            <div>
                              <p className="text-xs font-mono font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                                {q.quote_id}
                              </p>
                              <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                                {q.service_name || '—'}
                              </p>
                            </div>
                            <div className="text-right">
                              <p className="text-xs font-mono font-semibold tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                                {formatCurrency(q.total_usd)}
                              </p>
                              <StatusLabel label={q.status} />
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div>
                    <h4 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC] mb-2">
                      Associated Bookings ({detailData.bookings.length})
                    </h4>
                    {detailData.bookings.length === 0 ? (
                      <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                        No meetings scheduled with this client yet.
                      </p>
                    ) : (
                      <ul className="divide-y divide-[#E2E8F0] dark:divide-[#273449] border-t border-[#E2E8F0] dark:border-[#273449]">
                        {detailData.bookings.map((b, idx) => (
                          <li
                            key={`${b.booking_id}-${idx}`}
                            className="py-2.5 flex items-center justify-between gap-3"
                          >
                            <div>
                              <p className="text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                                {b.meeting_type || '—'}
                              </p>
                              <p className="text-xs font-mono text-[#64748B] dark:text-[#94A3B8]">
                                {formatDateTime(b.start_iso, { timeZone: b.timezone })} ({b.timezone})
                              </p>
                            </div>
                            <StatusLabel label={b.status} />
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
