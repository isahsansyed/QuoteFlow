import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import axios from 'axios';
import { useQueryClient } from '@tanstack/react-query';
import { extractApiError, setAccessToken } from '../services/api';

export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
  role: 'user' | 'super_admin';
  plan: 'free' | 'paid';
  is_active: boolean;
  created_at: string;
}

interface SessionData {
  access_token: string;
  user: AuthUser;
}

interface AuthContextValue {
  user: AuthUser | null;
  /** True until the silent cookie refresh on load settles. */
  authLoading: boolean;
  login: (email: string, password: string, admin?: boolean) => Promise<AuthUser>;
  register: (displayName: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

// Auth calls go to /api/v1 (envelope). The refresh token rides the
// httpOnly cookie; the custom header is the CSRF gate (slice 3).
const authApi = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json', 'X-QuoteFlow-Client': 'web' },
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const refreshTimer = useRef<number | null>(null);

  const applySession = useCallback(
    (data: SessionData) => {
      setAccessToken(data.access_token);
      setUser(data.user);
      // Workspace data differs per identity: drop every cached query.
      queryClient.clear();
      if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
      // Access JWT lives 15 min; refresh quietly at 14.
      refreshTimer.current = window.setTimeout(() => {
        void silentRefreshRef.current();
      }, 14 * 60 * 1000);
    },
    [queryClient]
  );

  const clearSession = useCallback(() => {
    setAccessToken('');
    setUser(null);
    queryClient.clear();
    if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
  }, [queryClient]);

  const silentRefresh = useCallback(async (): Promise<boolean> => {
    try {
      const res = await authApi.post<{ data: SessionData }>('/auth/refresh', {});
      applySession(res.data.data);
      return true;
    } catch {
      return false;
    }
  }, [applySession]);
  const silentRefreshRef = useRef(silentRefresh);
  silentRefreshRef.current = silentRefresh;

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      await silentRefreshRef.current();
      if (!cancelled) setAuthLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(
    async (email: string, password: string, admin = false): Promise<AuthUser> => {
      try {
        const res = await authApi.post<{ data: SessionData }>(
          admin ? '/auth/admin/login' : '/auth/login',
          { email, password }
        );
        applySession(res.data.data);
        return res.data.data.user;
      } catch (err) {
        throw new Error(extractApiError(err, 'Invalid email or password.'));
      }
    },
    [applySession]
  );

  const register = useCallback(
    async (displayName: string, email: string, password: string): Promise<void> => {
      try {
        await authApi.post('/auth/register', {
          display_name: displayName,
          email,
          password,
        });
      } catch (err) {
        throw new Error(extractApiError(err, 'Registration failed. Please try again.'));
      }
      await login(email, password);
    },
    [login]
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authApi.post('/auth/logout', {});
    } catch {
      // Server revocation is best-effort; local session clears anyway.
    }
    clearSession();
  }, [clearSession]);

  return (
    <AuthContext.Provider value={{ user, authLoading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

export { authApi };
