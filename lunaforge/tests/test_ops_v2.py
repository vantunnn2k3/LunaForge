"""Synthetic tests of A27–29 planner/composition; no live provider/tool writes."""
import copy
import unittest

import tasks
from ops_v2 import schedule as raw_schedule,write_gate,route_worker,compare_experiment,contract_digest,quality_binding,OpsError,research_surplus

P="fixture"
NOW="2026-12-26T00:10:00+07:00"
BEFORE="2026-12-26T00:00:00+07:00"
FUTURE="2026-12-26T01:00:00+07:00"
OLD="2026-12-24T00:00:00+07:00"
REF="a"*40
HASH="b"*64


def item(k,scope,needs=(),state="ready"):
    return {"intent":"intent "+k,"goal":"goal "+k,"writes":[scope],"needs":list(needs),"origin":"synthetic","state":state}


def board(*pairs):
    return {"rev":1,"items":dict(pairs or (
        ("a",item("a","repo/a")),("b",item("b","repo/b",("a",))),
        ("c",item("c","repo/c",("b",))),("d",item("d","repo/d")),
        ("e",item("e","repo/a/child")),
    ))}


def reqs(*pairs):
    return {"rev":1,"project_id":P,"requirements":dict(pairs)}


def requirement(state="Confirmed"):
    return {"status":state,"critical":True,"value":0,"source":"fixture explicit value",
            "resolution":"owner","question":"fixture question"}


def packet(k,target=None,**kw):
    p={"project_id":P,"task_id":k,"risk":"low","read_only":False,
       "requires_codex":False,"capability":"qa","acceptance_scope":"synthetic",
       "reads":["fixture reference"],"acceptance":["exact fixture assertions"],
       "next_validation":["run bounded fixture"],"requirement_ids":[],
       "targets":[target or "repo/"+k]}
    p.update(kw);return p


def schedule(b,r,packets,**kw):
    reviewed={p["task_id"]:contract_digest(p,P,b["items"][p["task_id"]]) for p in packets}
    return raw_schedule(b,r,packets,reviewed_contracts=reviewed,**kw)


def reg():
    return {"rev":2,"workspace":{"folder_id":"workspace-fixture","projects_folder_id":"projects-fixture",
            "parent_id":"mydrive-fixture","visibility":"owner-only"},
            "projects":{P:{"status":"active","root_folder_id":"project-fixture","root_parent_id":"projects-fixture",
            "folders":{"builds":"builds-fixture"},"visibility":"owner-only"}},
            "shared":{"visibility":"owner-only","handoff_root_folder_id":"handoff-fixture"}}


def quality(**kw):
    q={"checks":[{"criterion":"exact fixture assertions","status":"PASS","scope":"synthetic","evidence":"fixture output"}],
       "source_verified":True,"regression_reviewed":True,"rollback_ready":True,"reviewer":"independent"}
    q.update(kw);return q


def worker(id,mode,**kw):
    w={"id":id,"mode":mode,"enabled":True,"scope_verified":True,"scopes":[P],
       "capabilities":["qa"],"max_parallel":1,"active_count":0,"priority":1,
       "observed_at":BEFORE,"ready_until":FUTURE,"data_authorized":True,
       "zero_incremental_cost":True,"allowance_verified":True,"circuit":"closed","quota_remaining":100,"quota_source":"fixture observed meter","quota_unit":"tokens","quota_observed_at":BEFORE,
       "weekly_remaining_percent":44,"weekly_observed_at":BEFORE,"weekly_reset_at":FUTURE}
    w.update(kw);return w


def measurement(v,unit):
    return {"value":v,"unit":unit,"kind":"measured","source":"synthetic instrument receipt"}


