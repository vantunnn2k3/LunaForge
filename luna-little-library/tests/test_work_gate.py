"""Independent synthetic tests for requirements/knowledge gates A14–A18."""
import copy
import unittest

from work_gate import (WorkGateError, plan_requirements, change_requirement,
                       confirm_requirement, assess_knowledge)

NOW = "2026-12-25T13:55:00Z"


def req(status="Confirmed", critical=False, value="12 V", source="fixture user specification",
        resolution="owner", question="Please confirm exact requirement.", **extra):
    r = dict(status=status, critical=critical, value=value, source=source,
             resolution=resolution, question=question)
    r.update(extra)
    return r


def record(*pairs):
    return {"rev": 1, "project_id": "synthetic-project", "requirements": dict(pairs or (
        ("supply", req(critical=True)), ("current", req(value=0)),
        ("size", req("Open", critical=True, value=None, source=None, question="What board dimensions?")),
        ("ambient", req("Open", value=None, source=None, resolution="research",
                        question="Find documented temperature range.")),
    ))}


def unit(id, *needs):
    return {"id": id, "needs": list(needs)}


def knowledge(**changes):
    a = {
        "status": "VERIFIED",
        "source": {"locator": "fixture:manufacturer-public-datasheet",
                   "type": "manufacturer", "version": "fixture-revision-1",
                   "accessible": True, "checked_at": NOW},
        "conditions": "Fixture specification at 25 deg C under declared load.",
        "evidence": "Synthetic exact cited table row; not actual electronics advice.",
        "checked_by": "independent-fixture-reviewer",
        "evidence_kind": "primary",
    }
    a.update(changes)
    return a


