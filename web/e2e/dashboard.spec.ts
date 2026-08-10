import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Request } from "@playwright/test";

const SOURCE_ID = `sha256-${"a".repeat(64)}`;
const RESOLVED_ID = `sha256-${"b".repeat(64)}`;
const SNAPSHOT_ID = `sha256-${"c".repeat(64)}`;
const CSRF_TOKEN = "browser-test-csrf-token-0000000000000001";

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
  await page.getByRole("button", { name: "Analyze portfolio" }).click();
  await expect(page.getByRole("heading", { name: "Analysis workflow" })).toBeVisible();
  await expect(page.getByText("Risk analytics are not available at this milestone")).toBeVisible();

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
  await page.getByRole("button", { name: "Analyze portfolio" }).click();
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
