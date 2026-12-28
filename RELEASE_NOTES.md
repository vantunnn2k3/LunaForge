# Luna’s Little Library 0.3.1 — maintenance update

- Fixes two cross-pool weekly planner errors: do not propose a task already in flight elsewhere; keep a forecast bound to its verified pool and reconcile conflicts.
- Adds three targeted regression tests, with the existing local test suite retained.
- Clarifies scoped memory receipts and proactive evidence-driven workflow improvements; no background monitoring or dispatch is enabled.
- Reject malformed binding and estimate version metadata (including boolean values); retain fail-closed planning.
- Hold both planner alternatives when any pool's commitment identities are structurally ambiguous; retain verified unrelated quota-only failures and explicit relevant commitment checks. The contracts CLI now refuses non-list, unknown and duplicate packet records. Commitment task IDs now share the board validator exactly, including well-formed foreign IDs; pool and worker identifiers retain their existing rules.
- Use the current CLI on projects initialized with the new metadata directory; v0.3.0 does not recognize it, and its init could create a second legacy board. Reconcile any conflict manually.
- Local suite: 552/552 synthetic tests, 52/52 manifest entries. These are not live dispatch or token-savings evidence.

# Luna’s Little Library 0.3.0 — verified local workflow upgrade

- Adds scoped peer job envelopes, outbox, room delivery guard, quota window normalization, weekly planning and independent quality binding. These are local planning/evidence helpers; actual external execution and distributed fencing remain unverified.
- Rejects stale acceptance receipts, malformed file metadata and MIME mismatches, raw private failure messages and invalid reset display strings. Isolates observer state; bounds freshness and rejects implausibly old rollover evidence and unrepresentable local timestamps; known short-window reset gates the proposed stage without changing weekly ranking. No automatic rollover or quota spend.
- Local Python standard-library release candidate: 541/541 synthetic tests and 52 manifest entries verified. All 12 targeted regression/positive controls passed after fixes; clean archive verification remains required before publication. No claims of live model dispatch, token savings or production readiness.
- Code MIT, docs CC BY 4.0. Generic public-safe materials only; user projects and credentials are not included.

# Luna’s Little Library 0.2.1 — public starter release

- Added beginner and builder paths, Vietnamese README, explicit permission preflight and scoped approval workflow.
- Retains the 0.2.0 code and local tests without modifying the runtime or quota policy. The default public-core weekly reserve is documented in coordination.md.
- Code MIT; guides CC BY 4.0, with upstream attribution. No private project source, account or memory.
- Local run on Python 3.12.16: 325/325 synthetic tests PASS; 35 manifest files verified. Demo selected two independent tasks and held dependency/conflict/unknown provider, rejected out-of-scope write, and made zero external requests. No claim of live multi-agent dispatch, token savings or production readiness.

# Luna’s Little Library 0.2.0 — private release candidate

- Reuses all eight original reviewed core modules and the five skill entrypoints.
- Added two offline, standard-library, read-only CLI tools: catalog-preview and evaluation-report. Discovery strictly produces candidates, never approval or installation. Attempt reporting distinguishes assistance, invalid cases and retry populations; incomplete or mixed evidence is not a readiness decision.
- Extended existing skill security and quality guides with bounded review, provenance, permission/data flow and enforceable evidence checks. Source attribution and terms are documented in references/sources.md; no third-party skill package, hooks, full index, or runtime data included.
- The preview was exercised on the 3,967-record catalogue metadata projection of the pinned AAS release; the raw catalogue is not bundled. Offline regression and fresh-copy checks are required before activation.
- No automatic model dispatch, new account, paid API, sandbox change, public license grant, or background service. Existing project state and prior archive stay intact.

# Luna’s Little Library 0.1.0 — private release candidate

- One portable entry skill, four specialist skill modules, five workflow reference guides and eight reviewed standard-library core modules (from Master v2.1.0).
- New local beginner CLI: verify, demo, selftest, init, status, add, contracts, plan and route. The route is a proposal; external dispatch is not implemented.
- Original synthetic regression suites reused (project-like fixture names anonymized; local CLI test path fixed for packaging). Five additional end-to-end wrapper tests exercise initialization, duplicate refusal, stale state, reviewed contracts, planning, scope and route HOLD, strict JSON and tamper-before-import refusal.
- 310/310 synthetic tests passed on the cloud Linux/Python environment. A repeat run with inherited socket-denial filter passed the same 310 tests (IPv4, IPv6 and Unix socket creation denied). The demo completed a synthetic task and held an unverified provider; no external provider request. Format checks for the entry skill and four specialist skills passed.
- This is not evidence of live provider integration, production behavior or universal client compatibility. Unknown provider data remains HOLD. No credentials, personal state, paid calls, remote fencing, runtime security changes or public license grant.
- For upgrades, use a new versioned archive after review/test and compare its trusted external SHA256. Keep the prior version to roll back. Do not run updates automatically or replace a project's existing state.
