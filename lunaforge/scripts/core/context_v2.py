"""A26 bounded context packets; local pure helper, not authorization or a connector.

The trusted coordinator supplies fresh provider and recipient authorization on
every invocation. Never manufacture observations from the index. Cache stores
only fingerprints; no text, credentials or payload. No token estimates.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit

from resource_index import BAD, HASH, REF, authorize, ident, need, scope_info, validate

MAX_CARDS = 3
MAX_CHARS = 4200
MAX_BYTES = 8000
MAX_SLICE_CHARS = 700
MAX_SLICE_BYTES = 1400
EXTRA_SECRET = re.compile(r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bxox[baprs]-[\w-]{8,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+")
CONTACT = re.compile(r"(?i)\b[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|(?:\b(?:phone|tel(?:ephone)?|mobile|điện thoại|sđt)\s*[:=]\s*|\+)(?:[0-9][ .()-]*){7,15}")
TASK_FIELDS = set("project recipient task_id task_version head input_hash objective acceptance read_ids decisions tests checkpoint next model tool rules skills".split())
AUTH_FIELDS = set("allowed fresh scope task_id task_version repo head recipient read_ids sources grant_hash permission_hash".split())
# Current canonical resource index uses descriptive evidence strings, not an
# enum. Explicitly allow reviewed labels at the present registry revision only.
# New labels require review/extension; never infer VERIFIED from keywords.
VERIFIED_INDEX_EVIDENCE = frozenset({
    "VERIFIED",
    "metadata/hash checked; Studio NOT RUN",
    "exact 10-line source slice checked; no new install",
    "review patch exact; HQ raw snapshot checked; provider/UI deployment NOT RUN",
    "visible actual marker + exact bounded reader matched; no reward proof",
    "23 scheduler/6 oracle/26 reader/4 restore tests and independent R2 focused PASS, runtime NOT RUN",
    "actual restore and off verified; no diagnostic runtime",
    "19 Luau mock/5 compile; 15 parser/12 reader independent PASS; actual smoke NOT RUN",
    "Actual infrastructure attempt/off verified; no smoke or game PASS",
    "26/26 synthetic PowerShell independent PASS, actual VPS NOT RUN",
    "Actual bounded RCA output and deallocation verified, engine NOT RUN",
    "84 independent synthetic PowerShell assertions PASS; actual VPS R5 NOT RUN",
    "exact code reviewed; 28/28 offline tests PASS",
    "exact file route read; external auto-load NOT RUN",
})


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def permission_fingerprint(authority):
    """Bind exact approved descriptors/recipient to caller-observed grant hash.

    This checksum detects mismatches, not a signature/authentication mechanism.
    Only the trusted coordinator may construct the fresh authority envelope.
    """
    return digest({k: authority[k] for k in sorted(AUTH_FIELDS - {"allowed", "fresh", "permission_hash"})})


def sha(value, label):
    need(type(value) is str and HASH.fullmatch(value), "invalid " + label)


def safe_text(value, name, limit=300, byte_limit=800):
    need(type(value) is str and bool(value.strip()) and len(value) <= limit
         and len(value.encode("utf-8")) <= byte_limit and not BAD.search(value)
         and not EXTRA_SECRET.search(value) and not CONTACT.search(value) and not any(ord(c) < 32 and c not in "\n\t" for c in value),
         "invalid/unsafe " + name)
    for url in re.findall(r"https?://[^\s<>]+", value, flags=re.IGNORECASE):
        parsed = urlsplit(url)
        need(parsed.scheme.lower() == "https" and parsed.netloc and not parsed.username
             and not parsed.password and not parsed.query and not parsed.fragment,
             "unsafe URL in " + name)


def safe_metadata(value):
    """Guard every emitted metadata string, including nested locator fields."""
    if type(value) is str:
        safe_text(value, "metadata", 500, 1000)
    elif type(value) is dict:
        for k, v in value.items():
            safe_text(k, "metadata key", 100, 150)
            safe_metadata(v)
    elif type(value) is list:
        for v in value:
            safe_metadata(v)
    else:
        need(value is None or type(value) in (int, bool), "invalid metadata type")


def entries(items, name, *, limit=5):
    need(type(items) is list and len(items) <= limit, "invalid " + name)
    for item in items:
        safe_text(item, name)
    need(len(set(items)) == len(items), "duplicate " + name)


def versions(items, name):
    need(type(items) is list and 1 <= len(items) <= 6, "invalid " + name)
    seen = set()
    for item in items:
        need(type(item) is dict and set(item) == {"id", "version", "hash"}, "invalid version entry")
        ident(item["id"], name)
        safe_text(item["version"], name, 100, 150)
        sha(item["hash"], name)
        need(item["id"] not in seen, "duplicate version entry")
        seen.add(item["id"])


def packet(request, authority, references, index, registry, *, source_tokens=None):
    """Build from a single project partition and fresh trusted observations.

    authority.fresh/allowed and each reference fresh are coordinator observations,
    not evidence generated by this library. The permission fingerprint binds the
    exact approved recipient and source/slice descriptors to observed grant hash.
    A malicious caller able to replace the entire authorization envelope can lie;
    this checksum is not a signature. Only trusted coordinator may attest that
    slice descriptors were freshly fetched/verified for the remote range.
    Never send result to a worker without checking recipient authorization.
    """
    need(type(request) is dict and set(request) == TASK_FIELDS, "invalid packet fields")
    project = ident(request["project"], "project")
    task = ident(request["task_id"], "task")
    _, repo, _ = scope_info(registry, project)
    need(project != "shared", "project scope required")
    need(type(authority) is dict and set(authority) == AUTH_FIELDS
         and authority["allowed"] is True and authority["fresh"] is True, "fresh recipient authority required")
    for k, v in {"scope": project, "task_id": task, "task_version": request["task_version"],
                 "repo": repo, "head": request["head"], "recipient": request["recipient"],
                 "read_ids": request["read_ids"]}.items():
        need(type(authority[k]) is type(v) and authority[k] == v, "authority mismatch")
    ident(authority["recipient"], "recipient")
    sha(authority["grant_hash"], "observed grant hash")
    sha(authority["permission_hash"], "permission fingerprint")
    need(type(request["head"]) is str and REF.fullmatch(request["head"]), "exact HEAD required")
    sha(request["input_hash"], "input hash")
    for k in ("task_version", "objective", "checkpoint", "next", "model", "tool"):
        safe_text(request[k], k)
    for k in ("acceptance", "decisions", "tests"):
        entries(request[k], k)
    need(bool(request["acceptance"]) and bool(request["tests"]), "acceptance/tests required")
    for k in ("rules", "skills"):
        versions(request[k], k)
    validate(index, project, registry)
    read_ids = request["read_ids"]
    need(type(read_ids) is list and len(read_ids) <= MAX_CARDS, "too many cards")
    for rid in read_ids:
        ident(rid, "read boundary")
    need(len(set(read_ids)) == len(read_ids), "duplicate read boundary")
    need(type(references) is list and len(references) == len(read_ids), "reference/read boundary mismatch")
    need(type(authority["sources"]) is list and len(authority["sources"]) == len(read_ids),
         "exact approved sources required")
    cards = []
    for rid, reference, approval in zip(read_ids, references, authority["sources"]):
        need(type(reference) is dict and set(reference) == {"resource_id", "observed", "fresh", "slice"}
             and reference["resource_id"] == rid and reference["fresh"] is True, "outside read boundary")
        # authorize validates exact scope, parent/repo locator, provider/read freshness attributes.
        record = authorize(index, project, registry, rid, reference["observed"])
        sha(record["content_hash"], "fresh source hash")
        need(record["last_checked"] is not None and record["source"] is not None
             and record["verification"] in VERIFIED_INDEX_EVIDENCE,
             "source metadata unverified")
        card = {k: record[k] for k in ("resource_id", "scope", "provider", "locator", "version",
                                     "content_hash", "updated_at", "access")}
        safe_metadata(card)
        need(type(approval) is dict and set(approval) == set(card) | {"historical", "slice"},
             "invalid source approval")
        need(all(type(approval[k]) is type(v) and approval[k] == v for k,v in card.items()),
             "source approval mismatch")
        need(type(approval["historical"]) is bool, "explicit historical scope required")
        historical = record["provider"] == "github" and record["locator"]["ref"] != request["head"]
        need(approval["historical"] is historical, "unapproved historical source or invalid scope")
        card["historical"] = historical
        slice_ = reference["slice"]
        if slice_ is not None:
            need(record["provider"] == "github" and type(slice_) is dict
                 and set(slice_) == {"start_line", "end_line", "text", "sha256"}, "invalid slice")
            a, b, value = slice_["start_line"], slice_["end_line"], slice_["text"]
            need(type(a) is int and type(b) is int and 1 <= a <= b <= 10_000_000
                 and b - a < 20, "slice line bound")
            safe_text(value, "slice", MAX_SLICE_CHARS, MAX_SLICE_BYTES)
            need(len(value.splitlines()) == b - a + 1, "slice line mismatch")
            sha(slice_["sha256"], "slice hash")
            need(hashlib.sha256(value.encode("utf-8")).hexdigest() == slice_["sha256"], "slice hash mismatch")
            need(type(approval["slice"]) is dict
                 and encoded(approval["slice"]) == encoded({k: slice_[k] for k in ("start_line", "end_line", "sha256")}),
                 "slice outside verified approved descriptor")
            card["slice"] = slice_
        else:
            need(approval["slice"] is None, "approved source slice missing")
        cards.append(card)
    need(index.get("scope") == project, "index scope mismatch")
    need(authority["permission_hash"] == permission_fingerprint(authority), "permission binding mismatch")
    body = {**request, "repo": repo, "recipient": authority["recipient"],
            "permission_hash": authority["permission_hash"], "registry_rev": registry["rev"],
            "references": cards}
    raw = encoded(body)
    need(len(raw) <= MAX_BYTES and len(raw.decode("utf-8")) <= MAX_CHARS, "packet exceeds bound")
    need(not BAD.search(raw.decode("utf-8")) and not EXTRA_SECRET.search(raw.decode("utf-8"))
         and not CONTACT.search(raw.decode("utf-8")), "unsafe packet")
    need(source_tokens is None or type(source_tokens) is int and source_tokens >= 0,
         "source token count invalid")
    # source_tokens are explicitly caller-reported, not estimates/tokenizer output.
    return {"packet": json.loads(raw), "packet_hash": hashlib.sha256(raw).hexdigest(),
            "utf8_bytes": len(raw), "characters": len(raw.decode("utf-8")), "reported_source_tokens": source_tokens}


def stable_scope(body):
    # Changes in rules or permission invalidate delta base, not only cache.
    return digest({k: body[k] for k in ("project", "task_id", "repo", "recipient",
                                       "permission_hash", "rules", "skills", "model", "tool", "acceptance")})


class PacketCache:
    """Bounded fingerprint cache. One latest entry per scope/task/recipient.

    Caller must freshly supply all authorized input; exact hit means no packet
    change, not a provider read avoided. No content retained or cross-user cache.
    """
    def __init__(self, max_entries=64):
        need(type(max_entries) is int and 1 <= max_entries <= 256, "invalid cache size")
        self.max_entries = max_entries
        self.entries = {}

    def evaluate(self, request, authority, references, index, registry, *, source_tokens=None,
                 baseline=None):
        # Fail-closed eviction for known scope/task if observation fails.
        key = None
        if type(request) is dict and all(type(request.get(k)) is str for k in ("project", "task_id")):
            key = (request["project"], request["task_id"])
        try:
            result = packet(request, authority, references, index, registry, source_tokens=source_tokens)
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
            if key is not None:
                self.entries.pop(key, None)
            raise
        body = result["packet"]
        prev = self.entries.pop(key, None)
        scope = stable_scope(body)
        fingerprint = result["packet_hash"]
        result["cache_hit"] = prev == (scope, fingerprint)
        if baseline is not None:
            # Baseline must be a caller-retained complete earlier bounded packet
            # whose digest was seen by THIS session cache. Never trust supplied
            # digest alone or unknown session, recipient, rules/skill version.
            need(type(baseline) is dict and set(baseline) == set(body), "invalid delta base")
            old_raw = encoded(baseline)
            need(len(old_raw) <= MAX_BYTES and len(old_raw.decode("utf-8")) <= MAX_CHARS,
                 "oversized delta base")
            base_hash = hashlib.sha256(old_raw).hexdigest()
            need(prev == (scope, base_hash) and stable_scope(baseline) == scope,
                 "stale/unverified delta base")
            # Do not return prior contents or changed irrelevant fields beyond
            # the same authorized full packet. Full packet is always available.
            changes = {k: v for k, v in body.items() if baseline[k] != v}
            result["delta"] = {"base_hash": base_hash, "packet_hash": fingerprint, "changes": changes}
        self.entries[key] = (scope, fingerprint)
        if len(self.entries) > self.max_entries:
            del self.entries[next(iter(self.entries))]
        return result
