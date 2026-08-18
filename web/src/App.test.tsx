import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import {
  BACKTEST_ATTEMPT_ID,
  joinedDashboardFixture,
} from "./resultsTestFixture";
import type {
  CredentialStatus,
  ResolvedPortfolioIntent,
  WorkflowResponse,
} from "./types";

const SOURCE_ID = `sha256-${"a".repeat(64)}`;
const RESOLVED_ID = `sha256-${"b".repeat(64)}`;
const SNAPSHOT_ID = `sha256-${"c".repeat(64)}`;

const NOT_CONFIGURED: CredentialStatus = {
  schema_version: "TIINGO_CONNECTION_STATUS_RESPONSE_V1",
  provider_id: "TIINGO_EOD_V1",
  policy_version: "TIINGO_CREDENTIAL_CUSTODY_V1",
  state: "NOT_CONFIGURED",
  credential_available: false,
  persists_after_process_exit: false,
  secure_store_available: true,
  provider_verified: false,
  finding_codes: [],
};

const SESSION_CONFIGURED: CredentialStatus = {
  ...NOT_CONFIGURED,
  state: "CONFIGURED_SESSION_ONLY",
  credential_available: true,
};

const RESOLVED: ResolvedPortfolioIntent = {
  schema_version: "RESOLVED_PORTFOLIO_INTENT_RESPONSE_V1",
  resolved_intent_id: RESOLVED_ID,
  source_intent_id: SOURCE_ID,
  provider_id: "OPENFIGI_V1",
  provider_policy_id: "OPENFIGI_TIINGO_COMMON_STOCK_V1",
  resolution_policy_version: "OPENFIGI_COMMON_STOCK_RESOLUTION_V1",
  portfolio_amount: "100000",
  holdings: [
    {
      entered_ticker: "AAPL",
      lookup_ticker: "AAPL",
      weight: "0.6",
      allocation_amount: "60000",
      security_id: "BBG000B9XRY4",
      provider_resolution_id: "resolution-aapl",
      provider_symbol: "AAPL",
      security_name: "Apple Inc.",
      exchange: "NASDAQ",
      currency: "USD",
      instrument_type: "EQUITY",
      active: true,
      effective_from: "2026-01-01",
      effective_to: "2026-12-31",
      finding_codes: [],
    },
    {
      entered_ticker: "MSFT",
      lookup_ticker: "MSFT",
      weight: "0.4",
      allocation_amount: "40000",
      security_id: "BBG000BPH459",
      provider_resolution_id: "resolution-msft",
      provider_symbol: "MSFT",
      security_name: "Microsoft Corporation",
      exchange: "NASDAQ",
      currency: "USD",
      instrument_type: "EQUITY",
      active: true,
      effective_from: "2026-01-01",
      effective_to: "2026-12-31",
      finding_codes: [],
    },
  ],
};

function workflow(overrides: Partial<WorkflowResponse> = {}): WorkflowResponse {
  return {
    schema_version: "ANALYSIS_WORKFLOW_RESPONSE_V1",
    workflow_id: "workflow-1",
    resolved_intent_id: RESOLVED_ID,
    retry_of_workflow_id: null,
    state: "ACQUIRING",
    progress_percent: 30,
    outcome: null,
    outcome_code: null,
    terminal_at: null,
    result_attempt_ids: [],
    child_attempts: [],
    pending_stale_cache: null,
    stale_cache_consent_snapshot_id: null,
    terminal_failure: null,
    ...overrides,
  };
}

