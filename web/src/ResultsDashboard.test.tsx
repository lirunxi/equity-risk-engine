import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { ResultsDashboard } from "./ResultsDashboard";
import {
  BACKTEST_ATTEMPT_ID,
  dashboardFixture,
  joinedDashboardFixture,
  partialJoinedDashboardFixture,
  RESULT_ATTEMPT_ID,
} from "./resultsTestFixture";
import type { DashboardResponse } from "./types";

function jsonResponse(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function requestPath(input: RequestInfo | URL): string {
  return typeof input === "string"
    ? input
    : input instanceof URL
      ? input.pathname
      : new URL(input.url).pathname;
}

function installFetch(
  handler: (path: string, init: RequestInit | undefined) => Response | Promise<Response>,
) {
  const mock = vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
    handler(requestPath(input), init),
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sealed results dashboard", () => {
  it("renders the fixed sections, server-formatted values, chart alternative, and M6 boundary", () => {
    const dashboard = dashboardFixture();
    render(<ResultsDashboard dashboard={dashboard} onExit={() => undefined} />);

    expect(screen.getByRole("heading", { name: "Your sealed risk snapshot" })).toHaveFocus();
    expect(screen.getByRole("complementary", { name: "Result sections" })).toBeVisible();
    const links = within(screen.getByRole("navigation")).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "Summary",
      "Portfolio",
      "Analysis overview",
      "Risk and model comparison",
      "Risk drivers",
      "Backtesting",
      "Data, methodology, and lineage",
    ]);
    expect(screen.getByText("$100,000.00")).toBeVisible();
    expect(screen.getByText("22.00%")).toBeVisible();
    expect(screen.getAllByText("8.40%").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("img", { name: /Model comparison of sealed 99% VaR/ })).toBeVisible();
    expect(screen.getByText("BACKTEST_EVIDENCE_NOT_YET_AVAILABLE")).toBeVisible();
    expect(screen.queryByText(/pass|proven|recommendation/i)).toBeNull();
  });

  it.each([
    ["COMPLETED", [], "Completed sealed result"],
    ["COMPLETED_WITH_WARNINGS", ["STALE_CACHE_WITH_CONSENT"], "Completed with warnings"],
    ["PARTIAL", ["TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"], "Partial sealed result"],
  ] as const)("keeps the %s result state visible", (status, warnings, label) => {
    const dashboard = dashboardFixture({
      status,
      success_headline_allowed: status !== "PARTIAL",
      persistent_warning_codes: [...warnings],
    });
    render(<ResultsDashboard dashboard={dashboard} onExit={() => undefined} />);
    expect(screen.getByText(label)).toBeVisible();
    if (status === "PARTIAL") {
      expect(screen.getByText(/No completion headline is shown/)).toBeVisible();
    }
    for (const warning of warnings) {
      expect(screen.getByText(warning)).toBeVisible();
    }
  });

  it("renders unavailable values as reasons and never as fabricated zeroes", () => {
    const dashboard = dashboardFixture();
    render(<ResultsDashboard dashboard={dashboard} onExit={() => undefined} />);
    expect(screen.getAllByText(/GOVERNED_TAXONOMY_UNAVAILABLE/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/METHOD_HORIZON_CELL_NOT_APPLICABLE/).length).toBeGreaterThan(0);
    expect(screen.queryByText("0.00%", { exact: true })).toBeNull();
  });

  it("binds report creation and download to the exact source/report attempts", async () => {
    const user = userEvent.setup();
    let reportBody: unknown;
    installFetch((path, init) => {
      if (path === "/api/v1/report-renders") {
        reportBody = JSON.parse(String(init?.body));
        return jsonResponse({
          schema_version: "REPORT_RENDER_RESPONSE_V1",
          source_attempt_id: RESULT_ATTEMPT_ID,
          report_calculation_id: `sha256-${"d".repeat(64)}`,
          report_attempt_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          status: "COMPLETED_WITH_WARNINGS",
          failure_code: null,
          download_path: "/api/v1/report-renders/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content",
        });
      }
      return jsonResponse({}, 404);
    });
    render(<ResultsDashboard dashboard={dashboardFixture()} onExit={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Prepare offline report" }));
    const download = await screen.findByRole("link", { name: "Download HTML report" });
    expect(download).toHaveAttribute(
      "href",
      "/api/v1/report-renders/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content",
    );
    expect(reportBody).toEqual({
      schema_version: "REPORT_RENDER_REQUEST_V1",
      attempt_id: RESULT_ATTEMPT_ID,
    });
    expect(screen.getByText("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")).toBeVisible();
  });

  it("rejects a report response naming another source attempt", async () => {
    const user = userEvent.setup();
    installFetch(() => jsonResponse({
      schema_version: "REPORT_RENDER_RESPONSE_V1",
      source_attempt_id: "123e4567-e89b-42d3-a456-426614174099",
      report_calculation_id: `sha256-${"d".repeat(64)}`,
      report_attempt_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      status: "COMPLETED",
      failure_code: null,
      download_path: "/api/v1/report-renders/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content",
    }));
    render(<ResultsDashboard dashboard={dashboardFixture()} onExit={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Prepare offline report" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Report unavailable");
    expect(screen.queryByRole("link", { name: "Download HTML report" })).toBeNull();
  });

  it("reloads exactly the fragment-named attempt without browser storage", async () => {
    window.history.replaceState(null, "", `/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);
    const dashboard = dashboardFixture();
    const fetchMock = installFetch((path) => {
      if (path === `/api/v1/attempts/${RESULT_ATTEMPT_ID}/dashboard`) {
        return jsonResponse(dashboard);
      }
      if (path === "/api/v1/provider-connections/tiingo") {
        return jsonResponse({
          schema_version: "TIINGO_CONNECTION_STATUS_RESPONSE_V1",
          provider_id: "TIINGO_EOD_V1",
          policy_version: "TIINGO_CREDENTIAL_CUSTODY_V1",
          state: "NOT_CONFIGURED",
          credential_available: false,
          persists_after_process_exit: false,
          secure_store_available: true,
          provider_verified: false,
          finding_codes: [],
        });
      }
      return jsonResponse({}, 404);
    });
    render(<App />);
    await screen.findByRole("heading", { name: "Your sealed risk snapshot" });
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/attempts/${RESULT_ATTEMPT_ID}/dashboard`,
      expect.objectContaining({ method: "GET" }),
    );
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);
  });

  it("clears an invalid reload fragment and presents a typed failure", async () => {
    window.history.replaceState(null, "", `/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);
    installFetch((path) => {
      if (path.includes("/dashboard")) {
        return jsonResponse({
          schema_version: "LOCAL_API_ERROR_V1",
          error_code: "DASHBOARD_PROJECTION_NOT_AVAILABLE",
          remediation_code: "SELECT_VALID_SEALED_ATTEMPT",
          field: "attempt_id",
          retryable: false,
        }, 409);
      }
      return jsonResponse({
        schema_version: "TIINGO_CONNECTION_STATUS_RESPONSE_V1",
        provider_id: "TIINGO_EOD_V1",
        policy_version: "TIINGO_CREDENTIAL_CUSTODY_V1",
        state: "NOT_CONFIGURED",
        credential_available: false,
        persists_after_process_exit: false,
        secure_store_available: true,
        provider_verified: false,
        finding_codes: [],
      });
    });
    render(<App />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(
      "DASHBOARD_PROJECTION_NOT_AVAILABLE · SELECT_VALID_SEALED_ATTEMPT",
    ));
    expect(window.location.hash).toBe("");
  });

  it("uses only API display strings for every public metric and table cell", () => {
    const dashboard = dashboardFixture();
    const sentinel = "SERVER-FORMATTED-SENTINEL";
    const overview = dashboard.sections[1];
    const portfolio = dashboard.sections[0];
    if (overview === undefined || portfolio === undefined) {
      throw new Error("fixture sections are unavailable");
    }
    const changed: DashboardResponse = {
      ...dashboard,
      sections: dashboard.sections.map((section, index) => {
        if (index === 1) {
          const firstMetric = section.metrics[0];
          if (firstMetric === undefined) throw new Error("fixture metric is unavailable");
          return {
            ...section,
            metrics: [{ ...firstMetric, value: { ...firstMetric.value, display_value: sentinel } }, ...section.metrics.slice(1)],
          };
        }
        if (index === 0) {
          const firstTable = section.tables[0];
          const firstRow = firstTable?.rows[0];
          const firstCell = firstRow?.cells[0];
          if (firstTable === undefined || firstRow === undefined || firstCell === undefined) {
            throw new Error("fixture table is unavailable");
          }
          return {
            ...section,
            tables: [{
              ...firstTable,
              rows: [{
                ...firstRow,
                cells: [{ ...firstCell, value: { ...firstCell.value, display_value: `${sentinel}-CELL` } }, ...firstRow.cells.slice(1)],
              }, ...firstTable.rows.slice(1)],
            }],
          };
        }
        return section;
      }),
    };
    render(<ResultsDashboard dashboard={changed} onExit={() => undefined} />);
    expect(screen.getByText(sentinel)).toBeVisible();
    expect(screen.getByText(`${sentinel}-CELL`)).toBeVisible();
    expect(document.body.textContent).not.toContain(String(overview.metrics[0]?.value.raw_value));
    expect(portfolio.tables[0]?.rows[0]?.cells[0]?.value.raw_value).toBe("AAPL");
  });

  it("renders the V2 joined response with nine blocks, ten cohorts, and bounded trace disclosure", () => {
    render(<ResultsDashboard dashboard={joinedDashboardFixture()} onExit={() => undefined} />);

    expect(screen.getByRole("heading", { name: "Your joined risk and backtest snapshot" })).toHaveFocus();
    for (const heading of [
      "Evidence summary",
      "Schedule completeness",
      "Primary calibration screens",
      "Model score comparisons",
      "Rolling 60- and 250-session timelines",
      "Market-regime diagnostics",
      "Ten-session staggered cohorts",
      "Missing and failed origins",
      "Backtest lineage",
    ]) {
      expect(screen.getByRole("heading", { name: heading })).toBeVisible();
    }
    for (let cohort = 0; cohort < 10; cohort += 1) {
      expect(screen.getByRole("rowheader", { name: `Cohort ${String(cohort)}` })).toBeVisible();
    }
    expect(screen.getByRole("columnheader", { name: "Confidence" })).toBeVisible();
    expect(screen.getAllByText((_, element) => element?.textContent === "Stored points: 140")).toHaveLength(2);
    expect(screen.getAllByText((_, element) => element?.textContent === "Latest points shown: 3")).toHaveLength(2);
    expect(screen.getAllByText(/Earlier stored points are omitted/)).toHaveLength(2);
    expect(screen.getByText(BACKTEST_ATTEMPT_ID)).toBeVisible();
    expect(screen.getAllByText("No evidence of miscalibration in this evaluation").length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/\b(pass|safe|accurate|proven|recommendation)\b/i);
  });

  it("keeps V2 partial status, warnings, and unavailable evidence persistently visible", () => {
    render(<ResultsDashboard dashboard={partialJoinedDashboardFixture()} onExit={() => undefined} />);

    expect(screen.getByText("Partial sealed result")).toBeVisible();
    expect(screen.getByText(/No completion headline is shown/)).toBeVisible();
    expect(screen.getByText("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE")).toBeVisible();
    expect(screen.getByText("PAIRED_SCORE_EVIDENCE_INCOMPLETE")).toBeVisible();
    expect(screen.getAllByText("Not enough evidence to assess calibration").length).toBeGreaterThan(0);
  });
});
