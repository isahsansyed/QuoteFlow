import type { QuoteCalculationResult } from '../types';

export function formatCurrency(amount: number, currency = 'USD'): string {
  const safe = Number.isFinite(amount) ? amount : 0;
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(safe);
}

export function roundCurrency(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

export interface LiveCalculationParams {
  base_rate_usd: number;
  units: number;
  min_units: number;
  discount_pct: number;
  market_adj_usd: number;
  tax_rate_pct: number;
  max_positive_adj_usd?: number;
  max_negative_adj_usd?: number;
}

export interface LiveCalculationOutput {
  valid: boolean;
  error?: string;
  result: QuoteCalculationResult;
}

export function calculateQuotePreview(params: LiveCalculationParams): LiveCalculationOutput {
  const {
    base_rate_usd,
    units,
    min_units,
    discount_pct,
    market_adj_usd,
    tax_rate_pct,
    max_positive_adj_usd = 10000,
    max_negative_adj_usd = -5000,
  } = params;

  const SCALE = 10000;
  const safeUnits = Number.isFinite(units) ? units : 0;
  const safeDiscount = Number.isFinite(discount_pct) ? discount_pct : 0;
  const safeAdj = Number.isFinite(market_adj_usd) ? market_adj_usd : 0;
  const safeTax = Number.isFinite(tax_rate_pct) ? tax_rate_pct : 0;

  const baseAmountExact = (Math.round(base_rate_usd * SCALE) * safeUnits) / SCALE;
  const grossExact = baseAmountExact + safeAdj;
  const discountExact = (grossExact * safeDiscount) / 100;
  const subtotalExact = grossExact - discountExact;
  const taxExact = (subtotalExact * safeTax) / 100;
  const totalExact = subtotalExact + taxExact;

  const result: QuoteCalculationResult = {
    base_rate_usd: roundCurrency(base_rate_usd),
    units: safeUnits,
    base_amount_usd: roundCurrency(baseAmountExact),
    market_adj_usd: roundCurrency(safeAdj),
    gross_usd: roundCurrency(grossExact),
    discount_pct: roundCurrency(safeDiscount),
    discount_amt_usd: roundCurrency(discountExact),
    subtotal_usd: roundCurrency(subtotalExact),
    tax_rate_pct: roundCurrency(safeTax),
    tax_usd: roundCurrency(taxExact),
    total_usd: roundCurrency(totalExact),
  };

  if (safeUnits < min_units) {
    return { valid: false, error: `Minimum units for this service is ${min_units}.`, result };
  }
  if (safeDiscount < 0 || safeDiscount > 100) {
    return { valid: false, error: 'Discount percentage must be between 0% and 100%.', result };
  }
  if (safeAdj > max_positive_adj_usd || safeAdj < max_negative_adj_usd) {
    return {
      valid: false,
      error: `Market adjustment must be between ${formatCurrency(max_negative_adj_usd)} and +${formatCurrency(max_positive_adj_usd)}.`,
      result,
    };
  }
  if (grossExact < 0 || subtotalExact < 0 || totalExact < 0) {
    return { valid: false, error: 'Quote total cannot be negative. Adjust market adjustment.', result };
  }

  return { valid: true, result };
}
