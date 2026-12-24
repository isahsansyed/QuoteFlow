"""Unit: settings partial merge, env overlay, rate-limit parsing."""

from decimal import Decimal

import pytest

from app.core.config import Settings
from app.core.exceptions import ValidationFailed
from app.domain.models import OwnerId, PortalSettings, portal_settings_record
from app.schemas.settings import parse_settings_patch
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


def test_empty_update_neither_persists_nor_audits() -> None:
    """Fix #15: no-op update returns current, writes nothing."""
    repo = _FakeRepo()
    updated = SettingsService(repo).update_settings(OWNER, {}, False, 120)
    assert repo.updates == 0
    assert updated.general.app_name == "QuoteFlow"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, "No settings fields provided"),
        ({"general": {}}, "No settings fields provided"),
        ({"bogus": 1}, "Unknown settings field: bogus"),
        (
            {"security": {"admin_key_enforced": False}},
            "Unknown settings field: security.admin_key_enforced",
        ),
        (
            {"general": {"app_name": "X", "bogus": 1}},
            "Unknown settings field: general.bogus",
        ),
    ],
)
def test_patch_rejects_empty_and_unknown_fields(
    body: dict[str, object], message: str
) -> None:
    """Fix #15: silent no-op success is now a field-named 400."""
    with pytest.raises(ValidationFailed) as err:
        parse_settings_patch(body)
    assert err.value.status_code == 400
    assert message in err.value.message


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
        ("12.5", 120),
        ("-5", 120),
        ("Infinity", 120),
        ("NaN", 120),
        ("0x10", 16),
    ],
)
def test_rate_limit_env_parsing_matches_node(
    raw: str | None, expected: int
) -> None:
    """Fix #14: only a positive integer survives; else 120."""
    settings = Settings(RATE_LIMIT_MAX_REQUESTS=raw)
    assert settings.rate_limit_max_per_min == expected


def test_security_posture_redacted_for_non_live_callers() -> None:
    """Fix #14: posture fields null unless the request is live."""
    current = SettingsService(_FakeRepo()).get_settings(OWNER, True, 450)
    public = portal_settings_record(current, security_posture=False)
    assert public["security"]["admin_key_enforced"] is None
    assert public["security"]["rate_limit_max_per_min"] is None
    # Toggles stay visible so the Settings page can render.
    assert public["security"]["audit_logging_enabled"] is True
    live = portal_settings_record(current)
    assert live["security"]["admin_key_enforced"] is True
    assert live["security"]["rate_limit_max_per_min"] == 450
