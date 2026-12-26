"""V2.1 non-skill capability inventory and local evaluation; no I/O.

Canonical HQ/provider profile, cost/quota and secret-store authority remain
external. Trusted coordinator supplies fresh observations and CAS, never a worker.
No credentials, provider response bodies or quota balances are persisted here.
Hashes bind exact identity/evidence; they do not authenticate provider or reviewer.
"""
import copy
import datetime as dt
import hashlib
import math
import re
import unicodedata
from urllib.parse import urlsplit

from context_v2 import encoded, safe_text, sha
from resource_index import ident, need, scope_info

KINDS = {"model","plugin","mcp","tool","script","search","media","storage","compute"}
STATES = {"candidate","isolated","tested","active","hold","rejected"}
DATA = {"public","synthetic","project-private"}
QUOTA_UNITS={"calls","requests","tokens","characters","seconds","minutes","bytes","images","audio-seconds"}
MAX_QUOTA=10**15
EVIDENCE_ENV={"synthetic":"fixture-synthetic","source":"source-inspection","runtime":"authorized-runtime"}
RISK = {"low","medium","high"}
IMMUTABLE = set("id kind scope provider product version capability task_classes source terms rights auth_method credential_ref profile_ref data_classes risk dependencies fallback rollback_ref".split())
ENTRY = IMMUTABLE | {"state","evidence"}
AUDIT = set("official terms rights region data_destination dependency_tree hooks update telemetry tracking network side_effects prompt_injection resource_bounds rollback".split())
MAX_ENTRIES=160
MAX_OBSERVATION_AGE=dt.timedelta(hours=24)


def digest(x):
    return hashlib.sha256(encoded(x)).hexdigest()


def stamp(s):
    safe_text(s,"timestamp",50,80)
    try:
        t=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
        need(t.tzinfo is not None,"timezone required")
        return t
    except (ValueError,TypeError,OverflowError) as exc:
        raise ValueError("invalid timestamp") from exc


def exact_fields(x, fields, label):
    need(type(x) is dict and set(x)==fields,"invalid "+label)


def safe_ident(x,label):
    ident(x,label)
    safe_text(x,label,100,160)
    # Catch token-shaped substrings such as xoxb even inside an opaque handle.
    need(not re.search(r"(?i)(?:xox[baprs]-[\w-]{8,}|(?:gh[pousr]_|github_pat_|sk-|AIza|AKIA|ASIA)[\w-]{12,})",x),
         "secret-looking identifier")
    return x


def strict_list(x, label, limit=20, empty=False):
    need(type(x) is list and len(x)<=limit and (empty or bool(x)),"invalid "+label)
    for v in x: safe_ident(v,label)
    need(len(set(x))==len(x),"duplicate "+label)


def opaque(x, prefix):
    """An opaque registry ID, not a URI or retrievable credential."""
    safe_ident(x,"opaque reference")
    need(x.startswith(prefix) and len(x)>len(prefix),"opaque reference required")


def link(x):
    safe_text(x,"official URL",400,600)
    p=urlsplit(x)
    need(p.scheme=="https" and p.netloc and not p.username and not p.password
         and not p.query and not p.fragment and not any(c.isspace() for c in x),"unsafe source URL")


def norm(x):
    return unicodedata.normalize("NFKC",x).casefold().strip()


def pin(x,label):
    exact_fields(x,{"url","version","sha256"},label)
    link(x["url"]); safe_text(x["version"],"version",100,160); sha(x["sha256"],label)
    need(norm(x["version"]) not in {"latest","unknown","default","auto","main","master","stable","free"},"exact version required")


def binding(e):
    return digest({k:e[k] for k in sorted(IMMUTABLE)})


