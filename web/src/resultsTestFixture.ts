import type {
  DashboardBacktestBlockV2,
  DashboardChartV2,
  DashboardMetricV2,
  DashboardMetric,
  JoinedDashboardResponse,
  DashboardResponse,
  DashboardSection,
  DashboardSectionV2,
  DashboardTable,
  DashboardTableV2,
  DashboardValue,
  DashboardValueV2,
} from "./types";

export const RESULT_ATTEMPT_ID = "123e4567-e89b-42d3-a456-426614174000";
export const BACKTEST_ATTEMPT_ID = "123e4567-e89b-42d3-a456-426614174001";

function value(
  displayValue: string,
  rawValue: string | number,
  policy: DashboardValue["format_policy_id"] = "IDENTIFIER_V1",
): DashboardValue {
  return {
    availability: "AVAILABLE",
    raw_value: rawValue,
    display_value: displayValue,
    format_policy_id: policy,
    source: {
      source_relative_path: "results/retail-result-context.v1.json",
      source_schema_name: "retail-result-context",
      source_schema_version: "1.0",
      source_primary_key: { attempt_id: RESULT_ATTEMPT_ID },
      source_field: "test_value",
    },
    reason_code: null,
  };
}

function unavailable(reasonCode: string): DashboardValue {
  return {
    availability: "NOT_AVAILABLE",
    raw_value: null,
    display_value: null,
    format_policy_id: null,
    source: null,
    reason_code: reasonCode,
  };
}

function metric(
  metricId: string,
  label: string,
  displayValue: string,
  rawValue: number,
): DashboardMetric {
  return {
    metric_id: metricId,
    label,
    unit: "PORTFOLIO_FRACTION",
    value: value(displayValue, rawValue, "PORTFOLIO_PERCENT_2DP_V1"),
    explanation: "Stored historical estimate for the current target-weight mix.",
    limitation: "Historical estimates can change and are not a maximum loss.",
    warning_codes: [],
  };
}

function table(
  tableId: string,
  caption: string,
  columnIds: string[],
  rows: DashboardTable["rows"],
): DashboardTable {
  return { table_id: tableId, caption, column_ids: columnIds, rows };
}

function section(
  sectionId: DashboardSection["section_id"],
  title: string,
  overrides: Partial<DashboardSection> = {},
): DashboardSection {
  return {
    section_id: sectionId,
    title,
    availability: "AVAILABLE",
    reason_code: null,
    disclosure_layers: ["PLAIN_LANGUAGE", "REVIEWER_DETAIL"],
    metrics: [],
    tables: [],
    charts: [],
    correlation_matrices: [],
    explanations: ["All values shown here come from this exact sealed result attempt."],
    limitations: ["Educational current-mix research; not investment advice."],
    ...overrides,
  };
}

