import crypto from 'crypto';
import type { Request, Response, NextFunction } from 'express';

export interface AuditEntry {
  id: string;
  timestamp: string;
  action: string;
  resource_type: string;
  resource_id: string;
  status: 'success' | 'rejected' | 'error';
  mode: 'live' | 'demo';
  summary: string;
}

interface PendingConfirmation {
  token: string;
  action: 'send_quote_email' | 'book_calendar_slot' | 'agent_action';
  payloadHash: string;
  summary: Record<string, unknown>;
  verificationCode?: string;
  failedAttempts: number;
  createdAt: number;
  expiresAt: number;
  used: boolean;
}

interface IdempotencyRecord {
  key: string;
  statusCode: number;
  body: unknown;
  createdAt: number;
}

const CONFIRMATION_TTL_MS = 5 * 60 * 1000;
const MAX_VERIFICATION_ATTEMPTS = 5;
const IDEMPOTENCY_TTL_MS = 24 * 60 * 60 * 1000;
const IN_FLIGHT_TTL_MS = 2 * 60 * 1000;

const confirmations = new Map<string, PendingConfirmation>();
const idempotencyStore = new Map<string, IdempotencyRecord>();
const inFlightIdempotency = new Map<string, number>();
const auditLogs: AuditEntry[] = [];
const rateHits = new Map<string, number[]>();

export function recordAudit(entry: Omit<AuditEntry, 'id' | 'timestamp'>): AuditEntry {
  const full: AuditEntry = {
    id: `AUD-${crypto.randomBytes(4).toString('hex').toUpperCase()}`,
    timestamp: new Date().toISOString(),
    ...entry,
  };
  auditLogs.unshift(full);
  if (auditLogs.length > 200) {
    auditLogs.length = 200;
  }
  return full;
}

export function getAuditLogs(limit = 50): AuditEntry[] {
  return auditLogs.slice(0, Math.min(limit, 200));
}

function normalizeValue(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(normalizeValue);
  }
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const normalized: Record<string, unknown> = {};
    for (const k of Object.keys(obj).sort()) {
      normalized[k] = normalizeValue(obj[k]);
    }
    return normalized;
  }
  return value;
}

function canonicalHash(payload: Record<string, unknown>): string {
  return crypto.createHash('sha256').update(JSON.stringify(normalizeValue(payload))).digest('hex');
}

export function issueConfirmationToken(
  action: PendingConfirmation['action'],
  boundPayload: Record<string, unknown>
): {
  confirmation_token: string;
  verification_code?: string;
  expires_at: string;
  action: string;
  bound_summary: Record<string, unknown>;
} {
  const now = Date.now();
  for (const [k, v] of confirmations.entries()) {
    if (v.expiresAt < now || v.used) {
      confirmations.delete(k);
    }
  }

  const token = `cfm_${crypto.randomBytes(24).toString('hex')}`;
  const verificationCode =
    action === 'send_quote_email' ? String(crypto.randomInt(100000, 1000000)) : undefined;
  const expiresAt = now + CONFIRMATION_TTL_MS;
  confirmations.set(token, {
    token,
    action,
    payloadHash: canonicalHash(boundPayload),
    summary: boundPayload,
    verificationCode,
    failedAttempts: 0,
    createdAt: now,
    expiresAt,
    used: false,
  });

  return {
    confirmation_token: token,
    ...(verificationCode ? { verification_code: verificationCode } : {}),
    expires_at: new Date(expiresAt).toISOString(),
    action,
    bound_summary: boundPayload,
  };
}