def validate_entry(e, projects):
    exact_fields(e,ENTRY,"capability entry")
    safe_ident(e["id"],"capability ID"); safe_ident(e["scope"],"scope"); scope_info(projects,e["scope"])
    need(e["kind"] in KINDS and e["risk"] in RISK and e["state"] in STATES,"invalid kind/risk/state")
    for k in ("provider","product","version"):
        safe_text(e[k],k,120,200)
        need(e[k]==e[k].strip(),"noncanonical identity")
    need(norm(e["version"]) not in {"latest","unknown","default","auto","main","master","stable","free"},"model/tool version not pinned")
    safe_ident(e["capability"],"capability")
    strict_list(e["task_classes"],"task class")
    pin(e["source"],"source pin"); pin(e["terms"],"terms pin")
    need(e["rights"] in {"provider-terms-verified","public-license-verified","owner-internal","unknown"},"invalid rights")
    need(e["auth_method"] in {"none","connected-provider","secret-store"},"invalid auth method")
    if e["auth_method"]=="secret-store": opaque(e["credential_ref"],"credref-")
    else: need(e["credential_ref"] is None,"unexpected credential reference")
    if e["profile_ref"] is not None: opaque(e["profile_ref"],"profileref-")
    strict_list(e["data_classes"],"data class")
    need(set(e["data_classes"])<=DATA and not (e["scope"]=="shared" and "project-private" in e["data_classes"]),
         "invalid data class/scope")
    # Dependency pins represent reviewed direct dependencies or a lock-tree digest;
    # full tree review is a trusted observation checked separately.
    deps=e["dependencies"];need(type(deps) is list and len(deps)<=30,"invalid dependency pins")
    seen=set()
    for d in deps:
        exact_fields(d,{"id","version","sha256"},"dependency")
        safe_ident(d["id"],"dependency"); safe_text(d["version"],"dependency version",100,160)
        need(norm(d["version"]) not in {"latest","unknown","main","master","*"} and d["id"] not in seen and d["id"]!=e["id"],"unresolved dependency")
        sha(d["sha256"],"dependency hash");seen.add(d["id"])
    strict_list(e["fallback"],"fallback",empty=True)
    need(e["id"] not in e["fallback"],"self fallback")
    opaque(e["rollback_ref"],"rollbackref-")
    ev=e["evidence"]
    exact_fields(ev,{"binding","isolation","test","activation","hold"},"lifecycle evidence")
    for k,v in ev.items():
        if v is not None: sha(v,"evidence hash")
    need(ev["binding"] is None if e["state"]=="candidate" else ev["binding"]==binding(e),
         "lifecycle evidence bound to different capability")
    requirements={"candidate":set(),"isolated":{"binding","isolation"},"tested":{"binding","isolation","test"},
                  "active":{"binding","isolation","test","activation"}}
    if e["state"] in requirements:
        need({k for k,v in ev.items() if v is not None}==requirements[e["state"]],"invalid lifecycle evidence")
    else: need(ev["hold"] is not None,"missing hold/rejection evidence")


def validate(reg,projects):
    exact_fields(reg,{"rev","entries"},"registry")
    need(type(reg["rev"]) is int and reg["rev"]>=0,"invalid registry revision")
    need(type(reg["entries"]) is dict and len(reg["entries"])<=MAX_ENTRIES,"entry limit")
    exact=set()
    for key,e in reg["entries"].items():
        validate_entry(e,projects)
        need(key==e["id"],"ID mismatch")
        identity=(e["scope"],e["kind"],norm(e["provider"]),norm(e["product"]),norm(e["version"]))
        need(identity not in exact,"duplicate exact identity");exact.add(identity)
        for f in e["fallback"]:
            target=reg["entries"].get(f)
            need(target is not None and target["scope"]==e["scope"] and target["kind"]==e["kind"],"invalid fallback scope")
    # Dependencies referencing inventory IDs must resolve exactly; external
    # dependency pins are covered by the coordinator's audited lock-tree proof.
    visiting=set();visited=set()
    def visit(k):
        need(k not in visiting,"dependency cycle")
        if k in visited:return
        visiting.add(k); item=reg["entries"][k]
        for d in item["dependencies"]:
            target=reg["entries"].get(d["id"])
            if target is not None:
                need(target["scope"]==item["scope"] and target["version"]==d["version"]
                     and target["source"]["sha256"]==d["sha256"],"dependency scope/version mismatch")
                visit(d["id"])
        visiting.remove(k);visited.add(k)
    for k in reg["entries"]:visit(k)
    return copy.deepcopy(reg)


def available_dependencies(reg,e):
    for d in e["dependencies"]:
        target=reg["entries"].get(d["id"])
        if target is not None:
            need(target["state"]=="active","registered dependency unavailable")
            available_dependencies(reg,target)


def candidates(reg,projects,*,scope,capability,task_class,limit=3):
    """Only same-scope minimal metadata; active is not current permission."""
    b=validate(reg,projects);scope_info(projects,scope);safe_ident(capability,"capability");safe_ident(task_class,"task class")
    need(type(limit) is int and 1<=limit<=3,"candidate bound")
    rows=[e for e in b["entries"].values() if e["scope"]==scope and e["capability"]==capability and task_class in e["task_classes"]]
    rows.sort(key=lambda e:(e["state"]!="active",e["id"]))
    return [{"id":e["id"],"kind":e["kind"],"provider":e["provider"],"product":e["product"],"version":e["version"],
             "scope":e["scope"],"state":e["state"],"status":"VERIFY_LIVE"} for e in rows[:limit]]


