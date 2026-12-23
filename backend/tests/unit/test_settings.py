"""Unit: settings partial merge, env overlay, rate-limit parsing."""

from decimal import Decimal

import pytest

from app.core.config import Settings
from app.domain.models import OwnerId, PortalSettings, portal_settings_record
from app.services.settings import SettingsService

OWNER = OwnerId("owner-1")


class _FakeRepo:
    """In-memory SettingsRepository recording what was persisted."""

    def __init__(self) -> None:
        self.stored = PortalSettings()
        self.updates = 0

    def get(self, owner_id: OwnerId) -> PortalSettings:
        return self.stored

    def update(self, owner_id: OwnerId, settings: PortalSettings) -> PortalSettings:
        self.stored = settings
        self.updates += 1
        return settings


def test_partial_merge_changes_only_sent_fields() -> None:
    """Omitted groups/fields keep current values — no defaults reset."""
    repo = _FakeRepo()
    service = SettingsService(repo)
    service.update_settings(OWNER, {"general": {"app_name": "Acme"}}, True, 450)
    updated = service.update_settings(
        OWNER, {"quotes": {"default_discount_pct": Decimal("2.5")}}, True, 450
    )
    assert updated.general.app_name == "Acme"
    assert updated.general.default_currency == "USD"
    assert updated.quotes.default_discount_pct == Decimal("2.5")
    assert updated.quotes.max_positive_market_adj_usd == Decimal(10000)
    assert updated.ai.assistant_enabled is True


def test_empty_update_persists_and_returns_current() -> None:
    """Node PATCH {} succeeds, persists, and returns settings."""
    repo = _FakeRepo()
    updated = SettingsService(repo).update_settings(OWNER, {}, False, 120)
    assert repo.updates == 1
    assert updated.general.app_name == "QuoteFlow"


def test_env_overlay_wins_over_stored_security_values() -> None:
    """admin_key_enforced/rate limit come from env, never storage."""
    repo = _FakeRepo()
    service = SettingsService(repo)
    got = service.get_settings(OWNER, True, 450)
    assert got.security.admin_key_enforced is True
    assert got.security.rate_limit_max_per_min == 450
    updated = service.update_settings(
        OWNER, {"security": {"audit_logging_enabled": False}}, True, 450
    )
    assert updated.security.audit_logging_enabled is False
    assert updated.security.admin_key_enforced is True
    assert repo.stored.security.rate_limit_max_per_min == 450


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 120),
        ("", 120),
        ("  ", 120),
        ("0", 120),
        ("not-a-number", 120),
        ("450", 450),
        (" 45 ", 45),
        ("12.5", 12.5),
        ("-5", -5),
        ("0x10", 16),
    ],
)
def test_rate_limit_env_parsing_matches_node(
    raw: str | None, expected: int | float
) -> None:
    """Number(RATE_LIMIT_MAX_REQUESTS) || 120, replicated."""
    settings = Settings(RATE_LIMIT_MAX_REQUESTS=raw)
    assert settings.rate_limit_max_per_min == expected


def test_non_finite_rate_serialises_as_null_like_node() -> None:
    """JSON.stringify(Infinity) is null in Node's settings answer."""
    settings = Settings(RATE_LIMIT_MAX_REQUESTS="Infinity")
    assert settings.rate_limit_max_per_min == float("inf")
    current = SettingsService(_FakeRepo()).get_settings(
        OWNER, True, settings.rate_limit_max_per_min
    )
    record = portal_settings_record(current)
    assert record["security"]["rate_limit_max_per_min"] is None
