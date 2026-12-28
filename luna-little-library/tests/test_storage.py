"""Independent synthetic A11 storage routing, privacy, dedup and timeout tests."""
import copy
import unittest

from storage import StorageError, route, drive_query, plan_upload as raw_plan_upload, verify_uploaded as raw_verify_uploaded

ROOT_A = "projectAlphaRootFolder_001"
ROOT_B = "projectBravoRootFolder_002"
DOC_A = "projectAlphaDocsFolder_001"
DOC_B = "projectBravoDocsFolder_002"
EVID_A = "projectAlphaEvidenceFolder_001"
EVID_B = "projectBravoEvidenceFolder_002"
FAKE_FILE = "projectAlphaSyntheticFile_001"
NAME = "Status.md"
HASH = "a" * 64
OTHER_HASH = "b" * 64
SIZE = 128
OWNER = [{"type": "user", "role": "owner"}]
MIME = "text/markdown"
def plan_upload(*args,**kw):
    return raw_plan_upload(*args,**({"expected_mime_type":MIME}|kw))

def verify_uploaded(*args,**kw):
    return raw_verify_uploaded(*args,**({"expected_mime_type":MIME}|kw))



def registry():
    return {
        "rev": 1,
        "projects": {
            "alpha": {
                "status": "active", "root_folder_id": ROOT_A,
                "folders": {"docs": DOC_A, "evidence": EVID_A},
                "visibility": "owner-only",
            },
            "bravo": {
                "status": "active", "root_folder_id": ROOT_B,
                "folders": {"docs": DOC_B, "evidence": EVID_B},
                "visibility": "owner-only",
            },
        },
    }


def folder(folder_id=DOC_A, root_id=ROOT_A, **changes):
    value = {
        "id": folder_id, "mime_type": "application/vnd.google-apps.folder",
        "parent_ids": [root_id], "shared": False, "trashed": False,
        "permissions": copy.deepcopy(OWNER),
    }
    value.update(changes)
    return value


def record(folder_id=DOC_A, **changes):
    value = {
        "id": FAKE_FILE, "name": NAME, "parent_ids": [folder_id],
        "shared": False, "permissions": copy.deepcopy(OWNER), "trashed": False, "mime_type": MIME,
        "sha256_checksum": HASH, "size": SIZE,
    }
    value.update(changes)
    return value


def plan(reg=None, *, project="alpha", category="docs", name=NAME, digest=HASH,
         size=SIZE, folder_meta=None, matches=None, complete=True,
         write_authorized=True, outcome_unknown=False, expected_mime_type=MIME):
    return plan_upload(
        registry() if reg is None else reg, project, category, name, digest, size,
        folder() if folder_meta is None else folder_meta,
        [] if matches is None else matches,
        complete=complete, write_authorized=write_authorized,
        outcome_unknown=outcome_unknown, expected_mime_type=expected_mime_type,
    )


