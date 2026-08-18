import { useEffect, useMemo, useRef, useState } from "react";

import { renderReport } from "./api";
import type {
  AnyDashboardResponse,
  CalibrationInterpretation,
  DashboardBacktestBlockV2,
  DashboardChart,
  DashboardCorrelationMatrix,
  DashboardMetric,
  DashboardSection,
  DashboardSectionV2,
  DashboardTable,
  DashboardTimelineTraceV2,
  DashboardValue,
  FieldIssue,
  ReportRenderResponse,
} from "./types";

const COLUMN_LABELS: Readonly<Record<string, string>> = {
  allocation: "Allocation",
  confidence_level: "Confidence",
  contribution_fraction: "Share of ES",
  contribution_usd: "ES contribution",
  current_mark: "Current mark",
  es_975: "97.5% ES",
  es_99: "99% ES",
  horizon: "Horizon",
  loss: "Loss",
  method: "Method",
  rank: "Rank",
  scenario: "Scenario",
  ticker: "Ticker",
  value: "Value",
  var_95: "95% VaR",
  var_975: "97.5% VaR",
  var_99: "99% VaR",
  weight: "Weight",
};

const METHOD_LABELS: Readonly<Record<string, string>> = {
  ANALYTICAL: "Delta-normal",
  ANALYTICAL_DELTA_T: "Delta-t",
  DETERMINISTIC_FILTERED_HISTORICAL_1D: "Deterministic FHS",
  DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: "Recursive FHS",
  DIRECT_HISTORICAL_10D_CONTROL: "Direct historical control",
  EMPIRICAL_HISTORICAL: "Historical simulation",
  NORMAL_MONTE_CARLO_VALIDATION: "Normal Monte Carlo validation",
};

const HORIZON_LABELS: Readonly<Record<string, string>> = {
  ONE_US_SESSION: "1 session",
  TEN_US_SESSIONS: "10 sessions",
};

function display(value: DashboardValue): string {
  if (value.availability !== "AVAILABLE" || value.display_value === null) {
    return value.reason_code === null
      ? value.availability.replaceAll("_", " ").toLowerCase()
      : `Unavailable · ${value.reason_code}`;
  }
  if (value.format_policy_id === "IDENTIFIER_V1") {
    return METHOD_LABELS[value.display_value] ?? HORIZON_LABELS[value.display_value] ?? value.display_value;
  }
  return value.display_value;
}

function statusLabel(status: AnyDashboardResponse["status"]): string {
  if (status === "PARTIAL") {
    return "Partial sealed result";
  }
  if (status === "COMPLETED_WITH_WARNINGS") {
    return "Completed with warnings";
  }
  return "Completed sealed result";
}

const INTERPRETATION_LABELS: Readonly<Record<CalibrationInterpretation, string>> = {
  NOT_ENOUGH_EVIDENCE: "Not enough evidence to assess calibration",
  NO_EVIDENCE_OF_MISCALIBRATION: "No evidence of miscalibration in this evaluation",
  WATCH: "Evidence warrants monitoring",
  CONCERN: "Evidence raises a calibration concern",
};

const BLOCK_LABELS: Readonly<Record<DashboardBacktestBlockV2["block_id"], string>> = {
  BACKTEST_EVIDENCE_SUMMARY: "Evidence summary",
  BACKTEST_COMPLETENESS: "Schedule completeness",
  BACKTEST_PRIMARY_SCREENS: "Primary calibration screens",
  BACKTEST_SCORE_COMPARISONS: "Model score comparisons",
  BACKTEST_ROLLING_TIMELINES_60_250: "Rolling 60- and 250-session timelines",
  BACKTEST_REGIMES: "Market-regime diagnostics",
  BACKTEST_TEN_SESSION_COHORTS: "Ten-session staggered cohorts",
  BACKTEST_FAILURE_COUNTS: "Missing and failed origins",
  BACKTEST_LINEAGE: "Backtest lineage",
};

function MetricCard({ metric }: { metric: DashboardMetric }) {
  const unavailable = metric.value.availability !== "AVAILABLE";
  return (
    <article className={`metric-card ${unavailable ? "metric-unavailable" : ""}`}>
      <p className="metric-label">{metric.label}</p>
      <strong className="metric-value">{display(metric.value)}</strong>
      <p>{metric.explanation}</p>
      <details>
        <summary>What to keep in mind</summary>
        <p>{metric.limitation}</p>
        {metric.warning_codes.length === 0 ? null : (
          <code>{metric.warning_codes.join(" · ")}</code>
        )}
      </details>
    </article>
  );
}

