"""The offline demo uses the same data routes as the receipt-gated operator API."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from scripts import serve_demo
from test_api import TestClient as ApiClient
from ustc_know.api.app import create_app
from ustc_know.corpus.snapshot import digest


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.app = self.enterContext(serve_demo.demo_app())
        self.client = ApiClient(self.app)
        self.context = {"backend": "sqlite", "snapshot_id": self.app.state.snapshot_id}

    def get(self, route, **params):
        response = self.client.get("/api/v2/" + route, params={**self.context, **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_fixed_context_and_ephemeral_index(self):
        self.assertEqual(self.client.get("/healthz").json(), {
            "status": "ok", "demo": True, "demo_date": "2026-12-18", **self.context,
        })
        with serve_demo.demo_app() as second:
            self.assertEqual(second.state.snapshot_id, self.context["snapshot_id"])
            index = second.state.engine.path
            self.assertTrue(index.is_file())
            self.assertNotEqual(index, self.app.state.engine.path)
        self.assertFalse(index.exists())
        sources = self.get("sources")["items"]
        self.assertEqual(len(sources), 9)
        self.assertEqual(sum(site["document_count"] for site in sources), 27)
        self.assertTrue(all(site["source_name"] and site["department_type"] for site in sources))
        self.assertEqual(self.get("search", year=2024, format="pdf")["total"], 1)
        self.assertEqual(self.get("search", department_type="college")["total"], 2)

    def test_fixture_and_snapshot_are_pinned_separately_from_operator_approval(self):
        with self.assertRaises(ValueError):
            create_app(self.app.state.engine, self.app.state.knowledge, None)
        with tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp) / "campus.json"
            fixture = json.loads(serve_demo.FIXTURE.read_bytes())
            fixture["documents"][0]["title"] = "替换材料"
            changed.write_text(json.dumps(fixture))
            with patch.object(serve_demo, "FIXTURE", changed):
                with self.assertRaisesRegex(ValueError, "fixture fingerprint"):
                    with serve_demo.demo_app():
                        self.fail("unrecognized fixture")
                with patch.object(serve_demo, "FIXTURE_SHA256", digest(changed.read_bytes())):
                    with self.assertRaisesRegex(ValueError, "built-in synthetic snapshot"):
                        with serve_demo.demo_app():
                            self.fail("unrecognized snapshot")

    def test_search_enriches_one_page_only_and_hides_unreadable_text(self):
        engine = self.app.state.engine
        with patch.object(engine, "documents", wraps=engine.documents) as batch:
            page = self.get("search", q="转专业", limit=2, offset=1)
            batch.assert_called_once_with([row["document_id"] for row in page["items"]])
            self.assertEqual(page["next_offset"], 3)
        hit = self.get("search", q="转专业申请通知（修订版）")["items"][0]
        self.assertEqual(hit["source_name"], "教务处")
        self.assertEqual(hit["deadline"], "2026-12-22")
        self.assertEqual(hit["department_type"], "office")
        self.assertEqual(hit["form_id"], "9a0964c2f0b9d0c8")
        self.assertIn("转专业", hit["snippet"])
        self.assertLessEqual(len(hit["snippet"]), 122)
        self.assertFalse(hit["is_form"])
        for query, status, note in [
            ("个人审核结果", "metadata_only", "requires_authentication"),
            ("扫描件", "unreadable_scan", None),
        ]:
            row = self.get("search", q=query)["items"][0]
            self.assertEqual(row["access_note"], note)
            self.assertFalse(row["snippet"] or row["is_form"] or row["deadline"])
            path = "documents/" + row["document_id"]
            doc = self.get(path)
            self.assertEqual((doc["parse_status"], doc["body"]), (status, ""))
            self.assertNotIn("demo_download_url", doc)
            self.assertEqual(self.get(path + "/analysis")["key_excerpts"], [])

    def test_read_analyze_ask_and_summarize_exact_selection(self):
        revisions = self.get("search", q="转专业申请通知")["items"]
        current = next(item for item in revisions if "修订版" in item["title"])
        previous = next(item for item in revisions if "修订版" not in item["title"])
        key = current["document_id"]
        path = f"documents/{key}"
        doc = self.get(path)
        self.assertGreaterEqual(len(doc["body"].splitlines()), 10)
        self.assertNotIn("demo_download_url", doc)
        old = self.get("documents/" + previous["document_id"] + "/analysis")
        self.assertIn(key, old["knowledge"]["newer_versions"])
        analysis = self.get(path + "/analysis")
        self.assertTrue(analysis["questions"])
        answer = self.client.post("/api/v2/" + path + "/questions", params=self.context,
                                  json={"question": "申请截止时间是什么？"}).json()
        self.assertEqual(answer["status"], "evidence_found")
        for quote in answer["evidence"]:
            self.assertEqual(doc["body"][quote["start"]:quote["end"]], quote["quote"])
        ids = [previous["document_id"], key]
        summary = self.client.post("/api/v2/selection/summary", params=self.context,
                                   json={"document_ids": ids}).json()
        self.assertEqual([entry["document_id"] for entry in summary["items"]], ids)

    def test_one_blank_form_csv_is_bound_to_context_and_text(self):
        hit = self.get("search", q="转专业申请表", attachments_only=True)["items"][0]
        self.assertTrue(hit["is_form"])
        doc = self.get("documents/" + hit["document_id"])
        parent = self.get("search", q="转专业申请通知（修订版）")["items"][0]
        related = self.get("documents/" + parent["document_id"] + "/attachments")
        self.assertEqual({item["format"] for item in related["items"]}, {"docx", "xlsx"})
        self.assertIn(hit["document_id"], {item["document_id"] for item in related["items"]})
        response = self.client.get(doc["demo_download_url"])
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("text/csv", response.headers["content-type"])
        rows = csv.reader(io.StringIO(response.content.decode("utf-8-sig")))
        self.assertEqual(["\t".join(row) for row in rows], doc["body"].splitlines())
        other = self.get("search", q="奖学金申请表", attachments_only=True)["items"][0]
        self.assertNotIn("demo_download_url", self.get("documents/" + other["document_id"]))
        self.assertEqual(self.client.get(serve_demo.DOWNLOAD).status_code, 422)
        stale = {**self.context, "snapshot_id": "0" * 64}
        self.assertEqual(self.client.get(serve_demo.DOWNLOAD, params=stale).status_code, 409)
        self.assertEqual(self.client.get("/api/v2/demo/other.csv", params=self.context).status_code, 404)

    def test_question_words_choose_the_field_even_when_the_title_matches(self):
        def paragraphs(key, q):
            r = self.client.post("/api/v2/documents/" + key + "/questions",
                                 params=self.context, json={"question": q})
            self.assertEqual(r.status_code, 200)
            return [e["paragraph"] for e in r.json()["evidence"]]

        transfer = "8db8bda82d7c99b8"
        for q in ("什么时候可以申请？", "何时申请转专业？", "何时提交材料？"):
            self.assertEqual(paragraphs(transfer, q), [2])
        for q in ("谁可以申请？", "哪些人可以申请？"):
            self.assertIn(1, paragraphs(transfer, q))
            self.assertNotIn(7, paragraphs(transfer, q))
        self.assertEqual(paragraphs(transfer, "如何申请？"), [7])
        self.assertEqual(paragraphs(transfer, "面谈是什么时候？"), [])
        self.assertEqual(paragraphs("0ce40f2533c7b187", "寒假期间如何续借图书？"), [3])

    def test_feed_intersection_precedes_sorting_and_pagination(self):
        anchor = {"as_of": "2026-12-18"}
        self.assertEqual(self.get("feed", kind="form", **anchor)["total"], 5)
        office = self.get("feed", kind="form", department_type="office", format="docx",
                          attachments_only=True, year=2026, **anchor)
        self.assertTrue(office["total"])
        self.assertTrue(all(item["format"] == "docx" and item["published_date"].startswith("2026")
                            for item in office["items"]))
        self.assertEqual(self.get("feed", kind="form", year=2021, **anchor)["total"], 0)
        undated = self.get("feed", kind="undated_deadline", **anchor)["items"]
        self.assertEqual([event["date"] for event in undated], [None])
        all_events = self.get("feed", **anchor)["items"]
        self.assertEqual(len(all_events), 8)
        self.assertTrue(all(event["date"] >= anchor["as_of"] for event in all_events))
        hits = self.get("search", q="申请")["items"]
        ids = {row["document_id"] for row in hits}
        expected = [event for event in all_events if event["document_id"] in ids]
        engine = self.app.state.engine
        search = engine.search
        with patch.object(engine, "search", side_effect=lambda q: search(replace(q, limit=2))) as pages:
            actual = self.get("feed", q="申请", offset=1, limit=2, **anchor)
            self.assertGreater(pages.call_count, 1)
        self.assertEqual(actual["items"], expected[1:3])
        self.assertEqual(actual["next_offset"], 3)
        self.assertEqual(actual["total"], len(expected))
        forms = self.get("feed", kind="form", source_id="teaching", q="转专业", **anchor)
        self.assertEqual([item["title"] for item in forms["items"]], ["本科生转专业申请表"])
        self.assertEqual(self.get("feed", q="未匹配的关键词", **anchor)["total"], 0)
        for key in ("format", "department_type"):
            self.assertEqual(self.get("feed", **anchor, **{key: ""})["total"],
                             self.get("search", **{key: ""})["total"])
        for route in ("feed", "search"):
            response = self.client.get("/api/v2/" + route, params={**self.context, **anchor, "q": '"'})
            self.assertEqual(response.status_code, 422)

    def test_static_assets_do_not_override_api_or_loopback_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            (dist / "index.html").write_text("<title>星桥</title>")
            (dist / "assets").mkdir()
            (dist / "assets" / "main.js").write_text("void 0")
            (dist / "api").mkdir()
            (dist / "api" / "wrong.html").write_text("unreachable")
            with patch.object(serve_demo, "DIST", dist), serve_demo.demo_app() as app:
                client = ApiClient(app)
                self.assertIn("星桥", client.get("/").text)
                self.assertEqual(client.get("/assets/main.js").text, "void 0")
                for path in ("/api/wrong.html", "/api/v2/unknown"):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(response.json()["error"]["code"], "not_found")
                remote = ApiClient(app, client=("203.0.113.34", 12345))
                for path in ("/", "/healthz", serve_demo.DOWNLOAD):
                    self.assertEqual(remote.get(path).status_code, 403)

    def test_cli_only_serves_loopback_and_can_export_shared_openapi(self):
        with patch.object(serve_demo.uvicorn, "run") as run, redirect_stdout(io.StringIO()):
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "openapi.json"
                serve_demo.main(["--openapi", str(target)])
                schema = json.loads(target.read_bytes())
                self.assertIn("/api/v2/search", schema["paths"])
                self.assertNotIn(serve_demo.DOWNLOAD, schema["paths"])
                run.assert_not_called()
            for args in (["--host", "0.0.0.0"], ["--port", "0"], ["--snapshot", "extra"]):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    serve_demo.main(args)
            serve_demo.main([])
            self.assertEqual(run.call_args.kwargs, {
                "host": "127.0.0.1", "port": 8000, "access_log": False, "proxy_headers": False,
            })


if __name__ == "__main__":
    unittest.main()
