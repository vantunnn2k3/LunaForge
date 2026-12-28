"""Local research closure validation. Metadata-only; no fetching, installs or dispatch."""
from collections import Counter
from urllib.parse import urlsplit

TERMINAL={"USE_EXISTING","REFERENCE","HOLD","REJECT","SKIPPED","IMPLEMENTED"}
PENDING={"WORKER_REVIEW_PENDING","ADD_GAP"}
def safe_url(value):
    """Conservative input boundary; no credentials, query, fragment or controls.
    This is syntax validation, not ownership, authorization or source attestation.
    """
    if type(value) is not str or not value or len(value)>2048 or not value.isascii() or any(ord(c)<33 or ord(c)==127 for c in value) or "\\" in value or "?" in value or "#" in value:
        return False
    try:
        parts=urlsplit(value)
        return (parts.scheme=="https" and bool(parts.hostname) and parts.username is None
                and parts.password is None and not parts.query and not parts.fragment
                and parts.port in (None,443) and "%" not in parts.netloc)
    except ValueError:
        return False

def check(rows, reviewed_urls):
    if type(rows) is not list or len(rows)>1000 or type(reviewed_urls) is not list or len(reviewed_urls)>1000:
        raise ValueError("invalid bounded inputs")
    if not all(safe_url(value) for value in reviewed_urls): raise ValueError("unsafe input URL")
    expected=set(reviewed_urls)
    if len(expected)!=len(reviewed_urls): raise ValueError("duplicate input URL")
    ids=set(); found=set(); states=Counter()
    for row in rows:
        if type(row) is not dict:raise ValueError("malformed row")
        key,url,decision=(row.get(k) for k in ("id","url","decision"))
        if not isinstance(key,str) or not key or key in ids or not isinstance(url,str) or url in found:
            raise ValueError("duplicate/malformed row")
        if not safe_url(url) or url not in expected:
            raise ValueError("out-of-scope URL")
        if type(decision) is not str or decision not in TERMINAL|PENDING or not isinstance(row.get("next"),str) or not row["next"].strip() or not isinstance(row.get("source_ref"),str) or not row["source_ref"].strip():
            raise ValueError("missing disposition/provenance")
        if decision=="IMPLEMENTED":
            ev=row.get("implementation_evidence")
            if type(ev) is not dict or ev.get("verified") is not True or ev.get("status")!="PASS" or not isinstance(ev.get("ref"),str) or not ev["ref"] or type(ev.get("tests_passed")) is not int or ev["tests_passed"]<1:
                raise ValueError("implementation claim without tested evidence")
        if decision=="SKIPPED" and row.get("source_state")!="SKIPPED_OWNER":
            raise ValueError("unapproved exclusion")
        if row.get("source_state")=="SKIPPED_OWNER" and decision!="SKIPPED":
            raise ValueError("excluded source cannot reactivate")
        ids.add(key);found.add(url);states[decision]+=1
    if found!=expected:raise ValueError("missing source")
    return {"total":len(rows),"scope":len(rows)-states["SKIPPED"],"pending":sum(states[k] for k in PENDING),"counts":dict(states),"complete":not any(states[k] for k in PENDING),"dispatch":False}
