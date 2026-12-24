"""Pydantic boundary models for the services (rate card) routes.

Services are read-only in Node (no POST/PATCH/DELETE), so the only
input is the list query. Normalisation mirrors server.ts exactly:
search/category/status trimmed + lowercased (post-parity fix #2:
Node's ``category !== 'all'`` check was case-sensitive, so ``ALL``
filtered to nothing; now ``ALL`` means all, like ``all``), status trimmed +
lowercased with default ``all``.
"""

from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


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


class ServiceCreate(BaseModel):
    """Rate-card create (slice 4); id is server-assigned SRV-xx."""

    service_name: str = Field(min_length=1, max_length=255)
    category: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=60)
    base_rate_usd: Decimal = Field(ge=0)
    min_units: Decimal = Field(default=Decimal(1), gt=0)
    tax_rate_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    default_duration_hrs: Decimal = Field(default=Decimal(1), ge=0)
    active: bool = True


class ServicePatch(BaseModel):
    """Partial rate-card edit; only sent fields change."""

    service_name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    unit: str | None = Field(default=None, min_length=1, max_length=60)
    base_rate_usd: Decimal | None = Field(default=None, ge=0)
    min_units: Decimal | None = Field(default=None, gt=0)
    tax_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)
    default_duration_hrs: Decimal | None = Field(default=None, ge=0)
    active: bool | None = None
