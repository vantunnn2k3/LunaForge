"""Synthetic tests against pinned real ops_v2 and weekly adapter."""
import copy, unittest
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import tasks, ops_v2 as ops
import weekly_planner as wp
from test_ops_v2 import board,item,reqs,packet,worker,requirement,P,NOW,BEFORE

AT=wp.stamp(NOW)
def iso(hours=0):return (AT+timedelta(hours=hours)).isoformat()
def fixture():
    b=board(("work",item("work","repo/work")))
    pk=packet("work",requires_codex=True,risk="high")
    ws=[];pools={};bindings={};est={}
    for wid,W,I,D,E,h,short in (("agent-1",40,4,20,3,48,8),("agent-2",32,2,10,2,8,15),
                                ("agent-3",80,5,70,2,96,90)):
        pid="pool-"+wid; acct="account-"+wid;reset=iso(h)
        p={"identity":pid,"account":acct,"version":1,"unit":"percent","verified":True,"sharing_verified":True,
           "forecast_verified":True,"inflight_disjoint_verified":True,"source":"synthetic observed weekly",
           "observed_at":BEFORE,"forecast_at":BEFORE,"weekly_reset_at":reset,"reset_verified":True,
           "W":W,"I":I,"demand":{"forecast":D},"E":E,"inflight_tasks":["existing"],"forecast_useful_extra":0,
           "active_hours":h/2,"weekly_only_verified":False,
           "short":{"5h":{"remaining":short,"inflight":0,"error":0,"verified":True,"unit":"percent",
                          "source":"synthetic short meter","observed_at":BEFORE,"reset_verified":True,"reset_at":iso(4)}}}
        w=worker(wid,"codex",quota_remaining=short,quota_unit="percent",quota_reset_at=iso(4),
                 weekly_remaining_percent=W,weekly_reset_at=reset,ready_until=iso(1),
                 metrics_measured=True,metrics_capability="qa",metrics_source="fixture",metrics_count=5,
                 first_pass_rate=.9,latency_ms=12.5)
        ws.append(w);pools[pid]=p
        bindings[wid]={"pool_id":pid,"identity":pid,"account":acct,"version":1,"verified":True,
                       "source":"fixture verified pool mapping","observed_at":BEFORE,"quota_window":"5h"}
        est[("work",wid)]={"verified":True,"kind":"estimated","unit":"percent","source":"fixture estimate history",
                           "pool_version":1,"pool_identity":pid,"estimated_at":BEFORE,"weekly":6,"seconds":60,"short":{"5h":10}}
    meta={"work":{"primary":False,"priority":20,"deadline":iso(3),"deadline_verified":True,"verified":True,
                  "useful":True,"value":10,"value_source":"fixture reviewed utility","checkpoint":"fixture safe boundary"}}
    return dict(board=b,requirements=reqs(),packets=[pk],providers=ws,project_id=P,now=NOW,
                reviewed_contracts={"work":ops.contract_digest(pk,P,b["items"]["work"])},expected_rev=1,
                metadata_by_task=meta,pools=pools,bindings=bindings,estimates=est,max_workers=1)

def change_short(f,n,amount,reset=None):
    wid="agent-"+str(n);p=f["pools"]["pool-"+wid];w=next(w for w in f["providers"] if w["id"]==wid)
    p["short"]["5h"]["remaining"]=w["quota_remaining"]=amount
    if reset is not None:p["short"]["5h"]["reset_at"]=w["quota_reset_at"]=reset

def change_weekly(f,n,W):
    wid="agent-"+str(n);f["pools"]["pool-"+wid]["W"]=W
    next(w for w in f["providers"] if w["id"]==wid)["weekly_remaining_percent"]=W

def pick(out,mode="weekly"):
    return [x["worker_id"] for x in out[mode]["selected"]]

