"""Per-user Google OAuth + Gmail/Calendar calls (Phase 3).

Each freelancer connects their own Google account; QuoteFlow holds
only the permission token Google issued, Fernet-encrypted at rest.
The super admin sees the linked email address and nothing else
(decision #17) — no code path here reads mailbox/calendar content.

Transport is injectable so tests mock Google with httpx.MockTransport;
production uses a real client with a bounded timeout.
"""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.constants import (
    CALENDAR_EVENTS_URL,
    GMAIL_SEND_URL,
    GOOGLE_AUTH_URL,
    GOOGLE_REVOKE_URL,
    GOOGLE_SCOPES,
    GOOGLE_TOKEN_URL,
    GOOGLE_USERINFO_URL,
    OAUTH_STATE_TTL_MINUTES,
    ErrorCode,
)
from app.core.exceptions import IntegrationError, IntegrationNotConfigured
from app.db.base import session_scope
from app.db.models import EmailOutbox, IntegrationCredential, User, UserRole
from app.services.audit import record_audit_row

GOOGLE_TIMEOUT_S = 30.0
NOT_CONFIGURED_MESSAGE = (
    "Google integration is not configured on this deployment. "
    "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and "
    "INTEGRATION_ENCRYPTION_KEY in the server environment."
)
RECONNECT_MESSAGE = (
    "Your Google connection has expired or was revoked. "
    "Reconnect Google from the Integrations page."
)


