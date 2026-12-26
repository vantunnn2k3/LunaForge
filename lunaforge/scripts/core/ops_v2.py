"""A27–A29 cooperative planning, composition and experiment gate. No I/O/calls."""
from __future__ import annotations
import copy
import hashlib
import json
import datetime as dt
import math
import re

import tasks
import work_gate
import storage


class OpsError(ValueError):
    pass


def need(ok, why):
    if not ok:
        raise OpsError(why)


def text(v):
    return work_gate.usable_text(v, 500)


def names(v, *, empty=False):
    need(type(v) is list and len(v) <= 100 and (empty or len(v)>0)
         and all(text(x) for x in v) and len(set(v))==len(v), "invalid distinct text list")
    return v


def integer(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def number(v):
    try:return type(v) in (int,float) and math.isfinite(v)
    except (ValueError,OverflowError):return False


def timestamp(v):
    need(work_gate.time_ok(v), "invalid observation time")
    try:
        return dt.datetime.fromisoformat(v.replace("Z","+00:00"))
    except (ValueError,TypeError,OverflowError) as e:
        raise OpsError("invalid observation time") from e


PACKET_FIELDS = frozenset(("project_id","task_id","risk","read_only","requires_codex",
                           "capability","acceptance_scope","reads","acceptance",
                           "next_validation","requirement_ids","targets"))


def packet_valid(p, project_id, item=None):
    work_gate.ident(project_id,"project ID")
    need(type(p) is dict and set(p)==PACKET_FIELDS and p.get("project_id")==project_id and text(p.get("task_id"))
         and p.get("risk") in ("low","medium","high") and type(p.get("read_only")) is bool
         and type(p.get("requires_codex")) is bool and text(p.get("capability"))
         and p.get("acceptance_scope") in ("synthetic","runtime","source"),"invalid scoped packet")
    for k in ("acceptance","next_validation"): names(p.get(k))
    for k in ("reads","requirement_ids"): names(p.get(k),empty=True)
    targets=names(p.get("targets"),empty=p["read_only"])
    need(not (p["read_only"] and targets),"read-only packet has write targets")
    if targets:
        targets=tasks.scopes(targets)
        if item is not None:
            allowed=tasks.scopes(item["writes"])
            need(all(any(t==a or t.startswith(a+"/") for a in allowed) for t in targets),
                 "packet outside board write scope")
    need(sum(len(x) for k in ("reads","acceptance","next_validation","requirement_ids","targets")
             for x in p[k])<=20000, "packet exceeds bounded projection")
    return targets


def contract_digest(p, project_id, item):
    """Coordinator pins reviewed packet + immutable task contract; never trust worker-generated digest."""
    packet_valid(p,project_id,item)
    payload={"packet":{k:p[k] for k in sorted(PACKET_FIELDS)},
             "task":{k:item[k] for k in ("intent","goal","writes","needs","origin")}}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),
                                     ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def quality_binding(p, project_id, item, requirements, source_sha, artifact_sha256):
    """Bind a reviewed receipt to exact scoped requirements, source and artifact.
    Caller supplies independently verified artifact digest; this does not prove
    that a test was run, the actor was authenticated, or remote writes are safe.
    Changed dependency history revokes old acceptance, even if value is restored.
    Unrelated requirements do not invalidate the receipt.
    """
    packet_valid(p,project_id,item)
    work_gate.validate_record(requirements)
    need(requirements.get("project_id")==project_id,"requirement scope mismatch")
    rs=requirements["requirements"]
    ids=p["requirement_ids"]
    need(all(rid in rs for rid in ids),"unknown requirement binding")
    need(type(source_sha) is str and re.fullmatch(r"[0-9a-f]{40}",source_sha)
         and type(artifact_sha256) is str and re.fullmatch(r"[0-9a-f]{64}",artifact_sha256),
         "unverified source or artifact digest")
    subset={k:rs[k] for k in sorted(ids)}
    req_digest=hashlib.sha256(json.dumps({"project_id":project_id,"requirements":subset},
        sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()).hexdigest()
    return {"contract_sha256":contract_digest(p,project_id,item),
            "requirements_sha256":req_digest,"source_sha":source_sha,"artifact_sha256":artifact_sha256}


def schedule(board, requirements, packets, *, project_id, max_workers, reviewed_contracts):
    """Candidate selection only: atomic claim remains tasks.claim/remote CAS."""
    tasks.validate_board(board)
    need(type(requirements) is dict and requirements.get("project_id")==project_id,"requirement scope mismatch")
    need(integer(max_workers,1,16),"invalid worker budget")
    need(type(packets) is list and len(packets)<=len(board["items"]),"invalid packets")
    items=board["items"]; byid={}; targets={}
    need(type(reviewed_contracts) is dict,"trusted contracts required")
    for p in packets:
        need(type(p) is dict and p.get("task_id") in items,"unknown packet task")
        k=p["task_id"]; need(k not in byid,"duplicate packet")
        targets[k]=packet_valid(p,project_id,items[k])
        need(reviewed_contracts.get(k)==contract_digest(p,project_id,items[k]),"unreviewed packet contract")
        byid[k]=p
    req=work_gate.plan_requirements(requirements,[{"id":k,"needs":p["requirement_ids"]} for k,p in byid.items()])
    successors={k:[] for k,v in items.items() if v["state"]!="done"}
    for k in successors:
        for d in items[k]["needs"]:
            if d in successors:successors[d].append(k)
    depth={}
    def path(k):
        if k not in depth:depth[k]=1+max((path(x) for x in successors[k]),default=0)
        return depth[k]
    try:
        for k in successors:path(k)
    except RecursionError as exc:
        raise OpsError("dependency depth too large") from exc
    held={};eligible=[]
    for k,p in byid.items():
        v=items[k]
        if v["state"]!="ready":held[k]="state_"+v["state"];continue
        if any(items[d]["state"]!="done" for d in v["needs"]):held[k]="dependency";continue
        if k in req["held"]:held[k]="requirement";continue
        try:
            tasks.no_duplicate(board,k)
            if not p["read_only"]:tasks.no_held_overlap(board,k)
        except tasks.TaskError:held[k]="duplicate_or_scope_conflict";continue
        eligible.append(k)
    # Critical path proxy = remaining DAG count, not a measured duration estimate.
    eligible.sort(key=lambda k:(-depth.get(k,0),-len(successors.get(k,[])),k))
    chosen=[];reserved=[]
    for k in eligible:
        p=byid[k]
        # Reserve entire declared board write scope for a proposed write claim.
        # It is broader than the immediate packet targets and must not overlap.
        scopes=[] if p["read_only"] else tasks.scopes(items[k]["writes"])
        if any(tasks.overlaps(a,b) for a in scopes for b in reserved):
            held[k]="proposed_scope_conflict";continue
        if len(chosen)>=max_workers:held[k]="capacity";continue
        chosen.append({"task_id":k,"critical_path_tasks":depth.get(k,0),
                       "path":"fast" if p["risk"]=="low" and not p["requires_codex"] else "review",
                       "packet":{key:copy.deepcopy(p[key]) for key in sorted(PACKET_FIELDS)},"requires_claim":not p["read_only"]})
        reserved.extend(scopes)
    return {"status":"PLAN_ONLY","selected":chosen,"held":held,
            "owner_questions":req["owner_questions"],"research_needed":req["research_needed"]}


def write_gate(board,registry,requirements,packet,*, project_id,scope_verified,write_authorized,
               expected_source,observed_source,owner,session,ticket,expected_rev,quality,reviewed_contract,drive=None,expected_artifact_sha256=None):
    """No write. Requires trusted current caller observations and existing scope guards."""
    def hold(why):return {"decision":"HOLD","reason":why}
    try:
        if scope_verified is not True or write_authorized is not True:return hold("authority_or_scope_unknown")
        if not isinstance(expected_source,str) or not re.fullmatch(r"[0-9a-f]{40}",expected_source) or observed_source!=expected_source:
            return hold("source_version_mismatch")
        need(project_id in registry.get("projects",{}),"unknown project")
        storage.validate_registry(registry)
        need(registry["projects"][project_id]["status"]=="active","inactive project")
        tasks.validate_board(board)
        k=packet.get("task_id")
        targets=packet_valid(packet,project_id,board["items"][k])
        need(type(reviewed_contract) is str and reviewed_contract==contract_digest(packet,project_id,board["items"][k]),"unreviewed packet contract")
        if packet["read_only"]:return hold("read_only")
        need(type(requirements) is dict and requirements.get("project_id")==project_id,"requirement scope mismatch")
        if work_gate.plan_requirements(requirements,[{"id":k,"needs":packet["requirement_ids"]}])["held"]:
            return hold("requirement")
        tasks.authorize_write(board,k,owner,session,ticket,targets,expected_rev)
        need(type(quality) is dict and type(quality.get("checks")) is list,"quality evidence absent")
        binding=quality_binding(packet,project_id,board["items"][k],requirements,expected_source,expected_artifact_sha256)
        need(type(quality.get("binding")) is dict and quality["binding"]==binding,
             "stale or unbound quality evidence")
        seen=set()
        for c in quality["checks"]:
            need(type(c) is dict and c.get("criterion") in packet["acceptance"] and c["criterion"] not in seen
                 and c.get("status")=="PASS" and c.get("scope")==packet["acceptance_scope"]
                 and text(c.get("evidence")),"invalid or missing exact acceptance evidence")
            seen.add(c["criterion"])
        need(seen==set(packet["acceptance"]),"missing acceptance evidence")
        if packet["risk"]=="high":
            tasks.identity(quality.get("reviewer"),"reviewer")
            need(quality.get("source_verified") is True and quality.get("regression_reviewed") is True
                 and quality.get("rollback_ready") is True and text(quality.get("reviewer"))
                 and quality["reviewer"].casefold()!=owner.casefold(),"high-risk review incomplete")
        drive_targets=[t for t in targets if t=="drive" or t.startswith("drive/")]
        if drive_targets and drive is None:return hold("drive_metadata_required")
        if drive is not None:
            need(type(drive) is dict and drive.get("category") in registry["projects"][project_id]["folders"],
                 "unknown Drive category")
            logical=tasks.normalize_scope("drive/"+project_id+"/"+drive["category"])
            need(targets==[logical],"one exact Drive category per storage gate; split other writes")
            # Do not allow caller to inject project_id or registry through kwargs.
            need(set(drive)<= {"category","filename","sha256","size","folder_meta","matches","complete",
                              "outcome_unknown","root_meta","projects_meta","workspace_meta","expected_mime_type"},"unexpected Drive packet field")
            need(drive.get("sha256")==expected_artifact_sha256,"artifact upload hash mismatch")
            s=storage.plan_upload(registry,project_id,write_authorized=True,**drive)
            if s.get("action") not in ("create","reuse"):return hold("storage_hold")
            return {"decision":"PLAN_ONLY","reason":"scoped_storage_plan","storage":s}
        return {"decision":"PLAN_ONLY","reason":"scoped_write_gate","targets":targets}
    except (ValueError,TypeError,KeyError,AttributeError):
        return hold("invalid_or_unauthorized_packet")


def route_worker(packet,providers,*,project_id,now):
    """Finite observed eligibility, not dispatch. Existing fault-policy handles retry/recovery."""
    packet_valid(packet,project_id)
    at=timestamp(now);need(type(providers) is list and len(providers)<=32,"invalid provider snapshot")
    eligible=[];held={};seen=set()
    for w in providers:
        need(type(w) is dict and text(w.get("id")) and w["id"] not in seen,"duplicate or invalid provider")
        wid=w["id"];seen.add(wid);kind=w.get("mode")
        why=None
        if kind not in ("direct","free","codex"):why="unsupported_or_paid"
        elif w.get("enabled") is not True or w.get("scope_verified") is not True or project_id not in (w.get("scopes") if type(w.get("scopes")) is list else []):why="scope_or_permission_unknown"
        elif packet["capability"] not in (w.get("capabilities") if type(w.get("capabilities")) is list else []):why="capability"
        elif not integer(w.get("max_parallel"),1,16) or not integer(w.get("active_count"),0,16) or w["active_count"]>=w["max_parallel"]:why="capacity"
        elif not integer(w.get("priority"),0,100):why="priority_unknown"
        else:
            try:
                observed=timestamp(w.get("observed_at"));until=timestamp(w.get("ready_until"))
                if not observed<=at<until or at-observed>dt.timedelta(hours=24):why="stale_readiness"
            except OpsError:why="readiness_unknown"
        if why is None and packet["requires_codex"] and kind!="codex":why="codex_required"
        if why is None and kind=="codex" and not packet["requires_codex"] and packet["risk"]!="high":why="reserve_for_complex"
        if why is None:
            if w.get("data_authorized") is not True:why="payload_not_authorized"
            elif w.get("zero_incremental_cost") is not True or w.get("allowance_verified") is not True:why="cost_or_allowance_unknown"
            elif w.get("circuit")!="closed":why="circuit_not_ready"
            elif kind=="direct" and wid!="luna-local":why="unverified_local_identity"
        if why is None and kind!="direct":
            if not number(w.get("quota_remaining")) or w["quota_remaining"]<=0 or not text(w.get("quota_source")) or w.get("quota_unit") not in ("tokens","requests","percent","credits"):
                why="quota_unknown_or_empty"
            elif ((w["quota_unit"]=="percent" and w["quota_remaining"]>100)
                  or (w["quota_unit"] in ("tokens","requests") and not integer(w["quota_remaining"],1,10**15))):
                why="quota_invalid"
            else:
                try:
                    q_at=timestamp(w.get("quota_observed_at"))
                    if q_at>at or at-q_at>dt.timedelta(hours=1):why="quota_stale"
                    if w.get("quota_reset_at") is not None and at>=timestamp(w["quota_reset_at"]):why="quota_reset_recheck"
                except OpsError:why="quota_unknown"
        if why is None and kind=="codex":
            try:
                q=w.get("weekly_remaining_percent");seen_at=timestamp(w.get("weekly_observed_at"))
                reset=timestamp(w.get("weekly_reset_at"))
                if not number(q) or not 0<q<=100 or not seen_at<=at<reset or at-seen_at>dt.timedelta(hours=1):
                    why="codex_quota_exhausted_or_stale"
            except OpsError:why="codex_quota_unknown"
        if why is not None:held[wid]=why;continue
        # Performance fields are observations only. Unknown outranking is not inferred.
        rate=w.get("first_pass_rate");lat=w.get("latency_ms")
        measured=(w.get("metrics_measured") is True and text(w.get("metrics_source")) and
                  w.get("metrics_capability")==packet["capability"] and integer(w.get("metrics_count"),1,10**9))
        rate=rate if measured and number(rate) and 0<=rate<=1 else None
        lat=lat if measured and number(lat) and lat>=0 else None
        eligible.append(({"direct":0,"free":1,"codex":2}[kind],w["priority"],
                         -(rate if rate is not None else -1),lat if lat is not None else math.inf,wid,kind))
    eligible.sort()
    return {"decision":"PROPOSE" if eligible else "HOLD","worker_id":eligible[0][4] if eligible else None,
            "mode":eligible[0][5] if eligible else None,"held":held,"requires_live_recheck":True}


def compare_experiment(baseline,candidate,*,directions,objective,reviewed_contract):
    """No apply. Same evidence contract, measured only, regression/unknown keeps baseline."""
    def hold(why):return {"decision":"KEEP_BASELINE","reason":why,"adopt":False}
    need(type(directions) is dict and directions and all(v in ("lower","higher") for v in directions.values())
         and objective in directions,"invalid experiment metric contract")
    if type(reviewed_contract) is not dict or set(reviewed_contract)!={"directions","objective","units"} or reviewed_contract.get("directions")!=directions or reviewed_contract.get("objective")!=objective:
        return hold("unreviewed_experiment_contract")
    units=reviewed_contract.get("units")
    if type(units) is not dict or set(units)!=set(directions) or any(u not in ("ms","seconds","count","bytes","tokens","percent","ratio") for u in units.values()):
        return hold("invalid_metric_units")
    keys=("criterion_id","environment_id","input_version","model_version","evidence_scope")
    if any(type(x) is not dict or any(not text(x.get(k)) for k in keys) for x in (baseline,candidate)):
        return hold("unknown_environment_or_scope")
    if any(baseline[k]!=candidate[k] for k in keys):return hold("not_comparable")
    if baseline["evidence_scope"] not in ("synthetic","runtime","source"):return hold("evidence_scope_unknown")
    if any(x.get(k) is not True for x in (baseline,candidate) for k in ("quality_pass","safety_pass","mandatory_pass")):
        return hold("acceptance_or_safety_not_verified")
    improved=False;deltas={}
    for key,direction in directions.items():
        a=baseline.get("metrics",{});b=candidate.get("metrics",{})
        if type(a) is not dict or type(b) is not dict:return hold("metrics_unknown")
        a=a.get(key);b=b.get(key)
        if any(type(o) is not dict or o.get("kind")!="measured" or not number(o.get("value"))
               or not text(o.get("unit")) or not text(o.get("source")) for o in (a,b)):
            return hold("metric_unknown_or_unmeasured")
        if a["unit"]!=b["unit"] or a["unit"]!=units[key]:return hold("unit_mismatch")
        if any(o["value"]<0 or (units[key]=="percent" and o["value"]>100)
               or (units[key]=="ratio" and o["value"]>1)
               or (units[key] in ("count","bytes","tokens") and type(o["value"]) is not int)
               for o in (a,b)):return hold("invalid_metric_value")
        if (direction=="lower" and b["value"]>a["value"]) or (direction=="higher" and b["value"]<a["value"]):
            return hold("measured_regression")
        if key==objective and b["value"]!=a["value"]:improved=True
        deltas[key]={"baseline":a["value"],"candidate":b["value"],"unit":a["unit"]}
    if not improved:return hold("no_measured_objective_gain")
    if candidate.get("rollback_ready") is not True:return hold("rollback_unverified")
    if candidate.get("change_authorized") is not True:return hold("change_not_authorized")
    if candidate.get("pilot_verified") is not True:
        return {"decision":"PILOT_REVIEW","reason":"measured_gain_no_regression","adopt":False,"measurements":deltas,"evidence_scope":baseline["evidence_scope"]}
    return {"decision":"ADOPT_REVIEW","reason":"measured_gain_pilot_no_regression","adopt":False,"measurements":deltas,"evidence_scope":baseline["evidence_scope"]}


def research_surplus(board,requirements,packets,*,project_id,reviewed_contracts,research,
                     pools,bindings,forecasts,workers,active,expected_rev,max_workers,now):
    """A3/A27–29 V2.1: proposal only, existing board/route gates, shared observed pool accounting.

    All inputs are trusted coordinator observations/contracts. Estimates never become usage.
    No external dispatch, cancellation, claim, release or persistent reservation.
    """
    tasks.validate_board(board)
    need(expected_rev==board["rev"] and type(expected_rev) is int,"stale research board")
    need(integer(max_workers,1,16),"invalid capacity")
    at=timestamp(now)
    for d in (research,pools,bindings,forecasts,active,reviewed_contracts):
        need(type(d) is dict and len(d)<=100 and all(text(k) for k in d),"invalid research registry")
    need(type(packets) is list and len(packets)<=100 and type(workers) is list and len(workers)<=32,
         "invalid research packets/workers")
    items=board["items"]
    need(all(k in items for k in research) and set(active)<=set(research),"research classification outside board")
    # Projects' task classification is trusted/pinned, not invented by a worker.
    # Research tasks must be scoped, reviewed and non-Codex; even research drafts claim.
    byid={}
    for p in packets:
        need(type(p) is dict and p.get("task_id") in research,"unclassified research task")
        k=p["task_id"]
        need(k not in byid and reviewed_contracts.get(k)==contract_digest(p,project_id,items[k]),
             "duplicate or unreviewed research packet")
        need(not p["read_only"] and not p["requires_codex"] and p["risk"]=="low",
             "research requires scoped low-risk non-Codex claim")
        byid[k]=p
    need(set(byid)==set(research),"missing reviewed research packet")
    primary=sorted(k for k,v in items.items() if k not in research and
                   (v["state"] in ("doing","review") or
                    (v["state"]=="ready" and all(items[d]["state"]=="done" for d in v["needs"]))))
    doing={k for k in research if items[k]["state"]=="doing"}
    # Unknown running activity inhibits all new research; never pretend a lock is released.
    activity_unknown=set(active)!=doing
    preempt=[]
    for k in sorted(doing):
        a=active.get(k)
        known=(type(a) is dict and a.get("state_observed") is True
               and a.get("owner")==items[k].get("owner") and a.get("session")==items[k].get("session")
               and a.get("ticket")==items[k].get("ticket") and type(a.get("active_write")) is bool
               and text(a.get("evidence")))
        if known:
            try: known=dt.timedelta(0)<=at-timestamp(a.get("observed_at"))<=dt.timedelta(minutes=5)
            except OpsError:known=False
        if not known:activity_unknown=True
        if primary:
            preempt.append({"task_id":k,"action":("WAIT_WRITER_THEN_CHECKPOINT" if known and a["active_write"]
                              else "CHECKPOINT_AT_SAFE_BOUNDARY" if known else "HOLD_RECONCILE"),
                            "release":False,"cancel":False})
    out={"decision":"PLAN_ONLY","board_rev":board["rev"],"primary_pending":primary,
         "preemption":preempt,"selected":[],"held":{},"pool_accounting":{},"dispatch":False}
    if primary or activity_unknown:
        out["held"]={k:"primary_priority" if primary else "active_research_unverified" for k in byid}
        return out
    # A shared pool is counted once, regardless of provider/model aliases. Two currencies
    # (quota and rate requests) are budgeted independently with same-window forecast.
    balances={}
    identities={}
    for pool_id,pool in pools.items():
        if type(pool) is dict and text(pool.get("quota_identity")):
            identities.setdefault(pool["quota_identity"],[]).append(pool_id)
    for pool_id,pool in pools.items():
        f=forecasts.get(pool_id)
        try:
            need(text(pool_id) and type(pool) is dict and type(f) is dict and
                 text(pool.get("quota_identity")) and len(identities[pool["quota_identity"]])==1,
                 "unknown or duplicate quota identity")
            need(pool.get("scope_verified") is True and pool.get("cost_verified_free") is True
                 and pool.get("sharing_verified") is True and text(pool.get("source"))
                 and pool.get("kind")=="observed" and pool.get("unit") in ("tokens","requests"),
                 "unverified pool")
            observed=timestamp(pool.get("observed_at"));reset=timestamp(pool.get("reset_at"))
            rate_reset=timestamp(pool.get("rate_reset_at"))
            need(observed<=at<reset and observed<=at<rate_reset and
                 at-observed<=dt.timedelta(minutes=5),"stale pool")
            need(f.get("kind")=="estimated" and text(f.get("source")) and f.get("unit")==pool["unit"]
                 and f.get("reset_at")==pool["reset_at"] and f.get("rate_reset_at")==pool["rate_reset_at"]
                 and f.get("coverage_verified") is True and f.get("inflight_coverage_verified") is True,
                 "forecast or in-flight coverage unverified")
            forecast_at=timestamp(f.get("estimated_at"))
            need(at-dt.timedelta(minutes=5)<=forecast_at<=at,"stale forecast")
            observed_keys=("remaining","rate_requests_remaining")
            estimate_keys=("primary","uncertainty","inflight_unreflected","primary_rate_requests",
                           "uncertainty_rate_requests","inflight_rate_requests_unreflected")
            need(all(integer(pool.get(x),0,10**15) for x in observed_keys) and
                 all(integer(f.get(x),0,10**15) for x in estimate_keys),"invalid quota estimate")
            reserved=f["primary"]+f["uncertainty"]+f["inflight_unreflected"]
            rate_reserved=f["primary_rate_requests"]+f["uncertainty_rate_requests"]+f["inflight_rate_requests_unreflected"]
            q=max(0,pool["remaining"]-reserved);r=max(0,pool["rate_requests_remaining"]-rate_reserved)
            balances[pool_id]=[q,r]
            out["pool_accounting"][pool_id]={"observed_remaining":pool["remaining"],
               "observed_rate_requests_remaining":pool["rate_requests_remaining"],"unit":pool["unit"],
               "estimated_reserved":reserved,"estimated_rate_requests_reserved":rate_reserved,
               "estimated_initial_surplus":q,"estimated_initial_rate_requests_surplus":r,
               "observed_at":pool["observed_at"],"reset_at":pool["reset_at"],
               "rate_reset_at":pool["rate_reset_at"],"estimated_research_allocated":0,
               "estimated_research_rate_requests_allocated":0}
        except (ValueError,TypeError,KeyError,AttributeError):
            out["pool_accounting"][pool_id]={"status":"HOLD_UNVERIFIED_POOL"}
    worker_ids=[w.get("id") for w in workers if type(w) is dict]
    need(len(worker_ids)==len(workers) and all(text(w) for w in worker_ids) and
         len(set(worker_ids))==len(worker_ids),"invalid worker identities")
    worker_map=dict(zip(worker_ids,workers));worker_reserved={};worker_quota_reserved={};reserved_scopes=[]
    eligible=[]
    for k,p in byid.items():
        c=research[k]
        try:
            need(type(c) is dict and c.get("contract_digest")==reviewed_contracts[k]
                 and text(c.get("baseline")) and text(c.get("value_source"))
                 and text(c.get("checkpoint")) and text(c.get("deliverable"))
                 and c.get("value_kind")=="estimated" and c.get("cost_kind")=="estimated"
                 and c.get("data_authorized") is True and c.get("duplicate_checked") is True,
                 "research contract unknown")
            need(at<timestamp(c.get("deadline")),"research deadline elapsed")
            need(integer(c.get("estimated_benefit_ms"),1,10**15) and
                 integer(c.get("estimated_effort_ms"),1,10**15) and
                 c["estimated_benefit_ms"]>c["estimated_effort_ms"] and
                 integer(c.get("estimated_quota"),1,10**15) and
                 integer(c.get("estimated_rate_requests"),1,10**15) and
                 c.get("unit") in ("tokens","requests") and c.get("estimated_at") is not None,
                 "no justified bounded value")
            need(at-dt.timedelta(minutes=5)<=timestamp(c["estimated_at"])<=at,"stale research estimate")
            wid=c.get("worker_id")
            need(text(wid) and wid in worker_map and type(bindings.get(wid)) is dict,
                 "unknown worker pool binding")
            binding=bindings[wid]
            need(binding.get("verified") is True and binding.get("scope")==project_id and
                 text(binding.get("source")) and at-dt.timedelta(minutes=5)<=timestamp(binding.get("observed_at"))<=at,
                 "stale/unverified pool binding")
            pid=binding.get("pool_id")
            need(pid in balances and c["unit"]==pools[pid]["unit"] and
                 worker_map[wid].get("mode")=="free","only verified free surplus")
            need(at+dt.timedelta(milliseconds=c["estimated_effort_ms"])<=min(timestamp(c["deadline"]),
                 timestamp(pools[pid]["reset_at"]),timestamp(pools[pid]["rate_reset_at"])),"estimated duration exceeds quota or rate window")
            route=route_worker(p,[worker_map[wid]],project_id=project_id,now=now)
            need(route["decision"]=="PROPOSE" and worker_map[wid].get("quota_unit")==c["unit"] and
                 worker_map[wid]["quota_remaining"]>=c["estimated_quota"],"existing route/quota gate held")
            plan=schedule(board,requirements,[p],project_id=project_id,max_workers=1,
                          reviewed_contracts=reviewed_contracts)
            if not plan["selected"]:
                out["held"][k]=plan["held"].get(k,"existing_schedule_hold");continue
            # No conversion to measured savings. Rank by net forecast value and bounded cost.
            net=c["estimated_benefit_ms"]-c["estimated_effort_ms"]
            eligible.append((-net,c["estimated_quota"],timestamp(c["deadline"]),k,wid,pid,plan["selected"][0]))
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            out["held"][k]="research_or_route_unverified"
    eligible.sort(key=lambda x:x[:4])
    for _,_,_,k,wid,pid,proposal in eligible:
        c=research[k];q,r=balances[pid];w=worker_map[wid]
        scopes=tasks.scopes(items[k]["writes"])
        if len(out["selected"])+len(doing)>=max_workers:
            out["held"][k]="capacity";continue
        if w["active_count"]+worker_reserved.get(wid,0)>=w["max_parallel"]:
            out["held"][k]="worker_capacity";continue
        if any(tasks.overlaps(a,b) for a in scopes for b in reserved_scopes):
            out["held"][k]="proposed_scope_conflict";continue
        if (c["estimated_quota"]>q or c["estimated_rate_requests"]>r or
                c["estimated_quota"]+worker_quota_reserved.get(wid,0)>w["quota_remaining"]):
            out["held"][k]="reserved_or_shared_pool_exhausted";continue
        balances[pid]=[q-c["estimated_quota"],r-c["estimated_rate_requests"]]
        worker_reserved[wid]=worker_reserved.get(wid,0)+1;worker_quota_reserved[wid]=worker_quota_reserved.get(wid,0)+c["estimated_quota"];reserved_scopes.extend(scopes)
        acc=out["pool_accounting"][pid]
        acc["estimated_research_allocated"]+=c["estimated_quota"]
        acc["estimated_research_rate_requests_allocated"]+=c["estimated_rate_requests"]
        out["selected"].append({"task_id":k,"worker_id":wid,"pool_id":pid,"requires_claim":True,
             "requires_live_recheck":True,"estimated_quota":c["estimated_quota"],
             "estimated_rate_requests":c["estimated_rate_requests"],
             "estimated_net_value_ms":c["estimated_benefit_ms"]-c["estimated_effort_ms"],
             "packet":proposal["packet"]})
    return out