def experiment(lat=10,tokens=100,**kw):
    p={"criterion_id":"fixture-test","environment_id":"fixture-env","input_version":"fixture-v1",
       "model_version":"fixture-model","evidence_scope":"synthetic","quality_pass":True,"safety_pass":True,
       "mandatory_pass":True,"metrics":{"latency":measurement(lat,"ms"),"tokens":measurement(tokens,"count")},
       "rollback_ready":True,"change_authorized":True,"pilot_verified":False}
    p.update(kw);return p


class ScheduleTests(unittest.TestCase):
    def test_critical_path_and_conflict_and_independent(self):
        b=board();r=reqs();before=copy.deepcopy((b,r))
        out=schedule(b,r,[packet("a"),packet("b"),packet("c"),packet("d"),packet("e","repo/a/child")],project_id=P,max_workers=2)
        self.assertEqual([x["task_id"] for x in out["selected"]],["a","d"])
        self.assertEqual(out["selected"][0]["critical_path_tasks"],3)
        self.assertEqual(out["held"]["b"],"dependency")
        self.assertEqual(out["held"]["c"],"dependency")
        self.assertEqual(out["held"]["e"],"proposed_scope_conflict")
        self.assertEqual((b,r),before)
    def test_existing_claim_never_reclaimed(self):
        b=tasks.claim(board(),"a","owner","session","ticket",1,now=NOW)
        x=schedule(b,reqs(),[packet("a"),packet("d"),packet("e","repo/a/child")],project_id=P,max_workers=2)
        self.assertEqual(x["held"]["a"],"state_doing")
        self.assertEqual(x["held"]["e"],"duplicate_or_scope_conflict")
        self.assertEqual([s["task_id"] for s in x["selected"]],["d"])
    def test_requirements_local_holds_and_high_risk_review(self):
        b=board();r=reqs(("req",requirement("Open")))
        x=schedule(b,r,[packet("a",requirement_ids=["req"]),packet("d",risk="high")],project_id=P,max_workers=2)
        self.assertEqual(x["held"]["a"],"requirement")
        self.assertEqual(x["selected"][0]["path"],"review")
        self.assertEqual(x["owner_questions"][0]["id"],"req")
    def test_read_only_without_write_reservation(self):
        b=board(); x=schedule(b,reqs(),[packet("a",read_only=True,targets=[]),packet("e","repo/a/child")],
            project_id=P,max_workers=2)
        self.assertEqual(len(x["selected"]),2)
        self.assertFalse(x["selected"][0]["requires_claim"])
    def test_outside_write_scope_and_bad_packet_rejected(self):
        for p in (packet("a","repo/b"),packet("a",project_id="other"),packet("a",acceptance=[])):
            with self.assertRaises(ValueError):schedule(board(),reqs(),[p],project_id=P,max_workers=2)
    def test_capacity(self):
        x=schedule(board(),reqs(),[packet("a"),packet("d")],project_id=P,max_workers=1)
        self.assertEqual(len(x["selected"]),1);self.assertEqual(x["held"]["d"],"capacity")
    def test_unknown_packet_fields_and_unreviewed_proposal(self):
        b=board();p=packet("a");digest=contract_digest(p,P,b["items"]["a"])
        for changed in (dict(p,extra={"password":"synthetic"}),dict(p,risk="high"),dict(p,requirement_ids=["req"])):
            with self.assertRaises(ValueError):
                raw_schedule(b,reqs(),[changed],project_id=P,max_workers=1,reviewed_contracts={"a":digest})
        with self.assertRaises(ValueError):
            raw_schedule(b,reqs(),[p],project_id=P,max_workers=1,reviewed_contracts={})
    def test_packet_unknown_req_stops(self):
        with self.assertRaises(ValueError):schedule(board(),reqs(),[packet("a",requirement_ids=["missing"])],project_id=P,max_workers=1)