function jsonResponse(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function requestPath(input: RequestInfo | URL): string {
  return typeof input === "string" ? input : input instanceof URL ? input.pathname : new URL(input.url).pathname;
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

async function enterPortfolio(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Portfolio amount (USD)"), "100000");
  await user.type(screen.getByLabelText("Ticker 1"), "AAPL");
  await user.type(screen.getByLabelText("Weight 1"), "60");
  await user.click(screen.getByRole("button", { name: "Add another holding" }));
  await user.type(screen.getByLabelText("Ticker 2"), "MSFT");
  await user.type(screen.getByLabelText("Weight 2"), "40");
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", window.location.pathname);
});

describe("dashboard input flow", () => {
  it("rejects a multibyte response that is under the code-point limit but over the UTF-8 limit", async () => {
    const text = JSON.stringify({ padding: "😀".repeat(131_100) });
    expect([...text].length).toBeLessThan(512 * 1024);
    expect(new TextEncoder().encode(text).byteLength).toBeGreaterThan(512 * 1024);
    installFetch(() => new Response(text, { status: 200 }));

    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The local dashboard could not complete this request. Reload and try again.",
    );
  });

  it("presents the accepted provider, portfolio, and combined review stages", async () => {
    installFetch(() => jsonResponse(NOT_CONFIGURED));
    render(<App />);
    await screen.findByText("not configured");

    const stages = within(
      screen.getByRole("list", { name: "Analysis setup stages" }),
    ).getAllByRole("listitem");
    expect(stages.map((stage) => stage.textContent)).toEqual([
      "1 Provider connection",
      "2 Portfolio entry",
      "3 Resolved input & workflow review",
    ]);
    expect(screen.getByRole("heading", { name: "Provider connection" })).toBeVisible();
    expect(screen.getByText("Stage 2")).toBeVisible();
  });

  it("focuses a linked summary and does not submit invalid input", async () => {
    const user = userEvent.setup();
    const fetchMock = installFetch(() => jsonResponse(NOT_CONFIGURED));
    render(<App />);
    await screen.findByText("not configured");

    await user.click(screen.getByRole("button", { name: "Review resolved listings" }));

    const alert = screen.getByRole("alert");
    expect(alert).toHaveFocus();
    expect(within(alert).getByRole("link", { name: /positive USD amount/ })).toHaveAttribute(
      "href",
      "#portfolio-amount",
    );
    expect(screen.getByText("0%")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("keeps the credential uncontrolled, clears it, and sends only the CSRF-protected request", async () => {
    const user = userEvent.setup();
    let savedBody: unknown;
    let savedCsrfHeader = "";
    let removalCsrfHeader = "";
    installFetch((path, init) => {
      if (path.endsWith("/credential") && init?.method === "PUT") {
        savedBody = JSON.parse(String(init?.body));
        savedCsrfHeader = new Headers(init?.headers).get("X-Equity-Risk-CSRF") ?? "";
        return jsonResponse(SESSION_CONFIGURED);
      }
      if (path.endsWith("/credential") && init?.method === "DELETE") {
        removalCsrfHeader = new Headers(init.headers).get("X-Equity-Risk-CSRF") ?? "";
        return jsonResponse(NOT_CONFIGURED);
      }
      return jsonResponse(NOT_CONFIGURED);
    });
    render(<App />);
    await screen.findByText("not configured");

    const credential = screen.getByLabelText("Tiingo credential");
    await user.type(credential, "secret-that-must-disappear");
    await user.click(screen.getByRole("button", { name: "Update connection" }));

    await screen.findByText("configured session only");
    expect(credential).toHaveValue("");
    expect(savedBody).toEqual({
      schema_version: "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
      credential: "secret-that-must-disappear",
      persist_to_os_store: false,
    });
    expect(savedCsrfHeader).toBe("synthetic-m2-008-csrf-value-0001");
    expect(document.body).not.toHaveTextContent("secret-that-must-disappear");
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);

    document.querySelector<HTMLMetaElement>('meta[name="equity-risk-csrf"]')?.setAttribute(
      "content",
      "tampered-after-bootstrap-value-00000001",
    );
    await user.click(screen.getByRole("button", { name: "Remove credential" }));
    await screen.findByText("not configured");
    expect(removalCsrfHeader).toBe("synthetic-m2-008-csrf-value-0001");
  });

  it("sends exact weights, displays server-authoritative allocations, and invalidates review on edit", async () => {
    const user = userEvent.setup();
    let resolutionBody: unknown;
    installFetch((path, init) => {
      if (path === "/api/v1/portfolio-intents:resolve") {
        resolutionBody = JSON.parse(String(init?.body));
        return jsonResponse(RESOLVED);
      }
      return jsonResponse(NOT_CONFIGURED);
    });
    render(<App />);
    await screen.findByText("not configured");
    await enterPortfolio(user);
    await user.click(screen.getByRole("button", { name: "Review resolved listings" }));

    await screen.findByText("Apple Inc.");
    expect(resolutionBody).toEqual({
      schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1",
      portfolio_amount: "100000",
      holdings: [
        { ticker: "AAPL", weight: "0.6" },
        { ticker: "MSFT", weight: "0.4" },
      ],
    });
    expect(screen.getByText("$60,000")).toBeInTheDocument();
    expect(screen.getByText("$40,000")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Edit portfolio" }));
    expect(screen.queryByRole("heading", { name: "Review resolved listings" })).toBeNull();
    expect(screen.getByLabelText("Portfolio amount (USD)")).toHaveFocus();
  });

  it.each(["holdings.0.ticker", "holdings[0].ticker"])(
    "presents a %s server error in the summary and inline at its control",
    async (field) => {
      const user = userEvent.setup();
      installFetch((path) => {
        if (path === "/api/v1/portfolio-intents:resolve") {
          return jsonResponse(
            {
              schema_version: "LOCAL_API_ERROR_V1",
              error_code: "RESOLUTION_NOT_FOUND",
              remediation_code: "CHECK_TICKER",
              field,
              retryable: false,
            },
            409,
          );
        }
        return jsonResponse(NOT_CONFIGURED);
      });
      render(<App />);
      await screen.findByText("not configured");
      await user.type(screen.getByLabelText("Portfolio amount (USD)"), "100000");
      await user.type(screen.getByLabelText("Ticker 1"), "UNKNOWN");
      await user.type(screen.getByLabelText("Weight 1"), "100");
      await user.click(screen.getByRole("button", { name: "Review resolved listings" }));

      const alert = await screen.findByRole("alert");
      expect(alert).toHaveFocus();
      expect(
        within(alert).getByRole("link", { name: /No supported listing/ }),
      ).toHaveAttribute("href", "#holding-0-ticker");
      expect(within(alert).getByText("RESOLUTION_NOT_FOUND · CHECK_TICKER")).toBeVisible();
      const ticker = screen.getByLabelText("Ticker 1");
      expect(ticker).toHaveAttribute("aria-invalid", "true");
      expect(ticker).toHaveAttribute("aria-describedby", "holding-0-ticker-error");
      expect(document.getElementById("holding-0-ticker-error")).toHaveTextContent(
        "No supported listing was found for this ticker.",
      );
    },
  );

  it("opens the exact sealed risk and backtest dashboard after one Run action", async () => {
    const user = userEvent.setup();
    const joined = joinedDashboardFixture();
    installFetch((path) => {
      if (path === "/api/v1/portfolio-intents:resolve") {
        return jsonResponse(RESOLVED);
      }
      if (path === "/api/v1/analysis-workflows") {
        return jsonResponse(
          workflow({
            state: "RENDERING",
            progress_percent: 100,
            outcome: "COMPLETED",
            outcome_code: "ANALYSIS_COMPLETED",
            terminal_at: "2026-08-15T12:00:00-04:00",
            result_attempt_ids: [BACKTEST_ATTEMPT_ID],
          }),
        );
      }
      if (path === `/api/v1/attempts/${BACKTEST_ATTEMPT_ID}/dashboard`) {
        return jsonResponse(joined);
      }
      return jsonResponse(NOT_CONFIGURED);
    });
    render(<App />);
    await screen.findByText("not configured");
    await enterPortfolio(user);
    await user.click(screen.getByRole("button", { name: "Review resolved listings" }));
    await screen.findByText("Apple Inc.");
    await user.click(screen.getByLabelText(/I reviewed each company/));
    await user.click(screen.getByRole("button", { name: "Run risk analysis" }));

    expect(
      await screen.findByRole(
        "heading",
        { name: "Your joined risk and backtest snapshot" },
        { timeout: 3000 },
      ),
    ).toHaveFocus();
    expect(window.location.hash).toBe(`#attempt=${BACKTEST_ATTEMPT_ID}`);
  });

  it("polls an active workflow and opens its exact terminal dashboard automatically", async () => {
    const user = userEvent.setup();
    const joined = joinedDashboardFixture();
    let readCount = 0;
    installFetch((path) => {
      if (path === "/api/v1/portfolio-intents:resolve") {
        return jsonResponse(RESOLVED);
      }
      if (path === "/api/v1/analysis-workflows") {
        return jsonResponse(workflow({ state: "VALIDATING", progress_percent: 0 }));
      }
      if (path === "/api/v1/analysis-workflows/workflow-1") {
        readCount += 1;
        return jsonResponse(
          readCount === 1
            ? workflow({ state: "BACKTESTING", progress_percent: 55 })
            : workflow({
                state: "RENDERING",
                progress_percent: 99,
                outcome: "COMPLETED_WITH_WARNINGS",
                terminal_at: "2026-08-15T12:00:00-04:00",
                result_attempt_ids: [BACKTEST_ATTEMPT_ID],
              }),
        );
      }
      if (path === `/api/v1/attempts/${BACKTEST_ATTEMPT_ID}/dashboard`) {
        return jsonResponse(joined);
      }
      return jsonResponse(NOT_CONFIGURED);
    });
    render(<App />);
    await screen.findByText("not configured");
    await enterPortfolio(user);
    await user.click(screen.getByRole("button", { name: "Review resolved listings" }));
    await screen.findByText("Apple Inc.");
    await user.click(screen.getByLabelText(/I reviewed each company/));
    await user.click(screen.getByRole("button", { name: "Run risk analysis" }));

    expect(
      await screen.findByRole(
        "heading",
        { name: "Your joined risk and backtest snapshot" },
        { timeout: 3000 },
      ),
    ).toHaveFocus();
    expect(readCount).toBe(2);
  });

  it("binds stale consent, cancellation, and retry to exact workflow identities", async () => {
    const user = userEvent.setup();
    const unsafeCalls: Array<{ path: string; body: unknown }> = [];
    const refreshPaths: string[] = [];
    let startCount = 0;
    const stale = workflow({
      state: "AWAITING_STALE_CACHE_CONSENT",
      progress_percent: 40,
      pending_stale_cache: {
        snapshot_id: SNAPSHOT_ID,
        snapshot_session_date: "2026-08-05",
        latest_finalized_session_date: "2026-08-08",
        completed_session_age: 3,
        calendar_day_age: 3,
        consent_expires_at: "2026-08-10T00:00:00-04:00",
        provider_policy_id: "TIINGO_EOD_V1",
        fresh_failure_attempt_id: "fresh-attempt-1",
        fresh_failure_code: "PROVIDER_TIMEOUT",
        fresh_failure_remediation_code: "RETRY_OR_USE_ELIGIBLE_CACHE",
      },
    });
    installFetch((path, init) => {
      if (path === "/api/v1/portfolio-intents:resolve") {
        return jsonResponse(RESOLVED);
      }
      if (path === "/api/v1/analysis-workflows") {
        startCount += 1;
        unsafeCalls.push({ path, body: JSON.parse(String(init?.body)) });
        return jsonResponse(startCount === 1 ? stale : workflow({ workflow_id: "workflow-2", retry_of_workflow_id: "workflow-1" }));
      }
      if (path === "/api/v1/analysis-workflows/workflow-1") {
        refreshPaths.push(path);
        return jsonResponse(stale);
      }
      if (path.endsWith(":use-stale-cache")) {
        unsafeCalls.push({ path, body: JSON.parse(String(init?.body)) });
        return jsonResponse(workflow({ stale_cache_consent_snapshot_id: SNAPSHOT_ID }));
      }
      if (path.endsWith(":cancel")) {
        unsafeCalls.push({ path, body: JSON.parse(String(init?.body)) });
        return jsonResponse(
          workflow({
            outcome: "CANCELLED",
            outcome_code: "USER_CANCELLED",
            terminal_at: "2026-08-09T10:00:00-04:00",
          }),
        );
      }
      return jsonResponse(NOT_CONFIGURED);
    });
    render(<App />);
    await screen.findByText("not configured");
    await enterPortfolio(user);
    await user.click(screen.getByRole("button", { name: "Review resolved listings" }));
    await screen.findByText("Apple Inc.");
    await user.click(screen.getByLabelText(/I reviewed each company/));
    await user.click(screen.getByRole("button", { name: "Run risk analysis" }));

    await screen.findByText(/one cached snapshot is eligible/);
    await user.click(screen.getByRole("button", { name: "Refresh status" }));
    await waitFor(() =>
      expect(refreshPaths).toEqual(["/api/v1/analysis-workflows/workflow-1"]),
    );
    expect(screen.getByText(SNAPSHOT_ID)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use this exact cached snapshot" }));
    await screen.findByText("Acquiring market data");
    await user.click(screen.getByRole("button", { name: "Cancel workflow" }));
    await screen.findByText("cancelled");
    await user.click(screen.getByRole("button", { name: "Retry as a new workflow" }));
    await waitFor(() => expect(screen.getByText("workflow-2")).toBeInTheDocument());

    expect(unsafeCalls).toEqual([
      {
        path: "/api/v1/analysis-workflows",
        body: {
          schema_version: "ANALYSIS_WORKFLOW_START_REQUEST_V1",
          resolved_intent_id: RESOLVED_ID,
          retry_of_workflow_id: null,
        },
      },
      {
        path: "/api/v1/analysis-workflows/workflow-1:use-stale-cache",
        body: { schema_version: "STALE_CACHE_CONSENT_REQUEST_V1", snapshot_id: SNAPSHOT_ID },
      },
      {
        path: "/api/v1/analysis-workflows/workflow-1:cancel",
        body: { schema_version: "WORKFLOW_CANCEL_REQUEST_V1" },
      },
      {
        path: "/api/v1/analysis-workflows",
        body: {
          schema_version: "ANALYSIS_WORKFLOW_START_REQUEST_V1",
          resolved_intent_id: RESOLVED_ID,
          retry_of_workflow_id: "workflow-1",
        },
      },
    ]);
    expect(screen.getByText(/No compatible sealed result is attached yet/)).toBeInTheDocument();
  });

  it("recovers an active workflow from its non-secret URL identity after reload", async () => {
    window.history.replaceState(null, "", "#workflow=workflow-reload-active");
    const active = workflow({
      workflow_id: "workflow-reload-active",
      state: "BACKTESTING",
      progress_percent: 55,
    });
    const paths: string[] = [];
    installFetch((path) => {
      paths.push(path);
      if (path === "/api/v1/analysis-workflows/workflow-reload-active") {
        return jsonResponse(active);
      }
      return jsonResponse(NOT_CONFIGURED);
    });

    render(<App />);

    expect(await screen.findByText("Running backtests")).toBeVisible();
    expect(screen.getByText("workflow-reload-active")).toBeVisible();
    expect(window.location.hash).toBe("#workflow=workflow-reload-active");
    expect(paths).toContain("/api/v1/analysis-workflows/workflow-reload-active");
  });

  it("recovers an exact pending stale-cache decision after reload", async () => {
    window.history.replaceState(null, "", "#workflow=workflow-reload-stale");
    const stale = workflow({
      workflow_id: "workflow-reload-stale",
      state: "AWAITING_STALE_CACHE_CONSENT",
      progress_percent: 15,
      pending_stale_cache: {
        snapshot_id: SNAPSHOT_ID,
        snapshot_session_date: "2026-08-05",
        latest_finalized_session_date: "2026-08-08",
        completed_session_age: 3,
        calendar_day_age: 3,
        consent_expires_at: "2026-08-10T00:00:00-04:00",
        provider_policy_id: "TIINGO_EOD_V1",
        fresh_failure_attempt_id: "fresh-attempt-reload",
        fresh_failure_code: "PROVIDER_NETWORK_UNAVAILABLE",
        fresh_failure_remediation_code: "CHECK_NETWORK_AND_RETRY",
      },
    });
    installFetch((path) =>
      jsonResponse(
        path === "/api/v1/analysis-workflows/workflow-reload-stale"
          ? stale
          : NOT_CONFIGURED,
      ),
    );

    render(<App />);

    expect(await screen.findByText(/one cached snapshot is eligible/)).toBeVisible();
    expect(screen.getByText(SNAPSHOT_ID)).toBeVisible();
    expect(screen.getByRole("button", { name: "Use this exact cached snapshot" })).toBeEnabled();
  });

  it("presents an asynchronous provider failure with safe actionable details", async () => {
    window.history.replaceState(null, "", "#workflow=workflow-failed");
    const failed = workflow({
      workflow_id: "workflow-failed",
      state: "ACQUIRING",
      outcome: "FAILED",
      outcome_code: "PROVIDER_NETWORK_UNAVAILABLE",
      terminal_at: "2026-08-16T18:00:00Z",
      terminal_failure: {
        schema_version: "LOCAL_API_ERROR_V1",
        error_code: "PROVIDER_NETWORK_UNAVAILABLE",
        remediation_code: "CHECK_NETWORK_AND_RETRY",
        field: "provider.tiingo_prices",
        retryable: true,
      },
    });
    installFetch((path) =>
      jsonResponse(
        path === "/api/v1/analysis-workflows/workflow-failed"
          ? failed
          : NOT_CONFIGURED,
      ),
    );

    render(<App />);

    expect(
      await screen.findByRole("heading", {
        name: "The analysis did not produce a result",
      }),
    ).toBeVisible();
    expect(screen.getByText(/Tiingo prices and corporate actions:/)).toBeVisible();
    expect(screen.getByText("PROVIDER_NETWORK_UNAVAILABLE")).toBeVisible();
    expect(screen.getByText("CHECK_NETWORK_AND_RETRY")).toBeVisible();
    expect(screen.getByText("Available")).toBeVisible();
  });
});
