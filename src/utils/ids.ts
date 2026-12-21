export interface IdHighWaterMarks {
  services: number;
  clients: number;
  quotes: number;
  bookings: number;
  quotesByYear: Record<string, number>;
  bookingsByYear: Record<string, number>;
}

export interface GeneratedIdResult {
  id: string;
  nextNumber: number;
  highWater: IdHighWaterMarks;
}

const SERVICE_ID_RE = /^SRV-(\d+)$/i;
const CLIENT_ID_RE = /^CLI-(\d+)$/i;
const LEGACY_CLIENT_ID_RE = /^CLT-(\d+)$/i;
const QUOTE_ID_RE = /^QT-(\d{4})-(\d+)$/i;
const LEGACY_QUOTE_ID_RE = /^QTE-(\d+)$/i;
const BOOKING_ID_RE = /^BK-(\d{4})-(\d+)$/i;
const LEGACY_BOOKING_ID_RE = /^BKG-(\d+)$/i;

export function createEmptyHighWaterMarks(): IdHighWaterMarks {
  return {
    services: 0,
    clients: 0,
    quotes: 0,
    bookings: 0,
    quotesByYear: {},
    bookingsByYear: {},
  };
}

export function normalizeHighWaterMarks(
  raw?: Partial<IdHighWaterMarks> | null
): IdHighWaterMarks {
  const base = createEmptyHighWaterMarks();
  if (!raw || typeof raw !== 'object') return base;

  const toSafeInt = (v: unknown): number => {
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 ? Math.floor(n) : 0;
  };

  base.services = toSafeInt(raw.services);
  base.clients = toSafeInt(raw.clients);
  base.quotes = toSafeInt(raw.quotes);
  base.bookings = toSafeInt(raw.bookings);

  if (raw.quotesByYear && typeof raw.quotesByYear === 'object') {
    for (const [yr, val] of Object.entries(raw.quotesByYear)) {
      if (/^\d{4}$/.test(yr)) {
        base.quotesByYear[yr] = toSafeInt(val);
      }
    }
  }
  if (raw.bookingsByYear && typeof raw.bookingsByYear === 'object') {
    for (const [yr, val] of Object.entries(raw.bookingsByYear)) {
      if (/^\d{4}$/.test(yr)) {
        base.bookingsByYear[yr] = toSafeInt(val);
      }
    }
  }
  return base;
}

export function computeMaxSuffix(ids: readonly string[], pattern: RegExp, groupIndex = 1): number {
  let maxNum = 0;
  for (const rawId of ids) {
    if (typeof rawId !== 'string') continue;
    const match = pattern.exec(rawId.trim());
    if (!match) continue;
    const n = Number(match[groupIndex]);
    if (Number.isFinite(n) && n > maxNum) {
      maxNum = Math.floor(n);
    }
  }
  return maxNum;
}

export function syncHighWaterMarks(
  current: Partial<IdHighWaterMarks> | null | undefined,
  collections: {
    services?: readonly string[];
    clients?: readonly string[];
    quotes?: readonly string[];
    bookings?: readonly string[];
  }
): IdHighWaterMarks {
  const next = normalizeHighWaterMarks(current);

  if (collections.services) {
    next.services = Math.max(next.services, computeMaxSuffix(collections.services, SERVICE_ID_RE));
  }

  if (collections.clients) {
    const cliMax = computeMaxSuffix(collections.clients, CLIENT_ID_RE);
    const cltMax = computeMaxSuffix(collections.clients, LEGACY_CLIENT_ID_RE);
    next.clients = Math.max(next.clients, cliMax, cltMax);
  }

  if (collections.quotes) {
    const qteMax = computeMaxSuffix(collections.quotes, LEGACY_QUOTE_ID_RE);
    if (qteMax > next.quotes) next.quotes = qteMax;
    for (const rawId of collections.quotes) {
      if (typeof rawId !== 'string') continue;
      const m = QUOTE_ID_RE.exec(rawId.trim());
      if (!m) continue;
      const yr = m[1];
      const num = Number(m[2]);
      if (Number.isFinite(num) && num > 0) {
        next.quotesByYear[yr] = Math.max(next.quotesByYear[yr] || 0, Math.floor(num));
        next.quotes = Math.max(next.quotes, Math.floor(num));
      }
    }
  }

  if (collections.bookings) {
    const bkgMax = computeMaxSuffix(collections.bookings, LEGACY_BOOKING_ID_RE);
    if (bkgMax > next.bookings) next.bookings = bkgMax;
    for (const rawId of collections.bookings) {
      if (typeof rawId !== 'string') continue;
      const m = BOOKING_ID_RE.exec(rawId.trim());
      if (!m) continue;
      const yr = m[1];
      const num = Number(m[2]);
      if (Number.isFinite(num) && num > 0) {
        next.bookingsByYear[yr] = Math.max(next.bookingsByYear[yr] || 0, Math.floor(num));
        next.bookings = Math.max(next.bookings, Math.floor(num));
      }
    }
  }

  return next;
}

function resolveCollisionFreeId(
  existingIds: readonly string[],
  startNumber: number,
  formatCandidate: (num: number) => string
): { id: string; issuedNumber: number } {
  const existingSet = new Set(existingIds.map((id) => id.trim().toLowerCase()));
  let num = Math.max(1, Math.floor(startNumber));
  let candidate = formatCandidate(num);
  while (existingSet.has(candidate.toLowerCase())) {
    num += 1;
    candidate = formatCandidate(num);
  }
  return { id: candidate, issuedNumber: num };
}

