"""Bounded single-site collector. Explicit invocation, no default network activity."""
from __future__ import annotations
from dataclasses import dataclass
from collections import deque,Counter
from datetime import datetime,timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit,urljoin,urldefrag,unquote
import hashlib,io,re,time,zipfile,os,tempfile
from .discovery import discover
from .evidence import clean,is_noise
from .parsing import parse_file,Budget

@dataclass(frozen=True)
class CrawlBudget:
    pages:int=50
    discovery_pages:int=100
    attachments:int=100
    bytes:int=32*1024*1024
    seconds:int=20
    def __post_init__(self):
        if any(type(v) is not int or v<1 for v in self.__dict__.values()) or self.pages>self.discovery_pages:
            raise ValueError("invalid crawl budget")

class Article(HTMLParser):
    BLOCK={"p","div","li","tr","h1","h2","h3","h4","section","article","main","br","td","th"}
    SKIP={"script","style","nav","header","footer","aside","noscript","template","svg"}
    VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.skip=0;self.lines=[];self.heading=[];self.title=[];self.links=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        hidden=tag in self.SKIP or "hidden" in a or a.get("aria-hidden")=="true"
        if tag=="a" and a.get("href") and not self.skip and not hidden:self.links.append(a["href"])
        if tag in self.BLOCK and not self.skip:self.lines.append("\n" if tag not in {"td","th"} else "\t")
        if tag not in self.VOID:
            self.stack.append((tag,hidden))
            self.skip+=int(hidden)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.skip-=sum(int(h) for _,h in self.stack[i:])
                del self.stack[i:]
                break
        if tag in self.BLOCK and not self.skip:self.lines.append("\t" if tag in {"td","th"} else "\n")
    def handle_data(self,data):
        tags={t for t,_ in self.stack}
        if "title" in tags:self.title.append(data);return
        if self.skip:return
        if "h1" in tags:self.heading.append(data)
        self.lines.append(data)
    def body(self):
        return "\n".join(line.strip() for line in clean("".join(self.lines)).splitlines() if not is_noise(line))

def scoped(url,hosts):
    try:
        p=urlsplit(url)
        return p.scheme in {"http","https"} and p.hostname in hosts and p.username is None and p.password is None and p.port in (None,80,443)
    except ValueError:return False

def fetch(client,url,hosts,budget):
    start=time.monotonic()
    for _ in range(6):
        if not scoped(url,hosts):raise ValueError("out_of_scope")
        if time.monotonic()-start>budget.seconds:raise TimeoutError("response_timeout")
        # Do not let a configured client follow redirects before validation.
        with client.stream("GET",url,follow_redirects=False,timeout=budget.seconds) as res:
            if res.status_code in {301,302,303,307,308}:
                if not res.headers.get("location"):raise ValueError("redirect_without_location")
                url=urldefrag(urljoin(url,res.headers["location"]))[0];continue
            res.raise_for_status()
            length=res.headers.get("content-length")
            if length and int(length)>budget.bytes:raise ValueError("response_budget")
            body=bytearray()
            for chunk in res.iter_bytes(chunk_size=65536):
                if time.monotonic()-start>budget.seconds:raise TimeoutError("response_timeout")
                if len(body)+len(chunk)>budget.bytes:raise ValueError("response_budget")
                body.extend(chunk)
            return url,dict(res.headers),bytes(body),res.encoding
    raise ValueError("redirect_budget")

def format_of(url,headers,raw):
    if raw.startswith(b"%PDF-"):return "pdf"
    if raw.startswith((b"Rar!\x1a\x07",b"\x1f\x8b",b"7z\xbc\xaf\x27\x1c")) or len(raw)>262 and raw[257:262]==b"ustar":return "zip"
    if raw.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names=set(z.namelist())
                for name,fmt in (("xl/workbook.xml","xlsx"),("word/document.xml","docx"),("ppt/presentation.xml","pptx")):
                    if name in names:return fmt
                return "zip"
        except zipfile.BadZipFile:return None
    if raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        hint=unquote(headers.get("content-disposition","")+" "+urlsplit(url).path).lower()
        m=re.search(r"\.(docx?|xlsx?|pptx?)(?:[\s\"';]|$)",hint)
        if m:return {"docx":"doc","doc":"doc","xlsx":"xls","xls":"xls","pptx":"ppt","ppt":"ppt"}[m.group(1)]
        mime=headers.get("content-type","").lower()
        return {"application/msword":"doc","application/vnd.ms-excel":"xls","application/vnd.ms-powerpoint":"ppt",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document":"doc",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":"xls",
                "application/vnd.openxmlformats-officedocument.presentationml.presentation":"ppt"}.get(mime.split(";")[0],"other")
    return None


