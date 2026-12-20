import axios from 'axios';

let inMemoryAdminKey = '';

export function setRuntimeAdminKey(key: string): void {
  inMemoryAdminKey = key.trim();
}

export function getRuntimeAdminKey(): string {
  return inMemoryAdminKey;
}

export function generateIdempotencyKey(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}_${crypto.randomUUID()}`;
  }
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export const api = axios.create({
  baseURL: '/api',
  timeout: 65000,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.request.use((config) => {
  if (inMemoryAdminKey) {
    config.headers['X-Admin-Key'] = inMemoryAdminKey;
  }
  return config;
});

export function extractApiError(err: unknown, fallback = 'Request failed. Please try again.'): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { error?: string; detail?: string; message?: string } | undefined;
    if (data?.error) return data.error;
    if (data?.detail) return data.detail;
    if (data?.message) return data.message;
    if (err.code === 'ECONNABORTED') return 'Request timed out waiting for the backend service.';
    if (err.message) return err.message;
  }
  if (err instanceof Error) return err.message;
  return fallback;
}
