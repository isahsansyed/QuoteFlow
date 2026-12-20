export interface CalculationInput {
  base_rate_usd: number;
  units: number;
  min_units: number;
  discount_pct: number;
  market_adj_usd: number;
  tax_rate_pct: number;
  max_positive_adj_usd?: number;
  max_negative_adj_usd?: number;
}

export interface CalculationResult {
  base_rate_usd: number;
  units: number;
  base_amount_usd: number;
  market_adj_usd: number;
  gross_usd: number;
  discount_pct: number;
  discount_amt_usd: number;
  subtotal_usd: number;
  tax_rate_pct: number;
  tax_usd: number;
  total_usd: number;
}

/**
 * Round to 2 decimal places using exact half-up scaling to avoid IEEE-754 drift.
 */
export function roundCurrency(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

/**
 * Deterministic financial quote calculation matching QuoteFlow's exact specification:
 *   gross        = (base_rate_usd * units) + market_adj_usd
 *   discount_amt = gross * (discount_pct / 100)
 *   subtotal_usd = gross - discount_amt
 *   tax_usd      = subtotal_usd * (tax_rate_pct / 100)
 *   total_usd    = subtotal_usd + tax_usd
 */
export function calculateDeterministicQuote(input: CalculationInput): CalculationResult {
  const {
    base_rate_usd,
    units,
    min_units,
    discount_pct,
    market_adj_usd,
    tax_rate_pct,
    max_positive_adj_usd = 10000,
    max_negative_adj_usd = -5000,
  } = input;

  if (!Number.isFinite(base_rate_usd) || base_rate_usd < 0) {
    throw new Error('Base rate must be a non-negative finite number.');
  }
  if (!Number.isFinite(units) || units < min_units) {
    throw new Error(`Units must be at least the service minimum of ${min_units}.`);
  }
  if (!Number.isFinite(discount_pct) || discount_pct < 0 || discount_pct > 100) {
    throw new Error('Discount percentage must be between 0 and 100.');
  }
  if (!Number.isFinite(market_adj_usd)) {
    throw new Error('Market adjustment must be a finite number.');
  }
  if (market_adj_usd > max_positive_adj_usd || market_adj_usd < max_negative_adj_usd) {
    throw new Error(
      `Market adjustment must be within configured business limits (${max_negative_adj_usd} to +${max_positive_adj_usd} USD).`
    );
  }
  if (!Number.isFinite(tax_rate_pct) || tax_rate_pct < 0 || tax_rate_pct > 100) {
    throw new Error('Tax rate must be between 0 and 100.');
  }

  const SCALE = 10000;
  const baseScaled = Math.round(base_rate_usd * SCALE);
  const baseAmountExact = (baseScaled * units) / SCALE;
  const base_amount_usd = roundCurrency(baseAmountExact);

  const grossExact = baseAmountExact + market_adj_usd;
  if (grossExact < 0) {
    throw new Error('Gross amount cannot be negative. Reduce negative market adjustment.');
  }
  const gross_usd = roundCurrency(grossExact);

  const discountExact = (grossExact * discount_pct) / 100;
  const discount_amt_usd = roundCurrency(discountExact);

  const subtotalExact = grossExact - discountExact;
  if (subtotalExact < 0) {
    throw new Error('Subtotal cannot be negative.');
  }
  const subtotal_usd = roundCurrency(subtotalExact);

  const taxExact = (subtotalExact * tax_rate_pct) / 100;
  const tax_usd = roundCurrency(taxExact);

  const totalExact = subtotalExact + taxExact;
  if (totalExact < 0) {
    throw new Error('Total quote amount cannot be negative.');
  }
  const total_usd = roundCurrency(totalExact);

  return {
    base_rate_usd: roundCurrency(base_rate_usd),
    units,
    base_amount_usd,
    market_adj_usd: roundCurrency(market_adj_usd),
    gross_usd,
    discount_pct: roundCurrency(discount_pct),
    discount_amt_usd,
    subtotal_usd,
    tax_rate_pct: roundCurrency(tax_rate_pct),
    tax_usd,
    total_usd,
  };
}
