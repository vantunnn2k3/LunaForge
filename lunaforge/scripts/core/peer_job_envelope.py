"""Local metadata-only peer job adapter, NOT an auth service or remote fence.

The caller must supply authenticated actors, project permissions, verified
request/route aliases and independent stop/fence evidence from a trusted
control plane. IDs and evidence fields are synthetic, not credentials.
One in-process store is authoritative across all jobs for this scope. Actual
cross-process CAS, resource enforcement, durable state and delivery belong to
other layers. The old global coordinator_guard is not broadened; use the same
tasks.authorize_write gate on distinct per-job role reservations instead.
"""
import copy
import hashlib
import re
import threading
import tasks

_UNSET = object()

class PeerError(ValueError):
    pass

def need(cond, msg):
    if not cond:
        raise PeerError(msg)

def ident(v, label):
    need(type(v) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,29}",v), "invalid "+label)
    return v

def alias(v, label):
    need(type(v) is str and re.fullmatch(r"alias-[a-z0-9-]{1,60}",v), "invalid opaque "+label)
    return v

def digest(v):
    need(type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v), "invalid request fingerprint")
    return v

def positive(v, label):
    need(type(v) is int and v > 0, "invalid "+label)

def _cred(c):
    need(type(c) is tuple and len(c)==3,"credential tuple required")
    ident(c[0],"actor")
    for value,label in zip(c[1:],("session","ticket")):
        tasks.identity(value,label)
    return c

def _role_key(job): return "role-"+job
def _part_key(job,part):
    # Length prefix prevents j-a/b and j/a-b from colliding.
    return f"part-{len(job):02d}-{job}-{part}"
def _role_scope(job): return "coordination/jobs/"+job

def _qualify(job, value):
    # Stable, exact root identity separates independent requests without
    # bypassing the core normalized duplicate checks *within* each job.
    # Do not use part IDs: that would mask intra-job duplicate intent/goal.
    tasks.plain(value,"original intent/goal",1000)
    tasks.text_key(value)
    key=hashlib.sha256(job.encode("ascii")).hexdigest()
    return "peer-job "+key+" "+value

