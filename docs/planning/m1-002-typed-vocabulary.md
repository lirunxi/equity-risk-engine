# M1-002: Typed Vocabulary and Status Policy Plan

- Work item: **M1-002**
- Status: **COMPLETE — focused re-audit PASS WITH LIMITATIONS, no findings**
- Started: 2026-08-09
- Development baseline: `02a7588f4df1985f96fc7e4a1a91b93a716e0a7b`
- M1-001 implementation checkpoint: `696dfbbf14bb686757e9320edb45b8290373bd7e`
- Governing decisions: D030, D035, D042, D043, D058, D092, and accepted DR-09

## Outcome

Create one internal, deterministic vocabulary for the status, finding, failure,
capability-availability, historical-mode, portfolio-mode, and model-failure-policy
terms already accepted by the design. Add the smallest pure policy functions needed to
prove transition, warning, failure, partial-result, and availability precedence before
portfolio, provider, snapshot, result-envelope, API, or model code depends on them.

M1-002 implements accepted meaning; it does not add or rename a financial convention,
public JSON/HTTP schema, or model capability.

## Why this precedes the remaining contract spine

Later modules must not independently decide whether an error blocks a run, whether a
mixed model outcome is partial or failed, whether an optional output is unavailable or
merely unrequested, or whether research history can be represented as promotion
evidence. A shared vocabulary makes those distinctions executable once, so later
portfolio, acquisition, snapshot, workflow, persistence, and presentation contracts
cannot drift into contradictory states.

## Accepted implementation boundary

### `domain/vocabulary.py`

Implement exact string enums only for the shared values already accepted:

| Type | Closed values |
|---|---|
| `FindingSeverity` | `INFO`, `WARNING`, `ERROR` |
| `FindingStage` | `INGESTION`, `SELECTION`, `VALIDATION`, `VALUATION`, `FIT`, `SIMULATION`, `RISK`, `BACKTEST`, `PERSISTENCE`, `REPORT` |
| `FindingScope` | `DATASET`, `RECORD`, `PORTFOLIO`, `SECURITY`, `MODEL`, `CALCULATION`, `ATTEMPT` |
| `FindingDisposition` | `UNRESOLVED`, `ACCEPTED_LIMITATION`, `CORRECTED_BY_NEW_VINTAGE`, `NOT_APPLICABLE` |
| `ValidationStatus` | `PASSED`, `PASSED_WITH_WARNINGS`, `FAILED` |
| `AttemptStatus` | `CREATED`, `RUNNING`, `COMPLETED`, `COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, `CANCELLED` |
| `ModelResultStatus` | `COMPLETED`, `COMPLETED_WITH_WARNINGS`, `FAILED`, `NOT_REQUESTED` |
| `ResultAvailability` | `AVAILABLE`, `NOT_APPLICABLE`, `NOT_REQUESTED`, `FAILED` |
| `ModelFailurePolicy` | `REQUIRE_ALL_MODELS`, `ALLOW_PARTIAL_MODELS` |
| `HistoricalMode` | `STRICT_POINT_IN_TIME`, `RECONSTRUCTED_RESEARCH` |
| `PortfolioMode` | `HISTORICAL_SNAPSHOT_SCHEDULE`, `STATIC_QUANTITY_RESEARCH`, `STATIC_TARGET_WEIGHT_RESEARCH` |

Also implement:

- distinct immutable `FindingCode` and `FailureCode` scalar wrappers;
- fail-closed lexical validation for stable codes: plain `str`, ASCII uppercase
  segments separated by single underscores, first character `A-Z`, and no whitespace,
  control character, empty segment, lowercase alias, normalization, or silent repair;
- `parse_closed_token(enum_type, value)`, which accepts only an exact declared token
  and raises a stable project `ValueError` for non-string or unknown input.

The code grammar is an internal fail-closed implementation of D042's “stable uppercase
versioned code” requirement. It does not publish an API schema or close the future
finding-code namespace.

### `domain/status_policy.py`

Implement pure, side-effect-free rules:

1. `derive_validation_status(findings)` accepts typed
   `(FindingSeverity, FindingDisposition)` classifications and applies this precedence:
   - an `ERROR` that is `UNRESOLVED` or an `ACCEPTED_LIMITATION` is `FAILED`;
   - a corrected or not-applicable historical `ERROR`, or any `WARNING`, produces
     `PASSED_WITH_WARNINGS` when no blocking error exists;
   - `INFO` alone, or no findings, is `PASSED`.
2. `is_valid_attempt_transition(current, target)` and
   `require_attempt_transition(current, target)` enforce exactly:
   - `CREATED -> RUNNING`;
   - `RUNNING -> COMPLETED | COMPLETED_WITH_WARNINGS | PARTIAL | FAILED | CANCELLED`;
   - terminal states have no outgoing transition and self/skip transitions fail.
3. `availability_for_model_status(status)` maps:
   - `COMPLETED` and `COMPLETED_WITH_WARNINGS` to `AVAILABLE`;
   - `FAILED` to `FAILED`;
   - `NOT_REQUESTED` to `NOT_REQUESTED`.
   `NOT_APPLICABLE` remains an explicit capability decision and is never inferred from
   failure or absence.
4. `derive_attempt_terminal_status(core_status, model_statuses, failure_policy)`
   applies the accepted whole-run policy:
   - core `FAILED` always yields attempt `FAILED`;
   - any requested-model failure under `REQUIRE_ALL_MODELS` yields `FAILED`;
   - under `ALLOW_PARTIAL_MODELS`, at least one successful and one failed requested
     model yields `PARTIAL`, while all requested models failing yields `FAILED`;
   - absent model failures, any core/model warning yields
     `COMPLETED_WITH_WARNINGS`, otherwise `COMPLETED`;
   - `NOT_REQUESTED` entries do not create success, failure, warning, or partial state;
   - input order cannot change the result.

These functions derive only terminal calculation-attempt status. Workflow progress,
cancellation requests, retries, and sealed-child behavior remain owned by M1-008.

## Explicit exclusions

M1-002 does **not** create:

- a complete `ControlFinding`, failure/fallback, result, calculation, attempt, or seal
  record; M1-007 owns those executable envelopes;
- a public API error body, HTTP status mapping, workflow state machine, cancellation,
  or retry contract; M1-008 owns those interfaces;
- `history_origin`, freshness, cutoff/issue/deadline, or snapshot compatibility
  mappings; M1-006 owns them;
- portfolio intent or quantity-snapshot objects; M1-003 and M1-004 own them;
- backtest ledger dispositions, evidence classes/tiers, holdout/candidate states, or
  calibration language; later backtesting work owns them;
- model families, evaluation methods, fit/evaluation outcomes, risk measures, or any
  financial calculation;
- package-root re-exports, JSON Schema, HTTP routes, CLI behavior, persistence,
  provider calls, browser assets, or dependency changes.

## Test-first file plan

1. Add `tests/fixtures/m1_002_vocabulary.v1.json` containing every closed token, every
   valid attempt transition, availability mappings, precedence cases, valid codes, and
   deliberately invalid/unknown tokens.
2. Add `tests/unit/domain/test_vocabulary.py` before the implementation and confirm its
   first collection fails because the module does not exist.
3. Implement `domain/vocabulary.py`; prove exact token round trips, enum order, distinct
   code types, and fail-closed unknown/code parsing.
4. Add `tests/unit/domain/test_status_policy.py` before policy implementation and
   confirm its first collection fails because the module does not exist.
5. Implement `domain/status_policy.py`; exhaustively test all 49 attempt-status pairs,
   every model-result availability mapping, finding precedence/permutations, core-error
   precedence, require-all versus partial policy, all-failed versus mixed outcomes,
   warning promotion, ignored not-requested entries, and input-order independence.
6. Run focused tests, then the complete Python suite with coverage, Ruff lint/format,
   strict MyPy, lock consistency, dependency-graph health, fixture inspection, and
   worktree-artifact checks.

## Documentation synchronization

The same bounded change must update every affected status and module description,
including `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, the repository map, relevant
definition/architecture/engineering documents, backlog, roadmap, Milestone 1 record,
configuration status example, documentation index, and
`docs/equity-risk-engine-design.html`. The offline reference will add a directly
navigable M1-002 section describing the tokens, precedence matrix, boundaries, tests,
and deliberate exclusions.

