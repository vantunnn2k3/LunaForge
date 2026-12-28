"""Cooperative, versioned task-board gateway. Local or pure transformations only.

The coordinator must use GitHub blob-SHA CAS and fresh ticket checks for
remote writes. This module does not grant credentials or remotely fence
direct GitHub editors. No network or third-party dependencies.
"""
from __future__ import annotations
import argparse
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata

class TaskError(ValueError):
    pass

STATES = {"ready", "doing", "blocked", "review", "done"}
HOLD = {"doing", "blocked", "review"}
ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}")
MAX_BOARD = 2 * 1024 * 1024
MAX_ITEMS = 2000
MAX_SCOPES = 4096
RECEIPT_FIELDS = ("result_targets","result_ticket","result_owner","result_session","result_rev")
SECRET = re.compile(r"(?i)(?:-----BEGIN [^\n]+PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-|AKIA|AIza)[\w-]{12,}|(?:api[_ -]?key|password|cookie|secret|bearer)\s*[:=]\s*[^\s]{10,}|https?://[^\s/]+@[^\s/]+)")
PROTECTED = {".git", ".ssh", ".aws", ".codex", ".gnupg", ".netrc", ".npmrc", "credentials.json", "auth.json"}
RESERVED = re.compile(r"(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$")

def need(condition, message):
    if not condition:
        raise TaskError(message)

def plain(value, name, maximum=1200):
    need(isinstance(value, str) and 0 < len(value) <= maximum and value == value.strip(),
         f"invalid {name}")
    need(not any(unicodedata.category(ch) in ("Cc","Cf","Cs") for ch in value),
         f"unsafe {name}")
    need(not SECRET.search(value), f"possible credential in {name}")
    return value

def timestamp(value):
    plain(value, "time", 80)
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError as exc:
        raise TaskError("invalid timestamp") from exc
    need(parsed.tzinfo is not None and parsed.utcoffset() is not None,"timestamp requires timezone")
    return value

def identity(value, name):
    need(isinstance(value, str) and TOKEN.fullmatch(value) is not None, f"invalid {name}")
    return value

def task_id(value):
    need(isinstance(value, str) and ID.fullmatch(value) is not None, "invalid task id")
    return value

def text_key(value):
    raw = plain(value, "intent/goal")
    folded = unicodedata.normalize("NFKD", raw.casefold().replace("đ", "d"))
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    key = " ".join(re.findall(r"[^\W_]+", folded, re.UNICODE))
    need(bool(key), "empty normalized intent/goal")
    return key

def normalize_scope(raw):
    """Conservative cross-platform repo-relative lexical key, not a realpath check."""
    plain(raw, "write scope", 1000)
    s = unicodedata.normalize("NFC", raw.replace("\\", "/"))
    need(not s.startswith(("/", "~")) and ":" not in s and not any(c in s for c in '<>"|?*'),
         "absolute or unsafe path")
    parts = []
    for part in s.split("/"):
        if part in ("", "."):
            continue
        need(part != ".." and not part.endswith((" ", ".")) and not part.startswith(" "),
             "unsafe path component")
        need(not RESERVED.fullmatch(part), "reserved path component")
        canonical=unicodedata.normalize("NFC",part.casefold())
        need(canonical not in PROTECTED and not (canonical==".env" or canonical.startswith(".env.")),
             "protected metadata or potential credential path")
        parts.append(canonical)
    need(parts, "empty scope")
    return "/".join(parts)

def scopes(values):
    need(isinstance(values, list) and 0 < len(values) <= 256, "writes must be nonempty list")
    result = [normalize_scope(x) for x in values]
    need(len(set(result)) == len(result), "duplicate normalized write scope")
    return result

