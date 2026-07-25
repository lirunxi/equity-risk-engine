# Project instructions for Codex

## Mission

Build a reproducible, explainable equity market-risk engine. Statistical sophistication must never outrun data integrity, contract clarity, or verification evidence.

## Working rules

- Read the relevant definition, architecture, and decision records before editing code.
- Work on one accepted milestone or bounded backlog item at a time.
- Do not change financial conventions implicitly. Propose a decision-log update first.
- Do not add options, global assets, intraday data, regulatory capital, dashboards, or live trading unless the scope is explicitly expanded.
- Preserve frozen-position hypothetical P&L as the primary backtesting target.
- Prevent look-ahead bias in every data query, cache, fit, and backtest.
- Keep model-specific code behind the common market-model contract.
- Keep valuation independent of scenario generation.
- Treat VaR as a positive loss number in public results.
- Store raw scenario P&L internally as signed values: gains positive, losses negative.
- Require deterministic seeds and complete run lineage.
- Never silently repair missing prices, invalid covariance matrices, failed calibrations, or unsupported instruments.
- Prefer explicit failures or documented approved fallbacks.

## Verification rules

- Add or update tests with every behavior change.
- Use synthetic distributions with known properties for statistical tests.
- Prove normal Monte Carlo convergence against analytical delta-normal VaR.
- Test future-data exclusion explicitly.
- Test scenario reproducibility.
- Test sign and quantile conventions.
- Report statistical tolerance and randomness-control choices.
- Run the smallest discriminating test first, followed by the relevant suite.

## Change control

Changes to any of the following require an Architecture Decision Record (ADR) or decision-log entry:

- public schemas or interfaces;
- return, P&L, VaR, or ES conventions;
- supported instruments or currencies;
- backtesting target;
- model promotion or fallback policy;
- material dependencies;
- data source or corporate-action treatment;
- storage format;
- release acceptance thresholds.

## Definition of done

A task is complete only when:

1. implementation matches an accepted requirement;
2. tests demonstrate the intended behavior;
3. lineage and error behavior are preserved;
4. relevant documentation is updated;
5. no unresolved material ambiguity is hidden;
6. the worktree contains no accidental generated artifacts.
