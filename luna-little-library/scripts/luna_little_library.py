"""Luna’s Little Library starter CLI: local files and deterministic planning only."""
from __future__ import annotations
import argparse, copy, datetime as dt, hashlib, json, os, sys, unittest
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
def load_core():
    global tasks, ops_v2, work_gate, catalog_preview, evaluation_report
    sys.path.insert(0, str(ROOT / "scripts" / "core"))
    import tasks, ops_v2, work_gate, catalog_preview, evaluation_report

def die(message):
    raise ValueError(message)

def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"

def emit(value):
    print(dump(value), end="")

def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read_json(path, limit=2*1024*1024):
    if path.is_symlink() or not path.is_file():
        die("Expected a regular JSON file: " + path.name)
    if path.stat().st_size > limit:
        die("Oversized JSON: " + path.name)
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:die("Duplicate JSON key")
            result[k]=v
        return result
    def invalid_constant(value):
        die("Invalid JSON constant: " + value)
    return json.loads(path.read_bytes(),object_pairs_hook=unique,parse_constant=invalid_constant)

def verify():
    m = read_json(ROOT / "MANIFEST.json")
    if m.get("name") != "luna-little-library" or not isinstance(m.get("files"), dict):
        die("Invalid manifest")
    actual = set()
    for p in ROOT.rglob("*"):
        if p.is_symlink():
            die("Unexpected link in package")
        if p.is_file() and p != ROOT / "MANIFEST.json":
            actual.add(p.relative_to(ROOT).as_posix())
    if actual != set(m["files"]):
        die("Package file list changed; verify the trusted release")
    for key in sorted(actual):
        p = ROOT / key
        if digest(p.read_bytes()) != m["files"][key]:
            die("Integrity mismatch: " + key)
    return {"status":"PASS", "version":m["version"],"files":len(actual),
            "note":"Integrity only; compare archive hash with a trusted release. No network."}

def state(project):
    p = Path(project).absolute()
    if not p.is_dir() or p.resolve()!=p:
        die("Use an existing project directory with no symlink")
    current, legacy = p / ".luna-little-library", p / ".lunaforge"
    if current.is_symlink() or legacy.is_symlink():
        die("Project metadata link refused")
    if current.exists() and legacy.exists():
        die("Two project metadata folders; reconcile manually")
    folder = current if current.exists() else legacy
    if not folder.is_dir():
        die("Initialize this project first")
    return folder

def init(project, pid):
    work_gate.ident(pid,"project ID")
    p = Path(project).absolute()
    if not p.is_dir() or p.resolve()!=p:
        die("Use an existing project directory with no symlink")
    folder=p/".luna-little-library"
    legacy=p/".lunaforge"
    if legacy.exists() or legacy.is_symlink():
        die("Existing previous-version metadata; use it rather than initialize a second board")
    # The directory is created only by explicit invocation. Never merge into
    # an existing state. If interrupted, leave partial state for inspection.
    folder.mkdir(mode=0o700, exist_ok=False)
    values={"board.json":{"rev":1,"items":{}},
            "requirements.json":{"rev":1,"project_id":pid,"requirements":{}},
            "packets.json":[], "reviewed-contracts.json":{}, "providers.json":[]}
    tasks.validate_board(values["board.json"])
    work_gate.validate_record(values["requirements.json"])
    for name,value in values.items():
        with (folder/name).open("x",encoding="utf-8") as f: f.write(dump(value))
    with (folder/"HANDOFF.md").open("x",encoding="utf-8") as f:
        f.write("# Project handoff\n\n- Goal: not yet supplied.\n- Next: confirm scope and acceptance.\n- Actual results: none yet.\n")
    return {"status":"INITIALIZED", "state":str(folder),"project_id":pid,"network":False,
            "note":"No provider, credentials, permission or task configured."}

def status(project):
    folder=state(project)
    b,sha=tasks.read_board(folder/"board.json")
    return {"rev":b["rev"],"sha256":sha,"items":{key:value["state"] for key,value in b["items"].items()}}

