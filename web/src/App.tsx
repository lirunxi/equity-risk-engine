import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";

import {
  acceptStaleCache,
  cancelWorkflow,
  deleteCredential,
  putCredential,
  readDashboard,
  readCredentialStatus,
  readWorkflow,
  resolvePortfolio,
  startWorkflow,
} from "./api";
import {
  canonicalFieldPath,
  failureBodyIssue,
  failureFieldLabel,
  failureIssue,
  fieldElementId,
} from "./errorPresentation";
import { buildPortfolioRequest, formatMoney, percentageTotal } from "./exactPercent";
import { ResultsDashboard } from "./ResultsDashboard";
import type {
  CredentialStatus,
  AnyDashboardResponse,
  FieldIssue,
  HoldingDraft,
  ResolvedPortfolioIntent,
  WorkflowResponse,
} from "./types";

const INITIAL_HOLDING: HoldingDraft = {
  rowId: "holding-row-1",
  ticker: "",
  weightPercent: "",
};

const WORKFLOW_LABELS: Readonly<Record<WorkflowResponse["state"], string>> = {
  VALIDATING: "Validating portfolio",
  RESOLVING: "Resolving listings",
  ACQUIRING: "Acquiring market data",
  AWAITING_STALE_CACHE_CONSENT: "Waiting for your stale-data decision",
  SEALING_INPUTS: "Sealing validated inputs",
  CALCULATING_1D: "Calculating one-session analysis",
  CALCULATING_10D: "Calculating ten-session analysis",
  BACKTESTING: "Running backtests",
  SEALING_RESULTS: "Sealing results",
  RENDERING: "Preparing the dashboard",
};

const RESULT_FRAGMENT_PREFIX = "#attempt=";
const WORKFLOW_FRAGMENT_PREFIX = "#workflow=";

function idFromFragment(prefix: string): string | null {
  if (!window.location.hash.startsWith(prefix)) {
    return null;
  }
  const encoded = window.location.hash.slice(prefix.length);
  if (encoded.length === 0 || encoded.length > 600) {
    return null;
  }
  try {
    const value = decodeURIComponent(encoded);
    return value.length >= 1 && value.length <= 200 ? value : null;
  } catch {
    return null;
  }
}

function attemptFromFragment(): string | null {
  return idFromFragment(RESULT_FRAGMENT_PREFIX);
}

function workflowFromFragment(): string | null {
  return idFromFragment(WORKFLOW_FRAGMENT_PREFIX);
}

function setResourceFragment(prefix: string | null, resourceId: string | null) {
  const next = prefix === null || resourceId === null
    ? window.location.pathname
    : `${prefix}${encodeURIComponent(resourceId)}`;
  window.history.replaceState(null, "", next);
}

function setAttemptFragment(attemptId: string | null) {
  setResourceFragment(RESULT_FRAGMENT_PREFIX, attemptId);
}

function setWorkflowFragment(workflowId: string | null) {
  setResourceFragment(WORKFLOW_FRAGMENT_PREFIX, workflowId);
}

function issueFor(issues: readonly FieldIssue[], field: string): FieldIssue | undefined {
  const canonicalField = canonicalFieldPath(field);
  return issues.find((issue) => canonicalFieldPath(issue.field) === canonicalField);
}