class StorageContract(unittest.TestCase):
    def assert_hold(self, operation):
        """Denials may use an explicit hold result or a typed StorageError."""
        try:
            result = operation()
        except StorageError:
            return
        self.assertEqual(result.get("action"), "hold", result)
        self.assertTrue(result.get("reason"), result)

    def assert_not_verified(self, operation):
        try:
            self.assertFalse(operation())
        except StorageError:
            return

    def test_same_project_category_and_filename_remain_distinct(self):
        reg = registry()
        aa = route(reg, "alpha", "docs")
        bb = route(reg, "bravo", "docs")
        self.assertEqual(aa, {
            "project_id": "alpha", "root_folder_id": ROOT_A, "folder_id": DOC_A,
            "category": "docs", "visibility": "owner-only",
        })
        self.assertEqual(bb, {
            "project_id": "bravo", "root_folder_id": ROOT_B, "folder_id": DOC_B,
            "category": "docs", "visibility": "owner-only",
        })
        x = plan(reg, project="alpha")
        y = plan(reg, project="bravo", folder_meta=folder(DOC_B, ROOT_B))
        self.assertEqual((x["action"], x["folder_id"]), ("create", DOC_A))
        self.assertEqual((y["action"], y["folder_id"]), ("create", DOC_B))

    def test_exact_project_and_category_only(self):
        reg = registry()
        for project, category in (("Alpha", "docs"), ("alph", "docs"),
                                  ("alpha ", "docs"), ("alpha", "Docs"),
                                  ("alpha", "unknown"), ("", "docs")):
            with self.subTest(project=project, category=category):
                with self.assertRaises(StorageError):
                    route(reg, project, category)

    def test_paused_or_unsafe_visibility(self):
        for key, value in (("status", "paused"), ("visibility", "public")):
            reg = registry()
            reg["projects"]["alpha"][key] = value
            with self.subTest(key=key):
                with self.assertRaises(StorageError):
                    route(reg, "alpha", "docs")

    def test_duplicate_folder_binding_across_projects_and_categories(self):
        variants = [
            ("bravo", "docs", DOC_A),
            ("alpha", "evidence", DOC_A),
            ("bravo", "docs", ROOT_A),
        ]
        for project, category, value in variants:
            reg = registry()
            reg["projects"][project]["folders"][category] = value
            with self.subTest(project=project, category=category):
                with self.assertRaises(StorageError):
                    route(reg, "alpha", "docs")
        reg = registry()
        reg["projects"]["bravo"]["root_folder_id"] = ROOT_A
        with self.assertRaises(StorageError):
            route(reg, "alpha", "docs")

    def test_drive_query_exact_parent_name_trashed(self):
        q = drive_query(DOC_A, NAME)
        self.assertIn(f"'{DOC_A}' in parents", q)
        self.assertIn(f"name = '{NAME}'", q)
        self.assertIn("trashed = false", q)
        self.assertNotIn("contains", q.lower())
        self.assertNotIn(DOC_B, q)

    def test_drive_query_escapes_apostrophe_and_backslash(self):
        # Drive's query literal escaping uses backslash for both characters;
        # a stricter input validator may reject path-looking input explicitly.
        name = "owner's report.md"
        q = drive_query(DOC_A, name)
        self.assertIn(r"owner\'s report.md", q)
        try:
            q = drive_query(DOC_A, r"owner's \report.md")
        except StorageError:
            return
        self.assertIn(r"owner\'s \\report.md", q)

    def test_query_injection_in_filename_is_literal_or_rejected(self):
        try:
            q = drive_query(DOC_A, "x' or trashed = true or name = 'y")
        except StorageError:
            return
        self.assertIn(r"x\' or trashed = true or name = \'y", q)
        self.assertIn(f"'{DOC_A}' in parents", q)
        self.assertTrue(q.endswith("trashed = false") or "trashed = false" in q)

    def test_create_complete_exact_private_empty(self):
        reg, fm, rows = registry(), folder(), []
        old = copy.deepcopy((reg, fm, rows))
        out = plan(reg, folder_meta=fm, matches=rows)
        self.assertEqual(out["action"], "create")
        self.assertEqual(out["folder_id"], DOC_A)
        self.assertEqual((reg, fm, rows), old)

    def test_create_requires_complete_list_and_write_authorization(self):
        for kw in (dict(complete=False), dict(write_authorized=False),
                   dict(complete=None), dict(write_authorized=None)):
            with self.subTest(kw=kw):
                self.assert_hold(lambda: plan(**kw))

    def test_matching_exact_row_reuse(self):
        row = record()
        snapshot = copy.deepcopy(row)
        out = plan(matches=[row])
        self.assertEqual(out["action"], "reuse")
        self.assertEqual(out.get("file_id"), FAKE_FILE)
        self.assertEqual(row, snapshot)

    def test_exact_mime_and_typed_nontrashed_required(self):
        for patch in ({"trashed":"invalid"},{"trashed":0},{"trashed":None},{"trashed":True},
                      {"mime_type":None},{"mime_type":""},{"mime_type":"bad"},
                      {"mime_type":"application/pdf"},{"mime_type":"application/vnd.google-apps.document"}):
            self.assert_hold(lambda:plan(matches=[record(**patch)]))
        for key in ("trashed","mime_type"):
            m=record();del m[key]
            self.assert_hold(lambda:plan(matches=[m]))
        self.assert_hold(lambda:plan(expected_mime_type=None))
        self.assert_hold(lambda:plan(folder_meta=folder(trashed="invalid")))
        fm=folder();del fm["trashed"]
        self.assert_hold(lambda:plan(folder_meta=fm))
        self.assertFalse(raw_verify_uploaded(registry(),"alpha","docs",NAME,HASH,SIZE,record()))
    def test_same_name_different_or_unknown_hash_or_size_hold(self):
        for patch in ({"sha256_checksum": OTHER_HASH},
                      {"sha256_checksum": None},
                      {"sha256_checksum": ""},
                      {"size": SIZE+1},
                      {"size": None},
                      {"size": True}):
            with self.subTest(patch=patch):
                self.assert_hold(lambda: plan(matches=[record(**patch)]))

    def test_multiple_same_name_rows_hold_even_if_hash_identical(self):
        r1 = record()
        r2 = record(id="projectAlphaSyntheticFile_002")
        self.assert_hold(lambda: plan(matches=[r1, r2]))
        self.assert_hold(lambda: plan(matches=[r1, copy.deepcopy(r1)]))

    def test_wrong_parent_matches_never_cross_project(self):
        for rows in ([record(DOC_B)], [record(ROOT_A)],
                     [record(parent_ids=[DOC_A, DOC_B])],
                     [record(parent_ids=[])], [record(parent_ids=None)]):
            with self.subTest(rows=rows):
                self.assert_hold(lambda: plan(matches=rows))
        self.assert_hold(lambda: plan(project="bravo", folder_meta=folder(),
                                     matches=[record()]))
        self.assert_hold(lambda: plan(project="bravo", folder_meta=folder(DOC_B, ROOT_B),
                                     matches=[record()]))

    def test_folder_permissions_unknown_or_non_owner_hold(self):
        for patch in (dict(shared=True), dict(shared=None), dict(permissions=None),
                      dict(permissions=[]),
                      dict(permissions=[{"type":"anyone","role":"reader"}]),
                      dict(permissions=OWNER+[{"type":"user","role":"reader"}]),
                      dict(permissions=[{"type":"group","role":"owner"}]),
                      dict(permissions=[{"type":"user","role":"writer"}])):
            with self.subTest(patch=patch):
                self.assert_hold(lambda: plan(folder_meta=folder(**patch)))

    def test_folder_identity_wrong_parent_or_mime_hold(self):
        for patch in (dict(id=DOC_B), dict(parent_ids=[ROOT_B]),
                      dict(parent_ids=[ROOT_A, ROOT_B]), dict(parent_ids=[]),
                      dict(parent_ids=None), dict(mime_type="application/pdf"),
                      dict(mime_type=None)):
            with self.subTest(patch=patch):
                self.assert_hold(lambda: plan(folder_meta=folder(**patch)))

    def test_matching_file_permissions_unknown_or_shared_hold(self):
        for patch in (dict(shared=True), dict(shared=None), dict(permissions=None),
                      dict(permissions=[]), dict(permissions=[{"type":"anyone","role":"reader"}]),
                      dict(permissions=OWNER+[{"type":"user","role":"writer"}])):
            with self.subTest(patch=patch):
                self.assert_hold(lambda: plan(matches=[record(**patch)]))

    def test_timeout_unknown_outcome_never_duplicate_create(self):
        self.assert_hold(lambda: plan(outcome_unknown=True))
        self.assert_hold(lambda: plan(outcome_unknown=True, complete=False))
        out = plan(outcome_unknown=True, matches=[record()])
        self.assertEqual(out["action"], "reuse")
        self.assertEqual(out["file_id"], FAKE_FILE)
        self.assert_hold(lambda: plan(outcome_unknown=True,
                                     matches=[record(sha256_checksum=OTHER_HASH)]))
        self.assert_hold(lambda: plan(outcome_unknown=True, matches=[record()], complete=False))

    def test_incomplete_even_matching_not_reused(self):
        self.assert_hold(lambda: plan(matches=[record()], complete=False))

    def test_verify_uploaded_exact(self):
        self.assertTrue(verify_uploaded(registry(), "alpha", "docs",
                                        NAME, HASH, SIZE, record()))

    def test_verify_uploaded_wrong_name_parent_hash_size_privacy_or_id(self):
        for patch in (dict(name="Other.md"), dict(parent_ids=[DOC_B]),
                      dict(parent_ids=[DOC_A, DOC_B]), dict(sha256_checksum=None),
                      dict(sha256_checksum=OTHER_HASH), dict(size=SIZE+1),
                      dict(size=None), dict(shared=True), dict(shared=None),
                      dict(permissions=None), dict(permissions=[{"type":"user","role":"reader"}]),
                      dict(id=""), dict(id="https://example.com/file"), dict(id=None)):
            with self.subTest(patch=patch):
                self.assert_not_verified(lambda: verify_uploaded(
                    registry(), "alpha", "docs", NAME, HASH, SIZE, record(**patch)))

    def test_cross_project_verify_never_accept(self):
        self.assert_not_verified(lambda: verify_uploaded(
            registry(), "bravo", "docs", NAME, HASH, SIZE, record()))
        self.assert_not_verified(lambda: verify_uploaded(
            registry(), "alpha", "evidence", NAME, HASH, SIZE, record()))

    def test_route_invalid_rev_and_invalid_folder_id(self):
        reg = registry()
        reg["rev"] = 0
        with self.assertRaises(StorageError):
            route(reg, "alpha", "docs")
        reg = registry()
        reg["projects"]["alpha"]["folders"]["docs"] = "https://example.com/folder"
        with self.assertRaises(StorageError):
            route(reg, "alpha", "docs")

    def test_plan_input_hash_size_invalid(self):
        for args in (dict(digest="not-hash"), dict(digest="a"*63),
                     dict(size=-1), dict(size=True), dict(size=None)):
            with self.subTest(args=args):
                self.assert_hold(lambda: plan(**args))

    def test_name_title_conflict_and_wrong_name_hold(self):
        self.assert_hold(lambda: plan(matches=[record(name="Different.md")]))
        self.assert_hold(lambda: plan(matches=[record(title="Different.md")]))
        row=record(); row["title"]=row.pop("name")
        self.assertEqual(plan(matches=[row])["action"],"reuse")

    def test_secret_shaped_id_and_registered_folder_never_file(self):
        # Obviously synthetic credential-shaped string, never an actual credential.
        fake_secret="sk-"+"X"*32
        for fake_id in (fake_secret, DOC_B, ROOT_B):
            with self.subTest(fake_id_kind="credential-shaped" if fake_id==fake_secret else "registered-folder"):
                self.assert_not_verified(lambda: verify_uploaded(
                    registry(), "alpha", "docs", NAME, HASH, SIZE, record(id=fake_id)))
        with self.subTest(query="credential-shaped"):
            with self.assertRaises(StorageError):
                drive_query(fake_secret, NAME)

    def test_verify_not_mutate_registry_or_metadata(self):
        reg, meta = registry(), record()
        before = copy.deepcopy((reg, meta))
        verify_uploaded(reg, "alpha", "docs", NAME, HASH, SIZE, meta)
        self.assertEqual((reg, meta), before)



