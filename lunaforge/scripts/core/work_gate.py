"""Pure requirement and evidence gates, not authority or factual verification.

A trusted coordinator verifies sources and current permissions before applying a
plan. No network, credential reads, model calls, or product writes.
"""
from __future__ import annotations
import copy
import datetime as dt
import json
import math
import re
import unicodedata

class WorkGateError(ValueError):
    pass

REQ_STATES={"Confirmed","Assumption","Open","Blocked","Changed"}
KNOW_STATES={"VERIFIED","UNVERIFIED","CONFLICT","OUTDATED","REJECTED"}
RESOLUTION={"research","owner","permission"}
PRIMARY={"official","manufacturer","standard","research","provider"}
SOURCE_TYPES=PRIMARY|{"community","reference","calculation","test"}
EVIDENCE={"primary","calculation","reproduced_test","reference"}
ID=re.compile(r"[a-z][a-z0-9-]{0,79}")
CREDENTIAL_KEYS={"password","api_key","access_token","refresh_token","auth_token","secret","cookie","session_cookie","private_key"}
SECRET_URL=re.compile(r"(?i)https?://[^\s]+[?&](?:access_token|token|api_key|key|sig|signature|x-amz-signature|password|credential)=")
SECRET=re.compile(r"(?i)(?:-----BEGIN [^\n]+PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-|AKIA|AIza)[\w-]{12,}|(?:api[_ -]?key|password|cookie|secret|bearer|access[_-]?token|refresh[_-]?token|auth[_-]?token)\s*[:=]\s*[^\s]{10,}|https?://[^\s/]+@[^\s/]+)")

def need(cond,msg):
    if not cond:raise WorkGateError(msg)

def ident(s,label):
    need(isinstance(s,str) and ID.fullmatch(s) is not None,f"invalid {label}")
    return s

def usable_text(v,max_len=2000):
    return (isinstance(v,str) and 0<len(v)<=max_len and bool(v.strip()) and not SECRET.search(v) and not SECRET_URL.search(v)
            and not any(unicodedata.category(c) in ("Cc","Cf","Cs") for c in v))

def key_norm(key):
    return key.casefold().replace("-","_").replace(" ","_")

def obvious_credential_fields(v,depth=0):
    if depth>24:return True
    if isinstance(v,dict):
        for k,item in v.items():
            if not isinstance(k,str):return True
            n=key_norm(k)
            if isinstance(item,str) and item.strip() and (n in CREDENTIAL_KEYS or n=="token"):
                return True
            if obvious_credential_fields(item,depth+1):return True
    elif isinstance(v,list):
        return any(obvious_credential_fields(x,depth+1) for x in v)
    return False

def complete_value(v,depth=0):
    if depth>12 or v is None:return False
    if type(v) in (bool,int):return True
    if type(v) is float:return math.isfinite(v)
    if isinstance(v,str):return usable_text(v)
    if isinstance(v,list) and v:
        return all(complete_value(x,depth+1) for x in v)
    if isinstance(v,dict) and v:
        return all(usable_text(k,200) and complete_value(x,depth+1) for k,x in v.items())
    return False

def has_value(v):
    if not complete_value(v) or obvious_credential_fields(v):return False
    try:
        raw=json.dumps(v,ensure_ascii=False,allow_nan=False,sort_keys=True)
        return len(raw)<=4000 and not SECRET.search(raw) and not SECRET_URL.search(raw)
    except (ValueError,TypeError,RecursionError):return False

def exactly_equal(a,b):
    try:
        # JSON canonical values retain type distinctions (false != 0, true != 1).
        return json.dumps(a,sort_keys=True,ensure_ascii=False,allow_nan=False)==json.dumps(b,sort_keys=True,ensure_ascii=False,allow_nan=False)
    except (ValueError,TypeError,RecursionError):return False

def time_ok(v):
    if not usable_text(v,100):return False
    try:
        a=dt.datetime.fromisoformat(v.replace("Z","+00:00"))
        return a.tzinfo is not None and a.utcoffset() is not None
    except (ValueError,OverflowError):return False

