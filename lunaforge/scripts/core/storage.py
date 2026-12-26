"""Pure Drive routing/deduplication policy. No network, credentials, or file writes.

Trusted coordinator must read fresh provider metadata under exact project scope,
verify permissions and use the official connector. A plan is not execution.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import unicodedata

class StorageError(ValueError):
    pass

FOLDER = "application/vnd.google-apps.folder"
SLUG = re.compile(r"[a-z][a-z0-9-]{0,63}")
DRIVE_ID = re.compile(r"[A-Za-z0-9_-]{3,128}")
SHA256 = re.compile(r"[0-9a-f]{64}")
CREDENTIAL_SHAPE = re.compile(r"(?:sk[-_][A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,}|AIza[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|eyJ[A-Za-z0-9_-]{30,})")

def need(condition,message):
    if not condition: raise StorageError(message)

def identifier(value, label):
    need(isinstance(value,str) and DRIVE_ID.fullmatch(value) is not None, f"invalid {label}")
    need(not CREDENTIAL_SHAPE.search(value), f"credential-shaped {label} rejected")
    return value

def slug(value,label):
    need(isinstance(value,str) and SLUG.fullmatch(value) is not None, f"invalid {label}")
    return value

def file_name(value):
    need(isinstance(value,str) and 0<len(value)<=255 and value==value.strip()
         and value not in (".","..") and "/" not in value and "\\" not in value
         and not any(unicodedata.category(c) in ("Cc","Cf","Cs") for c in value),
         "invalid file name")
    need(not CREDENTIAL_SHAPE.search(value),"credential-shaped file name rejected")
    return value

def digest(value):
    need(isinstance(value,str) and SHA256.fullmatch(value) is not None,"invalid SHA256")
    return value

def size_int(value):
    if isinstance(value,str) and re.fullmatch(r"[0-9]{1,20}",value):
        value=int(value)
    need(type(value) is int and 0<=value<=2**63-1,"invalid size")
    return value

def validate_registry(registry):
    need(isinstance(registry,dict) and type(registry.get("rev")) is int and registry["rev"]>0,
         "invalid registry revision")
    projects=registry.get("projects")
    need(isinstance(projects,dict) and 0<len(projects)<=500,"invalid projects")
    workspace=registry.get("workspace")
    reserved=set()
    if workspace is not None:
        need(isinstance(workspace,dict) and workspace.get("visibility")=="owner-only","invalid workspace visibility")
        outer=identifier(workspace.get("folder_id"),"workspace folder")
        container=identifier(workspace.get("projects_folder_id"),"projects folder")
        parent=identifier(workspace.get("parent_id"),"workspace parent")
        need(len({outer,container,parent})==3,"workspace folder chain overlap")
        reserved={outer,container,parent}
    assigned={}
    for key,p in projects.items():
        slug(key,"project ID")
        need(isinstance(p,dict) and isinstance(p.get("status"),str) and p["status"] in {"active","paused","archived"},
             "invalid project status")
        need(p.get("visibility")=="owner-only","unverified project visibility")
        root=identifier(p.get("root_folder_id"),"project root")
        if workspace is not None:
            need(p.get("root_parent_id")==container,"project root must belong to workspace Projects")
        need(root not in reserved,"project root overlaps workspace metadata")
        entries=p.get("folders")
        need(isinstance(entries,dict) and len(entries)<=100,"invalid route map")
        per_project=set()
        for category,folder in entries.items():
            slug(category,"category")
            identifier(folder,"target folder")
            need(folder not in reserved,"project target overlaps workspace metadata")
            need(folder not in per_project,"duplicate folder in project route")
            per_project.add(folder)
            need(assigned.get(folder,key)==key,"cross-project folder overlap")
            assigned[folder]=key
        need(assigned.get(root,key)==key,"cross-project root overlap")
        assigned[root]=key
    shared=registry.get("shared",{})
    need(isinstance(shared,dict),"invalid shared registry")
    if shared:
        need(shared.get("visibility")=="owner-only","unverified shared visibility")
        shared_ids=set()
        for key,value in shared.items():
            if key.endswith("_folder_id") or key=="legacy_project_reference_parent_id":
                folder=identifier(value,"shared folder")
                need(folder not in assigned and folder not in reserved,"project/workspace and shared folder overlap")
                need(folder not in shared_ids,"duplicate shared folder binding")
                shared_ids.add(folder)
    return registry

def route(registry,project_id,category):
    validate_registry(registry)
    slug(project_id,"project ID");slug(category,"category")
    need(project_id in registry["projects"],"project not registered; verify scope")
    p=registry["projects"][project_id]
    need(p["status"]=="active","project not active")
    need(category in p["folders"],"category not provisioned; verify before write")
    result={"project_id":project_id,"root_folder_id":p["root_folder_id"],
            "folder_id":p["folders"][category],"category":category,"visibility":"owner-only"}
    w=registry.get("workspace")
    if w is not None:
        result.update(workspace_folder_id=w["folder_id"],workspace_parent_id=w["parent_id"],
                      projects_container_id=w["projects_folder_id"],root_parent_id=p["root_parent_id"])
    return result

def drive_query(folder_id,filename):
    identifier(folder_id,"folder")
    file_name(filename)
    # Drive q string literal: single quote and backslash are escaped.
    quoted=filename.replace("\\","\\\\").replace("'","\\'")
    return f"trashed = false and '{folder_id}' in parents and name = '{quoted}'"

def private(meta):
    if not isinstance(meta,dict) or meta.get("shared") is not False:
        return False
    permissions=meta.get("permissions")
    return (isinstance(permissions,list) and len(permissions)==1 and
            isinstance(permissions[0],dict) and permissions[0].get("type")=="user"
            and permissions[0].get("role")=="owner")

def exact_parent(meta,folder_id):
    return isinstance(meta,dict) and meta.get("parent_ids")==[folder_id]

def active_file_metadata(meta):
    """Never infer non-trashed status from missing or wrong-type metadata."""
    return type(meta) is dict and meta.get("trashed") is False


def binary_mime(value):
    # This gate relies on byte checksum and size, not native Docs/shortcuts.
    return (type(value) is str and len(value)<=128 and
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*",value) is not None and
            not value.lower().startswith("application/vnd.google-apps."))


def folder_identity(meta,folder_id):
    return (private(meta) and meta.get("id")==folder_id and meta.get("mime_type")==FOLDER
            and active_file_metadata(meta))

def verified_folder(r,meta):
    if not folder_identity(meta,r["folder_id"]):
        return False
    if r["folder_id"]==r["root_folder_id"]:
        return "root_parent_id" not in r or exact_parent(meta,r["root_parent_id"])
    return exact_parent(meta,r["root_folder_id"])

def verify_route(registry,project_id,category,folder_meta,*,root_meta=None,projects_meta=None,workspace_meta=None):
    r=route(registry,project_id,category)
    if not verified_folder(r,folder_meta):return False
    if "workspace_folder_id" not in r:return True
    root_meta=folder_meta if r["folder_id"]==r["root_folder_id"] else root_meta
    return (folder_identity(workspace_meta,r["workspace_folder_id"]) and
            exact_parent(workspace_meta,r["workspace_parent_id"]) and
            folder_identity(projects_meta,r["projects_container_id"]) and
            exact_parent(projects_meta,r["workspace_folder_id"]) and
            folder_identity(root_meta,r["root_folder_id"]) and
            exact_parent(root_meta,r["root_parent_id"]))

def _row_name(meta):
    if not isinstance(meta,dict): return None
    title=meta.get("title",meta.get("name"))
    if "title" in meta and "name" in meta and meta["title"]!=meta["name"]: return None
    return title

def verify_uploaded(registry,project_id,category,filename,sha256,size,metadata,*,
                    folder_meta=None,root_meta=None,projects_meta=None,workspace_meta=None,expected_mime_type=None):
    r=route(registry,project_id,category)
    file_name(filename);digest(sha256);size=size_int(size)
    if "workspace_folder_id" in r and not verify_route(registry,project_id,category,folder_meta,
                root_meta=root_meta,projects_meta=projects_meta,workspace_meta=workspace_meta):return False
    if not binary_mime(expected_mime_type):return False
    try:
        identifier(metadata.get("id"),"file ID")
        bound={v["root_folder_id"] for v in registry["projects"].values()}
        for project in registry["projects"].values():
            bound.update(project["folders"].values())
        workspace=registry.get("workspace")
        if isinstance(workspace,dict):bound.update(workspace[k] for k in ("folder_id","projects_folder_id","parent_id"))
        shared=registry.get("shared",{})
        if isinstance(shared,dict):
            bound.update(v for k,v in shared.items() if k.endswith("_folder_id") or k=="legacy_project_reference_parent_id" if isinstance(v,str))
        return (metadata["id"] not in bound and
                private(metadata) and exact_parent(metadata,r["folder_id"]) and
                binary_mime(metadata.get("mime_type")) and metadata["mime_type"]==expected_mime_type and
                active_file_metadata(metadata) and _row_name(metadata)==filename and
                metadata.get("sha256_checksum")==sha256 and size_int(metadata.get("size"))==size)
    except (StorageError,AttributeError,TypeError,KeyError):
        return False

def plan_upload(registry,project_id,category,filename,sha256,size,folder_meta,matches,*,complete,write_authorized,outcome_unknown=False,
                root_meta=None,projects_meta=None,workspace_meta=None,expected_mime_type=None):
    r=route(registry,project_id,category)
    file_name(filename);digest(sha256);size=size_int(size)
    def plan(action,reason,**extra):
        return dict(action=action,reason=reason,project_id=project_id,
                    folder_id=r["folder_id"],**extra)
    need(type(complete) is bool and type(write_authorized) is bool and
         type(outcome_unknown) is bool,"invalid evidence flags")
    if not binary_mime(expected_mime_type):
        return plan("hold","intended binary MIME type not verified")
    if not verify_route(registry,project_id,category,folder_meta,root_meta=root_meta,
                        projects_meta=projects_meta,workspace_meta=workspace_meta):
        return plan("hold","folder/whole workspace identity, parent or owner-only privacy not verified")
    if not isinstance(matches,list) or not complete:
        return plan("hold","exact-name search incomplete or unavailable")
    if len(matches)>1:
        return plan("hold","multiple same-name results; reconcile exact IDs, do not upload")
    if len(matches)==1:
        m=matches[0]
        if verify_uploaded(registry,project_id,category,filename,sha256,size,m,
                           folder_meta=folder_meta,root_meta=root_meta,projects_meta=projects_meta,workspace_meta=workspace_meta,expected_mime_type=expected_mime_type):
            return plan("reuse","same exact private file and checksum; no new write",file_id=m["id"])
        return plan("hold","existing result wrong scope, unknown checksum, or different content")
    if outcome_unknown:
        return plan("hold","prior upload outcome unknown; reconcile authoritative receipt before retry")
    if not write_authorized:
        return plan("hold","write authority not verified")
    return plan("create","exact search complete, private folder and write authority verified; recheck immediately before upload")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("registry")
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("route");a.add_argument("project");a.add_argument("category")
    b=sub.add_parser("query");b.add_argument("project");b.add_argument("category");b.add_argument("filename")
    sub.add_parser("plan",help="read synthetic/verified metadata packet from stdin")
    args=p.parse_args()
    with open(args.registry,encoding="utf8") as f: reg=json.load(f)
    if args.command=="route":result=route(reg,args.project,args.category)
    elif args.command=="query":result=drive_query(route(reg,args.project,args.category)["folder_id"],args.filename)
    else:result=plan_upload(reg,**json.load(sys.stdin))
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    try:main()
    except (StorageError,OSError,ValueError,TypeError) as exc:
        raise SystemExit(str(exc))
