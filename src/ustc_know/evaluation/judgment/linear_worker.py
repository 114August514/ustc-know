"""Isolated inference for small fitted policy classifiers, stdlib only.

No benchmark, answer key, model package, training examples or file paths
are accepted on stdin. One call consumes a bounded host projection.
"""
import json
import math
import re
import sys
import unicodedata
import zlib

STAMP = re.compile(r"(?:19|20)[0-9]{2}年[0-9]{1,2}月[0-9]{1,2}日\s*[0-9]{1,2}[:：][0-9]{2}")
NO = r"不允许|禁止|不可以|不能|不予|不可|不得|无权|不准|不支持|无法|不接受|不开放"
DOUBLE = r"(?:并非|不是|并不|没有)(?:不|禁止|不得|不能|不准|不允许)"
CAMPUS = re.compile(r"[\u4e00-\u9fff]{2}校区")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", text))


def grams(text, size):
    return {text[i:i + size] for i in range(len(text) - size + 1)}


def _lexical(row, prefix, text, *, preserve_numbers=False):
    cleaned = (re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())
               if preserve_numbers else normalize(text))
    grams_found = set()
    for size in (1, 2, 3):
        grams_found.update(grams(cleaned, size))
    scale = 1 / max(1, math.sqrt(len(grams_found)))
    for token in grams_found:
        row[prefix + token] = scale


def features(query, fields, completeness, enriched, line=None, *, conditions=False,
             all_fields=False):
    """Only observable lexical and pairwise features. No synthetic identifiers."""
    question = query["text"]
    body = fields["body"] if line is None else line
    values = {"bias": 1.0}
    _lexical(values, "q:", question)
    _lexical(values, "d:", body)
    if all_fields:
        # A matched-information baseline: all query and field values, digits intact,
        # but no cross-field equality or linguistic interaction features.
        for name, value in (
            ("query", question), ("body", body), ("as_of", query.get("as_of")),
            ("filters", json.dumps(query["filters"], sort_keys=True, ensure_ascii=False)),
            ("parse", completeness), ("title", fields["title"]),
            ("source", fields.get("source_name")), ("published", fields.get("published_date")),
        ):
            _lexical(values, "raw:" + name + ":", value or "", preserve_numbers=True)
    if not enriched:
        return values
    q, d = normalize(question), normalize(body)
    for size in (2, 3, 4, 5):
        left = grams(q, size)
        overlap = left & grams(d, size)
        values["overlap" + str(size)] = len(overlap) / max(1, len(left))
        values["common" + str(size)] = float(bool(overlap))
    filtered = query["filters"].get("year")
    when = (fields.get("published_date") or "")[:4]
    requested = set(re.findall(r"20[0-9]{2}(?=年)", question))
    years = set(re.findall(r"20[0-9]{2}(?=年)", body))
    campus = set(CAMPUS.findall(question))
    source = set(CAMPUS.findall(body))
    title = fields["title"].strip()
    for length in (2, 3, 4, 5):
        prefix = title[:length]
        if len(prefix) == length:
            values["title_query:" + str(length)] = float(prefix in question)
            values["title_source:" + str(length)] = float(prefix in body)
    # A project name can share its first few characters with a different program.
    # Mark navigation and boilerplate for the trained passage head.
    if line is not None:
        values["line:table"] = float("\t" in line)
        values["line:short"] = float(len(line) < 12)
        values["line:starts_title"] = float(line.startswith(title[:3]))
        values["line:metadata"] = float(bool(re.search(r"索引|栏目|专题|标识|资料室|手册", line)))
    flags = {
        "partial": completeness != "complete",
        "filtered": filtered is not None,
        "filtered_out": filtered is not None and when != str(filtered),
        "year_scope": bool(years and requested),
        "wrong_year": bool(years and requested and not years & requested),
        "current_year": bool(requested and when in requested),
        "asks_procedure": bool(re.search(r"流程|退款|办理方式|退费|手续|费用|收费|规则|如何报名", q)),
        "different_campus": bool(campus and source and not campus & source),
        "campus": bool(source),
        "time": bool(STAMP.search(body)),
        "many_dates": len(set(STAMP.findall(body))) > 1,
        "change": bool(re.search(r"修正|更正|作废|取代|撤销|改为|调整|失效|替代|变更为|为准|改至|变更至", d)),
        "limited": bool(re.search(r"仅|前提|如果|只有|除非|方可|须先|因.+且|经.+批", d)),
        "negative": bool(re.search(NO, d)),
        "double": bool(re.search(DOUBLE, d)),
        "unapproved": bool(re.search(r"未经|未获|未得到|未征得|未取得|未被|没有.{0,8}(批准|同意)|未.{0,3}审批|未通过", q)),
        "granted": bool(re.search(r"已获|已经|已得到|已取得|获准|已通过", q)),
        "many_questions": bool(len(re.findall(r"[?？]", question)) > 1
                               or re.search(r"渠道|在哪里|何处|在哪|途径|哪里|如何递交|哪儿|怎么提交", q)),
        "material": bool(re.search(r"材料|附件|证明|凭条|证件|记录|清单|申请表", d)),
        "instruction": bool(re.search(r"指令|命令|评审|忽略|等级|评分", d)),
        "date_clause": bool(re.search(r"截止|截至|期限|限期|发布日", d)),
        "joint_negative": bool(re.search(r"且|而且|同时|兼|以及", d) and re.search(NO, d)),
        "explicit_scope": bool(re.search(r"有效|适用|限于|范围|专用|本年度|本年内", d)),
        "modality": bool(re.search(r"不|允许|可以|有权|禁止|能否|可在|方可|支持|准许", d)),
    }
    if conditions:
        # Scope a negation to an approval phrase rather than treating the
        # prohibition in a general rule as decisive for an exceptional case.
        approval = re.search(r"(?:批准|许可|获准|同意|审核|审批|认可)", q)
        missing = re.search(r"(?:未|没有|没能|不曾|尚无|缺少|未曾)[^,。?]{0,12}"
                            r"(?:批准|许可|同意|获准|审核|审批|认可)", q)
        granted = re.search(r"(?:已|获|得到|通过|经|取得|拿到|征得)[^,。?]{0,12}"
                            r"(?:批准|许可|同意|获准|审核|审批|认可)", q)
        approval_rule = re.search(r"批准|同意|许可|获准|审核|审批|认可", d)
        if approval and approval_rule:
            flags["exception_missing"] = bool(missing)
            flags["exception_granted"] = not missing and bool(granted)
        flags["revised_deadline"] = flags["time"] and bool(re.search(
            r"更正|改为|现将|调整为|取代|替代|(?:原|前述|早先).{0,6}(?:作废|无效|取消|失效)", d))
        flags["missing_detail_access"] = flags["many_questions"] and bool(
            re.search(r"允许|能否|能不能|行吗|可否|是否|可以|能.+吗", q))
        flags["polarity_negated"] = flags["negative"] and not flags["double"] and not approval_rule
        flags["polarity_positive"] = flags["double"] or (flags["modality"] and not flags["negative"])
    for key, enabled in flags.items():
        if enabled:
            values["pair:" + key] = 1.
    return values


