import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Search, RefreshCw, ArrowUpDown, Calculator } from 'lucide-react';
import { api, extractApiError } from '../services/api';
import { formatCurrency } from '../utils/calculator';
import { useToast } from '../context/ToastContext';
import { StatusLabel } from '../components/common/StatusLabel';
import { EmptyState, ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import type { RateCardService } from '../types';

type SortField = 'service_name' | 'base_rate_usd';

export function Services() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [category, setCategory] = useState('all');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [sortField, setSortField] = useState<SortField>('service_name');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [syncing, setSyncing] = useState(false);

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['services'],
    queryFn: async () => {
      const res = await api.get('/services');
      return res.data as {
        services: RateCardService[];
        categories: string[];
        data_mode: 'live' | 'demo';
      };
    },
  });

  const filtered = useMemo(() => {
    const list = data?.services || [];
    const q = search.trim().toLowerCase();

    return list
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
  }, [data?.services, search, category, statusFilter, sortField, sortDir]);

  const toggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir('asc');
    }
  };

  const handleRefreshFromSheets = async () => {
    if (syncing) return;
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

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-2xl font-bold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Services & Rate Card
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            Authoritative pricing, minimum units, tax rates, and estimated delivery hours from{' '}
            <span className="font-mono text-xs">Rate_Card</span>.
          </p>
        </div>
        <button
          type="button"
          onClick={handleRefreshFromSheets}
          disabled={syncing || isFetching}
          className="inline-flex items-center gap-2 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap self-start sm:self-auto disabled:opacity-60"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${syncing || isFetching ? 'animate-spin' : ''}`} />
          {syncing ? 'Syncing...' : 'Refresh Rate Card'}
        </button>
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
            {(data?.categories || []).map((cat) => (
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

      {isError ? (
        <ErrorPanel message={extractApiError(error)} onRetry={() => refetch()} />
      ) : isLoading ? (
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
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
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
                      {srv.service_name}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.service_id}
                    </td>
                    <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.category}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                      {srv.unit}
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
                      {srv.default_duration_hrs} hrs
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
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
