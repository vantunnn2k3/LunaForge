"""Synthetic fixtures only: fake provider/auth/quota evidence, no connector use."""
import copy
import unittest

from capability_v2 import (AUDIT, binding, candidates, check_use, digest, hold_changed,
                           register, transition, validate, verify_output)
from test_resource_index import registry

NOW="2026-12-26T00:00:00Z"
LATER="2026-12-26T01:00:00Z"
H="a"*64
H2="b"*64
TESTS={"function","invalid","boundary","permission","dependency","timeout","side_effect",
       "rollback","compatibility","resource","rate_limit"}


def entry(id="fixture-model-a",scope="sample",kind="model",**kw):
    d={"id":id,"kind":kind,"scope":scope,"provider":"fixture-provider","product":"fixture-product",
       "version":"2026-01-01-v1","capability":"review","task_classes":["qa"],
       "source":{"url":"https://example.test/source","version":"pin-v1","sha256":H},
       "terms":{"url":"https://example.test/terms","version":"terms-v1","sha256":H2},
       "rights":"provider-terms-verified","auth_method":"connected-provider","credential_ref":None,
       "profile_ref":"profileref-fixture","data_classes":["synthetic","public"],"risk":"low",
       "dependencies":[],"fallback":[],"rollback_ref":"rollbackref-fixture","state":"candidate",
       "evidence":{"binding":None,"isolation":None,"test":None,"activation":None,"hold":None}}
    d.update(kw);return d


def observe(e,**kw):
    d={"binding":binding(e),"checked_at":NOW,"valid_until":LATER,"allowed":True,"grant_ref":"grantref-fixture",
       "scope":e["scope"],"task_class":"qa","data_class":"synthetic","source_sha256":e["source"]["sha256"],
       "terms_sha256":e["terms"]["sha256"],"profile_ref":e["profile_ref"],"audit":{k:True for k in AUDIT},
       "dependencies_hash":digest(e["dependencies"]),
       "cost":{"amount":0,"currency":"USD","billing_possible":False,"trial":False,"receipt_ref":"receiptref-cost"},
       "quota":{"unit":"calls","remaining":2,"reset_at":LATER,"unmetered_verified":False,"receipt_ref":"receiptref-quota"}}
    d.update(kw);return d


def iso(e):
    return {"binding":binding(e),"environment":"sandbox","data_class":"synthetic","reference":"evidref-sandbox",
            "isolated":True,"least_privilege":True}


def test_evidence(e):
    return {"binding":binding(e),"reference":"evidref-regression","checks":{k:True for k in TESTS}}


