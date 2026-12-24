import { useEffect, useState } from 'react';
import { Loader2, Save } from 'lucide-react';
import { authApi, useAuth } from '../../context/AuthContext';
import { api, extractApiError, getAccessToken, setAccessToken } from '../../services/api';
import { useToast } from '../../context/ToastContext';

const inputCls =
  'w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]';
const labelCls = 'block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1';
const sectionCls =
  'rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4';
const btnCls =
  'inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50';

interface Profile {
  email: string;
  pending_email: string | null;
  display_name: string;
  role: string;
  plan: string;
}

interface Workspace {
  business: { business_name: string; logo_url: string; email_signature: string };
  booking: {
    working_days: string;
    working_hours_start: string;
    working_hours_end: string;
    default_duration_mins: number;
    buffer_mins: number;
  };
  quotes: { default_tax_rate_pct: number | null };
  security: {
    require_email_confirmation: boolean;
    require_booking_confirmation: boolean;
    audit_logging_enabled: boolean;
  };
}

function headers() {
  return { Authorization: `Bearer ${getAccessToken()}` };
}

/** Profile + workspace settings for the logged-in owner (slice 4). */
export function ProfileWorkspace() {
  const { user, logout } = useAuth();
  const { toast } = useToast();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [busy, setBusy] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [emailPassword, setEmailPassword] = useState('');
  const [deletePassword, setDeletePassword] = useState('');
  const [taxRate, setTaxRate] = useState('');

  useEffect(() => {
    if (!user) return;
    void (async () => {
      try {
        const [p, w] = await Promise.all([
          authApi.get<{ data: Profile }>('/profile', { headers: headers() }),
          authApi.get<{ data: Workspace }>('/workspace/settings', { headers: headers() }),
        ]);
        setProfile(p.data.data);
        setWorkspace(w.data.data);
        setTaxRate(
          w.data.data.quotes.default_tax_rate_pct === null
            ? ''
            : String(w.data.data.quotes.default_tax_rate_pct)
        );
      } catch {
        // Settings page still renders; sections stay hidden on failure.
      }
    })();
  }, [user]);

  if (!user || !profile || !workspace) return null;

  const run = async (key: string, fn: () => Promise<void>, ok: string) => {
    setBusy(key);
    try {
      await fn();
      toast('success', ok, '');
    } catch (err) {
      toast('error', 'Failed', extractApiError(err));
    } finally {
      setBusy('');
    }
  };

  const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
  const activeDays = new Set(workspace.booking.working_days.split(','));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* Profile */}
      <section className={sectionCls}>
        <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
          Profile ({profile.plan} plan{profile.role === 'super_admin' ? ', super admin' : ''})
        </h2>
        <div>
          <label className={labelCls}>Display name</label>
          <input
            className={inputCls}
            value={profile.display_name}
            onChange={(e) => setProfile({ ...profile, display_name: e.target.value })}
          />
        </div>
        <button
          type="button"
          className={btnCls}
          disabled={busy === 'name'}
          onClick={() =>
            run(
              'name',
              async () => {
                const res = await authApi.patch<{ data: Profile }>(
                  '/profile',
                  { display_name: profile.display_name },
                  { headers: headers() }
                );
                setProfile(res.data.data);
              },
              'Profile saved'
            )
          }
        >
          {busy === 'name' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
          Save name
        </button>

        <div className="border-t border-[#E2E8F0] dark:border-[#273449] pt-4 space-y-3">
          <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
            Login email: <span className="font-mono">{profile.email}</span>
            {profile.pending_email && (
              <>
                {' '}· pending verification: <span className="font-mono">{profile.pending_email}</span>{' '}
                (verification email delivery arrives with the Google integration phase; your
                current email stays active until verified)
              </>
            )}
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className={labelCls}>New email</label>
              <input className={inputCls} value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
            </div>
            <div>
              <label className={labelCls}>Current password</label>
              <input type="password" className={inputCls} value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} />
            </div>
          </div>
          <button
            type="button"
            className={btnCls}
            disabled={busy === 'email' || !newEmail || !emailPassword}
            onClick={() =>
              run(
                'email',
                async () => {
                  const res = await authApi.post<{ data: { pending_email: string } }>(
                    '/profile/email-change',
                    { new_email: newEmail, password: emailPassword },
                    { headers: headers() }
                  );
                  setProfile({ ...profile, pending_email: res.data.data.pending_email });
                  setNewEmail('');
                  setEmailPassword('');
                },
                'Verification queued'
              )
            }
          >
            Change email
          </button>
        </div>

        <div className="border-t border-[#E2E8F0] dark:border-[#273449] pt-4 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className={labelCls}>Current password</label>
              <input type="password" className={inputCls} value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} />
            </div>
            <div>
              <label className={labelCls}>New password (10+ characters)</label>
              <input type="password" className={inputCls} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
            </div>
          </div>
          <button
            type="button"
            className={btnCls}
            disabled={busy === 'password' || !currentPassword || newPassword.length < 10}
            onClick={() =>
              run(
                'password',
                async () => {
                  const res = await authApi.post<{ data: { access_token: string } }>(
                    '/profile/password',
                    { current_password: currentPassword, new_password: newPassword },
                    { headers: headers() }
                  );
                  setAccessToken(res.data.data.access_token);
                  setCurrentPassword('');
                  setNewPassword('');
                },
                'Password changed — other sessions logged out'
              )
            }
          >
            Change password
          </button>
        </div>

        <div className="border-t border-[#E2E8F0] dark:border-[#273449] pt-4 space-y-3">
          <p className="text-xs text-[#DC2626] dark:text-[#F87171]">
            Delete my account (soft delete — data is retained and an admin can restore it)
          </p>
          <div className="flex gap-2">
            <input
              type="password"
              placeholder="Current password"
              className={inputCls}
              value={deletePassword}
              onChange={(e) => setDeletePassword(e.target.value)}
            />
            <button
              type="button"
              disabled={busy === 'delete' || !deletePassword}
              className="shrink-0 rounded-md bg-[#DC2626] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              onClick={() =>
                run(
                  'delete',
                  async () => {
                    await authApi.delete('/profile', {
                      headers: headers(),
                      data: { password: deletePassword },
                    });
                    await logout();
                  },
                  'Account deleted'
                )
              }
            >
              Delete account
            </button>
          </div>
        </div>
      </section>

      {/* Workspace: business + booking */}
      <section className={sectionCls}>
        <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
          Business &amp; Booking
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className={labelCls}>Business name</label>
            <input
              className={inputCls}
              value={workspace.business.business_name}
              onChange={(e) =>
                setWorkspace({ ...workspace, business: { ...workspace.business, business_name: e.target.value } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Logo URL (paid branding)</label>
            <input
              className={inputCls}
              placeholder="https://…"
              value={workspace.business.logo_url}
              onChange={(e) =>
                setWorkspace({ ...workspace, business: { ...workspace.business, logo_url: e.target.value } })
              }
            />
          </div>
          <div className="sm:col-span-2">
            <label className={labelCls}>Email signature (paid branding, used in quote emails)</label>
            <textarea
              className={inputCls}
              rows={2}
              value={workspace.business.email_signature}
              onChange={(e) =>
                setWorkspace({ ...workspace, business: { ...workspace.business, email_signature: e.target.value } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Default tax rate % (blank = per-service)</label>
            <input className={inputCls} type="number" min={0} max={100} value={taxRate} onChange={(e) => setTaxRate(e.target.value)} />
          </div>
          <div>
            <label className={labelCls}>Default meeting duration (mins)</label>
            <input
              className={inputCls}
              type="number"
              min={5}
              value={workspace.booking.default_duration_mins}
              onChange={(e) =>
                setWorkspace({ ...workspace, booking: { ...workspace.booking, default_duration_mins: Number(e.target.value) } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Working hours start</label>
            <input
              className={inputCls}
              type="time"
              value={workspace.booking.working_hours_start}
              onChange={(e) =>
                setWorkspace({ ...workspace, booking: { ...workspace.booking, working_hours_start: e.target.value } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Working hours end</label>
            <input
              className={inputCls}
              type="time"
              value={workspace.booking.working_hours_end}
              onChange={(e) =>
                setWorkspace({ ...workspace, booking: { ...workspace.booking, working_hours_end: e.target.value } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Buffer between meetings (mins)</label>
            <input
              className={inputCls}
              type="number"
              min={0}
              value={workspace.booking.buffer_mins}
              onChange={(e) =>
                setWorkspace({ ...workspace, booking: { ...workspace.booking, buffer_mins: Number(e.target.value) } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>Working days</label>
            <div className="flex flex-wrap gap-1.5">
              {days.map((day) => (
                <button
                  key={day}
                  type="button"
                  className={`rounded-md border px-2 py-1 text-[11px] font-medium capitalize ${
                    activeDays.has(day)
                      ? 'border-[#172554] bg-[#172554] text-white dark:border-[#3B82F6] dark:bg-[#3B82F6]'
                      : 'border-[#E2E8F0] dark:border-[#273449] text-[#64748B] dark:text-[#94A3B8]'
                  }`}
                  onClick={() => {
                    const next = new Set(activeDays);
                    if (next.has(day)) next.delete(day);
                    else next.add(day);
                    setWorkspace({
                      ...workspace,
                      booking: {
                        ...workspace.booking,
                        working_days: days.filter((d) => next.has(d)).join(','),
                      },
                    });
                  }}
                >
                  {day}
                </button>
              ))}
            </div>
          </div>
        </div>
        <button
          type="button"
          className={btnCls}
          disabled={busy === 'workspace'}
          onClick={() =>
            run(
              'workspace',
              async () => {
                const res = await authApi.patch<{ data: Workspace }>(
                  '/workspace/settings',
                  {
                    business: workspace.business,
                    booking: workspace.booking,
                    ...(taxRate.trim() === ''
                      ? { clear_default_tax_rate: true }
                      : { default_tax_rate_pct: Number(taxRate) }),
                  },
                  { headers: headers() }
                );
                setWorkspace(res.data.data);
              },
              'Workspace settings saved'
            )
          }
        >
          {busy === 'workspace' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
          Save business &amp; booking
        </button>
        <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">
          Working hours use your default timezone (General settings) and are enforced on
          availability and booking.
        </p>
        <div className="border-t border-[#E2E8F0] dark:border-[#273449] pt-4 space-y-2">
          <h3 className="text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
            Confirmation controls (your choice)
          </h3>
          {(
            [
              ['require_email_confirmation', 'Require confirmation before sending quote email'],
              ['require_booking_confirmation', 'Require confirmation before booking'],
              ['audit_logging_enabled', 'Audit logging'],
            ] as const
          ).map(([key, label]) => (
            <label key={key} className="flex items-center gap-2 text-xs text-[#0F172A] dark:text-[#F8FAFC]">
              <input
                type="checkbox"
                checked={workspace.security[key]}
                onChange={(e) =>
                  setWorkspace({
                    ...workspace,
                    security: { ...workspace.security, [key]: e.target.checked },
                  })
                }
              />
              {label}
            </label>
          ))}
          <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8]">
            Turning a confirmation off skips that human double-check step for your account —
            faster, but less safe.
          </p>
          <button
            type="button"
            className={btnCls}
            disabled={busy === 'security'}
            onClick={() =>
              run(
                'security',
                async () => {
                  await api.patch('/settings', { security: workspace.security });
                },
                'Confirmation controls saved'
              )
            }
          >
            Save confirmation controls
          </button>
        </div>
      </section>
    </div>
  );
}
