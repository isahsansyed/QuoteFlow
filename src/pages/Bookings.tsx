import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CalendarPlus,
  ChevronLeft,
  ChevronRight,
  CheckCircle2,
  AlertCircle,
  Loader2,
  X,
  RefreshCw,
} from 'lucide-react';
import {
  addDays,
  addMonths,
  endOfMonth,
  endOfWeek,
  format,
  isSameMonth,
  startOfMonth,
  startOfWeek,
  subMonths,
} from 'date-fns';
import { api, extractApiError, generateIdempotencyKey } from '../services/api';
import {
  formatDate,
  formatDateTime,
  formatMonthYear,
  formatTime,
  isSameCalendarDay,
} from '../utils/date';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { StatusLabel } from '../components/common/StatusLabel';
import { ConfirmModal } from '../components/common/ConfirmModal';
import { EmptyState, ErrorPanel, TableSkeleton } from '../components/common/StateViews';
import type { BookingRecord, QuoteRecord } from '../types';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';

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

const MEETING_TYPES = [
  'Project Kickoff',
  'Scope Walkthrough',
  'Architecture Review',
  'Proposal Q&A',
  'Monthly Retainer Sync',
];

function getDefaultDateInput(daysFromNow = 1): string {
  const d = new Date();
  d.setDate(d.getDate() + daysFromNow);
  return d.toISOString().slice(0, 10);
}