def atomic_write(path,data):
    fd,name=tempfile.mkstemp(prefix=".download-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
        if hasattr(os,"O_DIRECTORY"):
            directory=os.open(path.parent,os.O_DIRECTORY)
            try:os.fsync(directory)
            finally:os.close(directory)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass

def raw_record(url,site,title,fmt,body,status,size,parent=None,note=None):
    return {"doc_id":hashlib.sha1(url.encode()).hexdigest()[:16],"canonical_url":url,"site_id":site[0],
            "site_name":site[1],"dept_type":site[2],"title":title,"doc_type":fmt,
            "published_at":None,"collected_at":datetime.now(timezone.utc).isoformat(),"content_text":body,
            "parse_status":status,"parse_note":note,"file_size":size,"parent_page_url":parent}

def collect_site(client,seeds,allowed_hosts,site,files_root,budget=CrawlBudget(),parse_budget=Budget()):
    """Return raw import records and aggregate diagnostics, storing only fresh files.

    Page index quota is independent of discovery and attachment quotas. Fetching
    an unindexed download centre still discovers its attachments.
    """
    hosts={h.casefold() for h in allowed_hosts}
    if not re.fullmatch(r"[A-Za-z0-9_-]+",site[0]) or len(site)!=3 or not hosts:raise ValueError("invalid site")
    root=Path(files_root)
    root.mkdir(parents=True,exist_ok=False,mode=0o700)
    (root/site[0]).mkdir(mode=0o700)
    queue=deque((u,None,False) for u in seeds)
    seen=set();emitted=set();rows=[];stats=Counter()
    while queue:
        url,parent,is_file=queue.popleft()
        if url in seen:continue
        seen.add(url)
        if not scoped(url,hosts):stats["out_of_scope"]+=1;continue
        if is_file and stats["attachment_requests"]>=budget.attachments:stats["attachment_quota_skips"]+=1;continue
        if not is_file and stats["page_requests"]>=budget.discovery_pages:stats["discovery_quota_skips"]+=1;continue
        stats["attachment_requests" if is_file else "page_requests"]+=1
        try:
            final,headers,raw,encoding=fetch(client,url,hosts,budget)
        except Exception as exc:
            stats["fetch_failed"]+=1;stats["failure:"+type(exc).__name__]+=1;continue
        if final in emitted:continue
        fmt=format_of(final,headers,raw)
        if fmt:
            if stats["attachments_saved"]>=budget.attachments:stats["attachment_quota_skips"]+=1;continue
            # File name is never a filesystem path.
            name=unquote(urlsplit(final).path.rsplit("/",1)[-1]) or "附件"
            cd=headers.get("content-disposition","")
            m=re.search(r'filename\s*=\s*"?([^";]+)',cd,re.I)
            if m:name=m.group(1).strip()
            name=clean(name)[:300] or "附件"
            row=raw_record(final,site,name,fmt,"","metadata_only",len(raw),parent)
            path=root/site[0]/(row["doc_id"]+"."+fmt)
            atomic_write(path,raw)
            parsed=parse_file(path,fmt,parse_budget)
            row.update(content_text=parsed.body,parse_status=parsed.status,parse_note=";".join(parsed.reasons) or None)
            rows.append(row);emitted.add(final);stats["attachments_saved"]+=1
            stats["parse:"+parsed.status]+=1
            continue
        if is_file:
            stats["attachment_unconfirmed"]+=1;continue
        if "html" not in headers.get("content-type","").casefold() and not raw.lstrip().startswith(b"<"):
            stats["unsupported_response"]+=1;continue
        try:html=raw.decode(encoding or "utf-8",errors="replace")
        except LookupError:html=raw.decode("utf-8",errors="replace")
        if len(html)>5_000_000:stats["html_budget_skips"]+=1;continue
        parser=Article();parser.feed(html);parser.close()
        stats["html_discovered"]+=1
        links=discover(html,final,hosts,min(10000,max(1,budget.attachments)))
        if links["truncated"]:stats["attachment_discovery_truncated"]+=1
        file_urls={x.url for x in links["links"]}
        stats["attachment_candidates"]+=len(file_urls)
        # Append attachment candidates even after indexed page budget is reached.
        for x in links["links"]:queue.appendleft((x.url,x.parent_url,True))
        for href in parser.links:
            if len(queue)>=10000:stats["frontier_budget_skips"]+=1;break
            candidate=urldefrag(urljoin(final,href))[0]
            if candidate not in file_urls and scoped(candidate,hosts) and candidate not in seen:
                queue.append((candidate,final,False))
        if stats["pages_saved"]<budget.pages:
            body=parser.body();title=clean("".join(parser.heading or parser.title)).strip()[:500] or final
            rows.append(raw_record(final,site,title,"html",body,"complete" if body else "metadata_only",len(raw),parent))
            emitted.add(final);stats["pages_saved"]+=1
    html_urls={r["canonical_url"] for r in rows if r["doc_type"]=="html"}
    stats["attachments_with_parent_url"]=sum(r["doc_type"]!="html" and bool(r["parent_page_url"]) for r in rows)
    stats["attachments_with_indexed_parent"]=sum(r["doc_type"]!="html" and r["parent_page_url"] in html_urls for r in rows)
    return rows,dict(stats)
