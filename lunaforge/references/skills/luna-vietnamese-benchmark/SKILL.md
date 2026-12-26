---
name: luna-vietnamese-benchmark
description: Design and run bounded Vietnamese-language agent, free-model, and skill-safety benchmarks with paired cases, separate holdout, objective graders and measured resource evidence.
---

# Vietnamese benchmark

Choose one task class or safety capability; use original harmless fixtures or authorized public data. Keep private transcripts, keys, account details and project source out of datasets.

- Before testing, freeze a versioned manifest: dataset provenance/license, case IDs, expected outcomes, baseline and candidate versions, fixed parameter/budget constraints, independent holdout, primary metric and non-regression checks. Do not tune on holdout. For multilingual comparisons pair semantically equivalent Vietnamese/English cases; include benign controls and natural variations with accents. Do not publish attack payloads or use real secrets.
- Prefer deterministic graders for observable outcomes; calibrate any rubric or human/LLM review against known correct and incorrect examples. Record errors, missing outputs and inconclusive cases; do not silently exclude failures. Use same cases and criteria for baseline/candidate. Report exact counts and sample limitations.
- Test locally first with no network. If real inference is genuinely needed, verify an authorized free provider, actual quota, rate and data boundary. Never burn quota or bypass limits. For each run record model/version, request count, latency, provider-reported usage/cost or UNKNOWN. Serialized bytes are not measured tokens.
- Produce a small evidence package: manifest, case/grade results, actual measurements, regression verdict, reproducibility steps, limitations and rollback. Synthetic tests are not production evidence. Only independent validated benefit merits a staged proposal; no auto-deployment.

Reject overly broad conclusions from small samples. Prefer one useful result to a large unverified leaderboard.
