# Offline planning and evidence helpers

These standard-library helpers are opt-in local programming interfaces under `scripts/core` (not automatic CLI routing). Run `python -B scripts/lunaforge.py selftest` from the skill directory. Review the synthetic tests for exact contracts before using them.

- `reset_parser.py`: normalize caller-supplied, verified account-window observations. Keep approximate UI countdowns separate from exact server timestamps. Unknown, mismatched, stale or unverified observations remain unknown. No account API access or rollover inference from a rounded countdown.
- `weekly_planner.py`: plan against verified shared-pool weekly demand and estimates. Short windows are eligibility checks, not ranking priorities. Retains the existing router gates, requires live recheck; no provider calls or reservation.
- `artifact_reducer_v1.py`: bounded local JSON/CSV QA report reduction; requires expected digest and authorized scope. Stable aggregate counts and opaque case references; raw detail is excluded. Never publish real hashes or case mappings without approval.
- `knowledge_closeout.py`: check exactly scoped research dispositions and caller-attested evidence; only HTTPS URLs without userinfo, query, fragment, controls or encoded host accepted. No fetching or authentication. A validated evidence field is not independent evidence verification.
- `peer_job_envelope.py`, `room_delivery_guard.py`, `peer_outbox.py`: opt-in local coordination, duplicate/replay protection and metadata-only final-delivery planning. Keep immutable origin, separate work/delivery states, and versioned local claims. No connector, sender, remote fencing, external job dispatch or live authorization. Never store raw chat IDs, tokens or payloads. Caller attestations require independent verification. Use isolated SQLite and one writer for real external targets.

The classifier candidates that failed independent holdouts are not included. All examples are synthetic, not benchmarks of live models or token savings. No paid fallback, new permission, account switching, or automatic activation.