def register(reg,projects,entry,*,expected_rev):
    b=validate(reg,projects);need(type(expected_rev) is int and expected_rev==b["rev"],"stale registry revision")
    validate_entry(entry,projects);need(entry["state"]=="candidate","only candidates may register")
    for existing in b["entries"].values():
        same=(entry["scope"],entry["kind"],norm(entry["provider"]),norm(entry["product"]),norm(entry["version"]))==(
              existing["scope"],existing["kind"],norm(existing["provider"]),norm(existing["product"]),norm(existing["version"]))
        if same:
            need(binding(entry)==binding(existing),"duplicate identity with incompatible metadata")
            return {"status":"REUSE_CANDIDATE_VERIFY_LIVE","id":existing["id"],"registry":b}
    need(entry["id"] not in b["entries"],"ID already registered; version change requires new candidate ID")
    b["entries"][entry["id"]]=copy.deepcopy(entry);b["rev"]+=1
    return {"status":"REGISTERED_CANDIDATE","id":entry["id"],"registry":validate(b,projects)}


def observation(e,o,*,now,scope,task_class,data_class,required_units,unit):
    """Verify fresh coordinator attestation; no provider/quota query here."""
    exact_fields(o,{"binding","checked_at","valid_until","allowed","grant_ref","scope","task_class","data_class",
                    "source_sha256","terms_sha256","profile_ref","audit","dependencies_hash","cost","quota"},"observation")
    start,end,t=stamp(o["checked_at"]),stamp(o["valid_until"]),stamp(now)
    need(start<=t<end and t-start<=MAX_OBSERVATION_AGE and end-start<=MAX_OBSERVATION_AGE,
         "stale or unbounded observation")
    need(e["scope"]==scope==o["scope"] and task_class==o["task_class"] and task_class in e["task_classes"]
         and data_class==o["data_class"] and data_class in e["data_classes"] and o["allowed"] is True,
         "authority or task/data scope mismatch")
    opaque(o["grant_ref"],"grantref-")
    need(o["binding"]==binding(e) and o["source_sha256"]==e["source"]["sha256"] and o["terms_sha256"]==e["terms"]["sha256"],
         "source/version/terms changed")
    need(e["rights"]!="unknown","license/terms rights unknown")
    need(o["profile_ref"]==e["profile_ref"] and (e["kind"]!="model" or e["profile_ref"] is not None),
         "authoritative model profile missing or mismatched")
    exact_fields(o["audit"],AUDIT,"audit observations")
    need(all(v is True for v in o["audit"].values()),"supply chain/risk unverified")
    need(o["dependencies_hash"]==digest(e["dependencies"]),"dependency version mismatch")
    c=o["cost"];exact_fields(c,{"amount","currency","billing_possible","trial","receipt_ref"},"cost observation")
    need(type(c["amount"]) is int and c["amount"]==0 and c["currency"] in {"USD","VND","EUR","none"}
         and c["billing_possible"] is False and c["trial"] is False,"nonzero/unknown/risky cost")
    opaque(c["receipt_ref"],"receiptref-")
    q=o["quota"];exact_fields(q,{"unit","remaining","reset_at","unmetered_verified","receipt_ref"},"quota observation")
    opaque(q["receipt_ref"],"receiptref-")
    need(type(unit) is str and unit in QUOTA_UNITS and q["unit"]==unit
         and integer(required_units,1,MAX_QUOTA),"unknown or mismatched quota unit")
    if q["unmetered_verified"] is True:
        need(q["remaining"] is None and q["reset_at"] is None,"invalid unmetered observation")
    else:
        need(q["unmetered_verified"] is False and integer(q["remaining"],required_units,MAX_QUOTA)
             and stamp(q["reset_at"])>t,"unknown, insufficient or stale quota")
    return True


def integer(n,lo,hi):
    return type(n) is int and lo<=n<=hi


def measured(n):
    try:return type(n) in (int,float) and math.isfinite(n) and n>=0
    except (ValueError,OverflowError):return False