def validate_record(record):
    need(isinstance(record,dict) and type(record.get("rev")) is int and record["rev"]>0,"invalid record rev")
    ident(record.get("project_id"),"project ID")
    try:
        packed=json.dumps(record,ensure_ascii=False,allow_nan=False)
    except (ValueError,TypeError,RecursionError) as exc:
        raise WorkGateError("invalid requirement metadata") from exc
    need(len(packed)<=2*1024*1024 and not SECRET.search(packed) and not SECRET_URL.search(packed)
         and not obvious_credential_fields(record),"oversized or credential-shaped requirement metadata")
    rs=record.get("requirements")
    need(isinstance(rs,dict) and len(rs)<=1000,"invalid requirements")
    for key,r in rs.items():
        ident(key,"requirement ID")
        need(not (key_norm(key) in CREDENTIAL_KEYS and isinstance(r,dict) and isinstance(r.get("value"),str)
                  and r["value"].strip()),"do not store actual credential requirement values")
        need(isinstance(r,dict) and isinstance(r.get("status"),str) and r["status"] in REQ_STATES,"invalid requirement status")
        need(type(r.get("critical")) is bool,"missing/invalid critical flag")
        need(isinstance(r.get("resolution"),str) and r["resolution"] in RESOLUTION,"invalid resolution")
        question=r.get("question","")
        need(isinstance(question,str) and (question=="" or usable_text(question)),"unsafe question")
        history=r.get("history",[])
        need(isinstance(history,list) and len(history)<=200 and all(isinstance(h,dict) for h in history),"invalid requirement history")
    return record

def req_ready(r):
    if r["status"]=="Confirmed":
        return has_value(r.get("value")) and usable_text(r.get("source"))
    if r["status"]=="Assumption":
        return (not r["critical"] and r.get("authorized") is True and has_value(r.get("value"))
                and usable_text(r.get("rationale")) and usable_text(r.get("recheck")))
    return False

def plan_requirements(record,units):
    """Return only dependency-local hold/ready decisions and unresolved question groups."""
    validate_record(record)
    need(isinstance(units,list) and len(units)<=2000,"invalid work units")
    seen=set();ready=[];held={};missing=set()
    rs=record["requirements"]
    for u in units:
        need(isinstance(u,dict),"invalid work unit")
        k=ident(u.get("id"),"work unit ID")
        need(k not in seen,"duplicate work unit ID");seen.add(k)
        deps=u.get("needs")
        need(isinstance(deps,list) and all(isinstance(d,str) for d in deps) and
             len(set(deps))==len(deps) and all(d in rs for d in deps),"unknown or repeated requirement dependency")
        bad=[d for d in deps if not req_ready(rs[d])]
        if bad:held[k]=bad;missing.update(bad)
        else:ready.append(k)
    questions=[];research=[]
    for key in sorted(missing,key=lambda k:(not rs[k]["critical"],k)):
        req=rs[key]
        if req["resolution"]=="research":
            research.append(key)
        else:
            questions.append({"id":key,"critical":req["critical"],"question":req.get("question",""),
                              "resolution":req["resolution"]})
    return {"ready":ready,"held":held,"owner_questions":questions,"research_needed":research}

def exact_req(record,req_id,expected_rev):
    validate_record(record);ident(req_id,"requirement ID")
    need(type(expected_rev) is int and record["rev"]==expected_rev,"stale requirement record revision")
    need(req_id in record["requirements"],"unknown requirement")
    return record["requirements"][req_id]

def revised_req(record,req_id,old,change,reason,source,now):
    need(usable_text(reason) and usable_text(source) and time_ok(now),"missing change provenance/time")
    history=copy.deepcopy(old.get("history",[]))
    need(len(history)<200,"history full; preserve externally before extending")
    snapshot={k:copy.deepcopy(v) for k,v in old.items() if k!="history"}
    history.append({"previous":snapshot,"reason":reason,"source":source,"at":now,"rev":record["rev"]})
    out=copy.deepcopy(record);out["rev"]+=1
    out["requirements"][req_id].update(change,history=history,updated_at=now)
    return validate_record(out)