class WriteGateTests(unittest.TestCase):
    def setUp(self):
        self.b=tasks.claim(board(),"a","owner","session","ticket",1,now=NOW)
        self.args=dict(project_id=P,scope_verified=True,write_authorized=True,expected_source=REF,observed_source=REF,
                   owner="owner",session="session",ticket="ticket",expected_rev=2,quality=quality(),expected_artifact_sha256=HASH)
    def gate(self,p=None,**kw):
        p=p or packet("a")
        try: digest=contract_digest(p,P,self.b["items"]["a"])
        except ValueError: digest="invalid"
        q=copy.deepcopy(kw.pop("quality",self.args["quality"]))
        try:q["binding"]=quality_binding(p,P,self.b["items"]["a"],reqs(),REF,HASH)
        except ValueError:pass
        return write_gate(self.b,reg(),reqs(),p,**(dict(self.args,reviewed_contract=digest,quality=q)|kw))
    def test_scoped_final_gate_plan_not_write(self):
        before=copy.deepcopy(self.b)
        self.assertEqual(self.gate()["decision"],"PLAN_ONLY")
        self.assertEqual(self.b,before)
    def test_unknown_permission_stale_ticket_ref_and_scope_hold(self):
        for kw in ({"write_authorized":False},{"scope_verified":None},{"ticket":"old"},{"expected_rev":1},{"observed_source":"c"*40}):
            self.assertEqual(self.gate(**kw)["decision"],"HOLD")
        self.assertEqual(self.gate(packet("a",project_id="wrong"))["decision"],"HOLD")
        self.assertEqual(self.gate(packet("a","repo/b"))["decision"],"HOLD")
    def test_high_risk_independent_review_and_evidence_scope(self):
        p=packet("a",risk="high")
        self.assertEqual(self.gate(p)["decision"],"PLAN_ONLY")
        for q in (quality(reviewer="OWNER"),quality(reviewer=" owner "),quality(rollback_ready=False),quality(regression_reviewed=False),quality(checks=[])):
            self.assertEqual(self.gate(p,quality=q)["decision"],"HOLD")
        self.assertEqual(self.gate(packet("a",acceptance_scope="runtime"))["decision"],"HOLD")
    def test_same_claim_cannot_remove_reviewed_risk_or_requirements(self):
        original=packet("a",risk="high",requirement_ids=["req"])
        digest=contract_digest(original,P,self.b["items"]["a"])
        r=reqs(("req",requirement()))
        q=quality(binding=quality_binding(original,P,self.b["items"]["a"],r,REF,HASH))
        args=dict(self.args,reviewed_contract=digest,quality=q)
        self.assertEqual(write_gate(self.b,reg(),r,original,**args)["decision"],"PLAN_ONLY")
        for changed in (dict(original,risk="low"),dict(original,requirement_ids=[]),
                        dict(original,acceptance=["different"]),dict(original,extra={"password":"synthetic"})):
            self.assertEqual(write_gate(self.b,reg(),r,changed,**args)["decision"],"HOLD")
    def test_wrong_duplicate_or_missing_evidence(self):
        check=quality()["checks"][0]
        for q in (quality(checks=[check,check]),quality(checks=[dict(check,status="FAIL")]),quality(checks=[dict(check,evidence="")])):
            self.assertEqual(self.gate(quality=q)["decision"],"HOLD")
    def test_stale_requirement_evidence_and_artifact_hold(self):
        import work_gate
        p=packet("a",requirement_ids=["req"])
        r=reqs(("req",requirement()),("unrelated",requirement()))
        item=self.b["items"]["a"]
        q=quality(binding=quality_binding(p,P,item,r,REF,HASH))
        args=dict(self.args,reviewed_contract=contract_digest(p,P,item),quality=q)
        self.assertEqual(write_gate(self.b,reg(),r,p,**args)["decision"],"PLAN_ONLY")
        # unrelated change does not invalidate scoped receipt
        other=work_gate.change_requirement(r,"unrelated",99,1,reason="test",source="owner",now=NOW)
        self.assertEqual(write_gate(self.b,reg(),other,p,**args)["decision"],"PLAN_ONLY")
        r2=work_gate.change_requirement(r,"req",2,1,reason="test",source="owner",now=NOW)
        r3=work_gate.confirm_requirement(r2,"req",2,"owner",2,now=NOW)
        self.assertEqual(write_gate(self.b,reg(),r3,p,**args)["decision"],"HOLD")
        self.assertEqual(write_gate(self.b,reg(),r,p,**dict(args,expected_artifact_sha256="c"*64))["decision"],"HOLD")
        self.assertEqual(write_gate(self.b,reg(),r,p,**dict(args,quality=quality()))["decision"],"HOLD")
        self.assertEqual(write_gate(self.b,reg(),r,p,**dict(args,expected_source="c"*40,observed_source="c"*40))["decision"],"HOLD")
        fresh=dict(args,quality=quality(binding=quality_binding(p,P,item,r3,REF,HASH)))
        self.assertEqual(write_gate(self.b,reg(),r3,p,**fresh)["decision"],"PLAN_ONLY")
    def test_drive_composes_existing_guard(self):
        b=tasks.claim(board(("a",item("a","drive/fixture/builds"))),"a","owner","session","ticket",1,now=NOW)
        p=packet("a","drive/fixture/builds")
        self.args["reviewed_contract"]=contract_digest(p,P,b["items"]["a"])
        self.args["quality"]=quality(binding=quality_binding(p,P,b["items"]["a"],reqs(),REF,HASH))
        def f(fid,parent):
            return {"id":fid,"mime_type":"application/vnd.google-apps.folder","parent_ids":[parent],"shared":False,"trashed":False,"permissions":[{"type":"user","role":"owner"}]}
        d={"category":"builds","filename":"synthetic.txt","sha256":HASH,"size":7,"expected_mime_type":"text/plain",
           "folder_meta":f("builds-fixture","project-fixture"),"root_meta":f("project-fixture","projects-fixture"),
           "projects_meta":f("projects-fixture","workspace-fixture"),"workspace_meta":f("workspace-fixture","mydrive-fixture"),
           "matches":[],"complete":True}
        self.assertEqual(write_gate(b,reg(),reqs(),p,**self.args)["reason"],"drive_metadata_required")
        out=write_gate(b,reg(),reqs(),p,drive=d,**self.args)
        self.assertEqual(out["storage"]["action"],"create")
        self.assertEqual(write_gate(b,reg(),reqs(),p,drive=dict(d,sha256="c"*64),**self.args)["decision"],"HOLD")
        self.assertEqual(write_gate(b,reg(),reqs(),p,drive=dict(d,outcome_unknown=True),**self.args)["decision"],"HOLD")
        self.assertEqual(write_gate(b,reg(),reqs(),p,drive=dict(d,folder_meta=f("builds-fixture","wrong")),**self.args)["decision"],"HOLD")
        self.assertEqual(write_gate(b,reg(),reqs(),p,drive=dict(d,project_id="other"),**self.args)["decision"],"HOLD")