def add_task(f,tid,primary=False,priority=1):
    f["board"]["items"][tid]=item(tid,"repo/"+tid)
    pk=packet(tid,requires_codex=True,risk="high")
    f["packets"].append(pk);f["reviewed_contracts"][tid]=ops.contract_digest(pk,P,f["board"]["items"][tid])
    f["metadata_by_task"][tid]=dict(f["metadata_by_task"]["work"],primary=primary,priority=priority)
    for w in f["providers"]:
        wid=w["id"];f["estimates"][(tid,wid)]=dict(f["estimates"][("work",wid)])
    return f

class WeeklyTests(unittest.TestCase):
    def test_Q08_example_and_no_choice_at_nine(self):
        f=fixture();before=copy.deepcopy(f);x=wp.plan(**f)
        self.assertEqual(pick(x),["agent-2"]);self.assertEqual(x["decision"],"PLAN_ONLY")
        self.assertFalse(x["dispatch"]);self.assertTrue(x["requires_live_recheck"]);self.assertEqual(f,before)
        self.assertEqual(x["baseline"]["pool_after"]["pool-agent-1"]["S"],"13")
        self.assertEqual(x["weekly"]["pool_after"]["pool-agent-2"]["S"],"12")
        self.assertEqual(x["weekly"]["pool_after"]["pool-agent-3"]["S"],"3")
        change_short(f,2,9);self.assertEqual(pick(wp.plan(**f)),[])
    def test_Q01_short_amount_and_reset_invariant(self):
        f=fixture();change_short(f,1,15)
        base=wp.plan(**f);self.assertEqual(pick(base,"baseline"),["agent-1"]);self.assertEqual(pick(base),["agent-2"])
        for amount,reset in ((95,iso(1)),(15,iso(2)),(100,iso(3)),(11,iso(4))):
            change_short(f,2,amount,reset);self.assertEqual(pick(wp.plan(**f)),["agent-2"])
    def test_short_boundary_only_eligibility(self):
        f=fixture();change_short(f,2,15,iso(0.005));self.assertNotIn("agent-2",pick(wp.plan(**f)))
        change_short(f,2,15,iso(1/60));self.assertIn("agent-2",pick(wp.plan(**f)))
    def test_Q02_short_vs_weekly(self):
        x=wp.plan(**fixture())
        self.assertEqual(x["held"]["work"]["agent-1"],"short_insufficient")
        self.assertEqual(x["held"]["work"]["agent-3"],"weekly_insufficient")
    def test_Q03_weekly_only(self):
        f=fixture();p=f["pools"]["pool-agent-2"];p["short"]={};p["weekly_only_verified"]=True
        w=f["providers"][1];w.update(quota_remaining=p["W"],quota_reset_at=p["weekly_reset_at"])
        f["bindings"]["agent-2"]["quota_window"]="weekly";f["estimates"][("work","agent-2")]["short"]={}
        x=wp.plan(**f);self.assertEqual(pick(x),["agent-2"]);self.assertEqual(x["weekly"]["selected"][0]["short_eligibility"],"NOT_APPLICABLE")
        p["weekly_only_verified"]=False;self.assertFalse(pick(wp.plan(**f)))
    def test_Q03_missing_and_zero(self):
        for bad in (None,0,True,float("nan"),101):
            f=fixture();change_weekly(f,2,bad);self.assertFalse(pick(wp.plan(**f)))
        f=fixture();del f["pools"]["pool-agent-2"]["short"]["5h"]["remaining"]
        self.assertFalse(pick(wp.plan(**f)))
    def test_Q04_shared_pool_one_reservation(self):
        f=fixture();f["providers"]=[f["providers"][1],dict(f["providers"][1],id="agent-2-alias")]
        f["bindings"]["agent-2-alias"]=dict(f["bindings"]["agent-2"])
        f["estimates"][("work","agent-2-alias")]=dict(f["estimates"][("work","agent-2")],weekly=12)
        f["estimates"][("work","agent-2")]["weekly"]=12
        change_short(f,2,40);f["providers"][1]["quota_remaining"]=40
        add_task(f,"work2",priority=21);f["max_workers"]=2
        x=wp.plan(**f);self.assertEqual(len(x["weekly"]["selected"]),1)
        self.assertEqual(x["weekly"]["pool_after"]["pool-agent-2"]["S"],"6")
        self.assertIn("weekly_insufficient",x["weekly"]["reservation_holds"].values())
    def test_Q04_duplicate_identity_held(self):
        f=fixture();f["pools"]["duplicate"]=copy.deepcopy(f["pools"]["pool-agent-2"])
        self.assertFalse(pick(wp.plan(**f)))
    def test_Q04_no_cross_reset_attribution(self):
        p=fixture()["pools"]["pool-agent-2"];q=dict(p,observed_at=iso(.1),W=30)
        self.assertEqual(wp.observed_delta(p,q,same_batch_verified=True),{"status":"OBSERVED_BATCH_DELTA","points":"2"})
        self.assertEqual(wp.observed_delta(p,dict(q,weekly_reset_at=iso(180)),same_batch_verified=True)["status"],"UNKNOWN")
        self.assertEqual(wp.observed_delta(p,dict(q,W=p["W"]),same_batch_verified=True)["status"],"ROUNDED_NO_CHANGE_NOT_ZERO")
        self.assertEqual(wp.observed_delta(p,q)["status"],"UNKNOWN")
        self.assertEqual(wp.observed_delta(p,dict(q,observed_at=iso(9)),same_batch_verified=True)["status"],"UNKNOWN")
    def test_Q05_equivalent_offsets_and_finite_float_rank(self):
        f=fixture();change_short(f,1,15);before=wp.plan(**f)
        f["now"]=wp.stamp(NOW).isoformat()
        for p in f["pools"].values():
            for k in ("observed_at","forecast_at","weekly_reset_at"):p[k]=wp.stamp(p[k]).astimezone(timezone(timedelta(hours=7))).isoformat()
        f["metadata_by_task"]["work"]["deadline"]=wp.stamp(iso(3)).astimezone(timezone(timedelta(hours=7))).isoformat()
        x=wp.plan(**f);self.assertEqual(pick(x),pick(before))
        self.assertEqual(len(x["upstream"]["work"]["eligible"]),3)
        self.assertEqual(x["upstream"]["work"]["base"]["worker_id"],"agent-1")
    def test_Q05_bad_metrics_not_eligible(self):
        for bad in (True,float("nan"),float("inf"),"0.9",-1):
            f=fixture();f["providers"][1]["first_pass_rate"]=bad
            x=wp.plan(**f);self.assertFalse(pick(x));self.assertEqual(x["held"]["work"]["agent-2"],"adapter_invalid_rank")
    def test_Q06_primary_D_to_I_no_double_reserve(self):
        f=fixture();f["providers"]=[f["providers"][1]]
        p=f["pools"]["pool-agent-2"];p["demand"]={"urgent":10,"other":17};p["W"]=32;p["I"]=2;p["E"]=2
        add_task(f,"urgent",primary=True,priority=0);f["estimates"][("urgent","agent-2")].update(weekly=10,short={"5h":10})
        x=wp.plan(**f);self.assertEqual(x["weekly"]["selected"][0]["task_id"],"urgent")
        y=x["weekly"]["pool_after"]["pool-agent-2"]
        self.assertEqual((y["I"],y["D"],y["S"]),("12","17","1"))
    def test_Q06_urgent_priority_checkpoint_no_release(self):
        f=fixture();add_task(f,"urgent",primary=True,priority=0)
        f["board"]["items"]["old"]=item("old","repo/old")
        f["board"]=tasks.claim(f["board"],"old","agent-2","session","ticket",1,now=NOW)
        f["expected_rev"]=f["board"]["rev"]
        f["active_supplement"]={"old":{"verified":True,"primary":False,"owner":"agent-2","session":"session","ticket":"ticket",
                                       "active_write":True,"checkpoint":"persist safe boundary","observed_at":NOW}}
        x=wp.plan(**f);self.assertEqual(x["weekly"]["selected"][0]["task_id"],"urgent")
        self.assertEqual(x["preemption"],[{"task_id":"old","action":"WAIT_WRITER_THEN_CHECKPOINT","release":False,"cancel":False}])
        f["active_supplement"]["old"]["session"]="stale"
        self.assertEqual(wp.plan(**f)["preemption"][0]["action"],"HOLD_RECONCILE")
    def test_Q06_primary_pending_suspends_new_extra(self):
        f=fixture();add_task(f,"urgent",primary=True,priority=0)
        for w in f["providers"]:f["estimates"][("urgent",w["id"])]["weekly"]=99
        x=wp.plan(**f);self.assertFalse(pick(x));self.assertIn("primary_pending",x["weekly"]["reservation_holds"].values())
    def test_Q07_no_useful_work(self):
        f=fixture();f["metadata_by_task"]["work"]["useful"]=False
        self.assertFalse(pick(wp.plan(**f)))
        f["packets"]=[];self.assertFalse(pick(wp.plan(**f)))
    def test_no_available_hours(self):
        f=fixture();f["pools"]["pool-agent-2"]["active_hours"]=0;self.assertFalse(pick(wp.plan(**f)))
    def test_forecast_opportunity_not_raw_W(self):
        f=fixture();change_short(f,1,15);self.assertEqual(pick(wp.plan(**f)),["agent-2"])
        f["pools"]["pool-agent-2"]["forecast_useful_extra"]=10
        self.assertEqual(pick(wp.plan(**f)),["agent-1"])
    def test_all_actual_router_hard_gates(self):
        for field,value in (("scope_verified",False),("data_authorized",False),("zero_incremental_cost",False),
             ("allowance_verified",False),("active_count",1),("circuit","open"),("enabled",False),
             ("quota_observed_at","2026-12-24T00:00:00+07:00"),("weekly_reset_at",None),
             ("weekly_observed_at","2026-12-24T00:00:00+07:00"),("mode","paid"),("capabilities",[])):
            f=fixture();f["providers"][1][field]=value
            x=wp.plan(**f);self.assertFalse(pick(x));self.assertNotIn("agent-2",x["upstream"]["work"]["eligible"])
    def test_schedule_gate_dependency_reviewed_contract(self):
        f=fixture();f["board"]["items"]["dep"]=item("dep","repo/dep");f["board"]["items"]["work"]["needs"]=["dep"]
        pk=f["packets"][0];f["reviewed_contracts"]["work"]=ops.contract_digest(pk,P,f["board"]["items"]["work"])
        self.assertFalse(pick(wp.plan(**f)))
        f["reviewed_contracts"]["work"]="invalid";self.assertRaises(ValueError,wp.plan,**f)
    def test_claimed_task_and_stale_board(self):
        f=fixture();f["board"]=tasks.claim(f["board"],"work","owner","session","ticket",1,now=NOW)
        self.assertRaises(ValueError,wp.plan,**f);f["expected_rev"]=f["board"]["rev"];self.assertFalse(pick(wp.plan(**f)))
    def test_bad_binding_evidence(self):
        for field,value in (("verified",False),("version",2),("account","another"),("quota_window","letters"),("identity","unknown")):
            f=fixture();f["bindings"]["agent-2"][field]=value;self.assertFalse(pick(wp.plan(**f)))
        f=fixture();f["pools"]["pool-agent-2"]["W"]=35;self.assertFalse(pick(wp.plan(**f)))
    def test_bad_estimate_missing_short_stale(self):
        for field,value in (("weekly",True),("weekly",float("inf")),("unit","tokens"),("pool_version",2),
             ("short",{}),("short",{"5h":False}),("estimated_at","2026-12-24T00:00:00+07:00"),("seconds",604800),("verified",False)):
            f=fixture();f["estimates"][("work","agent-2")][field]=value;self.assertFalse(pick(wp.plan(**f)))
    def test_bool_binding_version_rejected(self):
        f=fixture();change_short(f,1,25);f["pools"]["pool-agent-2"]["demand"]={"work":6};f["metadata_by_task"]["work"]["primary"]=True;f["bindings"]["agent-2"]["version"]=True
        x=wp.plan(**f);self.assertFalse(pick(x));self.assertFalse(pick(x,"baseline"))
    def test_bool_estimate_version_rejected(self):
        f=fixture();change_short(f,1,25);f["pools"]["pool-agent-2"]["demand"]={"work":6};f["metadata_by_task"]["work"]["primary"]=True;f["estimates"][("work","agent-2")]["pool_version"]=True
        x=wp.plan(**f);self.assertFalse(pick(x));self.assertFalse(pick(x,"baseline"))
    def test_unknown_reset_not_assumed(self):
        f=fixture();f["pools"]["pool-agent-2"]["reset_verified"]=False;self.assertFalse(pick(wp.plan(**f)))
        f=fixture();f["pools"]["pool-agent-2"]["short"]["5h"].update(reset_at=None,reset_verified=False)
        f["providers"][1]["quota_reset_at"]=None;self.assertEqual(pick(wp.plan(**f)),["agent-2"])
    def test_cross_pool_inflight_never_proposed(self):
        f=fixture();change_short(f,1,15);f['pools']['pool-agent-2']['inflight_tasks']=['work'];x=wp.plan(**f);self.assertEqual(pick(x),[]);self.assertEqual(x['held']['work']['task'],'cross_pool_inflight_reconcile')
        f['pools']['pool-agent-2']['verified']=False;self.assertEqual(pick(wp.plan(**f)),[])
    def test_malformed_cross_pool_commitments_hold_all_alternatives(self):
        for field,value in (("inflight_tasks", {"work": True}), ("inflight_tasks","work"),
                            ("inflight_tasks",None), ("inflight_tasks",[{}]),
                            ("inflight_tasks",["work","work"]), ("demand",["work"]),
                            ("demand",None), ("demand",{"":6})):
            with self.subTest(field=field,value=value):
                f=fixture();f["pools"]["pool-agent-1"][field]=value
                out=wp.plan(**f)
                self.assertEqual(pick(out),[]);self.assertEqual(pick(out,"baseline"),[])
                self.assertEqual(out["held"]["work"]["task"],"cross_pool_commitment_unknown")
                self.assertFalse(out["dispatch"])
        for missing in ("inflight_tasks","demand"):
            with self.subTest(missing=missing):
                f=fixture();del f["pools"]["pool-agent-1"][missing]
                out=wp.plan(**f);self.assertFalse(pick(out));self.assertFalse(pick(out,"baseline"))
        f=fixture();f["pools"]["pool-agent-1"]["verified"]=False
        self.assertEqual(pick(wp.plan(**f)),["agent-2"])
    def test_cross_pool_task_ids_follow_canonical_board_grammar(self):
        for bad in ("WORK","..","_","1bad","x"*81,"a_b","a.b","a b","aé","a\n"):
            for field,value in (("inflight_tasks",[bad]),("demand",{bad:4})):
                with self.subTest(bad=bad,field=field):
                    f=fixture();f["pools"]["pool-agent-1"][field]=value
                    out=wp.plan(**f)
                    self.assertFalse(pick(out));self.assertFalse(pick(out,"baseline"))
                    self.assertEqual(out["held"]["work"]["task"],"cross_pool_commitment_unknown")
                    self.assertFalse(out["dispatch"])
        # A well-formed commitment may belong to a different board or project.
        for valid in ("a","a-","a0","x"*80,"other-project-task"):
            for field,value in (("inflight_tasks",[valid]),("demand",{valid:4})):
                with self.subTest(valid=valid,field=field):
                    f=fixture();f["pools"]["pool-agent-1"][field]=value
                    out=wp.plan(**f);self.assertEqual(pick(out),["agent-2"])
    def test_commitment_identity_grammar_parity_exhaustive_ascii_pairs(self):
        # Independent exhaustive small-domain comparison against the actual board
        # validator; no handwritten copy of its regex and no foreign-board lookup.
        vals=["","a"*79,"a"*80,"a"*81,"A"*80,"é","aé","a​","a‮"]
        vals.extend(chr(i) for i in range(128))
        vals.extend(chr(i)+chr(j) for i in range(128) for j in range(128))
        for k in vals:
            try:tasks.task_id(k);expected=True
            except tasks.TaskError:expected=False
            for inflight,demand in (([k],{}),([],{k:1})):
                try:wp.commitment_keys({"inflight_tasks":inflight,"demand":demand});actual=True
                except ValueError:actual=False
                if actual!=expected:
                    self.fail("canonical commitment grammar mismatch: %r, expected %r"%(k,expected))
    def test_forecast_bound_other_pool_not_double_reserved(self):
        f=fixture();change_short(f,1,15);f['pools']['pool-agent-2']['demand']={'work':6,'other':4};x=wp.plan(**f);self.assertEqual(pick(x),[]);self.assertEqual(x['held']['work']['agent-1'],'forecast_bound_other_pool')
        f['metadata_by_task']['work']['primary']=True;x=wp.plan(**f);self.assertEqual(pick(x),['agent-2']);self.assertEqual(x['weekly']['pool_after']['pool-agent-2']['D'],'4')
    def test_duplicate_or_invalid_forecast_requires_reconcile(self):
        f=fixture();change_short(f,1,15);f['pools']['pool-agent-1']['demand']={'work':6};f['pools']['pool-agent-2']['demand']={'work':6};x=wp.plan(**f);self.assertEqual(pick(x),[]);self.assertEqual(x['held']['work']['task'],'cross_pool_forecast_reconcile')
        del f['pools']['pool-agent-1']['demand']['work'];f['pools']['pool-agent-2']['verified']=False;self.assertEqual(pick(wp.plan(**f)),[])
    def test_demand_double_count_and_stale_pool(self):
        f=fixture();f["pools"]["pool-agent-2"]["inflight_tasks"].append("forecast");self.assertFalse(pick(wp.plan(**f)))
        f=fixture();f["pools"]["pool-agent-2"]["forecast_at"]="2026-12-24T00:00:00+07:00";self.assertFalse(pick(wp.plan(**f)))
    def test_quality_before_weekly_tie(self):
        f=fixture();change_short(f,1,15);f["providers"][0]["first_pass_rate"]=.99
        self.assertEqual(pick(wp.plan(**f)),["agent-1"])
    def test_duplicate_provider_and_task(self):
        f=fixture();f["providers"].append(f["providers"][0]);self.assertRaises(ValueError,wp.plan,**f)
        f=fixture();f["packets"].append(f["packets"][0]);self.assertRaises(ValueError,wp.plan,**f)
    def test_short_shared_reservation_separate(self):
        f=fixture();change_short(f,2,15)
        f["providers"]=[f["providers"][1],dict(f["providers"][1],id="alias")]
        f["bindings"]["alias"]=dict(f["bindings"]["agent-2"])
        f["estimates"][("work","alias")]=dict(f["estimates"][("work","agent-2")])
        add_task(f,"work2",priority=21);f["max_workers"]=2
        x=wp.plan(**f);self.assertEqual(len(x["weekly"]["selected"]),1)
        self.assertIn("short_insufficient",x["weekly"]["reservation_holds"].values())
    def test_non_mutating_adapter_and_rank_parity(self):
        f=fixture();p=f["packets"][0];before=copy.deepcopy(f["providers"])
        x=wp.adapter(p,f["providers"],project_id=P,now=NOW)
        self.assertEqual([wid for _,wid in x["eligible"]],["agent-1","agent-2","agent-3"])
        self.assertEqual(x["base"]["worker_id"],"agent-1");self.assertEqual(f["providers"],before)
if __name__=="__main__":unittest.main()
