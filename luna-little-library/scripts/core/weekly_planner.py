"""Isolated, no I/O: weekly PLAN_ONLY candidate scheduler, upstream gates intact.
Trusted coordinator supplies exact reviewed contracts, observations, bindings, and
estimates; never issue provider calls or persistent reservations. All points
are percentage points in their own window, not tokens. Recheck before claim.
"""
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from math import isfinite
from copy import deepcopy
import ops_v2
import tasks

MAX_AGE = timedelta(hours=1)

def stamp(s):
    # Same validated timestamp domain as upstream; normalize equivalent offsets.
    return ops_v2.timestamp(s).astimezone(timezone.utc)

def number(x, low=0, high=100):
    if type(x) not in (int, float) or not low <= x <= high or not isfinite(x):
        raise ValueError("invalid finite scalar")
    return Decimal(str(x))

def fresh(s, now):
    t = stamp(s)
    if not timedelta(0) <= now-t <= MAX_AGE:
        raise ValueError("stale or future observation")
    return t

def identifier(s):
    return type(s) is str and 0 < len(s) <= 100 and s.isascii() and all(c.isalnum() or c in "_-." for c in s)

def rank(w, packet):
    """Normalize finite router ranking without ID; explicit unknown sorts last.
    Exact parity with upstream valid metrics. Malformed asserted metrics hold.
    """
    measured=(w.get("metrics_measured") is True and ops_v2.text(w.get("metrics_source"))
              and w.get("metrics_capability")==packet["capability"]
              and ops_v2.integer(w.get("metrics_count"),1,10**9))
    rate=w.get("first_pass_rate") if measured else None
    latency=w.get("latency_ms") if measured else None
    rate=number(rate,0,1) if rate is not None else None
    latency=number(latency,0,10**15) if latency is not None else None
    return ({"direct":0,"free":1,"codex":2}[w["mode"]],w["priority"],
            rate is None, -rate if rate is not None else Decimal(0),
            latency is None, latency if latency is not None else Decimal(0))

def adapter(packet, providers, *, project_id, now):
    """Use actual pinned router to gate every candidate (not held-map inference).
    Full call validates the original provider snapshot; singleton calls recover
    PROPOSE candidates and reasons. Fail closed if rank parity breaks.
    """
    base=ops_v2.route_worker(packet,providers,project_id=project_id,now=now)
    eligible=[]; held={}; rank_rejected=False
    for w in providers:
        single=ops_v2.route_worker(packet,[w],project_id=project_id,now=now)
        wid=w["id"]
        if single["decision"]!="PROPOSE" or single["worker_id"]!=wid or single["requires_live_recheck"] is not True:
            held[wid]=single["held"].get(wid,"upstream_gate_hold")
        else:
            try: eligible.append((rank(w,packet),wid))
            except (ValueError,TypeError,KeyError,OverflowError):
                held[wid]="adapter_invalid_rank"; rank_rejected=True
    eligible.sort()
    if any(held.get(k)!=v for k,v in base["held"].items()):
        raise ValueError("upstream gate mismatch")
    if not rank_rejected and (eligible[0][1] if eligible else None)!=base["worker_id"]:
        raise ValueError("adapter rank parity mismatch")
    return {"base":base,"eligible":eligible,"held":held,"requires_live_recheck":True}

def commitment_keys(pool):
    """Unknown commitment identities cannot be treated as an empty pool."""
    if type(pool) is not dict:
        raise ValueError("unknown commitment pool")
    commitments=pool.get("inflight_tasks")
    demand=pool.get("demand")
    if type(commitments) is not list or len(commitments)>100 or type(demand) is not dict or len(demand)>100:
        raise ValueError("ambiguous/doubled demand")
    # Task IDs share the board's canonical grammar, including foreign task IDs.
    # The looser pool/account/worker identifier grammar is not interchangeable.
    for key in commitments:
        tasks.task_id(key)
    for key in demand:
        tasks.task_id(key)
    if len(set(commitments))!=len(commitments) or set(commitments)&set(demand):
        raise ValueError("ambiguous/doubled demand")
    return commitments,demand

