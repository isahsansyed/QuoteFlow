"""Monotonic, collision-checked ID generation — port of src/utils/ids.ts.

High-water marks remember the largest number ever issued per aggregate
(per year for quotes/bookings), so deleting a record never frees its
id for reuse. Legacy prefixes (CLT-/QTE-/BKG-) keep their format and
numbering base, exactly as Node does.
"""

import re
from dataclasses import dataclass, field
from datetime import date

_PATTERNS = {
    "services": re.compile(r"^SRV-(\d+)$", re.I),
    "clients": re.compile(r"^CLI-(\d+)$", re.I),
    "quotes": re.compile(r"^QT-(\d{4})-(\d+)$", re.I),
    "bookings": re.compile(r"^BK-(\d{4})-(\d+)$", re.I),
}
_LEGACY = {
    "clients": (re.compile(r"^CLT-(\d+)$", re.I), "CLT-{}", 100),
    "quotes": (re.compile(r"^QTE-(\d+)$", re.I), "QTE-{}", 500),
    "bookings": (re.compile(r"^BKG-(\d+)$", re.I), "BKG-{}", 900),
}
_FORMATS = {
    "services": "SRV-{:02d}",
    "clients": "CLI-{:03d}",
    "quotes": "QT-{year}-{:03d}",
    "bookings": "BK-{year}-{:03d}",
}
_YEARLY = frozenset({"quotes", "bookings"})


@dataclass
class IdHighWaterMarks:
    """Largest id number issued so far, per aggregate (and year)."""

    services: int = 0
    clients: int = 0
    quotes: int = 0
    bookings: int = 0
    quotes_by_year: dict[str, int] = field(default_factory=dict)
    bookings_by_year: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        """Node-shaped dict for store.json (camelCase year maps)."""
        return {
            "services": self.services,
            "clients": self.clients,
            "quotes": self.quotes,
            "bookings": self.bookings,
            "quotesByYear": dict(self.quotes_by_year),
            "bookingsByYear": dict(self.bookings_by_year),
        }

    @classmethod
    def from_dict(cls, raw: object) -> "IdHighWaterMarks":
        """Tolerant load, mirroring Node's normalizeHighWaterMarks."""
        marks = cls()
        if not isinstance(raw, dict):
            return marks

        def safe(value: object) -> int:
            return int(value) if isinstance(value, int) and value >= 0 else 0

        marks.services = safe(raw.get("services"))
        marks.clients = safe(raw.get("clients"))
        marks.quotes = safe(raw.get("quotes"))
        marks.bookings = safe(raw.get("bookings"))
        for attr, key in (
            ("quotes_by_year", "quotesByYear"),
            ("bookings_by_year", "bookingsByYear"),
        ):
            years = raw.get(key)
            if isinstance(years, dict):
                setattr(
                    marks,
                    attr,
                    {
                        str(y): safe(n)
                        for y, n in years.items()
                        if re.fullmatch(r"\d{4}", str(y))
                    },
                )
        return marks


def sync_marks(marks: IdHighWaterMarks, aggregate: str, ids: list[str]) -> None:
    """Raise marks to cover every existing id (Node syncHighWaterMarks)."""
    pattern = _PATTERNS[aggregate]
    legacy = _LEGACY.get(aggregate)
    for raw in ids:
        text = raw.strip()
        match = pattern.match(text)
        if match:
            if aggregate in _YEARLY:
                year, number = match.group(1), int(match.group(2))
                by_year = getattr(marks, f"{aggregate}_by_year")
                by_year[year] = max(by_year.get(year, 0), number)
            else:
                number = int(match.group(1))
            setattr(marks, aggregate, max(getattr(marks, aggregate), number))
        elif legacy and (legacy_match := legacy[0].match(text)):
            number = int(legacy_match.group(1))
            setattr(marks, aggregate, max(getattr(marks, aggregate), number))


def next_id(
    marks: IdHighWaterMarks,
    aggregate: str,
    existing_ids: list[str],
    year: int | None = None,
) -> str:
    """Issue the next collision-free id and advance the high-water mark."""
    sync_marks(marks, aggregate, existing_ids)
    existing = {i.strip().lower() for i in existing_ids}
    legacy = _LEGACY.get(aggregate)
    if legacy and any(legacy[0].match(i.strip()) for i in existing_ids):
        fmt, base = legacy[1], max(getattr(marks, aggregate), legacy[2])
        number = base + 1
        while fmt.format(number).lower() in existing:
            number += 1
        setattr(marks, aggregate, max(getattr(marks, aggregate), number))
        return fmt.format(number)

    year = year or date.today().year
    if aggregate in _YEARLY:
        by_year = getattr(marks, f"{aggregate}_by_year")
        number = by_year.get(str(year), 0) + 1
    else:
        number = getattr(marks, aggregate) + 1
    fmt = _FORMATS[aggregate]
    candidate = fmt.format(number, year=year)
    while candidate.lower() in existing:
        number += 1
        candidate = fmt.format(number, year=year)
    if aggregate in _YEARLY:
        by_year[str(year)] = max(by_year.get(str(year), 0), number)
    setattr(marks, aggregate, max(getattr(marks, aggregate), number))
    return candidate
