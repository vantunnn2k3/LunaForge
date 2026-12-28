"""Independent synthetic contract tests for MEM-02 task ownership/write gate."""
import copy
import hashlib
import json
import pathlib
import tempfile
import threading
import unittest

from tasks import (TaskError, normalize_scope, claim, authorize_write, handoff,
                   transition, accept_result, add_change, read_board, apply_board,
                   claim_outcome)

NOW = "2026-12-25T13:17:00Z"
LUNA = ("luna", "session-a", "ticket-a")
ANTI = ("anti", "session-b", "ticket-b")
XKIRO = ("xkiro", "session-c", "ticket-c")


def item(intent="Verify QA", goal="Test A", writes=("repo/module-a",),
         needs=(), state="ready", origin="synthetic"):
    return dict(intent=intent, goal=goal, writes=list(writes), needs=list(needs),
                origin=origin, state=state)


def board(*pairs):
    return dict(rev=1, items=dict(pairs or (
        ("a", item()),
        ("b", item("Fix UI", "Test B", ("repo/module-b",))),
        ("c", item("Audit A subtree", "Test C", ("repo/module-a/nested",))),
    )))


def own(b, task="a", actor=LUNA):
    return claim(b, task, *actor, b["rev"], now=NOW)


class Mem02Contract(unittest.TestCase):
    def assert_write(self, before, result, snapshot):
        self.assertEqual(before, snapshot, "write mutated input board")
        self.assertIsNot(before, result)
        self.assertEqual(result["rev"], before["rev"] + 1)

    def assert_no_change(self, b, op):
        snapshot = copy.deepcopy(b)
        with self.assertRaises(TaskError):
            op()
        self.assertEqual(b, snapshot, "failure partially mutated board")

    def test_normalize_path(self):
        self.assertEqual(normalize_scope("Repo\\Module-A//./Child"), "repo/module-a/child")
        self.assertEqual(normalize_scope("repo/module-a"), "repo/module-a")

    def test_reject_traversal_absolute_reserved(self):
        for x in ("../repo", "repo/../secret", "/repo/a", r"C:\repo\a",
                  r"\\server\share", "", ".", "repo/\x00x",
                  "repo/CON", "repo/aux.txt", "repo/unsafe. "):
            with self.subTest(x=x):
                with self.assertRaises(TaskError):
                    normalize_scope(x)

    def test_claim_revision_and_input_immutability(self):
        b = board()
        old = copy.deepcopy(b)
        result = own(b)
        self.assert_write(b, result, old)
        self.assertEqual(result["items"]["a"]["state"], "doing")
        self.assertEqual(claim_outcome(result, "a", *LUNA), "owned")
        self.assertEqual(claim_outcome(result, "a", *ANTI), "not_current")

    def test_duplicate_claim_and_stale_rev(self):
        b = own(board())
        self.assert_no_change(b, lambda: claim(b, "a", *ANTI, b["rev"], now=NOW))
        self.assert_no_change(b, lambda: claim(b, "b", *ANTI, b["rev"]-1, now=NOW))

    def test_dependency_required(self):
        b = board(("a", item()), ("b", item("Next", "Followup", ("repo/b",), ("a",))))
        self.assert_no_change(b, lambda: own(b, "b", ANTI))
        a = own(b)
        a = accept_result(a, "a", *LUNA, ["repo/module-a/file"], a["rev"], evidence="synthetic exact test", now=NOW)
        a = transition(a, "a", *LUNA, "done", a["rev"], evidence="independent synthetic check", reviewer="reviewer-independent", now=NOW)
        result = own(a, "b", ANTI)
        self.assertEqual(result["items"]["b"]["state"], "doing")

    def test_scope_collision_parent_child_and_equal(self):
        b = own(board(
            ("a", item(writes=("Repo/Module-A",))),
            ("b", item("B work", "B goal", ("repo/module-a/child",))),
            ("c", item("C work", "C goal", (r"REPO\MODULE-A",))),
            ("d", item("D work", "D goal", ("repo/module-a-extra",))),
        ))
        self.assert_no_change(b, lambda: own(b, "b", ANTI))
        self.assert_no_change(b, lambda: own(b, "c", ANTI))
        disjoint = own(b, "d", ANTI)
        self.assertEqual(disjoint["items"]["d"]["state"], "doing")
        reverse = own(board(
            ("a", item(writes=("repo/module-a/child",))),
            ("b", item("B work", "B goal", ("repo/module-a",))),
        ))
        self.assert_no_change(reverse, lambda: own(reverse, "b", ANTI))

    def test_legacy_holds_even_without_owner(self):
        for state in ("blocked", "review"):
            with self.subTest(state=state):
                b = board(("a", item(state=state)),
                          ("b", item("Other", "Goal", ("repo/module-a/sub",))))
                self.assert_no_change(b, lambda: own(b, "b", ANTI))

    def test_authorize_normalized_target_and_multi_target_atomic(self):
        b = own(board())
        old = copy.deepcopy(b)
        self.assertEqual(authorize_write(b, "a", *LUNA,
                                        [r"Repo\Module-A\./File.lua", "repo/module-a/sub"],
                                        b["rev"]), ["repo/module-a/file.lua", "repo/module-a/sub"])
        self.assertEqual(b, old)
        self.assert_no_change(b, lambda: authorize_write(b, "a", *LUNA,
                              ["repo/module-a/ok", "repo/module-b/denied"], b["rev"]))
        self.assert_no_change(b, lambda: authorize_write(b, "a", *LUNA,
                              ["repo"], b["rev"]))
        self.assert_no_change(b, lambda: authorize_write(b, "a", *LUNA,
                              ["repo/module-a/../module-b"], b["rev"]))
        self.assert_no_change(b, lambda: authorize_write(b, "a", *ANTI,
                              ["repo/module-a/ok"], b["rev"]))
        self.assert_no_change(b, lambda: authorize_write(b, "a", *LUNA,
                              ["repo/module-a/ok"], b["rev"]-1))

    def test_handoff_retired_ticket_cannot_write_or_accept(self):
        b = own(board())
        original = copy.deepcopy(b)
        c = handoff(b, "a", *LUNA, *ANTI, b["rev"],
                    stopped_evidence="old worker stopped verified", checkpoint="checkpoint hash synthetic", now=NOW)
        self.assert_write(b, c, original)
        self.assertEqual(claim_outcome(c, "a", *LUNA), "retired")
        self.assertEqual(claim_outcome(c, "a", *ANTI), "owned")
        self.assert_no_change(c, lambda: authorize_write(c, "a", *LUNA, ["repo/module-a/file"], c["rev"]))
        self.assert_no_change(c, lambda: accept_result(c, "a", *LUNA, ["repo/module-a/file"], c["rev"],
                                                       evidence="late result", now=NOW))
        self.assertEqual(authorize_write(c, "a", *ANTI, ["repo/module-a/file"], c["rev"]), ["repo/module-a/file"])

    def test_handoff_missing_stopped_or_checkpoint(self):
        b = own(board())
        for stopped, checkpoint in (("", "checkpoint"), ("stopped", ""), ("", "")):
            with self.subTest(stopped=stopped, checkpoint=checkpoint):
                self.assert_no_change(b, lambda: handoff(b, "a", *LUNA, *ANTI, b["rev"],
                                      stopped_evidence=stopped, checkpoint=checkpoint, now=NOW))

    def test_block_resume_and_hold(self):
        b = own(board())
        c = transition(b, "a", *LUNA, "blocked", b["rev"], evidence="test blocked", now=NOW)
        self.assertEqual(c["items"]["a"]["state"], "blocked")
        self.assert_no_change(c, lambda: own(c, "c", ANTI))
        self.assert_no_change(c, lambda: authorize_write(c, "a", *LUNA, ["repo/module-a/file"], c["rev"]))
        self.assert_no_change(c, lambda: transition(c, "a", *LUNA, "doing", c["rev"], evidence="", now=NOW))
        d = transition(c, "a", *LUNA, "doing", c["rev"], evidence="blocker cleared in synthetic fixture", now=NOW)
        self.assertEqual(d["items"]["a"]["state"], "doing")

    def test_result_review_independent_done_no_reclaim(self):
        b = own(board())
        c = accept_result(b, "a", *LUNA, ["repo/module-a/file"], b["rev"],
                          evidence="synthetic verified test", now=NOW)
        self.assertEqual(c["items"]["a"]["state"], "review")
        self.assert_no_change(c, lambda: own(c, "c", ANTI))
        for reviewer in (None, "luna", " LUNA "):
            with self.subTest(reviewer=reviewer):
                self.assert_no_change(c, lambda: transition(c, "a", *LUNA, "done", c["rev"],
                                      evidence="review receipt", reviewer=reviewer, now=NOW))
        d = transition(c, "a", *LUNA, "done", c["rev"], evidence="independent review receipt",
                       reviewer="anti", now=NOW)
        self.assertEqual(d["items"]["a"]["state"], "done")
        self.assert_no_change(d, lambda: own(d, "a", XKIRO))
        self.assertEqual(own(d, "c", ANTI)["items"]["c"]["state"], "doing")

    def test_result_targets_all_authorized_and_stale(self):
        b = own(board())
        for actor, targets, rev in (
            (LUNA, ["repo/module-a/one", "repo/module-b/two"], b["rev"]),
            (LUNA, ["repo/module-a/one"], b["rev"]-1),
            (ANTI, ["repo/module-a/one"], b["rev"]),
        ):
            self.assert_no_change(b, lambda: accept_result(b, "a", *actor, targets, rev,
                                                          evidence="fixture", now=NOW))
        self.assert_no_change(b, lambda: accept_result(b, "a", *LUNA,
                              ["repo/module-a/one"], b["rev"], evidence="", now=NOW))

    def test_duplicate_normalized_intent_goal_across_ids(self):
        b = board(("a", item("Fix HUD", "Verify small screen")),
                  ("b", item( "fix  HUD", "VERIFY SMALL SCREEN", ("repo/other",))))
        self.assert_no_change(b, lambda: own(b, "a", LUNA))
        self.assert_no_change(b, lambda: own(b, "b", ANTI))

    def test_done_change_requires_distinct_delta_and_keeps_history(self):
        b = board(("a", item("Fix HUD", "Verify small screen", state="done")),)
        old = copy.deepcopy(b)
        for delta in ("", "   "):
            self.assert_no_change(b, lambda: add_change(b, "b", "a", "Fix HUD next revision", "Verify landscape",
                                  ["repo/module-a"], ["a"], "synthetic", delta, b["rev"], now=NOW))
        new = add_change(b, "b", "a", "Fix HUD next revision", "Verify landscape",
                         ["repo/module-a"], ["a"], "synthetic", "new landscape test and fix", b["rev"], now=NOW)
        self.assert_write(b, new, old)
        self.assertEqual(new["items"]["a"], old["items"]["a"])
        self.assertEqual(new["items"]["b"]["state"], "ready")
        self.assertEqual(own(new, "b", ANTI)["items"]["b"]["state"], "doing")
        self.assert_no_change(new, lambda: add_change(new, "c", "b", "New task", "New goal",
                              ["repo/c"], [], "synthetic", "new change", new["rev"], now=NOW))

    def test_direct_doing_done_rejected(self):
        b = own(board())
        self.assert_no_change(b, lambda: transition(b, "a", *LUNA, "done", b["rev"],
                              evidence="unreviewed", reviewer="anti", now=NOW))

    def test_board_cas_concurrent_disjoint_fresh_revision(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "board.json"
            path.write_text(json.dumps(board()), encoding="utf-8")
            original, sha = read_board(path)
            self.assertEqual(sha, hashlib.sha256(path.read_bytes()).hexdigest())
            barrier = threading.Barrier(2)
            results = []
            lock = threading.Lock()

            def worker(task, actor):
                try:
                    barrier.wait(timeout=5)
                    applied = apply_board(path, sha, original["rev"], lambda b: own(b, task, actor))
                    value = (task, True, applied["rev"])
                except TaskError:
                    value = (task, False, None)
                except BaseException as e:  # surface unexpected thread errors
                    value = (task, "ERROR", repr(e))
                with lock:
                    results.append(value)

            threads = [threading.Thread(target=worker, args=("a", LUNA)),
                       threading.Thread(target=worker, args=("b", ANTI))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
                self.assertFalse(t.is_alive(), "concurrent writer hung")
            self.assertEqual(len(results), 2)
            self.assertNotIn("ERROR", [x[1] for x in results], results)
            self.assertEqual(sum(x[1] is True for x in results), 1, results)
            fresh, fresh_sha = read_board(path)
            self.assertEqual(fresh["rev"], original["rev"]+1)
            lost = next(x[0] for x in results if not x[1])
            actor = LUNA if lost == "a" else ANTI
            recovered = apply_board(path, fresh_sha, fresh["rev"], lambda b: own(b, lost, actor))
            self.assertEqual(recovered["rev"], original["rev"]+2)
            self.assertEqual(recovered["items"]["a"]["state"], "doing")
            self.assertEqual(recovered["items"]["b"]["state"], "doing")

    def test_live_writer_lock_no_steal(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "board.json"
            path.write_text(json.dumps(board()), encoding="utf-8")
            b, sha = read_board(path)
            before = path.read_bytes()
            entered, release = threading.Event(), threading.Event()
            result = []
            def operation(x):
                entered.set()
                if not release.wait(5):
                    raise TaskError("test synchronization timeout")
                return own(x)
            def writer():
                try:
                    result.append(apply_board(path, sha, b["rev"], operation))
                except BaseException as exc:
                    result.append(exc)
            t = threading.Thread(target=writer)
            t.start()
            try:
                self.assertTrue(entered.wait(5), "first writer never entered")
                with self.assertRaises(TaskError):
                    apply_board(path, sha, b["rev"], lambda x: own(x, "b", ANTI))
                self.assertEqual(path.read_bytes(), before, "second writer changed locked board")
            finally:
                release.set()
                t.join(10)
            self.assertFalse(t.is_alive())
            self.assertEqual(len(result), 1)
            self.assertIsInstance(result[0], dict)
            self.assertEqual(result[0]["rev"], b["rev"]+1)

    def test_duplicate_intent_or_goal_individually_and_accents(self):
        for intent, goal in (("Fix  HUD", "Different goal"), ("Different intent", "KIỂM TRA HUD")):
            b = board(("a", item("FIX HUD", "kiem tra hud")),
                      ("b", item(intent, goal, ("repo/other",))))
            self.assert_no_change(b, lambda: own(b, "a", LUNA))

    def test_retired_ticket_cannot_be_reused_elsewhere(self):
        b = own(board())
        c = handoff(b, "a", *LUNA, *ANTI, b["rev"],
                    stopped_evidence="old worker stopped verified", checkpoint="checkpoint", now=NOW)
        self.assert_no_change(c, lambda: claim(c, "b", "xkiro", "new-session", LUNA[2], c["rev"], now=NOW))

    def test_board_sha_rev_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "board.json"
            path.write_text(json.dumps(board()), encoding="utf-8")
            initial_bytes = path.read_bytes()
            b, sha = read_board(path)
            with self.assertRaises(TaskError):
                apply_board(path, "0"*64, b["rev"], lambda x: own(x))
            with self.assertRaises(TaskError):
                apply_board(path, sha, b["rev"]+1, lambda x: own(x))
            self.assertEqual(path.read_bytes(), initial_bytes)
            def explode(x):
                x["items"]["a"]["state"] = "doing"  # mutate only operation's local copy
                raise TaskError("synthetic failure after partial mutation")
            with self.assertRaises(TaskError):
                apply_board(path, sha, b["rev"], explode)
            self.assertEqual(path.read_bytes(), initial_bytes)
            result = apply_board(path, sha, b["rev"], lambda x: own(x))
            self.assertEqual(result["rev"], b["rev"]+1)

    def test_uncertain_successful_commit_reconcile_no_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "board.json"
            path.write_text(json.dumps(board()), encoding="utf-8")
            before, sha = read_board(path)
            def commit_then_timeout():
                apply_board(path, sha, before["rev"], lambda b: own(b))
                raise TimeoutError("synthetic caller lost acknowledgement after commit")
            with self.assertRaises(TimeoutError):
                commit_then_timeout()
            fresh, fresh_sha = read_board(path)
            self.assertEqual(claim_outcome(fresh, "a", *LUNA), "owned")
            self.assertEqual(fresh["rev"], before["rev"]+1)
            saved_bytes = path.read_bytes()
            with self.assertRaises(TaskError):
                apply_board(path, fresh_sha, fresh["rev"], lambda b: own(b))
            self.assertEqual(path.read_bytes(), saved_bytes)

    def test_read_board_invalid_rev(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "board.json"
            path.write_text(json.dumps({"rev":0, "items":{}}), encoding="utf-8")
            with self.assertRaises(TaskError):
                read_board(path)


class IntegratorRegression(unittest.TestCase):
    def test_protected_scope_and_broad_parent(self):
        b=own(board(("a",item(writes=("repo",))),))
        for x in ("repo/.git/config","repo/.codex/auth.json","repo/.aws/credentials",
                  "repo/.env.local","repo/sub/.ssh/id_rsa","repo/Auth.json"):
            with self.subTest(x=x), self.assertRaises(TaskError):
                authorize_write(b,"a",*LUNA,[x],b["rev"])
        self.assertEqual(authorize_write(b,"a",*LUNA,["repo/.github/workflows/test.yml","repo/.gitignore"],b["rev"]),
                         ["repo/.github/workflows/test.yml","repo/.gitignore"])

    def test_malformed_json_and_unsafe_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"board.json"
            for raw in ('{"rev":1,"rev":2,"items":{}}','{"rev":NaN,"items":{}}','{"rev":true,"items":{}}'):
                p.write_text(raw,encoding="utf8")
                with self.assertRaises(TaskError): read_board(p)
        b=own(board())
        for bad in ("not-a-time","2026-12-25T13:17:00"):
            with self.assertRaises(TaskError):
                accept_result(b,"a",*LUNA,["repo/module-a/x"],b["rev"],evidence="fixture",now=bad)
        with self.assertRaises(TaskError):
            accept_result(b,"a",*LUNA,["repo/module-a/x"],b["rev"],
                          evidence="password="+"q"*20,now=NOW)

    def test_two_independent_cli_processes_claim_same_task(self):
        import subprocess,sys
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"board.json"
            p.write_text(json.dumps(board()),encoding="utf8")
            b,sha=read_board(p)
            file=pathlib.Path(__file__).resolve().parents[1]/"scripts"/"core"/"tasks.py"
            common=[sys.executable,"-B",str(file),str(p),"claim","a"]
            flags=["--rev",str(b["rev"]),"--sha",sha,"--now",NOW]
            processes=[subprocess.Popen(common+list(actor)+flags,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                       for actor in (LUNA,ANTI)]
            results=[(proc.communicate(timeout=10),proc.returncode) for proc in processes]
            self.assertEqual(sum(rc==0 for _,rc in results),1,results)
            after,newsha=read_board(p)
            self.assertEqual(after["rev"],b["rev"]+1)
            self.assertNotEqual(newsha,sha)
            self.assertEqual(sum(claim_outcome(after,"a",*actor)=="owned" for actor in (LUNA,ANTI)),1)
            self.assertFalse(p.with_name(p.name+".lock").exists())

    def test_lost_lock_and_noncooperative_edit_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"board.json"
            p.write_text(json.dumps(board()),encoding="utf8")
            before=p.read_bytes();b,sha=read_board(p)
            lock=p.with_name(p.name+".lock")
            moved=p.with_name(p.name+".old-lock")
            def replace_lock(x):
                lock.rename(moved)
                lock.write_text("new writer marker")
                return own(x)
            with self.assertRaises(TaskError):apply_board(p,sha,b["rev"],replace_lock)
            self.assertEqual(p.read_bytes(),before)
            self.assertEqual(lock.read_text(),"new writer marker")
            lock.unlink();moved.unlink()
            def foreign_write(x):
                p.write_bytes(before+b"\n")
                return own(x)
            with self.assertRaises(TaskError):apply_board(p,sha,b["rev"],foreign_write)
            self.assertEqual(p.read_bytes(),before+b"\n")


class ReviewFindingRegression(unittest.TestCase):
    def test_reject_goals_and_deltas_from_any_ancestor(self):
        a=board(("a",item("goal-series","Old goal",state="done")),)
        b=add_change(a,"b","a","goal-series","New goal",["repo/module-a"],["a"],"fixture","new delta",a["rev"],now=NOW)
        b=own(b,"b",ANTI)
        b=accept_result(b,"b",*ANTI,["repo/module-a/file"],b["rev"],evidence="fixture",now=NOW)
        b=transition(b,"b",*ANTI,"done",b["rev"],reviewer="other-reviewer",evidence="reviewed",now=NOW)
        for goal,delta in (("old GOAL","future delta"),("third goal","old goal"),("third goal","new delta")):
            with self.subTest(goal=goal,delta=delta),self.assertRaises(TaskError):
                add_change(b,"c","b","goal-series",goal,["repo/module-a"],["b"],"fixture",delta,b["rev"],now=NOW)
        c=add_change(b,"c","b","goal-series","Third goal",["repo/module-a"],["b"],"fixture","third new delta",b["rev"],now=NOW)
        self.assertEqual(own(c,"c",XKIRO)["items"]["c"]["state"],"doing")

    def test_reopen_review_clears_old_receipt_and_requires_current_accept(self):
        b=own(board())
        c=accept_result(b,"a",*LUNA,["repo/module-a/old"],b["rev"],evidence="old",now=NOW)
        d=transition(c,"a",*LUNA,"doing",c["rev"],evidence="fix returned",now=NOW)
        self.assertIsNone(d["items"]["a"].get("result_targets"))
        with self.assertRaises(TaskError):
            transition(d,"a",*LUNA,"review",d["rev"],evidence="no fresh receipt",now=NOW)
        e=accept_result(d,"a",*LUNA,["repo/module-a/new"],d["rev"],evidence="new",now=NOW)
        f=transition(e,"a",*LUNA,"done",e["rev"],reviewer="independent",evidence="verified new",now=NOW)
        self.assertEqual(f["items"]["a"]["result_targets"],["repo/module-a/new"])
        self.assertEqual(f["items"]["a"]["result_rev"],e["rev"])

    def test_handoff_new_session_required_and_invalidates_review_receipt(self):
        b=own(board())
        r=accept_result(b,"a",*LUNA,["repo/module-a/old"],b["rev"],evidence="old",now=NOW)
        with self.assertRaises(TaskError):
            handoff(r,"a",*LUNA,"luna",LUNA[1],"new-ticket",r["rev"],stopped_evidence="old stopped",
                    checkpoint="checkpoint",now=NOW)
        h=handoff(r,"a",*LUNA,*ANTI,r["rev"],stopped_evidence="old stopped",checkpoint="checkpoint",now=NOW)
        self.assertEqual(h["items"]["a"]["state"],"review")
        self.assertIsNone(h["items"]["a"]["result_ticket"])
        with self.assertRaises(TaskError):
            transition(h,"a",*ANTI,"done",h["rev"],reviewer="independent",evidence="old receipt",now=NOW)
        resumed=transition(h,"a",*ANTI,"doing",h["rev"],evidence="verify handoff",now=NOW)
        accepted=accept_result(resumed,"a",*ANTI,["repo/module-a/new"],resumed["rev"],evidence="new",now=NOW)
        self.assertEqual(accepted["items"]["a"]["result_ticket"],ANTI[2])

    def test_lock_marker_mutation_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"board.json"
            p.write_text(json.dumps(board()),encoding="utf8")
            before=p.read_bytes();b,sha=read_board(p)
            lock=p.with_name(p.name+".lock")
            def corrupt(x):
                lock.write_text("changed marker")
                return own(x)
            with self.assertRaises(TaskError):apply_board(p,sha,b["rev"],corrupt)
            self.assertEqual(p.read_bytes(),before)
            self.assertEqual(lock.read_text(),"changed marker")


if __name__ == "__main__":
    unittest.main()
