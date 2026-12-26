"""Independent synthetic contract for metadata-only resource index and cache."""
import copy
import unittest

from resource_index import validate, search, authorize, duplicates, apply_delta, Cache

NOW = "2026-12-25T14:20:00Z"
LATER = "2026-12-25T14:21:00Z"
REF = "a" * 40
REF2 = "b" * 40
HASH = "a" * 64
HASH2 = "b" * 64
SAMPLE_REPO = "fixture-owner/sample-game"
OTHER_REPO = "fixture-owner/other-game"
MEM_REPO = "fixture-owner/ai-memory"
SAMPLE_ROOT = "sample-root-fixture"
SAMPLE_DOCS = "sample-docs-fixture"
SAMPLE_BUILDS = "sample-builds-fixture"
OTHER_DOCS = "other-docs-fixture"
SHARED_SKILLS = "shared-skills-fixture"
SHARED_RESOURCES = "shared-resources-fixture"
SHARED_TEMPLATES = "shared-templates-fixture"


def registry():
    return {
        "rev": 2,
        "workspace": {"folder_id":"fixture-workspace","projects_folder_id":"fixture-projects",
                      "parent_id":"fixture-mydrive","visibility":"owner-only"},
        "projects": {
            "sample": {
                "status":"active","repository":SAMPLE_REPO,"root_folder_id":SAMPLE_ROOT,
                "root_parent_id":"fixture-projects","visibility":"owner-only",
                "folders":{"assets":"sample-assets-fixture","documents":SAMPLE_DOCS,
                           "test-results":"sample-tests-fixture","builds":SAMPLE_BUILDS,
                           "deliverables":"sample-deliverables-fixture","backups":"sample-backups-fixture"},
            },
            "other": {
                "status":"active","repository":OTHER_REPO,"root_folder_id":"other-root-fixture",
                "root_parent_id":"fixture-projects","visibility":"owner-only",
                "folders":{"documents":OTHER_DOCS},
            },
        },
        "shared":{"canonical_memory":MEM_REPO,"workspace_shared_folder_id":"shared-root-fixture",
                  "skill_references_folder_id":SHARED_SKILLS,
                  "templates_folder_id":SHARED_TEMPLATES,
                  "shared_resources_folder_id":SHARED_RESOURCES,
                  "handoff_root_folder_id":"handoff-root-fixture",
                  "daily_handoff_folder_id":"daily-handoff-fixture",
                  "legacy_project_reference_parent_id":"legacy-parent-fixture",
                  "visibility":"owner-only"},
    }


def record(id="resource-a", scope="sample", provider="drive", locator=None, **changes):
    if locator is None:
        locator={"file_id":"fixture-"+id,"parent_id":SAMPLE_DOCS} if provider=="drive" else (
            {"repository":SAMPLE_REPO,"path":"docs/guide.md","ref":REF} if provider=="github" else
            {"url":"https://docs.kicad.org/9.0/en/kicad/kicad.html"})
    row={
        "resource_id":id,"scope":scope,"category":"documents",
        "tags":["qa","report"],"aliases":["r23","test report"],
        "provider":provider,"locator":locator,"version":"v1",
        "updated_at":NOW,"size":128,"content_hash":HASH,"summary":"Synthetic metadata only.",
        "source":"fixture source","license":None,"access":"owner-only",
        "verification":"VERIFIED","last_checked":NOW,"related":[],"supersedes":[],
    }
    row.update(changes)
    return row


def index(*rows,scope="sample"):
    return {"rev":1,"scope":scope,"resources":{r["resource_id"]:r for r in rows}}


def obs(r,**changes):
    value={k:copy.deepcopy(r[k]) for k in (
        "resource_id","scope","provider","locator","version","updated_at","content_hash","access")}
    value["allowed"]=True
    value.update(changes)
    return value


def ids(rows):
    return [r["resource_id"] for r in rows]


