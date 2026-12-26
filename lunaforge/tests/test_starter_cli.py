"""End-to-end fixture tests for the portable command-line interface."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI=Path(__file__).resolve().parents[1]/"scripts"/"lunaforge.py"

def call(*args, ok=True):
    p=subprocess.run([sys.executable,"-B",str(CLI),*map(str,args)],
                     capture_output=True,text=True,timeout=15)
    if ok:
        if p.returncode:raise AssertionError(p.stderr)
        return json.loads(p.stdout)
    if not p.returncode:raise AssertionError("Expected refusal")
    return p.stderr

class StarterTests(unittest.TestCase):
    def test_clean_init_and_duplicate_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            self.assertEqual(call("init",root, "--id","fixture")["status"],"INITIALIZED")
            first=(root/".lunaforge"/"board.json").read_bytes()
            call("init",root,"--id","other",ok=False)
            self.assertEqual((root/".lunaforge"/"board.json").read_bytes(),first)
            self.assertEqual(call("status",root)["items"],{})
            self.assertEqual(call("plan",root)["selected"],[])
            self.assertEqual(call("route",root,"--task","unready")["decision"],"HOLD")
    def test_claim_input_and_reviewed_planning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();call("init",root,"--id","fixture")
            current=call("status",root)
            args=("add",root,"--id","doc","--intent","document","--goal","write project setup",
                  "--origin","example","--writes","docs","--rev",current["rev"],"--sha",current["sha256"])
            self.assertEqual(call(*args)["status"],"ADDED")
            self.assertIn("Stale board",call(*args,ok=False))
            packet={"project_id":"fixture","task_id":"doc","risk":"low","read_only":False,
                    "requires_codex":False,"capability":"documentation","acceptance_scope":"source",
                    "reads":[],"acceptance":["verified guide"],"next_validation":["verify example"],
                    "requirement_ids":[],"targets":["docs/setup.md"]}
            folder=root/".lunaforge"
            (folder/"packets.json").write_text(json.dumps([packet]),encoding="utf-8")
            call("plan",root,ok=False)
            hashes=call("contracts",root)["candidate_contract_hashes"]
            # The test explicitly approves the known fixture only.
            (folder/"reviewed-contracts.json").write_text(json.dumps(hashes),encoding="utf-8")
            self.assertEqual(call("plan",root)["selected"][0]["task_id"],"doc")
            self.assertEqual(call("route",root,"--task","doc")["decision"],"HOLD")
            packet["targets"]=["other/invalid"]
            (folder/"packets.json").write_text(json.dumps([packet]),encoding="utf-8")
            call("plan",root,ok=False)
    def test_demo_no_external_actions(self):
        d=call("demo");self.assertEqual(d["status"],"PASS")
        self.assertEqual(d["external_requests"],0);self.assertFalse(d["external_dispatch"])

    def test_integrity_rejects_nested_manifest_and_tampered_core_before_import(self):
        import shutil
        source=CLI.parents[1]
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)/"lunaforge";shutil.copytree(source,dest)
            runner=dest/"scripts"/"lunaforge.py"
            nested=dest/"assets"/"MANIFEST.json";nested.write_text("{}")
            p=subprocess.run([sys.executable,"-B",str(runner),"verify"],capture_output=True,text=True,timeout=10)
            self.assertNotEqual(p.returncode,0);self.assertIn("file list changed",p.stderr)
            nested.unlink()
            core=dest/"scripts"/"core"/"tasks.py"
            core.write_text(core.read_text()+"\nraise RuntimeError('TAMPERED_FIXTURE_IMPORTED')\n")
            for action in ("verify","demo"):
                p=subprocess.run([sys.executable,"-B",str(runner),action],capture_output=True,text=True,timeout=10)
                self.assertNotEqual(p.returncode,0);self.assertIn("Integrity mismatch",p.stderr)
                self.assertNotIn("TAMPERED_FIXTURE_IMPORTED",p.stderr)

    def test_duplicate_json_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();call("init",root,"--id","fixture")
            (root/".lunaforge"/"requirements.json").write_text('{"rev":1,"rev":2,"project_id":"fixture","requirements":{}}')
            self.assertIn("Duplicate JSON key",call("plan",root,ok=False))
