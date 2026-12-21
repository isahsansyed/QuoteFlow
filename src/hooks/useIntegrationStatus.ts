import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, extractApiError } from '../services/api';
import { useDemo } from '../context/DemoContext';
import {
  createCheckingIntegrations,
  createConnectionErrorIntegrations,
  createDemoIntegrations,
  getIntegration,
  liveActionGate,
  normalizeIntegrations,
  type IntegrationState,
  type LiveActionGate,
} from '../utils/integrationStatus';

/**
 * The one shared integration-status source for the whole UI.
 * All components read the same react-query cache entry, so the top
 * pill, Integrations, Settings, Assistant, and action forms can
 * never contradict each other. Demo mode never fetches live status
 * and never fabricates a check time.
 */
export function useIntegrationStatus() {
  const { isDemoMode } = useDemo();

  const query = useQuery({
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
    staleTime: 30_000,
  });

  const integrations: IntegrationState[] = useMemo(() => {
    if (isDemoMode) return createDemoIntegrations();
    if (query.data?.integrations) return normalizeIntegrations(query.data.integrations);
    if (query.isError) {
      return createConnectionErrorIntegrations(extractApiError(query.error));
    }
    return createCheckingIntegrations();
  }, [isDemoMode, query.data, query.isError, query.error]);

  return {
    integrations,
    isDemoMode,
    isLoading: !isDemoMode && query.isLoading,
    isFetching: query.isFetching,
    isError: !isDemoMode && query.isError,
    error: query.error,
    refetch: query.refetch,
    get: (id: string) => getIntegration(integrations, id),
    gate: (id: string): LiveActionGate => liveActionGate(integrations, id),
  };
}
