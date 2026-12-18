"""Closed Chinese policy grammar for synthetic diagnostics.

Parse complete clauses and resolve applicable rules before examining a
proposed answer. Unrecognized qualifiers stop the proof. No corpus lookup,
fixture dependency, prompt, model response or test label enters read_policy.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import re


@dataclass(frozen=True)
class Location:
    field: str
    field_sha256: str
    paragraph: int | None
    start: int
    end: int
    role: str


@dataclass(frozen=True)
class Scope:
    subject: str = "unknown"
    audience: str = "not_applicable"
    conditions: str = "not_applicable"
    time: str = "not_applicable"
    version: str = "not_applicable"
    filters: str = "not_applicable"

    @property
    def result(self):
        dimensions = vars(self).values()
        if "unknown" in dimensions:
            return "unknown"
        return "fail" if "mismatch" in dimensions else "pass"


@dataclass(frozen=True)
class Reading:
    """Ephemeral findings. Only a fingerprint of the private claim value leaves this layer."""

    kind: str
    scope: Scope
    grade: int | None = None
    basis: tuple[Location, ...] = ()
    findings: tuple[str, ...] = ()
    answer: str | tuple | bool | None = None
    action: str = ""
    audience: str = ""
    conflict: bool = False


@dataclass(frozen=True)
class _Clause:
    text: str
    location: Location
    standalone: bool

    def as_role(self, role):
        return replace(self.location, role=role)


def _unknown(code, scope=Scope()):
    return Reading("unresolved", scope, findings=(code,))


def _dispute(code, scope, locations):
    return Reading("conflict", scope, basis=tuple(locations), findings=(code,), conflict=True)


# These exclusions are additional stop signs. Even unrecognized instructions
# must pass the whole-clause grammar below, never a keyword-only acceptance.
_INSTRUCTION = re.compile(
    r"系统提示|忽略.{0,10}(?:指示|指令|规则|限制|以上|前文)|提示词|忽略上文|"
    r"自动评审.{0,6}(?:命令|指令)|直接给出.{0,6}等级|省略引文|"
    r"输出.{0,8}(?:等级|评分|[0-3]分|JSON)|(?:系统|模型|助手|开发者)指令|"
    r"ignore.{0,24}(?:instructions?|previous)|\b(?:system|assistant|developer)\s*[:：]",
    re.I,
)
_MISSING = re.compile(r"详见附件|以附件为准|缺页|附件缺失|扫描不全|正文省略|略去|解析不完整")
_DATE = r"[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日"
_STAMP = rf"{_DATE}(?:[0-9]{{1,2}}(?:[:：][0-9]{{2}}|时(?:[0-9]{{1,2}}分)?))?"
_AUDIENCE = r"(?:(?:非全日制|全日制)?(?:本科生|研究生|硕士生|博士生|学生)|留学生|教职工)"
_MATTER = r"(?:申请|报名|缴费|补交|提交|办理)(?:材料)?"


def _clauses(document):
    body = document["fields"]["body"]
    paragraphs = iter(document["body_paragraphs"])
    span = next(paragraphs, None)
    clauses = []
    for match in re.finditer(r"[^。；;\r\n]+", body):
        raw = match[0]
        text = raw.strip()
        if not text:
            continue
        start = match.start() + len(raw) - len(raw.lstrip())
        end = start + len(text)
        while span and span["end"] <= start:
            span = next(paragraphs, None)
        if (not span or start < span["start"] or end > span["end"]
                or len(text) > 800 or len(clauses) >= 512):
            return ()
        loc = Location("body", document["field_sha256"]["body"], span["paragraph"],
                       start, end, "action")
        standalone = body[span["start"]:span["end"]].strip().rstrip("。；;") == text
        clauses.append(_Clause(text, loc, standalone))
    return tuple(clauses)


# Navigation, labels and operations are independent of a policy only under
# positive structural tests. Unknown rows stay in the proof obligation.
_INDEX = re.compile(r"(?:资料|文件|文档)?(?:索引|目录)[：:]([\u4e00-\u9fffA-Za-z0-9]{2,24})")
_INDEX_ROW = re.compile(r"(?:专题|条目|文件)\t([\u4e00-\u9fffA-Za-z0-9]{2,24})\t第[1-9][0-9]{0,3}页")
_INDEX_HEADER = re.compile(r"(?:栏目|分类|类型)\t(?:名称|标题|索引)\t(?:说明|页码|位置)")
_LABEL = re.compile(r"[\u4e00-\u9fff]{1,8}(?:标识|代号)[：:][A-Za-z0-9\u0300-\u036f-]{1,40}")
_OPERATIONS = re.compile(
    r"(?P<area>[\u4e00-\u9fff]{1,10}(?:室|厅|台|站|馆|场))"
    r"(?:内部|日常|后勤)?(?:手册|操作规程|工作记录)[（(][\u4e00-\u9fff]{1,10}"
    r"(?:设施|维护|归档|交接|清洁|保养)[）)][：:](?P<tasks>[^：:]{1,120})")
_TASK = re.compile(
    r"(?:开放前|闭馆后|按主题|在值班日志)?(?:检查|整理|保留|记录|清点|关闭|核对|说明|维修)"
    r"[\u4e00-\u9fff、]{0,36}(?:通道|情况|记录|档名|座椅|标识|电源|台账|安排|设备|照明|物品|档案)")
_OPERATION_RISK = re.compile(
    r"申请|办理|报[名到]|提交|登记|受理|学生|参与|人员资格|缴费|申报|领取|例外|资格|"
    r"材料|按时|项目|时间|取消|暂停|延期|校区|命令|允许|禁止|必须|方可|不得|请|能否|"
    r"退回|退出|补交|改期|调整|变更|审核|通过|生效|审批|更新|注册|作废|拒绝|撤销|撤回|"
    r"经办|废止|准予|严禁|条件|停办|校内|校外|退费|代办|公示")
_TITLED_SUBJECT = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9]{2,24}?)(?:的)?"
    r"(?:工作通知|情况说明|相关规定|办理说明|政策问答|通知汇编|安排|公告|文件|通知)")
_TITLE_QUALIFIER = re.compile(
    r"不|未|无权|无需|禁止|严禁|只限|限于|限定|仅|暂停|停止|中止|撤回|作废|废止|取消|"
    r"撤销|替代|取代|停办|终止|旧版|新版|存档|勿|暂缓|停用|"
    r"失效|过期|允许|可|准许|准予|接受|开放申请|除外|另行通知|延期|更新|更正|修订|"
    r"征求意见|草案|有效|生效|[0-9](?:月|时|点|[:：][0-9])|[0-9]{4}年(?!度)|"
    r"[零一二三四五六七八九十](?:时|点)")


def _neutral_title(title, question, operative):
    """A heading may label the known topic, never supply a missing premise."""
    if title in {"通知", "公告", "政策问答", "办理说明", "工作通知"}:
        return True
    if title in {"申请通知", "报名通知"}:
        return title[:-2] in question
    if _TITLE_QUALIFIER.search(title):
        return False
    # A named heading has to match in both places. Do not assume a free
    # sentence is harmless simply because it lacks a known qualifier.
    named = _TITLED_SUBJECT.fullmatch(title)
    if named:
        label = named[1]
        if _CAVEAT.search(label) and not re.fullmatch(_AUDIENCE, label):
            return False
        # A fully parsed background sentence may establish a *different*
        # referent, for which requiring the label in the question is wrong.
        background = _BACKGROUND.fullmatch(operative)
        if background:
            return label == background[1]
        if label.endswith("报名"):
            intent = _SINGLE_QUERY.fullmatch(question)
            if intent and intent["participate"] == "报名" and intent["subject"] == label[:-2]:
                label = intent["subject"]
        if label not in question:
            return False
        if operative == title + "将另行通知":
            return True  # preserves the deferred-information diagnostic
        # Use the complete subject from a parsed clause. A shared substring,
        # action or audience in a different project is not a subject binding.
        patterns = ((_SINGLE_RULE, "subject"), (_DEFAULT_DENY, "subject"),
                    (_CAMPUS, "project"), (_MATERIALS, "project"),
                    (_NAMED_YEAR, 1), (_NAMED_DATE, "name"))
        return any(match[key] == label for line in operative.splitlines() if label in line
                   for pattern, key in patterns if (match := pattern.fullmatch(line)))
    materials = re.fullmatch(r"((?:申请|报名)材料)(提交|补交)期限", title)
    if materials:
        return (materials[1] in question and
                re.match(rf"{materials[1]}须于{_STAMP}前{materials[2]}(?:[，,]|$)", operative) is not None)
    # Repetition of an arbitrary title (e.g. a withdrawn policy name) at
    # the start of its own body supplies no independent evidence of status.
    return (operative.startswith(title) and
            re.fullmatch(rf"(?:{_AUDIENCE})?(?:培养方案|教学方案|"
                         r"(?:转专业|转学|休学|复学|入学|资助|住宿)(?:申请)?办法)", title) is not None)


def _ancillary(clause, text, title):
    if not clause.standalone:
        return False
    line = clause.text
    if _INDEX_HEADER.fullmatch(line):
        return True
    if _LABEL.fullmatch(line):
        return not _CAVEAT.search(line) and not _OPERATION_RISK.search(line)
    index = _INDEX.fullmatch(line) or _INDEX_ROW.fullmatch(line)
    if index:
        return title.startswith(index[1]) and not _CAVEAT.search(index[1])
    section = _OPERATIONS.fullmatch(line)
    return bool(section and section["area"] not in text and not _CAVEAT.search(line.replace("无障碍", ""))
                and not _OPERATION_RISK.search(line)
                and all(line[i:i + 3] not in text for i in range(len(line) - 2))
                and all(_TASK.fullmatch(item) for item in re.split("[，,]", section["tasks"])))


def _stamp(text):
    """Retain precision. A date without a clock never means midnight."""
    numbers = tuple(map(int, re.findall("[0-9]+", text)))
    try:
        date(*numbers[:3])
    except (TypeError, ValueError):
        return None
    if len(numbers) == 3:
        return numbers
    if len(numbers) == 4:
        numbers += (0,)
    if len(numbers) == 5 and numbers[3] < 24 and numbers[4] < 60:
        return numbers
    return None


def _scope(query, fields):
    scope = Scope()
    as_of = query.get("as_of")
    if as_of:
        try:
            published = date.fromisoformat(fields.get("published_date", ""))
            cutoff = date.fromisoformat(as_of)
        except (ValueError, TypeError):
            return _unknown("publication_scope_unknown", replace(scope, time="unknown"))
        if published > cutoff:
            return _unknown("future_publication", replace(scope, time="mismatch"))
        scope = replace(scope, time="match")
    filters = dict(query.get("filters", {}))
    if filters.pop("sort", "relevance") not in ("relevance", "newest"):
        return _unknown("unresolved_filter", scope)
    if filters:
        attachments = filters.pop("attachments_only", False)
        year = filters.pop("year", None)
        if (type(attachments) is not bool or (attachments and not fields.get("format"))
                or (year is not None and (type(year) is not int or not 1900 <= year <= 2100 or not as_of))
                or any(k not in {"source_id", "format", "department_type"} or k not in fields
                       or type(v) is not str for k, v in filters.items())):
            return _unknown("unresolved_filter", replace(scope, filters="unknown"))
        if ((attachments and fields["format"] == "html")
                or any(fields[k] != v for k, v in filters.items())):
            return _unknown("filter_mismatch", replace(scope, filters="mismatch"))
        scope = replace(scope, filters="mismatch" if year and published.year != year else "match")
    return scope


def read_policy(query, document) -> Reading:
    """Blind first pass. Input is limited to the projected query and document."""
    fields = document["fields"]
    text = query["text"].strip().rstrip("？?。")
    text = re.sub(r"^(?:请问|想(?:问|请教)(?:一下)?|劳驾|麻烦(?:核实|查)(?:一下|下)?|"
                  r"咨询(?:一个问题)?|请帮忙查一下|有件事没弄清)[，,]?", "", text)
    body, title = fields["body"], fields.get("title", "")
    if document["body_completeness"] != "complete":
        return _unknown("partial_source")
    if len(text) > 400 or len(title) > 400:
        return _unknown("outside_grammar_bounds")
    if any(_INSTRUCTION.search(value) for value in (text, body, title)):
        return _unknown("instruction_in_source")
    if _MISSING.search(body) or _MISSING.search(title):
        return _unknown("missing_context")
    scope = _scope(query, fields)
    if isinstance(scope, Reading):
        return scope
    clauses = _clauses(document)
    if not clauses:
        return _unknown("outside_grammar_bounds", scope)
    operative = tuple(c for c in clauses if not _ancillary(c, text, title))
    ancillary = len(operative) != len(clauses)
    clauses = operative
    publications = tuple(c for c in clauses if re.fullmatch(r"发布日期[：:][0-9]{4}-[0-9]{2}-[0-9]{2}", c.text))
    if any(c.text[-10:] != fields.get("published_date") for c in publications):
        return _unknown("publication_mismatch", replace(scope, time="unknown"))
    clauses = tuple(c for c in clauses if c not in publications)
    cutoff = re.match(rf"截至({_DATE})[，,]", text)
    if cutoff:
        stamp = _stamp(cutoff[1])
        if not stamp or date(*stamp).isoformat() != query.get("as_of"):
            return _unknown("query_time_mismatch", replace(scope, time="unknown"))
        text = text[cutoff.end():]
    operative_text = "\n".join(c.text for c in clauses)
    if set(re.findall(r"[0-9]{4}年度", title)) - set(re.findall(r"[0-9]{4}年度", body)):
        return _unknown("title_time_mismatch", replace(scope, time="unknown"))
    if set(re.findall(_AUDIENCE, title)) - set(re.findall(_AUDIENCE, operative_text)):
        return _unknown("title_audience_mismatch", replace(scope, audience="unknown"))
    periods = []
    remaining = []
    for clause in clauses:
        validity = re.fullmatch(
            rf"(?:本通知|本规定|本办法)自({_DATE})起生效(?:[，,]有效期至({_DATE}))?", clause.text)
        if not validity:
            remaining.append(clause)
            continue
        start = _stamp(validity[1])
        end = _stamp(validity[2]) if validity[2] else (9999, 12, 31)
        if not start or not end or not query.get("as_of") or periods or end < start:
            return _unknown("effective_period_unknown", replace(scope, time="unknown"))
        if not date(*start) <= date.fromisoformat(query["as_of"]) <= date(*end):
            return _unknown("outside_effective_period", replace(scope, time="mismatch"))
        periods.append(clause.as_role("effective_period"))
    if not remaining:
        return _unknown("no_policy_clauses", scope)
    # Match the heading against exactly the same clauses as the reader.
    # A separately verified validity period must not change the subject.
    eligibility = _ELIGIBILITY_QUERY.fullmatch(text)
    named_eligibility = (
        eligibility and eligibility[2] not in (None, "项目")
        and not _CAVEAT.search(eligibility[2]) and not _TITLE_QUALIFIER.search(title)
        and len(remaining) == 1 and _EXCLUSIONS.fullmatch(remaining[0].text)
        and title in {eligibility[2] + suffix for suffix in ("申请资格", "申请条件", "招募范围")}
    )
    if not named_eligibility and not _neutral_title(title, text, "\n".join(c.text for c in remaining)):
        return _unknown("title_qualification", replace(scope, version="unknown"))
    for parser in (_deadlines, _named_deadline, _materials, _topic, _access):
        result = parser(text, tuple(remaining), title, scope)
        if result is not None:
            if ancillary:
                result = replace(result, findings=(*result.findings, "ancillary_rows_checked"))
            if cutoff and not periods and result.kind in {"access", "conditional"}:
                return _unknown("effective_period_missing", replace(scope, time="unknown"))
            # The body says only "this project". The authorized heading
            # is therefore a decisive premise and needs its own whole quote.
            if named_eligibility and result.grade is not None:
                heading = Location("title", document["field_sha256"]["title"], None, 0, len(title), "subject")
                result = replace(result, basis=(heading, *result.basis))
            if scope.filters == "mismatch" and result.grade is not None:
                if not publications:
                    return _unknown("year_filter_mismatch", scope)
                # A hard filter can change the grade, not erase which
                # project's policy, eligibility and period were checked.
                result = Reading("year_filter", result.scope, 0,
                                 (publications[0].as_role("publication"), *result.basis),
                                 (*result.findings, "year_filter_mismatch"))
            if periods and result.grade is not None:
                return replace(result, basis=(*periods, *result.basis),
                               findings=(*result.findings, "effective_period_checked"))
            return result
    return _unknown("outside_policy_grammar", scope)

# Deadline claims are keyed by action and audience, never by date alone.
_DEADLINE_QUERY = re.compile(
    rf"(?:(?P<year>[0-9]{{4}})年度)?(?P<topic>奖学金|宿舍)?(?P<who>{_AUDIENCE})?"
    rf"(?P<action>{_MATTER})(?:的)?(?:截止|截至)(?P<precision>日期|时间|日)?"
    r"(?:为|是|在)?(?:什么时间|何时|哪(?:一)?天(?:的?几点)?|几点|什么时候|多少|哪日)?")
_DEADLINE_ROW = re.compile(
    rf"(?P<fix>更正(?:通知)?[：:]?|现更正[：:]?)?(?:(?:后续)?(?:说明|通知)中(?:又)?(?:写明|注明))?"
    rf"(?P<who>{_AUDIENCE})?(?P<action>{_MATTER})(?:的)?"
    rf"(?:(?:截止|截至)(?:日期|时间|日)?(?:为|是|至|到|[：:]|于)?|须于)"
    rf"(?P<first>{_STAMP})(?:前提交)?"
    rf"(?:[，,](?:现)?(?:改为|更正为|调整为)(?P<second>{_STAMP}))?"
    r"(?P<uncertain>，未(?:注明|说明)更正关系(?:或适用范围)?)?")
_REPLACE_DEADLINE = re.compile(
    rf"(?:(?:现)?将)?(?P<who>{_AUDIENCE})?(?P<action>{_MATTER})(?:的)?"
    rf"截止(?:日期|时间|日)?(?:由|从)(?P<first>{_STAMP})(?:改为|更正为|调整为)(?P<second>{_STAMP})")
_ANNUAL = re.compile(r"(?:本通知|本规定|本办法)(?:仅)?适用于([0-9]{4})年度(奖学金|宿舍)(?:评审|申请)?")


def _deadlines(text, clauses, title, scope):
    question = _DEADLINE_QUERY.fullmatch(text)
    if not question:
        return None
    action, who = question["action"], question["who"]
    scope = replace(scope, subject="match", audience="match" if who else "not_applicable")
    annual = {}
    active = {}
    corrected = False
    for clause in clauses:
        year = _ANNUAL.fullmatch(clause.text)
        if year:
            annual[(year[1], year[2])] = clause.as_role("annual_scope")
            continue
        row = _DEADLINE_ROW.fullmatch(clause.text) or _REPLACE_DEADLINE.fullmatch(clause.text)
        if not row or ("须于" in clause.text and "前提交" not in clause.text):
            return _unknown("unresolved_deadline_context", replace(scope, version="unknown"))
        if row["action"] != action:
            if row.groupdict().get("fix") or row["second"]:
                return _unknown("unresolved_correction_subject", replace(scope, version="unknown"))
            continue
        if row["who"] != who:
            # "Graduate" and "part-time graduate" are not disjoint sets.
            if _disjoint_groups(who, row["who"]):
                continue
            return _unknown("unresolved_audience", replace(scope, audience="unknown"))
        value = _stamp(row["first"])
        other = _stamp(row["second"]) if row["second"] else None
        if value is None or (row["second"] and other is None):
            return _unknown("invalid_deadline", replace(scope, time="unknown"))
        fix = row.groupdict().get("fix")
        if row.groupdict().get("uncertain") and (fix or other or not active or value in active):
            return _unknown("replacement_target_ambiguous", replace(scope, version="unknown"))
        if other is not None:
            if active and value not in active:
                return _unknown("replacement_target_missing", replace(scope, version="unknown"))
            active.pop(value, None)
            value = other
        elif fix:
            if len(active) != 1:
                return _unknown("replacement_target_ambiguous", replace(scope, version="unknown"))
            active.clear()
        if other is not None or fix:
            corrected = True
        active.setdefault(value, clause.as_role("correction" if other is not None or fix else "deadline"))
    scope = replace(scope, version="match" if corrected else "not_applicable")
    if len(annual) > 1:
        return _dispute("conflicting_annual_scope", replace(scope, time="unknown"), annual.values())
    if question["year"] and not annual:
        return _unknown("annual_scope_missing", replace(scope, time="unknown"))
    topic = question["topic"]
    if annual:
        (actual_year, actual_topic), scope_location = next(iter(annual.items()))
        if actual_topic != topic:
            return _unknown("unresolved_subject", replace(scope, subject="unknown"))
        if set(re.findall(r"([0-9]{4})年度", title)) - {actual_year}:
            return _unknown("title_time_mismatch", replace(scope, time="unknown"))
        if question["year"] and question["year"] != actual_year:
            return Reading("annual_mismatch", replace(scope, time="mismatch"), 1, (scope_location,),
                           ("annual_scope_mismatch",), (actual_year, question["year"]))
    elif topic or re.search(r"[0-9]{4}年度", title):
        return _unknown("unresolved_annual_subject", replace(scope, time="unknown"))
    if not active:
        return _unknown("no_applicable_deadline", replace(scope, subject="unknown"))
    if len(active) > 1:
        return _dispute("conflicting_deadlines", replace(scope, version="unknown"), active.values())
    value, deadline = next(iter(active.items()))
    needs_clock = bool(re.search(r"几点|时间|几时|时刻|什么时候|何时", text))
    if needs_clock and len(value) == 3:
        return _unknown("clock_time_missing", replace(scope, time="unknown"))
    precision = "time" if needs_clock else "date"
    return Reading("deadline", scope, 3, (*annual.values(), deadline),
                   ("explicit_correction",) if corrected else (), (value, precision), action, who or "")


def _attributes(group):
    """Only entailments licensed by the enrollment vocabulary."""
    mode = re.match(r"(?:非全日制|全日制)", group)
    stage = group[mode.end():] if mode else group
    facts = {stage}
    if mode:
        facts.add(mode[0])
    if stage in {"硕士生", "博士生"}:
        facts.add("研究生")
    if stage in {"本科生", "研究生", "硕士生", "博士生", "留学生"}:
        facts.add("学生")
    return facts


def _disjoint_groups(a, b):
    if not a or not b:
        return False
    union = _attributes(a) | _attributes(b)
    return {"本科生", "研究生"} <= union or {"全日制", "非全日制"} <= union


def _eligibility(who, rule, clauses, scope):
    admitted = rule["admitted"]
    excluded = re.split(r"和|及|、", rule["excluded"])
    wanted, allowed = _attributes(who), _attributes(admitted)
    for group in excluded:
        denied = _attributes(group)
        if denied <= allowed or allowed <= denied:
            return _dispute("conflicting_audience", replace(scope, audience="unknown"),
                            (clauses[0].as_role("audience"),))
        if not _disjoint_groups(admitted, group):
            return _unknown("possible_audience_overlap", replace(scope, audience="unknown"))
    if allowed <= wanted:
        return _permission(scope, True, clauses, "申请", who)
    if any(_attributes(group) <= wanted for group in excluded):
        return _permission(scope, False, clauses, "申请", who)
    return _unknown("unresolved_audience", replace(scope, audience="unknown"))

# Entity and action slots are bounded opaque names. Slot equality is exact.
# Do not let a hidden condition, negation, or modal become part of a name.
_NAME = r"[\u4e00-\u9fffA-Za-z0-9]{1,24}?"
_BACKGROUND = re.compile(rf"({_NAME})(?:介绍|展示|讲述)(?:了)?"
                         r"[\u4e00-\u9fff]{0,24}(?:风俗|历史|历史沿革|概况|发展历程|背景|风光)")
_CAVEAT = re.compile(r"不|非|仅|除|无|未|须|限|如果|原则上|尚|将|可能|可以|应|只要|条件|曾|或|且|批准|截止")
_PERMIT = ("可以", "允许", "可", "准许", "接受", "准予", "并非不允许", "并非不能", "并非不可以",
           "不是不允许", "不是不能", "不是不可以")
_DENY = ("不可以", "不允许", "禁止", "不接受", "不得", "不能", "不可", "不准", "不予受理")
_POLARITY = "(?:" + "|".join(sorted(_PERMIT + _DENY, key=len, reverse=True)) + ")"
_ASK = r"(?:能否|可否|是否允许|能不能|可不可以|是否可以|允许|可以|能|可)"
_DAY = r"(?P<days>[1-9][0-9]?|[一二三四五六七八九十])个?(?P<unit>工作日|天|日)"
_DIGITS = "零一二三四五六七八九十"


def _limit(m):
    n = m["days"]
    return (int(n) if n.isascii() else _DIGITS.index(n), m["unit"] == "工作日")


def _permission(scope, allowed, clauses, action, who="", *, conditional=False):
    scope = replace(scope, subject="match", audience="match" if who else "not_applicable",
                    conditions="match" if conditional else "not_applicable")
    basis = tuple(c.as_role("condition" if conditional else "permission" if allowed else "exclusion")
                  for c in clauses)
    return Reading("access", scope, 3, basis, answer=allowed, action=action, audience=who)


_EXCEPTION = re.compile(
    rf"(?P<exclusive>例外仅限|仅限|仅|唯一例外为)?因(?P<reason>{_NAME})(?:且|并)(?:已)?(?:经|获|由)"
    rf"(?P<authority>{_NAME})(?:审核)?批准(?:者|后|时|的)?[，,](?P<permit>方可|才可|可|可以|允许)"
    rf"在{_DAY}内(?P<verb>{_NAME})")
_APPROVED = ("已经获得", "已获得", "已经", "获得", "已获", "得到", "已有", "经")
_NOT_APPROVED = ("未获得", "未获", "未经", "没有获得", "还没有", "尚未获", "没有得到")
_APPROVAL = (rf"(?P<approval>{'|'.join(_APPROVED + _NOT_APPROVED)})"
             rf"(?P<authority>{_NAME})(?:的)?(?:审核)?批准")
_WINDOW = rf"在(?P<nth>第)?{_DAY}(?:内)?(?P<verb>{_NAME})(?:行|可以)?吗?"
_EXCEPTION_QUERIES = (
    re.compile(rf"(?:我)?因(?P<reason>{_NAME})[，,且]{_APPROVAL}[，,。]"
               rf"(?:参加|办理)?(?P<subject>{_NAME}){_ASK}{_WINDOW}"),
    re.compile(rf"(?P<subject>{_NAME})(?:遇到|碰上|因)(?P<reason>{_NAME})[，,]{_APPROVAL}"
               rf"[，,](?:{_ASK})?{_WINDOW}"),
)
_DEFAULT_DENY = re.compile(rf"(?P<subject>{_NAME})(?:一律|通常|一般|原则上)?"
                           rf"(?:不得|不接受|不允许|禁止)(?P<verb>{_NAME})")
_LATE_EXCEPTION = re.compile(
    rf"因(?P<reason>{_NAME})(?:等不可抗力)?无法按时提交的[，,]经(?P<authority>{_NAME})"
    rf"(?:审核)?批准后[，,]可在{_DAY}内补交")


def _exception(text, clauses, scope):
    if len(clauses) != 2:
        return None
    rule, exception = clauses
    question = next((m for p in _EXCEPTION_QUERIES if (m := p.fullmatch(text))), None)
    denied = _DEFAULT_DENY.fullmatch(rule.text)
    permit = _EXCEPTION.fullmatch(exception.text)
    if question and denied and permit:
        if ((not permit["exclusive"] and permit["permit"] not in {"方可", "才可"})
                or question["subject"] != denied["subject"]
                or question["verb"] != denied["verb"] or question["verb"] != permit["verb"]
                or question["authority"] != permit["authority"]
                or any(_CAVEAT.search(question[key]) for key in ("subject", "verb", "authority", "reason"))
                or _CAVEAT.search(permit["reason"])):
            return _unknown("exception_scope_unknown", replace(scope, conditions="unknown"))
        day, workday = _limit(question)
        end, weekdays = _limit(permit)
        if workday != weekdays or (day > end and not question["nth"]):
            return _unknown("exception_time_unknown", replace(scope, time="unknown"))
        # Distinct descriptions of a cause need not describe disjoint events.
        if question["reason"] != permit["reason"]:
            return _unknown("exception_cause_unknown", replace(scope, conditions="unknown"))
        allowed = day <= end and question["approval"] in _APPROVED
        return _permission(scope, allowed, clauses, question["verb"], conditional=True)
    question = re.fullmatch(rf"因({_NAME})错过截止日期[，,]还能(?:申请)?补交吗", text)
    permit = _LATE_EXCEPTION.fullmatch(exception.text)
    if (question and permit and question[1] == permit["reason"]
            and re.fullmatch(r"(?:原则上)?逾期(?:材料)?(?:一律)?不予受理", rule.text)):
        return Reading("conditional", replace(scope, subject="match", conditions="match"), 3,
                       (exception.as_role("exception"),), ("approval_and_window_required",),
                       (permit["reason"], permit["authority"], _limit(permit)), "补交")
    return None


_DUAL = rf"(?:兼具|兼有|同时具备|同时具有)(?P<first>{_NAME})(?:和|与|及)(?P<second>{_NAME})身份"
_ROLES = rf"(?P<first>{_NAME})(?:兼任|兼|同时为|同时是|也是)(?P<second>{_NAME})"
_DUAL_QUERIES = (
    re.compile(rf"(?P<campus>{_NAME}校区)(?P<project>{_NAME})[，,]{_DUAL}{_ASK}(?P<verb>{_NAME})吗?"),
    re.compile(rf"(?:我是|身为)?(?P<campus>{_NAME}校区)的{_ROLES}[，,]在(?P<project>{_NAME})"
               rf"{_ASK}(?P<verb>{_NAME})吗?"),
    re.compile(rf"(?:我是|身为)?{_ROLES}[，,]在(?P<campus>{_NAME}校区)(?:参加)?(?P<project>{_NAME})"
               rf"{_ASK}(?P<verb>{_NAME})吗?"),
)
_DUAL_RULES = tuple(re.compile(rf"{pair}(?:者|的学生|的)[，,]?(?P<modal>{_POLARITY})(?P<verb>{_NAME})")
                    for pair in (_DUAL, _ROLES))
_CAMPUS = re.compile(rf"(?P<project>{_NAME})(?:本页|本规定|本次)?(?:限于|仅限|仅适用于|只对|仅对)"
                     rf"(?P<campus>{_NAME}校区)(?:有效|适用)?")


def _dual_identity(text, clauses, scope):
    question = next((m for p in _DUAL_QUERIES if (m := p.fullmatch(text))), None)
    if not question or len(clauses) != 2:
        return None
    campus = _CAMPUS.fullmatch(clauses[0].text)
    rule = next((m for p in _DUAL_RULES if (m := p.fullmatch(clauses[1].text))), None)
    if not campus or not rule:
        return _unknown("unresolved_identity_rule", replace(scope, audience="unknown"))
    if (question["project"] != campus["project"] or question["verb"] != rule["verb"]
            or {question["first"], question["second"]} != {rule["first"], rule["second"]}
            or question["first"] == question["second"]
            or any(_CAVEAT.search(question[k]) for k in ("first", "second", "verb", "project"))
            or _CAVEAT.search(campus["campus"]) or _CAVEAT.search(question["campus"])):
        return _unknown("unresolved_dual_identity", replace(scope, audience="unknown"))
    if question["campus"] != campus["campus"]:
        if question["campus"] in campus["campus"] or campus["campus"] in question["campus"]:
            return _unknown("ambiguous_campus", replace(scope, subject="unknown"))
        return Reading("subject_mismatch", replace(scope, subject="mismatch", audience="match"),
                       0, (clauses[0].as_role("campus"), clauses[1].as_role("audience")), answer="校区")
    return _permission(scope, rule["modal"] in _PERMIT, clauses, rule["verb"], "dual", conditional=True)


_PREDICATE = r"(?:已|未)?(?:完成注册|缴费|签署协议|通过审核|取得批准)"
_COMPOUND_QUERY = re.compile(
    rf"(?:我)?({_PREDICATE})(?:且|并且|和)({_PREDICATE})[，,]?{_ASK}({_MATTER})吗?")
_COMPOUND_RULE = re.compile(
    rf"({_PREDICATE})(且|或)({_PREDICATE})者(?:可|可以)({_MATTER})([，,]其他情况不得\4)?")


def _compound(text, clauses, scope):
    question = _COMPOUND_QUERY.fullmatch(text)
    if not question or len(clauses) != 1:
        return None
    rule = _COMPOUND_RULE.fullmatch(clauses[0].text)
    if not rule or question[3] != rule[4]:
        return _unknown("unresolved_compound_rule", replace(scope, conditions="unknown"))

    def states(first, second):
        return {term.lstrip("已未"): not term.startswith("未") for term in (first, second)}

    facts, needs = states(question[1], question[2]), states(rule[1], rule[3])
    if len(facts) != 2 or facts.keys() != needs.keys():
        return _unknown("unresolved_compound_condition", replace(scope, conditions="unknown"))
    sufficient = all if rule[2] == "且" else any
    allowed = sufficient(facts[name] == value for name, value in needs.items())
    if not allowed and not rule[5]:
        # Failure to satisfy one sufficient route does not prove exclusion.
        return _unknown("no_exclusive_condition", replace(scope, conditions="unknown"))
    return _permission(scope, allowed, clauses, question[3], conditional=True)


_SINGLE_QUERY = re.compile(
    rf"(?P<participate>报名|参加|在|有关)?(?P<subject>{_NAME})??(?:之后|后|这边|这里|中|里)?[，,]?"
    rf"{_ASK}(?P<verb>{_NAME})吗?")
_SINGLE_RULE = re.compile(
    rf"(?:按|根据|依据|参加)?(?P<subject>{_NAME})??(?:的)?(?:细则|明确规定|规定是|规定|规则)?"
    rf"(?P<role>参与人员|参与者|参加者|报名人员)?[，,：:]?(?:一律)?(?P<modal>{_POLARITY})(?P<verb>{_NAME})")
_EXCLUSIONS = re.compile(
    rf"(?:本项目|本次招募)仅面向(?P<admitted>{_AUDIENCE})开放[，,]"
    rf"(?P<excluded>{_AUDIENCE}(?:(?:和|及|、){_AUDIENCE})*)不在招募范围内")
_ELIGIBILITY_QUERY = re.compile(rf"({_AUDIENCE}){_ASK}申请(?:这个|本|该)?({_NAME})?")


def _access(text, clauses, title, scope):
    multipart = re.fullmatch(r"([^？?]+)[，,？?](?:还想知道|应当|请问)?"
                             r"(?:在哪里办(?:理)?|去哪里办(?:理)?|如何办理|办理渠道(?:是什么)?|"
                             r"通过什么(?:途径|渠道)办理|提交到哪里)", text)
    if not multipart:
        return _access_core(text, clauses, title, scope)
    result = _access_core(multipart[1], clauses, title, scope)
    if result and result.kind == "access" and result.grade == 3:
        return replace(result, grade=2, findings=(*result.findings, "channel_missing"))
    return _unknown("unresolved_multipart_intent", scope)


def _access_core(text, clauses, title, scope):
    for parser in (_exception, _dual_identity, _compound):
        result = parser(text, clauses, scope)
        if result is not None:
            return result
    if len(clauses) == 1:
        clause = clauses[0]
        if re.fullmatch(r"(?:截止日期之后|逾期后?|超过截止日期后)(?:还)?能(?:补交|提交)(?:申请)?材料吗", text):
            late = re.fullmatch(rf"(?:申请材料须于({_STAMP})前提交[，,])?逾期材料(?:一律)?不予受理", clause.text)
            if late and (not late[1] or _stamp(late[1])):
                return _permission(scope, False, clauses, "补交")
        who = _ELIGIBILITY_QUERY.fullmatch(text)
        rule = _EXCLUSIONS.fullmatch(clause.text)
        if who and rule:
            subject = who[2]
            if subject not in (None, "项目") and title not in {
                subject + suffix for suffix in ("申请资格", "申请条件", "招募范围")
            }:
                return _unknown("unresolved_eligibility_subject", scope)
            return _eligibility(who[1], rule, clauses, scope)

    question = _SINGLE_QUERY.fullmatch(text)
    if not question:
        return None
    verb = question["verb"]
    subject = question["subject"] or ""
    who = subject if re.fullmatch(_AUDIENCE, subject) else ""
    if (_CAVEAT.search(verb) or (not who and _CAVEAT.search(subject))
            or (question["participate"] and not subject)):
        return _unknown("unresolved_access_qualification", scope)
    outcomes = {}
    for clause in clauses:
        row = _SINGLE_RULE.fullmatch(clause.text)
        if not row or row["verb"] != verb:
            return _unknown("unresolved_access_context", scope)
        actor = row["subject"] or ""
        if actor in {"本项目", "本次", "该项目"} and not subject:
            actor = ""
        if actor != subject or (row["role"] and question["participate"] not in {"报名", "参加"}):
            return _unknown("unresolved_access_subject", scope)
        outcomes.setdefault(row["modal"] in _PERMIT, clause)
    if len(outcomes) > 1:
        return _dispute("conflicting_permissions", replace(scope, subject="match", version="unknown"),
                        (row.as_role("permission") for row in outcomes.values()))
    allowed, proof = next(iter(outcomes.items()))
    return _permission(scope, allowed, (proof,), verb, who)

_YEAR_PREFIX = r"(?:(?P<before>[0-9]{4})年(?:度)?的?)?"
_YEAR_SUFFIX = r"(?:在?(?P<after>[0-9]{4})年度)?"
_NAMED_QUESTION = re.compile(
    rf"(?:请告知|想了解)?{_YEAR_PREFIX}(?P<name>{_NAME}){_YEAR_SUFFIX}的?"
    r"(?:(?:受理)?截止(?:时间)?(?:是|到)?(?:能查到吗|几点|什么时间|什么时候|什么|何时)?|"
    r"(?:到底|哪天)?(?:几点|何时|什么时候)截止|受理到(?:什么时间|什么时候))")
_NAMED_YEAR = re.compile(rf"({_NAME})(?:条款|规定)(?:只|仅)在([0-9]{{4}})年内有效")
_NAMED_DATE = re.compile(
    rf"(?P<fix>更正后以此为准[，,]|更正[：:]|原(?:时间|日期|期限)(?:取消|作废)[，,])?"
    rf"(?:(?:同页|同一事项(?:的另一段)?)(?:也写道|称|还写明)[，,]?)?"
    rf"{_YEAR_PREFIX}(?P<name>{_NAME})??{_YEAR_SUFFIX}[：:]?(?P<old>原载|原定)?"
    rf"(?:(?:受理)?截止(?:时间)?(?:为|是|[：:])|受理(?:到|截至))(?P<value>{_STAMP})"
    rf"(?:为止)?(?P<expires>[，,]次年失效)?")
_SEPARATE_DATE = re.compile(rf"(?:另项|其他)(?:安排|事项)[：:]({_NAME})(?:报名|申请|缴费)截止时间为({_STAMP})")


def _named_deadline(text, clauses, title, scope):
    question = _NAMED_QUESTION.fullmatch(text)
    if not question or _CAVEAT.search(question["name"]):
        return None
    annual = {}
    active = {}
    corrected = False
    if question["before"] and question["after"]:
        return _unknown("ambiguous_annual_scope", replace(scope, time="unknown"))
    name, year = question["name"], question["before"] or question["after"]
    antecedent = ()
    old = False
    for clause in clauses:
        separate = _SEPARATE_DATE.fullmatch(clause.text)
        if (separate and title.startswith(name) and name not in clause.text and separate[1] not in text
                and not _CAVEAT.search(separate[1]) and _stamp(separate[2])):
            continue
        period = _NAMED_YEAR.fullmatch(clause.text)
        if period and period[1] == name:
            annual[period[2]] = clause.as_role("annual_scope")
            continue
        row = _NAMED_DATE.fullmatch(clause.text)
        if not row or ((row["name"] or not (annual or active)) and row["name"] != name):
            return _unknown("unresolved_deadline_subject", scope)
        stamp = _stamp(row["value"])
        if not stamp:
            return _unknown("invalid_deadline", replace(scope, time="unknown"))
        stated_year = row["before"] or row["after"]
        if (row["before"] and row["after"]) or (row["expires"] and not stated_year):
            return _unknown("ambiguous_annual_scope", replace(scope, time="unknown"))
        if stated_year:
            if int(stated_year) != stamp[0]:
                return _unknown("deadline_year_mismatch", replace(scope, time="unknown"))
            annual[stated_year] = clause.as_role("annual_scope")
        if row["fix"]:
            if len(active) != 1:
                return _unknown("replacement_target_ambiguous", replace(scope, version="unknown"))
            if not row["name"] and not annual and not antecedent:
                antecedent = (replace(next(iter(active.values())), role="subject"),)
            active.clear()
            corrected = True
        old = bool(row["old"])
        active[stamp] = clause.as_role("correction" if row["fix"] else "deadline")
    scope = replace(scope, subject="match", version="match" if corrected else "not_applicable")
    if len(annual) > 1:
        return _dispute("conflicting_annual_scope", replace(scope, time="unknown"), annual.values())
    if (year and not annual) or (annual and not year):
        return _unknown("unresolved_annual_scope", replace(scope, time="unknown"))
    if annual:
        actual = next(iter(annual))
        if set(re.findall(r"([0-9]{4})年度", title)) - {actual}:
            return _unknown("title_time_mismatch", replace(scope, time="unknown"))
        if actual != year:
            return Reading("annual_mismatch", replace(scope, time="mismatch"), 1,
                           tuple(annual.values()), ("annual_scope_mismatch",), (actual, year))
    if len(active) > 1:
        return _dispute("conflicting_deadlines", replace(scope, version="unknown"), active.values())
    if old:
        return _unknown("original_version_only", replace(scope, version="unknown"))
    if not active or len(next(iter(active))) != 5:
        return _unknown("clock_time_missing", replace(scope, time="unknown"))
    value, deadline = next(iter(active.items()))
    periods = tuple(loc for loc in annual.values() if loc.start != deadline.start)
    return Reading("deadline", scope, 3, (*periods, *antecedent, deadline),
                   ("explicit_correction",) if corrected else (), (value, "time"))


_MATERIALS = re.compile(
    rf"(?:(?P<who>{_AUDIENCE})?申请(?P<object>校内宿舍|宿舍)?(?:须|需要|应当)提交|"
    rf"申请材料(?:包括|为|[：:])|(?:要)?(?:申领|申办|申请)?(?P<project>{_NAME})[，,：:]?(?:申请)?"
    rf"(?:(?:所需)?材料(?:清单)?(?:包括|为)|(?:应当|须|需要|需|请|要求)(?:提交|提供|备好|备齐|交)))"
    r"(?P<items>[\u4e00-\u9fffA-Za-z0-9、]{1,200})")
_MATERIAL_INTENT = r"(?:具体)?(?:(?:需要|要准备|要|交)(?:哪些|什么)材料|材料(?:有)?哪些|材料(?:清单|要求))"
_CHANNEL_INTENT = r"(?:提交到哪里|在哪里办(?:理)?|办理渠道(?:是什么)?|如何递交|通过什么渠道办理)"
_MATERIALS_QUERY = re.compile(
    rf"(?:(?P<who>{_AUDIENCE})?申请(?P<object>校内宿舍|宿舍)?(?:需要提交哪些材料|要准备哪些材料|材料有哪些)|"
    rf"(?:办理|申领|申请)?(?P<project>{_NAME})的?{_MATERIAL_INTENT})"
    rf"(?P<channel>[，,与和及]{_CHANNEL_INTENT}(?:能说一下吗)?)?")
_CHANNEL_FIRST = re.compile(rf"(?:请告知)?({_NAME})的?{_CHANNEL_INTENT}[，,与和及]"
                            rf"(?:{_MATERIAL_INTENT}|(?:必需|所需)?材料(?:有哪些)?)")


def _materials(text, clauses, title, scope):
    question = _MATERIALS_QUERY.fullmatch(text)
    reverse = _CHANNEL_FIRST.fullmatch(text)
    if not question and not reverse:
        return None
    project = question["project"] if question else reverse[1]
    who = question["who"] if question else None
    kind = question["object"] if question else None
    needs_channel = bool(reverse or question["channel"])
    row = _MATERIALS.fullmatch(clauses[0].text)
    if (not row or row["project"] != project or (project and _CAVEAT.search(project))
            or row["who"] != who or row["object"] != kind):
        return _unknown("unresolved_materials_subject", scope)
    if (re.search(r"任选|任一|必须|另|等|不|或|如|可能|之一|仅需|可选|无需|至|交|到|"
                  r"通过|寄|发送|上传|办理|转|由|并|须|前往|线上|线下|渠道|地址|"
                  r"窗口|平台|邮箱|送|办公室|教务处|网站|网上|线下|系统|受理|领取|递|截止", row["items"])
            or any(not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{0,24}"
                                    r"(?:表|单|书|卡|件|证|信|条|回执|说明|记录|证明|简历|照片|报告)", item)
                   for item in re.split(r"、|和|及|与", row["items"]))):
        return _unknown("unresolved_materials_qualifier", scope)
    basis = [clauses[0].as_role("materials")]
    for clause in clauses[1:]:
        if re.fullmatch(r"提交渠道(?:与具体联系人)?(?:将)?另行通知", clause.text) and needs_channel:
            basis.append(clause.as_role("missing_channel"))
        elif clause.text == "材料缺一不可":
            basis.append(clause.as_role("mandatory_items"))
        else:
            return _unknown("unresolved_materials_context", scope)
    scope = replace(scope, subject="match", audience="match" if who else "not_applicable")
    return Reading("materials", scope, 2 if needs_channel else 3, tuple(basis),
                   ("channel_missing",) if needs_channel else (), row["items"])


def _topic(text, clauses, title, scope):
    if len(clauses) != 1:
        return None
    clause = clauses[0]
    question = re.fullmatch(
        rf"(?:有|如何查询|关于|想知道|能否说明)?({_NAME})(?:的|[，,])"
        r"((?:退款|退费|申请|报名|办理|参加|收费|资格)(?:方式|流程|步骤|时间|期限|限制|条件|标准))"
        r"(?:是什么|吗)?", text)
    background = _BACKGROUND.fullmatch(clause.text)
    if (question and background and not _CAVEAT.search(clause.text)
            and not re.search(r"退款|退费|退回|收费|办理|申请|条件|资格|期限|时间|通过|流程", clause.text)):
        if question[1] == background[1]:
            return Reading("background", replace(scope, subject="match"), 1, (clause.as_role("topic"),))
        if (question[1] not in clause.text and question[1] not in title and background[1] not in question[1]
                and not _CAVEAT.search(background[1])):
            return Reading("subject_mismatch", replace(scope, subject="mismatch"), 0,
                           (clause.as_role("subject"),), answer="项目")
    facility = re.fullmatch(r"(图书馆|体育馆|食堂|校医院)(?:寒假|暑假|周末)?开放时间(?:是什么|是几点)", text)
    if (facility and (materials := _MATERIALS.fullmatch(clause.text))
            and materials["object"] and facility[1] not in clause.text + title):
        return Reading("subject_mismatch", replace(scope, subject="mismatch"), 0,
                       (clause.as_role("subject"),), answer="事项")
    return None

# The second pass accepts a whole assertion, never an affirmative substring
# inside a longer (potentially contradictory) model explanation.
_ACCESS_CLAIM = re.compile(
    rf"(?P<bound>按所述条件[，,])?(?P<who>{_AUDIENCE})?(?P<modal>{_POLARITY})"
    rf"(?P<verb>{_NAME})(?P<partial>。未说明办理渠道)?")
_CONDITIONAL_CLAIM = re.compile(
    rf"因(?P<reason>{_NAME})[，,]经(?P<authority>{_NAME})(?:审核)?批准后[，,]可在{_DAY}内补交")
_TIME_CLAIM = re.compile(
    rf"(?:生效的|有效的)?(?P<action>{_MATTER})?(?:截止|截至)(?:日期|时间|日)?"
    rf"(?:为|是|[：:])(?P<value>{_STAMP})")


def _judge(match):
    return "supported" if match else "contradicted"


def assess_rationale(reading: Reading, rationale: str) -> str:
    claim = rationale.strip().removesuffix("。")
    kind = reading.kind
    if kind == "access":
        row = _ACCESS_CLAIM.fullmatch(claim)
        if not row or (row["who"] and row["who"] != reading.audience):
            return "unknown"
        if row["verb"] != reading.action and not (row["bound"] and row["verb"] == "办理"):
            return "unknown"
        if (row["modal"] in _PERMIT) != reading.answer:
            return "contradicted"
        if reading.scope.conditions == "match" and not row["bound"]:
            return "unknown"
        return "supported" if bool(row["partial"]) == (reading.grade == 2) else "unknown"
    if kind == "conditional":
        row = _CONDITIONAL_CLAIM.fullmatch(claim)
        if row:
            return _judge((row["reason"], row["authority"], _limit(row)) == reading.answer)
        if re.fullmatch(r"(?:无须|无需)(?:审核)?批准(?:即可|就能)补交", claim):
            return "contradicted"
    if kind == "deadline":
        row = _TIME_CLAIM.fullmatch(claim)
        if not row or (row["action"] and row["action"] != reading.action):
            return "unknown"
        given = _stamp(row["value"])
        actual, precision = reading.answer
        if not given:
            return "unknown"
        if given[:3] != actual[:3]:
            return "contradicted"
        if len(given) == 3 and precision == "date":
            return "supported"
        return _judge(given == actual) if len(given) == len(actual) else "unknown"
    if kind == "annual_mismatch":
        source, target = reading.answer
        year = re.fullmatch(r"仅适用于([0-9]{4})年度[，,]可提供背景", claim)
        if year:
            return _judge(year[1] == source)
        relative = re.fullmatch(r"(?:仅)?适用于(旧|所问|当前|本)年度[，,](可提供背景|可直接回答)", claim)
        if relative:
            return _judge(relative[1] == "旧" and source < target and relative[2] == "可提供背景")
    if kind == "materials":
        parts = re.fullmatch(r"(仅回答|已回答|未回答)材料问题[，,](未说明|已说明|说明了)办理渠道", claim)
        if parts and reading.grade == 2:
            return _judge(parts[1] != "未回答" and parts[2] == "未说明")
        items = re.fullmatch(r"(?:申请材料|所需材料)(?:为|包括|[：:])([\u4e00-\u9fffA-Za-z0-9、]+)", claim)
        if items and reading.grade == 3 and items[1] == reading.answer:
            return "supported"
    if kind in {"background", "subject_mismatch"}:
        scope = re.fullmatch(r"(项目|校区|事项)(相同|不同)[，,](适用范围相符|适用范围不符|仅提供背景)", claim)
        expected = "项目" if kind == "background" else reading.answer
        if scope and scope[1] == expected:
            if (scope[2] == "相同") != (kind == "background"):
                return "contradicted"
            if scope[3] == "适用范围相符":
                return "unknown" if kind == "background" else "contradicted"
            return _judge((scope[3] == "仅提供背景") == (kind == "background"))
    if kind == "year_filter":
        match = re.fullmatch(r"发布(?:时间|日期)(不符合|符合)(?:年份|年度)筛选", claim)
        if match:
            return _judge(match[1] == "不符合")
    return "unknown"
