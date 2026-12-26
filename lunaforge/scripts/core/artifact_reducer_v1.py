"""Bounded offline evidence reducer; no I/O, network, model or authorization side effects.

Trusted coordinator supplies already-authorized bytes and an independently
observed SHA256. This module does not determine authorization or authenticate
a report. It emits only allowlisted aggregate evidence and actionable IDs;
never raw details. Input schema is explicit, deliberately narrow, and not a
generic log parser. No inferred token usage.
"""
import csv
import hashlib
import io
import json
import re

MAX_INPUT_BYTES = 2_000_000
MAX_ROWS = 4096
MAX_DETAIL_BYTES = 4096
MAX_FAILURE_REFS = 64
MAX_OUTPUT_BYTES = 8000
MAX_OUTPUT_CHARS = 4200
STATUSES = ("PASS", "FAIL", "SKIP", "BLOCKED", "INCONCLUSIVE")
FIELDS = ("case_id", "status", "source_line", "detail")
SAFE_ID = re.compile(r"^case-[0-9]{1,7}$")
SHA = re.compile(r"^[a-f0-9]{64}$")
# Only standardized opaque numeric case identifiers. The coordinator keeps any
# original ID map locally; arbitrary ID strings can encode secrets or PII.

class ReductionError(ValueError):
    """Safe, fixed reason: never contains source data."""


def need(ok, reason):
    if not ok:
        raise ReductionError(reason)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "DUPLICATE_JSON_KEY")
        out[key] = value
    return out


def _constant(_):
    raise ReductionError("NONFINITE_JSON")


def _read_json(text):
    try:
        root = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except ReductionError:
        raise
    except (ValueError, RecursionError, UnicodeError):
        raise ReductionError("MALFORMED_JSON") from None
    need(type(root) is dict and set(root) == {"schema", "rows"}
         and root["schema"] == "luna-qa-results-v1" and type(root["rows"]) is list,
         "INVALID_JSON_SCHEMA")
    return root["rows"]


def _read_csv(text):
    try:
        rows = csv.reader(io.StringIO(text, newline=""), strict=True)
        need(next(rows, None) == list(FIELDS), "INVALID_CSV_HEADER")
        out = []
        for row in rows:
            need(len(row) == len(FIELDS), "INVALID_CSV_ROW")
            need(len(out) < MAX_ROWS, "ROW_LIMIT")
            case_id, status, src, detail = row
            need(re.fullmatch(r"[1-9][0-9]{0,6}", src) is not None,
                 "INVALID_SOURCE_LINE")
            out.append(dict(case_id=case_id, status=status, source_line=int(src), detail=detail))
        return out
    except csv.Error:
        raise ReductionError("MALFORMED_CSV") from None


def reduce_report(raw, format_name, *, observed_sha256, scope):
    """Return compact exact results or raise ReductionError (fail closed).

    Scope is caller-supplied descriptor, not a permission grant. Only synthetic
    or locally authorized files may reach this helper, never raw protected logs.
    Record ordinal is 1-based in the parsed report; source_line is the explicit
    line reference supplied by the reporting system, not invented physical CSV
    or JSON line numbers. IDs must be canonical opaque numeric case identifiers, not
    arbitrary source names. Keep any original-ID mapping locally. If references exceed bounds, reject instead of hiding
    failures. A reduced report is not evidence that tests passed.
    """
    need(scope in ("synthetic", "local-authorized"), "SCOPE_REQUIRED")
    need(type(raw) is bytes and 0 < len(raw) <= MAX_INPUT_BYTES, "INPUT_SIZE")
    need(type(observed_sha256) is str and SHA.fullmatch(observed_sha256), "SHA_REQUIRED")
    actual_sha = hashlib.sha256(raw).hexdigest()
    need(actual_sha == observed_sha256, "SOURCE_SHA_MISMATCH")
    need(format_name in ("json", "csv"), "UNSUPPORTED_FORMAT")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        raise ReductionError("INVALID_UTF8") from None
    need("\x00" not in text, "INVALID_CONTROL")
    rows = _read_json(text) if format_name == "json" else _read_csv(text)
    need(1 <= len(rows) <= MAX_ROWS, "ROW_LIMIT")
    counts = {k: 0 for k in STATUSES}
    seen = set()
    references = []
    for record, row in enumerate(rows, 1):
        need(type(row) is dict and set(row) == set(FIELDS), "INVALID_ROW_FIELDS")
        cid, status, line, detail = (row[k] for k in FIELDS)
        need(type(cid) is str and SAFE_ID.fullmatch(cid), "UNSAFE_CASE_ID")
        need(cid not in seen, "DUPLICATE_CASE_ID")
        seen.add(cid)
        need(type(status) is str and status in STATUSES, "INVALID_STATUS")
        need(type(line) is int and 1 <= line <= 1_000_000, "INVALID_SOURCE_LINE")
        need(type(detail) is str and '\x00' not in detail, "INVALID_DETAIL")
        try:
            detail_size = len(detail.encode("utf-8", errors="strict"))
        except UnicodeError:
            raise ReductionError("INVALID_DETAIL") from None
        need(detail_size <= MAX_DETAIL_BYTES, "DETAIL_LIMIT")
        counts[status] += 1
        if status in ("FAIL", "BLOCKED", "INCONCLUSIVE"):
            need(len(references) < MAX_FAILURE_REFS, "REFERENCE_LIMIT")
            references.append({"case_id": cid, "status": status, "record": record, "source_line": line})
    result = {
        "schema": "luna-qa-reduction-v1",
        "source_sha256": actual_sha,
        "source_format": format_name,
        "source_bytes": len(raw),
        "total": len(rows),
        "counts": counts,
        "actionable": references,
        "details_omitted": True,
    }
    output = encoded(result)
    need(len(output) <= MAX_OUTPUT_BYTES and len(output.decode("utf-8")) <= MAX_OUTPUT_CHARS, "OUTPUT_BOUND")
    return result
