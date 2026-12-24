"""Pydantic boundary models for the services (rate card) routes.

Services are read-only in Node (no POST/PATCH/DELETE), so the only
input is the list query. Normalisation mirrors server.ts exactly:
search/category/status trimmed + lowercased (post-parity fix #2:
Node's ``category !== 'all'`` check was case-sensitive, so ``ALL``
filtered to nothing; now ``ALL`` means all, like ``all``), status trimmed +
lowercased with default ``all``.
"""

from pydantic import BaseModel, field_validator


class ServiceListQuery(BaseModel):
    """GET /services query params, normalised as Node normalises them."""

    search: str = ""
    category: str = ""
    status: str = "all"

    @field_validator("search", "category", "status", mode="before")
    @classmethod
    def _trim_lower(cls, value: object) -> str:
        """Node: String(req.query.x || '').trim().toLowerCase()."""
        return str(value or "").strip().lower()