def overlaps(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")

def ancestors(items, key):
    found = set()
    while key in items and items[key].get("predecessor"):
        key = items[key]["predecessor"]
        need(key not in found and key in items, "invalid change lineage")
        found.add(key)
    return found

def validate_board(board):
    need(isinstance(board, dict) and type(board.get("rev")) is int and board["rev"] > 0, "invalid board rev")
    items = board.get("items")
    need(isinstance(items, dict) and len(items) <= MAX_ITEMS, "invalid items")
    registered = set()
    normalized = {}
    for key, item in items.items():
        task_id(key)
        need(isinstance(item, dict) and isinstance(item.get("state"),str) and item["state"] in STATES, f"invalid state {key}")
        text_key(item.get("intent")); text_key(item.get("goal"))
        plain(item.get("origin"), "origin")
        normalized[key] = scopes(item.get("writes"))
        deps = item.get("needs")
        need(isinstance(deps, list) and all(isinstance(d,str) for d in deps), "invalid dependencies")
        need(len(set(deps)) == len(deps) and key not in deps and all(d in items for d in deps),
             "unknown/duplicate/self dependency")
        active = [item.get(k) for k in ("owner","session","ticket")]
        if any(x is not None for x in active):
            need(all(x is not None for x in active), "partial claim identity")
            identity(active[0],"owner");identity(active[1],"session");identity(active[2],"ticket")
            need(item["state"] != "ready", "ready has active claim")
        elif item["state"] == "doing":
            raise TaskError("doing task missing claim identity")
        retired = item.get("retired_tickets", [])
        need(isinstance(retired,list) and len(retired) <= 2000, "invalid retired tickets")
        for ticket in retired + ([active[2]] if active[2] is not None else []):
            identity(ticket,"ticket")
            need(ticket not in registered, "reused ticket")
            registered.add(ticket)
        present=[item.get(f) is not None for f in RECEIPT_FIELDS]
        if any(present):
            need(all(present) and item["state"] in {"review","done"},"invalid current result receipt")
            need((item["result_owner"],item["result_session"],item["result_ticket"])==
                 (item.get("owner"),item.get("session"),item.get("ticket")),"stale result receipt")
            need(type(item["result_rev"]) is int and 0<item["result_rev"]<=board["rev"],"invalid receipt revision")
            targets=scopes(item["result_targets"])
            need(all(any(t==a or t.startswith(a+"/") for a in normalized[key]) for t in targets),
                 "result receipt outside scope")
        if "predecessor" in item:
            pred = item["predecessor"]
            need(isinstance(pred,str) and pred != key and pred in items and items[pred].get("state")=="done",
                 "change predecessor must be done")
            plain(item.get("delta"),"change delta")
            need(text_key(item["goal"]) != text_key(items[pred]["goal"]), "no distinct change goal")
            need(text_key(item["delta"]) != text_key(items[pred]["goal"]), "delta repeats old goal")
    need(sum(map(len,normalized.values())) <= MAX_SCOPES,"too many write scopes")
    # Dependency cycles and invalid lineage are configuration errors.
    colors = {}
    def visit(key):
        need(colors.get(key) != 1, "dependency cycle")
        if colors.get(key) == 2:
            return
        colors[key] = 1
        for dep in items[key]["needs"]:
            visit(dep)
        colors[key] = 2
    try:
        for key in items:
            visit(key)
            lineage = ancestors(items,key)
            need(key not in lineage, "change lineage cycle")
            if lineage:
                item=items[key]
                for previous in lineage:
                    past=items[previous]
                    need(text_key(item["goal"])!=text_key(past["goal"]), "change repeats ancestor goal")
                    need(text_key(item["delta"])!=text_key(past["goal"]), "delta repeats ancestor goal")
                    if past.get("delta"):
                        need(text_key(item["delta"])!=text_key(past["delta"]), "delta repeats ancestor delta")
    except RecursionError as exc:
        raise TaskError("dependency depth too large") from exc
    held_paths = {}
    for key,item in items.items():
        if item["state"] not in HOLD:
            continue
        for scope in normalized[key]:
            previous=held_paths.get(scope)
            need(previous is None or previous == key, f"existing held scope conflict: {key}/{previous}")
            held_paths[scope]=key
    for scope,key in held_paths.items():
        parts=scope.split("/")
        for i in range(1,len(parts)):
            other=held_paths.get("/".join(parts[:i]))
            need(other is None or other == key, f"existing held scope conflict: {key}/{other}")
    return board

def fresh(board, expected_rev):
    validate_board(board)
    need(type(expected_rev) is int and expected_rev == board["rev"], "stale board revision")

def get_item(board,key):
    task_id(key)
    need(key in board["items"], "unknown task")
    return board["items"][key]

def unique_ticket(board, new):
    identity(new,"ticket")
    for item in board["items"].values():
        need(new != item.get("ticket") and new not in item.get("retired_tickets",[]), "ticket already used")

def ready_deps(board,item):
    need(all(board["items"][d]["state"] == "done" for d in item["needs"]), "dependencies not done")

def no_duplicate(board,key):
    item = get_item(board,key)
    old_lineage = ancestors(board["items"],key)
    for other,record in board["items"].items():
        if key == other:
            continue
        if other in old_lineage:
            need(text_key(item["goal"])!=text_key(record["goal"]),f"duplicate ancestor goal: {other}")
            continue
        need(text_key(item["intent"]) != text_key(record["intent"])
             and text_key(item["goal"]) != text_key(record["goal"]),
             f"duplicate intent/goal: {other}")

def no_held_overlap(board,key):
    own = scopes(get_item(board,key)["writes"])
    for other,record in board["items"].items():
        if key != other and record["state"] in HOLD:
            need(not any(overlaps(a,b) for a in own for b in scopes(record["writes"])),
                 f"held scope conflict: {other}")

def member(board,key,owner,session,ticket):
    item = get_item(board,key)
    for value,name in ((owner,"owner"),(session,"session"),(ticket,"ticket")):
        identity(value,name)
    need(item["state"] in HOLD and (item.get("owner"),item.get("session"),item.get("ticket")) ==
         (owner,session,ticket), "stale or unauthorized ticket")
    return item

def revised(board,key,updates):
    out = copy.deepcopy(board)
    out["rev"] += 1
    out["items"][key].update(updates)
    return validate_board(out)

def claim(board, task_id, owner, session, ticket, expected_rev, *, now):
    fresh(board,expected_rev)
    item = get_item(board,task_id)
    need(item["state"] == "ready", "task not ready")
    identity(owner,"owner"); identity(session,"session"); unique_ticket(board,ticket)
    ready_deps(board,item); no_duplicate(board,task_id); no_held_overlap(board,task_id)
    return revised(board,task_id,dict(state="doing",owner=owner,session=session,ticket=ticket,
                                     claimed_at=timestamp(now),updated=now))

def authorize_write(board, task_id, owner, session, ticket, targets, expected_rev):
    fresh(board,expected_rev)
    item=member(board,task_id,owner,session,ticket)
    need(item["state"] == "doing", "only doing owner may write")
    ready_deps(board,item); no_duplicate(board,task_id); no_held_overlap(board,task_id)
    requested = scopes(targets)
    allowed = scopes(item["writes"])
    need(all(any(t == a or t.startswith(a+"/") for a in allowed) for t in requested),
         "target outside claim scope")
    return requested

def claim_outcome(board, task_id, owner, session, ticket):
    """Current authority only; not_current is NOT proof no prior side effect occurred."""
    validate_board(board)
    identity(owner,"owner");identity(session,"session");identity(ticket,"ticket")
    item=get_item(board,task_id)
    if ticket in item.get("retired_tickets",[]):
        return "retired"
    if item["state"] in HOLD and (item.get("owner"),item.get("session"),item.get("ticket"))==(owner,session,ticket):
        return "owned"
    return "not_current"

def handoff(board,task_id,owner,session,ticket,new_owner,new_session,new_ticket,expected_rev,*,stopped_evidence,checkpoint,now):
    fresh(board,expected_rev)
    item=member(board,task_id,owner,session,ticket)
    identity(new_owner,"new owner"); identity(new_session,"new session"); unique_ticket(board,new_ticket)
    need(new_session!=session,"handoff requires distinct new session")
    plain(stopped_evidence,"old worker stopped evidence"); plain(checkpoint,"checkpoint")
    timestamp(now)
    # Transfer does not resolve a blocked task or permit writing in review.
    retired=list(item.get("retired_tickets",[]))+[ticket]
    changes=dict(owner=new_owner,session=new_session,ticket=new_ticket,
        retired_tickets=retired,last_handoff={"from_owner":owner,"from_session":session,
        "stopped_evidence":stopped_evidence,"checkpoint":checkpoint,"at":now},updated=now)
    # A receipt bound to the retired ticket is no longer current; Git history/checkpoint retains it.
    changes.update({field:None for field in RECEIPT_FIELDS})
    return revised(board,task_id,changes)

def transition(board,task_id,owner,session,ticket,new_state,expected_rev,*,evidence,now,reviewer=None):
    fresh(board,expected_rev)
    item=member(board,task_id,owner,session,ticket)
    need((item["state"],new_state) in {("doing","blocked"),("blocked","doing"),
        ("review","doing"),("review","done")}, "invalid transition; use accept_result for review")
    plain(evidence,"evidence");timestamp(now)
    if new_state == "doing":
        ready_deps(board,item); no_duplicate(board,task_id); no_held_overlap(board,task_id)
    change=dict(state=new_state,evidence=evidence,updated=now)
    if new_state in {"doing","blocked"}:
        change.update({field:None for field in RECEIPT_FIELDS})
    if new_state == "done":
        need(all(item.get(f) is not None for f in RECEIPT_FIELDS),"review has no current scoped result receipt")
        need((item["result_owner"],item["result_session"],item["result_ticket"])==(owner,session,ticket),
             "review result ticket is stale")
        identity(reviewer,"reviewer")
        need(reviewer.casefold()!=owner.casefold(),"independent reviewer required")
        change.update(reviewed_by=reviewer,finished_at=now)
    return revised(board,task_id,change)

def accept_result(board,task_id,owner,session,ticket,targets,expected_rev,*,evidence,now):
    """Final cooperative receipt gateway: verify current claim and exact declared scope."""
    normalized=authorize_write(board,task_id,owner,session,ticket,targets,expected_rev)
    plain(evidence,"evidence");timestamp(now)
    return revised(board,task_id,dict(state="review",evidence=evidence,updated=now,
        result_targets=normalized,result_ticket=ticket,result_owner=owner,
        result_session=session,result_rev=board["rev"]+1))

def add_change(board,new_task_id,predecessor_id,intent,goal,writes,needs,origin,delta,expected_rev,*,now):
    fresh(board,expected_rev)
    task_id(new_task_id); pred=get_item(board,predecessor_id)
    need(new_task_id not in board["items"],"task id exists")
    need(pred["state"]=="done","predecessor not done")
    text_key(intent); text_key(goal)
    need(text_key(goal)!=text_key(pred["goal"]),"new goal must differ")
    plain(origin,"origin");plain(delta,"delta");timestamp(now)
    need(text_key(delta)!=text_key(pred["goal"]),"delta repeats predecessor")
    scopes(writes)
    need(isinstance(needs,list),"needs must be list")
    out=copy.deepcopy(board);out["rev"]+=1
    out["items"][new_task_id]=dict(intent=intent,goal=goal,writes=copy.deepcopy(writes),
        needs=copy.deepcopy(needs),origin=origin,delta=delta,predecessor=predecessor_id,
        state="ready",updated=now)
    validate_board(out);no_duplicate(out,new_task_id)
    return out

def _load_bytes(path):
    p=Path(path)
    need(not p.is_symlink(),"board symlink prohibited")
    st=p.stat()
    need(stat.S_ISREG(st.st_mode) and st.st_size<=MAX_BOARD,"invalid/oversized board file")
    raw=p.read_bytes()
    need(len(raw)<=MAX_BOARD,"oversized board")
    def pairs(pairs):
        out={}
        for k,v in pairs:
            need(k not in out,"duplicate JSON key")
            out[k]=v
        return out
    try:
        board=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda value: (_ for _ in ()).throw(TaskError("nonfinite JSON value")))
    except (UnicodeDecodeError,json.JSONDecodeError,RecursionError) as exc:
        raise TaskError("invalid JSON board") from exc
    validate_board(board)
    return board, hashlib.sha256(raw).hexdigest()