class RoutingTests(unittest.TestCase):
    def route(self,ws,p=None):return route_worker(p or packet("a"),ws,project_id=P,now=NOW)
    def test_direct_preference_free_fallback(self):
        x=self.route([worker("free","free"),worker("luna-local","direct")])
        self.assertEqual(x["worker_id"],"luna-local")
        self.assertEqual(self.route([worker("luna-local","direct",active_count=1),worker("free","free")])["worker_id"],"free")
    def test_unknown_paid_permission_quota_stale_hold(self):
        for mode,kw in (("paid",{}),("free",{"data_authorized":False}),("free",{"zero_incremental_cost":None}),
                        ("free",{"allowance_verified":False}),("free",{"quota_remaining":None}),("free",{"quota_source":None}),("free",{"quota_observed_at":OLD}),("free",{"quota_reset_at":BEFORE}),
                        ("free",{"scope_verified":False}),("free",{"circuit":"open"}),("free",{"observed_at":OLD})):
            with self.subTest(mode=mode,kw=kw):
                self.assertEqual(self.route([worker("w",mode,**kw)])["decision"],"HOLD")
    def test_codex_not_default_required_directly_if_verified(self):
        self.assertEqual(self.route([worker("codex","codex")])["decision"],"HOLD")
        p=packet("a",risk="high",requires_codex=True)
        self.assertEqual(self.route([worker("free","free"),worker("codex","codex")],p)["worker_id"],"codex")
        for remaining in (15,1,0.5):
            self.assertEqual(self.route([worker("codex","codex",weekly_remaining_percent=remaining)],p)["decision"],"PROPOSE")
        for kw in ({"weekly_remaining_percent":0},{"weekly_remaining_percent":None},{"weekly_observed_at":OLD},{"weekly_reset_at":BEFORE}):
            self.assertEqual(self.route([worker("codex","codex",**kw)],p)["decision"],"HOLD")
    def test_direct_identity_permission_and_cost(self):
        for id,kw in (("imposter",{}),("luna-local",{"data_authorized":False}),
                     ("luna-local",{"zero_incremental_cost":False}),
                     ("luna-local",{"allowance_verified":False}),("luna-local",{"circuit":"open"})):
            self.assertEqual(self.route([worker(id,"direct",**kw)])["decision"],"HOLD")
    def test_quota_units_ranges_and_integral_counts(self):
        for unit,val in (("percent",101),("requests",1.5),("tokens",2.5),("requests",True),("credits",-1)):
            self.assertEqual(self.route([worker("w","free",quota_unit=unit,quota_remaining=val)])["decision"],"HOLD")
        self.assertEqual(self.route([worker("w","free",quota_unit="percent",quota_remaining=.5)])["decision"],"PROPOSE")
    def test_duplicate_provider_invalid(self):
        with self.assertRaises(OpsError):self.route([worker("x","free"),worker("x","free")])
    def test_measured_ranking_same_priority(self):
        a=worker("a","free",metrics_measured=True,metrics_source="fixture",metrics_capability="qa",metrics_count=4,first_pass_rate=.9,latency_ms=100)
        b=worker("b","free",metrics_measured=True,metrics_source="fixture",metrics_capability="qa",metrics_count=4,first_pass_rate=.8,latency_ms=5)
        self.assertEqual(self.route([b,a])["worker_id"],"a")