export function consumeConfirmationToken(
  token: string | undefined,
  expectedAction: PendingConfirmation['action'],
  boundPayload: Record<string, unknown>,
  providedVerificationCode?: string
): { ok: true } | { ok: false; code?: string; reason: string } {
  if (!token || typeof token !== 'string') {
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Explicit human confirmation token is required for this external action.',
    };
  }

  const record = confirmations.get(token);
  if (!record) {
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Confirmation token is invalid or has expired. Please re-confirm.',
    };
  }
  if (record.used) {
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Confirmation token has already been used and cannot be replayed.',
    };
  }
  if (Date.now() > record.expiresAt) {
    confirmations.delete(token);
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Confirmation token has expired. Please review and confirm again.',
    };
  }
  if (record.action !== expectedAction) {
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Confirmation token does not match the requested action type.',
    };
  }

  const incomingHash = canonicalHash(boundPayload);
  if (record.payloadHash !== incomingHash) {
    return {
      ok: false,
      code: 'CONFIRMATION_REQUIRED',
      reason: 'Action parameters changed after confirmation. Please confirm the updated details.',
    };
  }

  if (record.verificationCode) {
    const cleanProvided = (providedVerificationCode || '').replace(/\s+/g, '');
    if (!cleanProvided) {
      return {
        ok: false,
        code: 'VERIFICATION_CODE_REQUIRED',
        reason: 'Please enter the 6-digit approval code before sending this quote email.',
      };
    }
    const expectedBuf = Buffer.from(record.verificationCode, 'utf8');
    const providedBuf = Buffer.from(cleanProvided, 'utf8');
    const matches =
      expectedBuf.length === providedBuf.length && crypto.timingSafeEqual(expectedBuf, providedBuf);

    if (!matches) {
      record.failedAttempts += 1;
      if (record.failedAttempts >= MAX_VERIFICATION_ATTEMPTS) {
        confirmations.delete(token);
        return {
          ok: false,
          code: 'VERIFICATION_CODE_LOCKED',
          reason: 'Too many incorrect approval codes. Please request a new confirmation code.',
        };
      }
      return {
        ok: false,
        code: 'VERIFICATION_CODE_INVALID',
        reason: `Incorrect approval code. ${MAX_VERIFICATION_ATTEMPTS - record.failedAttempts} attempt(s) remaining.`,
      };
    }
  }

  record.used = true;
  confirmations.delete(token);
  return { ok: true };
}

export function getIdempotentResponse(scope: string, key: string | undefined): IdempotencyRecord | null {
  if (!key) return null;
  const now = Date.now();
  if (idempotencyStore.size > 500) {
    for (const [k, v] of idempotencyStore.entries()) {
      if (now - v.createdAt > IDEMPOTENCY_TTL_MS) {
        idempotencyStore.delete(k);
      }
    }
  }
  const fullKey = `${scope}:${key}`;
  const existing = idempotencyStore.get(fullKey);
  if (!existing) return null;
  if (now - existing.createdAt > IDEMPOTENCY_TTL_MS) {
    idempotencyStore.delete(fullKey);
    return null;
  }
  return existing;
}

export function tryAcquireIdempotencyLock(scope: string, key: string | undefined): boolean {
  if (!key) return true;
  const now = Date.now();
  const fullKey = `${scope}:${key}`;
  const startedAt = inFlightIdempotency.get(fullKey);
  if (startedAt && now - startedAt < IN_FLIGHT_TTL_MS) {
    return false;
  }
  inFlightIdempotency.set(fullKey, now);
  return true;
}

export function releaseIdempotencyLock(scope: string, key: string | undefined): void {
  if (!key) return;
  inFlightIdempotency.delete(`${scope}:${key}`);
}

export function saveIdempotentResponse(
  scope: string,
  key: string | undefined,
  statusCode: number,
  body: unknown
): void {
  if (!key) return;
  const fullKey = `${scope}:${key}`;
  inFlightIdempotency.delete(fullKey);
  idempotencyStore.set(fullKey, {
    key: fullKey,
    statusCode,
    body,
    createdAt: Date.now(),
  });
}

export function isAdminKeyConfigured(): boolean {
  return Boolean(process.env.ADMIN_API_KEY && process.env.ADMIN_API_KEY.trim().length > 0);
}

/**
 * DEMO_MODE is ON by default. Live mode is eligible only when DEMO_MODE is
 * explicitly disabled in the server environment (false / 0 / off).
 */
export function isLiveModeEnabledByEnv(): boolean {
  const raw = (process.env.DEMO_MODE || '').trim().toLowerCase();
  return raw === 'false' || raw === '0' || raw === 'off';
}

