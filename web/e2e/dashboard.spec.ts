import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Request } from "@playwright/test";

import {
  BACKTEST_ATTEMPT_ID,
  dashboardFixture,
  dashboardFixture100Positions,
  joinedDashboardFixture,
  partialJoinedDashboardFixture,
  RESULT_ATTEMPT_ID,
} from "../src/resultsTestFixture";
import type { AnyDashboardResponse } from "../src/types";

const SOURCE_ID = `sha256-${"a".repeat(64)}`;
const RESOLVED_ID = `sha256-${"b".repeat(64)}`;
const SNAPSHOT_ID = `sha256-${"c".repeat(64)}`;
const CSRF_TOKEN = "browser-test-csrf-token-0000000000000001";
const REPORT_ATTEMPT_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";

const credentialStatus = {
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

const resolvedPortfolio = {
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

function workflow(overrides: Record<string, unknown> = {}) {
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

interface CapturedCall {
  path: string;
  method: string;
  body: unknown;
  csrf: string | undefined;
}

async function capture(request: Request): Promise<CapturedCall> {
  return {
    path: new URL(request.url()).pathname,
    method: request.method(),
    body: request.postData() === null ? null : request.postDataJSON(),
    csrf: request.headers()["x-equity-risk-csrf"],
  };
}

async function installCoreApi(page: Page, calls: CapturedCall[]) {
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const call = await capture(request);
    calls.push(call);
    if (call.path === "/api/v1/provider-connections/tiingo" && call.method === "GET") {
      await route.fulfill({ json: credentialStatus });
      return;
    }
    if (call.path.endsWith("/credential") && call.method === "PUT") {
      await route.fulfill({
        json: {
          ...credentialStatus,
          state: "CONFIGURED_SESSION_ONLY",
          credential_available: true,
        },
      });
      return;
    }
    if (call.path === "/api/v1/portfolio-intents:resolve") {
      await route.fulfill({ json: resolvedPortfolio });
      return;
    }
    if (call.path === "/api/v1/analysis-workflows") {
      await route.fulfill({ json: workflow() });
      return;
    }
    await route.fulfill({ status: 404, json: {} });
  });
}

async function installResultApi(
  page: Page,
  calls: CapturedCall[],
  dashboard: AnyDashboardResponse = dashboardFixture(),
) {
  const dashboardAttemptId = dashboard.schema_version === "DASHBOARD_RESPONSE_V1"
    ? dashboard.source_attempt_id
    : dashboard.backtest_attempt_id;
  await page.route("**/api/v1/**", async (route) => {
    const call = await capture(route.request());
    calls.push(call);
    if (
      call.path === `/api/v1/attempts/${dashboardAttemptId}/dashboard` &&
      call.method === "GET"
    ) {
      await route.fulfill({ json: dashboard });
      return;
    }
    if (call.path === "/api/v1/provider-connections/tiingo" && call.method === "GET") {
      await route.fulfill({ json: credentialStatus });
      return;
    }
    if (call.path === "/api/v1/report-renders" && call.method === "POST") {
      await route.fulfill({
        json: {
          schema_version: "REPORT_RENDER_RESPONSE_V1",
          source_attempt_id: dashboardAttemptId,
          report_calculation_id: `sha256-${"d".repeat(64)}`,
          report_attempt_id: REPORT_ATTEMPT_ID,
          status: "COMPLETED_WITH_WARNINGS",
          failure_code: null,
          download_path: `/api/v1/report-renders/${REPORT_ATTEMPT_ID}/content`,
        },
      });
      return;
    }
    await route.fulfill({ status: 404, json: {} });
  });
}

async function enterResolvedPortfolio(page: Page) {
  await page.getByLabel("Portfolio amount (USD)").fill("100000");
  await page.getByLabel("Ticker 1").fill("AAPL");
  await page.getByLabel("Weight 1").fill("60");
  await page.getByRole("button", { name: "Add another holding" }).click();
  await page.getByLabel("Ticker 2").fill("MSFT");
  await page.getByLabel("Weight 2").fill("40");
  await page.getByRole("button", { name: "Review resolved listings" }).click();
  await expect(page.getByRole("heading", { name: "Review resolved listings" })).toBeVisible();
}

test("completes the protected portfolio setup without browser persistence", async ({ page }) => {
  const calls: CapturedCall[] = [];
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));
  await installCoreApi(page, calls);
  await page.goto("/");

  const credential = page.getByLabel("Tiingo credential");
  await credential.fill("browser-secret-that-must-disappear");
  await page.getByRole("button", { name: "Update connection" }).click();
  await expect(credential).toHaveValue("");

  await enterResolvedPortfolio(page);
  await expect(page.getByText("Apple Inc.")).toBeVisible();
  await expect(page.getByText("$60,000")).toBeVisible();
  await page.getByLabel(/I reviewed each company/).check();
  await page.getByRole("button", { name: "Run risk analysis" }).click();
  await expect(page.getByRole("heading", { name: "Analysis workflow" })).toBeVisible();
  await expect(page.getByText("No compatible sealed result is attached yet")).toBeVisible();

  const credentialCall = calls.find((call) => call.path.endsWith("/credential"));
  const resolutionCall = calls.find(
    (call) => call.path === "/api/v1/portfolio-intents:resolve",
  );
  expect(credentialCall).toEqual({
    path: "/api/v1/provider-connections/tiingo/credential",
    method: "PUT",
    body: {
      schema_version: "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
      credential: "browser-secret-that-must-disappear",
      persist_to_os_store: false,
    },
    csrf: CSRF_TOKEN,
  });
  expect(resolutionCall?.body).toEqual({
    schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1",
    portfolio_amount: "100000",
    holdings: [
      { ticker: "AAPL", weight: "0.6" },
      { ticker: "MSFT", weight: "0.4" },
    ],
  });
  expect(
    await page.evaluate(async () => ({
      localStorageEntries: localStorage.length,
      sessionStorageEntries: sessionStorage.length,
      indexedDatabases: (await indexedDB.databases()).map((database) => database.name),
      cacheNames: await caches.keys(),
      serviceWorkerScopes: (await navigator.serviceWorker.getRegistrations()).map(
        (registration) => registration.scope,
      ),
    })),
  ).toEqual({
    localStorageEntries: 0,
    sessionStorageEntries: 0,
    indexedDatabases: [],
    cacheNames: [],
    serviceWorkerScopes: [],
  });
  expect(await page.locator("body").textContent()).not.toContain(
    "browser-secret-that-must-disappear",
  );
  expect([...origins]).toEqual(["http://127.0.0.1:4173"]);

  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("supports keyboard error recovery and a 320-pixel reduced-motion viewport", async ({
  page,
  browserName,
}) => {
  const calls: CapturedCall[] = [];
  await installCoreApi(page, calls);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/");
  await expect(page.getByText("not configured", { exact: true })).toBeVisible();

  const focusNavigationKey =
    browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
  await page.keyboard.press(focusNavigationKey);
  await expect(page.getByRole("link", { name: "Skip to portfolio setup" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#main-content$/);

  for (const control of [
    page.getByLabel("Tiingo credential"),
    page.getByLabel(/Save in this computer/),
    page.getByRole("button", { name: "Update connection" }),
    page.getByLabel("Portfolio amount (USD)"),
    page.getByLabel("Ticker 1"),
    page.getByLabel("Weight 1"),
    page.getByRole("button", { name: "Add another holding" }),
    page.getByRole("button", { name: "Review resolved listings" }),
  ]) {
    await page.keyboard.press(focusNavigationKey);
    await expect(control).toBeFocused();
  }
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toBeFocused();
  await expect(page.getByRole("link", { name: /positive USD amount/ })).toHaveAttribute(
    "href",
    "#portfolio-amount",
  );

  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  expect(
    await page.locator(".surface").first().evaluate((element) => {
      const duration = getComputedStyle(element).transitionDuration;
      const milliseconds = duration.endsWith("ms")
        ? Number.parseFloat(duration)
        : Number.parseFloat(duration) * 1_000;
      return milliseconds <= 0.01;
    }),
  ).toBe(true);
  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("requires exact stale-cache consent and preserves cancel/retry lineage", async ({ page }) => {
  const calls: CapturedCall[] = [];
  let workflowStarts = 0;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const call = await capture(request);
    calls.push(call);
    if (call.path === "/api/v1/provider-connections/tiingo") {
      await route.fulfill({ json: credentialStatus });
      return;
    }
    if (call.path === "/api/v1/portfolio-intents:resolve") {
      await route.fulfill({ json: resolvedPortfolio });
      return;
    }
    if (call.path === "/api/v1/analysis-workflows") {
      workflowStarts += 1;
      await route.fulfill({
        json:
          workflowStarts === 1
            ? workflow({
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
              })
            : workflow({ workflow_id: "workflow-2", retry_of_workflow_id: "workflow-1" }),
      });
      return;
    }
    if (call.path.endsWith(":use-stale-cache")) {
      await route.fulfill({ json: workflow({ stale_cache_consent_snapshot_id: SNAPSHOT_ID }) });
      return;
    }
    if (call.path.endsWith(":cancel")) {
      await route.fulfill({
        json: workflow({
          outcome: "CANCELLED",
          outcome_code: "USER_CANCELLED",
          terminal_at: "2026-08-09T10:00:00-04:00",
        }),
      });
      return;
    }
    await route.fulfill({ status: 404, json: {} });
  });
  await page.goto("/");
  await enterResolvedPortfolio(page);
  await page.getByLabel(/I reviewed each company/).check();
  await page.getByRole("button", { name: "Run risk analysis" }).click();
  await expect(page.getByText(SNAPSHOT_ID)).toBeVisible();
  await page.getByRole("button", { name: "Use this exact cached snapshot" }).click();
  await page.getByRole("button", { name: "Cancel workflow" }).click();
  await page.getByRole("button", { name: "Retry as a new workflow" }).click();
  await expect(page.getByText("workflow-2")).toBeVisible();

  expect(calls.filter((call) => call.method === "POST").map(({ path, body }) => ({ path, body }))).toEqual([
    {
      path: "/api/v1/portfolio-intents:resolve",
      body: {
        schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1",
        portfolio_amount: "100000",
        holdings: [
          { ticker: "AAPL", weight: "0.6" },
          { ticker: "MSFT", weight: "0.4" },
        ],
      },
    },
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
});

test("recovers active workflow and exact stale consent after a page reload", async ({ page }) => {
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
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/analysis-workflows/workflow-reload-active") {
      await route.fulfill({
        json: workflow({
          workflow_id: "workflow-reload-active",
          state: "BACKTESTING",
          progress_percent: 55,
        }),
      });
      return;
    }
    if (path === "/api/v1/analysis-workflows/workflow-reload-stale") {
      await route.fulfill({ json: stale });
      return;
    }
    await route.fulfill({ json: credentialStatus });
  });

  await page.goto("/#workflow=workflow-reload-active");
  await expect(page.getByText("Running backtests")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Running backtests")).toBeVisible();
  await expect(page).toHaveURL(/#workflow=workflow-reload-active$/);

  await page.goto("/#workflow=workflow-reload-stale");
  await page.reload();
  await expect(page.getByText(/one cached snapshot is eligible/)).toBeVisible();
  await expect(page.getByText(SNAPSHOT_ID)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Use this exact cached snapshot" }),
  ).toBeEnabled();
});

test("presents a safe asynchronous provider diagnosis in the browser", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/analysis-workflows/workflow-failed") {
      await route.fulfill({
        json: workflow({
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
        }),
      });
      return;
    }
    await route.fulfill({ json: credentialStatus });
  });

  await page.goto("/#workflow=workflow-failed");
  await expect(
    page.getByRole("heading", { name: "The analysis did not produce a result" }),
  ).toBeVisible();
  await expect(page.getByText(/Tiingo prices and corporate actions:/)).toBeVisible();
  await expect(page.getByText("PROVIDER_NETWORK_UNAVAILABLE")).toBeVisible();
  await expect(page.getByText("CHECK_NETWORK_AND_RETRY")).toBeVisible();
  await expect(page.getByText("Available", { exact: true })).toBeVisible();
});

test("preserves the V1 exact sealed result with accessible equivalent views and report identity", async ({
  page,
}) => {
  const calls: CapturedCall[] = [];
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));
  await installResultApi(page, calls);
  await page.goto(`/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);

  const heading = page.getByRole("heading", { name: "Your sealed risk snapshot" });
  await expect(heading).toBeVisible();
  await expect(heading).toBeFocused();
  await expect(page.getByText("Completed with warnings")).toBeVisible();
  await expect(page.getByText("STALE_CACHE_WITH_CONSENT")).toBeVisible();
  await expect(page.getByRole("img", { name: /Model comparison of sealed 99% VaR/ })).toBeVisible();
  await expect(
    page.locator(".comparison-figure figcaption span").getByText(
      "The comparison table contains the same sealed values.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: /Model and horizon risk estimates/ })).toBeVisible();
  await expect(page.getByText("BACKTEST_EVIDENCE_NOT_YET_AVAILABLE")).toBeVisible();

  await page.getByRole("link", { name: "Risk drivers" }).click();
  await expect(page).toHaveURL(/#result-risk-drivers$/);
  await expect(page.getByRole("heading", { name: "Risk drivers" })).toBeVisible();

  await page.getByRole("button", { name: "Prepare offline report" }).click();
  await expect(page.getByRole("link", { name: "Download HTML report" })).toHaveAttribute(
    "href",
    `/api/v1/report-renders/${REPORT_ATTEMPT_ID}/content`,
  );
  expect(calls.find((call) => call.path === "/api/v1/report-renders")).toEqual({
    path: "/api/v1/report-renders",
    method: "POST",
    body: {
      schema_version: "REPORT_RENDER_REQUEST_V1",
      attempt_id: RESULT_ATTEMPT_ID,
    },
    csrf: CSRF_TOKEN,
  });

  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  expect(
    await page.evaluate(async () => ({
      localStorageEntries: localStorage.length,
      sessionStorageEntries: sessionStorage.length,
      indexedDatabases: (await indexedDB.databases()).map((database) => database.name),
      cacheNames: await caches.keys(),
    })),
  ).toEqual({
    localStorageEntries: 0,
    sessionStorageEntries: 0,
    indexedDatabases: [],
    cacheNames: [],
  });
  expect([...origins]).toEqual(["http://127.0.0.1:4173"]);

  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("meets the 100-position browser rendering and interaction budgets", async ({ page }) => {
  const calls: CapturedCall[] = [];
  await installResultApi(page, calls, dashboardFixture100Positions());

  await page.goto(`/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);
  await expect(page.getByRole("heading", { name: "Your sealed risk snapshot" })).toBeVisible();
  const renderEvidence = await page.evaluate((attemptId) => {
    const dashboardResource = (performance
      .getEntriesByType("resource") as PerformanceResourceTiming[])
      .find((entry) => entry.name.includes(`/api/v1/attempts/${attemptId}/dashboard`));
    return {
      elapsed_after_response_milliseconds:
        dashboardResource === undefined ? null : performance.now() - dashboardResource.responseEnd,
      holding_row_count: document.querySelectorAll(
        "#result-portfolio-builder .result-table tbody tr",
      ).length,
      correlation_row_count: document.querySelectorAll(".correlation-table tbody tr").length,
      correlation_cell_count: document.querySelectorAll(".correlation-table tbody td").length,
    };
  }, RESULT_ATTEMPT_ID);

  expect(renderEvidence.holding_row_count).toBe(100);
  expect(renderEvidence.correlation_row_count).toBe(100);
  expect(renderEvidence.correlation_cell_count).toBe(10_000);
  expect(renderEvidence.elapsed_after_response_milliseconds).not.toBeNull();
  expect(renderEvidence.elapsed_after_response_milliseconds as number).toBeLessThan(2_000);

  const interactionMilliseconds = await page.getByRole("link", { name: "Risk drivers" }).evaluate(
    (link) => new Promise<number>((resolve) => {
      const started = performance.now();
      (link as HTMLAnchorElement).click();
      requestAnimationFrame(() => resolve(performance.now() - started));
    }),
  );
  expect(interactionMilliseconds).toBeLessThan(100);
  await expect(page).toHaveURL(/#result-risk-drivers$/);
});