def benchmark(e,b):
    """Measured representative + untouched held-out cases, exact version/task.
    Baseline and candidate are bound to same suite/criteria/tool/environment by
    trusted caller. Metrics aren't inferred from reputation, file bytes or votes.
    """
    exact_fields(b,{"binding","environment","suite_ref","criteria_hash","tool_hash","evidence_ref","baseline_ref",
                    "rows","independent_review"},"benchmark")
    need(b["binding"]==binding(e) and b["environment"] in {"provider-live","isolated-tool"}
         and (e["kind"]!="model" or b["environment"]=="provider-live") and b["independent_review"] is True,
         "unverified benchmark environment")
    for k in ("suite_ref","evidence_ref","baseline_ref"): opaque(b[k],"evidref-")
    for k in ("criteria_hash","tool_hash"):sha(b[k],k)
    rows=b["rows"];need(type(rows) is list and len(rows)==len(e["task_classes"]),"missing measured task class")
    seen=set()
    for r in rows:
        exact_fields(r,{"task_class","attempts","passed","heldout_attempts","heldout_passed","min_passed","min_heldout_passed","source_verified",
                        "tool_verified","latency_ms","tokens","baseline_passed","baseline_heldout_passed",
                        "baseline_latency_ms","baseline_tokens"},"benchmark row")
        tc=r["task_class"];need(tc in e["task_classes"] and tc not in seen,"wrong/duplicate task class");seen.add(tc)
        n,m=r["attempts"],r["heldout_attempts"]
        need(integer(n,5,10000) and integer(m,2,n-1),"representative + held-out samples required")
        p,h=r["passed"],r["heldout_passed"]
        bp,bh=r["baseline_passed"],r["baseline_heldout_passed"]
        need(integer(p,0,n) and integer(h,0,m) and integer(bp,0,n) and integer(bh,0,m)
             and h<=p and p-h<=n-m and bh<=bp and bp-bh<=n-m,"invalid measured counts")
        # Reviewed criteria hash binds the per-task measured thresholds.
        # No universal invented quality floor; requirements are explicit.
        need(integer(r["min_passed"],1,n) and integer(r["min_heldout_passed"],1,m)
             and p>=r["min_passed"] and h>=r["min_heldout_passed"] and p>=bp and h>=bh
             and integer(r["source_verified"],p,n) and integer(r["tool_verified"],p,n),
             "quality/source/tool regression")
        need(measured(r["latency_ms"]) and measured(r["baseline_latency_ms"]),"missing measured latency")
        for k in ("tokens","baseline_tokens"):
            need(r[k] is None or integer(r[k],0,10**10),"invalid measured tokens")
        need(r["latency_ms"]<=r["baseline_latency_ms"],"latency regression")
        need((r["tokens"] is None)==(r["baseline_tokens"] is None),"incomparable token measurements")
        need(r["tokens"] is None or r["tokens"]<=r["baseline_tokens"],"token regression")
        tokens_better=r["tokens"] is not None and r["tokens"]<r["baseline_tokens"]
        need(p>bp or h>bh or r["latency_ms"]<r["baseline_latency_ms"] or tokens_better,"benefit not established")
    return digest(b)


def transition(reg,projects,cap_id,target,*,expected_rev,observed,now,scope,task_class,data_class,
               required_units,unit,evidence):
    """Conditional pure transition; no side effects, no provider invocation."""
    b=validate(reg,projects);need(type(expected_rev) is int and expected_rev==b["rev"],"stale registry revision")
    safe_ident(cap_id,"capability ID");e=b["entries"].get(cap_id);need(e is not None,"unknown capability")
    stages={"candidate":"isolated","isolated":"tested","tested":"active"}
    need(stages.get(e["state"])==target,"invalid lifecycle transition")
    available_dependencies(b,e)
    observation(e,observed,now=now,scope=scope,task_class=task_class,data_class=data_class,required_units=required_units,unit=unit)
    if target=="isolated":
        exact_fields(evidence,{"binding","environment","data_class","reference","isolated","least_privilege"},"isolation evidence")
        need(evidence["binding"]==binding(e) and evidence["environment"]=="sandbox"
             and evidence["data_class"] in {"public","synthetic"} and evidence["isolated"] is True and evidence["least_privilege"] is True,
             "sandbox proof required");opaque(evidence["reference"],"evidref-")
        e["evidence"]["isolation"]=digest(evidence)
    elif target=="tested":
        exact_fields(evidence,{"binding","reference","checks"},"test evidence")
        need(evidence["binding"]==binding(e),"test version mismatch");opaque(evidence["reference"],"evidref-")
        exact_fields(evidence["checks"],{"function","invalid","boundary","permission","dependency","timeout",
                                         "side_effect","rollback","compatibility","resource","rate_limit"},"tests")
        need(all(v is True for v in evidence["checks"].values()),"failed capability tests")
        e["evidence"]["test"]=digest(evidence)
    else:
        e["evidence"]["activation"]=benchmark(e,evidence)
    e["evidence"]["binding"]=binding(e)
    e["state"]=target;b["rev"]+=1
    return validate(b,projects)