def change_requirement(record,req_id,new_value,expected_rev,*,reason,source,now):
    old=exact_req(record,req_id,expected_rev)
    need(new_value is None or has_value(new_value),"proposed requirement value unsafe")
    # None means explicitly withdrawn/unknown, never a replacement guess.
    # Change must invalidate downstream work until a verified confirmation.
    return revised_req(record,req_id,old,
         dict(status="Changed",value=copy.deepcopy(new_value),source=source,authorized=False),
         reason,source,now)

def confirm_requirement(record,req_id,value,source,expected_rev,*,now):
    old=exact_req(record,req_id,expected_rev)
    need(has_value(value) and usable_text(source) and time_ok(now),"confirmation value, source or time missing")
    if old["status"]=="Confirmed" and exactly_equal(old.get("value"),value) and old.get("source")==source:
        return copy.deepcopy(record) # no-op on exact repeat
    # This records a confirmation supplied by the trusted coordinator; the string
    # does not prove the owner actually confirmed it or the source is authoritative.
    return revised_req(record,req_id,old,dict(status="Confirmed",value=copy.deepcopy(value),
                  source=source,authorized=False),"confirmed by verified source / owner",source,now)

def assess_knowledge(entry):
    """Metadata acceptance only: a valid packet does not authenticate a citation or prove truth."""
    def out(status,reason):
        return {"status":status,"usable":status=="VERIFIED","reason":reason}
    if not isinstance(entry,dict):return out("UNVERIFIED","invalid evidence record")
    status=entry.get("status")
    if not isinstance(status,str) or status not in KNOW_STATES:
        return out("UNVERIFIED","unknown evidence status")
    for flag in ("rejected","conflict","outdated"):
        if flag in entry and type(entry[flag]) is not bool:
            return out("UNVERIFIED","invalid evidence anomaly flag")
    if entry.get("rejected") is True or status=="REJECTED":
        return out("REJECTED","rejected evidence is not reusable")
    if entry.get("conflict") is True or status=="CONFLICT":
        return out("CONFLICT","unresolved contradictory source or result")
    if entry.get("outdated") is True or status=="OUTDATED":
        return out("OUTDATED","source or applicability changed")
    if status=="UNVERIFIED":return out("UNVERIFIED","not declared verified by reviewer")
    source=entry.get("source")
    if not isinstance(source,dict) or source.get("accessible") is not True:
        return out("UNVERIFIED","source unavailable or not verified accessible")
    if not (usable_text(source.get("locator")) and usable_text(source.get("version"))
            and time_ok(source.get("checked_at")) and isinstance(source.get("type"),str)
            and source["type"] in SOURCE_TYPES):
        return out("UNVERIFIED","source locator, type, version or checked time missing")
    if not all(usable_text(entry.get(k)) for k in ("conditions","evidence","checked_by")):
        return out("UNVERIFIED","applicability, evidence or reviewer missing")
    kind=entry.get("evidence_kind")
    if not isinstance(kind,str) or kind not in EVIDENCE or kind=="reference":
        return out("UNVERIFIED","reference alone is not verification")
    if kind=="primary" and source["type"] not in PRIMARY:
        return out("UNVERIFIED","primary claim lacks authoritative source type")
    # Reproduced test/calculation still requires the human/agent to verify inputs,
    # formula, units and scope explicitly; this is only a presence/structure check.
    return out("VERIFIED","required metadata present; use only independently checked evidence and stated conditions")

def coordinator_guard(board,role_task_id,owner,session,ticket,expected_rev):
    """Cooperative synthetic/local master-role check; not a platform permission or remote fence."""
    from tasks import authorize_write,TaskError
    try:
        need(isinstance(board,dict) and isinstance(board.get("items"),dict),"invalid coordinator board")
        task=board["items"].get(role_task_id,{})
        need(task.get("intent")=="master-role","not a coordinator role reservation")
        return authorize_write(board,role_task_id,owner,session,ticket,
                               ["coordination/master"],expected_rev)==["coordination/master"]
    except TaskError as exc:
        raise WorkGateError(str(exc)) from exc
