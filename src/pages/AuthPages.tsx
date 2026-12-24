import React, { useEffect, useState } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { ShieldCheck } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

const inputCls =
  'w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/30';
const labelCls = 'block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1';

function AuthShell({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] dark:bg-[#0B1120] px-4">
      <div className="w-full max-w-sm rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#111827] p-6 shadow-sm">
        <div className="mb-5">
          <div className="font-display text-lg font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            QuoteFlow
          </div>
          <h1 className="mt-2 text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
            {title}
          </h1>
          <p className="text-xs text-[#64748B] dark:text-[#94A3B8] mt-1">{subtitle}</p>
        </div>
        {children}
      </div>
    </div>
  );
}

function ErrorBox({ message }: { message: string }) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="rounded-md border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-3 py-2 text-xs text-red-700 dark:text-red-300"
    >
      {message}
    </div>
  );
}

export function LoginPage({ admin = false }: { admin?: boolean }) {
  const { user, authLoading, login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  if (!authLoading && user) {
    return <Navigate to={admin && user.role === 'super_admin' ? '/admin' : '/'} replace />;
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const loggedIn = await login(email.trim(), password, admin);
      navigate(admin || loggedIn.role === 'super_admin' ? '/admin' : '/', {
        replace: true,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid email or password.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title={admin ? 'Super admin login' : 'Log in to your workspace'}
      subtitle={
        admin
          ? 'Operator access only. Accounts and plans — never user content.'
          : 'Your clients, quotes and bookings, in your own workspace.'
      }
    >
      <form onSubmit={submit} className="space-y-3">
        <ErrorBox message={error} />
        <div>
          <label className={labelCls} htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            required
            autoComplete="email"
            className={inputCls}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div>
          <label className={labelCls} htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            required
            autoComplete="current-password"
            className={inputCls}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <button
          type="submit"
          disabled={busy}
          className="w-full inline-flex items-center justify-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3 py-2 text-sm font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50"
        >
          {admin && <ShieldCheck className="w-4 h-4" />}
          {busy ? 'Logging in…' : admin ? 'Log in as super admin' : 'Log in'}
        </button>
      </form>
      {!admin && (
        <p className="mt-4 text-xs text-[#64748B] dark:text-[#94A3B8]">
          New here?{' '}
          <Link to="/register" className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline">
            Create your account
          </Link>{' '}
          · or{' '}
          <Link to="/" className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline">
            explore the demo
          </Link>
        </p>
      )}
    </AuthShell>
  );
}

export function RegisterPage() {
  const { user, authLoading, register } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  if (!authLoading && user) return <Navigate to="/" replace />;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 10) {
      setError('Password must be at least 10 characters.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await register(name.trim(), email.trim(), password);
      navigate('/', { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Registration failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title="Create your account"
      subtitle="Free workspace with your own rate card. Your data stays yours."
    >
      <form onSubmit={submit} className="space-y-3">
        <ErrorBox message={error} />
        <div>
          <label className={labelCls} htmlFor="name">Your name</label>
          <input
            id="name"
            type="text"
            autoComplete="name"
            className={inputCls}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label className={labelCls} htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            required
            autoComplete="email"
            className={inputCls}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div>
          <label className={labelCls} htmlFor="password">Password (10+ characters)</label>
          <input
            id="password"
            type="password"
            required
            minLength={10}
            autoComplete="new-password"
            className={inputCls}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3 py-2 text-sm font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50"
        >
          {busy ? 'Creating account…' : 'Create account'}
        </button>
      </form>
      <p className="mt-4 text-xs text-[#64748B] dark:text-[#94A3B8]">
        Already have an account?{' '}
        <Link to="/login" className="font-medium text-[#172554] dark:text-[#60A5FA] hover:underline">
          Log in
        </Link>
      </p>
    </AuthShell>
  );
}


export function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const [state, setState] = useState<'working' | 'done' | 'failed'>('working');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const token = searchParams.get('token') ?? '';
    if (!token) {
      setState('failed');
      setMessage('This verification link is missing its token.');
      return;
    }
    fetch('/api/v1/profile/email-change/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    })
      .then(async (res) => {
        if (!res.ok) throw new Error('invalid');
        const body = (await res.json()) as { data: { email: string } };
        setMessage(`Your email is now ${body.data.email}. Please log in again.`);
        setState('done');
      })
      .catch(() => {
        setMessage('This verification link is invalid or has expired.');
        setState('failed');
      });
  }, [searchParams]);

  return (
    <AuthShell title="Verify email" subtitle="Confirming your new email address.">
      {state === 'working' ? (
        <p className="text-sm text-[#64748B] dark:text-[#94A3B8]">Verifying…</p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-[#0F172A] dark:text-[#F8FAFC]">{message}</p>
          <Link
            to="/login"
            className="inline-block rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white"
          >
            Go to login
          </Link>
        </div>
      )}
    </AuthShell>
  );
}
