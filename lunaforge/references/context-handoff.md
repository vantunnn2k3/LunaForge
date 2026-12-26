# Context and handoff

Keep the source of truth with the project; private state stays separate from reusable skill. Store only relevant bounded metadata. Each task packet should contain scope, exact version/source, current goal, acceptance and constraints, relevant evidence and next validation. Choose the smallest useful context and only authorized recipients. Use source references and exact slices, not entire chat history/codebase. Never put actual keys, passwords or personally identifying details in shared memory.

The generic `scripts/core/resource_index.py` validates project/resource partition and access evidence; `context_v2.py` creates bounded packets (three references maximum, eight thousand UTF-8 bytes), fresh approval/fingerprint checks and same-session deltas. These are local functions: the coordinator must actually verify the scope/grant and observed source. A hash does not authenticate access, and bytes do not measure model tokens. Do not send payloads to a provider based on this module alone.

Keep a short HANDOFF.md or project-owned equivalent: goal; active ticket/version; last verified result; blockers; next action; evidence and rollback. Refresh exact state before taking over; do not clone ongoing tasks or infer running worker status. On handoff retire prior ticket after worker has stopped, use approved transfer and one authoritative board. Do not save secrets or copy another user's data into any package.

Storage: `storage.py` only plans verified folder/category lookup, content matching and authorized write actions. Connect a storage provider only with owner approval; ensure exact parent and audience, no personal files moved. Actual write/readback must use that provider's own tools and scope.
