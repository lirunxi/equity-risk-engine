import { expect, test } from "@playwright/test";

test("runs the complete local provider-to-risk-and-backtest journey", async ({ page }) => {
  const secret = "synthetic-complete-browser-token";
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));

  await page.goto("/");
  const credential = page.getByLabel("Tiingo credential");
  await credential.fill(secret);
  await page.getByRole("button", { name: "Update connection" }).click();
  await expect(credential).toHaveValue("");
  await expect(page.getByText("configured session only", { exact: true })).toBeVisible();

  await page.getByLabel("Portfolio amount (USD)").fill("100000");
  await page.getByLabel("Ticker 1").fill("AAPL");
  await page.getByLabel("Weight 1").fill("60");
  await page.getByRole("button", { name: "Add another holding" }).click();
  await page.getByLabel("Ticker 2").fill("MSFT");
  await page.getByLabel("Weight 2").fill("40");
  await page.getByRole("button", { name: "Review resolved listings" }).click();
  await expect(page.getByText("Apple Inc.")).toBeVisible();
  await expect(page.getByText("Microsoft Corporation")).toBeVisible();
  await page.getByLabel(/I reviewed each company/).check();

  const completed = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/analysis-workflows") &&
      response.request().method() === "POST",
    { timeout: 240_000 },
  );
  await page.getByRole("button", { name: "Run risk analysis" }).click();
  const workflowResponse = await completed;
  expect(workflowResponse.status()).toBe(200);
  const workflow = (await workflowResponse.json()) as {
    outcome: string;
    result_attempt_ids: string[];
  };
  expect(["COMPLETED", "COMPLETED_WITH_WARNINGS", "PARTIAL"]).toContain(
    workflow.outcome,
  );
  expect(workflow.result_attempt_ids).toHaveLength(1);

  await expect(
    page.getByRole("heading", { name: "Your joined risk and backtest snapshot" }),
  ).toBeFocused({ timeout: 120_000 });
  await expect(page.getByRole("heading", { name: "Risk and model comparison" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Backtesting" })).toBeVisible();
  await expect(page).toHaveURL(/#attempt=/);
  expect(await page.locator("body").textContent()).not.toContain(secret);
  expect(
    await page.evaluate(async () => ({
      localStorageEntries: localStorage.length,
      sessionStorageEntries: sessionStorage.length,
      cacheNames: await caches.keys(),
    })),
  ).toEqual({
    localStorageEntries: 0,
    sessionStorageEntries: 0,
    cacheNames: [],
  });
  expect([...origins]).toEqual(["http://127.0.0.1:8766"]);
});
