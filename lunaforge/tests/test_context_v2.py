"""A26 isolated synthetic tests. No provider, game, or remote writes."""
import copy
import hashlib
import unittest

from context_v2 import MAX_CARDS, PacketCache, packet, permission_fingerprint
from test_resource_index import registry, record, index, obs, REF, HASH, HASH2


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.registry = registry()
        self.record = record(provider="github")
        self.index = index(self.record)
        self.request = {
            "project":"sample", "recipient":"fixture-reviewer", "task_id":"fixture-task-1", "task_version":"v1",
            "head":REF, "input_hash":HASH, "objective":"Inspect bounded fixture",
            "acceptance":["Report scoped evidence"], "decisions":["Keep private"],
            "read_ids":["resource-a"], "tests":["Fixture assertion"], "checkpoint":"No writes",
            "next":"Review", "model":"fixture-model", "tool":"fixture-tool",
            "rules":[{"id":"core","version":"1","hash":HASH}],
            "skills":[{"id":"sample-test","version":"1","hash":HASH}],
        }
        self.authority = {"allowed":True, "fresh":True, "scope":"sample",
                          "task_id":"fixture-task-1", "task_version":"v1",
                          "repo":self.record["locator"]["repository"], "head":REF,
                          "recipient":"fixture-reviewer", "read_ids":["resource-a"],
                          "sources":[], "grant_hash":HASH, "permission_hash":HASH}
        val = "A scoped snippet."
        self.ref = [{"resource_id":"resource-a", "observed":obs(self.record), "fresh":True,
                     "slice":{"start_line":3,"end_line":3,"text":val,
                              "sha256":hashlib.sha256(val.encode()).hexdigest()}}]

        self.approve()

    def approve(self, historical=False):
        # Synthetic trusted caller approval, never derive production observation
        # from a record. Fixture helper intentionally models successful provider read.
        r = self.record
        card = {k:copy.deepcopy(r[k]) for k in ("resource_id", "scope", "provider", "locator",
                "version", "content_hash", "updated_at", "access")}
        sl = self.ref[0]["slice"]
        card["slice"] = None if sl is None else {k:sl[k] for k in ("start_line", "end_line", "sha256")}
        card["historical"] = historical
        self.authority["sources"] = [card]
        self.authority["permission_hash"] = permission_fingerprint(self.authority)

    def build(self, cache=None, **kw):
        f = packet if cache is None else cache.evaluate
        return f(self.request,self.authority,self.ref,self.index,self.registry,**kw)

    def test_packet_deterministic_and_actual_bytes(self):
        a = self.build()
        self.assertEqual(a,self.build())
        self.assertGreater(a["utf8_bytes"],0)
        self.assertIsNone(a["reported_source_tokens"])
        self.assertNotIn("observed", a["packet"]["references"][0])

    def test_reported_count_not_estimate(self):
        self.assertEqual(self.build(source_tokens=7)["reported_source_tokens"],7)
        with self.assertRaises(ValueError): self.build(source_tokens=True)

    def test_missing_authority(self):
        self.authority.pop("fresh")
        with self.assertRaises(ValueError): self.build()

    def test_false_authority(self):
        self.authority["allowed"] = False
        with self.assertRaises(ValueError): self.build()

    def test_nonboolean_authority(self):
        self.authority["allowed"] = 1
        with self.assertRaises(ValueError): self.build()

    def test_wrong_project(self):
        self.request["project"]="other"
        with self.assertRaises(ValueError): self.build()

    def test_wrong_repo(self):
        self.authority["repo"] = "fixture-owner/other"
        with self.assertRaises(ValueError): self.build()

    def test_wrong_source_partition(self):
        self.index["scope"]="other"
        with self.assertRaises(ValueError): self.build()

    def test_cross_project_source_parent(self):
        self.ref[0]["observed"]["scope"]="other"
        with self.assertRaises(ValueError): self.build()

    def test_wrong_recipient(self):
        self.authority["recipient"]="bad/recipient"
        with self.assertRaises(ValueError): self.build()

    def test_unpinned_ref(self):
        self.record["locator"]["ref"]="main"
        self.index=index(self.record)
        with self.assertRaises(ValueError): self.build()

    def test_stale_source(self):
        self.ref[0]["observed"]["version"]="v9"
        with self.assertRaises(ValueError): self.build()

    def test_resource_authority_revoked(self):
        self.ref[0]["observed"]["allowed"]=False
        with self.assertRaises(ValueError): self.build()

    def test_wrong_read_boundary(self):
        self.ref[0]["resource_id"]="unrelated"
        with self.assertRaises(ValueError): self.build()

    def test_over_cards(self):
        self.request["read_ids"]=["a"+str(i) for i in range(MAX_CARDS+1)]
        with self.assertRaises(ValueError): self.build()

    def test_over_slice(self):
        v="z"*701
        self.ref[0]["slice"].update(text=v,sha256=hashlib.sha256(v.encode()).hexdigest())
        with self.assertRaises(ValueError): self.build()

    def test_slice_utf8_bound(self):
        v="漢"*500
        self.ref[0]["slice"].update(text=v,sha256=hashlib.sha256(v.encode()).hexdigest())
        with self.assertRaises(ValueError): self.build()

    def test_slice_hash(self):
        self.ref[0]["slice"]["sha256"]=HASH2
        with self.assertRaises(ValueError): self.build()

    def test_slice_line_mismatch(self):
        self.ref[0]["slice"]["start_line"]=2
        with self.assertRaises(ValueError): self.build()

    def test_secret(self):
        self.request["checkpoint"]="password=fixture-value-123"
        with self.assertRaises(ValueError): self.build()

    def test_private_token_url(self):
        self.request["next"]="https://example.test/path?key=fixture"
        with self.assertRaises(ValueError): self.build()

    def test_oversize_packet(self):
        for k in ("decisions","tests","acceptance"):
            self.request[k]=[str(i)+"a"*299 for i in range(5)]
        with self.assertRaises(ValueError): self.build()

    def test_required_acceptance(self):
        self.request["acceptance"]=[]
        with self.assertRaises(ValueError): self.build()

    def test_required_test(self):
        self.request["tests"]=[]
        with self.assertRaises(ValueError): self.build()

    def test_duplicate_skill_id(self):
        self.request["skills"]*=2
        with self.assertRaises(ValueError): self.build()

    def test_exact_cache_repeat(self):
        c=PacketCache()
        self.assertFalse(self.build(c)["cache_hit"])
        self.assertTrue(self.build(c)["cache_hit"])
        self.assertNotIn("snippet",str(c.entries))

    def test_cache_permission_revoked_evict(self):
        c=PacketCache()
        self.build(c)
        self.authority["fresh"]=False
        with self.assertRaises(ValueError): self.build(c)
        self.assertFalse(c.entries)

    def test_cache_source_revoked_evict(self):
        c=PacketCache()
        self.build(c)
        self.ref[0]["observed"]["allowed"]=False
        with self.assertRaises(ValueError): self.build(c)
        self.assertFalse(c.entries)

    def test_cache_authority_fingerprint_changed(self):
        c=PacketCache()
        self.build(c)
        self.authority["grant_hash"]=HASH2
        self.approve()
        self.assertFalse(self.build(c)["cache_hit"])

    def test_cache_tool_model_rule_input_criteria(self):
        for field,value in (("tool","tool-2"),("model","model-2"),("input_hash",HASH2),
                            ("acceptance",["different"]),("rules",[{"id":"core","version":"2","hash":HASH2}])):
            c=PacketCache()
            self.build(c)
            old=self.request[field]
            self.request[field]=value
            self.assertFalse(self.build(c)["cache_hit"])
            self.request[field]=old

    def test_cache_separate_tasks(self):
        c=PacketCache()
        self.build(c)
        self.request["task_id"]=self.authority["task_id"]="fixture-task-2"
        self.approve()
        self.assertFalse(self.build(c)["cache_hit"])
        self.assertEqual(len(c.entries),2)

    def test_delta_verified(self):
        c=PacketCache()
        before=self.build(c)["packet"]
        self.request["checkpoint"]="Recovered"
        result=self.build(c,baseline=before)
        self.assertEqual(result["delta"]["changes"],{"checkpoint":"Recovered"})

    def test_delta_no_cache(self):
        before=self.build()["packet"]
        with self.assertRaises(ValueError): self.build(PacketCache(),baseline=before)

    def test_delta_changed_permission(self):
        c=PacketCache()
        before=self.build(c)["packet"]
        self.authority["grant_hash"]=HASH2
        self.approve()
        with self.assertRaises(ValueError): self.build(c,baseline=before)

    def test_delta_changed_criteria(self):
        c=PacketCache()
        before=self.build(c)["packet"]
        self.request["acceptance"]=["New criteria"]
        with self.assertRaises(ValueError): self.build(c,baseline=before)

    def test_delta_stale_baseline(self):
        c=PacketCache()
        before=self.build(c)["packet"]
        self.request["next"]="Second"
        self.build(c)
        self.request["next"]="Third"
        with self.assertRaises(ValueError): self.build(c,baseline=before)

    def test_delta_tampered_baseline(self):
        c=PacketCache()
        before=self.build(c)["packet"]
        before["objective"]="Tampered"
        with self.assertRaises(ValueError): self.build(c,baseline=before)

    def test_cache_capacity(self):
        c=PacketCache(max_entries=1)
        self.build(c)
        self.request["task_id"]=self.authority["task_id"]="fixture-task-2"
        self.approve()
        self.build(c)
        self.assertEqual(len(c.entries),1)

    def test_same_project_resource_swap_denied(self):
        alternate = record(id="resource-b", provider="github", locator={
            **self.record["locator"], "path":"docs/other.md"})
        self.request["read_ids"] = ["resource-b"]
        self.ref[0].update(resource_id="resource-b", observed=obs(alternate))
        self.index = index(alternate)
        with self.assertRaises(ValueError): self.build()

    def test_read_ids_even_with_generic_authority_denied(self):
        alternate = record(id="resource-b", provider="github")
        self.request["read_ids"] = self.authority["read_ids"] = ["resource-b"]
        self.ref[0].update(resource_id="resource-b", observed=obs(alternate))
        self.index = index(alternate)
        with self.assertRaises(ValueError): self.build()

    def test_recipient_swap_same_grant_denied(self):
        self.request["recipient"] = self.authority["recipient"] = "other-reviewer"
        with self.assertRaises(ValueError): self.build()

    def test_approved_source_fingerprint_change_denied(self):
        self.authority["sources"][0]["historical"] = True
        with self.assertRaises(ValueError): self.build()

    def test_historical_ref_needs_explicit_bound_approval(self):
        self.record["locator"]["ref"] = "b"*40
        self.index = index(self.record)
        self.ref[0]["observed"] = obs(self.record)
        self.approve(historical=False)
        with self.assertRaises(ValueError): self.build()
        self.approve(historical=True)
        self.assertTrue(self.build()["packet"]["references"][0]["historical"])

    def test_self_hashed_arbitrary_snippet_denied(self):
        val = "Different text"
        self.ref[0]["slice"].update(text=val,sha256=hashlib.sha256(val.encode()).hexdigest())
        with self.assertRaises(ValueError): self.build()

    def test_unknown_hash_denied_even_with_fresh_approval(self):
        self.record["content_hash"] = None
        self.index = index(self.record)
        self.ref[0]["observed"] = obs(self.record)
        self.approve()
        with self.assertRaises(ValueError): self.build()

    def test_unknown_verification_denied(self):
        self.record["verification"] = "UNKNOWN"
        self.index = index(self.record)
        self.ref[0]["observed"] = obs(self.record)
        self.approve()
        with self.assertRaises(ValueError): self.build()

    def test_unknown_last_checked_denied(self):
        self.record["last_checked"] = None
        self.index = index(self.record)
        self.ref[0]["observed"] = obs(self.record)
        self.approve()
        with self.assertRaises(ValueError): self.build()

    def test_per_source_fresh_missing_denied(self):
        self.ref[0].pop("fresh")
        with self.assertRaises(ValueError): self.build()

    def test_per_source_fresh_false_denied(self):
        self.ref[0]["fresh"] = False
        with self.assertRaises(ValueError): self.build()

    def test_uppercase_url_query_denied(self):
        self.request["next"]="HTTPS://example.test/path?key=fixture"
        with self.assertRaises(ValueError): self.build()

    def test_email_denied(self):
        self.request["objective"]="contact reviewer@example.test"
        with self.assertRaises(ValueError): self.build()

    def test_phone_denied(self):
        self.request["next"]="phone: 090 123 4567"
        with self.assertRaises(ValueError): self.build()

    def test_nonverified_labels_denied(self):
        for val in ("PENDING", "NOT VERIFIED", " UNKNOWN", "verified maybe", "VERIFIED but pending"):
            with self.subTest(val=val):
                self.record["verification"]=val
                self.index=index(self.record)
                self.ref[0]["observed"]=obs(self.record)
                self.approve()
                with self.assertRaises(ValueError): self.build()

    def test_actual_reviewed_labels_allowed(self):
        for val in ("metadata/hash checked; Studio NOT RUN",
                    "84 independent synthetic PowerShell assertions PASS; actual VPS R5 NOT RUN"):
            with self.subTest(val=val):
                self.record["verification"]=val
                self.index=index(self.record)
                self.ref[0]["observed"]=obs(self.record)
                self.approve()
                self.build()

    def test_version_uppercase_url_query_leak_denied(self):
        self.record["version"]="HTTPS://example.test/path?key=fixture"
        self.index=index(self.record)
        self.ref[0]["observed"]=obs(self.record)
        self.approve()
        with self.assertRaises(ValueError): self.build()

    def test_version_contact_denied(self):
        self.record["version"]="fixture@example.test"
        self.index=index(self.record)
        self.ref[0]["observed"]=obs(self.record)
        self.approve()
        with self.assertRaises(ValueError): self.build()

    def test_safe_version_url_allowed(self):
        self.record["version"]="HTTPS://example.test/version"
        self.index=index(self.record)
        self.ref[0]["observed"]=obs(self.record)
        self.approve()
        self.build()

    def test_unknown_fields(self):
        self.request["whole_archive"]="unrelated"
        with self.assertRaises(ValueError): self.build()


if __name__ == "__main__":
    unittest.main()
