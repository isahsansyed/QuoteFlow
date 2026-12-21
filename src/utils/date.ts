export type DateInput = string | number | Date | null | undefined;

export interface ParsedDate {
  date: Date;
  ms: number;
  isDateOnly: boolean;
  year: number;
  month: number; // 1-12
  day: number; // 1-31
}

const MS_PER_DAY = 86_400_000;
// Excel / Google Sheets epoch with the 1900 leap-year bug accounted for:
// Serial 61 = 1900-03-01, so counting forward from 1899-12-30 UTC yields exact modern dates.
const SHEETS_EPOCH_UTC_MS = Date.UTC(1899, 11, 30);
const SHEETS_EPOCH_PRE_BUG_UTC_MS = Date.UTC(1899, 11, 31);
const MAX_SHEETS_SERIAL = 2_958_465; // 9999-12-31

const SHORT_MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const;

const INVALID_STRINGS = new Set(['', 'undefined', 'null', 'nan', 'invalid date', '—', '-']);

function isValidCalendarYMD(year: number, month: number, day: number): boolean {
  if (year < 1000 || year > 9999 || month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  const check = new Date(Date.UTC(year, month - 1, day));
  return (
    check.getUTCFullYear() === year &&
    check.getUTCMonth() === month - 1 &&
    check.getUTCDate() === day
  );
}

function fromSheetsSerial(serial: number): ParsedDate | null {
  if (!Number.isFinite(serial) || serial < 1 || serial > MAX_SHEETS_SERIAL) {
    return null;
  }
  const wholeDays = Math.floor(serial);
  // Serial 60 represents the nonexistent leap day 1900-02-29 in Excel/Sheets.
  if (wholeDays === 60) return null;

  const fraction = serial - wholeDays;
  const isDateOnly = Math.abs(fraction) < 1e-9;
  const baseEpoch = wholeDays < 60 ? SHEETS_EPOCH_PRE_BUG_UTC_MS : SHEETS_EPOCH_UTC_MS;
  const ms = baseEpoch + Math.round(serial * MS_PER_DAY);
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return null;

  return {
    date,
    ms,
    isDateOnly,
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
  };
}

function fromUtcDateOnly(year: number, month: number, day: number): ParsedDate | null {
  if (!isValidCalendarYMD(year, month, day)) return null;
  const ms = Date.UTC(year, month - 1, day);
  return {
    date: new Date(ms),
    ms,
    isDateOnly: true,
    year,
    month,
    day,
  };
}

/**
 * Parses ISO date strings (YYYY-MM-DD), ISO date-time strings, JS Date objects,
 * Unix timestamps (seconds or ms), and Google Sheets / Excel serial numbers (e.g. 46392).
 * Date-only inputs retain their exact calendar day with zero timezone shifting.
 */
export function parseDate(value: DateInput): ParsedDate | null {
  if (value === null || value === undefined) return null;

  if (value instanceof Date) {
    const ms = value.getTime();
    if (Number.isNaN(ms)) return null;
    return {
      date: new Date(ms),
      ms,
      isDateOnly: false,
      year: value.getFullYear(),
      month: value.getMonth() + 1,
      day: value.getDate(),
    };
  }

  if (typeof value === 'number') {
    if (!Number.isFinite(value) || value <= 0) return null;
    // Unix milliseconds (e.g. 1766304000000)
    if (value >= 1e11) {
      const d = new Date(value);
      if (Number.isNaN(d.getTime())) return null;
      return {
        date: d,
        ms: d.getTime(),
        isDateOnly: false,
        year: d.getFullYear(),
        month: d.getMonth() + 1,
        day: d.getDate(),
      };
    }
    // Unix seconds (e.g. 1766304000)
    if (value >= 1e9 && value < 1e11) {
      const d = new Date(value * 1000);
      if (Number.isNaN(d.getTime())) return null;
      return {
        date: d,
        ms: d.getTime(),
        isDateOnly: false,
        year: d.getFullYear(),
        month: d.getMonth() + 1,
        day: d.getDate(),
      };
    }
    // Google Sheets / Excel serial date number (e.g. 46392)
    return fromSheetsSerial(value);
  }

  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (INVALID_STRINGS.has(trimmed.toLowerCase())) return null;

    // Strict date-only ISO or slash format: YYYY-MM-DD / YYYY/MM/DD
    const ymdMatch = trimmed.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
    if (ymdMatch) {
      return fromUtcDateOnly(Number(ymdMatch[1]), Number(ymdMatch[2]), Number(ymdMatch[3]));
    }

    // Stringified Sheets serial number (e.g. "46392" or "46392.5")
    if (/^\d{1,6}(\.\d+)?$/.test(trimmed)) {
      return fromSheetsSerial(Number(trimmed));
    }

    // Stringified Unix seconds (10 digits)
    if (/^\d{10}$/.test(trimmed)) {
      const d = new Date(Number(trimmed) * 1000);
      if (Number.isNaN(d.getTime())) return null;
      return {
        date: d,
        ms: d.getTime(),
        isDateOnly: false,
        year: d.getFullYear(),
        month: d.getMonth() + 1,
        day: d.getDate(),
      };
    }

    // Stringified Unix milliseconds (12-15 digits)
    if (/^\d{12,15}$/.test(trimmed)) {
      const d = new Date(Number(trimmed));
      if (Number.isNaN(d.getTime())) return null;
      return {
        date: d,
        ms: d.getTime(),
        isDateOnly: false,
        year: d.getFullYear(),
        month: d.getMonth() + 1,
        day: d.getDate(),
      };
    }

    // Normalize common Sheets datetime export "YYYY-MM-DD HH:mm:ss" -> "YYYY-MM-DDTHH:mm:ss"
    const normalized = /^\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2}/.test(trimmed)
      ? trimmed.replace(/\s+/, 'T')
      : trimmed;

    const d = new Date(normalized);
    if (Number.isNaN(d.getTime())) return null;
    return {
      date: d,
      ms: d.getTime(),
      isDateOnly: false,
      year: d.getFullYear(),
      month: d.getMonth() + 1,
      day: d.getDate(),
    };
  }

  return null;
}