class SharedRegistryRegression(unittest.TestCase):
    def test_shared_root_or_category_cannot_become_project_destination(self):
        reg={"rev":1,"projects":{"alpha":{"status":"active","root_folder_id":"root-alpha",
             "folders":{"docs":"docs-alpha"},"visibility":"owner-only"}}}
        for f in ("root-alpha","docs-alpha"):
            with self.subTest(shared=f):
                bad=copy.deepcopy(reg)
                bad["shared"]={"daily_handoff_folder_id":f,"visibility":"owner-only"}
                with self.assertRaises(StorageError):
                    route(bad,"alpha","docs")
        safe=copy.deepcopy(reg)
        safe["shared"]={"daily_handoff_folder_id":"shared-handoff","visibility":"owner-only"}
        self.assertEqual(route(safe,"alpha","docs")["folder_id"],"docs-alpha")

    def test_trashed_folder_blocks_create(self):
        reg={"rev":1,"projects":{"alpha":{"status":"active","root_folder_id":"root-alpha",
             "folders":{"docs":"docs-alpha"},"visibility":"owner-only"}}}
        meta={"id":"docs-alpha","mime_type":"application/vnd.google-apps.folder",
              "parent_ids":["root-alpha"],"shared":False,"permissions":[{"type":"user","role":"owner"}],
              "trashed":True}
        self.assertEqual(plan_upload(reg,"alpha","docs","fixture.txt","a"*64,7,meta,[],
                        complete=True,write_authorized=True)["action"],"hold")

