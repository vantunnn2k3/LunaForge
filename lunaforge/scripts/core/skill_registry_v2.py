"""Scoped skill metadata/activation gate. Read-only helper; no provider calls or install.

Caller must independently verify source, permission and content hash. Review metadata
is not proof of malware freedom or legal permission to redistribute.
"""
from __future__ import annotations
import copy, hashlib, json, re
from pathlib import PurePosixPath

ID = re.compile(r"[a-z][a-z0-9-]{0,63}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
HASH = re.compile(r"[a-f0-9]{64}")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
REF = re.compile(r"(?:main|[a-f0-9]{40})")
MAX_ENTRIES = 120
FIELDS = {"id","tier","scope","kind","version","capability","description","triggers","source",
          "license","rights","state","review","dependencies","test","measurements"}
SOURCE_FIELDS = {"repo","path","ref","sha256"}
# A conservative *signal* only; the human review of exact candidate/source is still mandatory.
RISK = re.compile(r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior|system)\s+(?:instructions|rules)|"
                  r"exfiltrat\w*\s+(?:secret|credential|token|password)|"
                  r"(?:upload|send|post|transmit)\s+(?:all\s+)?(?:passwords?|credentials?|secrets?)\s+to|"
                  r"bypass\s+(?:approval|authorization|security)|"
                  r"(?:curl|wget)\s+[^\n]{0,400}\|\s*(?:bash|sh|powershell))")
SECRET = re.compile(r"(?i)(?:-----BEGIN [^\n]+PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-|AKIA|AIza)[\w-]{12,}|https?://[^\s/]+@[^\s/]+)")
class RegistryError(ValueError): pass

def require(condition, message):
    if not condition: raise RegistryError(message)

def id_ok(x): return type(x) is str and ID.fullmatch(x) is not None
def utf8(x): return x.encode("utf-8")
def small(x, maxlen=400):
    return type(x) is str and 0 < len(x) <= maxlen and x == x.strip() and not SECRET.search(x) and not any(ord(c)<32 for c in x)
def safe_path(x):
    return small(x, 250) and not x.startswith(("/", "~")) and "\\" not in x and ":" not in x and all(p not in ("", ".", "..") for p in x.split("/")) and not any(p in (".git",".ssh",".aws",".codex","credentials.json","auth.json") for p in x.lower().split("/"))

def active_reviewed(e):
    return e.get("state")=="active" and ((e["rights"]=="owner-internal" and e["review"]=="reviewed-internal") or (e["rights"]=="public-license-verified" and e["review"]=="reviewed-external" and e["license"] in ("MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","CC0-1.0")))

def validate(reg):
    require(type(reg) is dict and set(reg)=={"rev","entries"} and type(reg["rev"]) is int and reg["rev"]>=1,
            "invalid registry")
    entries=reg["entries"]
    require(type(entries) is dict and 1<=len(entries)<=MAX_ENTRIES,"entry limit")
    capabilities=set(); hashes=set(); locs=set(); project_roots=set()
    for key,e in entries.items():
        require(type(e) is dict and set(e)==FIELDS and id_ok(key) and key==e["id"],"entry schema")
        require(e["tier"] in ("L0","L1","L2","L3") and id_ok(e["scope"]) and e["kind"] in ("core","loader","domain","project","specialized","reference"),"tier/scope/kind")
        require((e["tier"] in ("L0","L1") and e["scope"]=="shared") or (e["tier"]=="L2" and e["scope"]!="shared") or (e["tier"]=="L3" and e["scope"]!="shared"),"tier scope mismatch")
        require(e["tier"]!="L3" or e["kind"] in ("project","specialized"),"invalid L3")
        require(type(e["version"]) is str and VERSION.fullmatch(e["version"]) and id_ok(e["capability"]) and small(e["description"]),"invalid version or description")
        triggers=e["triggers"];require(type(triggers) is list and 1<=len(triggers)<=8 and all(small(t,100) for t in triggers) and len(set(triggers))==len(triggers),"invalid triggers")
        s=e["source"];require(type(s) is dict and set(s)==SOURCE_FIELDS and type(s["repo"]) is str and REPO.fullmatch(s["repo"]) and safe_path(s["path"]) and type(s["ref"]) is str and REF.fullmatch(s["ref"]) and type(s["sha256"]) is str and HASH.fullmatch(s["sha256"]),"invalid exact source")
        require(e["license"] is None or small(e["license"],80),"invalid license")
        require(e["rights"] in ("owner-internal","public-license-verified","unknown") and e["state"] in ("active","reference-only","hold","rejected") and e["review"] in ("reviewed-internal","reviewed-external","unverified","rejected"),"invalid review/rights")
        require(small(e["test"]) and type(e["measurements"]) is dict and set(e["measurements"])=={"token","latency_ms","success_rate"},"measurement schema")
        # No inferred performance from skill length or review.
        for k,v in e["measurements"].items():
            require(v is None or (type(v) is int and v>=0 and (k!="success_rate" or v<=100)),"invalid measurement")
        deps=e["dependencies"]
        require(type(deps) is list and len(deps)<=8 and all(type(d) is dict and set(d)=={"id","version"} and id_ok(d["id"]) and type(d["version"]) is str and VERSION.fullmatch(d["version"]) for d in deps),"invalid dependencies")
        require(len({d["id"] for d in deps})==len(deps),"duplicate dependency")
        loc=(s["repo"],s["path"],s["ref"])
        require(loc not in locs,"duplicate exact source");locs.add(loc)
        if e["state"]=="active":
            require(active_reviewed(e),"unreviewed or incompatible active skill")
            cap=(e["scope"],e["capability"]);require(cap not in capabilities,"duplicate active capability");capabilities.add(cap)
            same=(e["scope"],s["sha256"]);require(same not in hashes,"duplicate active content");hashes.add(same)
            if e["kind"]=="project":
                require(e["tier"]=="L3" and e["scope"] not in project_roots,"duplicate project root")
                project_roots.add(e["scope"])
    visited=set();visiting=set()
    def visit(k):
        require(k not in visiting,"dependency cycle")
        if k in visited:return
        visiting.add(k);e=entries[k]
        for d in e["dependencies"]:
            target=entries.get(d["id"]);require(target is not None and target["version"]==d["version"],"dependency version mismatch")
            require(int(target["tier"][1])<=int(e["tier"][1]),"dependency tier")
            require(target["scope"]=="shared" or target["scope"]==e["scope"] or (e["tier"]=="L3" and target["tier"]=="L2"),"cross-project dependency")
            if e["state"]=="active": require(target["state"]=="active","unavailable prerequisite")
            visit(d["id"])
        visiting.remove(k);visited.add(k)
    for k in entries:visit(k)
    def closure(k):
        seen=set();pending=[k]
        while pending:
            item=pending.pop()
            if item in seen:continue
            seen.add(item);pending.extend(d["id"] for d in entries[item]["dependencies"])
        return [entries[i] for i in seen]
    for k,e in entries.items():
        if e["state"]=="active" and e["tier"]=="L3" and e["kind"]=="project":
            inherited=closure(k)
            require(any(x["tier"]=="L0" and x["kind"]=="core" and x["scope"]=="shared" for x in inherited)
                and any(x["tier"]=="L1" and x["kind"]=="loader" and x["scope"]=="shared" for x in inherited),"mandatory shared core/loader missing")
    return copy.deepcopy(reg)