def add(args):
    folder=state(args.project)
    path=folder/"board.json"
    b,sha=tasks.read_board(path)
    if args.sha!=sha or args.rev!=b["rev"]:
        die("Stale board; read status and reconcile")
    def op(old):
        if args.predecessor:
            if not args.delta:die("Distinct change requires --delta")
            return tasks.add_change(old,args.id,args.predecessor,args.intent,args.goal,
                                    args.writes,args.needs,args.origin,args.delta,args.rev,now=utc())
        if args.delta:die("--delta requires --predecessor")
        if args.id in old["items"]:die("Task exists; do not overwrite")
        result=copy.deepcopy(old);result["rev"]+=1
        result["items"][args.id]={"intent":args.intent,"goal":args.goal,"writes":args.writes,
                                  "needs":args.needs,"state":"ready","origin":args.origin,"updated":utc()}
        tasks.validate_board(result);tasks.no_duplicate(result,args.id)
        return result
    out=tasks.apply_board(path,args.sha,args.rev,op)
    return {"status":"ADDED", "rev":out["rev"],"task_id":args.id}

def contracts(project):
    f=state(project); b,_=tasks.read_board(f/"board.json")
    r=read_json(f/"requirements.json");work_gate.validate_record(r)
    ps=read_json(f/"packets.json")
    if type(ps) is not list or len(ps)>len(b["items"]):
        die("Invalid packets")
    hashes={}
    for p in ps:
        if type(p) is not dict or type(p.get("task_id")) is not str or p["task_id"] not in b["items"]:
            die("Unknown packet task")
        k=p["task_id"]
        if k in hashes:
            die("Duplicate packet")
        hashes[k]=ops_v2.contract_digest(p,r["project_id"],b["items"][k])
    return hashes

def plan(project,workers):
    f=state(project);b,_=tasks.read_board(f/"board.json")
    r=read_json(f/"requirements.json")
    p=read_json(f/"packets.json");c=read_json(f/"reviewed-contracts.json")
    return ops_v2.schedule(b,r,p,project_id=r["project_id"],max_workers=workers,reviewed_contracts=c)

def route(project, task_id, workers):
    f=state(project);r=read_json(f/"requirements.json")
    planned=plan(project,workers)
    selected=[p["packet"] for p in planned["selected"] if p["task_id"]==task_id]
    if not selected:
        return {"decision":"HOLD","reason":"Task is not selected by the reviewed plan","dispatch":False}
    result=ops_v2.route_worker(selected[0],read_json(f/"providers.json"),project_id=r["project_id"],now=utc())
    return dict(result,dispatch=False)

def demo():
    now="2026-01-01T00:00:00Z" # fixed synthetic time, never current quota
    project="demo"
    def item(k,scope,needs=()):
        return {"intent":"fixture "+k,"goal":"synthetic goal "+k,"writes":[scope],"needs":list(needs),"origin":"fictional demo","state":"ready"}
    b={"rev":1,"items":{"a":item("a","repo/a"),"b":item("b","repo/b",("a",)),
                       "c":item("c","repo/c"),"x":item("x","repo/a/child")}}
    req={"rev":1,"project_id":project,"requirements":{}}
    def packet(k,target):
        return {"project_id":project,"task_id":k,"risk":"low","read_only":False,"requires_codex":False,
                "capability":"qa","acceptance_scope":"synthetic","reads":[],
                "acceptance":["fixture passes"],"next_validation":["compare result"],"requirement_ids":[],"targets":[target]}
    packets=[packet(k,v["writes"][0]) for k,v in b["items"].items()]
    reviewed={p["task_id"]:ops_v2.contract_digest(p,project,b["items"][p["task_id"]]) for p in packets}
    out=ops_v2.schedule(b,req,packets,project_id=project,max_workers=2,reviewed_contracts=reviewed)
    chosen=[x["task_id"] for x in out["selected"]]
    assert chosen==["a","c"] and out["held"]["b"]=="dependency" and out["held"]["x"]=="proposed_scope_conflict"
    args=("a","demo-coordinator","demo-session","demo-ticket")
    b=tasks.claim(b,*args,b["rev"],now=now)
    assert tasks.authorize_write(b,*args,["repo/a/result"],b["rev"])==["repo/a/result"]
    try:
        tasks.authorize_write(b,*args,["repo/b/outside"],b["rev"])
    except tasks.TaskError: blocked=True
    else: blocked=False
    assert blocked
    route=ops_v2.route_worker(packets[0],[],project_id=project,now=now)
    assert route["decision"]=="HOLD"
    b=tasks.accept_result(b,*args,["repo/a/result"],b["rev"],evidence="synthetic demonstration only",now=now)
    b=tasks.transition(b,*args,"done",b["rev"],evidence="synthetic reviewer fixture only",now=now,reviewer="demo-reviewer")
    assert b["items"]["a"]["state"]=="done"
    return {"status":"PASS","scope":"SYNTHETIC","selected":chosen,"held":out["held"],
            "outside_scope_rejected":blocked,"unknown_provider":route["decision"],"completed_fixture":"a",
            "external_requests":0,"external_dispatch":False,"filesystem_mutations":0}