function formatPartsWithTimeZone(
  date: Date,
  timeZone?: string
): {
  year: string;
  monthShort: string;
  day: string;
  hour12: string;
  minute: string;
  dayPeriod: string;
} | null {
  try {
    const formatter = new Intl.DateTimeFormat('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
      ...(timeZone ? { timeZone } : {}),
    });
    const parts = formatter.formatToParts(date);
    const get = (type: Intl.DateTimeFormatPartTypes) =>
      parts.find((p) => p.type === type)?.value || '';
    const year = get('year');
    const monthShort = get('month');
    const day = get('day');
    const hour12 = get('hour');
    const minute = get('minute');
    const dayPeriod = get('dayPeriod').toUpperCase();
    if (!year || !monthShort || !day) return null;
    return { year, monthShort, day, hour12, minute, dayPeriod };
  } catch {
    if (timeZone) {
      // Retry without invalid timezone string rather than crashing or printing raw ISO.
      return formatPartsWithTimeZone(date, undefined);
    }
    return null;
  }
}

function format12HourTime(hour24: number, minute: number): string {
  const period = hour24 >= 12 ? 'PM' : 'AM';
  const hour12 = hour24 % 12 === 0 ? 12 : hour24 % 12;
  return `${hour12}:${String(minute).padStart(2, '0')} ${period}`;
}

/**
 * Formats any valid date input as "20 Jan 2027".
 * Missing or unparseable values return "—".
 */
export function formatDate(
  value: DateInput,
  options?: { timeZone?: string; fallback?: string }
): string {
  const fallback = options?.fallback ?? '—';
  const parsed = parseDate(value);
  if (!parsed) return fallback;

  // Date-only values must NEVER shift by timezone.
  if (parsed.isDateOnly) {
    const monthShort = SHORT_MONTHS[parsed.month - 1];
    return `${parsed.day} ${monthShort} ${parsed.year}`;
  }

  const parts = formatPartsWithTimeZone(parsed.date, options?.timeZone);
  if (parts) {
    return `${Number(parts.day)} ${parts.monthShort} ${parts.year}`;
  }
  const monthShort = SHORT_MONTHS[parsed.date.getMonth()];
  return `${parsed.date.getDate()} ${monthShort} ${parsed.date.getFullYear()}`;
}

/**
 * Formats any valid date-time input as "21 Dec 2026, 12:22 PM".
 * Date-only values render cleanly without a fabricated time ("20 Jan 2027").
 * Missing or unparseable values return "—".
 */
export function formatDateTime(
  value: DateInput,
  options?: { timeZone?: string; fallback?: string }
): string {
  const fallback = options?.fallback ?? '—';
  const parsed = parseDate(value);
  if (!parsed) return fallback;

  if (parsed.isDateOnly) {
    const monthShort = SHORT_MONTHS[parsed.month - 1];
    return `${parsed.day} ${monthShort} ${parsed.year}`;
  }

  const parts = formatPartsWithTimeZone(parsed.date, options?.timeZone);
  if (parts && parts.hour12 && parts.minute && parts.dayPeriod) {
    return `${Number(parts.day)} ${parts.monthShort} ${parts.year}, ${Number(parts.hour12)}:${parts.minute} ${parts.dayPeriod}`;
  }

  const monthShort = SHORT_MONTHS[parsed.date.getMonth()];
  return `${parsed.date.getDate()} ${monthShort} ${parsed.date.getFullYear()}, ${format12HourTime(
    parsed.date.getHours(),
    parsed.date.getMinutes()
  )}`;
}

/**
 * Formats time only as "12:22 PM".
 * Missing or unparseable values return "—".
 */