export function generateServiceId(
  existingIds: readonly string[],
  currentHighWater?: Partial<IdHighWaterMarks> | null
): GeneratedIdResult {
  const hw = syncHighWaterMarks(currentHighWater, { services: existingIds });
  const { id, issuedNumber } = resolveCollisionFreeId(
    existingIds,
    hw.services + 1,
    (n) => `SRV-${String(n).padStart(2, '0')}`
  );
  hw.services = Math.max(hw.services, issuedNumber);
  return { id, nextNumber: issuedNumber, highWater: hw };
}

export function generateClientId(
  existingIds: readonly string[],
  currentHighWater?: Partial<IdHighWaterMarks> | null
): GeneratedIdResult {
  const hw = syncHighWaterMarks(currentHighWater, { clients: existingIds });
  const usesLegacyClt = existingIds.some((id) => LEGACY_CLIENT_ID_RE.test(id.trim()));
  if (usesLegacyClt) {
    const cltMax = computeMaxSuffix(existingIds, LEGACY_CLIENT_ID_RE);
    const baseNum = Math.max(hw.clients, cltMax, 100);
    const { id, issuedNumber } = resolveCollisionFreeId(
      existingIds,
      baseNum + 1,
      (n) => `CLT-${n}`
    );
    hw.clients = Math.max(hw.clients, issuedNumber);
    return { id, nextNumber: issuedNumber, highWater: hw };
  }

  const { id, issuedNumber } = resolveCollisionFreeId(
    existingIds,
    hw.clients + 1,
    (n) => `CLI-${String(n).padStart(3, '0')}`
  );
  hw.clients = Math.max(hw.clients, issuedNumber);
  return { id, nextNumber: issuedNumber, highWater: hw };
}

export function generateQuoteId(
  existingIds: readonly string[],
  currentHighWater?: Partial<IdHighWaterMarks> | null,
  year: number = new Date().getFullYear()
): GeneratedIdResult {
  const hw = syncHighWaterMarks(currentHighWater, { quotes: existingIds });
  const usesLegacyQte = existingIds.some((id) => LEGACY_QUOTE_ID_RE.test(id.trim()));
  if (usesLegacyQte) {
    const qteMax = computeMaxSuffix(existingIds, LEGACY_QUOTE_ID_RE);
    const baseNum = Math.max(hw.quotes, qteMax, 500);
    const { id, issuedNumber } = resolveCollisionFreeId(
      existingIds,
      baseNum + 1,
      (n) => `QTE-${n}`
    );
    hw.quotes = Math.max(hw.quotes, issuedNumber);
    return { id, nextNumber: issuedNumber, highWater: hw };
  }

  const yrKey = String(year);
  const yearMax = hw.quotesByYear[yrKey] || 0;
  const { id, issuedNumber } = resolveCollisionFreeId(
    existingIds,
    yearMax + 1,
    (n) => `QT-${yrKey}-${String(n).padStart(3, '0')}`
  );
  hw.quotesByYear[yrKey] = Math.max(yearMax, issuedNumber);
  hw.quotes = Math.max(hw.quotes, issuedNumber);
  return { id, nextNumber: issuedNumber, highWater: hw };
}

export function generateBookingId(
  existingIds: readonly string[],
  currentHighWater?: Partial<IdHighWaterMarks> | null,
  year: number = new Date().getFullYear()
): GeneratedIdResult {
  const hw = syncHighWaterMarks(currentHighWater, { bookings: existingIds });
  const usesLegacyBkg = existingIds.some((id) => LEGACY_BOOKING_ID_RE.test(id.trim()));
  if (usesLegacyBkg) {
    const bkgMax = computeMaxSuffix(existingIds, LEGACY_BOOKING_ID_RE);
    const baseNum = Math.max(hw.bookings, bkgMax, 900);
    const { id, issuedNumber } = resolveCollisionFreeId(
      existingIds,
      baseNum + 1,
      (n) => `BKG-${n}`
    );
    hw.bookings = Math.max(hw.bookings, issuedNumber);
    return { id, nextNumber: issuedNumber, highWater: hw };
  }

  const yrKey = String(year);
  const yearMax = hw.bookingsByYear[yrKey] || 0;
  const { id, issuedNumber } = resolveCollisionFreeId(
    existingIds,
    yearMax + 1,
    (n) => `BK-${yrKey}-${String(n).padStart(3, '0')}`
  );
  hw.bookingsByYear[yrKey] = Math.max(yearMax, issuedNumber);
  hw.bookings = Math.max(hw.bookings, issuedNumber);
  return { id, nextNumber: issuedNumber, highWater: hw };
}

export function isCollisionFree(candidateId: string, existingIds: readonly string[]): boolean {
  const normalized = candidateId.trim().toLowerCase();
  if (!normalized) return false;
  return !existingIds.some((id) => id.trim().toLowerCase() === normalized);
}

export interface ActivityEventLike {
  id: string;
  type: string;
  title: string;
  detail: string;
  timestamp: string;
  resource_id: string;
  route: string;
}

export function deduplicateAndSortActivity<T extends ActivityEventLike>(
  events: readonly T[],
  getTs: (input: string) => number | null,
  limit = 12
): T[] {
  const seen = new Set<string>();
  const valid: Array<{ event: T; ts: number }> = [];

  for (const ev of events) {
    const ts = getTs(ev.timestamp);
    if (ts === null) continue;
    const dedupeKey = `${ev.type}|${ev.resource_id.toLowerCase()}|${ts}`;
    const contentKey = `${ev.title.trim().toLowerCase()}|${ev.detail.trim().toLowerCase()}|${ts}`;
    if (seen.has(dedupeKey) || seen.has(contentKey)) continue;
    seen.add(dedupeKey);
    seen.add(contentKey);
    valid.push({ event: ev, ts });
  }

  valid.sort((a, b) => b.ts - a.ts);
  return valid.slice(0, limit).map((item) => item.event);
}
