"""Pydantic boundary models for the services (rate card) routes.

Services are read-only in Node (no POST/PATCH/DELETE), so the only
input is the list query. Normalisation mirrors server.ts exactly:
search trimmed + lowercased, category trimmed only (case preserved —
Node's ``category !== 'all'`` check is case-sensitive, so ``ALL``
filters to nothing; replicated for parity), status trimmed +
lowercased with default ``all``.
"""

from pydantic import BaseModel, field_validator


class ServiceListQuery(BaseModel):
    """GET /services query params, normalised as Node normalises them."""

    search: str = ""
    category: str = ""
    status: str = "all"

    @field_validator("search", "status", mode="before")
    @classmethod
    def _trim_lower(cls, value: object) -> str:
        """Node: String(req.query.x || '').trim().toLowerCase()."""
        return str(value or "").strip().lower()

    @field_validator("category", mode="before")
    @classmethod
    def _trim(cls, value: object) -> str:
        """Node: String(req.query.category || '').trim() — no lowering."""
        return str(value or "").strip()
