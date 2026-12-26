"""Synthetic local tests for D06/D12/D15; nothing is sent externally."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path

from peer_outbox import LocalOutbox, OutboxError, Conflict, delivery_key, pending_room_hints
from room_delivery_guard import empty as room_empty, decide

HASH=lambda n:hashlib.sha256(("fictional:"+str(n)).encode()).hexdigest()
J="J-demo"
O="agent-3"
R="alias-route-demo"

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"outbox.sqlite"
        self.s=LocalOutbox(self.path)
    def rev(self,s=None):
        return (s or self.s).snapshot()["revision"]
    def data(self,job=J,v=1):
        return self.s.snapshot()["state"]["jobs"][job]["versions"][str(v)]
    def reg(self,job=J,v=1,actor=O,route=R,**kw):
        args={"envelope_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.register(job,v,actor,route,**args)
    def done(self,job=J,v=1,**kw):
        args={"scope_terminal":True,"final_accepted":True,"evidence_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.record_knowledge(job,v,HASH(v),**args)
    def claim(self,job=J,v=1,actor=O,route=R,aid="attempt-a",**kw):
        args={"actor_verified":True,"route_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.claim(job,v,actor,route,aid,**args)
    def delay(self,job=J,v=1,actor=O,route=R,aid="attempt-a",**kw):
        args={"actor_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.timeout(job,v,actor,route,aid,**args)
    def rec(self,job=J,v=1,actor=O,route=R,aid="attempt-a",ref="receipt-R",verdict="DELIVERED",method="PROVIDER_RECEIPT",digest=None,**kw):
        args={"actor_verified":True,"evidence_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.reconcile(job,v,actor,route,aid,digest or HASH(v),ref,verdict,method,**args)
    def cancel(self,job=J,v=1,actor=O,route=R,**kw):
        args={"actor_verified":True,"owner_cancel_verified":True,"expected_rev":self.rev()};args.update(kw)
        return self.s.cancel(job,v,actor,route,**args)
    def ready(self):
        self.reg();self.done()
    def inflight(self):
        self.ready();self.claim()
    def rejected(self,fn,*args,**kw):
        before=self.s.snapshot()
        with self.assertRaises(OutboxError):
            fn(*args,**kw)
        self.assertEqual(before,self.s.snapshot())
    def test_technical_separate_from_delivery(self):
        self.reg()
        self.assertEqual(self.data()["knowledge"],"WORKING")
        self.assertEqual(self.data()["delivery"],"DELIVERY_PENDING")
        self.rejected(self.claim)
        self.done()
        self.assertEqual(self.data()["knowledge"],"KNOWLEDGE_DONE")
        self.assertEqual(self.data()["delivery"],"DELIVERY_PENDING")
        self.assertEqual(self.data()["attempts"],[])
    def test_partial_hold_and_accepted_terminal_summary(self):
        self.reg()
        self.done(scope_terminal=False,final_accepted=False)
        self.assertEqual(self.data()["knowledge"],"PARTIAL")
        self.rejected(self.claim)
        self.rejected(self.done,scope_terminal=False)
        self.done(scope_terminal=True,final_accepted=True)
        self.assertEqual(self.data()["knowledge"],"KNOWLEDGE_DONE")
    def test_unverified_envelope_result_and_actor(self):
        self.rejected(self.reg,envelope_verified=False)
        self.reg()
        self.rejected(self.done,evidence_verified=False)
        self.done()
        self.rejected(self.claim,actor_verified=False)
    def test_immutable_route_and_origin_versions(self):
        self.reg()
        self.rejected(self.reg,v=2,actor="agent-2")
        self.rejected(self.reg,v=2,route="alias-route-other")
        self.reg(v=2)
        self.assertEqual(self.data(v=1)["delivery"],"SUPERSEDED")
        self.rejected(self.done,v=1)
        self.done(v=2)
        self.rejected(self.claim,v=1)
    def test_duplicate_register_no_revision(self):
        self.reg();n=self.rev()
        self.assertEqual(self.reg()["decision"],"DUPLICATE_NOOP")
        self.assertEqual(self.rev(),n)
        self.rejected(self.reg,v=3)
    def test_wrong_actor_route_and_keys(self):
        self.ready()
        self.rejected(self.claim,actor="agent-2")
        self.rejected(self.claim,route="alias-route-other")
        self.rejected(self.claim,route="https://example.test/private")
        self.rejected(self.claim,aid="unbound")
        self.claim()
        self.rejected(self.rec,actor="agent-2")
        self.rejected(self.rec,route="alias-route-other")
        self.rejected(self.rec,aid="attempt-wrong")
        self.rejected(self.rec,digest=HASH("different"))
        self.rejected(self.rec,v=2)
    def test_D12_route_unavailable_origin_inbox(self):
        self.ready()
        result=self.claim(route_verified=False)
        self.assertEqual(result["decision"],"PENDING_ORIGIN_INBOX")
        self.assertIs(result["dispatch"],False)
        self.assertEqual(self.data()["knowledge"],"KNOWLEDGE_DONE")
        self.assertEqual(self.data()["delivery"],"DELIVERY_PENDING")
        self.assertEqual(self.data()["attempts"],[])
        n=self.rev()
        self.assertEqual(self.claim(route_verified=False)["decision"],"PENDING_ORIGIN_INBOX")
        self.assertEqual(self.rev(),n)
        self.rejected(self.claim,actor="agent-1")
        self.assertEqual(self.claim()["decision"],"CLAIMED_PLAN_ONLY")
    def test_D15_concurrent_claim_actual_local_sqlite(self):
        self.ready()
        n=self.rev();barrier=threading.Barrier(2)
        def compete(aid):
            s=LocalOutbox(self.path)
            barrier.wait(timeout=5)
            try:
                return s.claim(J,1,O,R,aid,actor_verified=True,route_verified=True,expected_rev=n)["decision"]
            except Conflict:
                return "STALE_CAS"
        with ThreadPoolExecutor(max_workers=2) as pool:
            r=list(pool.map(compete,["attempt-a","attempt-b"]))
        self.assertCountEqual(r,["CLAIMED_PLAN_ONLY","STALE_CAS"])
        self.assertEqual(len(self.data()["attempts"]),1)
        self.assertEqual(self.claim(aid="attempt-c")["decision"],"RECONCILE_ONLY")
    def test_D06_D12_D15_combined_recovery(self):
        self.ready()
        n=self.rev()
        self.assertEqual(self.claim(route_verified=False,expected_rev=n)["decision"],"PENDING_ORIGIN_INBOX")
        n=self.rev()
        self.claim(expected_rev=n)
        self.rejected(self.claim,aid="attempt-b",expected_rev=n)
        self.delay()
        self.s=LocalOutbox(self.path) # durable state after simulated restart
        self.assertEqual(self.data()["delivery"],"UNCERTAIN")
        self.assertEqual(self.data()["key"],delivery_key(J,1))
        self.assertEqual(self.data()["knowledge"],"KNOWLEDGE_DONE")
        self.rejected(self.rec,verdict="NO_EFFECT",method="EMPTY_HISTORY")
        self.rejected(self.rec,evidence_verified=False)
        self.assertEqual(self.claim(aid="attempt-b")["decision"],"RECONCILE_ONLY")
        self.assertEqual(self.rec(method="VERIFIED_HISTORY_MATCH")["decision"],"DELIVERED")
        revision=self.rev()
        self.assertEqual(self.rec(method="VERIFIED_HISTORY_MATCH")["decision"],"DUPLICATE_NOOP")
        self.assertEqual(self.rev(),revision)
        self.assertEqual(self.claim(aid="attempt-b")["decision"],"ALREADY_DELIVERED")
        self.assertEqual(len(self.data()["attempts"]),1)
    def test_restart_SENDING_never_claim_again(self):
        self.inflight();self.s=LocalOutbox(self.path)
        self.assertEqual(self.data()["delivery"],"SENDING")
        self.assertEqual(self.claim(aid="attempt-b")["decision"],"RECONCILE_ONLY")
        self.delay()
        self.assertEqual(self.data()["delivery"],"UNCERTAIN")
    def test_duplicate_receipt_and_conflicting_ref(self):
        self.inflight();self.rec()
        n=self.rev()
        self.assertEqual(self.rec()["decision"],"DUPLICATE_NOOP")
        self.assertEqual(self.rev(),n)
        self.rejected(self.rec,ref="receipt-new")
        self.rejected(self.rec,method="VERIFIED_HISTORY_MATCH")
        self.rejected(self.rec,verdict="NO_EFFECT",method="DEFINITE_REJECTION")
    def test_different_jobs_independent_same_hash_routes(self):
        self.ready();self.reg(job="J-other",actor="agent-2",route="alias-route-other")
        self.done(job="J-other")
        self.claim()
        self.claim(job="J-other",actor="agent-2",route="alias-route-other",aid="attempt-b")
        self.rec()
        self.rejected(self.rec,job="J-other",actor="agent-2",route="alias-route-other",aid="attempt-b")
        self.rec(job="J-other",actor="agent-2",route="alias-route-other",aid="attempt-b",ref="receipt-other")
        self.assertEqual(self.data()["delivery"],"DELIVERED")
        self.assertEqual(self.data(job="J-other")["delivery"],"DELIVERED")
        self.assertNotEqual(self.data()["key"],self.data(job="J-other")["key"])
    def test_wrong_attempt_on_other_job(self):
        self.inflight();self.reg(job="J-other");self.done(job="J-other")
        self.rejected(self.claim,job="J-other",aid="attempt-a")
        self.claim(job="J-other",aid="attempt-b")
        self.rejected(self.rec,job="J-other",aid="attempt-a")
    def test_cancel_before_final(self):
        self.reg();self.cancel()
        self.assertEqual(self.data()["knowledge"],"CANCELLED")
        self.assertEqual(self.data()["delivery"],"CANCELLED")
        self.rejected(self.done);self.rejected(self.claim)
    def test_cancel_after_knowledge_done(self):
        self.ready()
        self.rejected(self.cancel,owner_cancel_verified=False)
        self.rejected(self.cancel,actor="agent-2")
        self.cancel()
        self.assertEqual(self.data()["knowledge"],"KNOWLEDGE_DONE")
        self.assertEqual(self.data()["delivery"],"CANCELLED")
        self.rejected(self.claim)
    def test_cancel_inflight_definitive_late_receipt(self):
        self.inflight();self.cancel()
        self.assertEqual(self.data()["delivery"],"UNCERTAIN")
        self.rejected(self.claim,aid="attempt-b")
        self.rec()
        self.assertTrue(self.data()["cancelled"])
        self.assertEqual(self.data()["delivery"],"DELIVERED")
        self.assertEqual(self.cancel()["decision"],"ALREADY_DELIVERED_NO_RETRACTION")
    def test_cancel_inflight_no_effect(self):
        self.inflight();self.cancel()
        self.rec(verdict="NO_EFFECT",method="DEFINITE_REJECTION")
        self.assertEqual(self.data()["delivery"],"CANCELLED")
        self.rejected(self.claim,aid="attempt-b")
    def test_stale_version_ambiguous_blocks_new(self):
        self.inflight();self.reg(v=2);self.done(v=2)
        self.assertEqual(self.data(v=1)["delivery"],"UNCERTAIN")
        self.assertEqual(self.claim(v=2,aid="attempt-b")["decision"],"RECONCILE_PREDECESSOR")
        self.rejected(self.claim,v=1)
        self.rec(v=1,verdict="NO_EFFECT",method="AUTHORITATIVE_NO_EFFECT")
        self.assertEqual(self.data(v=1)["delivery"],"SUPERSEDED")
        self.assertEqual(self.claim(v=2,aid="attempt-b")["decision"],"CLAIMED_PLAN_ONLY")
    def test_old_version_verified_late_delivery_never_changes_new(self):
        self.inflight();self.reg(v=2);self.done(v=2)
        self.rec(v=1)
        self.assertEqual(self.data(v=1)["delivery"],"DELIVERED")
        self.assertEqual(self.data(v=2)["delivery"],"DELIVERY_PENDING")
        self.assertEqual(self.claim(v=2,aid="attempt-b")["decision"],"CLAIMED_PLAN_ONLY")
    def test_definite_non_delivery_releases_for_one_bounded_new_CAS(self):
        self.inflight()
        self.rec(verdict="NO_EFFECT",method="DEFINITE_REJECTION")
        self.assertEqual(self.data()["delivery"],"DELIVERY_PENDING")
        self.rejected(self.claim,aid="attempt-a")
        self.claim(aid="attempt-b")
        self.rec(aid="attempt-b",ref="receipt-second",verdict="NO_EFFECT",method="DEFINITE_REJECTION")
        self.assertEqual(self.claim(aid="attempt-c")["decision"],"ATTEMPT_CAP")
        self.assertEqual(len(self.data()["attempts"]),2)
    def test_replay_old_no_effect_during_second_attempt(self):
        self.inflight();self.rec(verdict="NO_EFFECT",method="DEFINITE_REJECTION")
        self.claim(aid="attempt-b");n=self.rev()
        self.assertEqual(self.rec(verdict="NO_EFFECT",method="DEFINITE_REJECTION")["decision"],"DUPLICATE_NOOP")
        self.assertEqual(self.rev(),n)
        self.assertEqual(self.data()["delivery"],"SENDING")
        self.rejected(self.rec,ref="receipt-conflicting")
    def test_knowledge_digest_immutable_after_accepted(self):
        self.ready()
        before=self.s.snapshot()
        with self.assertRaises(OutboxError):
            self.s.record_knowledge(J,1,HASH("changed"),scope_terminal=True,final_accepted=True,evidence_verified=True,expected_rev=self.rev())
        self.assertEqual(self.s.snapshot(),before)
    def test_bad_metadata_and_bool_version(self):
        self.rejected(self.reg,v=True)
        self.rejected(self.reg,job="https://example.test")
        self.rejected(self.reg,route="user@mail.test")
        self.rejected(self.reg,expected_rev=True)
        self.ready()
        self.rejected(self.claim,route_verified=1)
    def test_no_mutation_on_failure_or_stale_CAS(self):
        self.ready()
        old=self.rev();self.claim()
        self.rejected(self.delay,expected_rev=old)
        self.rejected(self.rec,evidence_verified=False)
        self.assertEqual(self.data()["delivery"],"SENDING")
    def test_all_three_origins_and_no_fixed_member_count(self):
        for i,actor in enumerate(["agent-1","agent-2","agent-3","future-peer"],1):
            j=f"job-{i}";r=f"alias-route-{i}";a=f"attempt-{i}"
            self.reg(job=j,actor=actor,route=r);self.done(job=j)
            x=self.claim(job=j,actor=actor,route=r,aid=a)
            self.assertIs(x["plan_only"],True);self.assertIs(x["dispatch"],False)
            self.rec(job=j,actor=actor,route=r,aid=a,ref=f"receipt-{i}")
    def test_room_reconciliation_reuses_guard_seen_dead(self):
        room=room_empty()
        t={"id":"m1","actor":"agent-1","to":O,"type":"TASK","task":"t","revision":1,"contract":"fake-contract","source_id":"fixture-source"}
        authority={"actors":["agent-1",O],"coordinator":"agent-1","tasks":{"t":{"revision":1,"contract":"fake-contract","assignee":O,"effective":True}}}
        after,decision=decide(room,t,authority,O)
        self.assertEqual(decision,"PROPOSE_ACK_ONLY")
        after["dead"][O+"|m2"]={}
        self.assertEqual(pending_room_hints(after,[t,{"id":"m2","to":O},{"id":"m3","to":O},{"id":"m3","to":O},{"id":"m4","to":"agent-2"}],O),["m3"])
    def test_room_hint_cannot_claim_or_mutate_outbox(self):
        self.ready();before=self.s.snapshot()
        self.assertEqual(pending_room_hints(room_empty(),[{"id":"fake","to":O}],O),["fake"])
        self.assertEqual(self.s.snapshot(),before)

    def test_bounded_32_local_races_restart_receipt_oracle(self):
        # Separate jobs with same synthetic goal/result; no coalescing.
        for i in range(32):
            job=f"race-{i}";actor=f"agent-{i%3+1}";route=f"alias-route-race-{i}"
            self.reg(job=job,actor=actor,route=route);self.done(job=job)
            n=self.rev();barrier=threading.Barrier(2)
            def compete(aid):
                s=LocalOutbox(self.path)
                barrier.wait(timeout=5)
                try:
                    return (aid,s.claim(job,1,actor,route,aid,actor_verified=True,route_verified=True,expected_rev=n)["decision"])
                except Conflict:
                    return (aid,"STALE_CAS")
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes=list(pool.map(compete,[f"attempt-race-{i}-a",f"attempt-race-{i}-b"]))
            self.assertCountEqual([v for _,v in outcomes],["CLAIMED_PLAN_ONLY","STALE_CAS"])
            winner=next(aid for aid,v in outcomes if v=="CLAIMED_PLAN_ONLY")
            self.delay(job=job,actor=actor,route=route,aid=winner)
            self.s=LocalOutbox(self.path)
            self.assertEqual(self.data(job=job)["delivery"],"UNCERTAIN")
            self.assertEqual(self.claim(job=job,actor=actor,route=route,aid=f"attempt-race-{i}-c")["decision"],"RECONCILE_ONLY")
            ref=f"receipt-race-{i}"
            self.rec(job=job,actor=actor,route=route,aid=winner,ref=ref,method="VERIFIED_HISTORY_MATCH")
            n=self.rev()
            self.assertEqual(self.rec(job=job,actor=actor,route=route,aid=winner,ref=ref,method="VERIFIED_HISTORY_MATCH")["decision"],"DUPLICATE_NOOP")
            self.assertEqual(self.rev(),n)
            row=self.data(job=job)
            self.assertEqual((row["delivery"],len(row["attempts"]),row["key"]),("DELIVERED",1,delivery_key(job,1)))

if __name__=="__main__":
    unittest.main()
