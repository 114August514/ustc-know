"""Explicit snapshot-bound local file inventory and atomic sandboxed preview."""
import hashlib,json,os,re,shutil,subprocess,tempfile,signal
from pathlib import Path
from ustc_know.corpus.snapshot import verify_snapshot,encoded,digest
from .preview import OFFICE_FORMATS, PREVIEW_VERSION, converter, convert_preview


def run_isolated(args,timeout):
    """Run a converter in its own process group and reap the whole group."""
    process=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              start_new_session=os.name=="posix")
    try:
        process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name=="posix":
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        else:
            process.kill()
        process.communicate()
        raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode,args)

def file_hash(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()

def resolve(root,record):
    src=record["source_id"];key=record["document_id"];fmt=record["format"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",src) or not re.fullmatch(r"[0-9a-f]{16}",key) or fmt not in {"pdf","doc","docx","xls","xlsx","ppt","pptx","zip","other"}:return None
    root=Path(root).resolve();p=(root/src/(key+"."+fmt)).resolve()
    return p if p.is_relative_to(root) and p.is_file() else None

def inventory(snapshot,root):
    m=verify_snapshot(snapshot);files={};missing=0;mismatch=0
    for line in (snapshot/"documents.jsonl").read_text().splitlines():
        r=json.loads(line)
        if r["format"]=="html":continue
        p=resolve(root,r)
        if p is None:missing+=1;continue
        size=p.stat().st_size
        if size!=r["file_size"]:mismatch+=1;continue
        files[r["document_id"]]={"sha256":file_hash(p),"size":size}
    return {"version":"files-1","snapshot_id":m["snapshot_id"],"kind":m["kind"],"corpus_sha256":m["corpus_sha256"],"files":files,"missing":missing,"size_mismatch":mismatch,
            "provenance":"local_inventory_not_original_download_digest"}

class Files:
    def __init__(self,service,root,manifest):
        if service.context.snapshot_id!=manifest["snapshot_id"]:raise ValueError("file context mismatch")
        self.service=service;self.context=service.context;self.root=Path(root);self.manifest=manifest
    def locate(self,key):
        pair=self.service.document(key)
        if pair is None:return None
        rec=pair[0];entry=self.manifest["files"].get(key)
        if not entry:return None
        p=resolve(self.root,rec)
        if p is None or p.stat().st_size!=entry["size"] or file_hash(p)!=entry["sha256"]:raise ValueError("local file changed")
        return p
    def preview(self,key,cache,*,timeout=45):
        if type(timeout) is not int or not 1<=timeout<=120:raise ValueError("invalid preview timeout")
        p=self.locate(key)
        if p is None:return None
        fmt=self.service.document(key)[0]["format"]
        if fmt=="pdf":return p
        if fmt not in OFFICE_FORMATS:return None
        tools=converter()
        if tools is None:return None
        sha=self.manifest["files"][key]["sha256"]
        fingerprint=digest(encoded({"policy":PREVIEW_VERSION,"format":fmt,"sha256":sha,"converter":tools[-1]}))
        base=Path(cache)/self.context.snapshot_id/PREVIEW_VERSION/fingerprint
        return convert_preview(p,fmt,base,sha,tools,timeout,run_isolated,file_hash)

def build_inventory(snapshot,files_root,artifact_root):
    payload=inventory(snapshot,files_root)
    directory=Path(artifact_root)/payload["kind"]/payload["snapshot_id"];directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=directory/"files-1.json"
    raw=encoded({"payload":payload,"sha256":digest(encoded(payload))})
    fd,name=tempfile.mkstemp(prefix=".inventory-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        try:os.link(name,target)
        except FileExistsError:
            if target.read_bytes()!=raw:raise ValueError("file inventory changed; refuse overwrite")
    finally:Path(name).unlink(missing_ok=True)
    return target

def load_inventory(path,manifest):
    wrapper=json.loads(Path(path).read_bytes());p=wrapper["payload"]
    if digest(encoded(p))!=wrapper["sha256"] or p["version"]!="files-1" or any(p[k]!=manifest[k] for k in ("snapshot_id","kind","corpus_sha256")):
        raise ValueError("inventory context mismatch")
    return p
