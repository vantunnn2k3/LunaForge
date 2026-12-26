"""Scoped metadata index, not a provider connector or remote authorization service.

Caller must establish owner-approved scope, read fresh provider metadata using
authorized connectors, verify ancestor chain (storage.py), and CAS repository
blob under current tasks.py ticket. Nothing here fetches/opens/deletes a file.
"""
import copy
import datetime as dt
import json
import re
import unicodedata
from urllib.parse import urlsplit

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
REF = re.compile(r"[0-9a-f]{40}\Z")
BAD = re.compile(r"(?i)(?:sk-[a-z0-9_-]{12,}|AIza[a-zA-Z0-9_-]{20,}|gh[pousr]_[a-zA-Z0-9_]{12,}|bearer\s+[\w.-]{8,}|(?:api.?key|password|cookie|access.?token|secret)\s*[:=]\s*[^\s]{4,})")
FIELDS = set("resource_id scope category tags aliases provider locator version updated_at size content_hash summary source license access verification last_checked related supersedes".split())
OBS = ("resource_id","scope","provider","locator","version","updated_at","content_hash","access")
ACCESSES = {"owner-only","public-reference"}
MAX_RECORDS = 2000

def need(ok, why):
    if not ok:
        raise ValueError(why)

def ident(x, name):
    need(isinstance(x,str) and ID.fullmatch(x) and not BAD.search(x), "invalid "+name)
    return x

def small(x, name, *, optional=False, limit=300):
    if x is None and optional:
        return
    need(isinstance(x,str) and bool(x.strip()) and len(x)<=limit and not BAD.search(x)
         and not any(ord(c)<32 for c in x), "invalid "+name)
    # Strip credential-bearing URLs from all metadata strings, not just locators.
    for u in re.findall(r"https?://[^\s<>]+",x):
        p=urlsplit(u)
        need(p.scheme=="https" and p.netloc and not p.username and not p.password
             and not p.query and not p.fragment, "unsafe URL in "+name)

def time_or_unknown(x,name):
    if x is None:
        return
    small(x,name)
    try:
        d=dt.datetime.fromisoformat(x.replace("Z","+00:00"))
        need(d.tzinfo is not None,"timestamp requires timezone")
    except (ValueError,TypeError) as e:
        raise ValueError("invalid "+name) from e

def strings(x,name,ids=False):
    need(type(x) is list and len(x)<=32,"invalid "+name)
    for v in x:
        if ids: ident(v,name)
        else: small(v,name,limit=100)
    need(len(set(x))==len(x),"duplicate "+name)

