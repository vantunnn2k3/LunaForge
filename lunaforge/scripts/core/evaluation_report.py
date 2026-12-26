"""Compute attempt evidence only. Never turns an observed success into release readiness."""
import math,re
from collections import Counter,defaultdict
STATES=("autonomous_success","assisted_success","failure","timeout","invalid")
KEY=re.compile(r"[A-Za-z0-9_-]{1,80}",re.ASCII)
DIGEST=re.compile(r"[a-f0-9]{64}",re.ASCII)

def report(rows):
    if type(rows) is not list or len(rows)>10000:raise ValueError("Expected bounded attempt array")
    counts=Counter(); seen=set(); contracts=set(); tasks=defaultdict(set); populations={s:[] for s in STATES}
    token_known=0; total_tokens=0; first={}; retries=0
    def ratio(num,den):return {"numerator":num,"denominator":den,"rate":num/den if den else None}
    for r in rows:
        if type(r) is not dict or set(r)!={"attempt_id","task_id","retry_index","contract_sha256","outcome","duration_ms","tokens"}:
            raise ValueError("Invalid attempt schema")
        a,t,i,h,s,x,n=(r[k] for k in ("attempt_id","task_id","retry_index","contract_sha256","outcome","duration_ms","tokens"))
        if any(type(v) is not str or not KEY.fullmatch(v) for v in (a,t)) or a in seen:
            raise ValueError("Invalid or duplicate attempt identity")
        if type(h) is not str or not DIGEST.fullmatch(h) or s not in STATES:
            raise ValueError("Invalid outcome or contract")
        if type(i) is not int or not 0<=i<=100:raise ValueError("Invalid retry index")
        if i in tasks[t]:raise ValueError("Duplicate task/retry")
        if x is not None and (type(x) not in (int,float) or not 0<=x<=10**12 or not math.isfinite(x)):
            raise ValueError("Invalid measured duration")
        if n is not None and (type(n) is not int or not 0<=n<=10**15):
            raise ValueError("Invalid measured tokens")
        seen.add(a);tasks[t].add(i);contracts.add(h);counts[s]+=1
        if x is not None:populations[s].append(x)
        if n is not None:token_known+=1;total_tokens+=n
        if i==0:first[t]=s
        else:retries+=1
    if len(contracts)>1:raise ValueError("Mixed comparison contracts; split reports")
    all_tasks=set(tasks)
    for t in all_tasks:
        ix=sorted(tasks[t])
        if ix!=list(range(len(ix))):raise ValueError("Missing retry lineage")
    # Report only first-attempt delivery over scheduled tasks. Eventual outcome
    # requires an independently verified retry policy, which this input lacks.
    evaluable=len(rows)-counts["invalid"]; success={"autonomous_success","assisted_success"}
    def med(values):
        q=sorted(values); n=len(q)
        return None if not n else q[n//2] if n%2 else (q[n//2-1]+q[n//2])/2
    return {"status":"REPORT_ONLY","attempt_count":len(rows),"unique_tasks":len(all_tasks),
            "counts":{s:counts[s] for s in STATES},
            "autonomous_attempt_success":ratio(counts["autonomous_success"],evaluable),
            "assisted_attempt_success":ratio(counts["assisted_success"],evaluable),
            "invalid_attempt_fraction":ratio(counts["invalid"],len(rows)),
            "first_attempt_delivery":ratio(sum(s in success for s in first.values()),len(all_tasks)),
            "retry_attempt_fraction":ratio(retries,len(rows)),
            "eventual_task_completion":None,
            "latency_ms_by_outcome":{s:{"measured":len(populations[s]),"p50":med(populations[s])} for s in STATES},
            "tokens":{"observed_attempts":token_known,"observed_total":total_tokens if token_known else None,
                      "complete":bool(rows) and token_known==len(rows)},
            "readiness":"INCONCLUSIVE","contract_sha256":next(iter(contracts),None)}
