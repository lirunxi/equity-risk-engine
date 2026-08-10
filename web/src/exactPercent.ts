import type { FieldIssue, HoldingDraft, PortfolioIntentRequest } from "./types";

const PERCENT_SCALE_DIGITS = 10;
const FRACTION_SCALE_DIGITS = PERCENT_SCALE_DIGITS + 2;
const PERCENT_SCALE = 10n ** BigInt(PERCENT_SCALE_DIGITS);
const ONE_HUNDRED_PERCENT = 100n * PERCENT_SCALE;
const PERCENT_PATTERN = /^(0|[1-9][0-9]{0,2})(?:\.([0-9]{1,10}))?$/;
const AMOUNT_PATTERN = /^(0|[1-9][0-9]{0,17})(?:\.([0-9]{1,2}))?$/;
const TICKER_PATTERN = /^[A-Za-z0-9.-]{1,20}$/;

export interface ExactPercentage {
  scaledPercent: bigint;
  canonicalPercent: string;
  fraction: string;
}

function canonicalScaled(value: bigint, fractionalDigits: number): string {
  const raw = value.toString().padStart(fractionalDigits + 1, "0");
  const integer = raw.slice(0, -fractionalDigits);
  const fraction = raw.slice(-fractionalDigits).replace(/0+$/, "");
  return fraction.length === 0 ? integer : `${integer}.${fraction}`;
}

export function parseExactPercentage(value: string): ExactPercentage | null {
  const match = PERCENT_PATTERN.exec(value);
  if (match === null) {
    return null;
  }
  const integer = match[1];
  const fraction = match[2] ?? "";
  if (integer === undefined) {
    return null;
  }
  const scaled = BigInt(integer) * PERCENT_SCALE + BigInt(fraction.padEnd(10, "0") || "0");
  if (scaled <= 0n || scaled > ONE_HUNDRED_PERCENT) {
    return null;
  }
  return {
    scaledPercent: scaled,
    canonicalPercent: canonicalScaled(scaled, PERCENT_SCALE_DIGITS),
    fraction: canonicalScaled(scaled, FRACTION_SCALE_DIGITS),
  };
}

export function percentageTotal(holdings: readonly HoldingDraft[]): {
  display: string;
  exact: boolean;
} {
  let total = 0n;
  for (const holding of holdings) {
    const parsed = parseExactPercentage(holding.weightPercent);
    if (parsed !== null) {
      total += parsed.scaledPercent;
    }
  }
  return {
    display: `${canonicalScaled(total, PERCENT_SCALE_DIGITS)}%`,
    exact: total === ONE_HUNDRED_PERCENT,
  };
}

function positiveAmount(value: string): boolean {
  const match = AMOUNT_PATTERN.exec(value);
  if (match === null) {
    return false;
  }
  const significantDigits = value.replace(".", "").replace(/^0+/, "");
  return significantDigits.length > 0 && significantDigits.length <= 18;
}

export function buildPortfolioRequest(
  portfolioAmount: string,
  holdings: readonly HoldingDraft[],
): { request: PortfolioIntentRequest | null; issues: FieldIssue[] } {
  const issues: FieldIssue[] = [];
  if (!positiveAmount(portfolioAmount)) {
    issues.push({
      field: "portfolio_amount",
      message: "Enter a positive USD amount with no more than two decimal places.",
    });
  }
  if (holdings.length < 1 || holdings.length > 100) {
    issues.push({ field: "holdings", message: "Enter between 1 and 100 holdings." });
  }

  const requestHoldings: PortfolioIntentRequest["holdings"] = [];
  const seenTickers = new Set<string>();
  holdings.forEach((holding, index) => {
    if (!TICKER_PATTERN.test(holding.ticker)) {
      issues.push({
        field: `holdings[${index}].ticker`,
        message: "Use 1–20 letters, numbers, periods, or hyphens with no spaces.",
      });
    } else {
      const key = holding.ticker.toUpperCase();
      if (seenTickers.has(key)) {
        issues.push({
          field: `holdings[${index}].ticker`,
          message: "Each ticker can appear only once.",
        });
      }
      seenTickers.add(key);
    }
    const percentage = parseExactPercentage(holding.weightPercent);
    if (percentage === null) {
      issues.push({
        field: `holdings[${index}].weight`,
        message: "Enter a weight above 0% and no more than 100%.",
      });
    } else {
      requestHoldings.push({ ticker: holding.ticker, weight: percentage.fraction });
    }
  });

  if (!percentageTotal(holdings).exact) {
    issues.push({ field: "holdings", message: "Portfolio weights must total exactly 100%." });
  }
  return {
    request:
      issues.length === 0
        ? {
            schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1",
            portfolio_amount: portfolioAmount,
            holdings: requestHoldings,
          }
        : null,
    issues,
  };
}

export function formatMoney(value: string): string {
  const [integerPart = "0", fractionPart] = value.split(".");
  const sign = integerPart.startsWith("-") ? "-" : "";
  const digits = sign.length === 0 ? integerPart : integerPart.slice(1);
  const groups: string[] = [];
  for (let end = digits.length; end > 0; end -= 3) {
    groups.unshift(digits.slice(Math.max(0, end - 3), end));
  }
  const fraction = fractionPart === undefined ? "" : `.${fractionPart}`;
  return `${sign}$${groups.join(",")}${fraction}`;
}