def read_board(path):
    return _load_bytes(path)

def apply_board(path,expected_sha,expected_rev,operation):
    """Trusted coordinator-only file CAS. Busy lock means stop/reconcile, never steal."""
    path=Path(path).absolute()
    need(isinstance(expected_sha,str) and re.fullmatch("[0-9a-f]{64}",expected_sha),"invalid expected SHA256")
    need(callable(operation),"invalid operation")
    need(path.parent.resolve()==path.parent and not path.is_symlink(),"unsafe board path")
    lock=path.with_name(path.name+".lock")
    try:
        fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError as exc:
        raise TaskError("board busy; do not steal lock") from exc
    lock_stat=os.fstat(fd)
    marker=os.urandom(16).hex().encode("ascii")
    tmp=None
    def owns_lock():
        try:
            observed=lock.lstat()
            return (stat.S_ISREG(observed.st_mode) and
                    (observed.st_dev,observed.st_ino)==(lock_stat.st_dev,lock_stat.st_ino)
                    and lock.read_bytes()==marker)
        except OSError:
            return False
    try:
        try:
            os.write(fd,marker)
            os.fsync(fd)
        finally:
            os.close(fd)
        need(owns_lock(),"local lock lost; reconcile")
        board,sha=read_board(path)
        fresh(board,expected_rev)
        need(sha==expected_sha,"stale board SHA256")
        out=operation(copy.deepcopy(board))
        validate_board(out)
        need(out["rev"]==board["rev"]+1,"operation must advance board exactly once")
        raw=(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")
        need(len(raw)<=MAX_BOARD,"oversized result board")
        # Check once more before replacement; this protects cooperating writers,
        # but a non-cooperating editor may still bypass the local lock.
        _,current=read_board(path)
        need(current==sha,"board changed during operation")
        need(owns_lock(),"local lock lost; reconcile")
        with tempfile.NamedTemporaryFile(mode="wb",dir=path.parent,suffix=".tmp",delete=False) as f:
            tmp=Path(f.name);f.write(raw);f.flush();os.fsync(f.fileno())
        need(owns_lock(),"local lock lost before replacement; reconcile")
        os.replace(tmp,path);tmp=None
        # If readback fails after replace, reconcile the ticket/receipt from source.
        result,new_sha=read_board(path)
        need(new_sha==hashlib.sha256(raw).hexdigest() and result==out,"post-write readback failed; reconcile")
        return result
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)
        # Never remove a changed/replacement marker. If writing the marker failed
        # or ownership is uncertain, leave the lock for explicit reconciliation.
        if owns_lock():
            try: lock.unlink()
            except FileNotFoundError: pass

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("board",type=Path,help="isolated/local board; never a remote API")
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("check")
    for name in ("claim","authorize","accept","transition","handoff","outcome"):
        s=sub.add_parser(name)
        for key in ("task_id","owner","session","ticket"):s.add_argument(key)
        if name!="outcome":s.add_argument("--rev",type=int,required=True)
        if name in ("claim","accept","transition","handoff"):
            s.add_argument("--sha",required=True);s.add_argument("--now",required=True)
        if name in ("authorize","accept"):s.add_argument("--targets",nargs="+",required=True)
        if name in ("accept","transition"):s.add_argument("--evidence",required=True)
        if name=="transition":s.add_argument("--state",required=True);s.add_argument("--reviewer")
        if name=="handoff":
            for key in ("new_owner","new_session","new_ticket","stopped_evidence","checkpoint"):
                s.add_argument("--"+key.replace("_","-"),required=True)
    args=p.parse_args()
    board,sha=read_board(args.board)
    if args.command=="check":
        result={"rev":board["rev"],"sha256":sha,"items":len(board["items"])}
    else:
        ident=(args.task_id,args.owner,args.session,args.ticket)
        if args.command=="outcome":result=claim_outcome(board,*ident)
        elif args.command=="authorize":result=authorize_write(board,*ident,args.targets,args.rev)
        else:
            if args.command=="claim":
                op=lambda b:claim(b,*ident,args.rev,now=args.now)
            elif args.command=="accept":
                op=lambda b:accept_result(b,*ident,args.targets,args.rev,evidence=args.evidence,now=args.now)
            elif args.command=="transition":
                op=lambda b:transition(b,*ident,args.state,args.rev,evidence=args.evidence,now=args.now,reviewer=args.reviewer)
            else:
                op=lambda b:handoff(b,*ident,args.new_owner,args.new_session,args.new_ticket,args.rev,stopped_evidence=args.stopped_evidence,checkpoint=args.checkpoint,now=args.now)
            result=apply_board(args.board,args.sha,args.rev,op)
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    try: main()
    except (TaskError,OSError,TypeError,ValueError) as exc:
        raise SystemExit(str(exc))
