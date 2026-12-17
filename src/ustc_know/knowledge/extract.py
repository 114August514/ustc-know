"""Conservative deterministic extraction. No invented year or deadline."""
import re
from datetime import date
from .evidence import paragraphs,clean,window
from ustc_know.retrieval.analyzer import normalize

VERSION="knowledge-3"
_DATE=re.compile(r"(?:(?P<year>20\d{2})\s*[年./-]\s*)?(?P<month>\d{1,2})\s*[月./-]\s*(?P<day>\d{1,2})(?!\d)(?:日|号)?")
_TIME=re.compile(r"\s*(?:(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d)|(?P<hour_cn>[01]?\d|2[0-3])时(?:(?P<minute_cn>[0-5]?\d)分)?)")
_DEADLINE=re.compile(r"截止(?:时间|日期)?|截至|最迟|不晚于|之前|前(?:提交|报送|报名|申请|完成|上传|交至)|报名结束|申请结束|提交期限")
_ACTION=re.compile(r"申请|报名|申报|提交|选课|退课|缴费|登记|报送|上传|办理|注册|确认|材料")
_NONSTUDENT=re.compile(r"教师招聘|师资招聘|教职工|教师(?:申报|申请|报名)|采购|招标|评审专家|评委|工作人员|各单位(?:报送|提交)|评审会|评审时间")
_FORM_TITLE=re.compile(r"(?:申请|报名|申报|登记|审批|审核|推荐|信息采集|变更|确认|备案|报销|统计|调查)(?:书|表|单)(?:[（(][^）)]*[）)])?(?:\s*\.(?:docx?|xlsx?|pdf))?$")
_FORM_FIELDS=re.compile(r"姓名|学号|申请人|签名|签字|填表|身份证号|联系电话|所在院系|申请理由")
_FORM_NEG=re.compile(r"名单|公示|结果|汇总|统计结果|通知|说明|指南|办法|范例|样例")
_CONTACT=re.compile(r"(?:[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:(?:\+?86[-－ ]?)?1[3-9]\d{9}|0\d{2,3}[-－ ]?\d{7,8}|\d{7,8})(?!\d))")
_VERSION_MARK=re.compile(r"[（(](修订版|修订稿|更新版|最新版|第[一二三四五六七八九十\d]+版)[）)]$")

def form_kind(record):
    if record["format"] not in {"pdf","doc","docx","xls","xlsx"}:return False
    if record["parse_status"] not in {"complete","partial"}:return False
    title=normalize(record["title"]).strip()
    if _FORM_NEG.search(title) or not _FORM_TITLE.search(title):return False
    # A template-like title alone is not sufficient; require at least two
    # distinct form field cues in parsed body. Fail closed on unreadable files.
    return len(set(_FORM_FIELDS.findall(record["body"])))>=2

def deadlines(record,ps):
    if _NONSTUDENT.search(record["title"]):return []
    result=[]
    for e in ps:
        # Match the original text: offset integrity never depends on normalization.
        for m in _DATE.finditer(e.quote):
            clock=_TIME.match(e.quote,m.end())
            end=clock.end() if clock else m.end()
            time_value=None
            if clock:
                hour=clock.group("hour") or clock.group("hour_cn")
                minute=clock.group("minute") or clock.group("minute_cn") or "0"
                time_value=f"{int(hour):02d}:{int(minute):02d}"
            a=max(0,m.start()-45);b=min(len(e.quote),end+35)
            around=e.quote[a:b]
            if not _DEADLINE.search(around) or not _ACTION.search(record["title"]+" "+around) or _NONSTUDENT.search(around):
                continue
            # Reject starting dates / bare ranges: a following date belongs to
            # the actual end only when it carries a deadline cue nearby.
            before=e.quote[max(0,m.start()-12):m.start()]
            after=e.quote[end:end+12]
            if re.match(r"\s*(?:起|开始|至|到|—|~|～)",after):continue
            if not re.search(r"截止(?:时间|日期)?\s*[:：]?\s*(?:为|到|至)?\s*$|截至\s*$|最迟\s*$|不晚于\s*$",before) and not re.match(r"\s*(?:前|之前|截止|结束)",after):
                continue
            year=m.group("year")
            try:
                day=date(int(year) if year else 2000,int(m.group("month")),int(m.group("day")))
            except ValueError:continue
            result.append({"date":day.isoformat() if year else None,"month_day":day.strftime("%m-%d"),
                           "certainty":"explicit" if year else "year_unknown","time":time_value,
                           "evidence":window(e,a,b).__dict__})
    return result

def strip_source_suffix(title,source_name):
    normalized=normalize(title).strip()
    names={normalize(source_name),normalize("中国科学技术大学"+source_name)}
    for name in sorted(names,key=len,reverse=True):
        if len(name)<2:continue
        candidate=re.sub(r"\s*[:：|—-]\s*"+re.escape(name)+r"$","",normalized).strip()
        if candidate!=normalized:return candidate
    return normalized

def family_title(title,source_name=""):
    return _VERSION_MARK.sub("",strip_source_suffix(title,source_name)).strip()

def extract(record):
    ps=paragraphs(record)
    contacts=[]
    for e in ps:
        if not re.search(r"联系|咨询|电话|邮箱|email",e.quote,re.I):continue
        for m in _CONTACT.finditer(e.quote):
            contacts.append(window(e,max(0,m.start()-25),min(len(e.quote),m.end()+15)).__dict__)
            if len(contacts)>=8:break
        if len(contacts)>=8:break
    return {"document_id":record["document_id"],"body_sha256":record["body_sha256"],
            "is_form":form_kind(record),"deadlines":deadlines(record,ps),"contacts":contacts,
            "clean_paragraph_count":len(ps),"clean_chars":sum(len(clean(e.quote)) for e in ps),
            "family_title":family_title(record["title"],record["source_name"]),
            "explicit_revision":bool(_VERSION_MARK.search(strip_source_suffix(record["title"],record["source_name"]))),"parse_status":record["parse_status"]}
