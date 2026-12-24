"""Core entities as frozen dataclasses, mirroring Node's store records.

Field names match server/store.ts exactly so JSON shapes stay at parity.
Enriched API fields Node computes per request (client_name, is_expired,
quotes_count, ...) are not stored and do not live here. Money and
percentages are Decimal; timestamps stay ISO strings, as in Node.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any, NewType

OwnerId = NewType("OwnerId", str)
"""Whose workspace a record belongs to; in every repository signature."""


class ClientStatus(StrEnum):
    """Client lifecycle states (Node: 'Active' | 'Lead')."""

    ACTIVE = "Active"
    LEAD = "Lead"


class QuoteStatus(StrEnum):
    """Quote pipeline states (Node: 'Draft' | 'Sent' | 'Approved')."""

    DRAFT = "Draft"
    SENT = "Sent"
    APPROVED = "Approved"


class BookingStatus(StrEnum):
    """Booking states (Node: 'Confirmed' | 'Pending' | 'Cancelled')."""

    CONFIRMED = "Confirmed"
    PENDING = "Pending"
    CANCELLED = "Cancelled"


class ExecutionMode(StrEnum):
    """How a record was created: demo seed, local, or live n8n.

    ``local`` (fix #13) is a real live-mode record kept only in
    QuoteFlow — not written to Google Calendar/Sheets — and must
    never be dressed as ``demo``.
    """

    DEMO = "demo"
    LOCAL = "local"
    N8N_LIVE = "n8n_live"
    GOOGLE_LIVE = "google_live"


class ActivityType(StrEnum):
    """Dashboard activity event kinds (derived in Node, stored here)."""

    CLIENT_ADDED = "client_added"
    QUOTE_CREATED = "quote_created"
    QUOTE_SENT = "quote_sent"
    QUOTE_APPROVED = "quote_approved"
    BOOKING_CONFIRMED = "booking_confirmed"


@dataclass(frozen=True)
class RateCardService:
    """One sellable service on the owner's rate card (SRV-xx)."""

    service_id: str
    service_name: str
    category: str
    unit: str
    base_rate_usd: Decimal
    min_units: Decimal
    tax_rate_pct: Decimal
    default_duration_hrs: Decimal
    active: bool = True


@dataclass(frozen=True)
class Client:
    """A client or lead (CLI-xxx)."""

    client_id: str
    full_name: str
    company: str
    email: str
    phone: str
    timezone: str
    preferred_currency: str
    status: ClientStatus
    notes: str
    created_at: str


@dataclass(frozen=True)
class Quote:
    """A priced quote (QT-YYYY-xxx); totals come from pricing service."""

    quote_id: str
    created_at: str
    client_id: str
    service_id: str
    units: Decimal
    discount_pct: Decimal
    market_adj_usd: Decimal
    subtotal_usd: Decimal
    tax_usd: Decimal
    total_usd: Decimal
    status: QuoteStatus
    valid_until: str
    doc_url: str
    notes: str
    execution_mode: ExecutionMode
    market_notes: str | None = None
    sent_at: str | None = None
    approved_at: str | None = None


@dataclass(frozen=True)
class Booking:
    """A booked meeting against a quote (BK-YYYY-xxx)."""

    booking_id: str
    quote_id: str
    client_id: str
    calendar_event_id: str
    start_iso: str
    end_iso: str
    timezone: str
    meeting_type: str
    status: BookingStatus
    deposit_paid: bool
    notes: str
    created_at: str
    execution_mode: ExecutionMode


@dataclass(frozen=True)
class ActivityEvent:
    """One dashboard activity entry (Node derives these from records)."""

    id: str
    type: ActivityType
    title: str
    detail: str
    timestamp: str
    resource_id: str
    route: str


@dataclass(frozen=True)
class GeneralSettings:
    """Portal-wide defaults."""

    app_name: str = "QuoteFlow"
    default_currency: str = "USD"
    default_timezone: str = "America/New_York"
    default_quote_validity_days: int = 30
    show_tax_breakdown: bool = True


@dataclass(frozen=True)
class QuoteSettings:
    """Quote defaults and market-adjustment guardrail caps."""

    default_discount_pct: Decimal = Decimal(0)
    # None = use each service's own tax rate (demo/golden unchanged);
    # an owner-set value overrides it for their quotes (slice 4).
    default_tax_rate_pct: Decimal | None = None
    currency_locale: str = "en-US"
    auto_flag_expired: bool = True
    max_positive_market_adj_usd: Decimal = Decimal(10000)
    max_negative_market_adj_usd: Decimal = Decimal(-5000)


@dataclass(frozen=True)
class AiSettings:
    """Assistant behaviour toggles."""

    assistant_enabled: bool = True
    persist_session_in_browser: bool = True
    allow_drawer_shortcut: bool = True


@dataclass(frozen=True)
class SecuritySettings:
    """Security toggles; env-derived values are overlaid by config later."""

    admin_key_enforced: bool = False
    # Env-derived; validated as a positive integer in core/config.
    rate_limit_max_per_min: int = 120
    require_email_confirmation: bool = True
    require_booking_confirmation: bool = True
    audit_logging_enabled: bool = True


@dataclass(frozen=True)
class BusinessSettings:
    """Owner branding (slice 4); logo is a URL, no upload storage yet."""

    business_name: str = ""
    logo_url: str = ""
    email_signature: str = ""


@dataclass(frozen=True)
class BookingSettings:
    """Working-hours rules enforced for logged-in owners (slice 4).

    ``working_days`` is a comma list of mon..sun keys; hours are
    HH:MM in the owner's general.default_timezone.
    """

    working_days: str = "mon,tue,wed,thu,fri"
    working_hours_start: str = "09:00"
    working_hours_end: str = "17:00"
    default_duration_mins: int = 60
    buffer_mins: int = 0


@dataclass(frozen=True)
class PortalSettings:
    """All owner settings, grouped exactly as Node's PortalSettings."""

    general: GeneralSettings = field(default_factory=GeneralSettings)
    quotes: QuoteSettings = field(default_factory=QuoteSettings)
    ai: AiSettings = field(default_factory=AiSettings)
    security: SecuritySettings = field(default_factory=SecuritySettings)
    business: BusinessSettings = field(default_factory=BusinessSettings)
    booking: BookingSettings = field(default_factory=BookingSettings)


def client_record(client: Client) -> dict[str, Any]:
    """Client as Node's ClientRecord JSON: same keys, same order."""
    return {
        "client_id": client.client_id,
        "full_name": client.full_name,
        "company": client.company,
        "email": client.email,
        "phone": client.phone,
        "timezone": client.timezone,
        "preferred_currency": client.preferred_currency,
        "status": client.status.value,
        "notes": client.notes,
        "created_at": client.created_at,
    }


def json_number(value: Decimal) -> int | float:
    """Decimal -> JSON number as Node serialises it (2, not 2.0)."""
    return int(value) if value == value.to_integral_value() else float(value)


def quote_record(quote: Quote) -> dict[str, Any]:
    """Quote as Node's QuoteRecord JSON: same keys, same order.

    Optional fields appear only when set. One canonical order for
    every quote, seed or API-created: market_notes, sent_at,
    approved_at, then execution_mode last.
    """
    record: dict[str, Any] = {
        "quote_id": quote.quote_id,
        "created_at": quote.created_at,
        "client_id": quote.client_id,
        "service_id": quote.service_id,
        "units": json_number(quote.units),
        "discount_pct": json_number(quote.discount_pct),
        "market_adj_usd": json_number(quote.market_adj_usd),
        "subtotal_usd": json_number(quote.subtotal_usd),
        "tax_usd": json_number(quote.tax_usd),
        "total_usd": json_number(quote.total_usd),
        "status": quote.status.value,
        "valid_until": quote.valid_until,
        "doc_url": quote.doc_url,
        "notes": quote.notes,
    }
    if quote.market_notes is not None:
        record["market_notes"] = quote.market_notes
    stamps = {
        key: value
        for key, value in (
            ("sent_at", quote.sent_at),
            ("approved_at", quote.approved_at),
        )
        if value is not None
    }
    record.update(stamps)
    record["execution_mode"] = quote.execution_mode.value
    return record


def booking_record(booking: Booking) -> dict[str, Any]:
    """Booking as Node's BookingRecord JSON: same keys, same order."""
    return {
        "booking_id": booking.booking_id,
        "quote_id": booking.quote_id,
        "client_id": booking.client_id,
        "calendar_event_id": booking.calendar_event_id,
        "start_iso": booking.start_iso,
        "end_iso": booking.end_iso,
        "timezone": booking.timezone,
        "meeting_type": booking.meeting_type,
        "status": booking.status.value,
        "deposit_paid": booking.deposit_paid,
        "notes": booking.notes,
        "created_at": booking.created_at,
        "execution_mode": booking.execution_mode.value,
    }


def service_record(service: RateCardService) -> dict[str, Any]:
    """Service as Node's RateCardService JSON: same keys, same order."""
    return {
        "service_id": service.service_id,
        "service_name": service.service_name,
        "category": service.category,
        "unit": service.unit,
        "base_rate_usd": json_number(service.base_rate_usd),
        "min_units": json_number(service.min_units),
        "tax_rate_pct": json_number(service.tax_rate_pct),
        "default_duration_hrs": json_number(service.default_duration_hrs),
        "active": service.active,
    }


def portal_settings_record(
    settings: PortalSettings, *, security_posture: bool = True
) -> dict[str, Any]:
    """Settings JSON: same keys/order; posture redacted when not live.

    Fix #14: unauthenticated/demo callers get null for the two
    env-derived security fields instead of the server's posture.
    The toggles stay visible so the Settings page can render.
    """
    return {
        "general": {
            "app_name": settings.general.app_name,
            "default_currency": settings.general.default_currency,
            "default_timezone": settings.general.default_timezone,
            "default_quote_validity_days": (
                settings.general.default_quote_validity_days
            ),
            "show_tax_breakdown": settings.general.show_tax_breakdown,
        },
        "quotes": {
            "default_discount_pct": json_number(settings.quotes.default_discount_pct),
            "currency_locale": settings.quotes.currency_locale,
            "auto_flag_expired": settings.quotes.auto_flag_expired,
            "max_positive_market_adj_usd": json_number(
                settings.quotes.max_positive_market_adj_usd
            ),
            "max_negative_market_adj_usd": json_number(
                settings.quotes.max_negative_market_adj_usd
            ),
        },
        "ai": {
            "assistant_enabled": settings.ai.assistant_enabled,
            "persist_session_in_browser": settings.ai.persist_session_in_browser,
            "allow_drawer_shortcut": settings.ai.allow_drawer_shortcut,
        },
        "security": {
            "admin_key_enforced": (
                settings.security.admin_key_enforced if security_posture else None
            ),
            "rate_limit_max_per_min": (
                settings.security.rate_limit_max_per_min if security_posture else None
            ),
            "require_email_confirmation": (
                settings.security.require_email_confirmation
            ),
            "require_booking_confirmation": (
                settings.security.require_booking_confirmation
            ),
            "audit_logging_enabled": settings.security.audit_logging_enabled,
        },
    }
