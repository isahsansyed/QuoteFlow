"""Integration status + probes — port of Node's truthful status model.

Status computation is sync (it only reads config + last probe state);
probes are async because they wait on the network (decision #5:
sync default, async only where waiting). "Connected" is reported
only after a successful probe — configuration alone is "Not checked";
delegated integrations say "Via n8n", never mirroring its probe (#18).

The n8n probe is real (httpx). Google Sheets/Calendar adapters are
not built yet (Option A: status first, adapters one by one), so a
configured Google probe validates credential shape exactly as Node
does, then reports Connection error honestly instead of claiming a
sync/check that never happened.
"""

import base64
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.clock import now_iso, now_ms
from app.core.config import Settings
from app.core.constants import IntegrationStatus

DEMO_SUMMARY = "Simulated in demo — no live connection is checked or called."
N8N_PROBE_TIMEOUT_S = 15.0
GOOGLE_UNAVAILABLE_ERROR = (
    "Google integration check is not available in the Python backend yet."
)

# Canonical list shared by demo and live (src/utils/integrationStatus.ts).
DEFINITIONS: tuple[tuple[str, str, str, bool], ...] = (
    (
        "google_sheets",
        "Google Sheets",
        "Rate card, clients, quotes, and bookings records.",
        True,
    ),
    (
        "n8n_mcp_client",
        "n8n",
        "Workflow automation for quote, email, and calendar actions.",
        True,
    ),
    ("gmail", "Gmail", "Proposal email delivery after your confirmation.", False),
    (
        "google_calendar",
        "Google Calendar",
        "Kickoff call availability and event scheduling.",
        True,
    ),
    ("gemini", "AI provider", "AI model behind the assistant and automations.", False),
    (
        "google_docs",
        "Google Docs",
        "Template-based proposal document generation.",
        False,
    ),
    (
        "tavily",
        "Tavily Market Research",
        "Market rate benchmarking for pricing adjustments.",
        False,
    ),
)


@dataclass
class ProbeState:
    """Last probe outcome per integration (Node module-level state)."""

    status: IntegrationStatus = IntegrationStatus.NOT_CHECKED
    checked_at: str | None = None
    latency_ms: int | None = None
    error: str | None = None
    summary: str | None = None


@dataclass(frozen=True)
class ProbeResult:
    """Node test-route result shape (latency omitted when undefined)."""

    status: IntegrationStatus
    checked_at: str
    message: str
    latency_ms: int | None = None
    last_synced_at: str | None = None
    include_last_synced: bool = False

    def body(self, integration_id: str) -> dict[str, Any]:
        """Response body in Node key order."""
        out: dict[str, Any] = {
            "ok": self.status is IntegrationStatus.CONNECTED,
            "integration_id": integration_id,
            "status": self.status.value,
            "checked_at": self.checked_at,
        }
        if self.latency_ms is not None:
            out["latency_ms"] = self.latency_ms
        if self.include_last_synced:
            out["last_synced_at"] = self.last_synced_at
        out["message"] = self.message
        return out


def derive_status(configured: bool, last_check_ok: bool | None) -> IntegrationStatus:
    """Node deriveIntegrationStatus: Connected needs a passed probe."""
    if not configured:
        return IntegrationStatus.NOT_CONFIGURED
    if last_check_ok is None:
        return IntegrationStatus.NOT_CHECKED
    return (
        IntegrationStatus.CONNECTED
        if last_check_ok
        else IntegrationStatus.CONNECTION_ERROR
    )


def masked_spreadsheet_id(settings: Settings) -> str:
    """Node getMaskedSpreadsheetId."""
    raw = (settings.google_spreadsheet_id or "").strip()
    if not raw:
        return "Not configured"
    if len(raw) <= 8:
        return "••••"
    return f"••••{raw[-6:]}"


def masked_calendar_id(settings: Settings) -> str:
    """Node getMaskedCalendarId."""
    raw = (settings.google_calendar_id or "").strip()
    if not raw:
        return "Not configured"
    if raw == "primary":
        return "primary"
    at = raw.find("@")
    if at > 4:
        return f"{raw[:3]}••••{raw[at:]}"
    if len(raw) <= 8:
        return "••••"
    return f"••••{raw[-6:]}"