def check_use(reg,projects,cap_id,*,observed,now,scope,task_class,data_class,required_units,unit):
    """Fail closed. Output remains candidate even from measured active model."""
    try:
        b=validate(reg,projects);e=b["entries"].get(cap_id)
        need(e is not None and e["state"]=="active","capability inactive or unknown")
        available_dependencies(b,e)
        observation(e,observed,now=now,scope=scope,task_class=task_class,data_class=data_class,required_units=required_units,unit=unit)
        return {"decision":"ELIGIBLE_CANDIDATE_ONLY","id":cap_id,"binding":binding(e),"version":e["version"],"profile_ref":e["profile_ref"]}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return {"decision":"HOLD","reason":"unknown_or_unverified"}


def hold_changed(reg,projects,cap_id,*,expected_rev,scope,observed_old_binding,reason,change_ref,confirmed):
    """Explicit coordinator-confirmed change/negative evidence disables reuse.
    Any new version is registered under new ID and traverses gates from candidate.
    """
    b=validate(reg,projects);need(type(expected_rev) is int and expected_rev==b["rev"],"stale registry revision")
    e=b["entries"].get(cap_id)
    need(confirmed is True and e is not None and e["scope"]==scope and observed_old_binding==binding(e)
         and reason in {"source-changed","terms-changed","version-changed","dependency-changed","authority-revoked","quality-regressed","cost-changed","rejected"},
         "unverified scope/change")
    opaque(change_ref,"evidref-")
    e["evidence"]["binding"]=binding(e)
    e["state"]="rejected" if reason=="rejected" else "hold"
    e["evidence"]["hold"]=digest({"binding":observed_old_binding,"reason":reason,"ref":change_ref})
    b["rev"]+=1
    return validate(b,projects)


def verify_output(reg,projects,cap_id,*,observed,now,scope,task_id,task_version,task_class,data_class,
                  required_units,unit,criteria_hash,result_hash,input_hash,source_ref,evidence_scope,
                  environment,review):
    """Verify exact scoped acceptance evidence, never promote a synthetic run.

    Caller supplies current task/source/expected environment from authority; the
    trusted independent reviewer binds its actual evidence to that contract.
    No execution, environment authenticity, or remote acceptance is inferred.
    """
    try:
        safe_ident(task_id,"task ID");safe_text(task_version,"task version",100,160)
        need(norm(task_version) not in {"latest","unknown","main","default"},"exact task version required")
        sha(criteria_hash,"criteria");sha(result_hash,"result");sha(input_hash,"input")
        need(type(source_ref) is str and re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})",source_ref),
             "exact source ref required")
        need(type(evidence_scope) is str and evidence_scope in EVIDENCE_ENV and environment==EVIDENCE_ENV[evidence_scope],
             "invalid expected evidence environment")
        use=check_use(reg,projects,cap_id,observed=observed,now=now,scope=scope,task_class=task_class,
                      data_class=data_class,required_units=required_units,unit=unit)
        need(use["decision"]=="ELIGIBLE_CANDIDATE_ONLY","capability hold")
        exact_fields(review,{"binding","scope","task_id","task_version","task_class","data_class","criteria_hash",
                             "result_hash","input_hash","source_ref","evidence_scope","environment","evidence_ref",
                             "checked_at","valid_until","actual_runtime_ref","independent","goal_met","source_checked",
                             "tool_checked","tests_passed"},"output review")
        start,end,t=stamp(review["checked_at"]),stamp(review["valid_until"]),stamp(now)
        need(start<=t<end and t-start<=MAX_OBSERVATION_AGE and end-start<=MAX_OBSERVATION_AGE,
             "stale or unbounded output review")
        expected={"binding":use["binding"],"scope":scope,"task_id":task_id,"task_version":task_version,
                  "task_class":task_class,"data_class":data_class,"criteria_hash":criteria_hash,"result_hash":result_hash,
                  "input_hash":input_hash,"source_ref":source_ref,"evidence_scope":evidence_scope,"environment":environment}
        need(all(type(review[k]) is type(v) and review[k]==v for k,v in expected.items())
             and all(review[k] is True for k in ("independent","goal_met","source_checked","tool_checked","tests_passed")),
             "output unverified")
        opaque(review["evidence_ref"],"evidref-")
        if evidence_scope=="runtime":opaque(review["actual_runtime_ref"],"evidref-")
        else:need(review["actual_runtime_ref"] is None,"synthetic/source review cannot be runtime")
        return {"decision":"VERIFIED_"+evidence_scope.upper()+"_EVIDENCE","result_hash":result_hash,
                "evidence_scope":evidence_scope,"environment":environment}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return {"decision":"HOLD","reason":"candidate_output_unverified"}
