import { describe, expect, it } from "vitest";

import {
  buildPortfolioRequest,
  formatMoney,
  parseExactPercentage,
  percentageTotal,
} from "./exactPercent";
import type { HoldingDraft } from "./types";

function rows(...weights: string[]): HoldingDraft[] {
  return weights.map((weightPercent, index) => ({
    rowId: `row-${index.toString()}`,
    ticker: `T${index.toString()}`,
    weightPercent,
  }));
}

describe("exact percentage conversion", () => {
  it.each([
    ["60", 600_000_000_000n, "60", "0.6"],
    ["40.0000000000", 400_000_000_000n, "40", "0.4"],
    ["0.0000000001", 1n, "0.0000000001", "0.000000000001"],
    ["99.9999999999", 999_999_999_999n, "99.9999999999", "0.999999999999"],
    ["100", 1_000_000_000_000n, "100", "1"],
  ])("converts %s without floating-point arithmetic", (source, scaled, percent, fraction) => {
    expect(parseExactPercentage(source)).toEqual({
      scaledPercent: scaled,
      canonicalPercent: percent,
      fraction,
    });
  });

  it.each(["", "0", "0.0", "-1", "+1", "01", "1.", ".5", "1e2", "100.0000000001", "101"])(
    "rejects invalid percentage %s",
    (source) => {
      expect(parseExactPercentage(source)).toBeNull();
    },
  );

  it("totals decimal entries exactly instead of normalizing them", () => {
    expect(percentageTotal(rows("33.3333333333", "33.3333333333", "33.3333333334"))).toEqual({
      display: "100%",
      exact: true,
    });
    expect(percentageTotal(rows("33.3333333333", "33.3333333333", "33.3333333333"))).toEqual({
      display: "99.9999999999%",
      exact: false,
    });
  });
});

describe("portfolio request construction", () => {
  it("emits exact fraction strings and preserves entered amount", () => {
    const result = buildPortfolioRequest("100000.00", [
      { rowId: "one", ticker: "aapl", weightPercent: "60" },
      { rowId: "two", ticker: "MSFT", weightPercent: "40.0000000000" },
    ]);
    expect(result.issues).toEqual([]);
    expect(result.request).toEqual({
      schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1",
      portfolio_amount: "100000.00",
      holdings: [
        { ticker: "aapl", weight: "0.6" },
        { ticker: "MSFT", weight: "0.4" },
      ],
    });
  });

  it("rejects zero amount, duplicate tickers, and a non-exact total", () => {
    const result = buildPortfolioRequest("0.00", [
      { rowId: "one", ticker: "AAPL", weightPercent: "50" },
      { rowId: "two", ticker: "aapl", weightPercent: "49.9999999999" },
    ]);
    expect(result.request).toBeNull();
    expect(result.issues.map((issue) => issue.field)).toEqual([
      "portfolio_amount",
      "holdings[1].ticker",
      "holdings",
    ]);
  });
});

describe("display-only money formatting", () => {
  it("adds grouping without changing the decimal text", () => {
    expect(formatMoney("1234567.80")).toBe("$1,234,567.80");
    expect(formatMoney("-1250.5")).toBe("-$1,250.5");
  });
});
