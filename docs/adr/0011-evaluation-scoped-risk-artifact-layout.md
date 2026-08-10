# ADR-0011: Scope risk artifacts by evaluation method

- Status: **Accepted**
- Proposed: 2026-08-10
- Accepted: 2026-08-10 by the project owner under D112
- Owners: Project owner and Codex
- Decision: D119
- Related decisions: D030, D074, D109–D112, D118
- Activation: effective in the Milestone 3 checkpoint; no legacy migration applies

## Context

D118 deliberately gives one configured delta-normal model identity both the
`ANALYTICAL` and `NORMAL_MONTE_CARLO_VALIDATION` capabilities. The previously accepted
physical layout placed `model-result.v1.json`, `diagnostics.v1.json`, and all model
tables directly below `models/<registered-model-slug>/<model_id>/`. Two evaluation
results for that same model therefore resolved to the same filenames and table
directories even though their logical primary keys included `evaluation_method`.

The mandatory Milestone 3 audit found this collision before any M3 milestone
checkpoint or released M3 artifact existed. Resolving it changes a public storage path,
so D112 required owner disposition; D110 could not choose the layout automatically.

## Decision Drivers

- preserve the accepted model and fitted-model identity meanings;
- permit every enabled `(model_id, evaluation_method)` result to coexist in one sealed
  attempt;
- keep capability paths deterministic, closed, and independently verifiable;
- avoid filename conventions that must be repeated across every artifact type; and
- avoid an invented legacy migration when no released M3 artifact exists.

## Options Considered

### Give each evaluation method a different model ID

Rejected. Evaluation capability is already part of the configured model descriptor,
and changing `model_id` per evaluation would contradict D118 rather than fix physical
placement.

### Add the method to every filename and table-directory name

Rejected. This can avoid individual collisions but duplicates the discriminator in
every schema path, is easier to apply inconsistently, and leaves no single canonical
evaluation boundary.

### Add one closed evaluation-method namespace

Accepted. It preserves all logical identities and gives every enabled evaluation one
unambiguous physical root.

## Decision D119

The canonical evaluation root is:

```text
models/<registered-model-slug>/<model_id>/evaluations/<EVALUATION_METHOD>/
```

`<EVALUATION_METHOD>` is the exact case-sensitive closed contract token, such as
`ANALYTICAL`, `NORMAL_MONTE_CARLO_VALIDATION`, or `EMPIRICAL_HISTORICAL`. It is derived
from the validated model-result record and never from an unchecked user path value.

Each evaluation root contains only capability-applicable artifacts:

```text
model-result.v1.json
diagnostics.v1.json                         # when applicable
tables/risk-summary.v1/part-NNNNN.parquet
tables/contribution.v1/part-NNNNN.parquet  # when applicable
tables/scenario-pnl.v1/part-NNNNN.parquet  # when applicable
tables/tail-scenario.v1/part-NNNNN.parquet # when applicable
tables/tail-scenario-position.v1/part-NNNNN.parquet # when applicable
```

The logical primary keys continue to include `model_id` and `evaluation_method`.
`model_id`, `fitted_model_id`, calculation identity, algorithm identities, capability
meanings, schema version `1.0`, and financial conventions do not change. Readers must
derive the expected path from the closed slug, model ID, and evaluation method in the
record, reject any mismatch, and reject a duplicate `(model_id, evaluation_method)`.

No compatibility alias or migration is created. The collision was found before the
first M3 checkpoint and before any released M3 artifact, so the evaluation-scoped path
is the only valid M3 v1 physical layout.

## Consequences

- Analytical and normal-MC validation results for the same delta-normal model can be
  sealed and read together without overwrite or path ambiguity.
- Capability references have one common evaluation-scoped prefix.
- Adding a later method does not change configured model identity merely to obtain a
  unique path.
- Existing pre-M3 artifacts are unaffected because they do not implement the M3 risk
  artifact inventory.

The accompanying audit remedies enforce already accepted controls rather than add new
decisions: failed/cancelled attempts expose no model artifacts; every decoded model
record must match the sealed package calculation/attempt; and normal-MC availability
is backed by complete, internally reconciled stream, allocation, and replicated-
precision evidence.

## Verification

- seal and read analytical and normal-MC results with the same `model_id` and assert
  distinct evaluation roots;
- reject a record whose physical evaluation path differs from its closed method;
- reject duplicate `(model_id, evaluation_method)` results;
- reject correctly re-signed cross-package calculation/attempt lineage;
- reject failed-attempt model artifacts even when checksums and seal are valid; and
- round-trip complete normal-MC diagnostics and reject re-signed precision tampering by
  independently recalculating its retained evidence.

## Owner Disposition

Accepted as recommended by the project owner on 2026-08-10. D119 is effective for the
Milestone 3 artifact package and its focused audit remedies.
