"""No external calls. Exercise the same HTTP contract with the SDK at the wire edge."""
import asyncio
import importlib.util
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from scripts import serve_demo
from test_api import TestClient as Client
from ustc_know.knowledge import demo_qa
from ustc_know.knowledge.evidence import Evidence, check_evidence

TRANSFER = "8db8bda82d7c99b8"
GRANT = "05b20f95a7939af2"
RESTRICTED = "111a94f09e8a71ad"
SCAN = "98410b730fe20743"
QUESTION = "申请要交哪些材料？"
CONFIRM = {"host": "127.0.0.1:8000", "origin": "http://127.0.0.1:8000", "X-Demo-Question": "confirmed"}


LIST = "请提交本科生转专业申请表、最新成绩单和一页学习计划。"
WORK = "申请材料包括星桥创新奖学金申请表、一页作品说明和一项可核验成果。"


def answer(quotes):
    return json.dumps({"claims": [{"text": "材料清单见引文。", "quotes": quotes}]})


class DemoQA(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QODER_API_KEY": "fake-demo-credential"}))
        self.app = self.enterContext(serve_demo.demo_app(qoder=True))
        self.provider = self.app.state.demo_provider
        self.client = Client(self.app)
        self.context = {"backend": "sqlite", "snapshot_id": self.app.state.snapshot_id}
        self.complete = self.enterContext(patch.object(self.provider, "_complete", new=AsyncMock(return_value=answer([LIST]))))

    def post(self, ids=None, *, question=QUESTION, online=True, headers=CONFIRM, context=None):
        body = {"question": question, "use_model": online}
        path = "/api/v2/documents/" + TRANSFER + "/questions"
        if ids is not None:
            path = "/api/v2/selection/questions"
            body.update(document_ids=ids)
        return self.client.post(path, params=context or self.context, json=body, headers=headers)

    def test_full_document_and_citation_coordinates(self):
        data = self.post().json()
        self.assertEqual((data["mode"], data["model"], data["retrieval"]),
                         ("model", "DeepSeek-Flash", "full_text"))
        original = self.app.state.engine.document(TRANSFER)
        raw = self.complete.await_args.args[0]
        self.assertEqual(set(json.loads(raw)), {"question", "as_of", "title", "full_text"})
        self.assertEqual(json.loads(raw)["full_text"], original["body"])
        for secret in (TRANSFER, original["canonical_url"], "fake-demo-credential"):
            self.assertNotIn(secret, raw)
        self.assertTrue(check_evidence(original, Evidence(**data["evidence"][0])))
        self.assertEqual(data["evidence"][0]["paragraph"], 5)
        self.assertEqual(data["claims"][0]["refs"], [1])

    def test_selected_documents_only_and_remapped_multi_source_references(self):
        self.complete.return_value = answer([WORK, LIST])
        data = self.post([TRANSFER, GRANT], question="转专业和奖学金分别需要哪些申请材料？").json()
        self.assertEqual((data["selected_ids"], data["retrieval"]), ([TRANSFER, GRANT], "bm25"))
        frame = json.loads(self.complete.await_args.args[0])
        self.assertEqual(set(frame), {"question", "as_of", "passages"})
        docs = {x["document_id"]: x for x in self.app.state.engine.documents([TRANSFER, GRANT])}
        self.assertEqual({p["title"] for p in frame["passages"]}, {d["title"] for d in docs.values()})
        self.assertLessEqual(len(frame["passages"]), 12)
        self.assertEqual(data["claims"][0]["refs"], [1, 2])
        self.assertEqual({e["document_id"] for e in data["evidence"]}, set(docs))
        for item, quote in zip(data["evidence"], [WORK, LIST], strict=True):
            self.assertEqual(item["quote"], quote)
            self.assertTrue(any(quote in p["text"] for p in frame["passages"]))
            self.assertTrue(check_evidence(docs[item["document_id"]], Evidence(**item)))

    def test_ineligible_selection_or_unconfirmed_request_is_never_sent(self):
        self.assertEqual(self.post(headers={}).status_code, 403)
        self.assertEqual(self.post(headers={**CONFIRM, "origin": "https://example.invalid"}).status_code, 403)
        self.assertEqual(self.post(headers={**CONFIRM, "host": "fake.invalid"}).status_code, 403)
        self.assertEqual(self.post(context={**self.context, "snapshot_id": "0"*64}).status_code, 409)
        self.assertEqual(self.post([TRANSFER, RESTRICTED]).status_code, 403)
        self.assertEqual(self.post([SCAN]).status_code, 403)
        self.assertEqual(self.post([TRANSFER, TRANSFER]).status_code, 422)
        self.assertEqual(self.post(question="   ").status_code, 422)
        self.assertEqual(self.post([TRANSFER, GRANT], question="zyxwvutsrq").json()["status"], "insufficient_evidence")
        doc = self.app.state.engine.document(TRANSFER)
        with patch.object(self.app.state.engine, "documents", return_value=[dict(doc, title="changed")]):
            self.assertEqual(self.post().status_code, 403)
        self.complete.assert_not_awaited()

    def test_invalid_output_never_survives_as_generated_text(self):
        original = self.post(online=False).json()
        for raw in ("not json", answer([0]), answer([True]), answer([LIST, LIST]), answer([81]),
                    answer(["此句没有出现在授权材料中。"]), answer(["申请表"]),
                    '{"claims":[{"text":"声称依据在第六段","refs":[6]}]}',
                    '{"claims":[],"claims":[]}', '{"claims":[{"text":"x","refs":[]}]}'):
            self.complete.return_value = raw
            data = self.post().json()
            self.assertEqual(data["mode"], "extractive_fallback")
            self.assertEqual(data["claims"], [])
            self.assertEqual(data["evidence"], original["evidence"])
            self.assertEqual(data["status"], original["status"])
        self.complete.return_value = answer([81])
        self.assertEqual(self.post(question="需要提交哪些材料？").json()["evidence"][0]["paragraph"], 5)
        self.complete.return_value = '{"claims":[]}'
        abstention = self.post().json()
        self.assertEqual((abstention["mode"], abstention["status"]), ("model", "insufficient_evidence"))
        self.assertFalse(abstention["evidence"])

    def test_offline_timeouts_budget_and_feedback(self):
        self.assertEqual(self.post(online=False).json()["mode"], "extractive")
        self.complete.assert_not_awaited()
        self.complete.side_effect = TimeoutError("fake-demo-credential")
        self.provider.remaining = 1
        for _ in range(2):
            response = self.post()
            self.assertEqual(response.json()["mode"], "extractive_fallback")
            self.assertNotIn("fake-demo-credential", response.text)
        self.complete.assert_awaited_once()
        with serve_demo.demo_app() as offline:
            self.client = Client(offline)
            self.assertNotIn("model", self.client.get("/healthz").json())
            self.assertEqual(self.post().json()["fallback_reason"], "not_configured")

    def test_repeated_quote_and_prompt_outside_the_retrieved_window(self):
        record = self.app.state.engine.document(TRANSFER)
        record["body"] = LIST + "\n" + LIST + "\n" + WORK
        from ustc_know.corpus.snapshot import digest
        from ustc_know.knowledge.context import retrieve
        record["body_sha256"] = digest(record["body"].encode())
        _, spans = retrieve([record], QUESTION)
        with self.assertRaises(ValueError):
            demo_qa.bind_reply(answer([LIST]), spans, {TRANSFER: record})
        with self.assertRaises(ValueError):
            demo_qa.bind_reply(answer([WORK]), spans[:2], {TRANSFER: record})

    @unittest.skipUnless(importlib.util.find_spec("openai"), "optional SDK not installed")
    def test_sdk_wire_model_quota_and_secret_handling(self):
        records = self.app.state.engine.documents([TRANSFER])
        calls = []
        client_type = httpx.AsyncClient
        for mode in ("ok", "quota", "wrong-model", "unavailable"):
            calls.clear()

            def gateway(request):
                calls.append(request.url.path)
                self.assertEqual(request.url.host, "127.0.0.1")
                self.assertEqual(request.url.port, 18964)
                self.assertNotIn(b"fake-demo-credential", request.content)
                if request.url.path == "/v1/quota":
                    return httpx.Response(200, json={"isQuotaExceeded": mode=="quota", "usageType": "credits"})
                if mode == "unavailable":
                    return httpx.Response(503, json={"error":"unavailable"})
                message = json.loads(request.content)
                self.assertEqual(message["model"], "DeepSeek-Flash")
                self.assertNotIn("tools", message)
                return httpx.Response(200, json={
                    "id":"demo", "object":"chat.completion", "created":10,
                    "model":"other" if mode=="wrong-model" else message["model"],
                    "choices":[{"index":0, "message":{"role":"assistant", "content":answer([LIST])},
                                "finish_reason":"stop"}]})

            def make(**options):
                self.assertFalse(options["trust_env"])
                self.assertFalse(options["follow_redirects"])
                return client_type(transport=httpx.MockTransport(gateway), **options)

            with patch.object(demo_qa, "AsyncClient", side_effect=make):
                provider = demo_qa.DemoReader(self.provider._allowed)
                if mode == "ok":
                    data = asyncio.run(provider.answer(records, QUESTION))
                    self.assertEqual(data["mode"], "model")
                else:
                    with self.assertRaises(Exception):
                        asyncio.run(provider.answer(records, QUESTION))
            self.assertEqual(calls, ["/v1/quota"] + ([] if mode=="quota" else ["/v1/chat/completions"]))
