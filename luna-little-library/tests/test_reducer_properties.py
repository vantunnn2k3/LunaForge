"""Original seeded property checks inspired by incremental/property testing; no Blood dependency."""
import random, hashlib, unittest
from collections import Counter
from artifact_reducer_v1 import reduce_report, ReductionError, encoded, STATUSES
from test_artifact_reducer_v1 import raw_json, raw_csv, row

def run(raw,fmt,sha=None):
    return reduce_report(raw,fmt,observed_sha256=sha or hashlib.sha256(raw).hexdigest(),scope="synthetic")

class Properties(unittest.TestCase):
    def test_seeded_format_parity_and_privacy(self):
        for seed in range(256):
            rng=random.Random(seed)
            size=rng.randint(1,32)
            rows=[row(i,rng.choice(STATUSES),"PRIVATE_SYNTHETIC_"+str(seed)+" "+rng.choice(["a","tiếng Việt","comma,quote \"","line\nline"])*rng.randint(1,12)) for i in range(1,size+1)]
            rng.shuffle(rows)
            expected={s:0 for s in STATUSES}
            actionable=[]
            for ordinal,r in enumerate(rows,1):
                expected[r["status"]]+=1
                if r["status"] in {"FAIL","BLOCKED","INCONCLUSIVE"}:actionable.append(dict(case_id=r["case_id"],status=r["status"],record=ordinal,source_line=r["source_line"]))
            with self.subTest(seed=seed):
                for fmt,raw in (("json",raw_json(rows)),("csv",raw_csv(rows))):
                    actual=run(raw,fmt)
                    self.assertEqual(actual["counts"],expected)
                    self.assertEqual(actual["actionable"],actionable)
                    self.assertEqual(actual["total"],size)
                    self.assertNotIn(b"PRIVATE_SYNTHETIC",encoded(actual))
                    self.assertEqual(encoded(actual),encoded(run(raw,fmt)))
    def test_seeded_malformed_fail_closed(self):
        for seed in range(256):
            rng=random.Random(seed+65537)
            rows=[row(i,"PASS") for i in range(1,rng.randint(2,15)+1)]
            choice=seed%7
            i=rng.randrange(len(rows))
            with self.subTest(seed=seed,mutation=choice):
                if choice==0:rows[i]["case_id"]="unsafe/path"
                elif choice==1:rows[i]["status"]="UNKNOWN"
                elif choice==2:rows[i]["source_line"]=True
                elif choice==3:rows[i]["detail"]="x"*4097
                elif choice==4:rows.append(rows[i].copy())
                elif choice==5:rows[i]["extra"]="untrusted"
                else:
                    with self.assertRaises(ReductionError):run(raw_json(rows),"json","0"*64)
                    continue
                with self.assertRaises(ReductionError):run(raw_json(rows),"json")
if __name__=="__main__":unittest.main()
