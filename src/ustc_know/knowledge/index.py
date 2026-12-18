"""Write-once derived knowledge artifact bound to an immutable snapshot."""
from collections import defaultdict
from pathlib import Path
import json,os,tempfile,re
from ustc_know.corpus.snapshot import verify_snapshot,encoded,digest
from ustc_know.retrieval.policy import valid_date,excluded_title
from ustc_know.retrieval.analyzer import normalize
from .extract import VERSION,extract

def derive(snapshot):
    m=verify_snapshot(snapshot)
    records=[json.loads(line) for line in (snapshot/"documents.jsonl").read_text().splitlines()]
    rows={r["document_id"]:extract(r) for r in records}
    urls={r["canonical_url"]:r["document_id"] for r in records}
    children=defaultdict(list);families=defaultdict(list)
    for r in records:
        key=r["document_id"];p=r["parent_url"]
        rows[key].update(source_id=r["source_id"],title=r["title"],format=r["format"],
                         published=valid_date(r),parent_url=p,parent_id=urls.get(p),excluded=excluded_title(r["title"]))
        if p and p!=r["canonical_url"] and r["format"]!="html":
            children[p].append(key)
        if not rows[key]["excluded"] and rows[key]["published"] and rows[key]["family_title"]:
            families[(r["source_id"],r["format"],rows[key]["family_title"])].append(key)
    def natural(k):
        return tuple((1,int(t)) if t.isdecimal() else (0,t.casefold()) for t in re.split(r"(\d+)",rows[k]["title"])),k
    for r in records:
        k=r["document_id"]
        rows[k]["attachments"]=sorted(children[r["canonical_url"]],key=natural)
        rows[k]["newer_versions"]=[]
    # Same source, format, exact conservative title family and distinct later
    # explicit publication date. Site suffix differences are allowed; same
    # title alone is not a confirmed revision. All links are candidates.
    for keys in families.values():
        if len(keys)<2:continue
        for k in keys:
            base=rows[k]
            base["newer_versions"]=sorted((other for other in keys if rows[other]["published"]>base["published"]
                and rows[other]["body_sha256"]!=base["body_sha256"] and
                (rows[other]["explicit_revision"] or normalize(rows[other]["title"]).strip()!=normalize(base["title"]).strip())),
                key=lambda other:(rows[other]["published"],other))
    payload={"version":VERSION,"snapshot_id":m["snapshot_id"],"kind":m["kind"],"corpus_sha256":m["corpus_sha256"],
             "document_count":len(rows),"records":rows}
    return payload

def build_knowledge(snapshot,root):
    payload=derive(snapshot)
    directory=root/payload["kind"]/payload["snapshot_id"];directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=directory/(VERSION+".json")
    raw=encoded(payload);wrapper=encoded({"sha256":digest(raw),"payload":payload})
    if target.exists():
        if target.read_bytes()!=wrapper:raise ValueError("existing knowledge artifact mismatch")
        return target
    fd,name=tempfile.mkstemp(prefix=".knowledge-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as f:f.write(wrapper);f.flush();os.fsync(f.fileno())
        try:os.link(name,target)
        except FileExistsError:
            if target.read_bytes()!=wrapper:raise ValueError("concurrent artifact mismatch")
    finally:Path(name).unlink(missing_ok=True)
    return target

class Knowledge:
    def __init__(self,path,snapshot_manifest,engine):
        w=json.loads(Path(path).read_bytes());p=w["payload"]
        if digest(encoded(p))!=w["sha256"] or p["version"]!=VERSION or any(p[k]!=snapshot_manifest[k] for k in ("snapshot_id","kind","corpus_sha256","document_count")) or engine.context.snapshot_id!=p["snapshot_id"] or len(p["records"])!=p["document_count"]:
            raise ValueError("knowledge context mismatch")
        self.rows=p["records"];self.engine=engine;self.context=engine.context;self.manifest=snapshot_manifest
    def document(self,key):
        rec=self.engine.document(key)
        if rec is None:return None
        row=self.rows.get(key)
        if not row or row["body_sha256"]!=rec["body_sha256"]:raise ValueError("knowledge document mismatch")
        return rec,row
    def attachments(self,key,offset=0,limit=20):
        if offset<0 or not 1<=limit<=100:raise ValueError("invalid paging")
        pair=self.document(key)
        if pair is None:return None
        ids=pair[1]["attachments"];page=ids[offset:offset+limit]
        docs=self.engine.documents(page)
        if [d["document_id"] for d in docs]!=page:raise ValueError("missing attachment")
        return {"context":self.context.__dict__,"total":len(ids),"next_offset":offset+limit if offset+limit<len(ids) else None,
                "items":[{"document_id":d["document_id"],"title":d["title"],"format":d["format"],"parent_url":d["parent_url"]} for d in docs]}
    def feed(self,as_of,kind="deadline",source_id=None,offset=0,limit=20,include_internal=False,*,document_ids=None):
        if kind not in {"deadline","undated_deadline","form"} or offset<0 or not 1<=limit<=100:
            raise ValueError("invalid feed query")
        items=[];seen=set()
        for key,r in self.rows.items():
            if r["excluded"] or source_id is not None and source_id!=r["source_id"]:continue
            if document_ids is not None and key not in document_ids:continue
            if kind=="form" and r["is_form"]:
                dedupe=("form",r["source_id"],r["body_sha256"],normalize(r["title"]))
                if dedupe in seen:continue
                seen.add(dedupe)
                items.append({"document_id":key,"title":r["title"],"date":r["published"],"source_id":r["source_id"]})
            elif kind in {"deadline","undated_deadline"}:
                for event in r["deadlines"]:
                    if event.get("audience")=="institutional" and not include_internal:continue
                    if kind=="deadline" and (not event["date"] or event["date"]<as_of.isoformat()):continue
                    if kind=="undated_deadline" and event["date"] is not None:continue
                    dedupe=(r["source_id"],r["body_sha256"],event["date"],event.get("time"),event["evidence"]["quote"])
                    if dedupe in seen:continue
                    seen.add(dedupe)
                    parent=self.rows.get(r.get("parent_id"))
                    display_title=parent["title"] if parent and r["title"].strip() in {"附件下载","附件","附件1","附件2","附件3","附件4","附件5"} else r["title"]
                    item={"document_id":key,"title":display_title,"source_id":r["source_id"],
                          "parent_url":r["parent_url"],**event}
                    if display_title!=r["title"]:item["document_title"]=r["title"]
                    items.append(item)
        if kind=="deadline":
            items.sort(key=lambda x:(x["date"],x.get("time") or "",x["document_id"],x["evidence"]["start"]))
        elif kind=="undated_deadline":
            items.sort(key=lambda x:(x["month_day"],x["document_id"],x["evidence"]["start"]))
        else:
            items.sort(key=lambda x:x["document_id"]);items.sort(key=lambda x:x["date"] or "",reverse=True)
        return {"context":self.context.__dict__,"total":len(items),"items":items[offset:offset+limit],
                "next_offset":offset+limit if offset+limit<len(items) else None}
