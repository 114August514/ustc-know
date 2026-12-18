"""Single-document reading and exact, ordered summaries on synthetic notices."""
from types import SimpleNamespace
import unittest

from test_snapshot import record
from ustc_know.corpus.snapshot import import_record
from ustc_know.knowledge.answer import analyze, ask, summarize_selected
from ustc_know.knowledge.evidence import Evidence, check_evidence
from ustc_know.knowledge.extract import extract


def notice(n, title, *lines, source="cs"):
    return import_record(dict(record(n, source), title=title, content_text="\r\n".join(lines)))


def service(*documents):
    docs = {doc["document_id"]: doc for doc in documents}
    rows = {key: extract(doc) for key, doc in docs.items()}
    return SimpleNamespace(
        context=SimpleNamespace(backend="sqlite", snapshot_id="a" * 64),
        document=lambda key: (docs[key], rows[key]),
        engine=SimpleNamespace(documents=lambda keys: [docs[key] for key in keys]),
        rows=rows,
    )


class ProductAnswers(unittest.TestCase):
    def setUp(self):
        title = "本科生转专业申请通知"
        self.doc = notice(1, title, "首页", title, "各位同学：", "", "现将事项通知如下。",
                          "申请条件：在读学生。", "申请材料：成绩单和学习计划，说明与目标专业的联系。",
                          "办理流程：登录教务系统，选择目标专业并提交。",
                          "申请截止时间为2026年12月23日17:00。", "咨询邮箱：office@example.invalid。")
        self.key = self.doc["document_id"]
        self.service = service(self.doc)

    def test_explicit_questions_find_the_requested_passage(self):
        for query, phrase in [
            ("转专业申请需要什么材料？", "成绩单"),
            ("转专业申请要准备哪些材料？", "成绩单"),
            ("我想转专业，如何申请？", "登录教务系统"),
            ("申请条件是什么？", "在读学生"),
            ("转专业何时截止？", "12月23日"),
            ("如何联系？", "office@example.invalid"),
            ("联系方式是什么？", "office@example.invalid"),
        ]:
            with self.subTest(query=query):
                result = ask(self.service, self.key, query)
                self.assertEqual(result["status"], "evidence_found")
                self.assertIn(phrase, result["evidence"][0]["quote"])
                self.assertEqual(len(result["evidence"]), 1)
                for item in result["evidence"]:
                    self.assertTrue(check_evidence(self.doc, Evidence(**item)))
                    self.assertNotEqual(item["quote"], self.doc["title"])

    def test_suggestions_point_to_their_own_evidence(self):
        self.service.rows[self.key]["attachments"] = ["b" * 16]
        result = analyze(self.service, self.key)
        self.assertEqual(len(result["questions"]), 5)
        self.assertEqual({ask(self.service, self.key, q)["evidence"][0]["paragraph"]
                          for q in result["questions"]}, {6, 7, 8, 9, 10})
        self.assertEqual([e["paragraph"] for e in result["key_excerpts"]], [6, 7, 8, 9, 10])

    def test_generic_overlap_is_not_evidence(self):
        for query in ("奖学金申请需要什么材料？", "如何申请宿舍？", "转专业费用是多少？", "什么？"):
            with self.subTest(query=query):
                result = ask(self.service, self.key, query)
                self.assertEqual(result["status"], "insufficient_evidence")
                self.assertEqual(result["evidence"], [])

    def test_attachment_relationship_alone_cannot_answer_a_body_question(self):
        doc = notice(2, "奖学金", "报名方式：登录资助平台。")
        key = doc["document_id"]
        svc = service(doc)
        svc.rows[key]["attachments"] = ["b" * 16]
        questions = analyze(svc, key)["questions"]
        self.assertEqual(len(questions), 1)
        self.assertIn("登录资助平台", ask(svc, key, questions[0])["evidence"][0]["quote"])
        self.assertEqual(ask(svc, key, "奖学金什么时候截止？")["evidence"], [])

    def test_a_different_subject_in_another_paragraph_does_not_supply_materials(self):
        doc = notice(2, "奖学金申请公告", "申请材料：推荐信。", "助学金申请安排另行通知。")
        svc = service(doc)
        key = doc["document_id"]
        self.assertIn("推荐信", ask(svc, key, "奖学金申请需要哪些材料？")["evidence"][0]["quote"])
        self.assertEqual(ask(svc, key, "助学金申请需要哪些材料？")["evidence"], [])

    def test_title_with_materials_must_still_match_the_list_in_the_body(self):
        doc = notice(2, "奖学金申请与材料提交指南", "在校生均可申请。", "申请材料包括推荐信和作品。",
                     "请将申请材料合并后在资助平台提交。申请截止时间为2026年12月20日。",
                     "提交后可以在申请记录中查看材料状态。")
        key = doc["document_id"]
        svc = service(doc)
        for query in ("奖学金申请需要什么材料？", "需要提交哪些材料？"):
            self.assertIn("推荐信", ask(svc, key, query)["evidence"][0]["quote"])
        self.assertIn("资助平台", ask(svc, key, "如何申请奖学金？")["evidence"][0]["quote"])
        self.assertEqual(ask(svc, key, "奖学金金额是多少？")["evidence"], [])

    def test_shared_title_alias_is_context_for_finding_a_specific_field(self):
        doc = notice(2, "校园班车时刻表", "校车上车点在北门。", "班车时刻表见附件。")
        svc = service(doc)
        key = doc["document_id"]
        self.assertEqual([e["paragraph"] for e in ask(svc, key, "校车时刻表在哪里？")["evidence"]], [2])
        self.assertEqual([e["paragraph"] for e in ask(svc, key, "校车在哪里上车？")["evidence"]], [1])

    def test_two_distinct_deadlines_and_a_more_specific_follow_up(self):
        doc = notice(2, "选课安排", "首轮选课截止时间为2026年12月20日。",
                     "补选阶段选课截止时间为2027年1月5日。")
        svc = service(doc)
        key = doc["document_id"]
        self.assertEqual([e["paragraph"] for e in ask(svc, key, "选课何时截止？")["evidence"]], [1, 2])
        self.assertEqual([e["paragraph"] for e in ask(svc, key, "补选何时截止？")["evidence"]], [2])

    def test_deadline_and_contact_recommendations_keep_the_exact_late_window(self):
        doc = notice(2, "奖学金申请", "说明" * 440 + "请于2026年12月20日前提交。",
                     "条款" * 410 + "咨询邮箱：office@example.invalid。")
        svc = service(doc)
        key = doc["document_id"]
        result = analyze(svc, key)
        self.assertEqual(len(result["questions"]), 2)
        self.assertIn("12月20日", ask(svc, key, "申请截止时间是什么？")["evidence"][0]["quote"])
        for query, value in zip(result["questions"], ("12月20日", "office@example.invalid"), strict=True):
            citation = ask(svc, key, query)["evidence"][0]
            self.assertTrue(check_evidence(doc, Evidence(**citation)))
            self.assertIn(value, citation["quote"])
        self.assertIn("12月20日", summarize_selected(svc, [key])["items"][0]["evidence"][0]["quote"])

    def test_selected_summary_prioritizes_actions_and_keeps_sources_separate(self):
        other = notice(2, "奖学金申请公告", "各位同学：", "现将有关事项通知如下。",
                       "所需材料：推荐信。", "请于2026年12月20日前提交。")
        restricted = notice(3, "校内入口", "申请材料：成绩单。", source="i_ustc")
        docs = [other, restricted, self.doc]
        svc = service(*docs)
        ids = [d["document_id"] for d in docs]
        self.assertEqual(ask(svc, ids[1], "申请材料有哪些？")["evidence"], [])
        self.assertEqual(analyze(svc, ids[1])["questions"], [])
        self.assertEqual(analyze(svc, ids[1])["key_excerpts"], [])
        result = summarize_selected(svc, ids)
        self.assertEqual(result["selected_ids"], ids)
        self.assertEqual([[e["paragraph"] for e in item["evidence"]] for item in result["items"]],
                         [[3, 4], [], [7, 9]])
        for doc, item in zip(docs, result["items"], strict=True):
            self.assertEqual(item["document_id"], doc["document_id"])
            for span in item["evidence"]:
                self.assertTrue(check_evidence(doc, Evidence(**span)))