class RequirementGate(unittest.TestCase):
    def assert_held(self, r, id="task", prerequisite="req"):
        result = plan_requirements(r, [unit(id, prerequisite)])
        self.assertIn(prerequisite, result["held"].get(id, []))
        self.assertNotIn(id, result["ready"])

    def test_independent_ready_work_continues_while_critical_open(self):
        r = record()
        before = copy.deepcopy(r)
        units = [unit("layout", "supply", "size"), unit("lookup", "ambient"),
                 unit("documentation", "supply"), unit("test-zero", "current"),
                 unit("independent")]
        saved_units = copy.deepcopy(units)
        out = plan_requirements(r, units)
        self.assertEqual(set(out["ready"]), {"documentation", "test-zero", "independent"})
        self.assertEqual(out["held"]["layout"], ["size"])
        self.assertEqual(out["held"]["lookup"], ["ambient"])
        self.assertEqual(out["research_needed"], ["ambient"])
        self.assertEqual([q["id"] for q in out["owner_questions"]], ["size"])
        self.assertEqual(r, before)
        self.assertEqual(units, saved_units)

    def test_confirmed_empty_value_or_source_holds_only_dependent_work(self):
        for patch in ({"value": None}, {"value": ""}, {"value": "   "},
                      {"source": None}, {"source": ""}, {"source": "   "}):
            with self.subTest(patch=patch):
                r = record(("req", req(**patch)), ("other", req(value=0)))
                out = plan_requirements(r, [unit("a", "req"), unit("b", "other")])
                self.assertIn("req", out["held"].get("a", []))
                self.assertEqual(out["ready"], ["b"])

    def test_critical_assumption_never_unblocks(self):
        r = record(("req", req("Assumption", critical=True, authorized=True,
                              rationale="synthetic estimate, not user specification",
                              recheck="ask before any consequential step")))
        self.assert_held(r)

    def test_noncritical_assumption_needs_all_three_explicit_fields(self):
        good = req("Assumption", authorized=True, rationale="reversible placeholder",
                   recheck="verify against confirmed user choice")
        out = plan_requirements(record(("req", good)), [unit("task", "req")])
        self.assertEqual(out["ready"], ["task"])
        for patch in ({"authorized": False}, {"authorized": None}, {"authorized": "true"},
                      {"rationale": ""}, {"rationale": None}, {"recheck": ""}, {"recheck": None},
                      {"value": None}):
            with self.subTest(patch=patch):
                bad = dict(good, **patch)
                self.assert_held(record(("req", bad)))

    def test_open_blocked_changed_hold_even_with_value_and_source(self):
        for status in ("Open", "Blocked", "Changed"):
            with self.subTest(status=status):
                self.assert_held(record(("req", req(status=status, critical=True))))

    def test_owner_questions_unique_critical_first_permission_separate_research(self):
        r = record(
            ("noncritical", req("Open", question="Select UI appearance.")),
            ("critical", req("Open", critical=True, question="Confirm required rating.")),
            ("permission", req("Blocked", critical=True, resolution="permission",
                               question="Approve restricted operation?")),
            ("lookup", req("Open", critical=True, resolution="research", question="Read official source.")),
        )
        units = [unit("one", "noncritical", "critical", "lookup"),
                 unit("two", "critical", "permission", "lookup"),
                 unit("three", "permission")]
        out = plan_requirements(r, units)
        question_ids = [q["id"] for q in out["owner_questions"]]
        self.assertEqual(len(question_ids), len(set(question_ids)))
        self.assertEqual(set(question_ids), {"critical", "permission", "noncritical"})
        self.assertEqual(question_ids[-1], "noncritical")
        for question in out["owner_questions"]:
            self.assertIn(question["resolution"], {"owner", "permission"})
            self.assertTrue(question["question"])
            self.assertIsInstance(question["critical"], bool)
        self.assertEqual(out["research_needed"], ["lookup"])

    def test_missing_question_body_not_invented(self):
        r = record(("req", req("Open", critical=True, question="")))
        out = plan_requirements(r, [unit("one", "req"), unit("independent")])
        self.assertIn("req", out["held"].get("one", []))
        self.assertIn("independent", out["ready"])
        for q in out["owner_questions"]:
            self.assertEqual(q.get("id"), "req")
            # A missing owner question must not turn into a fabricated requirement value.
            self.assertNotIn("value", q)
        self.assertEqual(r["requirements"]["req"]["question"], "")

    def test_unknown_dependencies_and_duplicate_units_fail(self):
        r = record()
        for units in ([unit("one", "unknown")], [unit("one"), unit("one")]):
            with self.subTest(units=units):
                with self.assertRaises(WorkGateError):
                    plan_requirements(r, units)

    def test_change_records_history_invalidates_affected_units_and_increments_once(self):
        r = record(("req", req(critical=True, value="old specification")),
                   ("other", req(value="unaffected")))
        old = copy.deepcopy(r)
        changed = change_requirement(r, "req", "new specification", 1,
            reason="synthetic hypothetical user change", source="fixture user update", now=NOW)
        self.assertEqual(r, old)
        self.assertEqual(changed["rev"], 2)
        self.assertEqual(changed["requirements"]["req"]["status"], "Changed")
        self.assertEqual(changed["requirements"]["req"]["value"], "new specification")
        history = changed["requirements"]["req"].get("history")
        self.assertIsInstance(history, list)
        self.assertTrue(history)
        self.assertIn("old specification", repr(history))
        out = plan_requirements(changed, [unit("affected", "req"), unit("independent", "other")])
        self.assertEqual(out["ready"], ["independent"])
        self.assertIn("req", out["held"].get("affected", []))

    def test_confirm_exact_source_after_change_not_assumption(self):
        r = record(("req", req("Changed", critical=True, value="new specification")))
        old = copy.deepcopy(r)
        c = confirm_requirement(r, "req", 0, "fixture explicit zero value", 1, now=NOW)
        self.assertEqual(r, old)
        self.assertEqual(c["rev"], 2)
        self.assertEqual(c["requirements"]["req"]["status"], "Confirmed")
        self.assertEqual(c["requirements"]["req"]["value"], 0)
        self.assertEqual(c["requirements"]["req"]["source"], "fixture explicit zero value")
        self.assertEqual(plan_requirements(c, [unit("task", "req")])["ready"], ["task"])

    def test_stale_rev_and_missing_confirmation_source_no_partial_changes(self):
        r = record(("req", req()))
        before = copy.deepcopy(r)
        ops = [
            lambda: change_requirement(r, "req", "next", 0, reason="change", source="fixture", now=NOW),
            lambda: change_requirement(r, "absent", "next", 1, reason="change", source="fixture", now=NOW),
            lambda: change_requirement(r, "req", "next", 1, reason="", source="fixture", now=NOW),
            lambda: confirm_requirement(r, "req", "next", "fixture", 0, now=NOW),
            lambda: confirm_requirement(r, "req", "next", "", 1, now=NOW),
            lambda: confirm_requirement(r, "req", "", "fixture", 1, now=NOW),
        ]
        for op in ops:
            with self.assertRaises(WorkGateError):
                op()
            self.assertEqual(r, before)

    def test_withdraw_critical_value_explicitly_keeps_unknown_and_holds(self):
        r=record(("req",req(critical=True,value="prior confirmed value")),
                 ("other",req(value="independent")))
        before=copy.deepcopy(r)
        changed=change_requirement(r,"req",None,r["rev"],reason="owner withdrew value",
                                   source="fixture explicit withdrawal",now=NOW)
        self.assertEqual(r,before)
        self.assertEqual(changed["rev"],r["rev"]+1)
        self.assertIsNone(changed["requirements"]["req"]["value"])
        self.assertEqual(changed["requirements"]["req"]["status"],"Changed")
        self.assertIn("prior confirmed value",repr(changed["requirements"]["req"]["history"]))
        result=plan_requirements(changed,[unit("affected","req"),unit("other","other")])
        self.assertEqual(result["ready"],["other"])
        self.assertEqual(result["held"]["affected"],["req"])

    def test_repeat_exact_confirmation_is_copy_no_revision_or_history_churn(self):
        r=record(("req",req(value=0,source="fixture explicit zero")))
        before=copy.deepcopy(r)
        out=confirm_requirement(r,"req",0,"fixture explicit zero",r["rev"],now=NOW)
        self.assertEqual(out,before)
        self.assertEqual(r,before)
        self.assertIsNot(out,r)

    def test_boolean_and_numeric_are_distinct_exact_confirmations(self):
        for old,new in ((False,0),(True,1),({"parameter":False},{"parameter":0})):
            with self.subTest(old=old,new=new):
                r=record(("req",req(value=old,source="fixture value")))
                before=copy.deepcopy(r)
                out=confirm_requirement(r,"req",new,"fixture value",r["rev"],now=NOW)
                self.assertEqual(out["rev"],r["rev"]+1)
                self.assertEqual(r,before)
                self.assertIs(type(out["requirements"]["req"]["value"]),type(new))
                if isinstance(new,dict):
                    self.assertIs(type(out["requirements"]["req"]["value"]["parameter"]),int)

    def test_missing_critical_composite_value_not_ready(self):
        for value in ({"required_voltage":None},[None],{"required_voltage":"   "}):
            with self.subTest(value=value):
                self.assert_held(record(("req",req(critical=True,value=value))))

    def test_unsafe_requirement_source_value_and_time(self):
        fake_secret="sk-"+"X"*32  # synthetic, never a credential
        for patch in ({"value":fake_secret},{"source":fake_secret}):
            with self.subTest(patch_kind=next(iter(patch))):
                r=record(("req",req(**patch)))
                with self.assertRaises(WorkGateError):
                    plan_requirements(r,[unit("task","req")])
        r=record(("req",req()))
        prior=copy.deepcopy(r)
        for now in ("not-time","2026-12-25T13:55:00"):
            with self.subTest(now=now):
                with self.assertRaises(WorkGateError):
                    confirm_requirement(r,"req","new","fixture",r["rev"],now=now)
                with self.assertRaises(WorkGateError):
                    change_requirement(r,"req",None,r["rev"],reason="withdraw",source="fixture",now=now)
        self.assertEqual(r,prior)

    def test_invalid_revision_and_missing_critical_flag_rejected(self):
        bad = record(); bad["rev"] = 0
        with self.assertRaises(WorkGateError):
            plan_requirements(bad, [unit("task")])
        bad = record(("req", req()))
        del bad["requirements"]["req"]["critical"]
        with self.assertRaises(WorkGateError):
            plan_requirements(bad, [unit("task", "req")])


