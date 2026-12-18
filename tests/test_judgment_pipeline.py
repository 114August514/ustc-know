import copy
import json
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from test_snapshot import record
from ustc_know.corpus.snapshot import build_snapshot, digest, encoded, verify_snapshot
from ustc_know.evaluation.ir import input_fingerprints
from ustc_know.evaluation.judgment.events import (
    EventStore, validate_event, validate_event_relations,
)
from ustc_know.evaluation.judgment.permissions import (
    EvaluationPermissionGate, PermissionLedger, evaluation_manifest_sha256,
    query_fingerprint, write_permission_ledger,
)
from ustc_know.evaluation.judgment.schema import validator

NOW = "2026-12-17T00:00:00Z"
QUOTE = "报名条件：本科生。"


class JudgmentPipelineTests(unittest.TestCase):
    def setUp(self):
        # Revalidation must see the same synthetic clock as initial authorization.
        self.clock = self.enterContext(patch("ustc_know.evaluation.judgment.permissions._now",
                                             return_value=datetime.fromisoformat(NOW)))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        rows = [
            dict(record(1), title="本科生报名通知", content_text=QUOTE + "\n申请材料：成绩单。", parse_status="partial"),
            dict(record(2, "i_ustc"), title="受限材料", content_text="受限正文不应进入判断视图。"),
            dict(record(3), title="不可读扫描件", content_text="", parse_status="metadata_only"),
        ]
        raw = self.root / "corpus.jsonl"
        raw.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        self.snapshot = build_snapshot(raw, self.root / "snapshots", "full")
        self.manifest = verify_snapshot(self.snapshot)
        self.records = [json.loads(line) for line in (self.snapshot / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
        self.public = next(row for row in self.records if row["source_type"] != "restricted" and row["parse_status"] in {"complete", "partial"})
        self.restricted = next(row for row in self.records if row["source_type"] == "restricted")
        self.unreadable = next(row for row in self.records if row["parse_status"] == "metadata_only")
        self.query = {
            "qid": "policy-01", "split": "dev", "family": "policy_question",
            "group_id": "policy-family-01", "kind": "retrieval",
            "query": "本科生报名需要什么条件？", "filters": {}, "as_of": "2026-12-17",
        }
        self.query_path = self.root / "queries.jsonl"
        self.query_path.write_text(json.dumps(self.query, ensure_ascii=False) + "\n", encoding="utf-8")
        self.qrels_path = self.root / "qrels.txt"
        self.qrels_path.write_text(f"{self.query['qid']} 0 {self.public['document_id']} 2\n", encoding="utf-8")
        query_text = self.query_path.read_text(encoding="utf-8")
        qrels_text = self.qrels_path.read_text(encoding="utf-8")
        self.metadata = {
            "dataset_id": "synthetic-judgment-v1",
            "snapshot_id": self.manifest["snapshot_id"],
            "corpus_sha256": self.manifest["corpus_sha256"],
            "evaluation_protocol": "diagnostic_v1",
            "judgment_type": "silver",
            **input_fingerprints(query_text, qrels_text),
            "query_count": 1,
            "qrel_count": 1,
        }
        self.metadata_path = self.root / "dataset-metadata.json"
        self.metadata_path.write_text(json.dumps(self.metadata, ensure_ascii=False), encoding="utf-8")
        self.manifest_sha = evaluation_manifest_sha256(self.manifest, self.metadata)
        self.ledger_path = self.root / "private" / "permissions.json"
        self.ledger_path.parent.mkdir(mode=0o700)
        self.base_grants = [
            self.grant("human.1", "human_reviewer", "offline"),
            self.grant("human.2", "human_reviewer", "offline"),
            self.grant("resolver.1", "resolver", "offline"),
            self.grant("model.local", "local_model", "local_model"),
            self.grant("model.other", "local_model", "local_model"),
        ]
        self.write_ledger(self.base_grants)
        self.gate = self.make_gate()

    def grant(self, actor_id, actor_role, location, *, fields=None, document=None):
        return {
            "grant_id": "grant-" + actor_id,
            "dataset_id": self.metadata["dataset_id"],
            "manifest_sha256": self.manifest_sha,
            "source_snapshot_id": self.manifest["snapshot_id"],
            "evaluation_snapshot_id": self.manifest["snapshot_id"],
            "query_id": self.query["qid"],
            "query_sha256": query_fingerprint(self.query),
            "document_id": document or self.public["document_id"],
            "fields": fields or ["body", "title", "source_name", "published_date"],
            "purpose": "relevance_judgment",
            "actor_id": actor_id,
            "actor_role": actor_role,
            "execution_location": location,
            "not_before": "2026-01-01T00:00:00Z",
            "expires_at": "2027-01-01T00:00:00Z",
            "issued_revision": 1,
        }

    def write_ledger(self, grants, *, revision=1, revocations=None):
        current = PermissionLedger.load(self.ledger_path)
        if self.ledger_path.exists() and revision <= current.payload["revision"]:
            revision = current.payload["revision"] + 1
        existing_ids = set(current.grants)
        grants = copy.deepcopy(grants)
        for grant in grants:
            if grant["grant_id"] not in existing_ids:
                grant["issued_revision"] = revision
        payload = {
            "schema_version": "evaluation-permissions-1",
            "ledger_id": "synthetic-ledger",
            "revision": revision,
            "issued_at": "2026-12-17T00:00:00Z",
            "grants": grants,
            "revocations": revocations or [],
        }
        write_permission_ledger(self.ledger_path, payload)
        return payload

    def make_gate(self, records=None, ledger_path=None):
        if records is not None:
            raise AssertionError("tests must use the verified snapshot entry point")
        return EvaluationPermissionGate.from_verified_files(
            snapshot_path=self.snapshot,
            queries_path=self.query_path,
            qrels_path=self.qrels_path,
            metadata_path=self.metadata_path,
            ledger_path=ledger_path or self.ledger_path,
            protocol="diagnostic_v1",
        )

    def authorize(self, actor="human.1", role="human_reviewer", location="offline", document=None, fields=None, now=NOW):
        return self.gate.authorize_pair(
            query_id=self.query["qid"], document_id=document or self.public["document_id"],
            actor_id=actor, actor_role=role, execution_location=location,
            fields=fields or ("body", "title", "source_name", "published_date"), now=now,
        )

    def make_attempt(self, authorized, *, event_id, actor_id, judge_kind="human", grade=3):
        view = authorized.view
        body = view["document"]["fields"]["body"]
        start = body.index(QUOTE)
        is_model = judge_kind == "model"
        return {
            "schema_version": "judgment-1", "event_id": event_id,
            "record_type": "attempt", "dataset_id": self.metadata["dataset_id"],
            "manifest_sha256": self.manifest_sha,
            "source_snapshot_id": self.manifest["snapshot_id"],
            "evaluation_snapshot_id": self.manifest["snapshot_id"],
            "query_id": self.query["qid"], "query_sha256": query_fingerprint(self.query),
            "document_id": self.public["document_id"],
            "input_view_sha256": authorized.input_view_sha256,
            "permission_sha256": authorized.decision.permission_sha256,
            "rubric_version": "rubric-1", "judgment_timestamp": authorized.decision.checked_at,
            "judgment_status": "judged", "relevance_grade": grade, "tier": None,
            "judge_id": actor_id, "judge_kind": judge_kind,
            "judge_model": "local.synthetic" if is_model else None,
            "prompt_sha256": "a" * 64 if is_model else None,
            "confidence": 0.8 if is_model else None,
            "rationale": "合成测试中的明确对象与条件证据。",
            "reason_code": "supported", "evidence_quotes": [QUOTE],
            "evidence_offsets": [{
                "field": "body", "field_sha256": view["document"]["field_sha256"]["body"],
                "paragraph": 1, "start": start, "end": start + len(QUOTE), "role": "audience",
            }],
            "evidence_validation": {
                "validator_id": "synthetic-validator.v1", "literal": "pass",
                "context": "pass", "scope": "pass", "support": "supported",
                "support_method": "human" if not is_model else "rules",
            },
            "parent_event_ids": [], "supersedes": None,
        }

    def make_decision(self, authorized, *, event_id, tier, parents, grade=3, supersedes=None):
        view = authorized.view
        body = view["document"]["fields"]["body"]
        start = body.index(QUOTE)
        return {
            "schema_version": "judgment-1", "event_id": event_id,
            "record_type": "decision", "dataset_id": self.metadata["dataset_id"],
            "manifest_sha256": self.manifest_sha,
            "source_snapshot_id": self.manifest["snapshot_id"],
            "evaluation_snapshot_id": self.manifest["snapshot_id"],
            "query_id": self.query["qid"], "query_sha256": query_fingerprint(self.query),
            "document_id": self.public["document_id"],
            "input_view_sha256": authorized.input_view_sha256,
            "permission_sha256": authorized.decision.permission_sha256,
            "rubric_version": "rubric-1", "judgment_timestamp": authorized.decision.checked_at,
            "judgment_status": "judged", "relevance_grade": grade, "tier": tier,
            "judge_id": "resolver.1", "judge_kind": "resolver",
            "judge_model": None, "prompt_sha256": None, "confidence": None,
            "rationale": "由已验证的合成父事件形成裁决。", "reason_code": "supported",
            "evidence_quotes": [QUOTE],
            "evidence_offsets": [{
                "field": "body", "field_sha256": view["document"]["field_sha256"]["body"],
                "paragraph": 1, "start": start, "end": start + len(QUOTE), "role": "audience",
            }],
            "evidence_validation": {
                "validator_id": "synthetic-validator.v1", "literal": "pass",
                "context": "pass", "scope": "pass", "support": "supported",
                "support_method": "human" if tier in {"gold", "human_calibrated"} else "rules",
            },
            "parent_event_ids": parents, "supersedes": supersedes,
        }

    def test_all_design_synthetic_events_pass_schema_and_relational_rules(self):
        fixture = Path(__file__).parent / "fixtures" / "judgment" / "synthetic.events.jsonl"
        events = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(events), 12)
        self.assertEqual(len(list(validator().iter_errors(events[0]))), 0)
        prior = []
        registry = {"reviewer.1": "person-1", "reviewer.2": "person-2"}
        for event in events:
            validate_event(event)
            validate_event_relations(event, prior, identity_registry=registry)
            prior.append(event)

    def test_missing_grant_is_default_deny_and_emits_minimal_gate_event(self):
        empty_ledger_path = self.root / "private-empty" / "permissions.json"
        empty_ledger_path.parent.mkdir(mode=0o700)
        self.gate = self.make_gate(ledger_path=empty_ledger_path)
        decision = self.authorize()
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "no_grant")
        self.assertIsNotNone(decision.event)
        validate_event(decision.event)
        self.assertIsNone(decision.event["input_view_sha256"])
        self.assertEqual(decision.event["evidence_quotes"], [])
        with self.assertRaises(PermissionError):
            self.gate.build_view(decision)
        store = EventStore(self.root / "events")
        tampered_gate = copy.deepcopy(decision.event)
        tampered_gate["reason_code"] = "denied"
        with self.assertRaises(PermissionError):
            store.append(tampered_gate, gate_decision=decision)
        self.assertTrue(store.append(decision.event, gate_decision=decision))
        self.assertEqual(len(store.read_events()), 1)
        self.assertEqual(list((self.root / "events" / "views").glob("*.json")), [])

    def test_restricted_source_is_denied_even_with_a_matching_grant(self):
        self.write_ledger(self.base_grants + [self.grant(
            "restricted.reviewer", "human_reviewer", "offline", document=self.restricted["document_id"]
        )])
        decision = self.authorize(document=self.restricted["document_id"])
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "denied")
        self.assertIn("restricted", decision.reason)
        self.assertIsNone(decision.event["input_view_sha256"])

    def test_exact_pair_actor_field_and_execution_scope_are_enforced(self):
        self.assertFalse(self.authorize(actor="unlisted.reviewer").allowed)
        self.assertFalse(self.authorize(location="remote_model").allowed)
        # A request for an ungranted field is denied; no partial field projection is made.
        decision = self.authorize(fields=("body", "title", "source_id"))
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "no_grant")

    def test_unreadable_document_never_becomes_an_attempt_or_gate_event(self):
        self.write_ledger(self.base_grants + [self.grant(
            "human.unreadable", "human_reviewer", "offline", document=self.unreadable["document_id"]
        )])
        decision = self.authorize(actor="human.unreadable", document=self.unreadable["document_id"])
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, None)
        self.assertIsNone(decision.event)

    def test_revocation_is_reloaded_and_stops_a_previously_authorized_view(self):
        decision = self.authorize()
        authorized = self.gate.build_view(decision)
        old_permission_sha = decision.permission_sha256
        self.write_ledger(self.base_grants, revision=2, revocations=[{
            "grant_id": "grant-human.1", "sequence": 2,
            "revoked_at": "2026-12-16T00:00:00Z", "reason_code": "revoked",
        }])
        old_ledger = PermissionLedger.load_snapshot(self.ledger_path, old_permission_sha)
        self.assertIn("grant-human.1", old_ledger.grants)
        self.assertIsNone(old_ledger.revoked_at("grant-human.1"))
        with self.assertRaisesRegex(PermissionError, "changed or expired"):
            authorized.revalidate()
        denied = self.authorize()
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.reason_code, "revoked")

    def test_permission_ledger_updates_are_monotonic_and_append_only(self):
        current = PermissionLedger.load(self.ledger_path)
        rollback = copy.deepcopy(current.payload)
        rollback["revision"] = 1
        rollback["issued_at"] = "2026-12-18T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "revision must increase"):
            write_permission_ledger(self.ledger_path, rollback)
        deletion = copy.deepcopy(current.payload)
        deletion["revision"] = 2
        deletion["grants"] = []
        deletion["issued_at"] = "2026-12-18T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "append-only"):
            write_permission_ledger(self.ledger_path, deletion)
        rewrite = copy.deepcopy(current.payload)
        rewrite["revision"] = 2
        rewrite["issued_at"] = "2026-12-18T00:00:00Z"
        rewrite["grants"][0]["fields"] = ["body"]
        with self.assertRaisesRegex(ValueError, "append-only"):
            write_permission_ledger(self.ledger_path, rewrite)

    def test_permission_ledger_without_matching_archived_revision_fails_closed(self):
        payload = copy.deepcopy(PermissionLedger.load(self.ledger_path).payload)
        payload["revision"] = 2
        payload["issued_at"] = "2026-12-18T00:00:00Z"
        self.ledger_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.ledger_path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "permission ledger snapshot is missing"):
            self.authorize()

    def test_expired_grant_and_world_readable_ledger_fail_closed(self):
        grants = [self.grant("human.1", "human_reviewer", "offline")]
        grants[0]["expires_at"] = "2026-12-16T00:00:00Z"
        expired_path = self.root / "private-expired" / "permissions.json"
        expired_path.parent.mkdir(mode=0o700)
        write_permission_ledger(expired_path, {
            "schema_version": "evaluation-permissions-1", "ledger_id": "expired-ledger",
            "revision": 1, "issued_at": "2026-12-17T00:00:00Z",
            "grants": grants, "revocations": [],
        })
        expired_gate = self.make_gate(ledger_path=expired_path)
        expired_decision = expired_gate.authorize_pair(
            query_id=self.query["qid"], document_id=self.public["document_id"],
            actor_id="human.1", actor_role="human_reviewer", now=NOW)
        self.assertEqual(expired_decision.reason_code, "denied")
        expired_path.chmod(0o644)
        with self.assertRaises(PermissionError):
            PermissionLedger.load(expired_path)

    def test_authorized_view_is_minimal_and_hides_split_rank_and_internal_ids(self):
        decision = self.authorize(fields=("body", "title", "source_name"))
        authorized = self.gate.build_view(decision)
        view = authorized.view
        self.assertEqual(set(view["document"]["fields"]), {"body", "title", "source_name"})
        self.assertEqual(view["document"]["body_completeness"], "partial")
        self.assertEqual(set(view["query"]), {"text", "filters", "as_of"})
        serialized = json.dumps(view, ensure_ascii=False)
        for forbidden in ("document_id", "policy-01", "dev", "held_out", "group_id", "rank", "score"):
            self.assertNotIn(forbidden, serialized)

    def test_event_store_appends_idempotently_and_verifies_exact_evidence(self):
        decision = self.authorize()
        authorized = self.gate.build_view(decision)
        event = self.make_attempt(authorized, event_id="human-attempt-1", actor_id="human.1")
        store = EventStore(self.root / "events")
        self.assertTrue(store.append(event, authorized_view=authorized))
        self.assertFalse(store.append(event, authorized_view=authorized))
        events = store.read_events()
        self.assertEqual([item["event_id"] for item in events], ["human-attempt-1"])
        self.assertEqual(stat.S_IMODE((self.root / "events").stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.root / "events" / "events.jsonl").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(next((self.root / "events" / "views").glob("*.json")).stat().st_mode), 0o600)
        forged = copy.deepcopy(event)
        forged["event_id"] = "forged-attempt"
        forged["evidence_quotes"] = ["伪造的引用。"]
        with self.assertRaisesRegex(ValueError, "exact Unicode span"):
            store.append(forged, authorized_view=authorized)
        with self.assertRaises(PermissionError):
            store.append(event)
        changed_same_id = copy.deepcopy(event)
        changed_same_id["rationale"] = "changed but reuses the same event ID"
        with self.assertRaisesRegex(ValueError, "different content"):
            store.append(changed_same_id, authorized_view=authorized)
        view_path = next((self.root / "events" / "views").glob("*.json"))
        view_path.write_text(view_path.read_text(encoding="utf-8").replace(QUOTE, "伪造的内容。"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            store.read_events()

    def test_concurrent_duplicate_appends_are_serialized_and_orphans_can_be_pruned(self):
        authorized = self.gate.build_view(self.authorize())
        event = self.make_attempt(authorized, event_id="concurrent-attempt", actor_id="human.1")
        store = EventStore(self.root / "events")
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: store.append(event, authorized_view=authorized), range(6)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(len(store.read_events()), 1)
        orphan = self.root / "events" / "views" / ("f" * 64 + ".json")
        orphan.write_text("{}\n", encoding="utf-8")
        orphan.chmod(0o600)
        self.assertEqual(store.prune_orphan_views(), 1)
        self.assertFalse(orphan.exists())

    def test_revocation_between_view_creation_and_append_blocks_the_event(self):
        decision = self.authorize()
        authorized = self.gate.build_view(decision)
        event = self.make_attempt(authorized, event_id="revoked-before-append", actor_id="human.1")
        self.write_ledger(self.base_grants, revision=2, revocations=[{
            "grant_id": "grant-human.1", "sequence": 2,
            "revoked_at": "2026-12-16T00:00:00Z", "reason_code": "revoked",
        }])
        store = EventStore(self.root / "events")
        with self.assertRaisesRegex(PermissionError, "changed or expired"):
            store.append(event, authorized_view=authorized)
        self.assertEqual(store.read_events(), [])
        self.assertEqual(list((self.root / "events" / "views").glob("*.json")), [])

    def test_gold_requires_two_registered_independent_human_reviewers(self):
        store = EventStore(self.root / "events", identity_registry={
            "human.1": "person-1", "human.2": "person-2",
        })
        auth1 = self.gate.build_view(self.authorize(actor="human.1"))
        auth2 = self.gate.build_view(self.authorize(actor="human.2"))
        self.assertEqual(auth1.input_view_sha256, auth2.input_view_sha256)
        first = self.make_attempt(auth1, event_id="human-1", actor_id="human.1", grade=3)
        second = self.make_attempt(auth2, event_id="human-2", actor_id="human.2", grade=3)
        store.append(first, authorized_view=auth1)
        store.append(second, authorized_view=auth2)
        resolver = self.gate.build_view(self.authorize(actor="resolver.1", role="resolver"))
        gold = self.make_decision(resolver, event_id="gold-decision", tier="gold", parents=["human-1", "human-2"])
        self.assertTrue(store.append(gold, authorized_view=resolver))
        self.assertEqual([e["tier"] for e in store.read_events() if e["record_type"] == "decision"], ["gold"])

    def test_gold_rejects_aliases_for_the_same_person_and_ai_only_parents(self):
        auth1 = self.gate.build_view(self.authorize(actor="human.1"))
        auth2 = self.gate.build_view(self.authorize(actor="human.2"))
        first = self.make_attempt(auth1, event_id="human-1", actor_id="human.1")
        second = self.make_attempt(auth2, event_id="human-2", actor_id="human.2")
        store = EventStore(self.root / "events", identity_registry={
            "human.1": "same-person", "human.2": "same-person",
        })
        store.append(first, authorized_view=auth1)
        store.append(second, authorized_view=auth2)
        resolver = self.gate.build_view(self.authorize(actor="resolver.1", role="resolver"))
        gold = self.make_decision(resolver, event_id="bad-gold", tier="gold", parents=["human-1", "human-2"])
        with self.assertRaisesRegex(ValueError, "same underlying person"):
            store.append(gold, authorized_view=resolver)

    def test_event_kind_must_match_the_granted_actor_role(self):
        model_auth = self.gate.build_view(self.authorize(actor="model.local", role="local_model", location="local_model"))
        forged_human = self.make_attempt(model_auth, event_id="wrong-role-kind", actor_id="model.local", judge_kind="human")
        store = EventStore(self.root / "events")
        with self.assertRaisesRegex(PermissionError, "human reviewer role"):
            store.append(forged_human, authorized_view=model_auth)

    def test_ai_judged_requires_model_attempt_and_never_promotes_model_to_gold(self):
        model_auth = self.gate.build_view(self.authorize(actor="model.local", role="local_model", location="local_model"))
        model_attempt = self.make_attempt(model_auth, event_id="model-attempt", actor_id="model.local", judge_kind="model")
        store = EventStore(self.root / "events")
        store.append(model_attempt, authorized_view=model_auth)
        resolver = self.gate.build_view(self.authorize(actor="resolver.1", role="resolver"))
        ai_decision = self.make_decision(resolver, event_id="ai-decision", tier="ai_judged", parents=["model-attempt"])
        self.assertTrue(store.append(ai_decision, authorized_view=resolver))
        other_auth = self.gate.build_view(self.authorize(actor="model.other", role="local_model", location="local_model"))
        other_attempt = self.make_attempt(other_auth, event_id="model-attempt-2", actor_id="model.other", judge_kind="model")
        store.append(other_attempt, authorized_view=other_auth)
        gold = self.make_decision(resolver, event_id="invalid-gold", tier="gold", parents=["model-attempt", "model-attempt-2"])
        with self.assertRaisesRegex(ValueError, "two independent human"):
            store.append(gold, authorized_view=resolver)

    def test_parent_identity_and_append_only_supersession_rules(self):
        auth = self.gate.build_view(self.authorize(actor="human.1"))
        attempt = self.make_attempt(auth, event_id="human-1", actor_id="human.1")
        store = EventStore(self.root / "events", identity_registry={"human.1": "person-1"})
        store.append(attempt, authorized_view=auth)
        resolver = self.gate.build_view(self.authorize(actor="resolver.1", role="resolver"))
        calibrated = self.make_decision(resolver, event_id="decision-1", tier="human_calibrated", parents=["human-1"])
        store.append(calibrated, authorized_view=resolver)
        revised = self.make_decision(resolver, event_id="decision-2", tier="human_calibrated", parents=["human-1"], supersedes="decision-1")
        store.append(revised, authorized_view=resolver)
        duplicate_supersede = self.make_decision(resolver, event_id="decision-3", tier="human_calibrated", parents=["human-1"], supersedes="decision-1")
        with self.assertRaisesRegex(ValueError, "already been superseded"):
            store.append(duplicate_supersede, authorized_view=resolver)


if __name__ == "__main__":
    unittest.main()