class ExperimentTests(unittest.TestCase):
    def evaluate(self,b,c):
        directions={"latency":"lower","tokens":"lower"}
        return compare_experiment(b,c,directions=directions,objective="latency",
             reviewed_contract={"directions":directions,"objective":"latency","units":{"latency":"ms","tokens":"count"}})
    def test_pilot_required_then_adopt_review_never_apply(self):
        b=experiment();c=experiment(8,90);before=copy.deepcopy((b,c))
        self.assertEqual(self.evaluate(b,c)["decision"],"PILOT_REVIEW")
        self.assertEqual((b,c),before)
        result=self.evaluate(b,dict(c,pilot_verified=True))
        self.assertEqual(result["decision"],"ADOPT_REVIEW");self.assertIs(result["adopt"],False)
    def test_regression_unknown_scope_or_metrics_keep(self):
        b=experiment()
        cases=[experiment(8,101),experiment(8,90,quality_pass=False),experiment(8,90,environment_id="different"),
               experiment(8,90,input_version="different"),experiment(8,90,model_version="different"),
               experiment(8,90,evidence_scope="runtime"),experiment(8,90,rollback_ready=False),
               experiment(8,90,change_authorized=False),experiment(10,90)]
        for c in cases:
            self.assertEqual(self.evaluate(b,c)["decision"],"KEEP_BASELINE")
    def test_missing_guessed_metric_no_gain_claim(self):
        b=experiment();c=experiment(8,90);c["metrics"]["tokens"]["kind"]="estimated"
        self.assertEqual(self.evaluate(b,c)["reason"],"metric_unknown_or_unmeasured")
        c=experiment(8,90);c["metrics"].pop("tokens")
        self.assertEqual(self.evaluate(b,c)["reason"],"metric_unknown_or_unmeasured")
    def test_reviewed_metrics_cannot_be_omitted_or_changed(self):
        c=experiment(8,101);b=experiment()
        reviewed={"directions":{"latency":"lower","tokens":"lower"},"objective":"latency","units":{"latency":"ms","tokens":"count"}}
        for direction in ({"latency":"lower"},{"latency":"lower","tokens":"higher"}):
            self.assertEqual(compare_experiment(b,c,directions=direction,objective="latency",reviewed_contract=reviewed)["decision"],"KEEP_BASELINE")
    def test_invalid_metric_values_and_units(self):
        for lat,tokens in ((-1,90),(8,-1),(8,1.5)):
            self.assertEqual(self.evaluate(experiment(),experiment(lat,tokens))["decision"],"KEEP_BASELINE")
        c=experiment(8,90);b=experiment()
        c["metrics"]["latency"]["unit"]="nonsense";b["metrics"]["latency"]["unit"]="nonsense"
        self.assertEqual(self.evaluate(b,c)["decision"],"KEEP_BASELINE")
    def test_unit_mismatch(self):
        b=experiment();c=experiment(8,90);c["metrics"]["latency"]["unit"]="seconds"
        self.assertEqual(self.evaluate(b,c)["reason"],"unit_mismatch")