export function formatTime(
  value: DateInput,
  options?: { timeZone?: string; fallback?: string }
): string {
  const fallback = options?.fallback ?? '—';
  const parsed = parseDate(value);
  if (!parsed || parsed.isDateOnly) return fallback;

  const parts = formatPartsWithTimeZone(parsed.date, options?.timeZone);
  if (parts && parts.hour12 && parts.minute && parts.dayPeriod) {
    return `${Number(parts.hour12)}:${parts.minute} ${parts.dayPeriod}`;
  }
  return format12HourTime(parsed.date.getHours(), parsed.date.getMinutes());
}

/**
 * Formats a month-year label such as "Dec 2026" for charts/groupings.
 */
export function formatMonthYear(value: DateInput, fallback = '—'): string {
  const parsed = parseDate(value);
  if (!parsed) return fallback;
  if (parsed.isDateOnly) {
    return `${SHORT_MONTHS[parsed.month - 1]} ${parsed.year}`;
  }
  return `${SHORT_MONTHS[parsed.date.getUTCMonth()]} ${parsed.date.getUTCFullYear()}`;
}

/**
 * Formats a relative time string for Recent Activity ("2 days ago", "in 3 hours").
 * Falls back to "—" for missing or unparseable values.
 */
export function formatRelativeTime(value: DateInput, nowMs: number = Date.now()): string {
  const parsed = parseDate(value);
  if (!parsed) return '—';
  const diffSec = Math.round((parsed.ms - nowMs) / 1000);
  const absSec = Math.abs(diffSec);
  const suffix = diffSec < 0 ? 'ago' : 'from now';
  if (absSec < 45) return 'just now';
  const mins = Math.round(absSec / 60);
  if (mins < 60) return `${mins} min ${suffix}`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs} hour${hrs === 1 ? '' : 's'} ${suffix}`;
  const days = Math.round(hrs / 24);
  if (days < 30) return `${days} day${days === 1 ? '' : 's'} ${suffix}`;
  const months = Math.round(days / 30);
  if (months < 12) return `${months} month${months === 1 ? '' : 's'} ${suffix}`;
  const years = Math.round(months / 12);
  return `${years} year${years === 1 ? '' : 's'} ${suffix}`;
}

/**
 * Converts any valid input (including Sheets serial 46392) to YYYY-MM-DD
 * for HTML date inputs and normalized backend storage.
 */
export function toDateInputValue(value: DateInput): string {
  const parsed = parseDate(value);
  if (!parsed) return '';
  if (parsed.isDateOnly) {
    return `${parsed.year}-${String(parsed.month).padStart(2, '0')}-${String(parsed.day).padStart(2, '0')}`;
  }
  return `${parsed.date.getUTCFullYear()}-${String(parsed.date.getUTCMonth() + 1).padStart(2, '0')}-${String(parsed.date.getUTCDate()).padStart(2, '0')}`;
}

/**
 * Normalizes any valid input (including Sheets serial numbers) to an ISO string.
 * Date-only inputs stay as YYYY-MM-DD; datetimes become full UTC ISO strings.
 */
export function normalizeToIso(value: DateInput): string {
  const parsed = parseDate(value);
  if (!parsed) return '';
  if (parsed.isDateOnly) {
    return toDateInputValue(parsed.date.toISOString().slice(0, 10));
  }
  return parsed.date.toISOString();
}

/**
 * Returns numeric epoch milliseconds for reliable sorting, filtering, and comparisons.
 */
export function getTimestamp(value: DateInput): number | null {
  const parsed = parseDate(value);
  return parsed ? parsed.ms : null;
}

/**
 * Checks whether a quote's valid_until date has passed.
 * Date-only values stay valid through the end of that calendar day UTC.
 */
export function isDateExpired(validUntil: DateInput, nowMs: number = Date.now()): boolean {
  const parsed = parseDate(validUntil);
  if (!parsed) return false;
  if (parsed.isDateOnly) {
    const endOfDayUtc = Date.UTC(parsed.year, parsed.month - 1, parsed.day, 23, 59, 59, 999);
    return endOfDayUtc < nowMs;
  }
  return parsed.ms < nowMs;
}

/**
 * Checks whether a parsed date value falls on the same calendar day as a calendar grid cell.
 */
export function isSameCalendarDay(value: DateInput, cellDay: Date): boolean {
  const parsed = parseDate(value);
  if (!parsed) return false;
  if (parsed.isDateOnly) {
    return (
      parsed.year === cellDay.getFullYear() &&
      parsed.month === cellDay.getMonth() + 1 &&
      parsed.day === cellDay.getDate()
    );
  }
  return (
    parsed.date.getFullYear() === cellDay.getFullYear() &&
    parsed.date.getMonth() === cellDay.getMonth() &&
    parsed.date.getDate() === cellDay.getDate()
  );
}
