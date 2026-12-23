"""Settings business logic over the SettingsRepository protocol.

Mirrors Node's settings routes: a grouped partial merge (only sent
groups/fields change; no defaults reset), with the two env-derived
security values overlaid on every answer — admin_key_enforced is
computed from the environment per request, and rate_limit_max_per_min
comes from RATE_LIMIT_MAX_REQUESTS at startup. Neither is patchable
or read back from storage, exactly as Node's loadStore ignores them.
Node records an audit entry on every PATCH, even a no-op one and
even with audit_logging_enabled off; replicated.
"""

from dataclasses import replace
from typing import Any

from app.core.constants import DataMode
from app.domain.models import OwnerId, PortalSettings
from app.repositories.base import SettingsRepository
from app.services.audit import AuditLog, AuditStatus

_GROUPS = ("general", "quotes", "ai", "security")


class SettingsService:
    """Settings slice: get with env overlay, grouped partial update."""

    def __init__(
        self, settings: SettingsRepository, audit: AuditLog | None = None
    ) -> None:
        """Depend on the protocol only; file today, Postgres later."""
        self._settings = settings
        self._audit = audit or AuditLog()

    @staticmethod
    def _overlay(
        settings: PortalSettings,
        admin_key_enforced: bool,
        rate_limit_max_per_min: int | float,
    ) -> PortalSettings:
        """Env-derived security values win over stored ones (Node)."""
        return replace(
            settings,
            security=replace(
                settings.security,
                admin_key_enforced=admin_key_enforced,
                rate_limit_max_per_min=rate_limit_max_per_min,
            ),
        )

    def get_settings(
        self,
        owner_id: OwnerId,
        admin_key_enforced: bool,
        rate_limit_max_per_min: int | float,
    ) -> PortalSettings:
        """Owner's settings (seed for demo) with the env overlay."""
        return self._overlay(
            self._settings.get(owner_id), admin_key_enforced, rate_limit_max_per_min
        )

    def update_settings(
        self,
        owner_id: OwnerId,
        changes: dict[str, dict[str, Any]],
        admin_key_enforced: bool,
        rate_limit_max_per_min: int | float,
        data_mode: DataMode = DataMode.DEMO,
    ) -> PortalSettings:
        """Merge only sent groups/fields, persist, return overlaid.

        An empty change set still persists and returns current
        settings, as Node's PATCH does.
        """
        current = self._settings.get(owner_id)
        merged = current
        for group in _GROUPS:
            if group in changes:
                merged = replace(
                    merged,
                    **{group: replace(getattr(current, group), **changes[group])},
                )
        merged = self._overlay(merged, admin_key_enforced, rate_limit_max_per_min)
        updated = self._settings.update(owner_id, merged)
        self._audit.record(
            "update_settings",
            "settings",
            "portal_config",
            AuditStatus.SUCCESS,
            data_mode,
            "Updated QuoteFlow portal settings",
        )
        return updated
