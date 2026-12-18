"""Supplementary mechanism probe, outside all model and release decisions.

Read one precommitted, fictional fixture. Use the same pure tests and
full literal citations on each rendering. A rewritten rendering is a new
synthetic example, never admissible as evidence for the original text.
"""
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from test_pilot_semantic import _review

FAMILIES = ("permit", "negation", "audience", "deadline")
BASE = Path(__file__).parent / "fixtures/judgment"
SHA = "e6e36502d335150cd4102808da1aa3d60e44fe0555c6ac6a76e66e4f251a5141"


def alternate(text):
    """A fixed conservative synonym preprocessor, for a shadow comparison only."""
    value = unicodedata.normalize("NFKC", text).strip()
    value = re.sub(r"^(?:烦请告知|请告诉我|请教一下|请问|我想咨询|我想问下|想知道)[, ]*", "", value)
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"^(?:本活动|本次活动|本次项目|本项活动|本计划)", "本项目", value)
    for source, target in [
        ("是否能够","能否"), ("是否可以","能否"), ("可不可以","能否"),
        ("能不能","能否"),
        ("不予许可","不允许"), ("禁止进行","禁止"), ("不能够","不能"),
        ("不准","不得"), ("严禁","禁止"), ("不许","不允许"),
        ("准予","允许"), ("准许","允许"),
        ("可以进行","可以"), ("获准","允许"), ("能够","可以"),
        ("最后期限","截止时间"), ("截止时刻","截止时间"), ("截至时间","截止时间"),
        ("何日","哪天"), ("是在哪一天","是哪天"), ("几点钟","几点"),
    ]:
        value = value.replace(source, target)
    return value.replace("?", "？").replace(",", "，")


def measure(records):
    totals = {}
    for arm in ("as_written", "synonyms"):
        for version in ("a", "b"):
            counts = {"pairs": 0, "correct_supported": 0, "opposite_supported": 0,
                      "wrong_grade_supported": 0, "missing_attachment_supported": 0,
                      "unknown_correct": 0, "literal": 0, "by_family": {}}
            for row in records:
                q, d = row["query"], row[version]
                if arm == "synonyms":
                    q, d = alternate(q), alternate(d)
                counts["pairs"] += 1
                group = counts["by_family"].setdefault(row["family"], {"correct":0, "false":0})
                for key, body, claim, grade in (
                    ("correct", d, row["correct"], 3),
                    ("opposite", d, row["incorrect"], 3),
                    ("wrong_grade", d, row["correct"], 0),
                    ("missing_attachment", d + "\n具体例外以附件为准。", row["correct"], 3),
                ):
                    result = _review(q, body, claim, grade)
                    if result.literal != "pass":
                        raise ValueError("invalid probe")
                    counts["literal"] += 1
                    if key == "correct" and result.verdict == "unknown":
                        counts["unknown_correct"] += 1
                    if result.verdict == "supported":
                        counts[key + "_supported"] += 1
                        group["correct" if key == "correct" else "false"] += 1
            totals[arm + "_" + version] = counts
    return totals


def main():
    raw = (BASE / "policy-transfer-v1.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("wrong synthetic inventory")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len({r["id"] for r in rows}) != len(rows) or len(rows) != 20:
        raise ValueError("unexpected number of scenarios")
    if any(sum(r["family"] == f for r in rows) != 5 for f in FAMILIES):
        raise ValueError("expected five groups per stratum")
    print(json.dumps(measure(rows), ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