def pool_state(pool, now):
    """Single shared identity, version, forecast coverage, weekly W/I/D/E/S.
    D represented by distinct forecast task IDs, excluding I by construction.
    """
    if (type(pool) is not dict or pool.get("verified") is not True
        or pool.get("sharing_verified") is not True
        or pool.get("forecast_verified") is not True
        or pool.get("inflight_disjoint_verified") is not True
        or not identifier(pool.get("identity")) or not identifier(pool.get("account"))
        or type(pool.get("version")) is not int or pool["version"]<1
        or pool.get("unit")!="percent" or not ops_v2.text(pool.get("source"))):
        raise ValueError("unverified pool/forecast")
    observed=fresh(pool["observed_at"],now); fresh(pool["forecast_at"],now)
    reset=stamp(pool["weekly_reset_at"])
    if pool.get("reset_verified") is not True or not observed<=now<reset or reset-now>timedelta(days=8):
        raise ValueError("weekly reset recheck")
    W,I,E=(number(pool[k]) for k in ("W","I","E"))
    commitments,demand=commitment_keys(pool)
    D={k:number(v) for k,v in demand.items()}
    S=max(Decimal(0),W-I-sum(D.values())-E)
    useful=number(pool["forecast_useful_extra"])
    hours=number(pool["active_hours"],0,192)
    if hours>Decimal(str((reset-now).total_seconds()/3600)):
        raise ValueError("active hours beyond weekly reset")
    # Short windows explicitly present or inapplicable, not guessed. Shared
    # short balances go with this same verified pool and reserve independently.
    short=pool.get("short")
    if type(short) is not dict or len(short)>8 or not all(identifier(k) and k!="weekly" for k in short):
        raise ValueError("unknown short window configuration")
    if not short and pool.get("weekly_only_verified") is not True:
        raise ValueError("short applicability unknown")
    if short and pool.get("weekly_only_verified") is True:
        raise ValueError("conflicting short applicability")
    shorts={}
    for name,w in short.items():
        if (type(w) is not dict or w.get("verified") is not True or w.get("unit")!="percent"
            or not ops_v2.text(w.get("source"))):
            raise ValueError("short data unknown")
        at=fresh(w["observed_at"],now)
        # A raw countdown is not a new allowance or ranking feature.
        if w.get("reset_at") is not None:
            if w.get("reset_verified") is not True or not at<=now<stamp(w["reset_at"]):
                raise ValueError("short reset recheck")
        elif w.get("reset_verified") is True:
            raise ValueError("inconsistent short reset evidence")
        R,J,F=(number(w[k]) for k in ("remaining","inflight","error"))
        shorts[name]={"available":max(Decimal(0),R-J-F),"remaining":R,"at":at,
                      "reset_at":stamp(w["reset_at"]) if w.get("reset_at") is not None else None}
    return {"identity":pool["identity"],"account":pool["account"],"version":pool["version"],
            "W":W,"I":I,"D":D,"E":E,"S":S,"useful":useful,"hours":hours,"observed":observed,
            "reset":reset,"shorts":shorts,"inflight":set(commitments)}

def bind(w,b,p,now):
    if (type(b) is not dict or b.get("verified") is not True or b.get("account")!=p["account"]
        or b.get("identity")!=p["identity"] or type(b.get("version")) is not int or b.get("version")!=p["version"]
        or not ops_v2.text(b.get("source")) or w["mode"]!="codex"):
        raise ValueError("unverified binding")
    fresh(b["observed_at"],now)
    if (number(w["weekly_remaining_percent"])!=p["W"] or stamp(w["weekly_observed_at"])!=p["observed"]
        or stamp(w["weekly_reset_at"])!=p["reset"] or w["quota_unit"]!="percent"):
        raise ValueError("weekly evidence mismatch")
    name=b.get("quota_window")
    if name=="weekly":
        R,at,reset=p["W"],p["observed"],p["reset"]
    elif name in p["shorts"]:
        s=p["shorts"][name];R,at,reset=s["remaining"],s["at"],s["reset_at"]
    else:
        raise ValueError("unknown binding window")
    rr=stamp(w["quota_reset_at"]) if w.get("quota_reset_at") is not None else None
    if number(w["quota_remaining"])!=R or stamp(w["quota_observed_at"])!=at or rr!=reset:
        raise ValueError("upstream quota window mismatch")

