# Project setup / Khởi động

Ask only for what changes the result and cannot be checked safely: goal, target audience, project boundary, acceptance tests, authorized storage and tools, time/cost limits and prohibited actions. Confirm the current repo/branch or folder rather than guessing. The skill never grants permission.


## Permission preflight

Before enabling automation or dispatch, list foreseeable steps and exact minimum access: roles, read/write scope, data destinations, tools/connectors, costs/quotas, schedules, and result/notification routes. Verify existing grants; consolidate missing predictable approvals into one owner decision before starting. Describe purpose, scope, duration, limits, and revocation. Do not request blanket permissions. After approval, verify actual tool capability and scope with safe readback; do not infer authorization from a prompt, task checksum, queue entry, or another account's approval. Record receipt, source/time and boundaries without storing secrets. A separate platform-mandated confirmation must still be honored. If an unforeseeable new permission is missing, hold only the affected task, request a scoped decision, and continue safe independent work. Do not claim automatic dispatch or background operation without real end-to-end evidence.

If a usable task board already exists, keep it authoritative and follow its ownership/concurrency rules. Otherwise initialize local state (Python 3.10+, standard library). The install directory remains separate from the project.

After comparing the trusted release archive SHA256, extract into an inactive review folder and run from the extracted package root. Only copy/activate the skill once verification passes:
```sh
python -B luna-little-library/scripts/luna_little_library.py selftest
python -B luna-little-library/scripts/luna_little_library.py init /path/to/existing-project --id my-project
python -B luna-little-library/scripts/luna_little_library.py status /path/to/existing-project
```
On Windows, use your existing project directory and the Python launcher available to you. Do not place the skill folder inside the project state. If commands cannot run, use the workflow manually and mark code verification NOT RUN.

The new project contains .luna-little-library/board.json, requirements.json, packets.json, reviewed-contracts.json, providers.json and HANDOFF.md. All inputs begin empty. No model, key or access is configured. The metadata is not a replacement for project source version control. Keep it private and exclude private state from external releases.

For an example safe workflow, run `python -B luna-little-library/scripts/luna_little_library.py demo`. It uses ordinal synthetic tasks and proves planner conflict handling, ticket/scope rejection and an unknown-provider HOLD; it does not dispatch anything. Actual project work must be separately tested.

## First real task
Record one meaningful task and exact write scope with an observable goal and acceptance tests. Read board status first; use its SHA256 and rev:
```sh
python -B luna-little-library/scripts/luna_little_library.py add /path/to/existing-project --id docs --intent "document setup" --goal "write verified setup guide" --origin "owner request" --writes docs --rev REV --sha SHA256
```
Replace placeholders with fresh values. The coordinator uses the existing task CLI for claim/authorize/result/transition, not manual board overwrites. See [coordination](coordination.md). If user approval is required, mark that task blocked and keep the rest moving.

Not every step needs an agent: choose the smallest adequate tool. Ask before irreversible, security-sensitive, externally communicating, new-account/billing or otherwise unapproved actions. Check results and costs in actual services.