export function isValidAdminKey(req: Request): boolean {
  const configuredKey = process.env.ADMIN_API_KEY?.trim();
  if (!configuredKey) return false;
  const providedKey = (req.headers['x-admin-key'] as string | undefined)?.trim() || '';
  if (!providedKey) return false;
  const expectedBuf = Buffer.from(configuredKey, 'utf8');
  const providedBuf = Buffer.from(providedKey, 'utf8');
  return expectedBuf.length === providedBuf.length && crypto.timingSafeEqual(expectedBuf, providedBuf);
}

/**
 * A request operates in LIVE mode ONLY when BOTH:
 * 1) DEMO_MODE is explicitly disabled in the server environment, AND
 * 2) ADMIN_API_KEY is configured and matches the request's X-Admin-Key header.
 */
export function isLiveRequest(req: Request): boolean {
  return isLiveModeEnabledByEnv() && isAdminKeyConfigured() && isValidAdminKey(req);
}

export function getRequestMode(req: Request): 'live' | 'demo' {
  return isLiveRequest(req) ? 'live' : 'demo';
}

/**
 * Guard for all write/action endpoints and private logs.
 * Always rejects demo visitors with HTTP 403 and never falls through without a valid key.
 */
export function requireLiveAccess(req: Request, res: Response, next: NextFunction): void {
  if (!isLiveModeEnabledByEnv()) {
    recordAudit({
      action: `${req.method} ${req.path}`,
      resource_type: 'demo_guard',
      resource_id: 'demo_mode',
      status: 'rejected',
      mode: 'demo',
      summary: 'Blocked write/action request while server DEMO_MODE is enabled',
    });
    res.status(403).json({
      ok: false,
      code: 'DEMO_MODE_READ_ONLY',
      error:
        'Demo mode is active: server writes and external actions (Sheets, Gmail, Calendar, n8n) are disabled. Use the interactive browser demo instead.',
    });
    return;
  }

  if (!isAdminKeyConfigured()) {
    res.status(403).json({
      ok: false,
      code: 'ADMIN_KEY_NOT_CONFIGURED',
      error:
        'Live mode requires ADMIN_API_KEY to be configured on the server. Rejecting request to protect live data.',
    });
    return;
  }

  if (!isValidAdminKey(req)) {
    const providedKey = (req.headers['x-admin-key'] as string | undefined)?.trim() || '';
    recordAudit({
      action: `${req.method} ${req.path}`,
      resource_type: 'auth',
      resource_id: 'admin_guard',
      status: 'rejected',
      mode: 'demo',
      summary: providedKey
        ? 'Blocked write/action request with invalid X-Admin-Key'
        : 'Blocked write/action request missing X-Admin-Key header',
    });
    res.status(403).json({
      ok: false,
      code: providedKey ? 'ADMIN_AUTH_FORBIDDEN' : 'DEMO_MODE_READ_ONLY',
      error: providedKey
        ? 'Invalid administrative access key.'
        : 'Demo mode is active: a valid X-Admin-Key is required for live writes and external actions.',
    });
    return;
  }

  next();
}

export function requireAdminAccess(req: Request, res: Response, next: NextFunction): void {
  requireLiveAccess(req, res, next);
}

export function rateLimitMiddleware(req: Request, res: Response, next: NextFunction): void {
  const windowMs = Number(process.env.RATE_LIMIT_WINDOW_MS) || 60_000;
  const maxReqs = Number(process.env.RATE_LIMIT_MAX_REQUESTS) || 120;
  const ip = req.ip || req.socket.remoteAddress || 'unknown';
  const now = Date.now();
  const hits = (rateHits.get(ip) || []).filter((ts) => now - ts < windowMs);

  if (rateHits.size > 500) {
    for (const [k, list] of rateHits.entries()) {
      const fresh = list.filter((ts) => now - ts < windowMs);
      if (fresh.length === 0) {
        rateHits.delete(k);
      } else {
        rateHits.set(k, fresh);
      }
    }
  }

  if (hits.length >= maxReqs) {
    res.status(429).json({
      ok: false,
      error: 'Too many requests. Please slow down and try again shortly.',
      code: 'RATE_LIMIT_EXCEEDED',
    });
    return;
  }

  hits.push(now);
  rateHits.set(ip, hits);
  next();
}
