import { useState } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ShieldCheck } from 'lucide-react';
import { authApi, useAuth } from '../context/AuthContext';
import { extractApiError, getAccessToken } from '../services/api';
import { useToast } from '../context/ToastContext';

interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  role: string;
  plan: 'free' | 'paid';
  is_active: boolean;
  linked_google_email: string | null;
  deleted_at: string | null;
  created_at: string;
}

const btnCls =
  'rounded border border-[#E2E8F0] dark:border-[#273449] px-2 py-1 text-[11px] font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] disabled:opacity-50 whitespace-nowrap';

/**
 * Super-admin shell: accounts and plans only (decision #17).
 * The server enforces the role on every call; this page guard is UX.
 */
export function AdminPage() {
  const { user, authLoading, logout } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [busyId, setBusyId] = useState('');

  const usersQuery = useQuery<AdminUser[]>({
    queryKey: ['admin-users'],
    enabled: user?.role === 'super_admin',
    queryFn: async () =>
      (
        await authApi.get<{ data: AdminUser[] }>('/admin/users', {
          headers: { Authorization: `Bearer ${getAccessToken()}` },
        })
      ).data.data,
  });

  const patch = useMutation({
    mutationFn: async ({ id, body }: { id: string; body: Record<string, unknown> }) =>
      authApi.patch(`/admin/users/${id}`, body, {
        headers: { Authorization: `Bearer ${getAccessToken()}` },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin-users'] }),
    onError: (err) => toast('error', 'Update failed', extractApiError(err)),
    onSettled: () => setBusyId(''),
  });

  if (authLoading) return null;
  if (!user) return <Navigate to="/admin/login" replace />;
  if (user.role !== 'super_admin') return <Navigate to="/" replace />;

  const act = (id: string, body: Record<string, unknown>) => {
    setBusyId(id);
    patch.mutate({ id, body });
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] dark:bg-[#0B1120] text-[#0F172A] dark:text-[#F8FAFC]">
      <header className="border-b border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#111827] px-4 lg:px-6 h-14 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-[#3B82F6]" />
          <span className="font-display text-sm font-bold">QuoteFlow Super Admin</span>
          <span className="text-xs text-[#64748B] dark:text-[#94A3B8] hidden sm:inline">
            accounts &amp; plans only — never user content
          </span>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <Link to="/" className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline">
            My workspace
          </Link>
          <button type="button" className={btnCls} onClick={() => void logout()}>
            Log out
          </button>
        </div>
      </header>

      <main className="p-4 lg:p-6 max-w-[1100px] mx-auto">
        <h1 className="text-base font-semibold mb-1">Accounts</h1>
        <p className="text-xs text-[#64748B] dark:text-[#94A3B8] mb-4">
          Linked Google shows the address only, once a user connects it.
        </p>
        {usersQuery.isLoading ? (
          <p className="text-sm text-[#64748B]">Loading accounts…</p>
        ) : usersQuery.isError ? (
          <p className="text-sm text-red-600">{extractApiError(usersQuery.error)}</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#111827]">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#273449] text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                  <th className="px-3 py-2 font-medium">Account</th>
                  <th className="px-3 py-2 font-medium">Role</th>
                  <th className="px-3 py-2 font-medium">Plan</th>
                  <th className="px-3 py-2 font-medium">Linked Google</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {(usersQuery.data ?? []).map((row) => (
                  <tr
                    key={row.id}
                    className="border-b border-[#E2E8F0]/60 dark:border-[#273449]/60 last:border-0"
                  >
                    <td className="px-3 py-2">
                      <div className="font-medium">{row.display_name || row.email}</div>
                      <div className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                        {row.email}
                      </div>
                    </td>
                    <td className="px-3 py-2">{row.role}</td>
                    <td className="px-3 py-2">{row.plan}</td>
                    <td className="px-3 py-2 text-[#64748B] dark:text-[#94A3B8]">
                      {row.linked_google_email ?? 'Not linked'}
                    </td>
                    <td className="px-3 py-2">
                      {row.deleted_at ? 'Deleted' : row.is_active ? 'Active' : 'Suspended'}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          className={btnCls}
                          disabled={busyId === row.id}
                          onClick={() =>
                            act(row.id, { plan: row.plan === 'paid' ? 'free' : 'paid' })
                          }
                        >
                          {row.plan === 'paid' ? 'Make free' : 'Make paid'}
                        </button>
                        {row.id !== user.id && !row.deleted_at && (
                          <button
                            type="button"
                            className={btnCls}
                            disabled={busyId === row.id}
                            onClick={() => act(row.id, { is_active: !row.is_active })}
                          >
                            {row.is_active ? 'Suspend' : 'Reactivate'}
                          </button>
                        )}
                        {row.id !== user.id &&
                          (row.deleted_at ? (
                            <button
                              type="button"
                              className={btnCls}
                              disabled={busyId === row.id}
                              onClick={() => act(row.id, { deleted: false })}
                            >
                              Restore
                            </button>
                          ) : (
                            <button
                              type="button"
                              className={btnCls}
                              disabled={busyId === row.id}
                              onClick={() => act(row.id, { deleted: true })}
                            >
                              Delete
                            </button>
                          ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