test("keeps a partial result truthful at 320 pixels with reduced motion", async ({ page }) => {
  const calls: CapturedCall[] = [];
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 320, height: 900 });
  await installResultApi(page, calls, dashboardFixture({
    status: "PARTIAL",
    success_headline_allowed: false,
    persistent_warning_codes: ["TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"],
  }));
  await page.goto(`/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);

  await expect(page.getByText("Partial sealed result")).toBeVisible();
  await expect(page.getByText(/No completion headline is shown/)).toBeVisible();
  await expect(page.getByText("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE")).toBeVisible();
  await expect(page.getByRole("img", { name: /Model comparison of sealed 99% VaR/ })).toBeVisible();
  await expect(page.getByRole("region", { name: /Model and horizon risk estimates/ })).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  expect(
    await page.locator(".result-section").first().evaluate((element) => {
      const duration = getComputedStyle(element).transitionDuration;
      const milliseconds = duration.endsWith("ms")
        ? Number.parseFloat(duration)
        : Number.parseFloat(duration) * 1_000;
      return milliseconds <= 0.01;
    }),
  ).toBe(true);

  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("renders the joined V2 backtest response with all blocks, cohorts, and bounded timelines", async ({
  page,
}) => {
  const calls: CapturedCall[] = [];
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));
  await installResultApi(page, calls, joinedDashboardFixture());
  await page.goto(`/#attempt=${encodeURIComponent(BACKTEST_ATTEMPT_ID)}`);

  await expect(page.getByRole("heading", { name: "Your joined risk and backtest snapshot" })).toBeFocused();
  await expect(page.getByRole("heading", { name: "Backtesting" })).toBeVisible();
  await expect(page.locator(".backtest-block")).toHaveCount(9);
  for (let cohort = 0; cohort < 10; cohort += 1) {
    await expect(page.getByRole("rowheader", { name: `Cohort ${String(cohort)}` })).toBeVisible();
  }
  await expect(page.getByText("Stored points: 140")).toHaveCount(2);
  await expect(page.getByText("Latest points shown: 3")).toHaveCount(2);
  await expect(page.getByText(/Earlier stored points are omitted/)).toHaveCount(2);
  expect((await page.locator("body").textContent()) ?? "").not.toMatch(
    /\b(pass|safe|accurate|proven|recommendation)\b/i,
  );
  expect([...origins]).toEqual(["http://127.0.0.1:4173"]);
  expect(await page.evaluate(async () => ({
    local: localStorage.length,
    session: sessionStorage.length,
    caches: await caches.keys(),
    workers: (await navigator.serviceWorker.getRegistrations()).length,
  }))).toEqual({ local: 0, session: 0, caches: [], workers: 0 });
  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("keeps joined V2 partial evidence and warnings visible at 320 pixels with reduced motion", async ({
  page,
}) => {
  const calls: CapturedCall[] = [];
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 320, height: 900 });
  await installResultApi(page, calls, partialJoinedDashboardFixture());
  await page.goto(`/#attempt=${encodeURIComponent(BACKTEST_ATTEMPT_ID)}`);

  await expect(page.getByText("Partial sealed result")).toBeVisible();
  await expect(page.getByText(/No completion headline is shown/)).toBeVisible();
  await expect(page.getByText("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE")).toBeVisible();
  await expect(page.getByText("PAIRED_SCORE_EVIDENCE_INCOMPLETE")).toBeVisible();
  await expect(page.getByText("Not enough evidence to assess calibration").first()).toBeVisible();
  expect(await page.evaluate(
    () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  )).toBe(true);
  expect(await page.locator(".result-section").first().evaluate((element) => {
    const duration = getComputedStyle(element).transitionDuration;
    return duration.endsWith("ms")
      ? Number.parseFloat(duration) <= 0.01
      : Number.parseFloat(duration) * 1_000 <= 0.01;
  })).toBe(true);
  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
});

test("fails closed when a reload target is not a compatible sealed result", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/dashboard")) {
      await route.fulfill({
        status: 409,
        json: {
          schema_version: "LOCAL_API_ERROR_V1",
          error_code: "DASHBOARD_PROJECTION_NOT_AVAILABLE",
          remediation_code: "SELECT_VALID_SEALED_ATTEMPT",
          field: "attempt_id",
          retryable: false,
        },
      });
      return;
    }
    await route.fulfill({ json: credentialStatus });
  });
  await page.goto(`/#attempt=${encodeURIComponent(RESULT_ATTEMPT_ID)}`);
  await expect(page.getByRole("alert")).toContainText(
    "DASHBOARD_PROJECTION_NOT_AVAILABLE · SELECT_VALID_SEALED_ATTEMPT",
  );
  await expect(page).toHaveURL(/\/$/);
});