def redacted_webhook_host(settings: Settings) -> str:
    """Node getRedactedWebhookHost: scheme+host only, path masked."""
    raw = (
        settings.n8n_webhook_url.get_secret_value().strip()
        if settings.n8n_webhook_url
        else ""
    )
    if not raw:
        return "Not configured"
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return "Invalid URL format"
    return f"{parsed.scheme}://{parsed.netloc}/webhook/••••••"


def credential_shape_error(settings: Settings) -> str | None:
    """Node loadServiceAccountCreds validation errors, without network.

    Returns None when credentials parse (adapter still unbuilt), or
    Node's exact error message when they cannot.
    """
    inline = (
        settings.google_service_account_json.get_secret_value().strip()
        if settings.google_service_account_json
        else ""
    )
    if inline:
        return _parse_service_account(inline)
    file_path = (settings.google_service_account_file or "").strip()
    if file_path:
        path = Path(file_path)
        if not path.exists():
            return "GOOGLE_SERVICE_ACCOUNT_FILE path does not exist on the server."
        return _parse_service_account(path.read_text(encoding="utf-8"))
    return (
        "Google Service Account credentials not configured. Set "
        "GOOGLE_SERVICE_ACCOUNT_JSON (or GOOGLE_SERVICE_ACCOUNT_FILE)."
    )


def _parse_service_account(raw: str) -> str | None:
    """Node parseServiceAccountJson error messages."""
    text = raw.strip()
    if not text.startswith("{"):
        try:
            text = base64.b64decode(text, validate=False).decode("utf-8")
        except Exception:
            return (
                "GOOGLE_SERVICE_ACCOUNT_JSON is neither valid JSON nor "
                "base64-encoded JSON."
            )
    try:
        parsed = json.loads(text)
    except ValueError:
        return "GOOGLE_SERVICE_ACCOUNT_JSON contains invalid JSON."
    if not isinstance(parsed, dict):
        return "Service account credentials are missing client_email or private_key."
    email = parsed.get("client_email")
    key = parsed.get("private_key")
    if not (isinstance(email, str) and email.strip()) or not (
        isinstance(key, str) and key.replace("\\n", "\n").strip()
    ):
        return "Service account credentials are missing client_email or private_key."
    return None


def service_account_email(settings: Settings) -> str:
    """Client email for Node's calendar hint; '' when unparseable."""
    inline = (
        settings.google_service_account_json.get_secret_value().strip()
        if settings.google_service_account_json
        else ""
    )
    raw = inline
    if not raw and (settings.google_service_account_file or "").strip():
        path = Path((settings.google_service_account_file or "").strip())
        raw = path.read_text(encoding="utf-8") if path.exists() else ""
    text = raw.strip()
    if text and not text.startswith("{"):
        try:
            text = base64.b64decode(text).decode("utf-8")
        except Exception:
            return ""
    try:
        parsed = json.loads(text)
    except ValueError:
        return ""
    email = parsed.get("client_email") if isinstance(parsed, dict) else None
    return email.strip() if isinstance(email, str) else ""


