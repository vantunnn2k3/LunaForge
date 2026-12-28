# Quality gate and fault recovery

Define outcome checks before starting. Prefer actual behavior at the entry point the user uses, plus boundary/error/regression, lint/build or independent review as appropriate. A synthetic test is not runtime evidence. Label PASS, FAIL, INCONCLUSIVE or NOT RUN, and link the exact version/artifact in the private project record. A model answer is not proof.

Use `work_gate` for requirements and `ops_v2.write_gate` for proposed scoped write readiness; they do not execute tools. Require current ticket/source, actual proof for each acceptance criterion and safety/rollback before completion. Never invent a reviewer or a receipt; demo uses synthetic values only.

On errors:
- Save checkpoint and classify scope. Network transient: limited retries with exponential backoff and jitter; respect provider wait times. Do not repeat the same failed approach unchanged. Auth, cost or permission: stop that route; isolate approval need. Logic: reproduce and fix root cause, rerun focused and regression tests.
- Ambiguous write/timeout: inspect actual resulting state and idempotency/receipt before retrying. Do not overwrite blindly. If local lock may still be held, reconcile instead of stealing. A circuit breaker closes a failed route; after cooldown verify one permitted probe, otherwise keep it unavailable. Only fail over to a verified separate eligible provider permitted by terms and data scope.
- Continue independent tasks; avoid losing completed work. Preserve evidence, rollback to last known version if justified and authorized, stop resources when no longer in use.

Measure actual time, attempts, recovery, resource units and verified outcome. Unknown is UNKNOWN, not zero. Do not extrapolate fixture metrics to production. Research and updates must compare the same criteria against a legitimate baseline, distinct holdout, explicit quality/safety and rollback, and independent evidence before adoption.

## Report a repeated agent benchmark without overstating autonomy
For a measured evaluation, freeze the comparison contract (model, input set, harness, evaluator, budgets, interventions, retry policy), hash it, and keep one row per actual attempt. Classify autonomous success, assisted success, terminal failure, timeout or invalid evaluation separately. Never drop invalid attempts or count retries as additional delivered tasks. Treat a single synthetic model response as a scoped pilot, not a production assessment. Keep cost and latency populations labeled; unknown usage is unknown.

The optional local `evaluation-report` command accepts a JSON array of rows with exactly these keys: `attempt_id`, `task_id`, `retry_index` (starting at 0), `contract_sha256` (64 lowercase hex), `outcome` (one of autonomous_success, assisted_success, failure, timeout, invalid), `duration_ms` and `tokens` (measured nonnegative number/integer respectively or null). It enforces unique attempts, contiguous retry indices and a common contract; it reports outcome-specific latency and coverage counts. It does not inspect evidence or certify readiness. Compare only equivalent frozen contracts. Keep eventual task delivery unavailable until the retry policy and terminal results are independently reconciled.

```sh
python -B luna-little-library/scripts/luna_little_library.py evaluation-report /path/to/attempts.json
```

When a recurring rule can be enforced with a type, lint check, test, or gate, implement that observable check rather than accumulating prose. Preserve public API docs, safety rationale, license notices, and essential external constraints; do not mass-delete comments. Before changing a gate, freeze a test fixture demonstrating the actual failure. See [sources](sources.md).