class ResourceIndexContract(unittest.TestCase):
    def assert_invalid(self, fn):
        with self.assertRaises(ValueError):
            fn()

    def test_validate_returns_copy_and_preserves_input(self):
        r=record(); i=index(r); old=copy.deepcopy(i)
        verified=validate(i,"sample",registry())
        self.assertEqual(verified,old)
        self.assertIsNot(verified,i)
        self.assertIsNot(verified["resources"],i["resources"])
        self.assertEqual(i,old)

    def test_same_alias_in_separate_projects_never_crosses(self):
        a=record(id="report-a")
        b=record(id="report-b",scope="other",locator={"file_id":"other-fixture-file","parent_id":OTHER_DOCS})
        ia,ib=index(a),index(b,scope="other")
        self.assertEqual(ids(search(ia,"sample",registry(),"test report")),["report-a"])
        self.assertEqual(ids(search(ib,"other",registry(),"test report")),["report-b"])
        self.assert_invalid(lambda: search(ia,"other",registry(),"test report"))

    def test_cross_scope_resource_rejected_in_same_index(self):
        a=record(); b=record(id="other-b",scope="other",
                            locator={"file_id":"other-file","parent_id":OTHER_DOCS})
        self.assert_invalid(lambda:validate(index(a,b),"sample",registry()))

    def test_drive_locator_requires_registered_direct_parent(self):
        for parent in (OTHER_DOCS,"unregistered-folder",SHARED_SKILLS):
            with self.subTest(parent=parent):
                r=record(locator={"file_id":"fixture-file","parent_id":parent})
                self.assert_invalid(lambda:validate(index(r),"sample",registry()))
        r=record(locator={"file_id":"fixture-file","parent_id":SAMPLE_ROOT})
        self.assertEqual(validate(index(r),"sample",registry())["scope"],"sample")

    def test_github_locator_binding_and_exact_commit(self):
        ok=record(provider="github",locator={"repository":SAMPLE_REPO,"path":"docs/guide.md","ref":REF})
        self.assertEqual(validate(index(ok),"sample",registry())["scope"],"sample")
        for patch in ({"repository":OTHER_REPO},{"repository":MEM_REPO},
                      {"ref":"main"},{"ref":"abc123"},{"ref":"z"*40},
                      {"path":"../docs/guide.md"},{"path":"/docs/guide.md"}):
            with self.subTest(patch=patch):
                loc=dict(ok["locator"],**patch)
                self.assert_invalid(lambda:validate(index(dict(ok,locator=loc)),"sample",registry()))

    def test_shared_skill_aliases_and_memory_repo_binding(self):
        skill=record("rojo-skill","shared","github",
                     {"repository":MEM_REPO,"path":"skills/rojo/SKILL.md","ref":REF},
                     category="skills",tags=["build"],aliases=["rojo","rojo skill"])
        self.assertEqual(ids(search(index(skill,scope="shared"),"shared",registry(),"rojo")),["rojo-skill"])
        bad=dict(skill,locator=dict(skill["locator"],repository=SAMPLE_REPO))
        self.assert_invalid(lambda:validate(index(bad,scope="shared"),"shared",registry()))

    def test_shared_drive_only_registered_shared_parent(self):
        shared=record("shared-a","shared","drive",{"file_id":"shared-fake-file","parent_id":SHARED_SKILLS},
                      category="skills",aliases=["shared reference"])
        self.assertEqual(validate(index(shared,scope="shared"),"shared",registry())["scope"],"shared")
        for parent in (SAMPLE_DOCS,OTHER_DOCS,"unknown-parent"):
            bad=dict(shared,locator=dict(shared["locator"],parent_id=parent))
            self.assert_invalid(lambda:validate(index(bad,scope="shared"),"shared",registry()))

    def test_public_reference_url_cannot_secret_credentials_or_http(self):
        valid=record("official-doc","shared","web",{"url":"https://docs.kicad.org/9.0/en/kicad/kicad.html"},
                     category="references",access="public-reference",content_hash=None)
        self.assertEqual(validate(index(valid,scope="shared"),"shared",registry())["scope"],"shared")
        for url in ("http://docs.kicad.org/9.0/en/kicad/kicad.html",
                    "https://fixture-user:fixture-password@docs.kicad.org/",
                    "https://docs.kicad.org/3/?api_key=FAKE-SYNTHETIC-KEY-123456",
                    "file:///tmp/synthetic-private.txt",
                    "https://docs.kicad.org.evil.example/3/library/hashlib.html"):
            with self.subTest(url=url.split("?")[0]):
                bad=dict(valid,locator={"url":url})
                self.assert_invalid(lambda:validate(index(bad,scope="shared"),"shared",registry()))

    def test_locator_schema_prevents_provider_confusion(self):
        for r in (
            record(provider="drive",locator={"repository":SAMPLE_REPO,"path":"docs/guide.md","ref":REF}),
            record(provider="github",locator={"file_id":"fixture-file","parent_id":SAMPLE_DOCS}),
            record(provider="web",locator={"file_id":"fixture-file","parent_id":SAMPLE_DOCS}),
        ):
            with self.subTest(provider=r["provider"]):
                self.assert_invalid(lambda:validate(index(r),"sample",registry()))

    def test_access_is_explicit_and_private_records_not_public(self):
        for access in (None,"public",False,"anyone"):
            self.assert_invalid(lambda:validate(index(record(access=access)),"sample",registry()))
        # Private project files cannot become public references merely by relabeling.
        self.assert_invalid(lambda:validate(index(record(access="public-reference")),"sample",registry()))

    def test_query_id_exact_alias_tag_ranking_and_limit(self):
        a=record("r23",aliases=["different"],tags=["fixture"])
        b=record("report-b",aliases=["r23"],tags=["qa"])
        c=record("report-c",aliases=["generic"],tags=["r23"])
        i=index(a,b,c)
        out=search(i,"sample",registry(),"r23",limit=2)
        self.assertEqual(ids(out),["r23","report-b"])
        self.assertEqual(ids(search(i,"sample",registry(),"r23",limit=1)),["r23"])
        self.assertLessEqual(len(search(i,"sample",registry(),"r23",limit=10)),10)

    def test_missing_query_empty_and_no_fallback_broad_load(self):
        i=index(record())
        self.assertEqual(search(i,"sample",registry(),"unknown-not-in-index"),[])
        for q in ("","   ",None):
            with self.subTest(q=q):
                try:
                    self.assertEqual(search(i,"sample",registry(),q),[])
                except ValueError:
                    pass

    def test_search_metadata_only_no_payload_content(self):
        r=record()
        i=index(r)
        rows=search(i,"sample",registry(),"r23")
        self.assertEqual(ids(rows),[r["resource_id"]])
        self.assertNotIn("content",rows[0])
        self.assertNotIn("body",rows[0])
        self.assertIn("locator",rows[0])
        self.assertEqual(i,index(r))

    def test_authorize_exact_fresh_observation_no_changes(self):
        r=record();i=index(r);o=obs(r);before=copy.deepcopy((i,o))
        result=authorize(i,"sample",registry(),r["resource_id"],o)
        self.assertEqual(result["resource_id"],r["resource_id"])
        self.assertEqual((i,o),before)

    def test_authorize_moved_changed_version_hash_access_denied(self):
        r=record();i=index(r)
        for patch in ({"resource_id":"wrong-id"},{"scope":"other"},{"provider":"github"},
                      {"locator":dict(r["locator"],parent_id=OTHER_DOCS)},{"version":"v2"},
                      {"updated_at":LATER},{"content_hash":HASH2},{"access":"public-reference"},
                      {"allowed":False},{"allowed":1}):
            with self.subTest(patch=patch):
                self.assert_invalid(lambda:authorize(i,"sample",registry(),r["resource_id"],obs(r,**patch)))

    def test_authorize_missing_fields_even_none_and_missing_resource(self):
        r=record(content_hash=None);i=index(r)
        for key in obs(r):
            o=obs(r);del o[key]
            with self.subTest(key=key):
                self.assert_invalid(lambda:authorize(i,"sample",registry(),r["resource_id"],o))
        self.assert_invalid(lambda:authorize(i,"sample",registry(),"missing",obs(r)))

    def test_duplicates_only_same_hash_access_in_scope(self):
        a=record("a",content_hash=HASH)
        b=record("b",locator={"file_id":"fixture-file-b","parent_id":SAMPLE_DOCS},content_hash=HASH)
        c=record("c",locator={"file_id":"fixture-file-c","parent_id":SAMPLE_DOCS},content_hash=HASH2)
        d=record("d",locator={"file_id":"fixture-file-d","parent_id":SAMPLE_DOCS},content_hash=None)
        i=index(a,b,c,d)
        result=duplicates(i,"sample",registry(),a)
        self.assertEqual(ids(result) if result and isinstance(result[0],dict) else result,["b"])
        result=duplicates(i,"sample",registry(),d)
        self.assertEqual(result,[])
        other=record("other-x","other","drive",{"file_id":"other-x","parent_id":OTHER_DOCS})
        self.assert_invalid(lambda:duplicates(i,"sample",registry(),other))

    def test_delta_add_update_remove_and_immutable(self):
        a=record("a");b=record("b",locator={"file_id":"fixture-b","parent_id":SAMPLE_DOCS})
        i=index(a,b);before=copy.deepcopy(i)
        revised=dict(a,version="v2",updated_at=LATER,content_hash=HASH2)
        c=record("c",locator={"file_id":"fixture-c","parent_id":SAMPLE_DOCS})
        out=apply_delta(i,"sample",registry(),expected_rev=1,upserts=[revised,c],removals=["b"])
        self.assertEqual(out["rev"],2)
        self.assertEqual(set(out["resources"]),{"a","c"})
        self.assertEqual(out["resources"]["a"]["version"],"v2")
        self.assertEqual(i,before)

    def test_delta_noop_and_stale_revision(self):
        r=record();i=index(r)
        no_change=apply_delta(i,"sample",registry(),expected_rev=1,upserts=[copy.deepcopy(r)],removals=[])
        self.assertEqual(no_change,i)
        self.assertIsNot(no_change,i)
        self.assert_invalid(lambda:apply_delta(i,"sample",registry(),expected_rev=0,upserts=[],removals=[]))

    def test_delta_invalid_removal_cross_scope_or_conflict_atomic(self):
        r=record();i=index(r);before=copy.deepcopy(i)
        foreign=record("foreign","other","drive",{"file_id":"foreign-fixture","parent_id":OTHER_DOCS})
        for upserts,removals in (([],["missing"]),([foreign],[]),([r],[r["resource_id"]]),
                                ([r,dict(r,version="v2")],[])):
            with self.subTest(upserts=len(upserts),removals=removals):
                self.assert_invalid(lambda:apply_delta(i,"sample",registry(),expected_rev=1,upserts=upserts,removals=removals))
                self.assertEqual(i,before)

    def test_cache_hit_repeat_then_change_metadata_miss(self):
        r=record();i=index(r);cache=Cache()
        first=cache.get(i,"sample",registry(),r["resource_id"],obs(r))
        self.assertEqual((cache.hits,cache.misses),(0,1))
        second=cache.get(i,"sample",registry(),r["resource_id"],obs(r))
        self.assertEqual(first,second);self.assertEqual((cache.hits,cache.misses),(1,1))
        revised=dict(r,version="v2",updated_at=LATER,content_hash=HASH2)
        i2=apply_delta(i,"sample",registry(),expected_rev=1,upserts=[revised],removals=[])
        self.assert_invalid(lambda:cache.get(i2,"sample",registry(),r["resource_id"],obs(r)))
        fresh=cache.get(i2,"sample",registry(),r["resource_id"],obs(revised))
        self.assertEqual(fresh["version"],"v2")
        self.assertEqual(cache.hits,1)
        self.assertGreaterEqual(cache.misses,2)

    def test_cache_revocation_drops_previous_hit_and_targeted_invalidation_only(self):
        a=record("a")
        b=record("b",locator={"file_id":"fixture-b","parent_id":SAMPLE_DOCS})
        i=index(a,b);cache=Cache()
        for r in (a,b):cache.get(i,"sample",registry(),r["resource_id"],obs(r))
        cache.invalidate("sample","a")
        cache.get(i,"sample",registry(),"b",obs(b))
        self.assertEqual(cache.hits,1)
        cache.get(i,"sample",registry(),"a",obs(a))
        self.assertEqual(cache.misses,3)
        self.assert_invalid(lambda:cache.get(i,"sample",registry(),"a",obs(a,allowed=False)))
        old_hits,old_misses=cache.hits,cache.misses
        cache.get(i,"sample",registry(),"a",obs(a))
        self.assertEqual(cache.hits,old_hits)
        self.assertEqual(cache.misses,old_misses+1)

    def test_cache_scope_collision_cannot_mix_same_resource_id(self):
        a=record("same")
        b=record("same","other","drive",{"file_id":"other-same","parent_id":OTHER_DOCS})
        ia,ib=index(a),index(b,scope="other");cache=Cache()
        xa=cache.get(ia,"sample",registry(),"same",obs(a))
        xb=cache.get(ib,"other",registry(),"same",obs(b))
        self.assertEqual(xa["scope"],"sample")
        self.assertEqual(xb["scope"],"other")
        self.assertEqual((cache.hits,cache.misses),(0,2))
        self.assert_invalid(lambda:cache.get(ib,"other",registry(),"same",obs(a)))

    def test_invalid_index_revision_scope_and_record_key(self):
        i=index(record())
        for malformed in (dict(i,rev=-1),dict(i,rev=True),dict(i,scope="other"),
                          dict(i,resources={"different":record()})):
            with self.subTest(malformed_keys=list(malformed)):
                self.assert_invalid(lambda:validate(malformed,"sample",registry()))

    def test_invalid_hash_or_missing_locator_id_raises(self):
        for r in (record(content_hash="not-sha"),record(content_hash="a"*63),
                  record(locator={"file_id":"fixture-file"}),record(resource_id="")):
            with self.subTest(case=r.get("content_hash")):
                self.assert_invalid(lambda:validate(index(r),"sample",registry()))

    def test_global_registered_container_and_secret_id_not_leaf_locator(self):
        for fake_id in (OTHER_DOCS,SHARED_SKILLS,"fixture-projects","sk-"+"X"*32):
            with self.subTest(id_kind="synthetic-secret" if fake_id.startswith("sk-") else "container"):
                a=record(locator={"file_id":fake_id,"parent_id":SAMPLE_DOCS})
                self.assert_invalid(lambda:validate(index(a),"sample",registry()))

    def test_registry_overlap_cannot_relabel_shared_as_project(self):
        r=registry()
        r["projects"]["sample"]["folders"]["documents"]=SHARED_SKILLS
        a=record(locator={"file_id":"leaf-fixture","parent_id":SHARED_SKILLS})
        self.assert_invalid(lambda:validate(index(a),"sample",r))

    def test_cache_full_metadata_record_change_not_hit(self):
        r=record();i=index(r);cache=Cache()
        cache.get(i,"sample",registry(),r["resource_id"],obs(r))
        revised=dict(r,tags=["new-tag"],aliases=["new alias"])
        i2=apply_delta(i,"sample",registry(),expected_rev=1,upserts=[revised],removals=[])
        self.assertEqual(i2["rev"],2)
        cache.get(i2,"sample",registry(),r["resource_id"],obs(revised))
        self.assertEqual((cache.hits,cache.misses),(0,2))

    def test_same_drive_identity_with_different_parent_is_ambiguous(self):
        a=record("a",locator={"file_id":"same-drive-file","parent_id":SAMPLE_DOCS})
        b=record("b",locator={"file_id":"same-drive-file","parent_id":SAMPLE_BUILDS})
        self.assert_invalid(lambda:validate(index(a,b),"sample",registry()))
        # Moving an existing resource is one metadata update rather than a new resource ID.
        revised=dict(a,locator=dict(a["locator"],parent_id=SAMPLE_BUILDS))
        out=apply_delta(index(a),"sample",registry(),expected_rev=1,upserts=[revised],removals=[])
        self.assertEqual(len(out["resources"]),1)
        self.assertEqual(out["resources"]["a"]["locator"]["parent_id"],SAMPLE_BUILDS)

    def test_protected_github_metadata_or_credential_paths_are_not_indexed(self):
        for path in (".env","src/.env.local","src/.GIT/config","src/.codex/auth.json","credentials.json",
                     "fixture/.aws/credentials","fixture/.ssh/id_ed25519"):
            with self.subTest(path=path):
                r=record(provider="github",locator={"repository":SAMPLE_REPO,"path":path,"ref":REF})
                self.assert_invalid(lambda:validate(index(r),"sample",registry()))

    def test_two_distinct_exact_git_refs_are_distinct_versions(self):
        a=record("a",provider="github",locator={"repository":SAMPLE_REPO,"path":"docs/guide.md","ref":REF})
        b=record("b",provider="github",locator={"repository":SAMPLE_REPO,"path":"docs/guide.md","ref":REF2},
                 version="v2",updated_at=LATER,content_hash=HASH2,supersedes=["a"])
        self.assertEqual(len(validate(index(a,b),"sample",registry())["resources"]),2)
        c=dict(b,locator=copy.deepcopy(a["locator"]))
        self.assert_invalid(lambda:validate(index(a,c),"sample",registry()))

    def test_duplicate_repository_alias_casefold_cross_scope_rejected(self):
        for repo in (SAMPLE_REPO.upper(),MEM_REPO.upper()):
            with self.subTest(repo=repo):
                reg=registry();reg["projects"]["other"]["repository"]=repo
                self.assert_invalid(lambda:validate(index(record()),"sample",reg))

    def test_unknown_version_or_timestamp_never_authorizes_content(self):
        for patch in ({"version":None},{"updated_at":None}):
            with self.subTest(patch=patch):
                a=record(**patch);i=index(a)
                self.assertEqual(ids(search(i,"sample",registry(),"r23")),["resource-a"])
                self.assert_invalid(lambda:authorize(i,"sample",registry(),"resource-a",obs(a)))
                self.assert_invalid(lambda:Cache().get(i,"sample",registry(),"resource-a",obs(a)))

    def test_sensitive_url_like_metadata_is_rejected(self):
        fake_secret="sk-"+"X"*32
        for patch in ({"summary":fake_secret},{"source":"https://fixture-user:password123@docs.kicad.org/3/"}):
            with self.subTest(field=next(iter(patch))):
                self.assert_invalid(lambda:validate(index(record(**patch)),"sample",registry()))


if __name__ == "__main__":
    unittest.main()