# V2.1 synthetic surplus policy regression
RECENT="2026-12-26T00:09:00+07:00"
RATE_RESET="2026-12-26T00:15:00+07:00"
RESEARCH_OLD="2026-12-26T00:00:00+07:00"


def research_fixture():
    b=board(("r1",item("r1","repo/r1")),("r2",item("r2","repo/r2")))
    ps=[packet("r1"),packet("r2")]
    reviewed={p["task_id"]:contract_digest(p,P,b["items"][p["task_id"]]) for p in ps}
    r={}
    for k,w in (("r1","x1"),("r2","x2")):
        r[k]={"contract_digest":reviewed[k],"baseline":"fixture baseline","value_source":"fixture estimate",
              "checkpoint":"fixture checkpoint","deliverable":"fixture report","value_kind":"estimated",
              "cost_kind":"estimated","data_authorized":True,"duplicate_checked":True,"deadline":FUTURE,
              "estimated_benefit_ms":2000 if k=="r1" else 3000,"estimated_effort_ms":1000,
              "estimated_quota":25,"estimated_rate_requests":2,"unit":"tokens","estimated_at":RECENT,"worker_id":w}
    pool={"scope_verified":True,"cost_verified_free":True,"sharing_verified":True,
          "source":"fixture meter","kind":"observed","unit":"tokens","observed_at":RECENT,
          "reset_at":FUTURE,"rate_reset_at":RATE_RESET,"remaining":100,"rate_requests_remaining":8,
          "quota_identity":"fixture-pool-window"}
    forecast={"kind":"estimated","source":"fixture queue","unit":"tokens","reset_at":FUTURE,
              "rate_reset_at":RATE_RESET,"coverage_verified":True,"inflight_coverage_verified":True,
              "estimated_at":RECENT,"primary":40,"uncertainty":10,"inflight_unreflected":10,
              "primary_rate_requests":3,"uncertainty_rate_requests":1,"inflight_rate_requests_unreflected":1}
    bindings={w:{"verified":True,"scope":P,"source":"fixture shared binding","observed_at":RECENT,
                 "pool_id":"shared"} for w in ("x1","x2")}
    args=dict(project_id=P,reviewed_contracts=reviewed,research=r,pools={"shared":pool},
              bindings=bindings,forecasts={"shared":forecast},workers=[worker("x1","free"),worker("x2","free")],
              active={},expected_rev=1,max_workers=2,now=NOW)
    return b,ps,args


