<div align="center">

# 🌙 Luna’s Little Library

*Formerly LunaForge. The repository has moved to its new name; existing releases, checksums, skill ID and CLI paths are unchanged.*
### Turn an AI assistant into a disciplined, evidence-driven teammate.

**One download. Five agent skills. An offline Python toolkit for planning, coordination, quota-aware routing and verification.**

[**⬇ Download v0.3.0**](https://github.com/vantunnn2k3/LunaLittleLibrary/releases/latest) · [Quick start](#quick-start) · [For builders](#for-builders) · [Tiếng Việt](README.vi.md)

**Python 3.10+ · Standard library only · No API key required for local use · MIT code / CC BY 4.0 docs**

</div>

## Why Luna’s Little Library?

AI agents are good at producing answers. Managing work across them is harder: duplicate tasks, lost context, unverified “done” reports, missing permissions, and wasteful model calls.

Luna’s Little Library gives your assistant a practical workflow and local tools to address those problems. Start with one assistant; scale to a team when you actually need it.

| Without a workflow | With Luna’s Little Library |
|---|---|
| Repeat the same task or collide on files | Stable task IDs, dependency and write-scope checks |
| Discover missing permissions halfway through | Permission preflight; ask for necessary approvals early |
| Send the entire project to every model | Small, scoped handoff packets |
| Pick a model without checking its limits | Quota-aware, permission-aware **planning** |
| Trust an agent's “done” message | Observable acceptance criteria and result receipts |
| Restart from scratch after an error | Checkpoints, bounded retries and recovery |

## Quick start

### 1. Download and verify

Download the versioned ZIP and SHA-256 checksum from [Releases](https://github.com/vantunnn2k3/LunaLittleLibrary/releases/latest). Compare the checksum before extracting into a temporary review folder.

- Windows PowerShell: `Get-FileHash .\<downloaded-release>.zip -Algorithm SHA256`
- macOS: `shasum -a 256 <downloaded-release>.zip`
- Linux: `sha256sum <downloaded-release>.zip`

Stop if the digest differs. A checksum checks integrity, not the safety of all code.

### 2. See it work offline

Open a terminal in the extracted release folder. Python 3.10+ is required for the CLI; use `python3` if your system uses that command.

```bash
python -B lunaforge/scripts/lunaforge.py selftest
python -B lunaforge/scripts/lunaforge.py demo
```

The synthetic demo selects two independent tasks, holds a dependency and a conflicting scope, rejects an out-of-scope write, verifies a receipt, and holds an unknown provider. No API call or external dispatch.

### 3. Start with your own assistant

Copy only the verified `lunaforge/` skill folder into your client's supported skill location, or explicitly give your assistant the [SKILL.md](lunaforge/SKILL.md) and relevant references. Don't overwrite an existing installation without review. Client support varies; see [Agent Skills](https://agentskills.io/home) and your client's official instructions.

Paste this prompt:

> Use the downloaded workflow skill for my project. Start by confirming my goal, scope and acceptance criteria. Check the permissions you will need and ask for missing decisions before automating. Reuse my existing board, plan independent tasks, verify the result and report what actually happened.

**Not a coder?** Follow the same workflow manually with your assistant. The CLI is optional; without it, mark CLI verification as not run.

## For builders

```mermaid
flowchart LR
    A[Goal and acceptance] --> B[Permission preflight]
    B --> C[Scoped tasks and dependencies]
    C --> D[Budget and provider plan]
    D --> E[Authorized execution]
    E --> F[Quality gate and evidence]
    F --> G[Checkpoint and handoff]
    G --> C
    B --> H[Missing permission: HOLD affected step]
    F --> I[Failure: recover or report blocker]
```

Luna’s Little Library **plans and verifies local metadata**, not external actions. The operator or assistant uses their authorized tools for real execution.

| Component | Purpose |
|---|---|
| [Master skill](lunaforge/SKILL.md) | Entry point and lazy-load routing |
| [Coordination](lunaforge/references/coordination.md) | Task contracts, scheduling, provider eligibility and quota gates |
| [Quality & recovery](lunaforge/references/quality-recovery.md) | Evidence checks, bounded retries, attempt reports |
| [Context & handoff](lunaforge/references/context-handoff.md) | Short packets and durable state |
| [Skill security](lunaforge/references/skill-security.md) | Preview candidates, inspect permissions and provenance before activation |
| [Python CLI](lunaforge/scripts/lunaforge.py) | Verify, demo, init, status, plan, route and reporting |

Initialize local metadata inside an **existing** project directory only when you want it:

```bash
python -B lunaforge/scripts/lunaforge.py init /path/to/existing-project --id my-project
python -B lunaforge/scripts/lunaforge.py status /path/to/existing-project
python -B lunaforge/scripts/lunaforge.py --help
```

Read the [setup guide](lunaforge/references/setup.md) for exact contracts and planning. Existing boards remain authoritative. No model credentials are stored by the starter.

Four specialist skills: [user demand](lunaforge/references/skills/luna-user-demand/SKILL.md), [OSS research](lunaforge/references/skills/luna-oss-research/SKILL.md), [Vietnamese benchmarking](lunaforge/references/skills/luna-vietnamese-benchmark/SKILL.md), [community documentation](lunaforge/references/skills/luna-community-docs/SKILL.md).

## Proof and limitations

**541/541 local synthetic tests passed** and all 52 manifest entries verified for v0.3.0. The release includes a reproducible regression suite and a deterministic demo. Check [release notes](RELEASE_NOTES.md) and run the suite yourself. Local tests aren't proof of live model dispatch, token savings, or production readiness.

No hosted daemon, credential store, live API dispatch, distributed locks, automatic external installation, guaranteed token savings or special model access. Unknown permissions or quota stay on HOLD. Do not bypass platform limits or mandatory confirmations.

## Contribute

Try the demo, report reproducible issues, propose a narrow improvement, and include a test or evidence. Do not include secrets, private project data or real credentials in reports. See [CONTRIBUTING](CONTRIBUTING.md).

Code: [MIT](LICENSE). Guides and skill text: [CC BY 4.0](LICENSE-DOCS.md), with [upstream attribution](lunaforge/references/sources.md). No affiliation or endorsement by the clients or projects mentioned.
