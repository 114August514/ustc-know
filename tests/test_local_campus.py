"""Private mode must work without a real corpus or any publication grant."""
import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_api import TestClient as ApiClient
from test_snapshot import record
from ustc_know.api import local
from ustc_know.api.app import _application, create_app
from ustc_know.corpus.snapshot import build_snapshot, digest, encoded
from ustc_know.knowledge.index import build_knowledge
from ustc_know.retrieval.sqlite import build_index


def sample(n, source, title, text):
    row = record(n, source)
    url = f"https://{source}.ustc.edu.cn/sample/{n}?sign=fixture"
    row.update(canonical_url=url, doc_id=hashlib.sha1(url.encode()).hexdigest()[:16],
               title=title, content_text=text)
    return row


class LocalCampusTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = root
        rows = [
            sample(1, "teach", "培养计划", "课程申请截止时间为2026年12月20日。"),
            sample(2, "xgyth", "办理入口", "仅登录后可见秘密附件。申请截止时间为2026年12月22日。"),
            sample(3, "science", "申请名单", "甲同学的专属记录。"),
            sample(4, "teach", "办理流程", "凭证编号为PB12345678，咨询地址为sample@example.invalid。"),
        ]
        self.ids = [row["doc_id"] for row in rows]
        path = root / "fixture.jsonl"
        path.write_bytes(b"".join(map(encoded, rows)))
        snapshot = build_snapshot(path, root / "snapshots", "full")
        self.index = build_index(snapshot, root / "indexes")
        knowledge = build_knowledge(snapshot, root / "knowledge")
        self.initial = self.index.read_bytes()
        self.enterContext(patch.multiple(local, SNAPSHOT=snapshot.name, INDEX_HASH=digest(self.initial),
                                         KNOWLEDGE_HASH=digest(knowledge.read_bytes())))
        self.view = self.enterContext(closing(local.PrivateCampus(root, 8765)))
        self.app = _application(self.view.engine, self.view.knowledge, None, private=self.view)
        self.client = ApiClient(self.app)
        self.params = {"backend": "sqlite", "snapshot_id": snapshot.name}
        self.headers = {"host": "127.0.0.1:8765"}

    def get(self, route, **params):
        r = self.client.get("/api/v2/" + route, params={**self.params, **params}, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_search_reader_and_feed_share_the_same_limits(self):
        info = self.client.get("/healthz", headers=self.headers)
        self.assertEqual(info.json()["private_view"], {"readable": 2, "login_required": 1})
        self.assertNotIn("model", info.json())
        self.assertEqual(info.headers["cache-control"], "no-store")
        for text in ("秘密附件", "专属记录", "PB12345678"):
            self.assertEqual(self.get("search", q=text)["total"], 0)
        self.assertEqual(self.get("search", q="办理入口")["total"], 1)
        self.assertEqual(self.get("feed", as_of="2026-12-18")["total"], 1)
        doc = self.get("documents/" + self.ids[1])
        self.assertEqual(doc["body"], "")
        self.assertEqual(doc["canonical_url"], "https://xgyth.ustc.edu.cn/")
        self.assertEqual(doc["access_note"], "requires_authentication")
        self.assertEqual(self.get("documents/" + self.ids[2])["body"], "")
        self.assertNotIn("sample@", self.get("documents/" + self.ids[3])["body"])
        self.assertNotIn("秘密附件", json.dumps(self.get("documents/" + self.ids[1] + "/analysis"), ensure_ascii=False))
        self.assertEqual(self.index.read_bytes(), self.initial)

    def test_no_network_grant_and_no_untrusted_origins(self):
        with self.assertRaises(ValueError):
            create_app(self.view.engine, self.view.knowledge, None)
        for headers in ({"host": "example.invalid"}, {"origin": "https://example.invalid"},
                        {"sec-fetch-site": "cross-site"}):
            r = self.client.get("/healthz", headers={**self.headers, **headers})
            self.assertEqual(r.status_code, 403)
        remote = ApiClient(self.app, client=("192.0.2.1", 5000))
        self.assertEqual(remote.get("/healthz", headers=self.headers).status_code, 403)
        self.assertEqual(self.client.get("/openapi.json", headers=self.headers).status_code, 404)
        headers = {**self.headers, "x-demo-question": "confirmed"}
        for route, extra in [("documents/" + self.ids[0], {}), ("selection", {"document_ids": self.ids[:2]})]:
            r = self.client.post("/api/v2/" + route + "/questions", params=self.params, headers=headers,
                                 json={"question": "何时截止？", "use_model": True, **extra})
            self.assertEqual(r.status_code, 403)

    def test_unrecognized_index_is_not_opened(self):
        with patch.object(local, "INDEX_HASH", "0"*64), self.assertRaises(ValueError):
            local.PrivateCampus(self.data, 8765)