const holdings = table(
  "PORTFOLIO_HOLDINGS",
  "Resolved common-stock holdings and target weights.",
  ["ticker", "weight", "allocation", "current_mark"],
  [
    {
      row_id: "AAPL",
      label: "Apple Inc.",
      cells: [
        { column_id: "ticker", value: value("AAPL", "AAPL") },
        { column_id: "weight", value: value("60.00%", 0.6, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "allocation", value: value("$60,000.00", 60000, "USD_AMOUNT_2DP_V1") },
        { column_id: "current_mark", value: value("$220.00", 220, "USD_AMOUNT_2DP_V1") },
      ],
    },
    {
      row_id: "MSFT",
      label: "Microsoft Corporation",
      cells: [
        { column_id: "ticker", value: value("MSFT", "MSFT") },
        { column_id: "weight", value: value("40.00%", 0.4, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "allocation", value: value("$40,000.00", 40000, "USD_AMOUNT_2DP_V1") },
        { column_id: "current_mark", value: value("$510.00", 510, "USD_AMOUNT_2DP_V1") },
      ],
    },
  ],
);

const comparison = table(
  "MODEL_RISK_COMPARISON",
  "Model and horizon risk estimates as a percentage of portfolio amount.",
  ["method", "horizon", "var_95", "var_975", "var_99", "es_975", "es_99"],
  [
    {
      row_id: "FHS.10D",
      label: "Deterministic recursive filtered historical",
      cells: [
        { column_id: "method", value: value("DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D", "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D") },
        { column_id: "horizon", value: value("TEN_US_SESSIONS", "TEN_US_SESSIONS") },
        { column_id: "var_95", value: unavailable("METHOD_HORIZON_CELL_NOT_APPLICABLE") },
        { column_id: "var_975", value: value("7.25%", 0.0725, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "var_99", value: value("8.40%", 0.084, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "es_975", value: value("9.10%", 0.091, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "es_99", value: unavailable("METHOD_MEASURE_NOT_APPLICABLE") },
      ],
    },
  ],
);

const drivers = table(
  "HEADLINE_ES_DRIVERS",
  "Ten-session 97.5% deterministic filtered-historical ES downside drivers.",
  ["ticker", "weight", "contribution_usd", "contribution_fraction", "rank"],
  [
    {
      row_id: "AAPL",
      label: "Apple Inc.",
      cells: [
        { column_id: "ticker", value: value("AAPL", "AAPL") },
        { column_id: "weight", value: value("60.00%", 0.6, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "contribution_usd", value: value("$5,500.00", 5500, "USD_AMOUNT_2DP_V1") },
        { column_id: "contribution_fraction", value: value("60.44%", 0.6044, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "rank", value: value("1", 1, "INTEGER_V1") },
      ],
    },
    {
      row_id: "MSFT",
      label: "Microsoft Corporation",
      cells: [
        { column_id: "ticker", value: value("MSFT", "MSFT") },
        { column_id: "weight", value: value("40.00%", 0.4, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "contribution_usd", value: value("$3,600.00", 3600, "USD_AMOUNT_2DP_V1") },
        { column_id: "contribution_fraction", value: value("39.56%", 0.3956, "PORTFOLIO_PERCENT_2DP_V1") },
        { column_id: "rank", value: value("2", 2, "INTEGER_V1") },
      ],
    },
  ],
);

export function dashboardFixture(
  overrides: Partial<DashboardResponse> = {},
): DashboardResponse {
  const overviewMetrics = [
    metric("annualized_portfolio_volatility", "Annualized volatility", "22.00%", 0.22),
    metric("maximum_drawdown", "Historical maximum drawdown", "18.50%", 0.185),
    metric("spy_beta", "SPY beta", "1.1200", 1.12),
    metric("spy_correlation", "SPY correlation", "0.8400", 0.84),
    metric("hhi", "Holding concentration (HHI)", "0.5200", 0.52),
    metric("effective_holdings", "Effective holdings", "1.9231", 1.9231),
    metric("diversification_benefit_absolute", "Diversification benefit", "3.10%", 0.031),
    metric("diversification_benefit_relative", "Relative diversification benefit", "12.35%", 0.1235),
  ];
  const modelRange = metric(
    "model_range.ten_sessions.var_99.dispersion.portfolio_fraction",
    "Ten-session 99% VaR dispersion",
    "0.65%",
    0.0065,
  );
  const unavailableDriver = (metricId: string, label: string, reason: string): DashboardMetric => ({
    ...metric(metricId, label, "0.00%", 0),
    value: unavailable(reason),
    warning_codes: [reason],
  });
  const sections: DashboardSection[] = [
    section("PORTFOLIO_BUILDER", "Portfolio", { tables: [holdings] }),
    section("ANALYSIS_OVERVIEW", "Analysis overview", { metrics: overviewMetrics }),
    section("RISK_AND_MODEL_COMPARISON", "Risk and model comparison", {
      metrics: [modelRange],
      tables: [comparison],
      charts: [{
        chart_id: "MODEL_VAR_99_COMPARISON",
        title: "99% VaR model comparison",
        accessible_label: "Model comparison of sealed 99% VaR values",
        text_alternative: "The comparison table contains the same sealed values.",
        table_id: "MODEL_RISK_COMPARISON",
        series: [{
          series_id: "VAR_99_PORTFOLIO_FRACTION",
          label: "99% VaR",
          points: [{
            point_id: "FHS.10D",
            label: "Deterministic recursive filtered historical",
            x: value("TEN_US_SESSIONS", "TEN_US_SESSIONS"),
            y: value("8.40%", 0.084, "PORTFOLIO_PERCENT_2DP_V1"),
          }],
        }],
      }],
    }),
    section("RISK_DRIVERS", "Risk drivers", {
      metrics: [
        unavailableDriver("sector_concentration", "Sector concentration", "GOVERNED_TAXONOMY_UNAVAILABLE"),
        unavailableDriver("scenario_var_contribution", "Scenario VaR contribution", "SCENARIO_VAR_CONTRIBUTION_NOT_APPLICABLE"),
      ],
      tables: [drivers],
      correlation_matrices: [{
        matrix_id: "HOLDING_CORRELATION_252D",
        title: "Holding correlation",
        accessible_label: "Pairwise holding-return correlation over the latest 252 sessions",
        text_alternative: "The same sealed matrix is available as a keyboard-readable table.",
        table_id: "HOLDING_CORRELATION_ACCESSIBLE_TABLE",
        ordered_security_ids: ["AAPL", "MSFT"],
        values: [[1, 0.25], [0.25, 1]],
        source: {
          source_relative_path: "results/retail-correlation.v1.json",
          source_schema_name: "retail-correlation",
          source_schema_version: "1.0",
          source_field: "correlation",
          row_primary_key_field: "row_security_id",
          column_primary_key_field: "column_security_id",
        },
      }],
    }),
    section("BACKTESTING", "Backtesting", {
      availability: "NOT_AVAILABLE",
      reason_code: "BACKTEST_EVIDENCE_NOT_YET_AVAILABLE",
      explanations: ["Backtesting becomes available only from compatible sealed Milestone 6 evidence."],
      limitations: ["No score, exception count, or calibration interpretation is shown yet."],
    }),
    section("DATA_METHODOLOGY_AND_LINEAGE", "Data, methodology, and lineage", {
      tables: [table("RESULT_LINEAGE", "Exact result lineage.", ["value"], [{
        row_id: "attempt",
        label: "Attempt",
        cells: [{ column_id: "value", value: value(RESULT_ATTEMPT_ID, RESULT_ATTEMPT_ID) }],
      }])],
    }),
  ];
  return {
    schema_version: "DASHBOARD_RESPONSE_V1",
    source_calculation_id: `sha256-${"a".repeat(64)}`,
    source_attempt_id: RESULT_ATTEMPT_ID,
    status: "COMPLETED_WITH_WARNINGS",
    success_headline_allowed: true,
    persistent_warning_codes: ["STALE_CACHE_WITH_CONSENT"],
    header: {
      portfolio_amount: value("$100,000.00", 100000, "USD_AMOUNT_2DP_V1"),
      market_session: value("2026-07-30", "2026-07-30", "SESSION_DATE_V1"),
      market_cutoff: value("2026-07-30T20:00:00.000000Z", "2026-07-30T20:00:00.000000Z"),
      forecast_issue_time: value("2026-07-30T20:01:00.000000Z", "2026-07-30T20:01:00.000000Z"),
      target_horizon: value("10", 10, "INTEGER_V1"),
      target_session: value("2026-08-13", "2026-08-13", "SESSION_DATE_V1"),
      method_model_version: value("DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D:2.0.0", "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D:2.0.0"),
      provider_vintage: value("tiingo-vintage-2026-07-30", "tiingo-vintage-2026-07-30"),
      scenario_block_count: value("1,241 scenarios / 1,241 blocks", "1,241 scenarios / 1,241 blocks"),
      portfolio_mode: value("STATIC_TARGET_WEIGHT_RESEARCH", "STATIC_TARGET_WEIGHT_RESEARCH"),
      history_mode: value("RECONSTRUCTED_PROVIDER_HISTORY", "RECONSTRUCTED_PROVIDER_HISTORY"),
      source_attempt: value(RESULT_ATTEMPT_ID, RESULT_ATTEMPT_ID),
    },
    sections,
    ...overrides,
  };
}

export function dashboardFixture100Positions(): DashboardResponse {
  const dashboard = dashboardFixture();
  const securityIds = Array.from(
    { length: 100 },
    (_, index) => `H${String(index + 1).padStart(3, "0")}`,
  );
  const holdingRows: DashboardTable["rows"] = securityIds.map((securityId) => ({
    row_id: securityId,
    label: `Reference holding ${securityId}`,
    cells: [
      { column_id: "ticker", value: value(securityId, securityId) },
      { column_id: "weight", value: value("1.00%", 0.01, "PORTFOLIO_PERCENT_2DP_V1") },
      { column_id: "allocation", value: value("$1,000.00", 1_000, "USD_AMOUNT_2DP_V1") },
      { column_id: "current_mark", value: value("$100.00", 100, "USD_AMOUNT_2DP_V1") },
    ],
  }));
  const driverRows: DashboardTable["rows"] = securityIds.map((securityId, index) => ({
    row_id: securityId,
    label: `Reference holding ${securityId}`,
    cells: [
      { column_id: "ticker", value: value(securityId, securityId) },
      { column_id: "weight", value: value("1.00%", 0.01, "PORTFOLIO_PERCENT_2DP_V1") },
      { column_id: "contribution_usd", value: value("$91.00", 91, "USD_AMOUNT_2DP_V1") },
      { column_id: "contribution_fraction", value: value("1.00%", 0.01, "PORTFOLIO_PERCENT_2DP_V1") },
      { column_id: "rank", value: value(String(index + 1), index + 1, "INTEGER_V1") },
    ],
  }));
  const matrixValues = securityIds.map((_, rowIndex) =>
    securityIds.map((__, columnIndex) => (rowIndex === columnIndex ? 1 : 0)),
  );

  return {
    ...dashboard,
    sections: dashboard.sections.map((section) => {
      if (section.section_id === "PORTFOLIO_BUILDER") {
        return {
          ...section,
          tables: section.tables.map((candidate) =>
            candidate.table_id === "PORTFOLIO_HOLDINGS"
              ? { ...candidate, rows: holdingRows }
              : candidate,
          ),
        };
      }
      if (section.section_id === "RISK_DRIVERS") {
        return {
          ...section,
          tables: section.tables.map((candidate) =>
            candidate.table_id === "HEADLINE_ES_DRIVERS"
              ? { ...candidate, rows: driverRows }
              : candidate,
          ),
          correlation_matrices: section.correlation_matrices.map((matrix) => ({
            ...matrix,
            ordered_security_ids: securityIds,
            values: matrixValues,
          })),
        };
      }
      return section;
    }),
  };
}

function joinedValue(valueV1: DashboardValue): DashboardValueV2 {
  return {
    ...valueV1,
    source: valueV1.source === null
      ? null
      : { ...valueV1.source, source_alias: "CURRENT_RISK" },
  };
}

function backtestValue(
  displayValue: string,
  rawValue: string | number,
  policy: DashboardValueV2["format_policy_id"] = "IDENTIFIER_V1",
): DashboardValueV2 {
  return {
    availability: "AVAILABLE",
    raw_value: rawValue,
    display_value: displayValue,
    format_policy_id: policy,
    source: {
      source_alias: "BACKTEST",
      source_relative_path: "backtesting/backtest-evidence.v2.json",
      source_schema_name: "backtest-evidence",
      source_schema_version: "2.0",
      source_primary_key: { evidence_id: "EVIDENCE-1" },
      source_field: "stored_value",
    },
    reason_code: null,
  };
}

function joinedMetric(metricV1: DashboardMetric): DashboardMetricV2 {
  return { ...metricV1, value: joinedValue(metricV1.value) };
}

function joinedTable(tableV1: DashboardTable): DashboardTableV2 {
  return {
    ...tableV1,
    rows: tableV1.rows.map((row) => ({
      ...row,
      cells: row.cells.map((cell) => ({ ...cell, value: joinedValue(cell.value) })),
    })),
  };
}

function joinedChart(chartV1: DashboardSection["charts"][number]): DashboardChartV2 {
  return {
    ...chartV1,
    series: chartV1.series.map((series) => ({
      ...series,
      points: series.points.map((point) => ({
        ...point,
        x: joinedValue(point.x),
        y: joinedValue(point.y),
      })),
    })),
  };
}

function joinedCurrentSection(sectionV1: DashboardSection): DashboardSectionV2 {
  return {
    ...sectionV1,
    metrics: sectionV1.metrics.map(joinedMetric),
    tables: sectionV1.tables.map(joinedTable),
    charts: sectionV1.charts.map(joinedChart),
    correlation_matrices: sectionV1.correlation_matrices.map((matrix) => ({
      ...matrix,
      source: { ...matrix.source, source_alias: "CURRENT_RISK" },
    })),
    backtest_blocks: [],
  };
}

function backtestMetric(metricId: string, label: string, displayValue: string, rawValue: number): DashboardMetricV2 {
  return {
    metric_id: metricId,
    label,
    unit: "STORED_EVIDENCE",
    value: backtestValue(displayValue, rawValue, "DECIMAL_4DP_V1"),
    explanation: "This is stored evidence from the exact sealed backtest source.",
    limitation: "The result is diagnostic and does not prove future model accuracy.",
    warning_codes: [],
  };
}

function simpleBacktestTable(tableId: string, caption: string): DashboardTableV2 {
  return {
    table_id: tableId,
    caption,
    column_ids: ["value"],
    rows: [{
      row_id: `${tableId}.ROW`,
      label: "Stored evidence",
      cells: [{ column_id: "value", value: backtestValue("Available", "AVAILABLE") }],
    }],
  };
}

function backtestBlocks(): DashboardBacktestBlockV2[] {
  const ids: DashboardBacktestBlockV2["block_id"][] = [
    "BACKTEST_EVIDENCE_SUMMARY",
    "BACKTEST_COMPLETENESS",
    "BACKTEST_PRIMARY_SCREENS",
    "BACKTEST_SCORE_COMPARISONS",
    "BACKTEST_ROLLING_TIMELINES_60_250",
    "BACKTEST_REGIMES",
    "BACKTEST_TEN_SESSION_COHORTS",
    "BACKTEST_FAILURE_COUNTS",
    "BACKTEST_LINEAGE",
  ];
  return ids.map((blockId) => {
    const base: DashboardBacktestBlockV2 = {
      block_id: blockId,
      availability: "AVAILABLE",
      reason_code: null,
      interpretation: "NO_EVIDENCE_OF_MISCALIBRATION",
      metrics: [backtestMetric(`${blockId}.COUNT`, "Stored diagnostic count", "24", 24)],
      tables: [simpleBacktestTable(`${blockId}.TABLE`, "Stored diagnostic evidence.")],
      rolling_traces: [],
      explanations: ["This block presents stored evidence without recalculating or repairing it."],
      limitations: ["Absence of detected miscalibration is not proof of model accuracy or safety."],
    };
    if (blockId === "BACKTEST_ROLLING_TIMELINES_60_250") {
      return {
        ...base,
        tables: [],
        rolling_traces: ["60", "250"].map((window) => ({
          trace_id: `ROLLING_${window}`,
          title: `${window}-session rolling evidence`,
          accessible_label: `${window}-session stored rolling evidence table`,
          text_alternative: "The table lists the exact stored points in session order.",
          total_point_count: 140,
          returned_point_count: 3,
          truncated: true,
          points: [1, 2, 3].map((pointIndex) => ({
            point_id: `${window}.${String(pointIndex)}`,
            label: `Observation ${String(pointIndex)}`,
            x: backtestValue(`2026-08-${String(10 + pointIndex).padStart(2, "0")}`, `2026-08-${String(10 + pointIndex).padStart(2, "0")}`, "SESSION_DATE_V1"),
            y: backtestValue(`${String(pointIndex)}.0000`, pointIndex, "DECIMAL_4DP_V1"),
          })),
        })),
      };
    }
    if (blockId === "BACKTEST_TEN_SESSION_COHORTS") {
      return {
        ...base,
        metrics: [],
        tables: [{
          table_id: "TEN_SESSION_COHORTS",
          caption: "All ten immutable schedule-index cohorts.",
          column_ids: ["cohort_index", "confidence_level", "complete_origin_count"],
          rows: Array.from({ length: 10 }, (_, cohort) => ({
            row_id: `COHORT_${String(cohort)}`,
            label: `Cohort ${String(cohort)}`,
            cells: [
              { column_id: "cohort_index", value: backtestValue(String(cohort), cohort, "INTEGER_V1") },
              { column_id: "confidence_level", value: backtestValue("97.50%", 0.975, "PORTFOLIO_PERCENT_2DP_V1") },
              { column_id: "complete_origin_count", value: backtestValue("12", 12, "INTEGER_V1") },
            ],
          })),
        }],
      };
    }
    return base;
  });
}

export function joinedDashboardFixture(
  overrides: Partial<JoinedDashboardResponse> = {},
): JoinedDashboardResponse {
  const v1 = dashboardFixture({ status: "COMPLETED" });
  const sections = v1.sections.map(joinedCurrentSection);
  const backtestingIndex = sections.findIndex((section) => section.section_id === "BACKTESTING");
  sections[backtestingIndex] = {
    section_id: "BACKTESTING",
    title: "Backtesting",
    availability: "AVAILABLE",
    reason_code: null,
    disclosure_layers: ["PLAIN_LANGUAGE", "REVIEWER_DETAIL"],
    metrics: [],
    tables: [],
    charts: [],
    correlation_matrices: [],
    backtest_blocks: backtestBlocks(),
    explanations: ["Stored walk-forward evidence is joined to this exact current-risk result."],
    limitations: ["Backtesting is diagnostic evidence, not a guarantee of future performance."],
  };
  return {
    schema_version: "DASHBOARD_RESPONSE_V2",
    scope_id: `sha256-${"e".repeat(64)}`,
    current_risk_calculation_id: v1.source_calculation_id,
    current_risk_attempt_id: v1.source_attempt_id,
    backtest_calculation_id: `sha256-${"f".repeat(64)}`,
    backtest_attempt_id: BACKTEST_ATTEMPT_ID,
    status: "COMPLETED",
    success_headline_allowed: true,
    interpretation: "NO_EVIDENCE_OF_MISCALIBRATION",
    persistent_warning_codes: [],
    header: {
      portfolio_amount: joinedValue(v1.header.portfolio_amount),
      market_session: joinedValue(v1.header.market_session),
      market_cutoff: joinedValue(v1.header.market_cutoff),
      forecast_issue_time: joinedValue(v1.header.forecast_issue_time),
      target_horizon: joinedValue(v1.header.target_horizon),
      target_session: joinedValue(v1.header.target_session),
      method_model_version: joinedValue(v1.header.method_model_version),
      provider_vintage: joinedValue(v1.header.provider_vintage),
      scenario_block_count: joinedValue(v1.header.scenario_block_count),
      portfolio_mode: joinedValue(v1.header.portfolio_mode),
      history_mode: joinedValue(v1.header.history_mode),
      source_attempt: joinedValue(v1.header.source_attempt),
    },
    sections,
    ...overrides,
  };
}

export function partialJoinedDashboardFixture(): JoinedDashboardResponse {
  const dashboard = joinedDashboardFixture({
    status: "PARTIAL",
    success_headline_allowed: false,
    interpretation: "NOT_ENOUGH_EVIDENCE",
    persistent_warning_codes: ["TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"],
  });
  return {
    ...dashboard,
    sections: dashboard.sections.map((section) => {
      if (section.section_id !== "BACKTESTING") return section;
      return {
        ...section,
        backtest_blocks: section.backtest_blocks.map((block) => block.block_id === "BACKTEST_SCORE_COMPARISONS"
          ? {
              ...block,
              availability: "NOT_AVAILABLE",
              reason_code: "PAIRED_SCORE_EVIDENCE_INCOMPLETE",
              interpretation: "NOT_ENOUGH_EVIDENCE",
              metrics: [],
              tables: [],
              rolling_traces: [],
            }
          : block),
      };
    }),
  };
}
