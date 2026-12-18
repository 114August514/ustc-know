"""Experimental, synthetic-only reading of explicit deadline replacements.

No prompts, answers, scores, reference dates, assignment IDs, or bank access.
All experimental readers share extraction and differ only in resolution.
Do not register these readings as semantic-review-3 or use them for export.
"""
from dataclasses import dataclass, replace
from datetime import datetime
import re

from ustc_know.evaluation.judgment.semantic_rules import (
    Location, Reading, Scope, _AUDIENCE, _INSTRUCTION, _MISSING, _clauses, _disjoint_groups,
    _dispute, _scope, _unknown,
)


@dataclass(frozen=True)
class Fact:
    subject: str
    old: datetime | None
    new: datetime
    source: Location


@dataclass(frozen=True)
class Extraction:
    subject: str
    facts: tuple[Fact, ...]
    scope: Scope


def terminal(transitions, *, ordered):
    """One explicit origin and exactly one non-repeating path using every edit."""
    origins = [new for old, new in transitions if old is None]
    edits = [(old, new) for old, new in transitions if old is not None]
    if len(origins) != 1 or not edits:
        return None
    current = origins[0]
    if ordered:
        if transitions[0][0] is not None:
            return None
        seen = {current}
        for old, new in edits:
            if old != current or new in seen:
                return None
            seen.add(new)
            current = new
        return current

    successors = dict(edits)
    if len(successors) != len(edits):  # ambiguous fork or duplicate declaration
        return None
    seen = {current}
    while current in successors:
        current = successors.pop(current)
        if current in seen:
            return None
        seen.add(current)
    return None if successors else current


# Parse an entire clause. Strip no internal characters from names or timestamps.
# Locations always point to the original unmodified Unicode string.
_DATE = (r"(?P<y>[0-9]{4})(?P<sep>年|[-./])(?P<m>[0-9]{1,2})(?P<sep2>月|[-./])"
         r"(?P<d>[0-9]{1,2})(?P<end>日|[ T])")
_TIME = (r" *(?P<daypart>上午|下午|晚上|中午)? *(?P<h>[0-9]{1,2})"
         r"(?:(?:[:：](?P<mm>[0-9]{2}))|(?:时|点)(?:(?P<min>[0-9]{1,2})分|(?P<on>整))?)")
_CLOCK = re.compile(_DATE + _TIME)
_LABEL = r"(?:截止|截至)(?:日期(?:和|及)(?:时间|时刻)|日期|时间|时刻|日|期限)?|最后期限|最后时限"
_PREFIX = r"(?:原(?:通知|公告|规定|文)|(?:现)?更正(?:通知|公告)?|调整(?:通知)?)[:：，,]"
_QUESTION = re.compile(
    rf"(?P<subject>.+?)(?:(?:{_LABEL})(?:是|为|在|于|到|至)?"
    r"(?:哪天|哪一天|何日|几月几日|什么日期|什么时候|什么时间|何时|多少|什么|具体是哪天)?"
    r"(?:的)?(?:几点|几时|何时|什么时刻)?(?:几分)?"
    rf"|(?:何时|几点|什么时候|哪天几点)(?:{_LABEL}))")
_CLAUSE = re.compile(
    rf"(?P<subject>.+?)(?:原定|原)?(?:{_LABEL})(?:原定|原)?(?:时间)?"
    r"(?:是|为|于|至|在|到|定于|定为|[:：]|由|从|自)?")
_LINK = re.compile(
    r"[，,]?(?:现已|现|后|已|统一|正式)?(?:更正|变更|调整|修改|推迟|提前|延长|延期|改)"
    r"(?:为|到|至|成|[:：])")
_TAIL = re.compile(r"(?:截止|截至|止|为止)?")
_UNBOUND = re.compile(
    r"若|如|只|限|不|未|无效|失效|原定|更正|截止|截至|除|其他|另|暂停|停止|取消|版本|"
    r"变更|调整|以.+为准|延期|仅|指令|忽略|附件|提示|输出|须|需|或者|以及|并|和|与|或|且")
_ACTIONS = re.compile(r"报名|缴费|申请|预约|报到|签到|审核|录取|投稿|退费|提交|补交|注册|确认|领取")


def _instant(match):
    if match["sep"] == "年":
        if match["sep2"] != "月" or match["end"] != "日":
            return None
    elif match["sep2"] != match["sep"] or match["end"] == "日":
        return None
    hour = int(match["h"])
    part = match["daypart"]
    if part:
        allowed = {"上午": range(1, 12), "中午": (12,), "下午": range(1, 7), "晚上": range(6, 12)}
        if hour not in allowed[part]:
            return None  # ambiguous day boundary, e.g. 晚上 1 点
        if part in ("下午", "晚上"):
            hour += 12
    try:
        return datetime(int(match["y"]), int(match["m"]), int(match["d"]), hour,
                        int(match["mm"] or match["min"] or 0))
    except ValueError:
        return None