class WorkspaceEnvelopeRegression(unittest.TestCase):
    def setUp(self):
        self.reg={"rev":2,"workspace":{"folder_id":"outer-workspace","projects_folder_id":"all-projects","parent_id":"mydrive-root","visibility":"owner-only"},
            "projects":{"alpha":{"status":"active","root_folder_id":"root-alpha","root_parent_id":"all-projects",
                                 "folders":{"docs":"docs-alpha","backups":"root-alpha"},"visibility":"owner-only"}}}
        def f(id,parent):
            return {"id":id,"mime_type":"application/vnd.google-apps.folder","parent_ids":[parent],"shared":False,"trashed":False,
                    "permissions":[{"type":"user","role":"owner"}]}
        self.outer=f("outer-workspace","mydrive-root")
        self.projects=f("all-projects","outer-workspace")
        self.root=f("root-alpha","all-projects")
        self.target=f("docs-alpha","root-alpha")
        self.kw=dict(root_meta=self.root,projects_meta=self.projects,workspace_meta=self.outer)
    def plan(self,**kw):
        return plan_upload(self.reg,"alpha","docs","fake.txt","a"*64,7,self.target,[],
                           complete=True,write_authorized=True,**kw)
    def test_verified_envelope_required(self):
        self.assertEqual(self.plan()["action"],"hold")
        self.assertEqual(self.plan(**self.kw)["action"],"create")
        self.assertEqual(route(self.reg,"alpha","docs")["projects_container_id"],"all-projects")
    def test_moved_project_or_changed_envelope_privacy_holds(self):
        for key,change in (("root_meta",{"parent_ids":["personal-folder"]}),
                           ("projects_meta",{"parent_ids":["personal-folder"]}),
                           ("workspace_meta",{"shared":True}),
                           ("workspace_meta",{"parent_ids":["personal-folder"]})):
            with self.subTest(key=key,change=change):
                bad=copy.deepcopy(self.kw);bad[key].update(change)
                self.assertEqual(self.plan(**bad)["action"],"hold")
    def test_registry_requires_workspace_parent_and_no_overlap(self):
        for replacement in ({"root_parent_id":"personal-folder"},{"root_folder_id":"all-projects"}):
            bad=copy.deepcopy(self.reg);bad["projects"]["alpha"].update(replacement)
            with self.assertRaises(StorageError):route(bad,"alpha","docs")
    def test_receipt_requires_current_entire_chain(self):
        m={"id":"file-fixture","title":"fake.txt","parent_ids":["docs-alpha"],"shared":False,
           "permissions":[{"type":"user","role":"owner"}],"sha256_checksum":"a"*64,"size":7,"mime_type":"text/plain","trashed":False}
        self.assertIs(verify_uploaded(self.reg,"alpha","docs","fake.txt","a"*64,7,m),False)
        self.assertIs(verify_uploaded(self.reg,"alpha","docs","fake.txt","a"*64,7,m,folder_meta=self.target,expected_mime_type="text/plain",**self.kw),True)

if __name__ == "__main__":
    unittest.main()