def metadata(m,now):
    if (type(m) is not dict or m.get("verified") is not True or m.get("useful") is not True
        or type(m.get("primary")) is not bool or type(m.get("priority")) is not int
        or not 0<=m["priority"]<=100 or m.get("deadline_verified") is not True
        or not ops_v2.text(m.get("value_source")) or not ops_v2.text(m.get("checkpoint"))):
        raise ValueError("unreviewed/non-useful task")
    deadline=stamp(m["deadline"])
    if deadline<=now: raise ValueError("deadline")
    return (not m["primary"],m["priority"],deadline,-number(m["value"],0.000001,10**9))

def estimate(c,p,now,deadline):
    if (type(c) is not dict or c.get("verified") is not True or c.get("kind")!="estimated"
        or c.get("unit")!="percent" or not ops_v2.text(c.get("source"))
        or type(c.get("pool_version")) is not int or c.get("pool_version")!=p["version"] or c.get("pool_identity")!=p["identity"]):
        raise ValueError("unverified estimate")
    fresh(c["estimated_at"],now)
    weekly=number(c["weekly"],0.000001)
    if type(c.get("seconds")) is not int or not 1<=c["seconds"]<=604800:
        raise ValueError("duration unknown")
    if now+timedelta(seconds=c["seconds"])>min(deadline,p["reset"]):
        raise ValueError("does not fit weekly/deadline")
    # Short reset is a boundary for this proposed stage, never a ranking feature.
    # Do not rely on unobserved allowance after that boundary.
    if any(w["reset_at"] is not None and now+timedelta(seconds=c["seconds"])>w["reset_at"] for w in p["shorts"].values()):
        raise ValueError("stage crosses verified short reset: split or recheck")
    short=c.get("short")
    if type(short) is not dict or set(short)!=set(p["shorts"]):
        raise ValueError("missing/extra short estimate")
    return weekly,{k:number(v,0.000001) for k,v in short.items()}

def available(p):
    return max(Decimal(0),p["W"]-p["I"]-sum(p["D"].values())-p["E"])

def can_reserve(p,task,primary,weekly,short,capacity_seconds=0):
    if task in p["inflight"]:return "already_committed"
    if p["W"]<=0:return "weekly_empty"
    if task in p["D"]:
        if not primary or p["D"][task]!=weekly:
            return "forecast_reconcile"
        # Conservative: without verified ordering among forecast items, all
        # other D is protected, never borrow an unranked commitment.
        if p["I"]+sum(p["D"].values())+p["E"]>p["W"]:
            return "weekly_commitments_insufficient"
    elif weekly>available(p):return "weekly_insufficient"
    if any(v>p["shorts"][k]["available"] for k,v in short.items()):
        return "short_insufficient"
    if not primary and (p["hours"]==0 or Decimal(capacity_seconds)>p["hours"]*3600):
        return "no_verified_opportunity"
    return None

def reserve(p,task,primary,weekly,short,seconds):
    reason=can_reserve(p,task,primary,weekly,short,seconds)
    if reason:return reason
    if task in p["D"]: del p["D"][task]
    p["I"]+=weekly;p["inflight"].add(task)
    for k,v in short.items():p["shorts"][k]["available"]-=v
    # Forecasted upcoming opportunity hours, not quota currency or elapsed time.
    p["hours"]=max(Decimal(0),p["hours"]-Decimal(seconds)/3600)
    return None

def view(p):
    s=available(p)
    return {"W":str(p["W"]),"I":str(p["I"]),"D":str(sum(p["D"].values())),
            "E":str(p["E"]),"S":str(s),"version":p["version"],"weekly_reset_utc":p["reset"].isoformat(),
            "reference_points_per_active_hour":str(s/p["hours"]) if p["hours"]>0 else None,
            "short_available":{k:str(v["available"]) for k,v in p["shorts"].items()}}

