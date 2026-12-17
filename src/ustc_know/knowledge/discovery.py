"""Pure attachment discovery: no network, no JS execution, explicit host scope."""
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit,urldefrag
import re
from dataclasses import dataclass

_EXT=re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|zip|rar|7z)(?:$|[?#])",re.I)
_DYNAMIC=re.compile(r"(?:/(?:download|downfile|downloadfile|filedownload)(?:[./]|$)|/file/|/attachment/|/attach/|_download(?:[./]|$))",re.I)
_LITERAL=re.compile(r"""['"]([^'"]{1,2048})['"]""")
@dataclass(frozen=True)
class Link:
    url:str
    parent_url:str
    reason:str

class Discover(HTMLParser):
    def __init__(self,parent,hosts,limit):
        super().__init__(convert_charrefs=True)
        self.parent=parent;self.hosts={h.casefold() for h in hosts};self.limit=limit;self.links={};self.truncated=False
        self.stack=[];self.skip=0
        self.skip_tags={"script","style","nav","header","footer","aside","noscript","template","svg"}
    def add(self,raw,reason,forced=False):
        if not raw or len(raw)>2048 or raw.startswith(("#","javascript:","data:")):return
        url=urldefrag(urljoin(self.parent,raw.strip()))[0]
        try:
            p=urlsplit(url)
            if p.scheme not in ("http","https") or not p.hostname or p.hostname.casefold() not in self.hosts or p.username is not None or p.password is not None:return
            if p.port not in (None,80,443):return
        except ValueError:return
        if not forced and not (_EXT.search(url) or _DYNAMIC.search(p.path)):return
        if url in self.links:return
        if len(self.links)>=self.limit:self.truncated=True;return
        self.links[url]=Link(url,self.parent,reason)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        hidden=tag in self.skip_tags or "hidden" in a or a.get("aria-hidden")=="true"
        if not self.skip and not hidden:
            for key in ("data-file-url","data-download-url","data-attachment-url"):
                if a.get(key):self.add(a[key],key,True)
            if tag=="a":self.add(a.get("href"),"anchor","download" in a)
            if tag in ("iframe","embed","object"):
                self.add(a.get("src") or a.get("data"),tag)
            if a.get("onclick"):
                for literal in _LITERAL.findall(a["onclick"]):
                    self.add(literal,"literal_onclick")
        if tag not in {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}:
            self.stack.append((tag,hidden));self.skip+=int(hidden)

    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                self.skip-=sum(int(hidden) for _,hidden in self.stack[i:])
                del self.stack[i:]
                break

def discover(html,parent_url,allowed_hosts,attachment_limit=1000):
    if not 1<=attachment_limit<=10000 or len(html)>5_000_000:raise ValueError("discovery budget")
    p=urlsplit(parent_url)
    if p.scheme not in ("http","https") or p.hostname not in {h.casefold() for h in allowed_hosts} or p.username is not None or p.password is not None:raise ValueError("parent outside host scope")
    parser=Discover(parent_url,allowed_hosts,attachment_limit);parser.feed(html);parser.close()
    # Caller can invoke even when page crawl budget is exhausted; independent
    # attachment quota. URL is a candidate, not verified MIME or safe fetch.
    return {"links":list(parser.links.values()),"truncated":parser.truncated}
