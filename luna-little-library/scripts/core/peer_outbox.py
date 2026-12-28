"""Plan-only final-delivery outbox, isolated synthetic SQLite CAS.

No sender, network, channel lookup, auth, remote fencing, or task allocator.
A trusted integrator must independently verify the job envelope/current version,
origin actor, scoped route mapping, authorization, accepted result and receipt.
Boolean attestations and aliases here are NOT proof of platform permission.
Use an isolated local database; do not share real chat IDs, tokens, payloads, or
raw provider receipts. Route aliases and receipt refs are opaque private metadata.
No claim/action returned here establishes actual delivery. Keep one writer and
verify remote CAS separately before integrating.
"""
from __future__ import annotations

import json
import re
import sqlite3
from copy import deepcopy
from room_delivery_guard import reconcile_pending as room_reconcile_pending

SCHEMA = "peer-outbox-v1"
MAX_ATTEMPTS = 2
MAX_JOBS = 1000
MAX_VERSIONS = 32
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
ACTOR = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
ROUTE = re.compile(r"^alias-[a-z0-9-]{1,60}$")
DIGEST = re.compile(r"^[a-f0-9]{64}$")
ATTEMPT = re.compile(r"^attempt-[A-Za-z0-9_-]{1,80}$")
EVIDENCE = re.compile(r"^receipt-[A-Za-z0-9_-]{1,80}$")

class OutboxError(ValueError):
    pass

class Conflict(OutboxError):
    pass

def require(value, message):
    if not value:
        raise OutboxError(message)

def token(value, pattern, name):
    require(type(value) is str and bool(pattern.fullmatch(value)), "INVALID_"+name)
    return value

def integer(value, name, minimum=1):
    require(type(value) is int and minimum<=value<=2_147_483_647, "INVALID_"+name)
    return value

def flag(value, name):
    require(type(value) is bool, "INVALID_"+name)
    return value

def delivery_key(job, version):
    token(job, KEY, "JOB")
    integer(version, "VERSION")
    return f"{job}-v{version}-final"

def empty():
    return {"schema":SCHEMA,"jobs":{},"evidence":{},"attempt_ids":{}}

def pending_record(job, version):
    return {"key":delivery_key(job,version),"knowledge":"WORKING",
            "delivery":"DELIVERY_PENDING","result_sha256":None,
            "reason":"KNOWLEDGE_PENDING","attempts":[],"cancelled":False}

def lookup(state, job, version, current=True):
    token(job, KEY, "JOB")
    integer(version,"VERSION")
    obj=state["jobs"].get(job)
    require(obj is not None, "UNKNOWN_JOB")
    if current:
        require(obj["current"]==version,"STALE_JOB_VERSION")
    entry=obj["versions"].get(str(version))
    require(entry is not None,"UNKNOWN_VERSION")
    return obj,entry

def origin_check(obj, actor, route_alias):
    token(actor, ACTOR, "ACTOR")
    token(route_alias, ROUTE, "ROUTE")
    require(actor==obj["origin"], "ORIGIN_ONLY")
    require(route_alias==obj["route_alias"],"ROUTE_MISMATCH")

def latest_attempt(entry, attempt_id):
    token(attempt_id, ATTEMPT, "ATTEMPT")
    require(bool(entry["attempts"]) and entry["attempts"][-1]["id"]==attempt_id,
            "STALE_OR_WRONG_ATTEMPT")
    return entry["attempts"][-1]

def disposition(code, changed=False):
    return code,changed