def bench(e):
    return {"binding":binding(e),"environment":"provider-live" if e["kind"]=="model" else "isolated-tool",
            "suite_ref":"evidref-suite","criteria_hash":H,"tool_hash":H2,"evidence_ref":"evidref-run",
            "baseline_ref":"evidref-baseline","independent_review":True,
            "rows":[{"task_class":"qa","attempts":10,"passed":9,"heldout_attempts":5,"heldout_passed":4,
                     "min_passed":8,"min_heldout_passed":4,"source_verified":9,"tool_verified":9,"latency_ms":80,"tokens":100,
                     "baseline_passed":9,"baseline_heldout_passed":4,"baseline_latency_ms":100,"baseline_tokens":100}]}


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.p=registry();self.e=entry();self.r={"rev":0,"entries":{}}
        self.r=register(self.r,self.p,self.e,expected_rev=0)["registry"]
        self.o=observe(self.e)

    def step(self,target,evidence,**kw):
        args={"expected_rev":self.r["rev"],"observed":self.o,"now":NOW,"scope":"sample",
              "task_class":"qa","data_class":"synthetic","required_units":1,"unit":"calls","evidence":evidence}
        args.update(kw)
        self.r=transition(self.r,self.p,self.e["id"],target,**args)

    def active(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e));self.step("active",bench(self.e))

    def use(self,**kw):
        args={"observed":self.o,"now":NOW,"scope":"sample","task_class":"qa","data_class":"synthetic","required_units":1,"unit":"calls"}
        args.update(kw);return check_use(self.r,self.p,self.e["id"],**args)

    def test_lifecycle_pass(self):
        self.active()
        self.assertEqual(self.use()["decision"],"ELIGIBLE_CANDIDATE_ONLY")
        self.assertNotIn("remaining",str(self.r))
        self.assertNotIn("grantref",str(self.r))

    def test_stale_cas(self):
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e),expected_rev=0)

    def test_skip_isolation_denied(self):
        with self.assertRaises(ValueError): self.step("tested",test_evidence(self.e))

    def test_candidate_unavailable(self):
        self.assertEqual(self.use()["decision"],"HOLD")

    def test_duplicate_reuse_unchanged(self):
        out=register(self.r,self.p,self.e,expected_rev=1)
        self.assertEqual(out["status"],"REUSE_CANDIDATE_VERIFY_LIVE")
        self.assertEqual(out["registry"],self.r)

    def test_duplicate_metadata_mismatch(self):
        new=copy.deepcopy(self.e);new["risk"]="high"
        with self.assertRaises(ValueError): register(self.r,self.p,new,expected_rev=1)

    def test_other_version_same_id_denied(self):
        new=copy.deepcopy(self.e);new["version"]="v2"
        with self.assertRaises(ValueError): register(self.r,self.p,new,expected_rev=1)

    def test_cross_project_lookup(self):
        other=entry(id="other-fixture",scope="other")
        self.r=register(self.r,self.p,other,expected_rev=1)["registry"]
        rows=candidates(self.r,self.p,scope="sample",capability="review",task_class="qa")
        self.assertEqual([r["id"] for r in rows],[self.e["id"]])
        self.assertNotIn("source",rows[0]);self.assertNotIn("credential_ref",rows[0])

    def test_unknown_scope(self):
        with self.assertRaises(ValueError): candidates(self.r,self.p,scope="invalid",capability="review",task_class="qa")

    def test_cross_project_grant_denied(self):
        self.active();self.assertEqual(self.use(scope="other")["decision"],"HOLD")

    def test_private_data_denied(self):
        self.active();self.assertEqual(self.use(data_class="project-private")["decision"],"HOLD")

    def test_forged_allowed_type(self):
        self.o["allowed"]=1
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_grant_missing(self):
        self.o.pop("grant_ref")
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_grant_not_credential(self):
        self.o["grant_ref"]="sk-fixture-secret-123456"
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_actual_credential_ref_denied(self):
        e=entry(auth_method="secret-store",credential_ref="sk-fixture-abcdefghijkl")
        with self.assertRaises(ValueError): register({"entries":{},"rev":0},self.p,e,expected_rev=0)

    def test_opaque_ref_allowed(self):
        e=entry(auth_method="secret-store",credential_ref="credref-fixture")
        validate({"entries":{e["id"]:e},"rev":1},self.p)

    def test_unknown_terms_rights_denied(self):
        self.e["rights"]="unknown";self.r["entries"][self.e["id"]]["rights"]="unknown";self.o=observe(self.e)
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_stale_observation(self):
        self.active();self.assertEqual(self.use(now=LATER)["decision"],"HOLD")

    def test_unbounded_observation(self):
        self.o["valid_until"]="2026-12-30T01:00:00Z"
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_future_observation(self):
        self.o["checked_at"]="2026-12-26T00:01:00Z"
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_nonzero_cost(self):
        self.o["cost"]["amount"]=1
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_unknown_cost(self):
        self.o["cost"]["amount"]=None
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_trial_or_billing_denied(self):
        for k in ("trial","billing_possible"):
            self.o["cost"][k]=True
            with self.assertRaises(ValueError): self.step("isolated",iso(self.e))
            self.o["cost"][k]=False

    def test_quota_mismatch(self):
        self.active();self.assertEqual(self.use(unit="tokens")["decision"],"HOLD")

    def test_quota_insufficient(self):
        self.active();self.assertEqual(self.use(required_units=3)["decision"],"HOLD")

    def test_unknown_quota(self):
        self.o["quota"]["remaining"]=None
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_unmetered_verified_only(self):
        self.o["quota"].update(unmetered_verified=True,remaining=None,reset_at=None)
        self.step("isolated",iso(self.e))

    def test_profile_missing(self):
        self.e["profile_ref"]=None;self.r["entries"][self.e["id"]]["profile_ref"]=None;self.o=observe(self.e)
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_terms_hash_changed(self):
        self.active();self.o["terms_sha256"]="c"*64
        self.assertEqual(self.use()["decision"],"HOLD")

    def test_dependency_mismatch(self):
        self.o["dependencies_hash"]=H
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_tool_audit_risk_block(self):
        e=entry(kind="plugin");self.e=e;self.r={"rev":1,"entries":{e["id"]:e}};self.o=observe(e)
        for name in ("hooks","dependency_tree","network","prompt_injection","telemetry","tracking","rollback"):
            self.o["audit"][name]=False
            with self.assertRaises(ValueError): self.step("isolated",iso(e))
            self.o["audit"][name]=True

    def test_failed_test(self):
        self.step("isolated",iso(self.e))
        t=test_evidence(self.e);t["checks"]["permission"]=False
        with self.assertRaises(ValueError): self.step("tested",t)

    def test_benchmark_no_heldout(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["heldout_attempts"]=0
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_synthetic_model_not_activated(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["environment"]="synthetic"
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_source_check_failed(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["source_verified"]=8
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_quality_regressed(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["passed"]=8
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_no_benefit(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["latency_ms"]=100
        with self.assertRaises(ValueError): self.step("active",b)

    def test_version_revoked_and_fresh_candidate(self):
        self.active()
        self.r=hold_changed(self.r,self.p,self.e["id"],expected_rev=self.r["rev"],scope="sample",
                            observed_old_binding=binding(self.e),reason="version-changed",change_ref="evidref-change",confirmed=True)
        self.assertEqual(self.use()["decision"],"HOLD")
        new=entry(id="fixture-model-v2",version="v2")
        self.r=register(self.r,self.p,new,expected_rev=self.r["rev"])["registry"]
        self.assertEqual(self.r["entries"][new["id"]]["state"],"candidate")

    def test_wrong_scope_invalidation(self):
        self.active()
        with self.assertRaises(ValueError):hold_changed(self.r,self.p,self.e["id"],expected_rev=self.r["rev"],scope="other",
                                                       observed_old_binding=binding(self.e),reason="version-changed",change_ref="evidref-change",confirmed=True)

    def test_secret_url(self):
        self.e["source"]["url"]="https://example.test/?key=abc"
        with self.assertRaises(ValueError): validate({"rev":1,"entries":{self.e["id"]:self.e}},self.p)

    def test_fallback_cross_scope(self):
        other=entry(id="other-fixture",scope="other")
        self.e["fallback"]=[other["id"]]
        with self.assertRaises(ValueError): validate({"rev":1,"entries":{self.e["id"]:self.e,other["id"]:other}},self.p)

    def test_dependency_cross_scope(self):
        other=entry(id="other-fixture",scope="other")
        self.e["dependencies"]=[{"id":other["id"],"version":other["version"],"sha256":other["source"]["sha256"]}]
        with self.assertRaises(ValueError): validate({"rev":1,"entries":{self.e["id"]:self.e,other["id"]:other}},self.p)

    def test_dependency_cycle(self):
        other=entry(id="other-fixture",product="other")
        self.e["dependencies"]=[{"id":other["id"],"version":other["version"],"sha256":H}]
        other["dependencies"]=[{"id":self.e["id"],"version":self.e["version"],"sha256":H}]
        with self.assertRaises(ValueError): validate({"rev":1,"entries":{self.e["id"]:self.e,other["id"]:other}},self.p)

    def test_mutated_active_binding_denied(self):
        self.active()
        active=self.r["entries"][self.e["id"]]
        active["version"]="v2-unreviewed"
        self.o=observe(active)
        self.assertEqual(self.use()["decision"],"HOLD")

    def test_active_receipts_bind_original(self):
        self.active()
        self.assertEqual(self.r["entries"][self.e["id"]]["evidence"]["binding"],binding(self.e))

    def test_benchmark_token_regression_despite_latency_gain(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["tokens"]=10**6
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_latency_regression_despite_token_gain(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0].update(tokens=40,latency_ms=10000)
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_unknown_token_not_gain(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0].update(tokens=None,baseline_tokens=None,latency_ms=100)
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_token_incomparable(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["baseline_tokens"]=None
        with self.assertRaises(ValueError): self.step("active",b)

    def test_benchmark_reviewed_threshold(self):
        self.step("isolated",iso(self.e));self.step("tested",test_evidence(self.e))
        b=bench(self.e);b["rows"][0]["min_passed"]=10
        with self.assertRaises(ValueError): self.step("active",b)

    def test_unknown_quota_unit_even_if_matching(self):
        self.o["quota"]["unit"]="unknown"
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e),unit="unknown")

    def test_quota_out_of_range(self):
        self.o["quota"]["remaining"]=10**16
        with self.assertRaises(ValueError): self.step("isolated",iso(self.e))

    def test_secret_lookalike_opaque_ref_denied(self):
        e=entry(auth_method="secret-store",credential_ref="credref-xoxb-fixturetoken123")
        with self.assertRaises(ValueError): register({"entries":{},"rev":0},self.p,e,expected_rev=0)

    def test_secret_lookalike_id_denied(self):
        e=entry(id="xoxb-fixturetoken123")
        with self.assertRaises(ValueError): register({"entries":{},"rev":0},self.p,e,expected_rev=0)

    def test_secret_lookalike_dependency_denied(self):
        self.e["dependencies"]=[{"id":"xoxb-fixturetoken123","version":"1.0","sha256":H}]
        with self.assertRaises(ValueError): validate({"rev":1,"entries":{self.e["id"]:self.e}},self.p)

    def output_args(self):
        return {"observed":self.o,"now":NOW,"scope":"sample","task_id":"fixture-task","task_version":"v1",
                "task_class":"qa","data_class":"synthetic","required_units":1,"unit":"calls",
                "criteria_hash":H,"result_hash":H2,"input_hash":H,"source_ref":"a"*40,
                "evidence_scope":"synthetic","environment":"fixture-synthetic"}

    def output_review(self,args):
        return {"binding":binding(self.e),**{k:args[k] for k in ("scope","task_id","task_version","task_class",
                    "data_class","criteria_hash","result_hash","input_hash","source_ref","evidence_scope","environment")},
                "evidence_ref":"evidref-result","checked_at":NOW,"valid_until":LATER,"actual_runtime_ref":None,
                "independent":True,"goal_met":True,"source_checked":True,"tool_checked":True,"tests_passed":True}

    def test_untrusted_output_block(self):
        self.active();args=self.output_args();r=self.output_review(args);r["goal_met"]=False
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")
        r["goal_met"]=True
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"VERIFIED_SYNTHETIC_EVIDENCE")
        r["result_hash"]=H
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")

    def test_synthetic_review_cannot_satisfy_runtime(self):
        self.active();args=self.output_args();r=self.output_review(args)
        args.update(evidence_scope="runtime",environment="authorized-runtime")
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")

    def test_runtime_without_actual_ref_denied(self):
        self.active();args=self.output_args();args.update(evidence_scope="runtime",environment="authorized-runtime")
        r=self.output_review(args)
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")

    def test_review_task_version_input_source_mismatch(self):
        self.active();args=self.output_args()
        for field,value in (("task_version","v2"),("input_hash",H2),("source_ref","b"*40)):
            r=self.output_review(args);r[field]=value
            self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")

    def test_review_stale(self):
        self.active();args=self.output_args();r=self.output_review(args);r["checked_at"]="2026-12-20T00:00:00Z"
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")

    def test_scope_environment_inconsistent(self):
        self.active();args=self.output_args();args.update(environment="authorized-runtime")
        r=self.output_review(args)
        self.assertEqual(verify_output(self.r,self.p,self.e["id"],review=r,**args)["decision"],"HOLD")


if __name__=="__main__": unittest.main()