class SurplusTests(unittest.TestCase):
    def run_plan(self,b,ps,args):
        return research_surplus(b,reqs(),ps,**args)
    def test_shared_pool_single_reservation_and_value_order(self):
        b,ps,a=research_fixture();original=copy.deepcopy((b,ps,a))
        out=self.run_plan(b,ps,a)
        self.assertEqual([x["task_id"] for x in out["selected"]],["r2"])
        self.assertEqual(out["held"]["r1"],"reserved_or_shared_pool_exhausted")
        p=out["pool_accounting"]["shared"]
        self.assertEqual((p["observed_remaining"],p["estimated_reserved"],p["estimated_initial_surplus"],
                          p["estimated_research_allocated"]),(100,60,40,25))
        self.assertEqual((p["observed_rate_requests_remaining"],p["estimated_rate_requests_reserved"],
                          p["estimated_research_rate_requests_allocated"]),(8,5,2))
        self.assertFalse(out["dispatch"]);self.assertTrue(out["selected"][0]["requires_claim"])
        self.assertEqual((b,ps,a),original)
    def test_adaptive_reserve_not_fixed_percentage(self):
        b,ps,a=research_fixture();a["forecasts"]["shared"]["primary"]=0;a["forecasts"]["shared"]["primary_rate_requests"]=0
        self.assertEqual(len(self.run_plan(b,ps,a)["selected"]),2)
        a["forecasts"]["shared"]["primary"]=90
        self.assertEqual(len(self.run_plan(b,ps,a)["selected"]),0)
    def test_primary_arrival_no_cancel_writer(self):
        b,ps,a=research_fixture()
        b=tasks.claim(b,"r1","owner","session","ticket",1,now=NOW)
        b["items"]["main"]=item("main","repo/main");b["rev"]+=1;a["expected_rev"]=b["rev"]
        a["active"]["r1"]={"state_observed":True,"owner":"owner","session":"session","ticket":"ticket",
                           "active_write":True,"evidence":"fixture current writer","observed_at":RECENT}
        out=self.run_plan(b,ps,a)
        self.assertEqual(out["primary_pending"],["main"])
        self.assertEqual(out["selected"],[])
        self.assertEqual(out["preemption"],[{"task_id":"r1","action":"WAIT_WRITER_THEN_CHECKPOINT","release":False,"cancel":False}])
        a["active"]["r1"]["active_write"]=False
        self.assertEqual(self.run_plan(b,ps,a)["preemption"][0]["action"],"CHECKPOINT_AT_SAFE_BOUNDARY")
        a["active"]["r1"]["ticket"]="stale"
        self.assertEqual(self.run_plan(b,ps,a)["preemption"][0]["action"],"HOLD_RECONCILE")
    def test_unknown_active_no_reclaim_or_dispatch(self):
        b,ps,a=research_fixture();b=tasks.claim(b,"r1","owner","session","ticket",1,now=NOW);a["expected_rev"]=2
        out=self.run_plan(b,ps,a)
        self.assertEqual(out["selected"],[]);self.assertEqual(out["held"]["r2"],"active_research_unverified")
    def test_stale_unknown_or_paid_shared_pool(self):
        for change in ({"observed_at":RESEARCH_OLD},{"cost_verified_free":False},{"sharing_verified":None},
                       {"reset_at":NOW},{"rate_reset_at":NOW},{"remaining":1.5},{"kind":"estimated"}):
            b,ps,a=research_fixture();a["pools"]["shared"].update(change)
            out=self.run_plan(b,ps,a)
            self.assertEqual(out["selected"],[],change)
            self.assertEqual(out["pool_accounting"]["shared"]["status"],"HOLD_UNVERIFIED_POOL")
    def test_forecast_unknown_wrong_window_or_inflight(self):
        for change in ({"estimated_at":RESEARCH_OLD},{"coverage_verified":False},{"inflight_coverage_verified":False},
                       {"primary":None},{"unit":"requests"},{"reset_at":RATE_RESET},{"rate_reset_at":FUTURE}):
            b,ps,a=research_fixture();a["forecasts"]["shared"].update(change)
            self.assertEqual(self.run_plan(b,ps,a)["selected"],[],change)
    def test_duplicate_pool_identity_alias_fails_closed(self):
        b,ps,a=research_fixture();a["pools"]["alias"]=dict(a["pools"]["shared"]);a["forecasts"]["alias"]=dict(a["forecasts"]["shared"])
        a["bindings"]["x2"]["pool_id"]="alias"
        out=self.run_plan(b,ps,a)
        self.assertEqual(out["selected"],[])
        self.assertEqual(out["pool_accounting"]["alias"]["status"],"HOLD_UNVERIFIED_POOL")
    def test_stale_binding_and_cross_project_and_cost(self):
        for change in ({"verified":False},{"scope":"other"},{"observed_at":RESEARCH_OLD},{"pool_id":"unknown"}):
            b,ps,a=research_fixture();a["bindings"]["x1"].update(change);a["bindings"]["x2"].update(change)
            self.assertEqual(self.run_plan(b,ps,a)["selected"],[],change)
        b,ps,a=research_fixture()
        for w in a["workers"]:w["zero_incremental_cost"]=False
        self.assertEqual(self.run_plan(b,ps,a)["selected"],[])
    def test_not_burn_or_weakly_justified_research(self):
        for change in ({"estimated_benefit_ms":1},{"estimated_quota":0},{"duplicate_checked":False},
                       {"checkpoint":""},{"deadline":NOW},{"value_kind":"measured"},{"estimated_at":RESEARCH_OLD},
                       {"estimated_effort_ms":10**15}):
            b,ps,a=research_fixture()
            for r in a["research"].values():r.update(change)
            self.assertEqual(self.run_plan(b,ps,a)["selected"],[],change)
    def test_rate_window_separate_and_worker_quota(self):
        b,ps,a=research_fixture();a["pools"]["shared"]["rate_requests_remaining"]=6
        self.assertEqual(self.run_plan(b,ps,a)["selected"],[])
        b,ps,a=research_fixture()
        for w in a["workers"]:w["quota_remaining"]=20
        self.assertEqual(self.run_plan(b,ps,a)["selected"],[])
    def test_duration_cannot_cross_rate_reset(self):
        b,ps,a=research_fixture()
        for r in a["research"].values():
            r.update(estimated_effort_ms=360000,estimated_benefit_ms=720000)
        self.assertEqual(self.run_plan(b,ps,a)["selected"],[])
        for r in a["research"].values():
            r.update(estimated_effort_ms=299000,estimated_benefit_ms=720000)
        self.assertEqual(len(self.run_plan(b,ps,a)["selected"]),1)
    def test_stale_board_and_duplicate_or_unreviewed_packet(self):
        b,ps,a=research_fixture();a["expected_rev"]=2
        with self.assertRaises(OpsError):self.run_plan(b,ps,a)
        a["expected_rev"]=1
        with self.assertRaises(OpsError):self.run_plan(b,[ps[0],ps[0]],a)
        with self.assertRaises(OpsError):self.run_plan(b,[dict(ps[0],risk="high"),ps[1]],a)
    def test_dependency_and_board_scope_reuse(self):
        b,ps,a=research_fixture()
        b["items"]["r2"]["writes"]=["repo/r1/sub"];ps[1]["targets"]=["repo/r1/sub"]
        a["reviewed_contracts"]["r2"]=contract_digest(ps[1],P,b["items"]["r2"]);a["research"]["r2"]["contract_digest"]=a["reviewed_contracts"]["r2"]
        a["forecasts"]["shared"]["primary"]=0;a["forecasts"]["shared"]["primary_rate_requests"]=0
        out=self.run_plan(b,ps,a)
        self.assertEqual(len(out["selected"]),1)
        self.assertEqual(out["held"]["r1"],"proposed_scope_conflict")



if __name__=="__main__":unittest.main()