class LocalOutbox:
    """Durable metadata snapshot in a local SQLite transaction.

    expected_rev is mandatory. Multiple *local* instances can contend, but
    remote/session permission, external delivery, and provider idempotency
    are unimplemented. BEGIN IMMEDIATE + conditional revision update; no
    blind retries. A caller on conflict must reread and reconcile evidence.
    """
    def __init__(self, path):
        self.path=str(path)
        conn=self._connect()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL, state TEXT NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO outbox(id,rev,state) VALUES (1,0,?)",
                         (json.dumps(empty(),sort_keys=True,separators=(",",":")),))
        finally:
            conn.close()

    def _connect(self):
        return sqlite3.connect(self.path,timeout=5,isolation_level=None)

    @staticmethod
    def _read(conn):
        rev,raw=conn.execute("SELECT rev,state FROM outbox WHERE id=1").fetchone()
        state=json.loads(raw)
        require(state.get("schema")==SCHEMA,"SCHEMA_MISMATCH")
        return rev,state

    def snapshot(self):
        c=self._connect()
        try:
            rev,state=self._read(c)
            return {"revision":rev,"state":state}
        finally:
            c.close()

    def _apply(self, expected_rev, op):
        integer(expected_rev,"REVISION",minimum=0)
        c=self._connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            rev,state=self._read(c)
            if rev!=expected_rev:
                raise Conflict("STALE_CAS")
            # No raw messages; op modifies parsed state only after validation.
            code,changed=op(state)
            if changed:
                raw=json.dumps(state,sort_keys=True,separators=(",",":"))
                require(c.execute("UPDATE outbox SET rev=?,state=? WHERE id=1 AND rev=?",
                                  (rev+1,raw,rev)).rowcount==1,"CAS_FAILED")
                rev+=1
            c.execute("COMMIT")
            return {"decision":code,"revision":rev,"plan_only":True,"dispatch":False}
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def register(self, job, version, origin, route_alias, *, envelope_verified, expected_rev):
        """Trusted envelope adapter supplies accepted job/version and immutable origin.
        This function does not decide task roles, ownership or scope.
        """
        token(job,KEY,"JOB");integer(version,"VERSION");token(origin,ACTOR,"ACTOR");token(route_alias,ROUTE,"ROUTE")
        require(flag(envelope_verified,"ENVELOPE") is True,"ENVELOPE_UNVERIFIED")
        def op(s):
            obj=s["jobs"].get(job)
            if obj is None:
                require(version==1 and len(s["jobs"])<MAX_JOBS,"INITIAL_VERSION_OR_CAP")
                s["jobs"][job]={"origin":origin,"route_alias":route_alias,"current":version,
                                "versions":{str(version):pending_record(job,version)}}
                return disposition("REGISTERED",True)
            require(obj["origin"]==origin and obj["route_alias"]==route_alias,"ORIGIN_ROUTE_IMMUTABLE")
            if version==obj["current"]:
                return disposition("DUPLICATE_NOOP")
            require(version==obj["current"]+1 and len(obj["versions"])<MAX_VERSIONS,"VERSION_NOT_NEXT")
            old=obj["versions"][str(obj["current"])]
            if old["delivery"]=="DELIVERY_PENDING":
                old["delivery"]="SUPERSEDED"
                old["reason"]="NEW_JOB_VERSION"
            elif old["delivery"]=="SENDING":
                old["delivery"]="UNCERTAIN"
                old["reason"]="SUPERSEDED_IN_FLIGHT_RECONCILE"
            # Existing UNCERTAIN remains unresolved, blocking any future attempt.
            obj["current"]=version
            obj["versions"][str(version)]=pending_record(job,version)
            return disposition("VERSION_CHANGED",True)
        return self._apply(expected_rev,op)

    def record_knowledge(self, job, version, result_sha256, *, scope_terminal,
                         final_accepted, evidence_verified, expected_rev):
        """Accepted coordinator evidence is external authority, not inferred
        here. Partial/blocked output may be reported only if scope is terminal
        and the final report (including limitations) is actually accepted.
        """
        token(result_sha256,DIGEST,"DIGEST")
        for k,v in (("SCOPE",scope_terminal),("ACCEPTED",final_accepted),("EVIDENCE",evidence_verified)):
            flag(v,k)
        require(evidence_verified,"RESULT_EVIDENCE_UNVERIFIED")
        require(not final_accepted or scope_terminal,"NONTERMINAL_FINAL")
        def op(s):
            obj,e=lookup(s,job,version)
            require(not e["cancelled"],"CANCELLED")
            if e["knowledge"]=="KNOWLEDGE_DONE":
                require(e["result_sha256"]==result_sha256 and final_accepted,"FINAL_RESULT_IMMUTABLE")
                return disposition("DUPLICATE_NOOP")
            require(e["delivery"]=="DELIVERY_PENDING" and not e["attempts"],"DELIVERY_ALREADY_CLAIMED")
            knowledge="KNOWLEDGE_DONE" if final_accepted else "PARTIAL"
            reason="ORIGIN_INBOX_PENDING" if final_accepted else "KNOWLEDGE_PARTIAL"
            if (e["knowledge"],e["result_sha256"],e["reason"])==(knowledge,result_sha256,reason):
                return disposition("DUPLICATE_NOOP")
            e.update(knowledge=knowledge,result_sha256=result_sha256,reason=reason)
            return disposition(knowledge,True)
        return self._apply(expected_rev,op)

    def claim(self, job, version, actor, route_alias, attempt_id, *, actor_verified,
              route_verified, expected_rev):
        """One committed local attempt at a time. Returns PLAN_ONLY claim, not
        permission to dispatch. Unknown route leaves pending origin inbox; actual
        outbound send is intentionally unsupported.
        """
        token(attempt_id,ATTEMPT,"ATTEMPT");flag(actor_verified,"ACTOR_AUTH");flag(route_verified,"ROUTE_AUTH")
        require(actor_verified,"UNVERIFIED_ACTOR")
        def op(s):
            obj,e=lookup(s,job,version);origin_check(obj,actor,route_alias)
            require(not e["cancelled"],"CANCELLED")
            require(e["knowledge"]=="KNOWLEDGE_DONE","KNOWLEDGE_NOT_DONE")
            if e["delivery"] in {"SENDING","UNCERTAIN"}:
                return disposition("RECONCILE_ONLY")
            if e["delivery"]=="DELIVERED":
                return disposition("ALREADY_DELIVERED")
            require(e["delivery"]=="DELIVERY_PENDING","NOT_PENDING")
            if any(v["delivery"] in {"SENDING","UNCERTAIN"} for k,v in obj["versions"].items() if k!=str(version)):
                return disposition("RECONCILE_PREDECESSOR")
            if not route_verified:
                if e["reason"]=="ORIGIN_ROUTE_UNAVAILABLE":
                    return disposition("PENDING_ORIGIN_INBOX")
                e["reason"]="ORIGIN_ROUTE_UNAVAILABLE"
                return disposition("PENDING_ORIGIN_INBOX",True)
            if len(e["attempts"])>=MAX_ATTEMPTS:
                if e["reason"]=="ATTEMPT_CAP":
                    return disposition("ATTEMPT_CAP")
                e["reason"]="ATTEMPT_CAP";return disposition("ATTEMPT_CAP",True)
            require(attempt_id not in s["attempt_ids"],"ATTEMPT_ID_REUSED")
            s["attempt_ids"][attempt_id]=e["key"]
            e["attempts"].append({"id":attempt_id,"state":"CLAIMED","evidence":None})
            e["delivery"]="SENDING";e["reason"]="CLAIMED_PLAN_ONLY"
            return disposition("CLAIMED_PLAN_ONLY",True)
        return self._apply(expected_rev,op)

    def timeout(self, job, version, actor, route_alias, attempt_id, *, actor_verified, expected_rev):
        """Timeout/crash ambiguity, not definitive rejection. No resend."""
        require(flag(actor_verified,"ACTOR_AUTH"),"UNVERIFIED_ACTOR")
        def op(s):
            obj,e=lookup(s,job,version,current=False);origin_check(obj,actor,route_alias)
            a=latest_attempt(e,attempt_id)
            if e["delivery"]=="UNCERTAIN":
                return disposition("RECONCILE_ONLY")
            if e["delivery"]=="DELIVERED":
                return disposition("ALREADY_DELIVERED")
            require(e["delivery"]=="SENDING" and a["state"]=="CLAIMED","NO_INFLIGHT_ATTEMPT")
            e["delivery"]="UNCERTAIN";e["reason"]="TIMEOUT_OR_CRASH"
            return disposition("RECONCILE_ONLY",True)
        return self._apply(expected_rev,op)

    def reconcile(self, job, version, actor, route_alias, attempt_id, result_sha256,
                  receipt_ref, verdict, method, *, actor_verified, evidence_verified, expected_rev):
        """Independently verified exact private evidence only. Missing history,
        ambiguous error, or caller assertion that a message was sent is not proof.
        A definite verified NO_EFFECT releases just the old attempt; a distinct
        bounded CAS attempt may be claimed by origin only, never automatically.
        """
        token(receipt_ref,EVIDENCE,"RECEIPT");token(result_sha256,DIGEST,"DIGEST")
        require(flag(actor_verified,"ACTOR_AUTH"),"UNVERIFIED_ACTOR")
        require(flag(evidence_verified,"EVIDENCE_AUTH"),"UNVERIFIED_EVIDENCE")
        require((verdict=="DELIVERED" and method in {"PROVIDER_RECEIPT","VERIFIED_HISTORY_MATCH"}) or
                (verdict=="NO_EFFECT" and method in {"DEFINITE_REJECTION","AUTHORITATIVE_NO_EFFECT"}),
                "AMBIGUOUS_NOT_EVIDENCE")
        def op(s):
            obj,e=lookup(s,job,version,current=False);origin_check(obj,actor,route_alias)
            require(e["result_sha256"]==result_sha256,"RESULT_MISMATCH")
            token(attempt_id,ATTEMPT,"ATTEMPT")
            fingerprint=[e["key"],actor,route_alias,attempt_id,result_sha256,verdict,method]
            prior=s["evidence"].get(receipt_ref)
            if prior is not None:
                require(prior==fingerprint,"RECEIPT_CONFLICT")
                return disposition("DUPLICATE_NOOP")
            a=latest_attempt(e,attempt_id)
            require(e["delivery"] in {"SENDING","UNCERTAIN"} and a["state"]=="CLAIMED",
                    "NO_INFLIGHT_ATTEMPT")
            s["evidence"][receipt_ref]=fingerprint;a["evidence"]=receipt_ref;a["state"]=verdict
            if verdict=="DELIVERED":
                e["delivery"]="DELIVERED";e["reason"]="VERIFIED_RECEIPT"
                return disposition("DELIVERED",True)
            if e["cancelled"]:
                e["delivery"]="CANCELLED";e["reason"]="CANCELLED_NO_EFFECT"
            elif obj["current"]!=version:
                e["delivery"]="SUPERSEDED";e["reason"]="PREDECESSOR_NO_EFFECT"
            else:
                e["delivery"]="DELIVERY_PENDING"
                e["reason"]="VERIFIED_NO_EFFECT" if len(e["attempts"])<MAX_ATTEMPTS else "ATTEMPT_CAP"
            return disposition("VERIFIED_NO_EFFECT",True)
        return self._apply(expected_rev,op)

    def cancel(self,job,version,actor,route_alias,*,actor_verified,owner_cancel_verified,expected_rev):
        require(flag(actor_verified,"ACTOR_AUTH") and flag(owner_cancel_verified,"CANCEL_AUTH"),"CANCEL_UNVERIFIED")
        def op(s):
            obj,e=lookup(s,job,version);origin_check(obj,actor,route_alias)
            if e["delivery"]=="DELIVERED":
                return disposition("ALREADY_DELIVERED_NO_RETRACTION")
            if e["cancelled"]:
                return disposition("DUPLICATE_NOOP")
            e["cancelled"]=True
            if e["knowledge"]!="KNOWLEDGE_DONE":
                e["knowledge"]="CANCELLED"
            if e["delivery"] in {"SENDING","UNCERTAIN"}:
                e["delivery"]="UNCERTAIN";e["reason"]="CANCELLED_IN_FLIGHT_RECONCILE"
                return disposition("RECONCILE_ONLY",True)
            e["delivery"]="CANCELLED";e["reason"]="CANCELLED"
            return disposition("CANCELLED",True)
        return self._apply(expected_rev,op)

def pending_room_hints(room_state, authoritative_events, own):
    """Reuse pinned room guard for unobserved inbound event IDs only.
    Hints do not authorize a final delivery or substitute for receipt/history.
    """
    token(own,ACTOR,"ACTOR")
    return room_reconcile_pending(room_state,authoritative_events,own)
