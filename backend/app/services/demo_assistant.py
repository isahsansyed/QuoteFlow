"""Local deterministic demo assistant — port of server/demoAssistant.ts.

Used exclusively for non-live /agent requests. Never calls n8n,
Gmail, Calendar, or Sheets, and never claims an external action
happened: send/book requests get the simulation reply, drafts are
labelled not sent. Answers come from the caller-supplied demo
snapshot (the browser session workspace) or the seed, exactly as
Node resolves them. Intent regexes accept singular and plural
forms (fix #21); malformed snapshot records are dropped at the
boundary instead of hanging the request as Node did.
"""

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.clock import (
    format_date,
    format_datetime,
    is_expired_at,
    now_ms,
    timestamp_ms,
)
from app.domain.models import (
    booking_record,
    client_record,
    quote_record,
    service_record,
)
from app.repositories.seed import (
    SEED_BOOKINGS,
    SEED_CLIENTS,
    SEED_QUOTES,
    SEED_SERVICES,
)

Record = dict[str, Any]
_DISCLAIMER = (
    "\n\n_Demo mode: answered locally from your current sample "
    "workspace without calling n8n, Gmail, Calendar, or Google Sheets._"
)


def _finite(value: Any) -> float | None:
    """Node toFiniteNumber: JS Number() coercion, finite only."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    elif isinstance(value, list) and len(value) == 1:
        return _finite(value[0])
    else:
        return None
    return number if math.isfinite(number) else None


def _first_number(*values: Any, default: float = 0) -> float:
    """First finite JS-Number value, else the default (Node ?? chains)."""
    for value in values:
        number = _finite(value)
        if number is not None:
            return number
    return default


def _round_money(value: float) -> float:
    """Node Math.round(value * 100) / 100 (half toward +infinity)."""
    return math.floor(value * 100 + 0.5) / 100


def _fmt_usd(amount: Any) -> str:
    """Node fmtUsd: en-US grouping, two fraction digits."""
    number = _finite(amount)
    return f"${(number if number is not None else 0):,.2f}"


def _non_empty(value: Any) -> str | None:
    """Node nonEmpty: trimmed string, 'undefined'/'null' rejected."""
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if not trimmed or trimmed.lower() in ("undefined", "null"):
        return None
    return trimmed


def _s(value: Any) -> str:
    """String field or '' (Node would print undefined; see module note)."""
    return value if isinstance(value, str) else ""


def _num_text(value: float) -> str:
    """JS template interpolation of a number: 2 -> '2', 2.5 -> '2.5'."""
    return str(int(value)) if value == int(value) else repr(value)


def _sanitize(value: Any, fallback: list[Record], limit: int) -> list[Record]:
    """Records only: non-array/empty/all-malformed falls back to seed."""
    if not isinstance(value, list):
        return fallback
    records = [row for row in value if isinstance(row, dict)]
    return records[:limit] if records else fallback


def _snapshot(raw: Any) -> dict[str, list[Record]]:
    """Node safeSnapshot over the seed snapshot."""
    raw = raw if isinstance(raw, dict) else {}
    seed_bookings = [booking_record(b) for b in SEED_BOOKINGS]
    bookings = raw.get("bookings")
    return {
        "services": _sanitize(
            raw.get("services"),
            [service_record(s) for s in SEED_SERVICES],
            60,
        ),
        "clients": _sanitize(
            raw.get("clients"), [client_record(c) for c in SEED_CLIENTS], 100
        ),
        "quotes": _sanitize(
            raw.get("quotes"), [quote_record(q) for q in SEED_QUOTES], 150
        ),
        # Bookings differ in Node: an empty array stays empty.
        "bookings": (
            [b for b in bookings if isinstance(b, dict)][:100]
            if isinstance(bookings, list)
            else seed_bookings
        ),
    }


@dataclass(frozen=True)
class _Client:
    client_id: str
    full_name: str
    company: str
    email: str


@dataclass(frozen=True)
class _Service:
    service_id: str
    service_name: str
    unit: str
    base_rate_usd: float
    tax_rate_pct: float


@dataclass(frozen=True)
class _Money:
    units: float
    subtotal: float
    tax: float
    total: float
    tax_rate_pct: float


@dataclass(frozen=True)
class _Resolved:
    quote: Record
    client: _Client
    service: _Service
    money: _Money


def _resolve_client(
    quote: Record, by_id: dict[str, Record], clients: list[Record]
) -> _Client:
    """Node resolveClientForQuote: id, then email/name, then quote fields."""
    found = by_id.get(_s(quote.get("client_id"))) if quote.get("client_id") else None
    if found is None:
        name = (_non_empty(quote.get("client_name")) or "").lower()
        email = (_non_empty(quote.get("client_email")) or "").lower()
        found = next(
            (
                c
                for c in clients
                if (email and _s(c.get("email")).lower() == email)
                or (name and _s(c.get("full_name")).lower() == name)
            ),
            None,
        )
    if found is not None:
        return _Client(
            _s(found.get("client_id")),
            _non_empty(found.get("full_name"))
            or _non_empty(quote.get("client_name"))
            or "Client",
            _non_empty(found.get("company"))
            or _non_empty(quote.get("client_company"))
            or "",
            _non_empty(found.get("email"))
            or _non_empty(quote.get("client_email"))
            or "client@example",
        )
    return _Client(
        _non_empty(quote.get("client_id")) or "CLI",
        _non_empty(quote.get("client_name"))
        or _non_empty(quote.get("client_id"))
        or "Client",
        _non_empty(quote.get("client_company")) or "",
        _non_empty(quote.get("client_email")) or "client@example",
    )


def _resolve_service(
    quote: Record, by_id: dict[str, Record], services: list[Record]
) -> _Service:
    """Node resolveServiceForQuote: id, then name, then quote fields."""
    found = by_id.get(_s(quote.get("service_id"))) if quote.get("service_id") else None
    if found is None:
        name = (_non_empty(quote.get("service_name")) or "").lower()
        if name:
            found = next(
                (s for s in services if _s(s.get("service_name")).lower() == name),
                None,
            )
    if found is not None:
        return _Service(
            _s(found.get("service_id")),
            _non_empty(found.get("service_name"))
            or _non_empty(quote.get("service_name"))
            or "Service",
            _non_empty(found.get("unit"))
            or _non_empty(quote.get("service_unit"))
            or "unit",
            _first_number(found.get("base_rate_usd"), quote.get("base_rate_usd")),
            _first_number(
                found.get("tax_rate_pct"), quote.get("tax_rate_pct"), default=10
            ),
        )
    return _Service(
        _non_empty(quote.get("service_id")) or "SRV",
        _non_empty(quote.get("service_name"))
        or _non_empty(quote.get("service_id"))
        or "Custom Service",
        _non_empty(quote.get("service_unit")) or "unit",
        _first_number(quote.get("base_rate_usd")),
        _first_number(quote.get("tax_rate_pct"), default=10),
    )


def _resolve_money(quote: Record, service: _Service) -> _Money:
    """Node resolveQuoteMoney: derive whichever amounts are missing."""
    units_raw = _finite(quote.get("units"))
    units = units_raw if units_raw is not None and units_raw > 0 else 1
    tax_raw = _finite(quote.get("tax_rate_pct"))
    tax_rate = tax_raw if tax_raw is not None and tax_raw >= 0 else service.tax_rate_pct
    subtotal = _finite(quote.get("subtotal_usd"))
    tax = _finite(quote.get("tax_usd"))
    total = _finite(quote.get("total_usd"))
    if total is not None and total > 0 and (subtotal is None or subtotal <= 0):
        divisor = 1 + tax_rate / 100
        subtotal = _round_money(total / divisor if divisor > 0 else total)
        tax = _round_money(total - subtotal)
    elif subtotal is not None and subtotal > 0:
        if tax is None:
            tax = _round_money(subtotal * (tax_rate / 100))
        if total is None or total <= 0:
            total = _round_money(subtotal + tax)
    elif service.base_rate_usd > 0:
        discount = _finite(quote.get("discount_pct")) or 0
        adjustment = _finite(quote.get("market_adj_usd")) or 0
        discounted = service.base_rate_usd * units * (1 - discount / 100)
        subtotal = _round_money(max(0, discounted + adjustment))
        tax = _round_money(subtotal * (tax_rate / 100))
        total = _round_money(subtotal + tax)
    return _Money(
        units,
        _round_money(subtotal or 0),
        _round_money(tax or 0),
        _round_money(total or 0),
        tax_rate,
    )


def _most_recent(quotes: list[Record]) -> Record | None:
    """Node findMostRecentQuote: created_at desc, quote_id desc tie-break."""
    if not quotes:
        return None
    return sorted(
        quotes,
        key=lambda q: (timestamp_ms(q.get("created_at")) or 0, _s(q.get("quote_id"))),
        reverse=True,
    )[0]


def _quote_line(entry: _Resolved) -> str:
    """Node formatQuoteLine."""
    quote, client, service, money = (
        entry.quote,
        entry.client,
        entry.service,
        entry.money,
    )
    company = f" ({client.company})" if client.company else ""
    units = f"{_num_text(money.units)} unit{'' if money.units == 1 else 's'}"
    return (
        f"- **{_s(quote.get('quote_id'))}** [{_s(quote.get('status')) or 'Draft'}] "
        f"— {client.full_name}{company} · {service.service_name} ({units}) — "
        f"Subtotal: {_fmt_usd(money.subtotal)}, Tax: {_fmt_usd(money.tax)}, "
        f"**Total: {_fmt_usd(money.total)}**"
    )


class DemoAssistant:
    """Deterministic local answers; clock injectable for parity tests."""

    def __init__(self, clock: Callable[[], int] = now_ms) -> None:
        """Store the now-ms clock (Node Date.now())."""
        self.clock = clock

    def answer(
        self, session_id: str, message: str, raw_snapshot: Any
    ) -> dict[str, Any]:
        """Answer from the snapshot/seed; never claims external actions."""
        start = time.monotonic()
        query = message.strip().lower()
        snap = _snapshot(raw_snapshot)
        services, clients = snap["services"], snap["clients"]
        quotes, bookings = snap["quotes"], snap["bookings"]
        client_by_id = {_s(c.get("client_id")): c for c in clients}
        service_by_id = {_s(s.get("service_id")): s for s in services}
        resolved = []
        for quote in quotes:
            client = _resolve_client(quote, client_by_id, clients)
            service = _resolve_service(quote, service_by_id, services)
            resolved.append(
                _Resolved(quote, client, service, _resolve_money(quote, service))
            )
        approved = [x for x in resolved if x.quote.get("status") == "Approved"]
        sent = [x for x in resolved if x.quote.get("status") == "Sent"]
        draft = [x for x in resolved if x.quote.get("status") == "Draft"]
        approved_revenue = _round_money(sum(x.money.total for x in approved))
        pipeline = _round_money(sum(x.money.total for x in sent + draft))
        now = self.clock()
        upcoming = sorted(
            (
                b
                for b in bookings
                if b.get("status") != "Cancelled"
                and (timestamp_ms(b.get("start_iso")) or -1) >= now
                and timestamp_ms(b.get("start_iso")) is not None
            ),
            key=lambda b: timestamp_ms(b.get("start_iso")) or 0,
        )

        def reply(text: str, floor_ms: int) -> dict[str, Any]:
            elapsed = int((time.monotonic() - start) * 1000)
            return {
                "ok": True,
                "session_id": session_id,
                "mode": "demo",
                "latency_ms": max(floor_ms, elapsed),
                "reply": text + _DISCLAIMER,
            }

        asks_action = bool(
            re.search(
                r"\b(send|email|dispatch|mail|book|schedule|"
                r"create event|delete|sync)\b",
                query,
            )
        ) and not re.search(
            r"\b(draft|write|compose|template|follow[- ]?up|sample)\b", query
        )
        if asks_action and re.search(
            r"\b(send|book|schedule|create event|sync)\b", query
        ):
            matched = next(
                (x for x in resolved if _s(x.quote.get("quote_id")).lower() in query),
                None,
            )
            target = f" for **{_s(matched.quote.get('quote_id'))}**" if matched else ""
            fallback = (
                _s(matched.quote.get("quote_id"))
                if matched
                else _s((_most_recent(quotes) or {}).get("quote_id")) or "a quote"
            )
            return reply(
                "Demo simulation — no real email will be sent, no real "
                "calendar event will be created, and no real record, "
                f"document, or workflow call will be made{target}.\n\n"
                "You can try the full simulated flow right in the UI:\n"
                "- Go to **Quotes Pipeline** or **Quote Builder** and click "
                "**Simulate Send** to inspect the exact formatted proposal "
                "email preview.\n"
                "- Go to **Bookings & Calendar** and click **Schedule "
                "Meeting** to simulate a calendar booking.\n"
                f'- Ask me to **"draft a follow-up email for {fallback}"** '
                "and I will write it for you here.",
                12,
            )

        if re.search(r"\b(drafts?|write|compose|follow[- ]?ups?|templates?)\b", query):
            drafted = self._draft(query, resolved, sent, draft, quotes, bookings)
            if drafted is not None:
                return reply(drafted, 15)

        explicit = next(
            (x for x in resolved if _s(x.quote.get("quote_id")).lower() in query),
            None,
        )
        if explicit is not None:
            return reply(self._quote_detail(explicit, bookings), 10)

        client_hit = next(
            (
                c
                for c in clients
                if _s(c.get("client_id")).lower() in query
                or _s(c.get("full_name")).lower() in query
                or (_s(c.get("company")) and _s(c.get("company")).lower() in query)
            ),
            None,
        )
        if client_hit is not None:
            return reply(self._client_detail(client_hit, resolved, bookings), 10)

        if re.search(
            r"\b(rates?|services?|pricing|prices?|catalog|card|costs?|hours?)\b", query
        ):
            rows = [
                f"- **{_s(s.get('service_id'))}** {_s(s.get('service_name'))} — "
                f"{_fmt_usd(s.get('base_rate_usd'))} / {_s(s.get('unit'))} "
                f"(min {_num_text(_finite(s.get('min_units')) or 0)}, "
                f"tax {_num_text(_finite(s.get('tax_rate_pct')) or 0)}%, "
                f"{'Active' if s.get('active') else 'Inactive'})"
                for s in services
            ]
            return reply(
                f"**Current Demo Rate Card ({len(services)} services)**\n"
                + "\n".join(rows),
                10,
            )

        if re.search(
            r"\b(bookings?|meetings?|calendar|upcoming|calls?|kickoffs?|schedule)\b",
            query,
        ):
            rows = []
            for booking in (upcoming or bookings)[:6]:
                owner = client_by_id.get(_s(booking.get("client_id")))
                label = (
                    (_non_empty(owner.get("full_name")) if owner else None)
                    or _non_empty(booking.get("client_name"))
                    or _non_empty(booking.get("client_id"))
                    or "Client"
                )
                when = format_datetime(
                    booking.get("start_iso"), _s(booking.get("timezone")) or None
                )
                rows.append(
                    f"- **{_s(booking.get('booking_id'))}** "
                    f"{_s(booking.get('meeting_type')) or 'Meeting'} with {label} "
                    f"({_s(booking.get('quote_id'))}) — {when} "
                    f"{_s(booking.get('timezone')) or 'UTC'} · "
                    f"*{_s(booking.get('status')) or 'Confirmed'}*"
                )
            return reply(
                f"**Demo Bookings ({len(upcoming)} upcoming, "
                f"{len(bookings)} total)**\n"
                + ("\n".join(rows) or "No bookings in the current demo session."),
                10,
            )

        if re.search(r"\b(clients?|leads?|customers?|accounts?|contacts?)\b", query):
            rows = []
            for record in clients[:10]:
                count = sum(
                    1
                    for x in resolved
                    if x.client.client_id == _s(record.get("client_id"))
                )
                rows.append(
                    f"- **{_s(record.get('full_name'))}** "
                    f"({_s(record.get('client_id'))}, {_s(record.get('status'))}) — "
                    f"{_s(record.get('company')) or 'Independent'} · {count} quote(s)"
                )
            return reply(
                f"**Demo Clients ({len(clients)} total)**\n" + "\n".join(rows), 10
            )

        if re.search(
            r"\b(quotes?|expire|expired|expiring|overdue|valid|pending)\b", query
        ):
            expired = [
                x
                for x in resolved
                if x.quote.get("status") != "Approved"
                and is_expired_at(x.quote.get("valid_until"), now)
            ]
            awaiting = [
                x for x in resolved if x.quote.get("status") in ("Sent", "Draft")
            ]
            expired_text = (
                ", ".join(
                    f"{_s(x.quote.get('quote_id'))} ({x.client.full_name}, "
                    f"{format_date(x.quote.get('valid_until'))} · Expired, "
                    f"{_fmt_usd(x.money.total)})"
                    for x in expired
                )
                or "None"
            )
            awaiting_text = (
                ", ".join(
                    f"{_s(x.quote.get('quote_id'))} [{_s(x.quote.get('status'))}] "
                    f"{x.client.full_name} — {x.service.service_name} "
                    f"({_fmt_usd(x.money.total)})"
                    for x in awaiting[:8]
                )
                or "None"
            )
            return reply(
                "**Open & Expired Quotes**\n"
                f"- **Expired ({len(expired)}):** {expired_text}\n"
                f"- **Draft / Sent awaiting approval ({len(awaiting)}):** "
                f"{awaiting_text}",
                10,
            )

        return reply(
            self._summary(
                services,
                clients,
                resolved,
                approved,
                sent,
                draft,
                approved_revenue,
                pipeline,
                upcoming,
                quotes,
            ),
            10,
        )

    def _draft(
        self,
        query: str,
        resolved: list[_Resolved],
        sent: list[_Resolved],
        draft: list[_Resolved],
        quotes: list[Record],
        bookings: list[Record],
    ) -> str | None:
        """Node draft follow-up branch; None falls through to lookups."""
        explicit = next(
            (x for x in resolved if _s(x.quote.get("quote_id")).lower() in query),
            None,
        )
        by_client = None
        if explicit is None:
            by_client = next(
                (
                    x
                    for x in resolved
                    if (x.client.full_name and x.client.full_name.lower() in query)
                    or (x.client.company and x.client.company.lower() in query)
                ),
                None,
            )
        newest = _most_recent(quotes)
        newest_entry = (
            next(
                (
                    x
                    for x in resolved
                    if x.quote.get("quote_id") == newest.get("quote_id")
                ),
                None,
            )
            if newest
            else None
        )
        asks_latest = bool(
            re.search(
                r"\b(latest|newest|recent|just created|new quote|last quote)\b",
                query,
            )
        )
        target = (
            explicit
            or by_client
            or (newest_entry if asks_latest else None)
            or newest_entry
            or (sent[0] if sent else None)
            or (draft[0] if draft else None)
            or (resolved[0] if resolved else None)
        )
        if target is None:
            return None
        quote, client, service, money = (
            target.quote,
            target.client,
            target.service,
            target.money,
        )
        first_name = (client.full_name.split() or ["Client"])[0]
        booking = next(
            (
                b
                for b in bookings
                if b.get("quote_id") == quote.get("quote_id")
                and b.get("status") != "Cancelled"
            ),
            None,
        )
        if booking and booking.get("start_iso"):
            when = format_datetime(
                booking.get("start_iso"), _s(booking.get("timezone")) or None
            )
            booking_line = (
                f"\n\nAs a reminder, we also have "
                f"**{_s(booking.get('meeting_type')) or 'a kickoff call'}** "
                f"penciled in for {when} "
                f"({_s(booking.get('timezone')) or 'UTC'})."
            )
        else:
            booking_line = (
                "\n\nWould you like to schedule a quick 20-minute "
                "walkthrough call this week?"
            )
        units = f"{_num_text(money.units)} unit{'' if money.units == 1 else 's'}"
        return (
            f"Here is a drafted follow-up email for "
            f"**{_s(quote.get('quote_id'))}** (not sent):\n\n"
            f"**To:** {client.full_name} <{client.email}>\n"
            f"**Subject:** Following up on Quote Proposal "
            f"{_s(quote.get('quote_id'))} - {service.service_name}\n\n"
            f"---\n\nDear {first_name},\n\n"
            f"I wanted to follow up on proposal **{_s(quote.get('quote_id'))}** "
            f"for **{service.service_name}** ({units}):\n"
            f"- **Subtotal:** {_fmt_usd(money.subtotal)}\n"
            f"- **Tax ({_num_text(money.tax_rate_pct)}%):** {_fmt_usd(money.tax)}\n"
            f"- **Total:** **{_fmt_usd(money.total)} USD**\n"
            f"- **Valid Until:** {format_date(quote.get('valid_until'))}"
            f"{booking_line}\n\n"
            "Please let me know if you have any questions or would like "
            "to adjust scope.\n\nBest regards,\nQuoteFlow Team"
        )

    def _quote_detail(self, entry: _Resolved, bookings: list[Record]) -> str:
        """Node specific-quote lookup reply."""
        quote, client, service, money = (
            entry.quote,
            entry.client,
            entry.service,
            entry.money,
        )
        booking = next(
            (b for b in bookings if b.get("quote_id") == quote.get("quote_id")),
            None,
        )
        company = f" ({client.company})" if client.company else f" ({client.email})"
        text = (
            f"**Quote {_s(quote.get('quote_id'))}** "
            f"({_s(quote.get('status')) or 'Draft'})\n"
            f"- **Client:** {client.full_name}{company}\n"
            f"- **Service:** {service.service_name} × {_num_text(money.units)}\n"
            f"- **Subtotal:** {_fmt_usd(money.subtotal)} | "
            f"**Tax ({_num_text(money.tax_rate_pct)}%):** {_fmt_usd(money.tax)} | "
            f"**Total:** **{_fmt_usd(money.total)}**\n"
            f"- **Valid Until:** {format_date(quote.get('valid_until'))}\n"
        )
        if booking:
            text += (
                f"- **Linked Booking:** "
                f"{_s(booking.get('meeting_type')) or 'Meeting'} "
                f"({_s(booking.get('status')) or 'Confirmed'}, "
                f"{_s(booking.get('timezone')) or 'UTC'})\n"
            )
        if _non_empty(quote.get("notes")):
            text += f"- **Notes:** {_s(quote.get('notes'))}\n"
        return text

    def _client_detail(
        self, client: Record, resolved: list[_Resolved], bookings: list[Record]
    ) -> str:
        """Node specific-client lookup reply."""
        own = [
            x
            for x in resolved
            if x.client.client_id == _s(client.get("client_id"))
            or x.client.email.lower() == _s(client.get("email")).lower()
        ]
        own_bookings = [
            b for b in bookings if b.get("client_id") == client.get("client_id")
        ]
        total = _round_money(sum(x.money.total for x in own))
        quotes_text = (
            ", ".join(
                f"{_s(x.quote.get('quote_id'))} ({x.service.service_name}, "
                f"{_s(x.quote.get('status'))}, {_fmt_usd(x.money.total)})"
                for x in own
            )
            or "None yet"
        )
        bookings_text = (
            ", ".join(
                f"{_s(b.get('meeting_type')) or 'Meeting'} "
                f"({_s(b.get('status')) or 'Confirmed'})"
                for b in own_bookings
            )
            or "None yet"
        )
        return (
            f"**{_s(client.get('full_name'))}** "
            f"({_s(client.get('client_id'))} — {_s(client.get('status'))})\n"
            f"- **Company:** {_s(client.get('company')) or '—'}\n"
            f"- **Email:** {_s(client.get('email'))}\n"
            f"- **Timezone:** {_s(client.get('timezone'))} | "
            f"**Currency:** {_s(client.get('preferred_currency'))}\n"
            f"- **Quotes ({len(own)}):** {quotes_text} — total {_fmt_usd(total)}\n"
            f"- **Bookings ({len(own_bookings)}):** {bookings_text}"
        )

    def _summary(
        self,
        services: list[Record],
        clients: list[Record],
        resolved: list[_Resolved],
        approved: list[_Resolved],
        sent: list[_Resolved],
        draft: list[_Resolved],
        approved_revenue: float,
        pipeline: float,
        upcoming: list[Record],
        quotes: list[Record],
    ) -> str:
        """Node revenue/KPI summary, also the default fallback."""
        active = sum(1 for s in services if s.get("active"))
        top = max(resolved, key=lambda x: x.money.total, default=None)
        open_quotes = sorted(
            draft + sent,
            key=lambda x: (
                timestamp_ms(x.quote.get("created_at")) or 0,
                _s(x.quote.get("quote_id")),
            ),
            reverse=True,
        )
        latest_id = (
            _s(open_quotes[0].quote.get("quote_id"))
            if open_quotes
            else _s((_most_recent(quotes) or {}).get("quote_id")) or "QT-2026-004"
        )
        text = (
            "**Current Demo Workspace Summary**\n"
            f"- **Approved Revenue:** **{_fmt_usd(approved_revenue)}** across "
            f"{len(approved)} approved quote(s)\n"
            f"- **Open Pipeline (Draft + Sent):** **{_fmt_usd(pipeline)}** "
            f"({len(draft)} Draft, {len(sent)} Sent)\n"
            f"- **Active Services:** {active} of {len(services)}\n"
            f"- **Clients:** {len(clients)} "
            f"({sum(1 for c in clients if c.get('status') == 'Active')} Active, "
            f"{sum(1 for c in clients if c.get('status') == 'Lead')} Lead)\n"
            f"- **Upcoming Bookings:** {len(upcoming)}\n"
        )
        if top is not None:
            text += (
                f"- **Largest Quote:** {_s(top.quote.get('quote_id'))} "
                f"({_fmt_usd(top.money.total)}) for {top.client.full_name} — "
                f"{top.service.service_name}\n"
            )
        if open_quotes:
            lines = "\n".join(_quote_line(x) for x in open_quotes[:6])
            text += f"\n**Open Pipeline Quotes ({len(open_quotes)}):**\n{lines}\n"
        text += (
            '\nTry asking: *"List the rate card"*, *"Which quotes are '
            'expired?"*, *"Show upcoming bookings"*, or *"Draft a '
            f'follow-up email for {latest_id}"*.'
        )
        return text