def _aware(value: datetime) -> datetime:
    """SQLite returns naive datetimes; treat stored values as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class GoogleOAuthService:
    """OAuth flow + token lifecycle + Gmail send + Calendar create."""

    def __init__(
        self,
        settings: Settings,
        factory: sessionmaker[Session] | None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Bind config; ``factory`` None means accounts unconfigured."""
        self._settings = settings
        self._factory = factory
        self._transport = transport

    # -- configuration / crypto -------------------------------------

    @property
    def app_origin(self) -> str:
        """Public origin derived from the configured redirect URI."""
        parsed = urlparse(self._settings.google_redirect_uri)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""

    @property
    def configured(self) -> bool:
        """True when OAuth credentials + encryption key are present."""
        return self._settings.google_oauth_configured and self._factory is not None

    def require_configured(self) -> None:
        """Honest 503 until Ahsan sets the three env vars."""
        if not self.configured:
            raise IntegrationNotConfigured(
                NOT_CONFIGURED_MESSAGE,
                code=ErrorCode.INTEGRATION_NOT_CONFIGURED,
            )

    def _fernet(self) -> Fernet:
        key = self._settings.integration_encryption_key
        assert key is not None  # require_configured ran first
        try:
            return Fernet(key.get_secret_value().strip().encode())
        except (ValueError, TypeError) as err:
            raise IntegrationNotConfigured(
                "INTEGRATION_ENCRYPTION_KEY is not a valid Fernet key. "
                "Generate one and set it in the server environment.",
                code=ErrorCode.INTEGRATION_NOT_CONFIGURED,
            ) from err

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a token for storage."""
        return self._fernet().encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a stored token; wrong key = honest reconnect error."""
        try:
            return self._fernet().decrypt(ciphertext.encode()).decode()
        except InvalidToken as err:
            raise IntegrationError(
                RECONNECT_MESSAGE, code=ErrorCode.INTEGRATION_ERROR
            ) from err

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport, timeout=GOOGLE_TIMEOUT_S, trust_env=False
        )

    # -- state cookie (CSRF + PKCE verifier binding) -----------------

    def _sign(self, payload: dict[str, Any]) -> str:
        secret = self._settings.jwt_secret
        assert secret is not None
        raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        signature = hmac.new(
            secret.get_secret_value().encode(), raw.encode(), hashlib.sha256
        ).hexdigest()
        return f"{raw}.{signature}"

    def _unsign(self, value: str) -> dict[str, Any] | None:
        secret = self._settings.jwt_secret
        if secret is None or "." not in value:
            return None
        raw, _, signature = value.rpartition(".")
        expected = hmac.new(
            secret.get_secret_value().encode(), raw.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        try:
            payload: dict[str, Any] = json.loads(base64.urlsafe_b64decode(raw.encode()))
        except (ValueError, TypeError):
            return None
        return payload

    def begin_connect(self, user_id: str) -> tuple[str, str]:
        """Return (Google authorization URL, signed state cookie value)."""
        self.require_configured()
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        nonce = secrets.token_urlsafe(32)
        cookie = self._sign(
            {
                "user_id": user_id,
                "nonce": nonce,
                "verifier": verifier,
                "exp": (
                    datetime.now(UTC) + timedelta(minutes=OAUTH_STATE_TTL_MINUTES)
                ).timestamp(),
            }
        )
        params = {
            "client_id": (self._settings.google_client_id or "").strip(),
            "redirect_uri": self._settings.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(GOOGLE_SCOPES),
            "state": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}", cookie

    def verify_state(self, cookie_value: str, state: str) -> dict[str, Any]:
        """Validate callback state against the signed cookie."""
        payload = self._unsign(cookie_value)
        if (
            payload is None
            or not hmac.compare_digest(str(payload.get("nonce", "")), state)
            or float(payload.get("exp", 0)) < datetime.now(UTC).timestamp()
        ):
            raise IntegrationError(
                "Google sign-in state check failed. Start again from "
                "the Integrations page.",
                code=ErrorCode.INTEGRATION_ERROR,
            )
        return payload

    # -- credential storage ------------------------------------------

    def credential_for(
        self, session: Session, owner_id: str
    ) -> IntegrationCredential | None:
        """The owner's active Google credential, if connected."""
        return session.scalar(
            select(IntegrationCredential).where(
                IntegrationCredential.owner_id == owner_id,
                IntegrationCredential.provider == "google",
                IntegrationCredential.deleted_at.is_(None),
                IntegrationCredential.revoked_at.is_(None),
            )
        )

    def status(self, owner_id: str) -> dict[str, Any]:
        """Connection status for the owner; address only, no tokens."""
        if not self.configured:
            return {
                "configured": False,
                "connected": False,
                "linked_email": None,
                "scopes": [],
                "message": NOT_CONFIGURED_MESSAGE,
            }
        assert self._factory is not None
        with session_scope(self._factory) as session:
            row = self.credential_for(session, owner_id)
            if row is None:
                return {
                    "configured": True,
                    "connected": False,
                    "linked_email": None,
                    "scopes": [],
                    "message": "Google is not connected yet.",
                }
            return {
                "configured": True,
                "connected": True,
                "linked_email": row.linked_email,
                "scopes": row.scopes.split(),
                "message": f"Connected as {row.linked_email}.",
            }

    def connected(self, owner_id: str) -> bool:
        """True when this owner has a usable Google connection."""
        return bool(self.status(owner_id)["connected"])

    def complete_connect(
        self, user_id: str, code: str, verifier: str
    ) -> IntegrationCredential:
        """Exchange the code, store encrypted tokens, return the row."""
        self.require_configured()
        secret = self._settings.google_client_secret
        assert secret is not None
        with self._client() as client:
            token_response = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": (self._settings.google_client_id or "").strip(),
                    "client_secret": secret.get_secret_value().strip(),
                    "redirect_uri": self._settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": verifier,
                },
            )
            if token_response.status_code != 200:
                raise IntegrationError(
                    "Google rejected the sign-in code. Try connecting again.",
                    code=ErrorCode.INTEGRATION_ERROR,
                )
            tokens = token_response.json()
            access_token = str(tokens.get("access_token", ""))
            if not access_token:
                raise IntegrationError(
                    "Google did not return an access token. Try again.",
                    code=ErrorCode.INTEGRATION_ERROR,
                )
            userinfo = client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if userinfo.status_code != 200:
                raise IntegrationError(
                    "Google did not return your email address. Try again.",
                    code=ErrorCode.INTEGRATION_ERROR,
                )
            linked_email = str(userinfo.json().get("email", "")).strip().lower()
        if not linked_email:
            raise IntegrationError(
                "Google did not return your email address. Try again.",
                code=ErrorCode.INTEGRATION_ERROR,
            )
        expires_in = tokens.get("expires_in")
        expires_at = (
            datetime.now(UTC) + timedelta(seconds=float(expires_in))
            if isinstance(expires_in, (int, float))
            else None
        )
        refresh_token = tokens.get("refresh_token")
        assert self._factory is not None
        with session_scope(self._factory) as session:
            row = self.credential_for(session, user_id)
            if row is None:
                row = IntegrationCredential(owner_id=user_id, provider="google")
                session.add(row)
            row.linked_email = linked_email
            row.access_token_encrypted = self.encrypt(access_token)
            if refresh_token:
                row.refresh_token_encrypted = self.encrypt(str(refresh_token))
            row.scopes = str(tokens.get("scope", " ".join(GOOGLE_SCOPES)))
            row.expires_at = expires_at
            row.revoked_at = None
            row.deleted_at = None
            session.flush()
            record_audit_row(
                session,
                user_id,
                "integration.google_connected",
                "integration",
                "google",
                f"Google connected ({linked_email}).",
            )
            session.expunge(row)
            return row

    def disconnect(self, owner_id: str) -> bool:
        """Revoke at Google best-effort; soft-delete the credential."""
        self.require_configured()
        assert self._factory is not None
        with session_scope(self._factory) as session:
            row = self.credential_for(session, owner_id)
            if row is None:
                return False
            token = None
            try:
                token = self.decrypt(
                    row.refresh_token_encrypted or row.access_token_encrypted
                )
            except IntegrationError:
                token = None
            row.deleted_at = datetime.now(UTC)
            row.revoked_at = datetime.now(UTC)
            record_audit_row(
                session,
                owner_id,
                "integration.google_disconnected",
                "integration",
                "google",
                f"Google disconnected ({row.linked_email}).",
            )
            session.flush()
        if token:
            try:
                with self._client() as client:
                    client.post(GOOGLE_REVOKE_URL, data={"token": token})
            except httpx.HTTPError:
                pass  # Local disconnect already stands; never claim more.
        return True

    # -- access token lifecycle --------------------------------------

    def _access_token(self, session: Session, row: IntegrationCredential) -> str:
        """Valid access token, refreshing (and persisting) if expired."""
        if row.expires_at is None or _aware(row.expires_at) > datetime.now(UTC):
            return self.decrypt(row.access_token_encrypted)
        if not row.refresh_token_encrypted:
            row.revoked_at = datetime.now(UTC)
            session.flush()
            raise IntegrationError(RECONNECT_MESSAGE, code=ErrorCode.INTEGRATION_ERROR)
        secret = self._settings.google_client_secret
        assert secret is not None
        with self._client() as client:
            response = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": (self._settings.google_client_id or "").strip(),
                    "client_secret": secret.get_secret_value().strip(),
                    "refresh_token": self.decrypt(row.refresh_token_encrypted),
                    "grant_type": "refresh_token",
                },
            )
        if response.status_code != 200:
            row.revoked_at = datetime.now(UTC)
            session.flush()
            raise IntegrationError(RECONNECT_MESSAGE, code=ErrorCode.INTEGRATION_ERROR)
        tokens = response.json()
        access_token = str(tokens.get("access_token", ""))
        if not access_token:
            raise IntegrationError(RECONNECT_MESSAGE, code=ErrorCode.INTEGRATION_ERROR)
        row.access_token_encrypted = self.encrypt(access_token)
        expires_in = tokens.get("expires_in")
        if isinstance(expires_in, (int, float)):
            row.expires_at = datetime.now(UTC) + timedelta(seconds=float(expires_in))
        session.flush()
        return access_token

    def _owner_token(self, owner_id: str) -> tuple[str, str]:
        """(access_token, linked_email) or honest reconnect error."""
        self.require_configured()
        assert self._factory is not None
        with session_scope(self._factory) as session:
            row = self.credential_for(session, owner_id)
            if row is None:
                raise IntegrationError(
                    "Google is not connected. Connect it from the "
                    "Integrations page first.",
                    code=ErrorCode.INTEGRATION_ERROR,
                )
            return self._access_token(session, row), row.linked_email

    def probe(self, owner_id: str) -> str:
        """Lightweight live check; returns linked email on success."""
        access_token, linked_email = self._owner_token(owner_id)
        try:
            with self._client() as client:
                response = client.get(
                    GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
        except httpx.HTTPError as err:
            raise IntegrationError(
                f"Google could not be reached: {err}",
                code=ErrorCode.INTEGRATION_ERROR,
            ) from err
        if response.status_code != 200:
            raise IntegrationError(RECONNECT_MESSAGE, code=ErrorCode.INTEGRATION_ERROR)
        return linked_email

    # -- Gmail / Calendar --------------------------------------------

    def send_gmail(
        self, owner_id: str, to_email: str, subject: str, html_body: str
    ) -> str:
        """Send via the owner's Gmail; returns Gmail's message id."""
        access_token, linked_email = self._owner_token(owner_id)
        message = EmailMessage()
        message["From"] = linked_email
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content("This quote email needs an HTML-capable mail client.")
        message.add_alternative(html_body, subtype="html")
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        try:
            with self._client() as client:
                response = client.post(
                    GMAIL_SEND_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    json={"raw": raw},
                )
        except httpx.HTTPError as err:
            raise IntegrationError(
                f"Gmail could not be reached: {err}",
                code=ErrorCode.EMAIL_DELIVERY_FAILED,
            ) from err
        if response.status_code != 200:
            raise IntegrationError(
                f"Gmail rejected the send (HTTP {response.status_code}).",
                code=ErrorCode.EMAIL_DELIVERY_FAILED,
            )
        return str(response.json().get("id", ""))

    def create_calendar_event(
        self,
        owner_id: str,
        *,
        summary: str,
        start_iso: str,
        end_iso: str,
        timezone: str,
        description: str,
        attendee_email: str,
    ) -> str:
        """Create a primary-calendar event; returns Google's event id."""
        access_token, _ = self._owner_token(owner_id)
        payload = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso, "timeZone": timezone},
            "end": {"dateTime": end_iso, "timeZone": timezone},
            "attendees": [{"email": attendee_email}],
        }
        try:
            with self._client() as client:
                response = client.post(
                    CALENDAR_EVENTS_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    json=payload,
                )
        except httpx.HTTPError as err:
            raise IntegrationError(
                f"Google Calendar could not be reached: {err}",
                code=ErrorCode.CALENDAR_BOOKING_FAILED,
            ) from err
        if response.status_code not in (200, 201):
            raise IntegrationError(
                f"Google Calendar rejected the event (HTTP {response.status_code}).",
                code=ErrorCode.CALENDAR_BOOKING_FAILED,
            )
        event_id = str(response.json().get("id", ""))
        if not event_id:
            raise IntegrationError(
                "Google Calendar did not return an event id.",
                code=ErrorCode.CALENDAR_BOOKING_FAILED,
            )
        return event_id

    # -- system mail via super admin's Gmail --------------------------

    def deliver_outbox(self, app_origin: str) -> int:
        """Send pending verification mail from the admin's Gmail.

        Returns how many were sent. No admin connection = stays
        honestly pending; a row is marked sent only on Gmail success.
        """
        if not self.configured:
            return 0
        assert self._factory is not None
        sent = 0
        with session_scope(self._factory) as session:
            admin = session.scalar(
                select(User).where(
                    User.role == UserRole.SUPER_ADMIN.value,
                    User.deleted_at.is_(None),
                )
            )
            if admin is None or self.credential_for(session, admin.id) is None:
                return 0
            pending = session.scalars(
                select(EmailOutbox).where(EmailOutbox.status == "pending")
            ).all()
            rows = [
                (row.id, row.to_email, dict(row.payload), row.kind) for row in pending
            ]
            admin_id = admin.id
        for row_id, to_email, payload, kind in rows:
            if kind != "email_change_verification":
                continue
            token = str(payload.get("token", ""))
            if not token:
                continue
            link = f"{app_origin.rstrip('/')}/verify-email?token={token}"
            html = (
                "<p>Confirm your new QuoteFlow email address:</p>"
                f'<p><a href="{link}">Verify email</a></p>'
                "<p>The link expires in 24 hours. If you did not ask "
                "for this, ignore this email.</p>"
            )
            try:
                self.send_gmail(admin_id, to_email, "Verify your QuoteFlow email", html)
            except IntegrationError:
                continue
            with session_scope(self._factory) as session:
                row = session.get(EmailOutbox, row_id)
                if row is not None and row.status == "pending":
                    row.status = "sent"
                    row.sent_at = datetime.now(UTC)
                    row.payload = {"new_email": payload.get("new_email")}
                    sent += 1
        return sent