def registry_folders(registry):
    """Validate all route bindings, including reserved non-resource containers."""
    need(type(registry) is dict and type(registry.get("rev")) is int and registry["rev"]>0,
         "invalid registry revision")
    projects=registry.get("projects")
    shared=registry.get("shared")
    workspace=registry.get("workspace")
    need(type(projects) is dict and 0<len(projects)<=500 and type(shared) is dict and type(workspace) is dict,
         "invalid registry scopes")
    need(shared.get("visibility")==workspace.get("visibility")=="owner-only","unverified shared/workspace privacy")
    assigned=set()
    repos=set()
    def folder(x):
        ident(x,"registered folder")
        need(x not in assigned,"duplicate or cross-scope folder binding")
        assigned.add(x)
    def repo(x):
        need(isinstance(x,str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",x)
             and not BAD.search(x) and x.casefold() not in repos,"invalid or shared repository binding")
        repos.add(x.casefold())
    for key in ("folder_id","projects_folder_id","parent_id"):
        folder(workspace.get(key))
    for key in ("workspace_shared_folder_id","skill_references_folder_id",
                "templates_folder_id","shared_resources_folder_id"):
        folder(shared.get(key))
    for key in ("handoff_root_folder_id","daily_handoff_folder_id","legacy_project_reference_parent_id"):
        if key in shared: folder(shared[key])
    repo(shared.get("canonical_memory"))
    for scope,p in projects.items():
        ident(scope,"project ID")
        need(scope!="shared" and type(p) is dict and p.get("status") in {"active","paused","archived"}
             and p.get("visibility")=="owner-only" and p.get("root_parent_id")==workspace["projects_folder_id"]
             and type(p.get("folders")) is dict and len(p["folders"])<=100,"invalid project route")
        folder(p.get("root_folder_id"))
        for k,v in p["folders"].items():
            ident(k,"category")
            folder(v)
        repo(p.get("repository"))
    return assigned

def scope_info(registry,scope):
    ident(scope,"scope")
    reserved=registry_folders(registry)
    if scope=="shared":
        shared=registry["shared"]
        allowed={shared[k] for k in ("workspace_shared_folder_id","skill_references_folder_id",
                 "templates_folder_id","shared_resources_folder_id")}
        repo=shared["canonical_memory"]
    else:
        project=registry["projects"].get(scope,{})
        need(project.get("status")=="active","unknown/inactive project")
        allowed={project["root_folder_id"],*project["folders"].values()}
        repo=project["repository"]
    return allowed,repo,reserved

def record_valid(r,scope,registry):
    parents,repo,reserved=scope_info(registry,scope)
    need(type(r) is dict and set(r)==FIELDS,"invalid record fields")
    ident(r["resource_id"],"resource ID")
    need(r["scope"]==scope,"scope mismatch")
    for n in ("category","summary","source","license","version","verification"):
        small(r[n],n,optional=n in {"license","version","source"},limit=500)
    for n in ("tags","aliases","related","supersedes"):
        strings(r[n],n,ids=n in {"related","supersedes"})
    for n in ("updated_at","last_checked"): time_or_unknown(r[n],n)
    need(r["size"] is None or type(r["size"]) is int and r["size"]>=0,"invalid size")
    need(r["content_hash"] is None or isinstance(r["content_hash"],str) and HASH.fullmatch(r["content_hash"]),"invalid SHA256")
    need(r["access"] in ACCESSES,"unknown access")
    loc=r["locator"]; provider=r["provider"]
    need(type(loc) is dict,"invalid locator")
    if provider=="drive":
        need(set(loc)=={"file_id","parent_id"},"invalid Drive fields")
        for k in loc: ident(loc[k],k)
        need(loc["parent_id"] in parents and loc["file_id"] not in reserved and r["access"]=="owner-only",
             "Drive locator outside permitted parent/access")
    elif provider=="github":
        need(set(loc)=={"repository","path","ref"} and loc["repository"]==repo and r["access"]=="owner-only","GitHub scope/access mismatch")
        small(loc["path"],"path")
        path=loc["path"]
        need(not path.startswith("/") and "\\" not in path and not any(p in {"",".",".."} for p in path.split("/"))
             and not any(c in path for c in ":?#"),"invalid repo path")
        protected={".git",".codex",".aws",".ssh",".env","credentials.json","secrets.json","id_rsa","id_ed25519"}
        need(not any(part.casefold() in protected or part.casefold().startswith(".env.")
                     for part in path.split("/")),"protected path")
        need(isinstance(loc["ref"],str) and REF.fullmatch(loc["ref"]),"exact Git ref required")
    elif provider=="web":
        need(scope=="shared" and r["access"]=="public-reference" and set(loc)=={"url"},"web references shared/public only")
        small(loc["url"],"URL")
        p=urlsplit(loc["url"])
        need(p.scheme=="https" and p.netloc and not p.username and not p.password and not p.query and not p.fragment,
             "unsafe web URL")
        # Only explicitly approved public official reference host(s); new hosts need reviewed allowlist.
        need(p.netloc=="docs.kicad.org","web host not approved")
    else:
        raise ValueError("unknown provider")
    need(r["resource_id"] not in r["supersedes"] and r["resource_id"] not in r["related"],"self-reference")
    return r

def validate(index,scope,registry):
    scope_info(registry,scope)
    need(type(index) is dict and set(index)=={"rev","scope","resources"} and index["scope"]==scope
         and type(index["rev"]) is int and index["rev"]>=0 and type(index["resources"]) is dict
         and len(index["resources"])<=MAX_RECORDS,"invalid scoped index")
    locations=set()
    for key,r in index["resources"].items():
        record_valid(r,scope,registry)
        need(key==r["resource_id"],"resource key mismatch")
        loc=json.dumps(["drive",r["locator"]["file_id"]] if r["provider"]=="drive"
                       else [r["provider"],r["locator"]],sort_keys=True,ensure_ascii=False)
        need(loc not in locations,"duplicate exact locator")
        locations.add(loc)
    return copy.deepcopy(index)

def norm(x):
    x=unicodedata.normalize("NFKC",x).casefold()
    return " ".join(x.split())

def summary(r):
    return {k:copy.deepcopy(r[k]) for k in ("resource_id","scope","category","provider","locator","version",
          "summary","source","license","access","verification","last_checked","updated_at","size","content_hash")}

def search(index,scope,registry,query,*,limit=3):
    b=validate(index,scope,registry)
    need(type(limit) is int and 1<=limit<=10,"result limit 1..10")
    need(isinstance(query,str) and len(query)<=150,"invalid query")
    if not query.strip(): return []
    small(query,"query",limit=150)
    q=norm(query)
    scored=[]
    for k,r in b["resources"].items():
        target=norm(k)
        aliases=list(map(norm,r["aliases"]))
        tags=list(map(norm,r["tags"]))
        loc=[norm(v) for v in r["locator"].values()]
        cat=norm(r["category"]); desc=norm(r["summary"])
        if q==target: score=100
        elif q in aliases: score=90
        elif q in loc: score=85
        elif q in tags: score=80
        elif q==cat: score=70
        elif any(q in v for v in [target,*aliases,*tags,*loc,cat,desc]): score=50
        else: continue
        scored.append((-score,k,r))
    return [summary(r) for _,_,r in sorted(scored)[:limit]]

def authorize(index,scope,registry,resource_id,observed):
    b=validate(index,scope,registry)
    ident(resource_id,"resource ID")
    r=b["resources"].get(resource_id)
    need(r is not None,"not found in this scope; verify source")
    need(type(observed) is dict and set(observed)==set(OBS)|{"allowed"}
         and observed["allowed"] is True,"fresh live authority required")
    need(r["version"] is not None and r["updated_at"] is not None,"version/freshness unknown")
    need(all(json.dumps(observed[k],sort_keys=True,ensure_ascii=False)==json.dumps(r[k],sort_keys=True,ensure_ascii=False) for k in OBS),
         "metadata changed or access mismatch: HOLD and re-index")
    return summary(r)

def duplicates(index,scope,registry,record):
    b=validate(index,scope,registry)
    r=record_valid(record,scope,registry)
    h=r["content_hash"]
    if not h: return []
    return sorted(k for k,v in b["resources"].items()
                  if k!=r["resource_id"] and v["content_hash"]==h and v["access"]==r["access"])

def apply_delta(index,scope,registry,*,expected_rev,upserts,removals):
    b=validate(index,scope,registry)
    need(type(expected_rev) is int and expected_rev==b["rev"],"stale revision: reconcile before retry")
    need(type(upserts) is list and type(removals) is list,"invalid delta")
    strings(removals,"removals",ids=True)
    seen=set()
    for r in upserts:
        record_valid(r,scope,registry)
        k=r["resource_id"]
        need(k not in seen and k not in removals,"conflicting delta")
        seen.add(k)
        b["resources"][k]=copy.deepcopy(r)
    for k in removals:
        need(k in b["resources"],"missing removal: reconcile")
        del b["resources"][k]
    if b["resources"]!=index["resources"]: b["rev"]+=1
    return validate(b,scope,registry)

class Cache:
    """In-memory, no cached private content. Live authority is always required."""
    def __init__(self):
        self._records={}
        self.hits=0
        self.misses=0
    def invalidate(self,scope,resource_id):
        self._records.pop((scope,resource_id),None)
    def get(self,index,scope,registry,resource_id,observed):
        key=(scope,resource_id)
        try:
            row=authorize(index,scope,registry,resource_id,observed)
        except ValueError:
            self.invalidate(scope,resource_id)
            raise
        fingerprint=json.dumps([index["resources"][resource_id],observed],sort_keys=True,ensure_ascii=False)
        previous=self._records.get(key)
        if previous is not None and previous[0]==fingerprint:
            self.hits+=1
            return copy.deepcopy(previous[1])
        self.misses+=1
        self._records[key]=(fingerprint,row)
        return copy.deepcopy(row)

def main():
    """Read-only coordinator CLI, use an authorized local ai-memory checkout."""
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description="Scoped candidate metadata lookup; verify provider before opening or sharing")
    parser.add_argument("--root",default=".",help="Authorized ai-memory checkout root")
    parser.add_argument("--scope",required=True)
    parser.add_argument("--query",required=True)
    parser.add_argument("--limit",type=int,default=3)
    a=parser.parse_args()
    ident(a.scope,"scope")
    root=Path(a.root).resolve()
    registry_path=root/"projects.json"
    index_path=root/"resources"/(a.scope+".json")
    for p in (registry_path,index_path):
        need(p.resolve().is_relative_to(root) and p.is_file() and p.stat().st_size<=2_000_000
             and not p.is_symlink(),"metadata file outside checkout or unavailable")
    def load_json(p):
        def pairs(seq):
            d={}
            for k,v in seq:
                need(k not in d,"duplicate JSON key")
                d[k]=v
            return d
        return json.loads(p.read_text(encoding="utf-8"),object_pairs_hook=pairs)
    registry=load_json(registry_path)
    index=load_json(index_path)
    print(json.dumps({"status":"CANDIDATES_ONLY_VERIFY_LIVE", "scope":a.scope,
                      "results":search(index,a.scope,registry,a.query,limit=a.limit)},
                     ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