function ErrorSummary({ issues }: { issues: readonly FieldIssue[] }) {
  const summaryRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (issues.length > 0) {
      summaryRef.current?.focus();
    }
  }, [issues]);
  if (issues.length === 0) {
    return null;
  }
  return (
    <div className="error-summary" role="alert" tabIndex={-1} ref={summaryRef}>
      <h2>Review {issues.length === 1 ? "this issue" : "these issues"}</h2>
      <ul>
        {issues.map((issue, index) => {
          const target = fieldElementId(issue.field);
          return (
            <li key={`${issue.field}-${index.toString()}`}>
              {target === null ? issue.message : <a href={`#${target}`}>{issue.message}</a>}
              {issue.code === undefined ? null : (
                <code className="error-code">{issue.code}</code>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

interface ProviderConnectionProps {
  status: CredentialStatus | null;
  busy: boolean;
  onSave: (credential: string, persist: boolean) => Promise<void>;
  onDelete: () => Promise<void>;
}

function ProviderConnection({ status, busy, onSave, onDelete }: ProviderConnectionProps) {
  const credentialRef = useRef<HTMLInputElement>(null);
  const [persist, setPersist] = useState(false);
  const descriptionId = useId();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = credentialRef.current;
    if (input === null) {
      return;
    }
    try {
      await onSave(input.value, persist);
    } finally {
      input.value = "";
    }
  }

  const configured = status?.credential_available === true;
  return (
    <section className="surface provider-card" aria-labelledby="provider-title">
      <div className="section-heading-row">
        <div>
          <p className="eyebrow">Stage 1</p>
          <h2 id="provider-title">Provider connection</h2>
        </div>
        <span className={`status-chip ${configured ? "status-ready" : "status-neutral"}`}>
          <span aria-hidden="true">{configured ? "●" : "○"}</span>{" "}
          {configured ? "Configured" : "Not configured"}
        </span>
      </div>
      <p id={descriptionId} className="supporting-copy">
        Tiingo provides prices and corporate actions. Your credential is sent only to this
        local service, is never echoed, and does not by itself verify the provider connection.
      </p>
      <form onSubmit={(event) => void submit(event)} className="credential-form">
        <div className="field-group credential-field">
          <label htmlFor="tiingo-credential">Tiingo credential</label>
          <input
            id="tiingo-credential"
            ref={credentialRef}
            type="password"
            autoComplete="off"
            aria-describedby={descriptionId}
            disabled={busy}
            required
          />
        </div>
        <label className="check-row" htmlFor="persist-credential">
          <input
            id="persist-credential"
            type="checkbox"
            checked={persist}
            onChange={(event) => setPersist(event.currentTarget.checked)}
            disabled={busy}
          />
          <span>
            Save in this computer&apos;s qualified OS credential store when available
          </span>
        </label>
        <div className="button-row">
          <button className="button button-secondary" type="submit" disabled={busy}>
            {busy ? "Updating…" : "Update connection"}
          </button>
          {configured ? (
            <button
              className="button button-quiet"
              type="button"
              onClick={() => void onDelete()}
              disabled={busy}
            >
              Remove credential
            </button>
          ) : null}
        </div>
      </form>
      {status === null ? (
        <p className="microcopy" role="status">
          Checking local custody status…
        </p>
      ) : (
        <dl className="status-details" aria-label="Credential custody details">
          <div>
            <dt>Custody</dt>
            <dd>{status.state.replaceAll("_", " ").toLowerCase()}</dd>
          </div>
          <div>
            <dt>After restart</dt>
            <dd>{status.persists_after_process_exit ? "Available" : "Session only"}</dd>
          </div>
          <div>
            <dt>Provider verified</dt>
            <dd>No — verification occurs only during a provider request</dd>
          </div>
        </dl>
      )}
    </section>
  );
}

interface PortfolioBuilderProps {
  amount: string;
  holdings: readonly HoldingDraft[];
  issues: readonly FieldIssue[];
  busy: boolean;
  locked: boolean;
  onAmount: (value: string) => void;
  onHolding: (index: number, field: "ticker" | "weightPercent", value: string) => void;
  onAdd: () => void;
  onRemove: (index: number) => void;
  onResolve: () => void;
}

function PortfolioBuilder({
  amount,
  holdings,
  issues,
  busy,
  locked,
  onAmount,
  onHolding,
  onAdd,
  onRemove,
  onResolve,
}: PortfolioBuilderProps) {
  const total = percentageTotal(holdings);
  const amountIssue = issueFor(issues, "portfolio_amount");
  const holdingsIssue = issueFor(issues, "holdings");
  return (
    <section className="surface" aria-labelledby="portfolio-title">
      <div className="section-heading-row">
        <div>
          <p className="eyebrow">Stage 2</p>
          <h2 id="portfolio-title">Build your portfolio</h2>
        </div>
        <span className={`total-pill ${total.exact ? "total-complete" : ""}`}>
          <span>Weight total</span>
          <strong>{total.display}</strong>
        </span>
      </div>
      <p className="supporting-copy">
        Enter today&apos;s portfolio amount and target weights. This is a hypothetical
        current mix, not your transaction history, tax lots, or actual past performance.
      </p>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          onResolve();
        }}
        aria-busy={busy}
      >
        <div className="field-group amount-field">
          <label htmlFor="portfolio-amount">Portfolio amount (USD)</label>
          <div className="money-input">
            <span aria-hidden="true">$</span>
            <input
              id="portfolio-amount"
              inputMode="decimal"
              value={amount}
              onChange={(event) => onAmount(event.currentTarget.value)}
              aria-invalid={amountIssue === undefined ? undefined : true}
              aria-describedby={amountIssue === undefined ? "amount-help" : "amount-error"}
              disabled={busy || locked}
              placeholder="100000.00"
            />
          </div>
          <p id="amount-help" className="microcopy">
            Positive USD amount, up to two decimal places.
          </p>
          {amountIssue === undefined ? null : (
            <p id="amount-error" className="field-error">
              {amountIssue.message}
            </p>
          )}
        </div>

        <fieldset className="holdings-fieldset" disabled={busy || locked}>
          <legend>Equity holdings</legend>
          <div className="holding-labels" aria-hidden="true">
            <span>Ticker</span>
            <span>Weight</span>
            <span>Row action</span>
          </div>
          <div className="holding-list">
            {holdings.map((holding, index) => {
              const tickerField = `holdings[${index.toString()}].ticker`;
              const weightField = `holdings[${index.toString()}].weight`;
              const tickerIssue = issueFor(issues, tickerField);
              const weightIssue = issueFor(issues, weightField);
              return (
                <div className="holding-row" key={holding.rowId}>
                  <div className="field-group compact-field">
                    <label className="mobile-label" htmlFor={`holding-${index}-ticker`}>
                      Ticker {index + 1}
                    </label>
                    <input
                      id={`holding-${index}-ticker`}
                      value={holding.ticker}
                      onChange={(event) => onHolding(index, "ticker", event.currentTarget.value)}
                      aria-invalid={tickerIssue === undefined ? undefined : true}
                      aria-describedby={
                        tickerIssue === undefined ? undefined : `holding-${index}-ticker-error`
                      }
                      autoCapitalize="characters"
                      autoComplete="off"
                      placeholder="AAPL"
                    />
                    {tickerIssue === undefined ? null : (
                      <p id={`holding-${index}-ticker-error`} className="field-error">
                        {tickerIssue.message}
                      </p>
                    )}
                  </div>
                  <div className="field-group compact-field">
                    <label className="mobile-label" htmlFor={`holding-${index}-weight`}>
                      Weight {index + 1}
                    </label>
                    <div className="percent-input">
                      <input
                        id={`holding-${index}-weight`}
                        inputMode="decimal"
                        value={holding.weightPercent}
                        onChange={(event) =>
                          onHolding(index, "weightPercent", event.currentTarget.value)
                        }
                        aria-invalid={weightIssue === undefined ? undefined : true}
                        aria-describedby={
                          weightIssue === undefined ? undefined : `holding-${index}-weight-error`
                        }
                        placeholder="50"
                      />
                      <span aria-hidden="true">%</span>
                    </div>
                    {weightIssue === undefined ? null : (
                      <p id={`holding-${index}-weight-error`} className="field-error">
                        {weightIssue.message}
                      </p>
                    )}
                  </div>
                  <button
                    className="icon-button"
                    type="button"
                    onClick={() => onRemove(index)}
                    disabled={holdings.length === 1}
                    aria-label={`Remove holding ${index + 1}`}
                  >
                    <span aria-hidden="true">−</span>
                  </button>
                </div>
              );
            })}
          </div>
          {holdingsIssue === undefined ? null : (
            <p className="field-error holdings-error">{holdingsIssue.message}</p>
          )}
          <button
            className="button button-quiet add-holding"
            type="button"
            onClick={onAdd}
            disabled={holdings.length >= 100}
          >
            <span aria-hidden="true">＋</span> Add another holding
          </button>
        </fieldset>
        <div className="form-footer">
          <p className="microcopy">
            We resolve every ticker through OpenFIGI and Tiingo before analysis is enabled.
          </p>
          <button className="button button-primary" type="submit" disabled={busy || locked}>
            {busy ? "Resolving…" : "Review resolved listings"}
          </button>
        </div>
      </form>
    </section>
  );
}

interface ResolutionReviewProps {
  resolved: ResolvedPortfolioIntent;
  confirmed: boolean;
  busy: boolean;
  workflowStarted: boolean;
  onConfirmed: (value: boolean) => void;
  onEdit: () => void;
  onAnalyze: () => void;
}

function ResolutionReview({
  resolved,
  confirmed,
  busy,
  workflowStarted,
  onConfirmed,
  onEdit,
  onAnalyze,
}: ResolutionReviewProps) {
  return (
    <section className="surface" aria-labelledby="resolution-title">
      <div className="section-heading-row">
        <div>
          <p className="eyebrow">Stage 3 · Resolved-input review</p>
          <h2 id="resolution-title">Review resolved listings</h2>
        </div>
        <span className="status-chip status-review">
          <span aria-hidden="true">◆</span> Review required
        </span>
      </div>
      <p className="supporting-copy">
        Confirm the company and listing for every ticker. Ticker text is not a stable
        identity, so analysis uses the exact security IDs below.
      </p>
      <div className="review-table-wrap">
        <table className="review-table">
          <caption className="visually-hidden">Resolved portfolio holdings</caption>
          <thead>
            <tr>
              <th scope="col">Entered</th>
              <th scope="col">Resolved security</th>
              <th scope="col">Listing</th>
              <th scope="col">Weight</th>
              <th scope="col">Allocation</th>
            </tr>
          </thead>
          <tbody>
            {resolved.holdings.map((holding) => (
              <tr key={holding.security_id}>
                <td data-label="Entered">{holding.entered_ticker}</td>
                <td data-label="Resolved security">
                  <strong>{holding.security_name}</strong>
                  <span className="cell-detail">{holding.security_id}</span>
                </td>
                <td data-label="Listing">
                  {holding.exchange} · {holding.currency}
                  <span className="cell-detail">{holding.provider_symbol}</span>
                </td>
                <td data-label="Weight">{holding.weight}</td>
                <td data-label="Allocation">{formatMoney(holding.allocation_amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="identity-panel">
        <span>Resolved portfolio identity</span>
        <code>{resolved.resolved_intent_id}</code>
      </div>
      <label className="check-row review-check" htmlFor="confirm-resolution">
        <input
          id="confirm-resolution"
          type="checkbox"
          checked={confirmed}
          onChange={(event) => onConfirmed(event.currentTarget.checked)}
          disabled={busy || workflowStarted}
        />
        <span>I reviewed each company, listing, weight, and allocation above.</span>
      </label>
      <div className="button-row review-actions">
        {!workflowStarted ? (
          <button className="button button-quiet" type="button" onClick={onEdit} disabled={busy}>
            Edit portfolio
          </button>
        ) : null}
        <button
          className="button button-primary"
          type="button"
          onClick={onAnalyze}
          disabled={!confirmed || busy || workflowStarted}
        >
          {busy ? "Running risk analysis…" : "Run risk analysis"}
        </button>
      </div>
    </section>
  );
}

interface WorkflowPanelProps {
  workflow: WorkflowResponse;
  resolved: ResolvedPortfolioIntent | null;
  busy: boolean;
  onRefresh: () => void;
  onStale: () => void;
  onCancel: () => void;
  onRetry: () => void;
}

function WorkflowPanel({
  workflow,
  resolved,
  busy,
  onRefresh,
  onStale,
  onCancel,
  onRetry,
}: WorkflowPanelProps) {
  const terminal = workflow.outcome !== null;
  const retryable = workflow.outcome === "FAILED" || workflow.outcome === "CANCELLED";
  const terminalIssue = workflow.terminal_failure === null
    ? null
    : failureBodyIssue(workflow.terminal_failure);
  return (
    <section className="surface workflow-surface" aria-labelledby="workflow-title">
      <div className="section-heading-row">
        <div>
          <p className="eyebrow">Stage 3 · Workflow review</p>
          <h2 id="workflow-title">Analysis workflow</h2>
        </div>
        <span className={`status-chip ${terminal ? "status-neutral" : "status-running"}`}>
          <span aria-hidden="true">{terminal ? "■" : "▶"}</span>{" "}
          {workflow.outcome?.replaceAll("_", " ").toLowerCase() ?? "In progress"}
        </span>
      </div>
      <div className="progress-panel" aria-live="polite">
        <div>
          <strong>{WORKFLOW_LABELS[workflow.state]}</strong>
          <span>{workflow.progress_percent === null ? "Progress not estimated" : `${workflow.progress_percent}%`}</span>
        </div>
        <progress max="100" value={workflow.progress_percent ?? undefined}>
          {workflow.progress_percent === null ? "Progress not estimated" : `${workflow.progress_percent}%`}
        </progress>
      </div>

      {workflow.pending_stale_cache === null ? null : (
        <div className="decision-card" role="group" aria-labelledby="stale-title">
          <p className="eyebrow">Your decision</p>
          <h3 id="stale-title">Current data failed; one cached snapshot is eligible</h3>
          <p>
            Snapshot session {workflow.pending_stale_cache.snapshot_session_date}; latest
            finalized session {workflow.pending_stale_cache.latest_finalized_session_date}.
            It is {workflow.pending_stale_cache.completed_session_age} completed sessions and{" "}
            {workflow.pending_stale_cache.calendar_day_age} calendar days old.
          </p>
          <dl className="compact-details">
            <div>
              <dt>Fresh attempt failure</dt>
              <dd>{workflow.pending_stale_cache.fresh_failure_code}</dd>
            </div>
            <div>
              <dt>Consent expires</dt>
              <dd>{workflow.pending_stale_cache.consent_expires_at}</dd>
            </div>
            <div>
              <dt>Exact snapshot</dt>
              <dd><code>{workflow.pending_stale_cache.snapshot_id}</code></dd>
            </div>
          </dl>
          <button className="button button-warning" type="button" onClick={onStale} disabled={busy}>
            Use this exact cached snapshot
          </button>
        </div>
      )}

      {terminalIssue === null ? null : (
        <div className="decision-card" role="alert" aria-labelledby="failure-title">
          <p className="eyebrow">Safe failure diagnosis</p>
          <h3 id="failure-title">The analysis did not produce a result</h3>
          <p>{terminalIssue.message}</p>
          <dl className="compact-details">
            <div>
              <dt>Failed stage</dt>
              <dd>{failureFieldLabel(workflow.terminal_failure?.field ?? "workflow")}</dd>
            </div>
            <div>
              <dt>Category</dt>
              <dd><code>{workflow.terminal_failure?.error_code}</code></dd>
            </div>
            <div>
              <dt>Recommended action</dt>
              <dd><code>{workflow.terminal_failure?.remediation_code}</code></dd>
            </div>
            <div>
              <dt>Retry</dt>
              <dd>{workflow.terminal_failure?.retryable === true ? "Available" : "Resolve the issue first"}</dd>
            </div>
          </dl>
        </div>
      )}

      <div className="sealed-input-card">
        <div>
          <p className="eyebrow">Exact input lineage</p>
          <h3>{workflow.state === "SEALING_INPUTS" ? "Validated inputs are being sealed" : "Resolved inputs are bound to this workflow"}</h3>
        </div>
        <dl className="compact-details">
          <div>
            <dt>Workflow ID</dt>
            <dd><code>{workflow.workflow_id}</code></dd>
          </div>
          <div>
            <dt>Resolved intent ID</dt>
            <dd><code>{workflow.resolved_intent_id}</code></dd>
          </div>
          {resolved === null ? null : (
            <div>
              <dt>Portfolio amount</dt>
              <dd>{formatMoney(resolved.portfolio_amount)}</dd>
            </div>
          )}
          <div>
            <dt>Result attempts</dt>
            <dd>{workflow.result_attempt_ids.length === 0 ? "None sealed yet" : workflow.result_attempt_ids.join(", ")}</dd>
          </div>
        </dl>
      </div>

      {workflow.result_attempt_ids.length === 0 ? (
        <div className="not-available-card">
          <span className="not-available-icon" aria-hidden="true">i</span>
          <div>
            <h3>No compatible sealed result is attached yet</h3>
            <p>
              VaR, Expected Shortfall, and related analytics appear only after this workflow
              names a compatible sealed result attempt. Risk and backtest values come from
              the exact sealed local calculation; the browser calculates none of them.
            </p>
          </div>
        </div>
      ) : null}

      <div className="button-row workflow-actions">
        <button className="button button-quiet" type="button" onClick={onRefresh} disabled={busy}>
          Refresh status
        </button>
        {!terminal ? (
          <button className="button button-danger" type="button" onClick={onCancel} disabled={busy}>
            Cancel workflow
          </button>
        ) : null}
        {retryable ? (
          <button className="button button-primary" type="button" onClick={onRetry} disabled={busy}>
            Retry as a new workflow
          </button>
        ) : null}
      </div>
    </section>
  );
}

export function App() {
  const nextRow = useRef(2);
  const [credentialStatus, setCredentialStatus] = useState<CredentialStatus | null>(null);
  const [amount, setAmount] = useState("");
  const [holdings, setHoldings] = useState<HoldingDraft[]>([INITIAL_HOLDING]);
  const [resolved, setResolved] = useState<ResolvedPortfolioIntent | null>(null);
  const [reviewConfirmed, setReviewConfirmed] = useState(false);
  const [workflow, setWorkflow] = useState<WorkflowResponse | null>(null);
  const [dashboard, setDashboard] = useState<AnyDashboardResponse | null>(null);
  const [issues, setIssues] = useState<FieldIssue[]>([]);
  const [busyAction, setBusyAction] = useState<string | null>(
    () => attemptFromFragment() === null && workflowFromFragment() === null
      ? null
      : "restore",
  );

  useEffect(() => {
    let active = true;
    void readCredentialStatus()
      .then((status) => {
        if (active) {
          setCredentialStatus(status);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setIssues([failureIssue(error)]);
        }
      });
    return () => {
      active = false;
    };
  }, []);


  useEffect(() => {
    const attemptId = attemptFromFragment();
    const workflowId = workflowFromFragment();
    if (attemptId === null && workflowId === null) {
      return;
    }
    let active = true;
    const restore = attemptId === null
      ? readWorkflow(workflowId as string).then(async (nextWorkflow) => {
          const [resultAttemptId] = nextWorkflow.result_attempt_ids;
          if (
            nextWorkflow.outcome !== null
            && nextWorkflow.outcome !== "FAILED"
            && nextWorkflow.outcome !== "CANCELLED"
            && nextWorkflow.result_attempt_ids.length === 1
            && resultAttemptId !== undefined
          ) {
            const result = await readDashboard(resultAttemptId);
            const returnedAttemptId = result.schema_version === "DASHBOARD_RESPONSE_V1"
              ? result.source_attempt_id
              : result.backtest_attempt_id;
            if (returnedAttemptId !== resultAttemptId) {
              throw new Error("The local dashboard returned a different result attempt.");
            }
            return { dashboard: result, workflow: nextWorkflow };
          }
          return { dashboard: null, workflow: nextWorkflow };
        })
      : readDashboard(attemptId).then((result) => {
          const returnedAttemptId = result.schema_version === "DASHBOARD_RESPONSE_V1"
            ? result.source_attempt_id
            : result.backtest_attempt_id;
          if (returnedAttemptId !== attemptId) {
            throw new Error("The local dashboard returned a different result attempt.");
          }
          return { dashboard: result, workflow: null };
        });
    void restore
      .then((result) => {
        if (active) {
          setWorkflow(result.workflow);
          setDashboard(result.dashboard);
          if (result.dashboard !== null && result.workflow !== null) {
            setAttemptFragment(result.workflow.result_attempt_ids[0] ?? null);
          }
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setIssues([failureIssue(error)]);
          setResourceFragment(null, null);
        }
      })
      .finally(() => {
        if (active) {
          setBusyAction(null);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  function invalidateResolution() {
    setResolved(null);
    setReviewConfirmed(false);
    setWorkflow(null);
    setDashboard(null);
    setAttemptFragment(null);
    setIssues([]);
  }

  async function runAction(name: string, action: () => Promise<void>) {
    setBusyAction(name);
    setIssues([]);
    try {
      await action();
    } catch (error: unknown) {
      setIssues([failureIssue(error)]);
    } finally {
      setBusyAction(null);
    }
  }

  function updateHolding(
    index: number,
    field: "ticker" | "weightPercent",
    value: string,
  ) {
    invalidateResolution();
    setHoldings((current) =>
      current.map((holding, currentIndex) =>
        currentIndex === index ? { ...holding, [field]: value } : holding,
      ),
    );
  }

  async function loadExactDashboard(attemptId: string) {
    const result = await readDashboard(attemptId);
    const returnedAttemptId = result.schema_version === "DASHBOARD_RESPONSE_V1"
      ? result.source_attempt_id
      : result.backtest_attempt_id;
    if (returnedAttemptId !== attemptId) {
      throw new Error("The local dashboard returned a different result attempt.");
    }
    setDashboard(result);
    setAttemptFragment(attemptId);
  }

  async function acceptWorkflowResponse(nextWorkflow: WorkflowResponse) {
    setWorkflow(nextWorkflow);
    setWorkflowFragment(nextWorkflow.workflow_id);
    const [attemptId] = nextWorkflow.result_attempt_ids;
    if (
      nextWorkflow.outcome !== null &&
      nextWorkflow.outcome !== "FAILED" &&
      nextWorkflow.outcome !== "CANCELLED" &&
      nextWorkflow.result_attempt_ids.length === 1 &&
      attemptId !== undefined
    ) {
      await loadExactDashboard(attemptId);
    }
  }

  const pollingWorkflowId = workflow !== null && workflow.outcome === null
    && workflow.state !== "AWAITING_STALE_CACHE_CONSENT"
    ? workflow.workflow_id
    : null;

  useEffect(() => {
    if (pollingWorkflowId === null) {
      return undefined;
    }
    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      try {
        const next = await readWorkflow(pollingWorkflowId);
        if (!active) {
          return;
        }
        const [attemptId] = next.result_attempt_ids;
        if (
          next.outcome !== null
          && next.outcome !== "FAILED"
          && next.outcome !== "CANCELLED"
          && next.result_attempt_ids.length === 1
          && attemptId !== undefined
        ) {
          const result = await readDashboard(attemptId);
          const returnedAttemptId = result.schema_version === "DASHBOARD_RESPONSE_V1"
            ? result.source_attempt_id
            : result.backtest_attempt_id;
          if (returnedAttemptId !== attemptId) {
            throw new Error("The local dashboard returned a different result attempt.");
          }
          if (active) {
            setWorkflow(next);
            setDashboard(result);
            setAttemptFragment(attemptId);
          }
          return;
        }
        setWorkflow(next);
        if (
          next.outcome === null
          && next.state !== "AWAITING_STALE_CACHE_CONSENT"
        ) {
          timer = window.setTimeout(() => void poll(), 1000);
        }
      } catch (error: unknown) {
        if (active) {
          setIssues([failureIssue(error)]);
        }
      }
    };

    timer = window.setTimeout(() => void poll(), 250);
    return () => {
      active = false;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [pollingWorkflowId]);

  if (dashboard !== null) {
    return (
      <ResultsDashboard
        dashboard={dashboard}
        onExit={() => {
          setDashboard(null);
          setWorkflow(null);
          setResolved(null);
          setReviewConfirmed(false);
          setIssues([]);
          setAttemptFragment(null);
        }}
      />
    );
  }

  return (
    <>
      <a className="skip-link" href="#main-content">Skip to portfolio setup</a>
      <header className="app-header">
        <div className="header-inner">
          <div className="brand-lockup">
            <span className="brand-mark" aria-hidden="true">ER</span>
            <div>
              <strong>Equity Risk Engine</strong>
              <span>Local portfolio risk research</span>
            </div>
          </div>
          <div className="privacy-mark">
            <span aria-hidden="true">⌂</span>
            <span>Runs on this computer · no telemetry</span>
          </div>
        </div>
      </header>
      <main id="main-content" className="app-main">
        <section className="hero" aria-labelledby="page-title">
          <div>
            <p className="eyebrow hero-eyebrow">Portfolio setup</p>
            <h1 id="page-title">Understand the risk in today&apos;s equity mix.</h1>
            <p>
              Enter your USD amount, common-stock tickers, and target weights. You review
              every resolved listing before any analysis can start.
            </p>
          </div>
          <ol className="stage-list" aria-label="Analysis setup stages">
            <li className="stage-active"><span>1</span> Provider connection</li>
            <li className="stage-active">
              <span>2</span> Portfolio entry
            </li>
            <li className={resolved === null && workflow === null ? "" : "stage-active"}>
              <span>3</span> Resolved input &amp; workflow review
            </li>
          </ol>
        </section>

        <ErrorSummary issues={issues} />
        {busyAction === "restore" ? (
          <div className="surface result-loading" role="status">
            <strong>Restoring local analysis state…</strong>
            <span>Only the non-secret workflow or sealed-attempt identity is read from this URL.</span>
          </div>
        ) : null}
        <ProviderConnection
          status={credentialStatus}
          busy={busyAction === "credential"}
          onSave={async (credential, persist) => {
            await runAction("credential", async () => {
              setCredentialStatus(await putCredential(credential, persist));
            });
          }}
          onDelete={async () => {
            await runAction("credential", async () => {
              setCredentialStatus(await deleteCredential());
            });
          }}
        />
        <PortfolioBuilder
          amount={amount}
          holdings={holdings}
          issues={issues}
          busy={busyAction === "resolve"}
          locked={workflow !== null}
          onAmount={(value) => {
            invalidateResolution();
            setAmount(value);
          }}
          onHolding={updateHolding}
          onAdd={() => {
            invalidateResolution();
            const rowId = `holding-row-${nextRow.current.toString()}`;
            nextRow.current += 1;
            setHoldings((current) => [...current, { rowId, ticker: "", weightPercent: "" }]);
          }}
          onRemove={(index) => {
            invalidateResolution();
            setHoldings((current) => current.filter((_, currentIndex) => currentIndex !== index));
          }}
          onResolve={() => {
            const result = buildPortfolioRequest(amount, holdings);
            if (result.request === null) {
              setIssues(result.issues);
              return;
            }
            const request = result.request;
            void runAction("resolve", async () => {
              setResolved(await resolvePortfolio(request));
              setReviewConfirmed(false);
            });
          }}
        />
        {resolved === null ? null : (
          <ResolutionReview
            resolved={resolved}
            confirmed={reviewConfirmed}
            busy={busyAction === "workflow"}
            workflowStarted={workflow !== null}
            onConfirmed={setReviewConfirmed}
            onEdit={() => {
              setResolved(null);
              setReviewConfirmed(false);
              document.getElementById("portfolio-amount")?.focus();
            }}
            onAnalyze={() => {
              void runAction("workflow", async () => {
                await acceptWorkflowResponse(
                  await startWorkflow(resolved.resolved_intent_id),
                );
              });
            }}
          />
        )}
        {workflow === null ? null : (
          <WorkflowPanel
            workflow={workflow}
            resolved={resolved}
            busy={busyAction === "workflow"}
            onRefresh={() => {
              void runAction("workflow", async () => {
                await acceptWorkflowResponse(await readWorkflow(workflow.workflow_id));
              });
            }}
            onStale={() => {
              const candidate = workflow.pending_stale_cache;
              if (candidate !== null) {
                void runAction("workflow", async () => {
                  await acceptWorkflowResponse(
                    await acceptStaleCache(workflow.workflow_id, candidate.snapshot_id),
                  );
                });
              }
            }}
            onCancel={() => {
              void runAction("workflow", async () => {
                await acceptWorkflowResponse(await cancelWorkflow(workflow.workflow_id));
              });
            }}
            onRetry={() => {
              void runAction("workflow", async () => {
                await acceptWorkflowResponse(
                  await startWorkflow(workflow.resolved_intent_id, workflow.workflow_id),
                );
              });
            }}
          />
        )}
        {workflow === null || workflow.result_attempt_ids.length === 0 ? null : (
          <section className="surface result-ready-card" aria-labelledby="sealed-results-title">
            <div>
              <p className="eyebrow">Sealed results</p>
              <h2 id="sealed-results-title">Open an exact result attempt</h2>
              <p className="supporting-copy">
                Choose the sealed attempt explicitly. The dashboard never selects a newer or different result for you.
              </p>
            </div>
            <div className="result-attempt-list">
              {workflow.result_attempt_ids.map((attemptId) => (
                <button
                  className="button button-primary"
                  type="button"
                  key={attemptId}
                  disabled={busyAction === "dashboard"}
                  onClick={() => {
                    void runAction("dashboard", () => loadExactDashboard(attemptId));
                  }}
                >
                  View sealed result <code>{attemptId}</code>
                </button>
              ))}
            </div>
          </section>
        )}
        <aside className="limitations" aria-labelledby="limitations-title">
          <h2 id="limitations-title">What this research does not include</h2>
          <p>
            No liquidity, market impact, taxes, fees, financing, intraday moves, position
            changes, investment advice, actual historical performance, or regulatory capital.
          </p>
        </aside>
      </main>
      <footer className="app-footer">
        <span>Educational and research use only.</span>
        <span>Exact resolved and sealed identities remain visible throughout analysis.</span>
      </footer>
    </>
  );
}