@dataclass
class IntegrationsService:
    """App-wide probe state + status derivation (in-memory, Node parity)."""

    transport: httpx.AsyncBaseTransport | None = None
    clock: Callable[[], str] = now_iso
    _n8n: ProbeState = field(default_factory=ProbeState)
    _sheets: ProbeState = field(default_factory=ProbeState)
    _calendar: ProbeState = field(default_factory=ProbeState)
    last_synced_at: str | None = None
    tab_headers: dict[str, list[str]] = field(default_factory=dict)

    # --- sync status computation -------------------------------------
    def demo_status_list(self) -> list[dict[str, Any]]:
        """Demo list: all Demo Mode, no fabricated check time."""
        return [
            {
                "id": i,
                "name": n,
                "description": d,
                "status": IntegrationStatus.DEMO_MODE.value,
                "last_checked_at": None,
                "config_summary": DEMO_SUMMARY,
                "supports_test": t,
                "configured": False,
            }
            for i, n, d, t in DEFINITIONS
        ]

    def _n8n_status(self, settings: Settings) -> IntegrationStatus:
        last = self._n8n
        ok: bool | None = None
        if last.checked_at and last.status is not IntegrationStatus.NOT_CHECKED:
            ok = last.status is IntegrationStatus.CONNECTED
        return derive_status(settings.n8n_configured, ok)

    def sheets_status(self, settings: Settings) -> dict[str, Any]:
        """One shape both modes (#19); last_checked = last attempt."""
        configured = settings.sheets_configured
        status = self._sheets.status if configured else IntegrationStatus.NOT_CONFIGURED
        return {
            "configured": configured,
            "status": status.value,
            "spreadsheet_id_masked": masked_spreadsheet_id(settings),
            "last_synced_at": self.last_synced_at,
            "last_checked_at": self._sheets.checked_at or self.last_synced_at,
            "latency_ms": self._sheets.latency_ms,
            "last_error": (
                self._sheets.error
                if status is IntegrationStatus.CONNECTION_ERROR
                else None
            ),
            "cache_ttl_ms": settings.sheets_cache_ttl,
            "tab_headers": self.tab_headers,
            "credential_source": settings.credential_source,
        }

    def last_probe_at(self) -> str | None:
        """Latest probe attempt time, or None — never response time."""
        stamps = [
            p.checked_at
            for p in (self._n8n, self._sheets, self._calendar)
            if p.checked_at
        ]
        return max(stamps) if stamps else None

    def status_list(
        self, settings: Settings, google_linked_email: str | None = None
    ) -> list[dict[str, Any]]:
        """Node getIntegrationsStatusList, exact summaries/key order."""
        has_webhook = settings.n8n_configured
        n8n_status = self._n8n_status(settings)
        n8n_checked = self._n8n.checked_at  # last attempt, win or lose
        sheets = self.sheets_status(settings)
        cal_configured = settings.calendar_configured
        cal_status = (
            self._calendar.status
            if cal_configured
            else IntegrationStatus.NOT_CONFIGURED
        )

        def delegated(direct: bool) -> IntegrationStatus:
            if direct:
                return IntegrationStatus.NOT_CHECKED
            return (
                IntegrationStatus.VIA_N8N
                if has_webhook
                else IntegrationStatus.NOT_CONFIGURED
            )

        by_id: dict[str, dict[str, Any]] = {
            "google_sheets": {
                "status": sheets["status"],
                "last_checked_at": sheets["last_checked_at"],
                "config_summary": (
                    f"Spreadsheet {sheets['spreadsheet_id_masked']} via "
                    f"{sheets['credential_source']}"
                    if sheets["configured"]
                    else "Set GOOGLE_SPREADSHEET_ID and the Google service "
                    "account in server environment variables."
                ),
                "configured": sheets["configured"],
                **(
                    {"latency_ms": sheets["latency_ms"]}
                    if sheets["latency_ms"] is not None
                    else {}
                ),
                **(
                    {"last_error": sheets["last_error"]} if sheets["last_error"] else {}
                ),
            },
            "n8n_mcp_client": {
                "status": n8n_status.value,
                "last_checked_at": n8n_checked,
                "config_summary": (
                    f"Webhook host: {redacted_webhook_host(settings)}"
                    if has_webhook
                    else "N8N_WEBHOOK_URL missing in server environment"
                ),
                "configured": has_webhook,
                **(
                    {"latency_ms": self._n8n.latency_ms}
                    if self._n8n.latency_ms is not None
                    else {}
                ),
                **(
                    {"last_error": self._n8n.error}
                    if n8n_status is IntegrationStatus.CONNECTION_ERROR
                    and self._n8n.error
                    else {}
                ),
            },
            "gmail": {
                "status": (
                    IntegrationStatus.CONNECTED.value
                    if google_linked_email
                    else delegated(False).value
                ),
                "last_checked_at": None,
                "config_summary": (
                    f"Connected via your Google account "
                    f"({google_linked_email}). Quotes send from your Gmail."
                    if google_linked_email
                    else "Email delivery runs through the n8n workflow after "
                    "your confirmation."
                    if has_webhook
                    else "Connect Google above, or n8n, to enable "
                    "proposal email delivery."
                ),
                "configured": bool(google_linked_email) or has_webhook,
                **({"supports_test": True} if google_linked_email else {}),
                **(
                    {"last_error": self._n8n.error}
                    if n8n_status is IntegrationStatus.CONNECTION_ERROR
                    and self._n8n.error
                    else {}
                ),
            },
            "google_calendar": {
                "status": (
                    IntegrationStatus.CONNECTED.value
                    if google_linked_email
                    else cal_status.value
                    if cal_configured
                    else delegated(False).value
                ),
                "last_checked_at": (
                    self._calendar.checked_at if cal_configured else None
                ),
                "config_summary": (
                    f"Connected via your Google account "
                    f"({google_linked_email}). Bookings land in your Calendar."
                    if google_linked_email
                    else self._calendar_summary(settings)
                    if cal_configured
                    else "Calendar events are created through the n8n "
                    "workflow after your confirmation."
                    if has_webhook
                    else "Connect Google above, or n8n, to create calendar events."
                ),
                "configured": bool(google_linked_email)
                or cal_configured
                or has_webhook,
                **(
                    {"latency_ms": self._calendar.latency_ms}
                    if self._calendar.latency_ms is not None
                    else {}
                ),
                **(
                    {"last_error": self._calendar.error}
                    if cal_configured
                    and cal_status is IntegrationStatus.CONNECTION_ERROR
                    and self._calendar.error
                    else {"last_error": self._n8n.error}
                    if not cal_configured
                    and n8n_status is IntegrationStatus.CONNECTION_ERROR
                    and self._n8n.error
                    else {}
                ),
            },
            "gemini": {
                "status": delegated(settings.gemini_direct_configured).value,
                "last_checked_at": None,
                "config_summary": (
                    "AI provider key configured on server; not checked yet."
                    if settings.gemini_direct_configured
                    else "AI model runs inside the n8n workflow."
                    if has_webhook
                    else "Connect the AI provider or n8n to use the assistant."
                ),
                "configured": settings.gemini_direct_configured or has_webhook,
            },
            "google_docs": {
                "status": derive_status(settings.docs_configured, None).value,
                "last_checked_at": None,
                "config_summary": (
                    "Proposal template configured; not checked yet."
                    if settings.docs_configured
                    else "Set GOOGLE_PROPOSAL_TEMPLATE_ID and the Google "
                    "service account in server environment variables."
                ),
                "configured": settings.docs_configured,
            },
            "tavily": {
                "status": delegated(settings.tavily_direct_configured).value,
                "last_checked_at": None,
                "config_summary": (
                    "Market research key configured on server; not checked yet."
                    if settings.tavily_direct_configured
                    else "Market research runs through the n8n workflow."
                    if has_webhook
                    else "Connect Tavily Market Research or n8n to run market research."
                ),
                "configured": settings.tavily_direct_configured or has_webhook,
            },
        }
        out: list[dict[str, Any]] = []
        for i, n, d, t in DEFINITIONS:
            item: dict[str, Any] = {
                "id": i,
                "name": n,
                "description": d,
                "status": IntegrationStatus.NOT_CHECKED.value,
                "last_checked_at": None,
                "config_summary": "",
                "supports_test": t,
            }
            item.update(by_id[i])
            out.append(item)
        return out

    def _calendar_summary(self, settings: Settings) -> str:
        if self._calendar.summary:
            return f"Calendar {masked_calendar_id(settings)} ({self._calendar.summary})"
        return f"Calendar {masked_calendar_id(settings)} via Service Account"

    # --- async probes (wait on network) ------------------------------
    async def sync_sheets(
        self, settings: Settings, counts: dict[str, int]
    ) -> dict[str, Any]:
        """Node syncFromGoogleSheets result (adapter unbuilt: honest)."""
        if not settings.sheets_configured:
            msg = (
                "Google Sheets is not configured. Set "
                "GOOGLE_SPREADSHEET_ID and GOOGLE_SERVICE_ACCOUNT_JSON "
                "(or GOOGLE_SERVICE_ACCOUNT_FILE)."
            )
            self._sheets = ProbeState(IntegrationStatus.NOT_CONFIGURED, self.clock())
            return {
                "ok": False,
                "status": "Not configured",
                "from_cache": False,
                "last_synced_at": self.last_synced_at,
                "counts": counts,
                "tabs_synced": [],
                "error": msg,
                "message": msg,
            }
        start = time.monotonic()
        error = credential_shape_error(settings) or GOOGLE_UNAVAILABLE_ERROR
        latency = int((time.monotonic() - start) * 1000)
        self._sheets = ProbeState(
            IntegrationStatus.CONNECTION_ERROR, self.clock(), latency, error
        )
        return {
            "ok": False,
            "status": "Connection error",
            "from_cache": True,
            "fallback": "store_json",
            "last_synced_at": self.last_synced_at,
            "counts": counts,
            "tabs_synced": [],
            "latency_ms": latency,
            "error": error,
            "message": (
                f"Google Sheets sync failed ({error}). Serving cached/local data."
            ),
        }

    async def test_sheets(
        self, settings: Settings, counts: dict[str, int]
    ) -> ProbeResult:
        """Node testGoogleSheetsConnection = forced sync."""
        res = await self.sync_sheets(settings, counts)
        return ProbeResult(
            IntegrationStatus(res["status"]),
            self.clock(),
            res["message"],
            res.get("latency_ms"),
            res["last_synced_at"],
            True,
        )

    async def test_calendar(self, settings: Settings) -> ProbeResult:
        """Node testGoogleCalendarConnection (adapter unbuilt: honest)."""
        checked = self.clock()
        if not settings.service_account_configured:
            msg = (
                "Google Calendar direct check is not configured. Add "
                "GOOGLE_SERVICE_ACCOUNT_JSON (or "
                "GOOGLE_SERVICE_ACCOUNT_FILE) and GOOGLE_CALENDAR_ID "
                "in Secrets."
            )
            self._calendar = ProbeState(
                IntegrationStatus.NOT_CONFIGURED, checked, error=msg
            )
            return ProbeResult(IntegrationStatus.NOT_CONFIGURED, checked, msg)
        if not (settings.google_calendar_id or "").strip():
            email = service_account_email(settings)
            hint = (
                f" Share your calendar with {email} after adding it." if email else ""
            )
            msg = f"GOOGLE_CALENDAR_ID is not set in server Secrets.{hint}"
            self._calendar = ProbeState(
                IntegrationStatus.NOT_CONFIGURED, checked, error=msg
            )
            return ProbeResult(IntegrationStatus.NOT_CONFIGURED, checked, msg)
        start = time.monotonic()
        error = credential_shape_error(settings) or GOOGLE_UNAVAILABLE_ERROR
        latency = int((time.monotonic() - start) * 1000)
        self._calendar = ProbeState(
            IntegrationStatus.CONNECTION_ERROR, checked, latency, error
        )
        return ProbeResult(IntegrationStatus.CONNECTION_ERROR, checked, error, latency)

    async def test_n8n(self, settings: Settings) -> ProbeResult:
        """Node testN8nWebhookConnection: real health-check ping."""
        checked = self.clock()
        if not settings.n8n_configured:
            self._n8n = ProbeState(IntegrationStatus.NOT_CONFIGURED, checked)
            return ProbeResult(
                IntegrationStatus.NOT_CONFIGURED,
                checked,
                "n8n is not configured. Set N8N_WEBHOOK_URL in server "
                "environment variables.",
            )
        try:
            _reply, _session, latency = await self._call_n8n(
                settings,
                f"qf-health-{now_ms()}",
                "Health check ping from QuoteFlow portal. "
                "Please reply with a brief status confirmation "
                "only; do not execute any write tools.",
                N8N_PROBE_TIMEOUT_S,
            )
        except _ProbeError as err:
            return ProbeResult(err.status, self.clock(), str(err), self._n8n.latency_ms)
        return ProbeResult(
            IntegrationStatus.CONNECTED,
            self.clock(),
            "n8n workflow responded successfully.",
            latency,
        )

    async def call_agent(
        self, settings: Settings, session_id: str, message: str
    ) -> dict[str, Any]:
        """Node callN8nAgent for /agent; raises N8nAgentError on failure.

        Shares the probe's last-check state, as Node's module state
        does. Unconfigured answers 503, timeout 504, anything else
        502 — the route maps N8nAgentError.http_status verbatim.
        """
        reply, response_session, latency = await self._call_agent_full(
            settings, session_id, message, settings.n8n_timeout_ms / 1000
        )
        return {
            "ok": True,
            "session_id": response_session,
            "reply": reply,
            "source": "n8n_live",
            "latency_ms": latency,
        }

    async def call_agent_reply(
        self,
        settings: Settings,
        session_id: str,
        message: str,
        timeout_s: float,
    ) -> str:
        """Node callN8nAgent with a timeout override; reply only.

        Market research (45s) and, later, send/booking dispatch use
        this seam; failure mapping matches call_agent exactly.
        """
        reply, _session, _latency = await self._call_agent_full(
            settings, session_id, message, timeout_s
        )
        return reply

    async def _call_agent_full(
        self,
        settings: Settings,
        session_id: str,
        message: str,
        timeout_s: float,
    ) -> tuple[str, str, int]:
        """Shared Node callN8nAgent body: reply/session/latency."""
        if not settings.n8n_configured:
            self._n8n = ProbeState(
                IntegrationStatus.NOT_CONFIGURED,
                self.clock(),
                error="N8N_WEBHOOK_URL is not configured.",
            )
            raise N8nAgentError(
                "n8n is not configured. Set N8N_WEBHOOK_URL in your "
                "server environment variables.",
                503,
            )
        try:
            return await self._call_n8n(settings, session_id, message, timeout_s)
        except _ProbeError as err:
            raise N8nAgentError(str(err), err.http_status) from None

    async def _call_n8n(
        self, settings: Settings, session_id: str, message: str, timeout_s: float
    ) -> tuple[str, str, int]:
        """Node callN8nAgent; updates state, returns reply/session/latency."""
        raw = (
            settings.n8n_webhook_url.get_secret_value().strip()
            if settings.n8n_webhook_url
            else ""
        )
        url_error = _validate_webhook_url(raw, settings)
        if url_error:
            # #19: record the failure; no stale previous status.
            self._n8n = ProbeState(
                IntegrationStatus.CONNECTION_ERROR, self.clock(), None, url_error
            )
            raise _ProbeError(IntegrationStatus.CONNECTION_ERROR, url_error)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if settings.n8n_api_key and settings.n8n_api_key.get_secret_value().strip():
            headers["X-N8N-API-KEY"] = settings.n8n_api_key.get_secret_value().strip()
        start = time.monotonic()
        try:
            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=timeout_s,
                trust_env=False,
            ) as client:
                res = await client.post(
                    raw,
                    headers=headers,
                    json={"session_id": session_id, "message": message},
                )
        except httpx.TimeoutException:
            latency = int((time.monotonic() - start) * 1000)
            timeout_sec = round(timeout_s)
            self._n8n = ProbeState(
                IntegrationStatus.CONNECTION_ERROR,
                self.clock(),
                latency,
                f"Timed out after {timeout_sec}s",
            )
            raise _ProbeError(
                IntegrationStatus.CONNECTION_ERROR,
                f"n8n webhook timed out after {timeout_sec} seconds. "
                "Please retry or check workflow status.",
                http_status=504,
            ) from None
        except httpx.HTTPError:
            latency = int((time.monotonic() - start) * 1000)
            msg = (
                "Network error reaching n8n webhook. Verify the "
                "workflow URL is reachable and active."
            )
            self._n8n = ProbeState(
                IntegrationStatus.CONNECTION_ERROR, self.clock(), latency, msg
            )
            raise _ProbeError(IntegrationStatus.CONNECTION_ERROR, msg) from None
        latency = int((time.monotonic() - start) * 1000)
        if not res.is_success:
            msg = (
                f"n8n webhook returned HTTP {res.status_code}. "
                "Check that the workflow is active."
            )
            self._n8n = ProbeState(
                IntegrationStatus.CONNECTION_ERROR,
                self.clock(),
                latency,
                f"Webhook returned HTTP {res.status_code}",
            )
            raise _ProbeError(IntegrationStatus.CONNECTION_ERROR, msg)
        reply = _extract_reply(res)
        if not reply:
            msg = "n8n webhook responded without a valid reply payload."
            self._n8n = ProbeState(
                IntegrationStatus.CONNECTION_ERROR,
                self.clock(),
                latency,
                "Webhook returned an empty or unexpected payload format.",
            )
            raise _ProbeError(IntegrationStatus.CONNECTION_ERROR, msg)
        self._n8n = ProbeState(IntegrationStatus.CONNECTED, self.clock(), latency)
        return reply, _response_session(res, session_id), latency


