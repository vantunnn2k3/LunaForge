import copy,json,unittest
from knowledge_closeout import check
class Gate(unittest.TestCase):
    def setUp(self):
        self.r={"id":"source-1","url":"https://example.test/a","decision":"WORKER_REVIEW_PENDING","next":"Review concrete gap.","source_ref":"pinned-source","source_state":"SOURCE_CHECKED"}
    def test_pending(self):self.assertFalse(check([self.r],[self.r["url"]])["complete"])
    def test_terminal(self):self.assertTrue(check([self.r|{"decision":"HOLD"}],[self.r["url"]])["complete"])
    def test_duplicate(self):
        with self.assertRaises(ValueError):check([self.r,self.r],[self.r["url"]])
    def test_missing(self):
        with self.assertRaises(ValueError):check([],[self.r["url"]])
    def test_scope(self):
        with self.assertRaises(ValueError):check([self.r],["https://example.test/b"])
    def test_skip(self):
        with self.assertRaises(ValueError):check([self.r|{"decision":"SKIPPED"}],[self.r["url"]])
    def test_exclusion(self):
        with self.assertRaises(ValueError):check([self.r|{"source_state":"SKIPPED_OWNER"}],[self.r["url"]])
    def test_false_claim(self):
        with self.assertRaises(ValueError):check([self.r|{"decision":"IMPLEMENTED"}],[self.r["url"]])
    def test_truthy_claim(self):
        with self.assertRaises(ValueError):check([self.r|{"decision":"IMPLEMENTED","implementation_evidence":{"verified":1,"status":"PASS","ref":"fixture","tests_passed":1}}],[self.r["url"]])
    def test_good_claim(self):
        self.assertTrue(check([self.r|{"decision":"IMPLEMENTED","implementation_evidence":{"verified":True,"status":"PASS","ref":"fixture","tests_passed":1}}],[self.r["url"]])["complete"])
    def test_missing_provenance(self):
        with self.assertRaises(ValueError):check([self.r|{"source_ref":""}],[self.r["url"]])
    def test_no_dispatch(self):self.assertFalse(check([self.r],[self.r["url"]])["dispatch"])
if __name__=="__main__":unittest.main()

class PublicInputBoundary(unittest.TestCase):
    def test_unsafe_urls(self):
        for value in ("https://user:fixture@example.test/a","https://example.test/a?key=fixture","https://example.test/a#fragment","https://example.test:bad/a","https://example.test/a\\b","https://%65xample.test/a","https://example.test/\tpath",[],None):
            with self.subTest(value=value),self.assertRaises(ValueError):
                check([], [value])
    def test_malformed_decision(self):
        row={"id":"source-1","url":"https://example.test/a","decision":[],"next":"review","source_ref":"fixture"}
        with self.assertRaises(ValueError):
            check([row],[row["url"]])
    def test_positive_clean_url(self):
        row={"id":"source-1","url":"https://example.test/a","decision":"REFERENCE","next":"review","source_ref":"fixture"}
        self.assertTrue(check([row],[row["url"]])["complete"])