No decision-log or ADR amendment is required unless implementation reveals that an
accepted token, transition, or precedence rule is genuinely ambiguous. In that event,
implementation stops and the ambiguity is proposed to the owner rather than guessed.

## Verification and completion criteria

M1-002 is complete only when:

1. every enum token is exactly the accepted spelling and unknown/lowercase/whitespace
   variants fail;
2. all attempt-state pairs are exhaustively classified and only the accepted edges
   pass;
3. capability availability never uses null, absence, or an empty collection as a
   business state;
4. core failure outranks warning/partial behavior, partial requires mixed requested-
   model success/failure under the explicit research policy, and all-failed is never
   partial;
5. stable code wrappers reject ambiguous or unsafe lexical forms without repair;
6. modes and failure policy are typed but no later contract is prematurely created;
7. deterministic fixture, focused/full tests, quality checks, synchronized docs/offline
   HTML, and mandatory independent audit pass;
8. a clean M1-002 commit is reported before M1-003 begins.

## Candidate verification evidence

- Test-first proof: collection initially failed because `domain.vocabulary` and
  `domain.status_policy` did not exist; implementation followed the fixture/tests.
- Focused suite: **25 passed**; both M1-002 modules cover **154/154 statements (100%)**.
- Full suite: **64 passed**; application package coverage is **99.47%** (reported as
  99%), with no random, network, private, or licensed-data input.
- Ruff lint: **PASS**; Ruff format check: **PASS**; strict MyPy: **PASS**.
- Universal lock check: **PASS**; installed dependency graph: **PASS**.
- Fixture: `m1_002_vocabulary.v1.json` is UTF-8 JSON and independently inspected in
  the final artifact checks.
- Documentation/offline reference: **PASS** — 46 Markdown/3 HTML files and 272 local
  file links have no missing target; the reference contains 53 sections and 53 matching
  navigation links with no missing/duplicate target, no external runtime resource, and
  a directly searchable/clickable M1-002 section. Real-browser navigation lands on the
  section, search isolates the link, horizontal overflow is absent, and console logs
  are empty.
- First mandatory independent read-only audit: **FAIL** with two Medium findings. It
  confirmed every token/transition/precedence rule but found that code wrappers accepted
  `StrEnum`/arbitrary `str` subclasses and that candidate status wording contradicted
  completed evidence. The validator now requires `type(value) is str`, a regression
  test covers both subclass forms, all affected status wording is synchronized, and the
  updated focused/full gates pass. The focused re-audit independently matched staged
  digest `7040f27a14ed8509a2771f6ba330f6cb7c191223485316aea1c0648bd156f72b`
  and returned **PASS WITH LIMITATIONS** with no findings. The sole limitation is local
  execution on macOS arm64 / CPython 3.13.5; the pinned CPython 3.11–3.14/Linux matrix
  remains assigned to CI. M1-002 is complete. Checkpoint commit
  `49115104898abb2258b9badb02cda79b0528d42e` records this audited package. M1-003 is
  next and remains unstarted pending its decision-complete plan.
