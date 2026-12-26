import csv
import hashlib
import io
import json
import unittest
from artifact_reducer_v1 import ReductionError, encoded, reduce_report

def raw_json(rows):
    return json.dumps({"schema":"luna-qa-results-v1", "rows":rows}, ensure_ascii=False).encode()

def raw_csv(rows):
    s=io.StringIO(newline="")
    w=csv.DictWriter(s,fieldnames=["case_id","status","source_line","detail"])
    w.writeheader()
    w.writerows(rows)
    return s.getvalue().encode()

def row(i=1,status="PASS",detail="synthetic fixture"):
    return {"case_id":f"case-{i:04d}", "status":status, "source_line":i+10, "detail":detail}

def reduce(raw,fmt="json",**kw):
    args={"observed_sha256":hashlib.sha256(raw).hexdigest(),"scope":"synthetic"}
    args.update(kw)
    return reduce_report(raw,fmt,**args)

class TestReducer(unittest.TestCase):
    def test_exact_counts_and_actionable(self):
        rows=[row(1),row(2,"FAIL"),row(3,"SKIP"),row(4,"BLOCKED"),row(5,"INCONCLUSIVE")]
        x=reduce(raw_json(rows))
        self.assertEqual(x["counts"],dict(PASS=1,FAIL=1,SKIP=1,BLOCKED=1,INCONCLUSIVE=1))
        self.assertEqual(x["actionable"],[dict(case_id="case-0002",status="FAIL",record=2,source_line=12),dict(case_id="case-0004",status="BLOCKED",record=4,source_line=14),dict(case_id="case-0005",status="INCONCLUSIVE",record=5,source_line=15)])
        self.assertEqual(x["total"],5)
    def test_csv_parity_and_multiline_detail(self):
        rows=[row(1,"FAIL","unicode tiếng Việt,\nnew line"),row(2)]
        x=reduce(raw_json(rows));y=reduce(raw_csv(rows),"csv")
        self.assertEqual(x["counts"],y["counts"])
        self.assertEqual(x["actionable"],y["actionable"])
        self.assertNotEqual(x["source_sha256"],y["source_sha256"])
    def test_detail_never_emitted(self):
        raw=raw_json([row(1,"FAIL","fake-password=not-a-real-secret; email x@example.test")])
        x=reduce(raw)
        self.assertNotIn(b"password",encoded(x))
        self.assertNotIn(b"example.test",encoded(x))
        self.assertTrue(x["details_omitted"])
    def test_mismatch_and_scope(self):
        raw=raw_json([row()])
        for kw in ({"scope":"external"}, {"observed_sha256":"0"*64}, {"observed_sha256":None}):
            with self.assertRaises(ReductionError): reduce(raw,**kw)
    def test_duplicate_ids(self):
        with self.assertRaisesRegex(ReductionError,"DUPLICATE_CASE_ID"): reduce(raw_json([row(),row()]))
    def test_duplicate_json_keys(self):
        with self.assertRaisesRegex(ReductionError,"DUPLICATE_JSON_KEY"): reduce(b'{"schema":"luna-qa-results-v1","schema":"other","rows":[]}')
    def test_unexpected_and_missing_fields(self):
        for r in ({**row(),"email":"private@example.test"},{k:v for k,v in row().items() if k!="source_line"}):
            with self.assertRaises(ReductionError): reduce(raw_json([r]))
    def test_invalid_status_and_boolean_line(self):
        for r in ({**row(),"status":"OK"},{**row(),"source_line":True},{**row(),"source_line":0}):
            with self.assertRaises(ReductionError): reduce(raw_json([r]))
    def test_unsafe_id(self):
        for cid in ("sk-example12345","email@example.test","path/escape","secret_123","A"*60,"akiaabcdefghijklmnop","aizaabcdefghijklmnop","password123456789","alice-smith"):
            with self.assertRaisesRegex(ReductionError,"UNSAFE_CASE_ID"): reduce(raw_json([{**row(),"case_id":cid}]))
    def test_input_bounds(self):
        for raw in (b"",b"\xff",b"e"*2_000_001,raw_json([])):
            with self.assertRaises(ReductionError): reduce(raw)
    def test_bad_csv_header_row_and_status(self):
        for raw in (b"case_id,status,detail\nx,PASS,y\n",b"case_id,status,source_line,detail\nx,PASS,1,y,z\n",b"case_id,status,source_line,detail\nx,NA,1,y\n"):
            with self.assertRaises(ReductionError): reduce(raw,"csv")
    def test_nonfinite_and_deep_json(self):
        for raw in (b'{"schema":"luna-qa-results-v1","rows":[NaN]}',b"["*4096+b"]"*4096):
            with self.assertRaises(ReductionError): reduce(raw)
    def test_no_silent_failure_truncation(self):
        with self.assertRaisesRegex(ReductionError,"REFERENCE_LIMIT"): reduce(raw_json([row(i,"FAIL") for i in range(65)]))
    def test_output_bound(self):
        rows=[{**row(i,"FAIL"),"case_id":f"case-{1000000+i}","source_line":999900+i} for i in range(64)]
        with self.assertRaisesRegex(ReductionError,"OUTPUT_BOUND"): reduce(raw_json(rows))
    def test_deterministic(self):
        raw=raw_json([row(1,"FAIL"),row(2)])
        self.assertEqual(encoded(reduce(raw)),encoded(reduce(raw)))
    def test_escaped_invalid_detail(self):
        for raw in (b'{"schema":"luna-qa-results-v1","rows":[{"case_id":"case-1","status":"PASS","source_line":1,"detail":"\\ud800"}]}', b'{"schema":"luna-qa-results-v1","rows":[{"case_id":"case-1","status":"PASS","source_line":1,"detail":"\\u0000"}]}'):
            with self.assertRaisesRegex(ReductionError,"INVALID_DETAIL"): reduce(raw)
    def test_huge_int_safe_error(self):
        raw=b'{"schema":"luna-qa-results-v1","rows":[{"case_id":"case-1","status":"PASS","source_line":'+b'9'*5000+b',"detail":"a"}]}'
        with self.assertRaises(ReductionError): reduce(raw)
    def test_large_report(self):
        rows=[row(i,"FAIL" if i%199==0 else "PASS",("synthetic descriptive detail "*15).strip()) for i in range(1,1001)]
        raw=raw_json(rows);out=reduce(raw)
        self.assertEqual(out["counts"]["FAIL"],5);self.assertEqual(out["total"],1000)
        self.assertEqual([r["record"] for r in out["actionable"]],[199,398,597,796,995])
        self.assertLess(len(encoded(out)),len(raw)//20)

if __name__ == "__main__":
    unittest.main()