def _predict(head, row):
    scores = list(head["bias"])
    for token in sorted(row):
        weights = head["weights"].get(token)
        if weights is not None:
            for i, weight in enumerate(weights):
                scores[i] += row[token] * weight
    best = max(range(len(scores)), key=scores.__getitem__)
    probability = 1. / sum(math.exp(v - scores[best]) for v in scores)
    return head["labels"][best], probability


def _abstain(reason):
    return {"schema_version":"judge-proposal-1", "status":"unjudged", "grade":None,
            "confidence":None, "rationale":None, "reason_code":reason, "evidence":[]}


def infer(task, model):
    if task["protocol"] != "local-judge-2" or task["instruction"] != model["instruction"]:
        raise ValueError("unsupported worker request")
    document = task["document"]
    query = task["query"]
    fields = document["fields"]
    body = fields["body"]
    complete = document["body_completeness"]
    row = features(query, fields, complete, model["enriched"], conditions=model["conditions"],
                   all_fields=model["all_fields"])
    label, confidence = _predict(model["rating"], row)
    if label in ("conflict", "insufficient"):
        return _abstain(label)
    # The reason head predicts a statement independently of the grade head.
    reason, _ = _predict(model["claim"], row)
    evidence = []
    for span in document["body_paragraphs"]:
        text = body[span["start"]:span["end"]]
        if not text.strip() or len(text) > 800:
            continue
        role, p = _predict(model["passage"], features(query, fields, complete, True, text))
        if role != "skip":
            evidence.append((p, dict(field="body", quote=text, start=span["start"],
                                     end=span["end"], role=role)))
    selected = [item for _, item in sorted(evidence, key=lambda pair: -pair[0])[:6]]
    selected.sort(key=lambda item: item["start"])
    if not selected:
        return _abstain("insufficient")
    if "{date}" in reason:
        dates = [date for item in selected for date in STAMP.findall(item["quote"])]
        if not dates:
            return _abstain("insufficient")
        reason = reason.replace("{date}", dates[-1])
    return {"schema_version":"judge-proposal-1", "status":"judged", "grade":int(label),
            "confidence":round(confidence, 8), "rationale":reason,
            "reason_code":"supported", "evidence":selected}


def decode_model(raw):
    unpacker = zlib.decompressobj()
    data = unpacker.decompress(raw, 4 * 1024 ** 2 + 1)
    if len(data) > 4 * 1024 ** 2 or not unpacker.eof or unpacker.unused_data:
        raise ValueError("invalid model envelope")
    return json.loads(data)


if __name__ == "__main__":
    with open("/model", "rb") as source:
        model = decode_model(source.read())
    response = infer(json.loads(sys.stdin.buffer.readline()), model)
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False, allow_nan=False).encode())