function ResultTable({ table, labelPrefix }: { table: DashboardTable; labelPrefix?: string }) {
  return (
    <div className="result-table-wrap" tabIndex={0} role="region" aria-label={labelPrefix === undefined ? table.caption : `${labelPrefix}: ${table.caption}`}>
      <table className="result-table">
        <caption>{table.caption}</caption>
        <thead>
          <tr>
            <th scope="col">Item</th>
            {table.column_ids.map((column) => (
              <th scope="col" key={column}>{COLUMN_LABELS[column] ?? column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row) => (
            <tr key={row.row_id}>
              <th scope="row">{row.label}</th>
              {row.cells.map((cell) => (
                <td key={cell.column_id} data-label={COLUMN_LABELS[cell.column_id] ?? cell.column_id}>
                  <span className={cell.value.availability === "AVAILABLE" ? "" : "unavailable-text"}>
                    {display(cell.value)}
                  </span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ComparisonChart({ chart }: { chart: DashboardChart }) {
  const points = chart.series.flatMap((series) => series.points);
  return (
    <figure className="comparison-figure" aria-labelledby={`${chart.chart_id}-title`}>
      <figcaption id={`${chart.chart_id}-title`}>
        <strong>{chart.title}</strong>
        <span>{chart.text_alternative}</span>
      </figcaption>
      <svg
        className="comparison-svg"
        viewBox="0 0 720 76"
        role="img"
        aria-labelledby={`${chart.chart_id}-svg-title ${chart.chart_id}-svg-description`}
      >
        <title id={`${chart.chart_id}-svg-title`}>{chart.accessible_label}</title>
        <desc id={`${chart.chart_id}-svg-description`}>
          {chart.text_alternative} Numbered markers correspond to the exact values listed below.
        </desc>
        <line x1="24" y1="36" x2="696" y2="36" />
        {points.map((point, index) => (
          <g transform={`translate(${String(48 + index * 96)} 36)`} key={point.point_id}>
            <circle className={`marker-${String(index % 4)}`} r="15" />
            <text x="0" y="5" textAnchor="middle">{String(index + 1)}</text>
          </g>
        ))}
      </svg>
      <div className="comparison-points">
        {points.map((point, index) => (
          <div className="comparison-point" key={point.point_id}>
            <span className={`comparison-marker marker-${String(index % 4)}`} aria-hidden="true" />
            <span>{point.label} · {display(point.x)}</span>
            <strong>{display(point.y)}</strong>
          </div>
        ))}
      </div>
      <p className="microcopy">The model comparison table contains the same sealed values.</p>
    </figure>
  );
}

function CorrelationMatrix({ matrix }: { matrix: DashboardCorrelationMatrix }) {
  return (
    <figure className="correlation-figure">
      <figcaption>
        <strong>{matrix.title}</strong>
        <span>{matrix.text_alternative}</span>
      </figcaption>
      <div className="correlation-scroll" tabIndex={0} role="region" aria-label={matrix.accessible_label}>
        <table className="correlation-table">
          <caption className="visually-hidden">{matrix.accessible_label}</caption>
          <thead>
            <tr>
              <th scope="col">Holding</th>
              {matrix.ordered_security_ids.map((securityId) => (
                <th scope="col" key={securityId}>{securityId}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.ordered_security_ids.map((securityId, rowIndex) => (
              <tr key={securityId}>
                <th scope="row">{securityId}</th>
                {matrix.values[rowIndex]?.map((value, columnIndex) => (
                  <td className={rowIndex === columnIndex ? "correlation-diagonal" : ""} key={matrix.ordered_security_ids[columnIndex]}>
                    {String(value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}

function TimelineTrace({ trace }: { trace: DashboardTimelineTraceV2 }) {
  return (
    <figure className="timeline-trace" aria-labelledby={`${trace.trace_id}-title`}>
      <figcaption id={`${trace.trace_id}-title`}>
        <strong>{trace.title}</strong>
        <span>{trace.text_alternative}</span>
      </figcaption>
      <p className="timeline-counts">
        <span>Stored points: <strong>{trace.total_point_count}</strong></span>
        <span>Latest points shown: <strong>{trace.returned_point_count}</strong></span>
        {trace.truncated ? <strong className="truncation-note">Earlier stored points are omitted; no values were aggregated.</strong> : null}
      </p>
      <div className="result-table-wrap" tabIndex={0} role="region" aria-label={trace.accessible_label}>
        <table className="result-table timeline-table">
          <caption>{trace.accessible_label}</caption>
          <thead><tr><th scope="col">Observation</th><th scope="col">Session</th><th scope="col">Stored value</th></tr></thead>
          <tbody>
            {trace.points.map((point) => (
              <tr key={point.point_id}>
                <th scope="row">{point.label}</th>
                <td data-label="Session">{display(point.x)}</td>
                <td data-label="Stored value">{display(point.y)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}

function BacktestBlock({ block }: { block: DashboardBacktestBlockV2 }) {
  return (
    <article className="backtest-block" aria-labelledby={`backtest-${block.block_id.toLowerCase()}-title`}>
      <div className="backtest-block-heading">
        <h3 id={`backtest-${block.block_id.toLowerCase()}-title`}>{BLOCK_LABELS[block.block_id]}</h3>
        <span className={`status-chip ${block.availability === "AVAILABLE" ? "status-ready" : "status-neutral"}`}>
          {block.availability.replaceAll("_", " ").toLowerCase()}
        </span>
      </div>
      <p className="interpretation-label">{INTERPRETATION_LABELS[block.interpretation]}</p>
      {block.explanations.map((explanation) => <p className="supporting-copy" key={explanation}>{explanation}</p>)}
      {block.reason_code === null ? null : <p className="result-unavailable"><strong>Evidence unavailable</strong><code>{block.reason_code}</code></p>}
      {block.metrics.length === 0 ? null : <div className="metric-grid">{block.metrics.map((metric) => <MetricCard metric={metric} key={metric.metric_id} />)}</div>}
      {block.tables.map((table) => <ResultTable table={table} labelPrefix={BLOCK_LABELS[block.block_id]} key={table.table_id} />)}
      {block.rolling_traces.map((trace) => <TimelineTrace trace={trace} key={trace.trace_id} />)}
      <details className="section-limitations">
        <summary>Evidence limits</summary>
        {block.limitations.map((limitation) => <p key={limitation}>{limitation}</p>)}
      </details>
    </article>
  );
}

function ResultSection({ section }: { section: DashboardSection | DashboardSectionV2 }) {
  const anchor = `result-${section.section_id.toLowerCase().replaceAll("_", "-")}`;
  return (
    <section className="result-section" id={anchor} aria-labelledby={`${anchor}-title`}>
      <div className="result-section-heading">
        <div>
          <p className="eyebrow">Sealed result</p>
          <h2 id={`${anchor}-title`}>{section.title}</h2>
        </div>
        <span className={`status-chip ${section.availability === "AVAILABLE" ? "status-ready" : "status-neutral"}`}>
          {section.availability.replaceAll("_", " ").toLowerCase()}
        </span>
      </div>
      {section.explanations.map((explanation) => (
        <p className="supporting-copy" key={explanation}>{explanation}</p>
      ))}
      {section.reason_code === null ? null : (
        <div className="result-unavailable" role="status">
          <strong>Evidence not available</strong>
          <code>{section.reason_code}</code>
        </div>
      )}
      {section.metrics.length === 0 ? null : (
        <div className="metric-grid">
          {section.metrics.map((metric) => <MetricCard metric={metric} key={metric.metric_id} />)}
        </div>
      )}
      {section.charts.map((chart) => <ComparisonChart chart={chart} key={chart.chart_id} />)}
      {section.tables.map((table) => <ResultTable table={table} key={table.table_id} />)}
      {section.correlation_matrices.map((matrix) => (
        <CorrelationMatrix matrix={matrix} key={matrix.matrix_id} />
      ))}
      {"backtest_blocks" in section
        ? section.backtest_blocks.map((block) => <BacktestBlock block={block} key={block.block_id} />)
        : null}
      <details className="section-limitations">
        <summary>Method and limitations</summary>
        {section.limitations.map((limitation) => <p key={limitation}>{limitation}</p>)}
      </details>
    </section>
  );
}

interface ResultsDashboardProps {
  dashboard: AnyDashboardResponse;
  onExit: () => void;
}

export function ResultsDashboard({ dashboard, onExit }: ResultsDashboardProps) {
  const [report, setReport] = useState<ReportRenderResponse | null>(null);
  const [reportIssue, setReportIssue] = useState<FieldIssue | null>(null);
  const [reportBusy, setReportBusy] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const joined = dashboard.schema_version === "DASHBOARD_RESPONSE_V2";
  const exactAttemptId = joined ? dashboard.backtest_attempt_id : dashboard.source_attempt_id;
  const navItems = useMemo(
    () => dashboard.sections.map((section) => ({
      id: `result-${section.section_id.toLowerCase().replaceAll("_", "-")}`,
      title: section.title,
    })),
    [dashboard.sections],
  );

  useEffect(() => {
    headingRef.current?.focus();
  }, [exactAttemptId]);

  async function requestReport() {
    setReportBusy(true);
    setReportIssue(null);
    try {
      const rendered = await renderReport(exactAttemptId);
      const expectedPath = `/api/v1/report-renders/${rendered.report_attempt_id}/content`;
      if (
        rendered.source_attempt_id !== exactAttemptId ||
        (rendered.download_path !== null && rendered.download_path !== expectedPath)
      ) {
        throw new Error("Report identity mismatch");
      }
      setReport(rendered);
    } catch {
      setReportIssue({
        field: "report_attempt_id",
        message: "The local report could not be prepared from this sealed result.",
        code: "REPORT_RENDER_FAILED",
      });
    } finally {
      setReportBusy(false);
    }
  }

  return (
    <div className="results-shell">
      <aside className="results-sidebar" aria-label="Result sections">
        <div className="sidebar-brand"><span aria-hidden="true">ER</span><strong>Risk results</strong></div>
        <nav>
          <a href="#result-summary">Summary</a>
          {navItems.map((item) => <a href={`#${item.id}`} key={item.id}>{item.title}</a>)}
        </nav>
        <button className="button button-quiet" type="button" onClick={onExit}>New analysis</button>
      </aside>
      <main className="results-main" id="result-summary">
        <header className="result-hero">
          <div>
            <p className="eyebrow">Equity portfolio risk</p>
            <h1 ref={headingRef} tabIndex={-1}>{joined ? "Your joined risk and backtest snapshot" : "Your sealed risk snapshot"}</h1>
            <p>Current-mix research for {display(dashboard.header.market_session)} with a {display(dashboard.header.target_horizon)}-session headline horizon.</p>
          </div>
          <div className="report-actions">
            <button className="button button-primary" type="button" disabled={reportBusy} onClick={() => void requestReport()}>
              {reportBusy ? "Preparing report…" : "Prepare offline report"}
            </button>
            {report?.download_path === null || report === null ? null : (
              <a className="button button-secondary" href={report.download_path}>Download HTML report</a>
            )}
          </div>
        </header>

        {reportIssue === null ? null : (
          <div className="error-summary" role="alert">
            <h2>Report unavailable</h2>
            <p>{reportIssue.message}</p>
            <code>{reportIssue.code}</code>
          </div>
        )}
        {report === null || report.status === "COMPLETED" || report.status === "COMPLETED_WITH_WARNINGS" ? null : (
          <div className="error-summary" role="alert">
            <h2>Report render did not complete</h2>
            <code>{report.failure_code}</code>
          </div>
        )}

        <div className={`result-status-banner ${dashboard.status === "PARTIAL" ? "result-partial" : "result-complete"}`} role="status">
          <strong>{statusLabel(dashboard.status)}</strong>
          <span>{dashboard.status === "PARTIAL" ? "Some required evidence is unavailable. No completion headline is shown." : joined ? "Current risk and backtest evidence come from the exact sealed sources named below." : "All published values come from this exact sealed attempt."}</span>
          {joined ? <span className="interpretation-label">{INTERPRETATION_LABELS[dashboard.interpretation]}</span> : null}
          {dashboard.persistent_warning_codes.map((warning) => <code key={warning}>{warning}</code>)}
        </div>

        <dl className="result-header-grid" aria-label="Result identity and market context">
          {([
            ["Portfolio", dashboard.header.portfolio_amount],
            ["As of", dashboard.header.market_session],
            ["Target date", dashboard.header.target_session],
            ["Headline method", dashboard.header.method_model_version],
            ["Scenarios / blocks", dashboard.header.scenario_block_count],
            ["History mode", dashboard.header.history_mode],
          ] as const).map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{display(value)}</dd></div>
          ))}
        </dl>

        {dashboard.sections.map((section) => <ResultSection section={section} key={section.section_id} />)}

        <footer className="result-identity">
          {joined ? (
            <>
              <p><strong>Joined scope</strong><code>{dashboard.scope_id}</code></p>
              <p><strong>Current-risk calculation</strong><code>{dashboard.current_risk_calculation_id}</code></p>
              <p><strong>Current-risk attempt</strong><code>{dashboard.current_risk_attempt_id}</code></p>
              <p><strong>Backtest calculation</strong><code>{dashboard.backtest_calculation_id}</code></p>
              <p><strong>Backtest attempt</strong><code>{dashboard.backtest_attempt_id}</code></p>
            </>
          ) : (
            <>
              <p><strong>Source calculation</strong><code>{dashboard.source_calculation_id}</code></p>
              <p><strong>Source attempt</strong><code>{dashboard.source_attempt_id}</code></p>
            </>
          )}
          {report === null ? null : <p><strong>Report attempt</strong><code>{report.report_attempt_id}</code></p>}
        </footer>
      </main>
    </div>
  );
}