def plan(board,requirements,packets,providers,*,project_id,now,reviewed_contracts,
         expected_rev,metadata_by_task,pools,bindings,estimates,max_workers=1,active_supplement=None):
    """Return baseline and weekly PLAN_ONLY virtual reservations. Actual CAS is
    required on board *and* each shared pool before any real acceptance.
    """
    at=stamp(now)
    if type(expected_rev) is not int or board["rev"]!=expected_rev:raise ValueError("stale board")
    if type(max_workers) is not int or not 1<=max_workers<=16:raise ValueError("capacity")
    if type(packets) is not list or len(packets)>100 or len({p["task_id"] for p in packets})!=len(packets):
        raise ValueError("duplicate or unbounded tasks")
    if type(providers) is not list or len(providers)>32:raise ValueError("invalid providers")
    if any(type(x) is not dict or len(x)>3200 for x in (metadata_by_task,pools,bindings,estimates)):
        raise ValueError("invalid registries")
    if len(pools)>32 or len(bindings)>32:raise ValueError("unbounded pool registry")
    # Do not count the same identity under aliases or one account under
    # multiple weekly pools. Aliases may bind the same verified pool.
    valid={};pool_errors={};identities={};accounts={};commitments_by_pool={};commitments_unknown=False
    for k,v in pools.items():
        # Commitment identities are a cross-pool constraint even if quota,
        # forecast amounts or other evidence in that pool is stale.
        try:
            commitments_by_pool[k]=commitment_keys(v)
        except ValueError:
            commitments_unknown=True
        try:
            if not identifier(k):raise ValueError("invalid pool id")
            p=pool_state(v,at);valid[k]=p
            identities.setdefault(p["identity"],[]).append(k);accounts.setdefault(p["account"],[]).append(k)
        except (ValueError,TypeError,KeyError,OverflowError):pool_errors[k]="pool_unknown_or_stale"
    # Even malformed aliases with claimed same identity invalidate the healthy alias.
    for k,p in list(valid.items()):
        if (len(identities[p["identity"]])!=1 or len(accounts[p["account"]])!=1
            or any(j!=k and type(x) is dict and (x.get("identity")==p["identity"] or x.get("account")==p["account"]) for j,x in pools.items())):
            pool_errors[k]="duplicate_pool_identity_or_account";del valid[k]
    active_supplement={} if active_supplement is None else active_supplement
    if type(active_supplement) is not dict or len(active_supplement)>100:raise ValueError("invalid activity registry")
    primary_waiting=set()
    held={};upstream={};rows=[];scope_set={};workers={w["id"]:w for w in providers}
    if len(workers)!=len(providers):raise ValueError("duplicate provider")
    for pk in packets:
        k=pk["task_id"]
        scheduled=ops_v2.schedule(board,requirements,[pk],project_id=project_id,max_workers=1,reviewed_contracts=reviewed_contracts)
        if not scheduled["selected"]:held[k]={"task":scheduled["held"].get(k,"schedule_hold")};continue
        scope_set[k]=[] if pk["read_only"] else tasks.scopes(board["items"][k]["writes"])
        ar=adapter(pk,providers,project_id=project_id,now=now)
        upstream[k]={"base":ar["base"],"eligible":[wid for _,wid in ar["eligible"]],"held":ar["held"]}
        held[k]=dict(ar["held"])
        try:m=metadata_by_task[k];mk=metadata(m,at)
        except (ValueError,TypeError,KeyError,OverflowError):held[k]["task"]="metadata_unknown_or_not_useful";continue
        if m["primary"]:primary_waiting.add(k)
        # A logical task already committed in ANY pool must not be proposed in
        # another. An unusable pool with explicit relevant commitments is an
        # unresolved claim, not proof that the work is free to reassign.
        if commitments_unknown:
            held[k]["task"]="cross_pool_commitment_unknown";continue
        inflight_pools={pid for pid,(inflight,_) in commitments_by_pool.items() if k in inflight}
        if inflight_pools:
            held[k]["task"]="cross_pool_inflight_reconcile";continue
        forecast_pools={pid for pid,(_,demand) in commitments_by_pool.items() if k in demand}
        if len(forecast_pools)>1 or any(pid not in valid for pid in forecast_pools):
            held[k]["task"]="cross_pool_forecast_reconcile";continue
        for rank_key,wid in ar["eligible"]:
            w=workers[wid];b=bindings.get(wid)
            try:
                pid=b["pool_id"];p=valid[pid];bind(w,b,p,at)
                # A forecast assigned to another pool may move only through a
                # separately verified coordinator transition, not virtual planning.
                if forecast_pools and pid not in forecast_pools:
                    held[k][wid]="forecast_bound_other_pool";continue
                cost=estimates[(k,wid)];weekly,short=estimate(cost,p,at,mk[2])
                reason=can_reserve(p,k,m["primary"],weekly,short,cost["seconds"])
                if reason:held[k][wid]=reason;continue
                # Quality before tie-breaking. Sole compare of week surplus waste:
                # forecasted eligible extra work not expected to be consumed.
                keys=(mk,rank_key)
                rows.append((keys,k,wid,pid,m["primary"],weekly,short,cost["seconds"]))
            except (ValueError,TypeError,KeyError,OverflowError,AttributeError):held[k][wid]="unknown_binding_window_or_forecast"
    # Both alternatives share candidate set and accounting. After each virtual
    # reservation recompute remaining weekly waste & opportunity before ranking.
    def choose(weekly_mode):
        ps=deepcopy(valid);selected=[];chosen=set();scopes=[];counts={};remaining=list(rows)
        rejected={}
        while remaining and len(selected)<max_workers:
            def key(row):
                keys,k,w,pid,*_=row;p=ps[pid]
                tie=(-max(Decimal(0),available(p)-p["useful"]),p["hours"]) if weekly_mode else ()
                return (*keys,*tie,k,w)
            remaining.sort(key=key)
            _,k,w,pid,primary,weekly,short,seconds=remaining.pop(0)
            if k in chosen:continue
            if not primary and primary_waiting-chosen:
                rejected[(k,w)]="primary_pending";continue
            if workers[w]["active_count"]+counts.get(w,0)>=workers[w]["max_parallel"]:
                rejected[(k,w)]="worker_capacity";continue
            if any(tasks.overlaps(a,b) for a in scopes for b in scope_set[k]):
                rejected[(k,w)]="proposed_scope_conflict";continue
            why=reserve(ps[pid],k,primary,weekly,short,seconds)
            if why:rejected[(k,w)]=why;continue
            chosen.add(k);counts[w]=counts.get(w,0)+1;scopes.extend(scope_set[k])
            selected.append({"task_id":k,"worker_id":w,"pool_id":pid,"weekly_cost_points":str(weekly),
                             "short_eligibility":"SUFFICIENT" if short else "NOT_APPLICABLE",
                             "expected_pool_version":ps[pid]["version"],"requires_live_recheck":True})
        return {"selected":selected,"pool_after":{k:view(v) for k,v in ps.items()},
                "reservation_holds":rejected}
    preemption=[]
    if primary_waiting:
        for k,a in active_supplement.items():
            item=board["items"].get(k,{})
            known=False
            try:
                known=(item.get("state")=="doing" and a.get("verified") is True and a.get("primary") is False
                       and all(a.get(f)==item.get(f) and ops_v2.text(item.get(f)) for f in ("owner","session","ticket"))
                       and type(a.get("active_write")) is bool and ops_v2.text(a.get("checkpoint"))
                       and timedelta(0)<=at-stamp(a["observed_at"])<=timedelta(minutes=5))
            except (ValueError,TypeError,KeyError,AttributeError):pass
            preemption.append({"task_id":k,"action":("WAIT_WRITER_THEN_CHECKPOINT" if a["active_write"] else "CHECKPOINT_AT_SAFE_BOUNDARY") if known else "HOLD_RECONCILE",
                               "release":False,"cancel":False})
    return {"decision":"PLAN_ONLY","dispatch":False,"requires_live_recheck":True,"preemption":preemption,
            "expected_board_rev":expected_rev,"upstream":upstream,"held":held,"pool_holds":pool_errors,
            "baseline":choose(False),"weekly":choose(True)}

def observed_delta(before,after,*,same_batch_verified=False):
    """No estimates as usage, no reset crossing; rounded equal != zero cost."""
    try:
        if (same_batch_verified is not True or before.get("verified") is not True or after.get("verified") is not True
            or any(before[k]!=after[k] for k in ("identity","account","unit"))
            or before["unit"]!="percent" or stamp(before["weekly_reset_at"])!=stamp(after["weekly_reset_at"])):
            return {"status":"UNKNOWN"}
        a,b,r=stamp(before["observed_at"]),stamp(after["observed_at"]),stamp(before["weekly_reset_at"])
        x,y=number(before["W"]),number(after["W"])
        if not a<b<r or y>x:return {"status":"UNKNOWN"}
        return {"status":"ROUNDED_NO_CHANGE_NOT_ZERO" if x==y else "OBSERVED_BATCH_DELTA",
                "points":None if x==y else str(x-y)}
    except (KeyError,ValueError,TypeError,OverflowError,AttributeError):return {"status":"UNKNOWN"}
