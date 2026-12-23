"""Pricing parity tests.

Expected values cross-checked against Node's calculateDeterministicQuote
(server/calculator.ts) run directly, plus the demo seed quote for SRV-02.
"""

from decimal import Decimal

import pytest

from app.core.exceptions import ValidationFailed
from app.services.pricing import PricingInput, calculate_quote

D = Decimal


def _input(**overrides: Decimal) -> PricingInput:
    """SRV-02 seed service: $1,200/project, min 1 unit, 10% tax."""
    values: dict[str, Decimal] = {
        "base_rate_usd": D(1200),
        "units": D(2),
        "min_units": D(1),
        "discount_pct": D(0),
        "market_adj_usd": D(0),
        "tax_rate_pct": D(10),
    }
    values.update(overrides)
    return PricingInput(**values)


def test_seed_example_two_units_ten_percent_discount() -> None:
    """1200x2=2400 gross, 10% off = 2160, +10% tax = 2376 (Node-verified)."""
    result = calculate_quote(_input(discount_pct=D(10)))
    assert result.base_amount_usd == D("2400.00")
    assert result.gross_usd == D("2400.00")
    assert result.discount_amt_usd == D("240.00")
    assert result.subtotal_usd == D("2160.00")
    assert result.tax_usd == D("216.00")
    assert result.total_usd == D("2376.00")


def test_seed_quote_with_market_adjustment() -> None:
    """Demo seed SRV-02 quote: +150 adj, 5% discount, total 2664.75."""
    result = calculate_quote(_input(discount_pct=D(5), market_adj_usd=D(150)))
    assert result.gross_usd == D("2550.00")
    assert result.subtotal_usd == D("2422.50")
    assert result.tax_usd == D("242.25")
    assert result.total_usd == D("2664.75")


def test_rounding_matches_node() -> None:
    """Fractional cents round half-up per field; intermediates stay exact."""
    result = calculate_quote(
        _input(
            base_rate_usd=D("333.335"),
            units=D(3),
            discount_pct=D("7.5"),
            market_adj_usd=D("-99.99"),
            tax_rate_pct=D("8.25"),
        )
    )
    assert result.base_amount_usd == D("1000.01")
    assert result.gross_usd == D("900.02")
    assert result.discount_amt_usd == D("67.50")
    assert result.subtotal_usd == D("832.51")
    assert result.tax_usd == D("68.68")
    assert result.total_usd == D("901.20")


def test_adjustment_at_caps_is_allowed() -> None:
    """Exactly +10000 / -5000 (default caps) pass, as in Node."""
    high = calculate_quote(
        _input(
            base_rate_usd=D("99.9999"),
            units=D("1.5"),
            tax_rate_pct=D(0),
            market_adj_usd=D(10000),
        )
    )
    assert high.total_usd == D("10150.00")
    low = calculate_quote(
        _input(
            base_rate_usd=D(5000),
            units=D(1),
            discount_pct=D(100),
            market_adj_usd=D(-5000),
        )
    )
    assert low.total_usd == D("0.00")


def test_custom_caps_from_settings_are_enforced() -> None:
    """Tighter settings caps reject adjustments the defaults would allow."""
    with pytest.raises(ValidationFailed, match="business limits"):
        calculate_quote(_input(market_adj_usd=D(500), max_positive_adj_usd=D(100)))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"base_rate_usd": D(-1)}, "Base rate"),
        ({"units": D(0)}, "at least the service minimum"),
        ({"units": D("0.5")}, "at least the service minimum"),
        ({"discount_pct": D("100.01")}, "Discount percentage"),
        ({"discount_pct": D(-1)}, "Discount percentage"),
        ({"market_adj_usd": D("10000.01")}, "business limits"),
        ({"market_adj_usd": D("-5000.01")}, "business limits"),
        ({"tax_rate_pct": D(101)}, "Tax rate"),
        ({"market_adj_usd": D(-5000)}, "Gross amount cannot be negative"),
    ],
)
def test_guardrail_violations_raise(
    overrides: dict[str, Decimal], message: str
) -> None:
    """Every Node guardrail raises ValidationFailed with Node's message."""
    with pytest.raises(ValidationFailed, match=message):
        calculate_quote(_input(**overrides))
