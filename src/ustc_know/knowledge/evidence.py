"""Immutable source offsets: Unicode code points into the original body."""
from dataclasses import dataclass
import re
import unicodedata
from ustc_know.corpus.snapshot import digest
from ustc_know.retrieval.analyzer import normalize

NOISE={"首页","网站首页","当前位置","返回首页","上一篇","下一篇","打印","关闭","联系我们","版权所有","网站地图","返回顶部","通知公告","新闻动态","文档下载","点击下载","分享"}
# Preserve every non-noise line, including short table cells.
def clean(text):
    return "".join(c for c in text if unicodedata.category(c)!="Co" and (unicodedata.category(c)!="Cc" or c in "\t\n\r"))

def is_noise(line):
    n=normalize(line).strip(" :：|>-")
    return not n or n in NOISE or n.startswith(("当前位置:","当前位置：","版权所有 ©","copyright ©")) or bool(re.fullmatch(r"(首页\s*[>|»/：]\s*)+.*",n))

@dataclass(frozen=True)
class Evidence:
    document_id:str
    body_sha256:str
    paragraph:int
    start:int
    end:int
    quote:str

def paragraphs(record):
    body=record["body"]
    if digest(body.encode())!=record["body_sha256"]:
        raise ValueError("body fingerprint mismatch")
    out=[]
    # Split on physical lines; paragraph numbering includes filtered lines.
    # Do not strip or normalize the actual citation string.
    for n,m in enumerate(re.finditer(r"[^\r\n]*(?:\r\n|\r|\n|$)",body),1):
        line=m.group().rstrip("\r\n")
        if is_noise(clean(line)):continue
        out.append(Evidence(record["document_id"],record["body_sha256"],n,m.start(),m.start()+len(line),line))
    return out

def check_evidence(record,e):
    return (e.document_id==record["document_id"] and e.body_sha256==record["body_sha256"]
            and digest(record["body"].encode())==e.body_sha256 and 0<=e.start<e.end<=len(record["body"])
            and record["body"][e.start:e.end]==e.quote
            and not any(c in e.quote for c in "\r\n")
            and len(re.findall(r"\r\n|\r|\n",record["body"][:e.start]))+1==e.paragraph)

def window(e,start,end):
    if not 0<=start<end<=len(e.quote):raise ValueError("invalid evidence window")
    return Evidence(e.document_id,e.body_sha256,e.paragraph,e.start+start,e.start+end,e.quote[start:end])

def bounded(e,limit=600):
    return window(e,0,min(len(e.quote),limit))

def clean_view(record):
    """Display-safe text, each line still linked to its exact original span."""
    return [{"text":clean(e.quote),"evidence":e.__dict__} for e in paragraphs(record)]