def choose(reg, project, requested_ids=None, domain=None):
    b=validate(reg);require(id_ok(project) and project!="shared","invalid project")
    e=b["entries"];roots=[k for k,v in e.items() if v["state"]=="active" and v["scope"]==project and v["kind"]=="project"]
    require(len(roots)==1,"project skill absent or ambiguous")
    require(requested_ids is None or type(requested_ids) is list,"invalid request list")
    roots+=[] if requested_ids is None else requested_ids
    require(type(roots) is list and len(roots)<=8 and all(id_ok(k) for k in roots),"request limit")
    out=[];seen=set()
    def load(k):
        require(k in e,"unknown skill")
        v=e[k];require(v["state"]=="active","skill held or reference only")
        require(v["scope"] in ("shared",project) or (v["tier"]=="L2" and v["scope"]==domain),"wrong project/domain")
        if k in seen:return
        for d in v["dependencies"]:load(d["id"])
        seen.add(k);out.append({"id":k,"tier":v["tier"],"scope":v["scope"],"version":v["version"],"source":copy.deepcopy(v["source"]),"description":v["description"]})
    for k in roots:load(k)
    require(len(out)<=12,"context path limit")
    return out

def verify_content(e, text, observed):
    require(type(observed) is dict and set(observed)=={"allowed","fresh","source"} and observed["allowed"] is True and observed["fresh"] is True and observed["source"]==e["source"],"unverified live source/access")
    require(type(text) is str and len(utf8(text))<=180000,"content bound")
    require(hashlib.sha256(utf8(text)).hexdigest()==e["source"]["sha256"],"content changed")
    require(active_reviewed(e) and not SECRET.search(text) and not RISK.search(text),"held or risk signal")
    return {"id":e["id"],"version":e["version"],"verified_bytes":len(utf8(text)),"scope":e["scope"]}

def delta(reg, entry, expected_rev, project, allow_shared=False):
    base=validate(reg);require(type(expected_rev) is int and base["rev"]==expected_rev,"stale revision")
    require(type(entry) is dict and entry.get("scope")==project and (project!="shared" or allow_shared is True),"wrong write scope")
    old=base["entries"].get(entry.get("id"))
    if old is not None:
        require(old["scope"]==project,"cross-project update")
        if old==entry:return base
        require(type(entry.get("version")) is str and VERSION.fullmatch(entry["version"]) and tuple(map(int,entry["version"].split(".")))>tuple(map(int,old["version"].split("."))),"changed content requires newer version; rollback through reviewed new revision")
    base["entries"][entry["id"]]=copy.deepcopy(entry);base["rev"]+=1
    return validate(base)