def selftest():
    integrity=verify()
    loader=unittest.TestLoader()
    suite=loader.discover(str(ROOT/"tests"), pattern="test_*.py")
    result=unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():die("Test failure; do not activate the package")
    return {"status":"PASS","scope":"SYNTHETIC","tests":result.testsRun,"integrity":integrity,"demo":demo()}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    for c in ("verify","demo","selftest"):sub.add_parser(c)
    p=sub.add_parser("catalog-preview");p.add_argument("catalog",type=Path);p.add_argument("--host",choices=("codex","claude"),required=True);p.add_argument("--terms",nargs="+",required=True);p.add_argument("--existing",nargs="*",default=[]);p.add_argument("--limit",type=int,default=8)
    p=sub.add_parser("evaluation-report");p.add_argument("attempts",type=Path)
    p=sub.add_parser("init");p.add_argument("project");p.add_argument("--id",default="project")
    for c in ("status","contracts","plan"):
        p=sub.add_parser(c);p.add_argument("project")
        if c=="plan":p.add_argument("--workers",type=int,default=1)
    p=sub.add_parser("route");p.add_argument("project");p.add_argument("--task",required=True);p.add_argument("--workers",type=int,default=1)
    p=sub.add_parser("add");p.add_argument("project");p.add_argument("--id",required=True)
    for f in ("intent","goal","origin","sha"):p.add_argument("--"+f,required=True)
    p.add_argument("--rev",type=int,required=True);p.add_argument("--writes",nargs="+",required=True)
    p.add_argument("--needs",nargs="*",default=[]);p.add_argument("--predecessor");p.add_argument("--delta")
    a=parser.parse_args()
    if a.cmd=="verify":
        emit(verify())
        return
    verify()
    load_core()
    if a.cmd=="demo":v=demo()
    elif a.cmd=="selftest":v=selftest()
    elif a.cmd=="catalog-preview":v=catalog_preview.preview(read_json(a.catalog,10*1024*1024),a.terms,host=a.host,existing=a.existing,limit=a.limit)
    elif a.cmd=="evaluation-report":v=evaluation_report.report(read_json(a.attempts))
    elif a.cmd=="init":v=init(a.project,a.id)
    elif a.cmd=="status":v=status(a.project)
    elif a.cmd=="contracts":v={"candidate_contract_hashes":contracts(a.project),"note":"Hashes do not approve. Coordinator reviews exact contracts before saving."}
    elif a.cmd=="plan":v=plan(a.project,a.workers)
    elif a.cmd=="route":v=route(a.project,a.task,a.workers)
    else:v=add(a)
    emit(v)
if __name__=="__main__":
    try:main()
    except (ValueError,OSError,TypeError,KeyError) as exc:raise SystemExit(str(exc))