class PeerBoard:
    """Trusted, single in-memory CAS store with a shared existing task board."""
    def __init__(self, allowed_actors):
        need(type(allowed_actors) in (set,frozenset,list,tuple) and allowed_actors,
             "allowed actors required")
        for actor in allowed_actors: ident(actor,"allowed actor")
        self._actors=frozenset(allowed_actors)
        self._lock=threading.RLock()
        self._state={"rev":1,"jobs":{}, "task_board":{"rev":1,"items":{}}}

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._state)

    def _actor(self,x):
        need(ident(x,"actor") in self._actors,"actor not authorized")
        return x

    def _keys(self, d, fields, label):
        need(type(d) is dict and set(d)==set(fields.split()),"invalid "+label)

    def _txn(self, expected_rev, op):
        # Intentionally trusted same-process adapter; no externally callable op
        # selection or remote locking. No mutation is published on failure.
        with self._lock:
            need(type(expected_rev) is int and expected_rev==self._state["rev"],"stale board CAS")
            before=self._state
            work=copy.deepcopy(before)
            result=op(work)
            if result is False:
                need(work==before,"unexpected replay mutation")
                return copy.deepcopy(before)
            for key,old in before["jobs"].items():
                new=work["jobs"][key]
                for field in ("job_id","project_id","request_id","origin_agent","reply_to_ref","role_task_id"):
                    need(new[field]==old[field],"immutable origin/route")
            tasks.validate_board(work["task_board"])
            work["rev"]+=1
            self._state=work
            return copy.deepcopy(work)

    def _job(self, s, job_id, version, epoch, job_rev=_UNSET):
        ident(job_id,"job")
        need(job_id in s["jobs"],"unknown job")
        job=s["jobs"][job_id]
        positive(version,"version");positive(epoch,"epoch")
        need((version,epoch)==(job["version"],job["epoch"]),"stale job version or epoch")
        if job_rev is not _UNSET:
            positive(job_rev,"job rev")
            need(job_rev==job["revision"],"stale job revision")
        return job

    def _role(self, s, job, cred):
        actor,session,ticket=_cred(cred);self._actor(actor)
        need(actor==job["coordinator"],"not current coordinator")
        tb=s["task_board"]
        role_id=job["role_task_id"]
        need(tb["items"][role_id]["intent"]==_qualify(job["job_id"],"peer role reservation"),"invalid role reservation")
        tasks.authorize_write(tb,role_id,actor,session,ticket,[_role_scope(job["job_id"])],tb["rev"])

    @staticmethod
    def _touch(job):
        job["revision"]+=1

    def register(self, request, coordinator_cred, expected_rev, *, now):
        """First receipt from the trusted origin; fresh exact replay is no-op."""
        def op(s):
            self._keys(request,"job_id project_id request_id origin_agent reply_to_ref request_fingerprint","root request")
            j=ident(request["job_id"],"job")
            ident(request["project_id"],"project")
            ident(request["request_id"],"request")
            actor,session,ticket=_cred(coordinator_cred);self._actor(actor)
            self._actor(request["origin_agent"])
            alias(request["reply_to_ref"],"private route");digest(request["request_fingerprint"])
            for old in s["jobs"].values():
                if old["request_id"]==request["request_id"] or old["job_id"]==j:
                    # Replay may arrive after a successful handoff or a later
                    # job version. Compare immutable initial request digest,
                    # not mutable current request/version or coordination ticket.
                    need(all(old[k]==request[k] for k in ("job_id","project_id","request_id","origin_agent","reply_to_ref"))
                         and old["initial_fingerprint"]==request["request_fingerprint"],
                         "conflicting root replay")
                    return False
            need(request["origin_agent"]==actor,"first caller is not origin")
            task_id=_role_key(j)
            tb=copy.deepcopy(s["task_board"])
            need(task_id not in tb["items"],"role ID collision")
            tb["items"][task_id]={"intent":_qualify(j,"peer role reservation"),"goal":_qualify(j,"coordinate root job"),
                "origin":"synthetic-peer-role","writes":[_role_scope(j)],"needs":[],"state":"ready"}
            tb["rev"]+=1
            tb=tasks.claim(tb,task_id,actor,session,ticket,tb["rev"],now=now)
            s["task_board"]=tb
            s["jobs"][j]={**copy.deepcopy(request),"initial_fingerprint":request["request_fingerprint"],
                "coordinator":actor,"epoch":1,"version":1,"revision":1,
                "state":"planning","role_task_id":task_id,"parts":{}}
            return True
        return self._txn(expected_rev,op)

    def plan(self, job_id, version, epoch, job_rev, expected_rev, coordinator_cred, parts):
        """Plan exactly one initial disjoint-part set. Core validates DAG/scope."""
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev);self._role(s,j,coordinator_cred)
            need(j["state"]=="planning" and not j["parts"],"not initial planning")
            need(type(parts) is list and 0<len(parts)<=32,"part count")
            for p in parts:
                self._keys(p,"id actor intent goal writes needs","part")
                ident(p["id"],"part");self._actor(p["actor"])
            need(len({p["id"] for p in parts})==len(parts),"duplicate part")
            ids={p["id"]:_part_key(job_id,p["id"]) for p in parts}
            tb=copy.deepcopy(s["task_board"])
            for p in parts:
                key=ids[p["id"]]
                need(key not in tb["items"],"part ID collision")
                normalized=tasks.scopes(p["writes"])
                need(not any(tasks.overlaps(x,"coordination/jobs") for x in normalized),
                     "reserved coordination scope")
                need(type(p["needs"]) is list and all(type(x) is str and x in ids for x in p["needs"]),
                     "unknown part dependency")
                tb["items"][key]={"intent":_qualify(job_id,p["intent"]),"goal":_qualify(job_id,p["goal"]),"origin":"synthetic-peer-part",
                    "writes":copy.deepcopy(p["writes"]),"needs":[ids[x] for x in p["needs"]],"state":"ready"}
                j["parts"][p["id"]]={"task_id":key,"actor":p["actor"],"version":version,"claim_epoch":None,"original_intent":p["intent"],"original_goal":p["goal"]}
            tb["rev"]+=1
            tasks.validate_board(tb)
            s["task_board"]=tb;j["state"]="active";self._touch(j)
            return True
        return self._txn(expected_rev,op)

    def _part(self,j,part,actor=None,*,held=False):
        need(j["state"]=="active","job does not accept part actions")
        ident(part,"part")
        need(part in j["parts"],"unknown part")
        p=j["parts"][part]
        need(p["version"]==j["version"],"obsolete part version")
        if actor is not None:
            need(self._actor(actor)==p["actor"],"part assigned another actor")
        if held:
            need(p["claim_epoch"]==j["epoch"],"stale part claim epoch; reconciliation required")
        return p["task_id"]

    def ready_parts(self, job_id, version, epoch, coordinator_cred):
        """Read-only candidate list, not claims; reuse core eligibility gates."""
        with self._lock:
            s=self._state;j=self._job(s,job_id,version,epoch);self._role(s,j,coordinator_cred)
            if j["state"]!="active": return []
            tb=s["task_board"];out=[]
            for k in j["parts"]:
                task_id=self._part(j,k)
                if tb["items"][task_id]["state"]!="ready": continue
                try:
                    tasks.ready_deps(tb,tb["items"][task_id])
                    tasks.no_duplicate(tb,task_id);tasks.no_held_overlap(tb,task_id)
                    out.append(k)
                except tasks.TaskError:
                    pass
            return out

    def claim_part(self, job_id, version, epoch, job_rev, expected_rev, part, cred, *, now):
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev)
            actor,session,ticket=_cred(cred);key=self._part(j,part,actor)
            tb=s["task_board"]
            s["task_board"]=tasks.claim(tb,key,actor,session,ticket,tb["rev"],now=now)
            j["parts"][part]["claim_epoch"]=epoch
            self._touch(j);return True
        return self._txn(expected_rev,op)

    def authorize_part(self, job_id, version, epoch, expected_rev, part, cred, targets):
        """Current read-only plan gate, not permission or a durable write lock."""
        with self._lock:
            s=self._state
            need(type(expected_rev) is int and expected_rev==s["rev"],"stale board CAS")
            j=self._job(s,job_id,version,epoch)
            actor,session,ticket=_cred(cred);key=self._part(j,part,actor,held=True)
            tb=s["task_board"]
            return tasks.authorize_write(tb,key,actor,session,ticket,targets,tb["rev"])

    def accept_part(self, job_id, version, epoch, job_rev, expected_rev, part, cred, targets, *, evidence, now):
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev)
            actor,session,ticket=_cred(cred);key=self._part(j,part,actor,held=True)
            tb=s["task_board"]
            s["task_board"]=tasks.accept_result(tb,key,actor,session,ticket,targets,tb["rev"],
                evidence=evidence,now=now)
            self._touch(j);return True
        return self._txn(expected_rev,op)

    def review_part(self, job_id, version, epoch, job_rev, expected_rev, part, worker_cred, reviewer, *, evidence, now):
        """Reviewer identity is an independently authenticated caller attestation."""
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev)
            actor,session,ticket=_cred(worker_cred);key=self._part(j,part,actor,held=True)
            self._actor(reviewer)
            tb=s["task_board"]
            s["task_board"]=tasks.transition(tb,key,actor,session,ticket,"done",tb["rev"],
                evidence=evidence,now=now,reviewer=reviewer)
            self._touch(j);return True
        return self._txn(expected_rev,op)

    def transfer(self, job_id, version, epoch, job_rev, expected_rev, old_cred, new_cred, proof, *, checkpoint, now):
        """Only trusted, body-bound stop/fence observation; never silence."""
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev);self._role(s,j,old_cred)
            need(j["state"] in ("planning","active","needs_replan"),"job cannot transfer")
            old_actor,old_session,old_ticket=_cred(old_cred)
            new_actor,new_session,new_ticket=_cred(new_cred);self._actor(new_actor)
            need(new_actor!=old_actor,"new coordinator must be distinct")
            self._keys(proof,"job_id version epoch job_revision old_actor old_session old_ticket kind verified verified_by old_running old_can_write fence_verified evidence_ref","transfer proof")
            exact={"job_id":job_id,"version":version,"epoch":epoch,"job_revision":job_rev,
                "old_actor":old_actor,"old_session":old_session,"old_ticket":old_ticket}
            need(all(type(proof[k]) is type(v) and proof[k]==v for k,v in exact.items()),
                 "stale/contradictory authority evidence")
            need(proof["verified"] is True and self._actor(proof["verified_by"])!=old_actor,
                 "independent verified stop/fence required")
            need(type(proof["old_running"]) is bool and proof["old_can_write"] is False
                 and type(proof["fence_verified"]) is bool,"contradictory or unknown write evidence")
            kind=proof["kind"]
            need((kind=="stopped" and proof["old_running"] is False) or
                 (kind=="fenced" and proof["fence_verified"] is True),
                 "unverified stop/fence; silence not enough")
            alias(proof["evidence_ref"],"stop/fence evidence")
            alias(checkpoint,"checkpoint")
            tb=s["task_board"]
            s["task_board"]=tasks.handoff(tb,j["role_task_id"],old_actor,old_session,old_ticket,
                new_actor,new_session,new_ticket,tb["rev"],stopped_evidence=kind+" "+proof["evidence_ref"],
                checkpoint=checkpoint,now=now)
            j["coordinator"]=new_actor;j["epoch"]+=1;self._touch(j)
            return True
        return self._txn(expected_rev,op)

    def invalidate(self, job_id, version, epoch, job_rev, expected_rev, coordinator_cred, owner_event):
        """Halt on change/cancel; keep old task locks for explicit reconciliation."""
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev);self._role(s,j,coordinator_cred)
            need(j["state"] in ("planning","active"),"already halted/finished")
            self._keys(owner_event,"request_id version kind verified evidence_ref new_fingerprint","owner change")
            need(owner_event["verified"] is True and owner_event["request_id"]==j["request_id"]
                 and type(owner_event["version"]) is int and owner_event["version"]==version,
                 "unverified or stale owner change")
            alias(owner_event["evidence_ref"],"owner event")
            kind=owner_event["kind"]
            need(kind in ("change","cancel"),"unknown owner action")
            if kind=="change":
                fp=digest(owner_event["new_fingerprint"])
                need(fp!=j["request_fingerprint"],"same request fingerprint")
                j["request_fingerprint"]=fp;j["state"]="needs_replan"
            else:
                need(owner_event["new_fingerprint"] is None,"cancel cannot supply new goal")
                j["state"]="cancelled"
            j["version"]+=1;self._touch(j)
            # Global board claims remain held (including role): no premature
            # release/reassign or false proof of remote stop. Replan/release
            # requires a separately verified policy; this adapter is fail-closed.
            return True
        return self._txn(expected_rev,op)

    def complete_work(self, job_id, version, epoch, job_rev, expected_rev, coordinator_cred):
        """Work completion only. No outbox, route dereference or sent state."""
        def op(s):
            j=self._job(s,job_id,version,epoch,job_rev);self._role(s,j,coordinator_cred)
            need(j["state"]=="active" and j["parts"],"no active plan")
            need(all(s["task_board"]["items"][p["task_id"]]["state"]=="done"
                     and p["version"]==version for p in j["parts"].values()),"unfinished parts")
            j["state"]="work_complete";self._touch(j);return True
        return self._txn(expected_rev,op)
