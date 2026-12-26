import copy
import threading
import unittest
import random
import tasks
import work_gate
from peer_job_envelope import PeerBoard, PeerError

NOW="2026-12-26T12:15:00Z"
L1=("agent-1","role-session-1","role-ticket-1")
L2=("agent-2","role-session-2","role-ticket-2")
L3=("agent-3","role-session-3","role-ticket-3")
L4=("agent-4","role-session-4","role-ticket-4")
W1=("agent-1","part-session-1","part-ticket-1")
W2=("agent-2","part-session-2","part-ticket-2")
W3=("agent-3","part-session-3","part-ticket-3")
ERROR=(PeerError,tasks.TaskError)

def request(job="j1", actor="agent-2", request_id=None, route=None, fingerprint="a"*64):
    return {"job_id":job,"project_id":"demo","request_id":request_id or "request-"+job,
        "origin_agent":actor,"reply_to_ref":route or "alias-route-"+job,"request_fingerprint":fingerprint}

def part(id="a",actor="agent-2",scope="repo/a",needs=(),tag=None):
    tag=tag or id
    return {"id":id,"actor":actor,"intent":"intent "+tag,"goal":"goal "+tag,
        "writes":[scope],"needs":list(needs)}

class PeerTests(unittest.TestCase):
    def setUp(self):
        self.b=PeerBoard(["agent-1","agent-2","agent-3","agent-4"])
    def reg(self,job="j1",cred=L2,**kwargs):
        return self.b.register(request(job,cred[0],**kwargs),cred,self.b.snapshot()["rev"],now=NOW)
    def args(self,job,**kw):
        s=self.b.snapshot();j=s["jobs"][job]
        return (job,kw.get("version",j["version"]),kw.get("epoch",j["epoch"]),
            kw.get("job_rev",j["revision"]),kw.get("rev",s["rev"]))
    def plan(self,job="j1",cred=L2,parts=None):
        return self.b.plan(*self.args(job),cred,parts or [part()])
    def claim(self,job="j1",p="a",cred=W2,**kw):
        return self.b.claim_part(*self.args(job,**kw),p,cred,now=NOW)
    def authorize(self,job="j1",p="a",cred=W2,targets=None,**kw):
        a=self.args(job,**kw)
        return self.b.authorize_part(a[0],a[1],a[2],a[4],p,cred,targets or ["repo/a/file"])
    def accept(self,job="j1",p="a",cred=W2,targets=None,**kw):
        return self.b.accept_part(*self.args(job,**kw),p,cred,targets or ["repo/a/file"],
            evidence="synthetic result",now=NOW)
    def review(self,job="j1",p="a",cred=W2,reviewer="agent-1",**kw):
        return self.b.review_part(*self.args(job,**kw),p,cred,reviewer,evidence="independent fixture",now=NOW)
    def start(self,parts=None):
        self.reg();self.plan(parts=parts)
    def fail_unchanged(self, fn, errors=ERROR):
        before=self.b.snapshot()
        with self.assertRaises(errors): fn()
        self.assertEqual(self.b.snapshot(),before)
    def proof(self,job="j1",cred=L2,**kw):
        a=self.args(job)
        p=dict(job_id=job,version=a[1],epoch=a[2],job_revision=a[3],
               old_actor=cred[0],old_session=cred[1],old_ticket=cred[2],
               kind="stopped",verified=True,verified_by="agent-1",
               old_running=False,old_can_write=False,fence_verified=False,
               evidence_ref="alias-stop-proof")
        p.update(kw);return p
    def transfer(self,proof=None,old=L2,new=L1,**kw):
        return self.b.transfer(*self.args("j1",**kw),old,new,proof or self.proof(cred=old),
            checkpoint="alias-checkpoint",now=NOW)
    def change(self,kind="change",**kw):
        j=self.b.snapshot()["jobs"]["j1"]
        e=dict(request_id=j["request_id"],version=j["version"],kind=kind,verified=True,
               evidence_ref="alias-owner-event",new_fingerprint="b"*64 if kind=="change" else None)
        e.update(kw)
        return self.b.invalidate(*self.args("j1"),L2,e)

    def test_D04_three_independent_origins(self):
        self.reg("j1",L1);self.reg("j2",L2);self.reg("j3",L3)
        for j,c,p,w in [("j1",L1,"a",W1),("j2",L2,"b",W2),("j3",L3,"c",W3)]:
            self.plan(j,c,[part(p,w[0],"repo/"+p,tag=j+p)])
            self.claim(j,p,w)
        s=self.b.snapshot()
        self.assertEqual([(s["jobs"][j]["coordinator"],s["jobs"][j]["reply_to_ref"])
            for j in ("j1","j2","j3")],[("agent-1","alias-route-j1"),("agent-2","alias-route-j2"),("agent-3","alias-route-j3")])
        for j,p,w in [("j1","a",W1),("j2","b",W2),("j3","c",W3)]:
            self.assertEqual(self.authorize(j,p,w,["repo/"+p+"/x"]),["repo/"+p+"/x"])
    def test_D04_dynamic_fourth_actor(self):
        self.reg("j4",L4)
        self.assertEqual(self.b.snapshot()["jobs"]["j4"]["coordinator"],"agent-4")
    def test_D04_unknown_actor_rejected(self):
        bad=("agent-5","s","t")
        self.fail_unchanged(lambda:self.reg("j5",bad))
    def test_D04_cross_job_coordinator_denied(self):
        self.reg("j1",L2);self.reg("j2",L1)
        self.fail_unchanged(lambda:self.plan("j1",L1))
    def test_D04_cross_job_part_denied(self):
        self.reg("j1",L2);self.reg("j2",L1)
        self.plan("j1",L2,[part("a",tag="w1")])
        self.plan("j2",L1,[part("b","agent-1","repo/b",tag="w2")])
        self.claim("j1","a",W2)
        self.fail_unchanged(lambda:self.authorize("j2","b",W2,["repo/b/x"]))
    def test_D04_route_alias_not_arbitrary_url(self):
        self.fail_unchanged(lambda:self.reg(route="https://example.invalid/private"))
    def test_D04_non_origin_cannot_register_first(self):
        self.fail_unchanged(lambda:self.b.register(request(actor="agent-1"),L2,1,now=NOW))
    def test_D05_replay_different_receiver_noop(self):
        self.reg();before=self.b.snapshot()
        returned=self.b.register(request(),L3,before["rev"],now=NOW)
        self.assertEqual(returned,before);self.assertEqual(self.b.snapshot(),before)
    def test_D05_conflicting_replay_origin_route(self):
        self.reg()
        self.fail_unchanged(lambda:self.b.register(request(route="alias-route-other"),L2,self.b.snapshot()["rev"],now=NOW))
        self.fail_unchanged(lambda:self.b.register(request(actor="agent-3"),L3,self.b.snapshot()["rev"],now=NOW))
    def test_D05_same_logical_id_different_job_rejected(self):
        self.reg()
        self.fail_unchanged(lambda:self.reg("j2",L3,request_id="request-j1"))
    def test_D05_independent_similar_request_separate_ids(self):
        self.reg("j1",L2,fingerprint="a"*64)
        self.reg("j2",L3,fingerprint="a"*64)
        self.assertEqual(len(self.b.snapshot()["jobs"]),2)
    def test_D04_part_key_boundary_is_unambiguous(self):
        self.reg("j-a",L2);self.reg("j",L1)
        self.plan("j-a",L2,[part("b","agent-2","repo/a",tag="go")])
        self.plan("j",L1,[part("a-b","agent-1","repo/b",tag="go")])
        s=self.b.snapshot()
        self.assertNotEqual(s["jobs"]["j-a"]["parts"]["b"]["task_id"],s["jobs"]["j"]["parts"]["a-b"]["task_id"])
        self.claim("j-a","b",W2);self.claim("j","a-b",W1)
    def test_D05_stale_board_rejected(self):
        self.start();self.fail_unchanged(lambda:self.claim(rev=1))
    def test_D05_stale_job_revision_rejected(self):
        self.start();self.fail_unchanged(lambda:self.claim(job_rev=1))
    def test_D05_missing_job_revision_rejected(self):
        self.start();self.fail_unchanged(lambda:self.claim(job_rev=None))
    def test_D05_duplicate_claim_rejected(self):
        self.start();self.claim()
        self.fail_unchanged(lambda:self.claim())
    def test_D05_actual_threads_one_cas_winner(self):
        self.start()
        a=self.args("j1");bar=threading.Barrier(3);out=[];lock=threading.Lock()
        def run(cred):
            bar.wait()
            try:self.b.claim_part(*a,"a",cred,now=NOW);result="won"
            except ERROR:result="held"
            with lock:out.append(result)
        threads=[threading.Thread(target=run,args=(c,)) for c in (W2,("agent-2","s-other","t-other"))]
        for t in threads:t.start()
        bar.wait()
        for t in threads:t.join(3);self.assertFalse(t.is_alive())
        self.assertCountEqual(out,["won","held"])
        self.assertEqual(self.b.snapshot()["rev"],a[4]+1)
    def test_D05_wrong_actor_and_ticket(self):
        self.start();self.fail_unchanged(lambda:self.claim(cred=W1))
        self.claim()
        self.fail_unchanged(lambda:self.authorize(cred=("agent-2","part-session-2","wrong-ticket")))
    def test_D05_scope_overlap_cross_jobs(self):
        self.start();self.claim()
        self.reg("j2",L1);self.plan("j2",L1,[part("b","agent-1","repo/a/child",tag="different")])
        self.fail_unchanged(lambda:self.claim("j2","b",W1))
    def test_D05_duplicate_intent_core_gate_within_job(self):
        self.start([part("a",tag="same"),part("b","agent-1","repo/b",tag="same")])
        self.fail_unchanged(lambda:self.claim())
    def test_D04_exact_same_goal_independent_origins_disjoint(self):
        self.reg("j1",L2,fingerprint="a"*64)
        self.reg("j2",L1,fingerprint="a"*64)
        self.plan("j1",L2,[part("a",tag="same-user-goal")])
        self.plan("j2",L1,[part("b","agent-1","repo/b",tag="same-user-goal")])
        self.claim("j1","a",W2);self.claim("j2","b",W1)
        j=self.b.snapshot()["jobs"]
        self.assertEqual(j["j1"]["parts"]["a"]["original_goal"],j["j2"]["parts"]["b"]["original_goal"])
        self.assertNotEqual(j["j1"]["reply_to_ref"],j["j2"]["reply_to_ref"])
        self.assertNotEqual(j["j1"]["origin_agent"],j["j2"]["origin_agent"])
    def test_D05_same_goal_across_jobs_overlapping_write_still_held(self):
        self.reg("j1",L2);self.reg("j2",L1)
        self.plan("j1",L2,[part("a",tag="same")])
        self.plan("j2",L1,[part("b","agent-1","repo/a/child",tag="same")])
        self.claim("j1","a",W2)
        self.fail_unchanged(lambda:self.claim("j2","b",W1))
    def test_D04_root_qualification_uses_exact_not_normalized_job_id(self):
        self.reg("j-a",L2);self.reg("j--a",L1)
        # Baseline role reservations also have normalized intent/goal, so
        # distinct identifiers with identical normalized spelling should remain
        # separable under exact root hash qualification.
        self.plan("j-a",L2,[part("a",tag="same")])
        self.plan("j--a",L1,[part("b","agent-1","repo/b",tag="same")])
        self.claim("j-a","a",W2);self.claim("j--a","b",W1)
    def test_D05_ticket_unique_across_jobs(self):
        self.start();self.claim()
        self.reg("j2",L1);self.plan("j2",L1,[part("b","agent-1","repo/b",tag="j2b")])
        self.fail_unchanged(lambda:self.claim("j2","b",("agent-1","other",W2[2])))
    def test_D08_old_stopped_handoff_preserves_origin_route(self):
        self.reg()
        before=self.b.snapshot();after=self.transfer()
        old=before["jobs"]["j1"];j=after["jobs"]["j1"]
        self.assertEqual((j["origin_agent"],j["reply_to_ref"],j["request_id"]),(old["origin_agent"],old["reply_to_ref"],old["request_id"]))
        self.assertEqual((j["coordinator"],j["epoch"],j["version"]),("agent-1",2,1))
        self.assertIn(L2[2],after["task_board"]["items"][j["role_task_id"]]["retired_tickets"])
        self.fail_unchanged(lambda:self.plan("j1",L2))
        self.plan("j1",L1)
    def test_D08_retired_role_ticket_rejected_even_for_new_actor(self):
        self.reg();self.transfer()
        bad=("agent-1",L2[1],L2[2])
        self.fail_unchanged(lambda:self.plan("j1",bad))
    def test_D08_verified_fence_while_old_running(self):
        self.reg();p=self.proof(kind="fenced",old_running=True,fence_verified=True)
        self.assertEqual(self.transfer(p)["jobs"]["j1"]["epoch"],2)
    def test_D08_silence_not_stop(self):
        self.reg();self.fail_unchanged(lambda:self.transfer(self.proof(kind="silent")))
    def test_D08_no_verified_fence(self):
        self.reg();self.fail_unchanged(lambda:self.transfer(self.proof(kind="fenced",old_running=True)))
    def test_D08_unverified_or_self_attestation(self):
        self.reg()
        self.fail_unchanged(lambda:self.transfer(self.proof(verified=False)))
        self.fail_unchanged(lambda:self.transfer(self.proof(verified_by="agent-2")))
    def test_D08_contradictory_observation(self):
        self.reg()
        self.fail_unchanged(lambda:self.transfer(self.proof(old_can_write=True)))
        self.fail_unchanged(lambda:self.transfer(self.proof(old_running=True)))
    def test_D08_stale_or_wrong_proof_binding(self):
        self.reg()
        for kw in ({"epoch":2},{"version":2},{"job_revision":99},{"old_ticket":"bogus"},{"old_actor":"agent-3"},{"job_id":"j2"},{"old_session":"wrong"},{"epoch":True}):
            with self.subTest(kw=kw):
                self.fail_unchanged(lambda:self.transfer(self.proof(**kw)))
    def test_D08_unknown_new_actor_rejected(self):
        self.reg();self.fail_unchanged(lambda:self.transfer(new=("agent-5","s","t")))
    def test_D08_old_part_claim_epoch_holds_and_unclaimed_part_continues(self):
        self.start([part("a"),part("b","agent-3","repo/b")]);self.claim()
        self.transfer()
        self.fail_unchanged(lambda:self.authorize(epoch=1))
        self.fail_unchanged(lambda:self.authorize())
        self.fail_unchanged(lambda:self.accept())
        self.claim("j1","b",W3)
        self.assertEqual(self.authorize("j1","b",W3,["repo/b/x"]),["repo/b/x"])
    def test_D08_exact_replay_after_handoff_noop(self):
        self.reg();self.transfer();before=self.b.snapshot()
        self.assertEqual(self.b.register(request(),L3,before["rev"],now=NOW),before)
    def test_D08_fixed_global_guard_not_broadened(self):
        self.reg()
        s=self.b.snapshot();j=s["jobs"]["j1"]
        with self.assertRaises(work_gate.WorkGateError):
            work_gate.coordinator_guard(s["task_board"],j["role_task_id"],*L2,s["task_board"]["rev"])
    def test_D10_cycle_rejected_by_core_without_partial_plan(self):
        self.reg();self.fail_unchanged(lambda:self.plan(parts=[part("a",needs=["b"]),part("b","agent-3","repo/b",needs=["a"])]))
        self.assertEqual(self.b.snapshot()["jobs"]["j1"]["parts"],{})
    def test_D10_unknown_dependency_rejected(self):
        self.reg();self.fail_unchanged(lambda:self.plan(parts=[part("a",needs=["missing"])]))
    def test_D10_wait_and_independent_candidate(self):
        self.start([part("a"),part("b","agent-1","repo/b",needs=["a"]),part("c","agent-3","repo/c")])
        self.assertEqual(self.b.ready_parts("j1",1,1,L2),["a","c"])
        self.fail_unchanged(lambda:self.claim("j1","b",W1))
        self.claim("j1","c",W3);self.claim();self.accept()
        self.review()
        self.assertEqual(self.b.ready_parts("j1",1,1,L2),["b"])
        self.claim("j1","b",W1)
    def test_D10_reserved_role_scope_rejected(self):
        self.reg();self.fail_unchanged(lambda:self.plan(parts=[part(scope="coordination/jobs/j1")]))
    def test_D10_duplicate_part_plan_rejected(self):
        self.reg();self.fail_unchanged(lambda:self.plan(parts=[part(),part("a","agent-1","repo/b")]))
    def test_D11_version_change_holds_old_claim_and_new_work(self):
        self.start();self.claim();after=self.change()
        self.assertEqual((after["jobs"]["j1"]["version"],after["jobs"]["j1"]["state"]),(2,"needs_replan"))
        self.assertEqual(after["task_board"]["items"][after["jobs"]["j1"]["parts"]["a"]["task_id"]]["state"],"doing")
        self.fail_unchanged(lambda:self.accept(version=1))
        self.fail_unchanged(lambda:self.accept())
        self.fail_unchanged(lambda:self.plan())
    def test_D11_cancel_stops_new_work_and_stale_review(self):
        self.start();self.claim();self.accept();after=self.change("cancel")
        self.assertEqual(after["jobs"]["j1"]["state"],"cancelled")
        self.fail_unchanged(lambda:self.review(version=1))
        self.fail_unchanged(lambda:self.review())
        self.fail_unchanged(lambda:self.claim())
        self.fail_unchanged(lambda:self.b.complete_work(*self.args("j1"),L2))
    def test_D11_old_scope_not_released_on_change(self):
        self.start();self.claim();self.change()
        self.reg("j2",L1);self.plan("j2",L1,[part("b","agent-1","repo/a/sub",tag="other")])
        self.fail_unchanged(lambda:self.claim("j2","b",W1))
    def test_D11_unverified_or_duplicated_change(self):
        self.start()
        for kw in ({"verified":False},{"version":99},{"request_id":"other"},{"new_fingerprint":"a"*64}):
            with self.subTest(kw=kw):self.fail_unchanged(lambda:self.change(**kw))
    def test_D11_work_completion_separate_from_delivery(self):
        self.start()
        self.fail_unchanged(lambda:self.b.complete_work(*self.args("j1"),L2))
        self.claim();self.accept();self.review()
        j=self.b.complete_work(*self.args("j1"),L2)["jobs"]["j1"]
        self.assertEqual(j["state"],"work_complete")
        self.assertNotIn("delivered",j);self.assertNotIn("final_delivery",j)
        self.assertEqual(j["reply_to_ref"],"alias-route-j1")
    def test_D11_reviewer_same_actor_or_unknown_fails(self):
        self.start();self.claim();self.accept()
        self.fail_unchanged(lambda:self.review(reviewer="agent-2"))
        self.fail_unchanged(lambda:self.review(reviewer="unknown"))
    def test_D11_result_scope_and_exact_ticket_gate(self):
        self.start();self.claim()
        self.fail_unchanged(lambda:self.accept(targets=["repo/b/x"]))
        self.fail_unchanged(lambda:self.accept(cred=("agent-2","wrong","part-ticket-2")))
    def test_snapshot_not_mutable_store(self):
        self.start();before=self.b.snapshot();s=self.b.snapshot()
        s["jobs"]["j1"]["reply_to_ref"]="alias-changed"
        s["task_board"]["items"].clear()
        self.assertEqual(self.b.snapshot(),before)
    def test_seeded_60_negative_epoch_version_actor_ticket_controls(self):
        self.start();self.claim();rng=random.Random(20261226)
        for i in range(60):
            kind=rng.choice(("epoch","version","actor","ticket"))
            before=self.b.snapshot()
            if kind=="epoch": fn=lambda:self.authorize(epoch=rng.randint(2,999))
            elif kind=="version": fn=lambda:self.authorize(version=rng.randint(2,999))
            elif kind=="actor": fn=lambda:self.authorize(cred=("agent-1","part-session-2","part-ticket-2"))
            else: fn=lambda:self.authorize(cred=("agent-2","part-session-2","t-"+str(i)))
            self.fail_unchanged(fn)
            self.assertEqual(self.b.snapshot(),before)

if __name__=="__main__":unittest.main()
