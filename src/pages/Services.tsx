import React, { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Search, RefreshCw, ArrowUpDown, Calculator, Plus, X } from 'lucide-react';
import { api, extractApiError } from '../services/api';
import { formatCurrency } from '../utils/calculator';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';
import { StatusLabel } from '../components/common/StatusLabel';
import { EmptyState, ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import type { RateCardService } from '../types';

type SortField = 'service_name' | 'base_rate_usd';

const EMPTY_SERVICE_FORM = {
  service_name: '',
  category: 'Automation',
  unit: 'project',
  base_rate_usd: '1500',
  min_units: '1',
  tax_rate_pct: '10',
  default_duration_hrs: '16',
  active: true,
};

export function Services() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    isDemoMode,
    isDemoReady,
    services: demoServices,
    addService,
    openSheetsSyncSimulation,
  } = useDemo();
  const { gate } = useIntegrationStatus();
  const sheetsGate = gate('google_sheets');

  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [category, setCategory] = useState('all');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [sortField, setSortField] = useState<SortField>('service_name');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [syncing, setSyncing] = useState(false);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [serviceForm, setServiceForm] = useState(EMPTY_SERVICE_FORM);
  const [editingId, setEditingId] = useState<string | null>(null);

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['services'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/services');
      return res.data as {
        services: RateCardService[];
        categories: string[];
        data_mode: 'live' | 'demo';
      };
    },
  });

  const activeList = useMemo(
    () => (isDemoMode ? demoServices : data?.services || []),
    [isDemoMode, demoServices, data?.services]
  );

  const categories = useMemo(
    () =>
      isDemoMode
        ? Array.from(new Set(demoServices.map((s) => s.category))).sort()
        : data?.categories || [],
    [isDemoMode, demoServices, data?.categories]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();

    return activeList
      .filter((s) => {
        if (
          q &&
          !s.service_name.toLowerCase().includes(q) &&
          !s.service_id.toLowerCase().includes(q) &&
          !s.category.toLowerCase().includes(q)
        ) {
          return false;
        }
        if (category !== 'all' && s.category !== category) return false;
        if (statusFilter === 'active' && !s.active) return false;
        if (statusFilter === 'inactive' && s.active) return false;
        return true;
      })
      .sort((a, b) => {
        const cmp =
          sortField === 'base_rate_usd'
            ? a.base_rate_usd - b.base_rate_usd
            : a.service_name.localeCompare(b.service_name);
        return sortDir === 'asc' ? cmp : -cmp;
      });
  }, [activeList, search, category, statusFilter, sortField, sortDir]);

  const toggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir('asc');
    }
  };

  const handleRefreshFromSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation('Google Sheets Rate Card Sync Preview');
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
        queryClient.invalidateQueries({ queryKey: ['services'] }),
        queryClient.invalidateQueries({ queryKey: ['sheets-status'] }),
        queryClient.invalidateQueries({ queryKey: ['integrations-status'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ]);
      if (res.data?.ok) {
        toast('success', 'Rate Card synced', res.data.message || 'Pulled latest pricing from Google Sheets.');
      } else {
        toast('warning', 'Sync issue', res.data?.message || res.data?.error || 'Could not sync from Google Sheets.');
      }
    } catch (err) {
      toast('error', 'Refresh failed', extractApiError(err));
    } finally {
      setSyncing(false);
    }
  };

  const handleAddService = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isDemoMode) {
      const payload = {
        service_name: serviceForm.service_name,
        category: serviceForm.category,
        unit: serviceForm.unit,
        base_rate_usd: Number(serviceForm.base_rate_usd),
        min_units: Number(serviceForm.min_units),
        tax_rate_pct: Number(serviceForm.tax_rate_pct),
        default_duration_hrs: Number(serviceForm.default_duration_hrs),
        active: serviceForm.active,
      };
      try {
        if (editingId) {
          await api.patch(`/services/${editingId}`, payload);
          toast('success', 'Service updated', `${payload.service_name} saved.`);
        } else {
          await api.post('/services', payload);
          toast('success', 'Service added', `${payload.service_name} added to your rate card.`);
        }
        await queryClient.invalidateQueries({ queryKey: ['services'] });
        setServiceForm(EMPTY_SERVICE_FORM);
        setEditingId(null);
        setAddModalOpen(false);
      } catch (err) {
        toast('error', 'Save failed', extractApiError(err));
      }
      return;
    }
    const res = addService({
      service_name: serviceForm.service_name,
      category: serviceForm.category,
      unit: serviceForm.unit,
      base_rate_usd: Number(serviceForm.base_rate_usd),
      min_units: Number(serviceForm.min_units),
      tax_rate_pct: Number(serviceForm.tax_rate_pct),
      default_duration_hrs: Number(serviceForm.default_duration_hrs),
      active: serviceForm.active,
    });
    if (!res.ok) {
      toast('error', 'Validation error', res.error);
      return;
    }
    toast('success', 'Service added (demo session)', `${res.service.service_name} (${res.service.service_id}) added to rate card.`);
    setServiceForm(EMPTY_SERVICE_FORM);
    setAddModalOpen(false);
  };

  const serviceAction = async (
    srv: RateCardService,
    action: 'toggle' | 'delete'
  ) => {
    try {
      if (action === 'toggle') {
        await api.patch(`/services/${srv.service_id}`, { active: !srv.active });
        toast('success', srv.active ? 'Service deactivated' : 'Service activated', srv.service_name);
      } else {
        await api.delete(`/services/${srv.service_id}`);
        toast('success', 'Service deleted', `${srv.service_name} removed (soft delete).`);
      }
      await queryClient.invalidateQueries({ queryKey: ['services'] });
    } catch (err) {
      toast('error', 'Action failed', extractApiError(err));
    }
  };

  const showError = !isDemoMode && isError;
  const showLoading = isDemoMode ? !isDemoReady : isLoading;

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-2xl font-bold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Services & Rate Card
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
{isDemoMode ? (
              'Sample pricing, minimum units, tax rates, and estimated delivery hours for this demo.'
            ) : (
              <>
                Pricing, minimum units, tax rates, and estimated delivery hours from the{' '}
                <span className="font-mono text-xs">Rate_Card</span> sheet.
              </>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2 self-start sm:self-auto">
          <button
            type="button"
            onClick={handleRefreshFromSheets}
            disabled={(!isDemoMode && !sheetsGate.allowed) || syncing || (!isDemoMode && isFetching)}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-2 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing || (!isDemoMode && isFetching) ? 'animate-spin' : ''}`} />
            {syncing ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Refresh Rate Card'}
          </button>
          {(
            <button
              type="button"
              onClick={() => {
                setServiceForm(EMPTY_SERVICE_FORM);
                setEditingId(null);
                setAddModalOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" />
              Add Service
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-3 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-3">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-[#64748B] dark:text-[#94A3B8] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by service name or ID (e.g. SRV-02)..."
            className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] pl-9 pr-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] placeholder:text-[#64748B] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30"
          >
            <option value="all">All Categories</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>

          <div className="inline-flex items-center rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-0.5">
            {(['all', 'active', 'inactive'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`px-3 py-1.5 text-xs font-medium rounded transition-colors capitalize whitespace-nowrap ${
                  statusFilter === tab
                    ? 'bg-white dark:bg-[#172033] text-[#0F172A] dark:text-[#F8FAFC] shadow-xs'
                    : 'text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        </div>
      </div>

      {showError ? (
        <ErrorPanel message={extractApiError(error)} onRetry={() => refetch()} />
      ) : showLoading ? (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033]">
          <TableSkeleton rows={5} cols={7} />
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No matching services"
          description="Try clearing your search query or switching category and status filters."
          actionLabel="Reset Filters"
          onAction={() => {
            setSearch('');
            setCategory('all');
            setStatusFilter('all');
          }}
        />
      ) : (
        <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
          <div className="qf-table-wrap overflow-x-auto">
            <table className="qf-table w-full min-w-[1020px] text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120]/60 text-xs font-semibold text-[#64748B] dark:text-[#94A3B8]">
                  <th className="py-3 px-4">
                    <button
                      type="button"
                      onClick={() => toggleSort('service_name')}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                    >
                      Service Name
                      <ArrowUpDown className="w-3 h-3" />
                    </button>
                  </th>
                  <th className="py-3 px-3">Service ID</th>
                  <th className="py-3 px-3">Category</th>
                  <th className="py-3 px-3">Unit</th>
                  <th className="py-3 px-3 text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort('base_rate_usd')}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                    >
                      Base Rate
                      <ArrowUpDown className="w-3 h-3" />
                    </button>
                  </th>
                  <th className="py-3 px-3 text-right">Min Units</th>
                  <th className="py-3 px-3 text-right">Tax Rate</th>
                  <th className="py-3 px-3 text-right">Est. Duration</th>
                  <th className="py-3 px-3">Status</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm">
                {filtered.map((srv) => (
                  <tr
                    key={srv.service_id}
                    className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                  >
                    <td className="py-3 px-4 font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                      {srv.service_name || '—'}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.service_id}
                    </td>
                    <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.category || '—'}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.unit || '—'}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums font-medium text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                      {formatCurrency(srv.base_rate_usd)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-[#64748B] dark:text-[#94A3B8]">
                      {srv.min_units}
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-[#64748B] dark:text-[#94A3B8]">
                      {srv.tax_rate_pct}%
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.default_duration_hrs ? `${srv.default_duration_hrs} hrs` : '—'}
                    </td>
                    <td className="py-3 px-3">
                      <StatusLabel label={srv.active ? 'Active' : 'Inactive'} />
                    </td>
                    <td className="py-3 px-4 text-right whitespace-nowrap">
                      {srv.active ? (
                        <button
                          type="button"
                          onClick={() =>
                            navigate(`/quote-builder?service=${encodeURIComponent(srv.service_id)}`)
                          }
                          className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors"
                        >
                          <Calculator className="w-3.5 h-3.5" />
                          Build Quote
                        </button>
                      ) : (
                        <span className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                          Unavailable
                        </span>
                      )}
                      {!isDemoMode && (
                        <span className="ml-2 inline-flex gap-1.5">
                          <button
                            type="button"
                            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2 py-1.5 text-xs font-medium text-[#64748B] dark:text-[#94A3B8]"
                            onClick={() => {
                              setEditingId(srv.service_id);
                              setServiceForm({
                                service_name: srv.service_name,
                                category: srv.category,
                                unit: srv.unit,
                                base_rate_usd: String(srv.base_rate_usd),
                                min_units: String(srv.min_units),
                                tax_rate_pct: String(srv.tax_rate_pct),
                                default_duration_hrs: String(srv.default_duration_hrs),
                                active: srv.active,
                              });
                              setAddModalOpen(true);
                            }}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2 py-1.5 text-xs font-medium text-[#64748B] dark:text-[#94A3B8]"
                            onClick={() => void serviceAction(srv, 'toggle')}
                          >
                            {srv.active ? 'Deactivate' : 'Activate'}
                          </button>
                          <button
                            type="button"
                            className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-2 py-1.5 text-xs font-medium text-[#DC2626]"
                            onClick={() => void serviceAction(srv, 'delete')}
                          >
                            Delete
                          </button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {addModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg max-h-[92dvh] overflow-y-auto rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl">
            <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4">
              <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                {editingId ? 'Edit Service' : isDemoMode ? 'Add Service (Demo Session)' : 'Add Service'}
              </h3>
              <button
                type="button"
                onClick={() => setAddModalOpen(false)}
                className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleAddService} className="p-5 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Service Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={serviceForm.service_name}
                    onChange={(e) => setServiceForm({ ...serviceForm, service_name: e.target.value })}
                    placeholder="e.g. Custom CRM Automation"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Category
                  </label>
                  <input
                    type="text"
                    value={serviceForm.category}
                    onChange={(e) => setServiceForm({ ...serviceForm, category: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Unit
                  </label>
                  <input
                    type="text"
                    value={serviceForm.unit}
                    onChange={(e) => setServiceForm({ ...serviceForm, unit: e.target.value })}
                    placeholder="project, hour, sprint"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Base Rate (USD) *
                  </label>
                  <input
                    type="number"
                    min="1"
                    step="0.01"
                    required
                    value={serviceForm.base_rate_usd}
                    onChange={(e) => setServiceForm({ ...serviceForm, base_rate_usd: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Tax Rate (%)
                  </label>
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.1"
                    value={serviceForm.tax_rate_pct}
                    onChange={(e) => setServiceForm({ ...serviceForm, tax_rate_pct: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Min Units
                  </label>
                  <input
                    type="number"
                    min="1"
                    value={serviceForm.min_units}
                    onChange={(e) => setServiceForm({ ...serviceForm, min_units: e.target.value })}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Est. Duration (hrs)
                  </label>
                  <input
                    type="number"
                    min="1"
                    value={serviceForm.default_duration_hrs}
                    onChange={(e) =>
                      setServiceForm({ ...serviceForm, default_duration_hrs: e.target.value })
                    }
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
                <input
                  type="checkbox"
                  checked={serviceForm.active}
                  onChange={(e) => setServiceForm({ ...serviceForm, active: e.target.checked })}
                  className="rounded border-[#E2E8F0]"
                />
                Active in Quote Builder
              </label>
              <div className="flex items-center justify-end gap-2 pt-2 border-t border-[#E2E8F0] dark:border-[#273449]">
                <button
                  type="button"
                  onClick={() => setAddModalOpen(false)}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-4 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB]"
                >
                  Save Service
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