export function Bookings() {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    isDemoMode,
    isDemoReady,
    bookings: demoBookings,
    quotes: demoQuotes,
    addBooking: addDemoBooking,
    checkDemoAvailability,
    openBookingSimulation,
    openSheetsSyncSimulation,
  } = useDemo();
  const { gate } = useIntegrationStatus();
  const calendarGate = gate('google_calendar');
  const sheetsGate = gate('google_sheets');

  const [calendarView, setCalendarView] = useState<'month' | 'week' | 'list'>('month');
  const [cursorDate, setCursorDate] = useState<Date>(() => new Date());

  const [formOpen, setFormOpen] = useState(false);
  const [quoteId, setQuoteId] = useState('');
  const [clientEmail, setClientEmail] = useState('');
  const [startDate, setStartDate] = useState(() => getDefaultDateInput(1));
  const [startTime, setStartTime] = useState('15:00');
  const [endDate, setEndDate] = useState(() => getDefaultDateInput(1));
  const [endTime, setEndTime] = useState('15:45');
  const [timezone, setTimezone] = useState('America/New_York');
  const [meetingType, setMeetingType] = useState(MEETING_TYPES[0]);
  const [depositPaid, setDepositPaid] = useState(false);
  const [notes, setNotes] = useState('');
  // Demo: simulation defaults on. Live: defaults OFF (explicit intent).
  const [dispatchToN8n, setDispatchToN8n] = useState(false);
  const dispatchTouchedRef = useRef(false);
  useEffect(() => {
    if (!dispatchTouchedRef.current) setDispatchToN8n(isDemoMode);
  }, [isDemoMode]);
  const [syncing, setSyncing] = useState(false);

  const [checkingAvail, setCheckingAvail] = useState(false);
  const [availabilityMsg, setAvailabilityMsg] = useState<{
    available: boolean;
    message: string;
  } | null>(null);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmToken, setConfirmToken] = useState<string | null>(null);
  const [pendingIso, setPendingIso] = useState<{ start_iso: string; end_iso: string } | null>(null);
  const [preparingBooking, setPreparingBooking] = useState(false);
  const [submittingBooking, setSubmittingBooking] = useState(false);

  const bookingsQuery = useQuery({
    queryKey: ['bookings'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/bookings');
      return res.data as { bookings: BookingRecord[]; data_mode: 'live' | 'demo' };
    },
  });

  const quotesQuery = useQuery({
    queryKey: ['quotes'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get('/quotes');
      return res.data as { quotes: QuoteRecord[] };
    },
  });

  const availableQuotes = useMemo(
    () => (isDemoMode ? demoQuotes : quotesQuery.data?.quotes || []),
    [isDemoMode, demoQuotes, quotesQuery.data?.quotes]
  );

  useEffect(() => {
    const paramNew = searchParams.get('new');
    const paramQuote = searchParams.get('quote');
    if (paramNew === '1') {
      setFormOpen(true);
      if (paramQuote) {
        setQuoteId(paramQuote);
        const match = availableQuotes.find((q) => q.quote_id === paramQuote);
        if (match?.client_email) setClientEmail(match.client_email);
      }
      searchParams.delete('new');
      searchParams.delete('quote');
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams, availableQuotes]);

  const bookings = isDemoMode ? demoBookings : bookingsQuery.data?.bookings || [];

  const handleQuoteSelection = (selectedQId: string) => {
    setQuoteId(selectedQId);
    const found = availableQuotes.find((q) => q.quote_id === selectedQId);
    if (found?.client_email) {
      setClientEmail(found.client_email);
    }
  };

  const buildIsoRange = (): { start_iso: string; end_iso: string } | null => {
    const s = new Date(`${startDate}T${startTime}:00Z`);
    const e = new Date(`${endDate}T${endTime}:00Z`);
    if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime())) {
      toast('error', 'Invalid date or time', 'Please enter valid start and end dates/times.');
      return null;
    }
    if (e.getTime() <= s.getTime()) {
      toast('error', 'Invalid time window', 'End date/time must be strictly after start date/time.');
      return null;
    }
    return { start_iso: s.toISOString(), end_iso: e.toISOString() };
  };

  const handleCheckAvailability = async () => {
    const range = buildIsoRange();
    if (!range) return;
    if (isDemoMode) {
      const check = checkDemoAvailability(range.start_iso, range.end_iso);
      setAvailabilityMsg({ available: check.available, message: check.message });
      return;
    }
    setCheckingAvail(true);
    setAvailabilityMsg(null);
    try {
      const res = await api.post('/bookings/availability', {
        ...range,
        timezone,
      });
      setAvailabilityMsg({
        available: Boolean(res.data.available),
        message: res.data.message,
      });
    } catch (err) {
      toast('error', 'Availability check failed', extractApiError(err));
    } finally {
      setCheckingAvail(false);
    }
  };

  const handlePrepareBooking = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quoteId) {
      toast('error', 'Missing quote', 'Please select the associated quote for this booking.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clientEmail.trim())) {
      toast('error', 'Invalid client email', 'Please provide a valid client email address.');
      return;
    }
    if (!timezone) {
      toast('error', 'Timezone required', 'Select an explicit timezone before booking.');
      return;
    }

    const range = buildIsoRange();
    if (!range || preparingBooking) return;

    if (isDemoMode) {
      const matchedQuote = availableQuotes.find((q) => q.quote_id === quoteId);
      openBookingSimulation({
        summary: meetingType,
        attendeeName: matchedQuote?.client_name || clientEmail.trim(),
        attendeeEmail: clientEmail.trim(),
        quoteId,
        startIso: range.start_iso,
        endIso: range.end_iso,
        timezone,
        depositPaid,
        notes,
        onSimulateConfirm: () => {
          const res = addDemoBooking({
            quote_id: quoteId,
            client_email: clientEmail.trim(),
            start_iso: range.start_iso,
            end_iso: range.end_iso,
            timezone,
            meeting_type: meetingType,
            deposit_paid: depositPaid,
            notes,
          });
          if (!res.ok) {
            toast('error', 'Booking failed', res.error);
            return;
          }
          setFormOpen(false);
          setAvailabilityMsg(null);
        },
      });
      return;
    }

    setPreparingBooking(true);
    try {
      const tokenRes = await api.post('/confirmations', {
        action: 'book_calendar_slot',
        payload: {
          quote_id: quoteId,
          client_email: clientEmail.trim(),
          start_iso: range.start_iso,
          end_iso: range.end_iso,
          timezone,
          meeting_type: meetingType,
          deposit_paid: depositPaid,
          notes: notes.trim(),
          dispatch_to_n8n: dispatchToN8n,
        },
      });
      setPendingIso(range);
      setConfirmToken(tokenRes.data.confirmation_token);
      setConfirmOpen(true);
    } catch (err) {
      toast('error', 'Could not initialize confirmation', extractApiError(err));
    } finally {
      setPreparingBooking(false);
    }
  };

  const handleConfirmBooking = async () => {
    if (!confirmToken || !pendingIso) return;
    setSubmittingBooking(true);
    try {
      const res = await api.post(
        '/bookings',
        {
          confirmation_token: confirmToken,
          quote_id: quoteId,
          client_email: clientEmail.trim(),
          start_iso: pendingIso.start_iso,
          end_iso: pendingIso.end_iso,
          timezone,
          meeting_type: meetingType,
          deposit_paid: depositPaid,
          notes,
          dispatch_to_n8n: dispatchToN8n,
        },
        {
          headers: { 'Idempotency-Key': generateIdempotencyKey(`book_${quoteId}`) },
        }
      );

      queryClient.invalidateQueries({ queryKey: ['bookings'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });

      if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
        toast('warning', 'Meeting booked (Sheets sync failed)', res.data.message);
      } else {
        toast('success', 'Meeting booked', res.data.message);
      }
      setConfirmOpen(false);
      setFormOpen(false);
      setConfirmToken(null);
      setPendingIso(null);
      setAvailabilityMsg(null);
    } catch (err) {
      toast('error', 'Booking failed', extractApiError(err));
      setConfirmOpen(false);
      setConfirmToken(null);
    } finally {
      setSubmittingBooking(false);
    }
  };

  const monthDays = useMemo(() => {
    const start = startOfWeek(startOfMonth(cursorDate));
    const end = endOfWeek(endOfMonth(cursorDate));
    const days: Date[] = [];
    let d = start;
    while (d <= end) {
      days.push(d);
      d = addDays(d, 1);
    }
    return days;
  }, [cursorDate]);

  const weekDays = useMemo(() => {
    const start = startOfWeek(cursorDate);
    return Array.from({ length: 7 }, (_, i) => addDays(start, i));
  }, [cursorDate]);

  const handleRefreshFromSheets = async () => {
    if (isDemoMode) {
      openSheetsSyncSimulation('Google Sheets Bookings Sync Preview');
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
        queryClient.invalidateQueries({ queryKey: ['bookings'] }),
        queryClient.invalidateQueries({ queryKey: ['quotes'] }),
        queryClient.invalidateQueries({ queryKey: ['sheets-status'] }),
        queryClient.invalidateQueries({ queryKey: ['integrations-status'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ]);
      if (res.data?.ok) {
        toast('success', 'Bookings synced', res.data.message || 'Pulled latest bookings from Google Sheets.');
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
            Bookings & Calendar Scheduler
          </h2>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
{isDemoMode
              ? 'Verify availability and prepare meetings. Demo simulation — no real calendar event will be created.'
              : 'Verify availability, confirm meeting details, and book Google Calendar events.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <div className="inline-flex items-center rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-0.5">
            {(['month', 'week', 'list'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setCalendarView(v)}
                className={`px-3 py-1.5 text-xs font-medium rounded capitalize transition-colors whitespace-nowrap ${
                  calendarView === v
                    ? 'bg-[#172554] dark:bg-[#3B82F6] text-white'
                    : 'text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
                }`}
              >
                {v === 'list' ? 'Table' : `${v} View`}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={handleRefreshFromSheets}
            disabled={syncing || bookingsQuery.isFetching || (!isDemoMode && !sheetsGate.allowed)}
            title={
              isDemoMode
                ? 'Demo simulation — no real record, document, or workflow call will be made.'
                : !sheetsGate.allowed
                  ? (sheetsGate.reason ?? undefined)
                  : undefined
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800/80 transition-colors whitespace-nowrap disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing || bookingsQuery.isFetching ? 'animate-spin' : ''}`} />
            {syncing ? 'Syncing…' : isDemoMode ? 'Simulate Sync' : 'Refresh'}
          </button>

          <button
            type="button"
            onClick={() => setFormOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors whitespace-nowrap"
          >
            <CalendarPlus className="w-3.5 h-3.5" />
            Schedule Meeting
          </button>
        </div>
      </div>

      {calendarView !== 'list' && (
        <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
          <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-4 py-3">
            <h3 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              {calendarView === 'month'
                ? formatMonthYear(cursorDate)
                : `Week of ${formatDate(startOfWeek(cursorDate))}`}
            </h3>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  setCursorDate((d) =>
                    calendarView === 'month' ? subMonths(d, 1) : addDays(d, -7)
                  )
                }
                aria-label="Previous period"
                className="p-1.5 rounded border border-[#E2E8F0] dark:border-[#273449] text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => setCursorDate(new Date())}
                className="px-2.5 py-1 rounded border border-[#E2E8F0] dark:border-[#273449] text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]"
              >
                Today
              </button>
              <button
                type="button"
                onClick={() =>
                  setCursorDate((d) =>
                    calendarView === 'month' ? addMonths(d, 1) : addDays(d, 7)
                  )
                }
                aria-label="Next period"
                className="p-1.5 rounded border border-[#E2E8F0] dark:border-[#273449] text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-7 border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120]/60 text-xs font-semibold text-[#64748B] dark:text-[#94A3B8]">
            {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((day) => (
              <div key={day} className="px-0.5 sm:px-3 py-2 text-center">
                {day}
              </div>
            ))}
          </div>

          <div className="grid grid-cols-7 divide-x divide-y divide-[#E2E8F0] dark:divide-[#273449]">
            {(calendarView === 'month' ? monthDays : weekDays).map((day) => {
              const dayBookings = bookings.filter((b) => isSameCalendarDay(b.start_iso, day));
              const inMonth = isSameMonth(day, cursorDate);
              return (
                <div
                  key={day.toISOString()}
                  className={`${
                    calendarView === 'week' ? 'min-h-[140px] sm:min-h-[180px]' : 'min-h-[72px] sm:min-h-[96px]'
                  } p-1 sm:p-2 space-y-1 ${
                    !inMonth && calendarView === 'month'
                      ? 'bg-[#F8FAFC]/60 dark:bg-[#0B1120]/40 text-[#64748B]/60'
                      : ''
                  }`}
                >
                  <div className="text-xs font-mono tabular-nums text-[#64748B] dark:text-[#94A3B8]">
                    {format(day, 'd')}
                  </div>
                  {dayBookings.map((b, idx) => (
                    <div
                      key={`${b.booking_id}-${idx}`}
                      className="rounded border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-1 sm:p-1.5 text-[10px] sm:text-[11px]"
                    >
                      <p className="font-medium text-[#0F172A] dark:text-[#F8FAFC] truncate">
                        {b.meeting_type || '—'}
                      </p>
                      <p className="text-[#64748B] dark:text-[#94A3B8] truncate">
                        {b.client_name || '—'} · {formatTime(b.start_iso, { timeZone: b.timezone })}
                      </p>
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section className="space-y-3">
        <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
          Scheduled & Upcoming Bookings ({bookings.length})
        </h3>

        {!isDemoMode && bookingsQuery.isError ? (
          <ErrorPanel
            message={extractApiError(bookingsQuery.error)}
            onRetry={() => bookingsQuery.refetch()}
          />
        ) : (isDemoMode ? !isDemoReady : bookingsQuery.isLoading) ? (
          <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033]">
            <TableSkeleton rows={4} cols={7} />
          </div>
        ) : bookings.length === 0 ? (
          <EmptyState
            title="No bookings scheduled"
            description="Schedule a kickoff or walkthrough call linked to any client quote."
            actionLabel="Schedule First Meeting"
            onAction={() => setFormOpen(true)}
          />
        ) : (
          <div className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] overflow-hidden">
            <div className="qf-table-wrap overflow-x-auto">
              <table className="qf-table w-full min-w-[1180px] text-left border-collapse">
                <thead>
                  <tr className="border-b border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120]/60 text-xs font-semibold text-[#64748B] dark:text-[#94A3B8]">
                    <th className="py-3 px-4">Booking ID</th>
                    <th className="py-3 px-3">Quote ID</th>
                    <th className="py-3 px-3">Client</th>
                    <th className="py-3 px-3">Meeting Type</th>
                    <th className="py-3 px-3">Start</th>
                    <th className="py-3 px-3">End</th>
                    <th className="py-3 px-3">Timezone</th>
                    <th className="py-3 px-3">Status</th>
                    <th className="py-3 px-3">Deposit</th>
                    <th className="py-3 px-4">Calendar Event</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm">
                  {bookings.map((b, idx) => (
                    <tr
                      key={`${b.booking_id}-${idx}`}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                    >
                      <td className="py-3 px-4 font-mono text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                        {b.booking_id}
                      </td>
                      <td className="py-3 px-3 font-mono text-xs text-[#3B82F6] dark:text-[#60A5FA] whitespace-nowrap">
                        {b.quote_id || '—'}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <p className="font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                          {b.client_name || '—'}
                        </p>
                        <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                          {b.client_email || '—'}
                        </p>
                      </td>
                      <td className="py-3 px-3 text-xs text-[#0F172A] dark:text-[#F8FAFC] whitespace-nowrap">
                        {b.meeting_type || '—'}
                      </td>
                      <td className="py-3 px-3 font-mono text-xs tabular-nums text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {formatDateTime(b.start_iso, { timeZone: b.timezone })}
                      </td>
                      <td className="py-3 px-3 font-mono text-xs tabular-nums text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {formatDateTime(b.end_iso, { timeZone: b.timezone })}
                      </td>
                      <td className="py-3 px-3 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {b.timezone || '—'}
                      </td>
                      <td className="py-3 px-3">
                        <StatusLabel label={b.status} />
                      </td>
                      <td className="py-3 px-3">
                        <StatusLabel label={b.deposit_paid ? 'Paid' : 'Unpaid'} />
                      </td>
                      <td className="py-3 px-4 text-xs text-[#64748B] dark:text-[#94A3B8] whitespace-nowrap">
                        {b.execution_mode === 'local'
                          ? 'Local event'
                          : isDemoMode || b.calendar_event_id.startsWith('demo-event-')
                            ? 'Demo event'
                            : b.calendar_event_id || 'Not set'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {formOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-xl rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] shadow-xl h-[92dvh] sm:h-auto max-h-[92dvh] flex flex-col">
            <div className="flex items-center justify-between border-b border-[#E2E8F0] dark:border-[#273449] px-5 py-4 shrink-0">
              <div>
                <h3 className="text-base font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                  Schedule Client Meeting
                </h3>
                <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                  {isDemoMode
                    ? 'Check availability and confirm details. Demo simulation — no real calendar event will be created.'
                    : 'Check availability and confirm details before creating a Calendar event.'}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setFormOpen(false)}
                className="p-1 text-[#64748B] hover:text-[#0F172A] dark:text-[#94A3B8] dark:hover:text-[#F8FAFC]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handlePrepareBooking} className="p-4 sm:p-5 space-y-3 sm:space-y-4 overflow-y-auto min-h-0">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Associated Quote *
                  </label>
                  <select
                    required
                    value={quoteId}
                    onChange={(e) => handleQuoteSelection(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  >
                    <option value="">
                      {availableQuotes.length === 0
                        ? 'No quotes available — create a quote first'
                        : 'Select a quote…'}
                    </option>
                    {availableQuotes.map((q, idx) => (
                      <option key={`${q.quote_id}-${idx}`} value={q.quote_id}>
                        {q.quote_id} — {q.client_name} ({q.status})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Client Email *
                  </label>
                  <input
                    type="email"
                    required
                    value={clientEmail}
                    onChange={(e) => setClientEmail(e.target.value)}
                    placeholder="client@company.example"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Start Date *
                  </label>
                  <input
                    type="date"
                    required
                    value={startDate}
                    onChange={(e) => {
                      setStartDate(e.target.value);
                      setEndDate(e.target.value);
                    }}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Start Time (UTC) *
                  </label>
                  <input
                    type="time"
                    required
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    End Date *
                  </label>
                  <input
                    type="date"
                    required
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    End Time (UTC) *
                  </label>
                  <input
                    type="time"
                    required
                    value={endTime}
                    onChange={(e) => setEndTime(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Explicit Timezone *
                  </label>
                  <select
                    required
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Meeting Type *
                  </label>
                  <select
                    value={meetingType}
                    onChange={(e) => setMeetingType(e.target.value)}
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  >
                    {MEETING_TYPES.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  onClick={handleCheckAvailability}
                  disabled={checkingAvail}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  {checkingAvail && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  Check Calendar Availability
                </button>
                {availabilityMsg && (
                  <span
                    className={`inline-flex items-center gap-1.5 text-xs font-medium ${
                      availabilityMsg.available
                        ? 'text-[#16A34A] dark:text-[#4ADE80]'
                        : 'text-[#DC2626] dark:text-[#F87171]'
                    }`}
                  >
                    {availabilityMsg.available ? (
                      <CheckCircle2 className="w-3.5 h-3.5" />
                    ) : (
                      <AlertCircle className="w-3.5 h-3.5" />
                    )}
                    {availabilityMsg.message}
                  </span>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Agenda & Notes
                </label>
                <textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div className="space-y-2 text-xs text-[#64748B] dark:text-[#94A3B8]">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={depositPaid}
                    onChange={(e) => setDepositPaid(e.target.checked)}
                    className="rounded border-[#E2E8F0] dark:border-[#273449]"
                  />
                  <span>Mark deposit paid</span>
                </label>
                <label className="flex items-start gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={dispatchToN8n}
                    disabled={!isDemoMode && !calendarGate.allowed}
                    onChange={(e) => {
                      dispatchTouchedRef.current = true;
                      setDispatchToN8n(e.target.checked);
                    }}
                    className="mt-0.5 rounded border-[#E2E8F0] dark:border-[#273449] disabled:opacity-50"
                  />
                  <span>
                    {isDemoMode
                      ? 'Simulate calendar creation (demo)'
                      : 'Create this event in Google Calendar via n8n'}
                    <span className="block text-[11px] mt-0.5">
                      {isDemoMode
                        ? 'Demo simulation — no real calendar event will be created.'
                        : !calendarGate.allowed
                          ? calendarGate.reason
                          : 'Off by default. Tick this only when you want the live calendar event created.'}
                    </span>
                  </span>
                </label>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-[#E2E8F0] dark:border-[#273449]">
                <button
                  type="button"
                  onClick={() => setFormOpen(false)}
                  className="rounded-md border border-[#E2E8F0] dark:border-[#273449] px-4 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC]"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={preparingBooking}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-60"
                >
                  {preparingBooking && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {preparingBooking ? 'Preparing…' : isDemoMode ? 'Review & Simulate Booking' : 'Review & Confirm Booking'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ConfirmModal
        open={confirmOpen}
        title="Confirm Calendar Booking"
        description="Confirm to create this Google Calendar event."
        details={[
          { label: 'Quote ID', value: quoteId, mono: true },
          { label: 'Client Email', value: clientEmail },
          { label: 'Meeting Type', value: meetingType },
          {
            label: 'Start',
            value: pendingIso ? formatDateTime(pendingIso.start_iso, { timeZone: timezone }) : '—',
            mono: true,
          },
          {
            label: 'End',
            value: pendingIso ? formatDateTime(pendingIso.end_iso, { timeZone: timezone }) : '—',
            mono: true,
          },
          { label: 'Timezone', value: timezone },
          {
            label: 'Execution Mode',
            value: dispatchToN8n ? 'Create in Google Calendar via n8n' : 'Save booking locally only',
          },
        ]}
        warningNote="The booking is only confirmed after Google Calendar confirms the event was created."
        confirmLabel="Confirm & Book Slot"
        isSubmitting={submittingBooking}
        onCancel={() => {
          setConfirmOpen(false);
          setConfirmToken(null);
        }}
        onConfirm={handleConfirmBooking}
      />
    </div>
  );
}