class _ProbeError(Exception):
    """Probe failure carrying its truthful status and HTTP mapping."""

    def __init__(
        self,
        status: IntegrationStatus,
        message: str,
        http_status: int = 502,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.http_status = http_status


class N8nAgentError(Exception):
    """Live agent failure; http_status is Node's 503/504/502 mapping."""

    def __init__(self, message: str, http_status: int) -> None:
        super().__init__(message)
        self.http_status = http_status


_BLOCKED_172 = re.compile(r"^172\.(1[6-9]|2\d|3[0-1])\.")


def _validate_webhook_url(raw: str, settings: Settings) -> str | None:
    """Node validateOutboundWebhookUrl error messages."""
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.hostname:
        return "Configured N8N_WEBHOOK_URL is not a valid URL."
    if parsed.scheme not in ("https", "http"):
        return "N8N_WEBHOOK_URL must use http or https protocol."
    host = parsed.hostname.lower()
    blocked = (
        host in ("localhost", "127.0.0.1", "::1", "169.254.169.254")
        or host.startswith(("10.", "192.168."))
        or bool(_BLOCKED_172.match(host))
    )
    if blocked and (settings.app_env or "") == "production":
        return "Blocked private or loopback address for N8N_WEBHOOK_URL in production."
    return None


def _extract_reply(res: httpx.Response) -> str:
    """Node extractReplyFromN8nPayload (probe success criterion)."""
    return _reply_from(_parsed_body(res))


def _parsed_body(res: httpx.Response) -> Any:
    """Node: JSON.parse the text, falling back to the raw text."""
    try:
        return res.json() if res.text else {}
    except ValueError:
        return res.text


def _response_session(res: httpx.Response, fallback: str) -> str:
    """Node: payload session_id wins when it is a string."""
    data = _parsed_body(res)
    if isinstance(data, dict) and isinstance(data.get("session_id"), str):
        return str(data["session_id"])
    return fallback


def _reply_from(data: Any) -> str:
    """Node extractReplyFromN8nPayload, candidate semantics exact.

    The candidate is the first non-nullish of reply/output/response/
    text/message/answer; a non-string non-object candidate (number,
    boolean, array) yields '' rather than trying the next key.
    """
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, list) and data:
        return _reply_from(data[0])
    if isinstance(data, dict):
        candidate = next(
            (
                data[key]
                for key in ("reply", "output", "response", "text", "message", "answer")
                if data.get(key) is not None
            ),
            None,
        )
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        if isinstance(candidate, dict):
            return json.dumps(candidate, indent=2, ensure_ascii=False)
    return ""
