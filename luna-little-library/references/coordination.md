# Coordination: task scheduler, router, quota and worker pool

## One authoritative board
Assign stable task ID, intent, goal, dependency, exact writes, acceptance, source version and owner/session/ticket. Compare equivalent existing work; ready is not doing; done is immutable. For changed requirements, create a distinct successor/delta. Keep write scopes disjoint; synchronize one integrator for shared files. Read-only reviewers do not gain write authority.

The local helpers are:
- `scripts/core/tasks.py`: revision/SHA check and cooperative local claims/readback; run `python -B .../tasks.py BOARD check` for current rev/hash, then `... claim|authorize|accept|transition|handoff|outcome --help`. Never steal a lock or retry an unknown result blindly.
- `scripts/luna_little_library.py add`: new tasks or successor via `--predecessor` and `--delta`; needs --rev and --sha.
- `scripts/core/ops_v2.py`: `schedule`, `contract_digest`, `route_worker`, `research_surplus`, `write_gate`, `compare_experiment`. These pure functions propose; do not execute.
- `scripts/core/work_gate.py`: requirements and owner-question isolation. `storage.py` handles validated private folder routing/metadata, not network calls.

For the planning CLI, fill project `packets.json` with task packets (see [example](../assets/task-packet.json)); require exact scope, known dependencies, observed acceptance and no secrets. Read `luna_little_library.py contracts PROJECT` to compute candidate hashes; review the exact packet and write the approved hashes into `reviewed-contracts.json` only after confirming them as coordinator. Hashes are checksums not signatures or approvals. Then run `luna_little_library.py plan PROJECT --workers 2`. Held tasks identify missing requirements/conflicts/capacity.

## Routing & quotas
Use direct/local deterministic work first; then genuinely free model/provider whose readiness, task capability, account/pool, scope, data authorization, remaining quota/unit/reset and cost are actually verified. Prefer high capability for important work instead of repeated weak attempts; plan using verified positive weekly allowance and estimated actual demand, without a fixed percentage reserve. A short window only gates eligibility, not weekly ranking. If a verified short reset falls before a proposed stage finishes, split at an independently verifiable checkpoint or recheck; do not rely on a future reset to grant allowance. Unknown exact reset stays unknown; no automatic authorization. Never spend quota for its own sake. A plan is not authorization or actual expenditure. The code's `luna-local` is a local coordinator role label, not proof of identity. Exact observations must come from the owner-approved service. Unknown, stale or expired data must HOLD. Never infer token counts from percentages or multiply shared account pools. No account/IP/key switching to bypass quotas.

An assistant may manage the provider snapshot in `providers.json` with no actual access keys. Run `luna_little_library.py route PROJECT --task TASK_ID` after a reviewed plan; the core router accepts a packet plus authorized observed provider records. The result is a proposal only. Study the module's exact schema and tested fixture patterns rather than invent readiness. `research_surplus` accounts for primary demand and concurrent requests from the same pool and returns proposals only; no automatic reserve/dispatch/cancel. Reconcile rate limits using Retry-After; no paid fallback.

## Parallel work
Narrow tasks by independent scope; the coordinator works too. Max workers fits actual platform/quotas, not aspirational count. Claim and verify before a real side effect. Record real start/end, not apparent concurrency. Independent review for consequential changes; verify result exactness before accepting. Local file locks only protect cooperating participants and do not prove remote fencing. If remote lock/permission unknown, keep one writer or read-only.