class KnowledgeGate(unittest.TestCase):
    def assert_unusable(self, a, expected=None):
        out = assess_knowledge(a)
        self.assertIs(out["usable"], False, out)
        if expected:
            self.assertEqual(out["status"], expected)
        self.assertTrue(out.get("reason"), out)

    def test_complete_primary_evidence_is_usable_only_metadata_gate(self):
        a = knowledge()
        before = copy.deepcopy(a)
        out = assess_knowledge(a)
        self.assertEqual(out["status"], "VERIFIED")
        self.assertIs(out["usable"], True)
        self.assertTrue(out["reason"])
        self.assertEqual(a, before)

    def test_missing_source_or_version_or_timestamp_unverified(self):
        for key in ("locator","type","version","checked_at"):
            with self.subTest(key=key):
                a = knowledge()
                del a["source"][key]
                self.assert_unusable(a, "UNVERIFIED")
        self.assert_unusable(knowledge(source={}), "UNVERIFIED")

    def test_unavailable_source_even_claimed_verified(self):
        a = knowledge()
        a["source"]["accessible"] = False
        self.assert_unusable(a, "UNVERIFIED")
        a["source"]["accessible"] = "true"
        self.assert_unusable(a, "UNVERIFIED")

    def test_missing_conditions_evidence_reviewer_unverified(self):
        for key in ("conditions","evidence","checked_by"):
            for value in (None, "", "   "):
                with self.subTest(key=key,value=value):
                    self.assert_unusable(knowledge(**{key:value}), "UNVERIFIED")

    def test_conflict_outdated_rejected_override_verified(self):
        for key, status in (("conflict","CONFLICT"),("outdated","OUTDATED"),("rejected","REJECTED")):
            with self.subTest(key=key):
                self.assert_unusable(knowledge(**{key:True}), status)
        self.assert_unusable(knowledge(conflict=True, outdated=True, rejected=True), "REJECTED")

    def test_declared_unverified_state_not_automatically_promoted(self):
        for status in ("UNVERIFIED","CONFLICT","OUTDATED","REJECTED"):
            with self.subTest(status=status):
                self.assert_unusable(knowledge(status=status), status)

    def test_community_reference_not_primary_even_false_verified(self):
        for type_ in ("community", "reference"):
            a = knowledge(evidence_kind="reference")
            a["source"]["type"] = type_
            self.assert_unusable(a, "UNVERIFIED")
            a["evidence_kind"] = "primary"
            self.assert_unusable(a, "UNVERIFIED")

    def test_calculation_and_reproduced_test_need_actual_evidence_review_scope(self):
        for kind in ("calculation","reproduced_test"):
            a = knowledge(evidence_kind=kind)
            a["source"]["type"] = "community"
            a["evidence"] = "Synthetic reproducible result, inputs and conditions recorded."
            out = assess_knowledge(a)
            self.assertEqual(out["status"], "VERIFIED")
            self.assertIs(out["usable"], True)
            a["checked_by"] = ""
            self.assert_unusable(a, "UNVERIFIED")
            a["checked_by"] = "fixture-independent-review"
            a["evidence"] = ""
            self.assert_unusable(a, "UNVERIFIED")

    def test_primary_evidence_kind_not_reference_only(self):
        self.assert_unusable(knowledge(evidence_kind="reference"), "UNVERIFIED")

    def test_invalid_evidence_timestamp_flags_and_secret_shape(self):
        for t in ("not-time","2026-12-25T13:55:00",None):
            a=knowledge();a["source"]["checked_at"]=t
            self.assert_unusable(a,"UNVERIFIED")
        for flag in ("rejected","conflict","outdated"):
            self.assert_unusable(knowledge(**{flag:"false"}),"UNVERIFIED")
        fake_secret="sk-"+"X"*32
        for key in ("locator","version"):
            a=knowledge();a["source"][key]=fake_secret
            self.assert_unusable(a,"UNVERIFIED")
        self.assert_unusable(knowledge(evidence=fake_secret),"UNVERIFIED")

    def test_malformed_entry_fails_or_declines_without_inventing_knowledge(self):
        for entry in (None, {}, [], {"status":"VERIFIED"}):
            with self.subTest(entry=entry):
                try:
                    self.assert_unusable(entry, "UNVERIFIED")
                except WorkGateError:
                    pass


if __name__ == "__main__":
    unittest.main()