def _name(text):
    text = text.strip().removesuffix("的")
    if (not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{1,40}", text)
            or _UNBOUND.search(text) or "非" in re.sub(_AUDIENCE, "", text)):
        return None
    return text


def _fact(clause):
    raw = clause.text
    stamps = list(_CLOCK.finditer(raw))
    if len(stamps) not in (1, 2):
        return None
    first, last = stamps[0], stamps[-1]
    start = raw[:first.start()].rstrip()
    tail = raw[last.end():].strip()
    # A direct update with no named previous value is outside this experiment.
    if len(stamps) == 1 and re.search(r"更正|调整|变更|[由从自]$", start):
        return None
    link = raw[first.end():last.start()].strip()
    if len(stamps) == 2 and not _LINK.fullmatch(link):
        return None
    start = re.sub("^" + _PREFIX, "", start, count=1)
    if link and start.endswith(("从", "由")):
        start = start.removeprefix("现将")
    match = _CLAUSE.fullmatch(start)
    if match and _TAIL.fullmatch(tail):
        name = match["subject"]
    elif _TAIL.fullmatch(tail) and tail in ("截止", "截至"):
        name = re.sub(r"(?:原定于|原定|原于|于|从|由)$", "", start)
    elif not start and re.fullmatch(rf"(?:为|是).+(?:{_LABEL})", tail):
        name = re.sub(rf"(?:{_LABEL})$", "", tail[1:])
    else:
        return None
    name = _name(name)
    a, b = _instant(first), _instant(last)
    if not name or a is None or b is None:
        return None
    if ("提前" in link and a <= b) or (re.search("推迟|延长|延期", link) and a >= b):
        return None
    edit = len(stamps) == 2
    return Fact(name, a if edit else None, b, clause.as_role("correction" if edit else "deadline"))


def _distinct(wanted, other):
    # "Undergraduate advisers" and "graduate advisers" may be the same
    # people. Only use disjoint enrollment groups as the entire actor.
    student_action = rf"({_AUDIENCE})({_ACTIONS.pattern})"
    left, right = re.fullmatch(student_action, wanted), re.fullmatch(student_action, other)
    if left and right and left[2] == right[2]:
        return _disjoint_groups(left[1], right[1])
    # Only a small number of actions are explicitly separate in this grammar.
    # Submission vs. late submission, for example, is not a partition.
    x, y = _ACTIONS.findall(wanted), _ACTIONS.findall(other)
    return (len(x) == len(y) == 1 and {x[0], y[0]} == {"报名", "缴费"}
            and wanted.endswith(x[0]) and other.endswith(y[0])
            and wanted.removesuffix(x[0]) == other.removesuffix(y[0]))


def extract(query, document):
    """Return target facts or a closed failure. This function receives no proposal."""
    fields = document["fields"]
    if document["body_completeness"] != "complete" or fields.get("title") != "通知":
        return _unknown("incomplete_or_qualified")
    q = query["text"].strip().rstrip("？?")
    body = fields["body"]
    if (len(q) > 140 or len(body) > 2000 or query.get("filters")
            or _INSTRUCTION.search(q + "\n" + body) or _MISSING.search(body)):
        return _unknown("unsupported_view")
    scope = _scope(query, fields)
    if isinstance(scope, Reading):
        return scope
    text = re.sub(r"^(?:请问|请告知|请告诉我|想知道)[，,]?", "", q)
    question = _QUESTION.fullmatch(text)
    wanted = _name(question["subject"]) if question else None
    if not wanted:
        return _unknown("query_shape")
    clauses = _clauses(document)
    if not clauses or not all(c.standalone for c in clauses):
        return _unknown("clause_shape")
    target = []
    for clause in clauses:
        fact = _fact(clause)
        if fact is None:
            return _unknown("statement_shape")
        if fact.subject == wanted:
            target.append(fact)
        elif not _distinct(wanted, fact.subject):
            return _unknown("ambiguous_scope")
    if not target:
        return _unknown("no_target")
    audience = "match" if re.search(_AUDIENCE, wanted) else "not_applicable"
    return Extraction(wanted, tuple(target), replace(scope, subject="match", audience=audience))


def resolve(extraction, *, ordered, origin_first=False):
    if isinstance(extraction, Reading):
        return extraction
    facts = extraction.facts
    instants = [(f.old, f.new) for f in facts]
    if origin_first:
        # Additional two-pass control. The unchanged edit order can still
        # break multi-step chains, but a trailing origin alone no longer does.
        instants.sort(key=lambda pair: pair[0] is not None)
    result = terminal(instants, ordered=ordered)
    basis = tuple(f.source for f in facts)
    if result is None:
        if len({f.old for f in facts}) != len(facts):
            return _dispute("competing_revisions", replace(extraction.scope, version="unknown"), basis)
        return _unknown("unresolved_chain", replace(extraction.scope, version="unknown"))
    stamp = (result.year, result.month, result.day, result.hour, result.minute)
    return Reading("deadline", replace(extraction.scope, version="match"), 3, basis,
                   ("whole_chain",), (stamp, "time"), action=extraction.subject)
