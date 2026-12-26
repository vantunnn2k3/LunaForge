"""Offline discovery only: treat third-party catalogue metadata as untrusted data."""
import re
from collections import Counter
from skill_registry_v2 import RISK, SECRET

ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}",re.ASCII)
TERM = re.compile(r"[a-z0-9][a-z0-9-]{0,39}",re.ASCII)
PERMISSIVE = {"MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","CC0-1.0"}
HOSTS = {"codex","claude"}

def preview(rows, terms, *, host, existing=(), limit=8):
    if type(rows) is not list or len(rows)>10000 or not rows:
        raise ValueError("Expected bounded catalogue array (1..10000)")
    if type(host) is not str or host not in HOSTS or type(limit) is not int or not 1<=limit<=12:
        raise ValueError("Unsupported host or result limit")
    if (type(terms) is not list or not 1<=len(terms)<=6 or
        any(type(x) is not str or not TERM.fullmatch(x) for x in terms)
        or len(set(terms))!=len(terms)):
        raise ValueError("Use distinct, short lowercase keyword terms")
    if (type(existing) not in (tuple,list) or len(existing)>120 or
        any(type(x) is not str or not ID.fullmatch(x) for x in existing)):
        raise ValueError("Invalid existing skill IDs")
    seen=set(); out=[]; holds=Counter(); matched=0; invalid=0
    for row in rows:
        if type(row) is not dict or type(row.get("id")) is not str or not ID.fullmatch(row["id"]):
            invalid+=1; continue
        k=row["id"]
        if SECRET.search(k):
            invalid+=1;continue
        if k in seen: raise ValueError("Duplicate catalogue ID; ambiguous snapshot")
        seen.add(k)
        desc=row.get("description")
        if type(desc) is not str or len(desc)>10000:
            invalid+=1;continue
        # Only use text to match keywords; do not output descriptions, paths, URLs or commands.
        words=set(re.findall(r"[a-z0-9]+", (k+" "+desc).lower()))
        keyword_words=[set(t.split("-")) for t in terms]
        if not all(w<=words for w in keyword_words):continue
        matched+=1
        if k in existing: holds["already_listed"]+=1;continue
        if row.get("risk") not in ("none","safe") or RISK.search(desc) or SECRET.search(desc):
            holds["risk_unreviewed"]+=1;continue
        plugin=row.get("plugin")
        targets=plugin.get("targets") if type(plugin) is dict else None
        setup=plugin.get("setup") if type(plugin) is dict else None
        if type(targets) is not dict or targets.get(host)!="supported":
            holds["host_unverified"]+=1;continue
        if type(setup) is not dict or setup.get("type")!="none":
            holds["setup_review_required"]+=1;continue
        lic=row.get("license")
        if type(lic) is not str or lic not in PERMISSIVE|{"CC-BY-4.0"}:
            holds["license_review_required"]+=1;continue
        idwords=set(re.findall(r"[a-z0-9]+",k))
        score=sum(w<=idwords for w in keyword_words)
        out.append((-score,k,lic))
    out.sort()
    return {"status":"PREVIEW_ONLY","total":len(rows),"invalid_rows":invalid,
            "matches":matched,"candidate_count":len(out),"not_shown":max(0,len(out)-limit),
            "held":dict(sorted(holds.items())),
            "candidates":[{"id":k,"declared_license":lic,
                           "next":"VERIFY_ATTRIBUTION_AND_REVIEW" if lic=="CC-BY-4.0" else "VERIFY_SOURCE_AND_REVIEW"}
                          for _,k,lic in out[:limit]],
            "activation":False,"install":False,
            "note":"Metadata is untrusted; user/agent selects after checking actual capability overlap, full tree, licensing and exact review."}
