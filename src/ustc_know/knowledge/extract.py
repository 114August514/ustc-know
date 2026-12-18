"""Conservative deterministic extraction. No invented year or deadline."""
import re
from datetime import date
from .evidence import paragraphs,clean,window
from ustc_know.retrieval.analyzer import normalize
from ustc_know.retrieval.policy import valid_date

VERSION="knowledge-8"
_DATE=re.compile(r"(?:(?P<year>20\d{2}|\d{2})\s*[年./-]\s*)?(?P<month>\d{1,2})\s*[月./-]\s*(?P<day>\d{1,2})(?!\d)(?:日|号)?")
_TIME=re.compile(r"\s*(?:(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d)|(?P<hour_cn>[01]?\d|2[0-3])时(?:(?P<minute_cn>[0-5]?\d)分)?)")
_ACTION=re.compile(r"申请|报名|申报|提交|选课|退课|缴费|登记|报送|上传|办理|注册|确认|参赛|完成|交至")
_ELIGIBILITY=re.compile(r"未满|年满|周岁|年龄|出生(?:日期|年月)|年龄限制|不超过\s*\d+\s*岁|须在.{0,15}前完成.{0,12}(?:出站|毕业|取得学位|工作经历|工作年限)|完成博士后出站")
_DEADLINE_STRONG=re.compile(r"截止(?!到)(?:时间|日期)?|最迟(?!到)|不晚于|提交期限|报名结束|申请结束")
_ASOF_DEADLINE=re.compile(r"(?:报名|申请|申报|提交|上传|报送|缴费|选课|退课|登记|确认|办理)(?:时间|日期)\s*截至")
_BEFORE_ACTION=re.compile(r"\s*(?:前|之前)\s*(?:提交|报送|报名|申请|申报|完成|上传|交至|缴费|办理|确认|选课|退课)")
_STATISTIC=re.compile(r"共收到|已收到|累计.{0,8}(?:报名|申请)|(?:报名|申请)(?:总)?人数|收到.{0,8}(?:报名|申请)")
_RECURRING=re.compile(r"每年|每学期|每学年|全年")
_YEAR_RANGE=re.compile(r"20\d{2}\s*[-—–/]\s*20\d{2}")
_INTERNAL=re.compile(r"各(?:单位|院系|部门|培养单位)(?:应|须|需|在|必|提交|报送|统计|核实)|学院审核|院系审核|任课老师|教师(?:审核|申报|报名|教学|岗位)|教师.{0,8}(?:报送|提交|报名|申请|参赛)|(?:报送|提交|报名|申请|参赛).{0,8}教师|教职工|财务(?:年终决算|结算)|科研部受理|推优工作|反馈教务处|教学秘书|录入成绩|教学奖|评审办公室")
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
    title=record["title"]
    if _NONSTUDENT.search(title):return []
    result=[]
    for e in ps:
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
            # Reject numeric ranges/counts which resemble month-day pairs:
            # 3-16周, 3-5名, 1-2个工作日, 2-10次, 4-5月.
            suffix=e.quote[m.end():m.end()+8]
            if re.match(r"\s*(?:名|人|个|次|项|周(?:次)?|学期|月)",suffix):continue
            # Eligibility reference dates (age, birth-date cutoffs) are not
            # application deadlines, even when the same sentence says applicant.
            if _ELIGIBILITY.search(around):continue
            after=e.quote[end:end+24]
            strong=bool(_DEADLINE_STRONG.search(around))
            asof=bool(_ASOF_DEADLINE.search(around))
            before_action=bool(_BEFORE_ACTION.match(after))
            if not (strong or asof or before_action):continue
            if not _ACTION.search(title+" "+around+" "+after):continue
            if _NONSTUDENT.search(around):continue
            if _STATISTIC.search(e.quote[max(0,m.start()-80):min(len(e.quote),end+80)]) and not re.search(r"(?:报名|申请|提交|申报)截止(?:时间|日期)?",around):continue
            # "截至" by itself describes a reporting snapshot surprisingly
            # often ("截至6月25日已收到申请"), not a due date. Require an
            # explicit "报名时间截至" form instead.
            if not strong and not asof and not before_action:continue
            year=m.group("year")
            certainty="explicit" if year else "year_unknown"
            year_evidence=None
            if year and len(year)==2:
                year=str(2000+int(year));certainty="explicit_short_year"
            if not year:
                title_years=set(re.findall(r"(?<!\d)(20\d{2}|\d{2})\s*年(?:度)?",title))
                title_years.update(re.findall(r"[\[【（(〔](20\d{2})[\]】）)〕]",title))
                title_years.update(re.findall(r"\[(20\d{2})-\d{1,2}-\d{1,2}\]",title))
                if len(title_years)==1:
                    token=next(iter(title_years));year=str(2000+int(token) if len(token)==2 else int(token))
                    certainty="inferred_title_year";year_evidence={"title":title}
                else:
                    published=valid_date(record)
                    if published and not _RECURRING.search(around) and not _YEAR_RANGE.search(title):
                        pub=date.fromisoformat(published);month=int(m.group("month"));day_num=int(m.group("day"))
                        candidate=None
                        if (month,day_num)>=(pub.month,pub.day):
                            candidate=date(pub.year,month,day_num)
                        elif pub.month>=10 and month<=3:
                            candidate=date(pub.year+1,month,day_num)
                        # Only infer a nearby upcoming date. A publication
                        # timestamp months away is weak evidence for a year.
                        if candidate and 0<=(candidate-pub).days<=180:
                            year=str(candidate.year);certainty="inferred_published_year";year_evidence={"published_date":published}
            try:
                day=date(int(year) if year else 2000,int(m.group("month")),int(m.group("day")))
            except ValueError:continue
            audience="institutional" if _INTERNAL.search(title+" "+around+" "+after) else "general"
            result.append({"date":day.isoformat() if year else None,"month_day":day.strftime("%m-%d"),
                           "certainty":certainty,"year_evidence":year_evidence,"time":time_value,
                           "audience":audience,"evidence":window(e,a,b).__dict__})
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
