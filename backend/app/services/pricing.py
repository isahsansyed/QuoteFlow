"""Deterministic quote pricing — pure functions, Decimal money.

Port of server/calculator.ts (calculateDeterministicQuote). The AI never
touches these numbers; the rate card and guardrail caps own them. Same
inputs must give the same outputs as Node, so the formula, validation
order, and error messages mirror the TypeScript exactly:

    gross        = (base_rate_usd * units) + market_adj_usd
    discount_amt = gross * (discount_pct / 100)
    subtotal     = gross - discount_amt
    tax          = subtotal * (tax_rate_pct / 100)
    total        = subtotal + tax

Intermediates stay exact; only the returned fields are rounded to 2dp
(ROUND_HALF_UP), exactly as Node's roundCurrency does per field.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.constants import (
    DEFAULT_MAX_NEGATIVE_ADJ_USD,
    DEFAULT_MAX_POSITIVE_ADJ_USD,
)
from app.core.exceptions import ValidationFailed

_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
# Node scales the base rate to 4dp before multiplying by units
# (Math.round(base_rate_usd * 10000) / 10000) to avoid float drift.
_BASE_RATE_SCALE = Decimal("0.0001")


@dataclass(frozen=True)
class PricingInput:
    """Everything the calculator needs; caps come from settings."""

    base_rate_usd: Decimal
    units: Decimal
    min_units: Decimal
    discount_pct: Decimal
    market_adj_usd: Decimal
    tax_rate_pct: Decimal
    max_positive_adj_usd: Decimal = DEFAULT_MAX_POSITIVE_ADJ_USD
    max_negative_adj_usd: Decimal = DEFAULT_MAX_NEGATIVE_ADJ_USD


@dataclass(frozen=True)
class PricingResult:
    """Field names mirror Node's CalculationResult exactly (parity)."""

    base_rate_usd: Decimal
    units: Decimal
    base_amount_usd: Decimal
    market_adj_usd: Decimal
    gross_usd: Decimal
    discount_pct: Decimal
    discount_amt_usd: Decimal
    subtotal_usd: Decimal
    tax_rate_pct: Decimal
    tax_usd: Decimal
    total_usd: Decimal


def _round_currency(value: Decimal) -> Decimal:
    """Round to 2dp half-up, matching Node's roundCurrency."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _validate(inp: PricingInput) -> None:
    """Guardrails in Node's order, with Node's messages."""
    if not inp.base_rate_usd.is_finite() or inp.base_rate_usd < 0:
        raise ValidationFailed("Base rate must be a non-negative finite number.")
    if not inp.units.is_finite() or inp.units < inp.min_units:
        raise ValidationFailed(
            f"Units must be at least the service minimum of {inp.min_units}."
        )
    if not inp.discount_pct.is_finite() or not 0 <= inp.discount_pct <= _HUNDRED:
        raise ValidationFailed("Discount percentage must be between 0 and 100.")
    if not inp.market_adj_usd.is_finite():
        raise ValidationFailed("Market adjustment must be a finite number.")
    if not inp.max_negative_adj_usd <= inp.market_adj_usd <= inp.max_positive_adj_usd:
        raise ValidationFailed(
            "Market adjustment must be within configured business limits "
            f"({inp.max_negative_adj_usd} to +{inp.max_positive_adj_usd} USD)."
        )
    if not inp.tax_rate_pct.is_finite() or not 0 <= inp.tax_rate_pct <= _HUNDRED:
        raise ValidationFailed("Tax rate must be between 0 and 100.")


def calculate_quote(inp: PricingInput) -> PricingResult:
    """Calculate a quote deterministically; raise ValidationFailed if invalid."""
    _validate(inp)

    base_rate = inp.base_rate_usd.quantize(_BASE_RATE_SCALE, rounding=ROUND_HALF_UP)
    base_amount = base_rate * inp.units
    gross = base_amount + inp.market_adj_usd
    if gross < 0:
        raise ValidationFailed(
            "Gross amount cannot be negative. Reduce negative market adjustment."
        )
    discount_amt = gross * inp.discount_pct / _HUNDRED
    subtotal = gross - discount_amt
    if subtotal < 0:
        raise ValidationFailed("Subtotal cannot be negative.")
    tax = subtotal * inp.tax_rate_pct / _HUNDRED
    total = subtotal + tax
    if total < 0:
        raise ValidationFailed("Total quote amount cannot be negative.")

    return PricingResult(
        base_rate_usd=_round_currency(inp.base_rate_usd),
        units=inp.units,
        base_amount_usd=_round_currency(base_amount),
        market_adj_usd=_round_currency(inp.market_adj_usd),
        gross_usd=_round_currency(gross),
        discount_pct=_round_currency(inp.discount_pct),
        discount_amt_usd=_round_currency(discount_amt),
        subtotal_usd=_round_currency(subtotal),
        tax_rate_pct=_round_currency(inp.tax_rate_pct),
        tax_usd=_round_currency(tax),
        total_usd=_round_currency(total),
    )
