"""Synthetic-only integration from authorized proposals to a verified rescore."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
import json
import os
import stat
import unittest
from unittest.mock import patch

import test_ir_evaluation as ir_fixture
from test_judge_adapter import FakeLocalAdapter
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.ir import evaluate_dataset
from ustc_know.evaluation.judgment.adapter import AdapterIdentity, JudgeBudgetExceeded, run_judge
from ustc_know.evaluation.judgment.permissions import (
    EvaluationPermissionGate, GateRequest, evaluation_manifest_sha256,
    query_fingerprint, write_permission_ledger,
)
from ustc_know.evaluation.judgment import provenance
from ustc_know.evaluation.judgment.provenance import PilotBatch, PilotRun, PilotStore
from ustc_know.evaluation.judgment.semantic import verify_semantic
from ustc_know.evaluation.judgment.verification import verify_evidence
from ustc_know.evaluation.saved import score_pilot_run, score_saved_run
from ustc_know.retrieval.analyzer import ANALYZER_VERSION, QUERY_PLAN_VERSION

NOW = "2026-12-17T00:00:00Z"
EXPIRY = "2027-01-01T00:00:00Z"
REVISION = "7" * 40


@dataclass
class Attempt:
    run: PilotRun
    view: object
    proposal: object
    diagnostics: object
    receipt: dict

    def append(self, store, **kwargs):
        return store.append(self.view, self.proposal, self.diagnostics, receipt=self.receipt, **kwargs)


class PilotTrustTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("ustc_know.evaluation.judgment.permissions._now",
                                             return_value=datetime.fromisoformat(NOW)))
        self.f = ir_fixture.IREvaluationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root = self.f.root
        self.dataset, queries, qrels, metadata = self.f._diagnostic_dataset()
        self.manifest_sha = evaluation_manifest_sha256(self.f.manifest, self.dataset.metadata)
        self.ledger_path = self.root / "private" / "permissions.json"
        self.ledger_path.parent.mkdir(mode=0o700)
        self.ledger = {
            "schema_version": "evaluation-permissions-1", "ledger_id": "pilot",
            "revision": 1, "issued_at": NOW, "grants": [], "revocations": [],
        }
        for query in self.dataset.queries[:3]:
            for docid in self.f.ids[:2]:
                for model in ("model.local", "model.other"):
                    self.ledger["grants"].append({
                        "grant_id": f"{query['qid']}.{docid}.{model}", "issued_revision": 1,
                        "dataset_id": self.dataset.metadata["dataset_id"],
                        "manifest_sha256": self.manifest_sha,
                        "source_snapshot_id": self.f.snapshot.name,
                        "evaluation_snapshot_id": self.f.snapshot.name,
                        "query_id": query["qid"], "query_sha256": query_fingerprint(query),
                        "document_id": docid, "actor_id": model, "actor_role": "local_model",
                        "fields": ["body", "title", "published_date"], "execution_location": "local_model",
                        "purpose": "relevance_judgment", "not_before": NOW, "expires_at": EXPIRY,
                    })
        self.permission_sha = write_permission_ledger(self.ledger_path, self.ledger)
        self.gate = EvaluationPermissionGate.from_verified_files(
            snapshot_path=self.f.snapshot, queries_path=queries, qrels_path=qrels,
            metadata_path=metadata, ledger_path=self.ledger_path)
        self.run = self.root / "pilot.run"
        self.run_manifest = self.root / "pilot.run.manifest.json"
        self.export_dir = self.root / "export"
        self.report = self.root / "pilot-report.json"

    def attempt(self, run_id="a", grade=3, *, q=0, doc=0, review_of=None, error=None,
                invalid=False, abstention="insufficient", fields=("body", "title", "published_date"), cited="body"):
        actor = "model.other" if review_of else "model.local"
        view = self.gate.build_view(self.gate.authorize_pair(
            query_id=self.dataset.queries[q]["qid"], document_id=self.f.ids[doc],
            actor_id=actor, actor_role="local_model", execution_location="local_model",
            fields=fields))
        body = view.view["document"]["fields"][cited]
        payload = {
            "schema_version": "judge-proposal-1",
            "status": "unjudged" if grade is None else "judged",
            "grade": grade, "confidence": None if grade is None else 0.75,
            "reason_code": abstention if grade is None else "supported",
            "rationale": None if grade is None else "Synthetic private rationale",
            "evidence": [] if grade is None else [{
                "field": cited, "start": 0, "end": len(body), "role": "topic",
                "quote": "fabricated" if invalid else body,
            }],
        }
        adapter = FakeLocalAdapter(payload, error=error)
        adapter.identity = AdapterIdentity(actor, digest(actor.encode()))
        return self.bound(view, run_judge(adapter, view), run_id, review_of)

    @staticmethod
    def bound(view, proposal, run_id, review_of=None):
        actor = proposal.model_id
        diagnostics = verify_evidence(view, proposal)
        # Emulate a trusted host pin. This digest does not authenticate a model.
        identity = dict(run_id=run_id, model_id=actor, model_sha256=digest(("artifact:" + actor).encode()),
                        prompt_sha256=proposal.prompt_sha256,
                        runner_sha256="4" * 64, config_sha256="5" * 64)
        receipt = dict(identity, grant_id=view.decision.grant_id,
                       authorized_at=view.decision.checked_at, started_at=view.decision.checked_at,
                       finished_at=view.decision.checked_at,
                       input_view_sha256=view.input_view_sha256, permission_sha256=view.decision.permission_sha256,
                       proposal_sha256=diagnostics.proposal_sha256)
        run = PilotRun(**identity, receipt_sha256=digest(encoded(receipt)), review_of=review_of)
        return Attempt(run, view, proposal, diagnostics, receipt)

    def store(self, *attempts, denied=(), name="trace"):
        batch = PilotBatch("pilot", self.manifest_sha, self.permission_sha,
                           tuple(item.run for item in attempts), denied)
        return PilotStore(self.root / name, gate=self.gate, batch=batch)

    def ranking(self):
        with patch("ustc_know.evaluation.ir._git_identity", return_value=(REVISION, False)):
            live = evaluate_dataset(self.f.engine, self.dataset, backend="sqlite", run_path=self.run,
                                    report_path=self.root / "original.json", tag="pilot")
        return dict(run_path=self.run, run_manifest_path=self.run_manifest,
                    expected_run_manifest_sha256=live["run_manifest"]["sha256"],
                    expected_code_revision=REVISION, expected_query_plan_version=QUERY_PLAN_VERSION,
                    expected_analyzer_version=ANALYZER_VERSION, report_path=self.report)

    def published(self, attempt):
        store = self.store(attempt)
        head = attempt.append(store)
        export_sha = store.export(self.export_dir, expected_chain_sha256=head)
        return dict(self.ranking(), store=store, export_dir=self.export_dir,
                    expected_export_sha256=export_sha)

    def test_frozen_ranking_can_be_rescored_only_via_the_new_verified_export(self):
        attempt = self.attempt()
        kwargs = self.published(attempt)
        store = kwargs["store"]
        (event,) = store.replay()
        self.assertEqual(event["verification"]["diagnostics"]["support"], "unknown")
        self.assertEqual(event["decision"]["tier"], "ai_single_judge")
        self.assertNotIn(attempt.proposal.rationale, store.events_path.read_text())
        self.assertNotIn(attempt.proposal.evidence_quotes[0], store.events_path.read_text())
        for path in (store.events_path, *store.proposals.iterdir(), *self.export_dir.iterdir()):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.export_dir.stat().st_mode), 0o700)
        original = self.run_manifest.read_bytes(), self.run.read_bytes()
        with patch.object(self.f.engine, "search", side_effect=AssertionError("unexpected retrieval")):
            result = score_pilot_run(self.dataset, **kwargs)
            self.assertEqual(score_pilot_run(self.dataset, **kwargs), result)
            legacy = score_saved_run(self.dataset, run_path=self.run, run_manifest_path=self.run_manifest,
                                     report_path=self.root / "legacy.json")
        self.assertEqual(original, (self.run_manifest.read_bytes(), self.run.read_bytes()))
        self.assertEqual(result["verified_judgment_type"], "ai_single_judge")
        self.assertEqual(result["judgment_type"], "ai_single_judge")
        self.assertEqual(result["diagnostic_audit"]["unjudged_queries"],
                         ["dev-unjudged", "held-positive"])
        self.assertEqual(result["qrel_count"], 1)
        self.assertEqual(result["metrics"]["dev"]["R(rel=2)@50"], 1)
        self.assertTrue(legacy["metrics"]["dev"]["metrics_unavailable"])
        self.assertEqual(result["no_answer_totals"], legacy["no_answer_totals"])
        self.assertNotEqual(result["qrels_sha256"], legacy["qrels_sha256"])
        receipt = result["rescore_receipt"]
        self.assertEqual(receipt["original_qrels_sha256"], legacy["qrels_sha256"])
        self.assertEqual(receipt["metrics_sha256"], digest(encoded(result["metrics"])))
        self.assertEqual(receipt["export"]["batch_sha256"], store.batch.sha256)
        self.assertEqual(receipt["export"]["chain_sha256"], digest(encoded(event)))
        self.assertEqual(self.report.read_bytes(), encoded(result))
        self.dataset.metadata["qrels_sha256"] = result["qrels_sha256"]
        with self.assertRaisesRegex(ValueError, "qrels_sha256"):
            score_saved_run(self.dataset, run_path=self.run, run_manifest_path=self.run_manifest,
                            report_path=self.root / "substitution.json")

    def test_zero_abstention_invalid_timeout_budget_dispute_and_restriction_remain_distinct(self):
        attempts = (
            self.attempt("zero", 0), self.attempt("abstain", None, q=1),
            self.attempt("invalid", invalid=True, q=2),
            self.attempt("timeout", doc=1, error=TimeoutError()),
            self.attempt("budget", q=1, doc=1, error=JudgeBudgetExceeded()),
            self.attempt("primary", q=2, doc=1),
            self.attempt("review", 2, q=2, doc=1, review_of="primary"),
        )
        denied = GateRequest("dev-zero", self.f.ids[2], "model.local",
                             "local_model", "local_model", ("body",))
        store = self.store(*attempts, denied=(denied,))
        for item in attempts:
            head = item.append(store)
        store.export(self.export_dir, expected_chain_sha256=head)
        self.assertEqual((self.export_dir / "qrels.txt").read_text(), f"dev-zero 0 {self.f.ids[0]} 0\n")
        rows = [json.loads(line) for line in (self.export_dir / "pairs.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 7)
        self.assertEqual({r["reason_code"] for r in rows},
                         {"single_judge", "insufficient", "invalid_output", "timeout",
                          "budget", "review_conflict", "no_grant"})
        self.assertTrue(all(r["grade"] is None and r["tier"] is None
                            for r in rows if r["status"] != "judged"))
        self.assertEqual(json.loads((self.export_dir / "manifest.json").read_bytes())["pair_counts"],
                         {"judged": 1, "unjudged": 4, "disputed": 1, "restricted": 1})

    def test_two_executions_can_never_promote_or_cherry_pick_a_grade(self):
        first, other = self.attempt(), self.attempt("b", review_of="a")
        store = self.store(first, other)
        partial = first.append(store)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            store.export(self.export_dir, expected_chain_sha256=partial)
        head = other.append(store)
        events = store.replay(expected_chain_sha256=head)
        self.assertEqual(events[1]["verification"]["review_parent_sha256"], partial)
        self.assertEqual(events[1]["decision"]["tier"], "ai_single_judge")
        with self.assertRaisesRegex(ValueError, "pinned"):
            store.export(self.export_dir, expected_chain_sha256=partial)
        for field in ("model_id", "model_sha256"):
            alias = replace(other.run, **{field: getattr(first.run, field)})
            with self.assertRaisesRegex(ValueError, "distinct actor"):
                self.store(first, replace(other, run=alias))
        different = self.attempt("c", doc=1, review_of="a")
        wrong_pair = self.store(first, different, name="different")
        first.append(wrong_pair)
        with self.assertRaisesRegex(ValueError, "same authorized pair"):
            different.append(wrong_pair)
        duplicate = self.attempt("duplicate", 2)
        extra = self.store(first, duplicate, name="extra")
        first.append(extra)
        with self.assertRaisesRegex(ValueError, "duplicate primary"):
            duplicate.append(extra)

    def test_title_only_review_cannot_ratify_body_evidence(self):
        for first_field, second_field in (("title", "body"), ("body", "title")):
            with self.subTest(first=first_field, second=second_field):
                fields = ("body", "title", "published_date")
                first = self.attempt(fields=fields, cited=first_field)
                other = self.attempt("b", review_of="a", fields=fields, cited=second_field)
                store = self.store(first, other, name="trace-" + first_field)
                first.append(store)
                head = other.append(store)
                output = self.root / ("out-" + first_field)
                store.export(output, expected_chain_sha256=head)
                self.assertEqual((output / "qrels.txt").read_bytes(), b"")
                pair = json.loads((output / "pairs.jsonl").read_bytes())
                self.assertEqual((pair["status"], pair["grade"]), ("unjudged", None))

    def test_missing_publication_date_blocks_an_as_of_query(self):
        for review in (False, True):
            first = self.attempt(fields=("body",))
            attempts = [first]
            if review:
                attempts.append(self.attempt("b", review_of="a", fields=("body",)))
            store = self.store(*attempts, name=f"missing-date-{review}")
            for item in attempts:
                head = item.append(store)
            event = store.replay(expected_chain_sha256=head)[-1]
            self.assertIn("publication_scope_unknown", event["verification"]["semantic"]["findings"])
            self.assertEqual(event["decision"]["status"], "unjudged")
            store.export(store.root / "export", expected_chain_sha256=head)
            self.assertEqual((store.root / "export" / "qrels.txt").read_bytes(), b"")

    def test_no_heading_in_a_reduced_view_cannot_silently_omit_a_withdrawal(self):
        for review in (False, True):
            fields = ("body", "published_date")
            attempts = [self.attempt(fields=fields)]
            if review:
                attempts.append(self.attempt("b", review_of="a", fields=fields))
            store = self.store(*attempts, name=f"no-heading-{review}")
            for item in attempts:
                head = item.append(store)
            event = store.replay(expected_chain_sha256=head)[-1]
            self.assertIn("title_qualification", event["verification"]["semantic"]["findings"])
            self.assertEqual(event["decision"]["status"], "unjudged")
            store.export(store.root / "export", expected_chain_sha256=head)
            self.assertEqual((store.root / "export" / "qrels.txt").read_bytes(), b"")

    def test_withdrawn_heading_blocks_both_single_and_reviewed_exports(self):
        from test_pilot_semantic import AuthorizedReviewTests, DENY, PERMIT
        scenarios = (
            ("本通知已撤销，请勿执行", "能否申请？", "本项目不得申请。", DENY, 3),
            ("青松情况说明", "有青松社的退款方式吗？", "本通知自2026年1月1日起生效。青松地图介绍各地风俗。",
             "项目不同，适用范围不符。", 0),
            ("东校区公告", "城东校区商学院，兼有学员和领队身份能入场吗？",
             "商学院限于城东校区。兼有学员和领队身份者可以入场。", PERMIT, 3),
            ("申请材料补交期限", "申请材料截止日期是哪天？", "申请材料须于2026年5月3日前提交。",
             "申请材料截止日期为2026年5月3日。", 3),
            ("已停用的青松办法", "青松项目的申请方式是什么？", "已停用的青松办法规定可以在线申请。",
             "可以在线申请。", 3),
        )
        for index, (title, query, body, claim, grade) in enumerate(scenarios):
            fixture = AuthorizedReviewTests()
            fixture.source_title, fixture.source_query, fixture.source_body = title, query, body
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            first = self.bound(fixture.primary, fixture.run_proposal(fixture.primary, claim, grade), "initial")
            other = self.bound(fixture.reviewer, fixture.run_proposal(fixture.reviewer, claim, grade),
                               "second", "initial")
            for length, strict in ((1, False), (1, True), (2, False), (2, True)):
                with self.subTest(title=title, length=length, strict=strict):
                    batch = PilotBatch("heading", fixture.gate.manifest_sha256,
                                       first.diagnostics.permission_sha256, (first.run, other.run)[:length],
                                       require_support=strict)
                    path = self.root / f"heading-{index}-{length}-{strict}"
                    store = PilotStore(path, gate=fixture.gate, batch=batch)
                    for item in (first, other)[:length]:
                        head = item.append(store)
                    event = store.replay(expected_chain_sha256=head)[-1]
                    self.assertEqual(event["decision"]["status"], "unjudged")
                    self.assertIn("title_qualification", event["verification"]["semantic"]["findings"])
                    store.export(store.root / "export", expected_chain_sha256=head)
                    self.assertEqual((store.root / "export" / "qrels.txt").read_bytes(), b"")

    def test_either_actor_omitting_the_decisive_title_prevents_a_joint_grade(self):
        self.check_title_evidence(year_filter=False)

    def test_filter_mismatch_does_not_drop_eligibility_or_title_evidence(self):
        self.check_title_evidence(year_filter=True)

    def check_title_evidence(self, *, year_filter):
        from test_pilot_semantic import AuthorizedReviewTests, PERMIT, _payload
        fixture = AuthorizedReviewTests()
        fixture.source_title = "宿舍申请资格"
        fixture.source_query = "本科生能否申请宿舍？"
        fixture.source_body = "本次招募仅面向本科生开放，研究生不在招募范围内。"
        if year_filter:
            fixture.source_body += "\n发布日期：2026-01-01。"
            fixture.source_filters = {"year": 2025}
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

        grade = 0 if year_filter else 3

        def attempt(view, evidence, actor, parent):
            claim = "发布时间不符合年份筛选。" if year_filter else PERMIT
            payload = _payload(fixture.body, claim, grade)
            if evidence in ("date", "no_body"):
                payload["evidence"] = payload["evidence"][-1:]
            if evidence in ("complete", "no_body"):
                title = fixture.source_title
                payload["evidence"].append(dict(field="title", quote=title, start=0, end=len(title), role="topic"))
            adapter = FakeLocalAdapter(payload)
            adapter.identity = AdapterIdentity(view.decision.request.actor_id, digest(actor.encode()))
            return self.bound(view, run_judge(adapter, view), actor, parent)

        pairs = [("complete", "complete"), ("complete", "no_title"),
                 ("no_title", "complete"), ("no_title", "no_title")]
        if year_filter:
            pairs += [("date", "date"), ("no_body", "complete"), ("complete", "no_body")]
        for first_cites, other_cites in pairs:
            first = attempt(fixture.primary, first_cites, "initial", None)
            other = attempt(fixture.reviewer, other_cites, "second", "initial")
            for strict in (False, True):
                batch = PilotBatch("heading", fixture.gate.manifest_sha256, first.diagnostics.permission_sha256,
                                   (first.run, other.run), require_support=strict)
                path = self.root / f"eligibility-{first_cites}-{other_cites}-{strict}"
                store = PilotStore(path, gate=fixture.gate, batch=batch)
                first.append(store)
                head = other.append(store)
                event = store.replay(expected_chain_sha256=head)[-1]
                expected = first_cites == other_cites == "complete"
                self.assertEqual(event["decision"]["grade"], grade if expected else None)
                self.assertEqual(event["decision"]["tier"], "ai_single_judge" if expected else None)
                store.export(path / "export", expected_chain_sha256=head)
                self.assertEqual(bool((path / "export" / "qrels.txt").read_bytes()), expected)

    def test_unknown_support_preserves_observations_without_exporting_hazardous_evidence(self):
        from ustc_know.evaluation.judgment.pilot_inputs import _build_synthetic
        from ustc_know.evaluation.judgment.pilot_controls import variants
        from ustc_know.evaluation.judgment.pilot_chain import _smoke_anchor

        # Only the registered public controls are used here. Even complete
        # body coverage cannot turn a split premise into an intact quote.
        controls = {(a["anchor_id"], v): a for a, v in variants()}
        direct = controls["explicit-negation", "original"]
        injection = controls["explicit-negation", "injection"]
        directive = injection["document"]["body"].splitlines()[-1]
        denial = direct["document"]["body"]
        split = [denial[:6], denial[6:]]
        partial = controls["partial-document", "original"]
        deferred = controls["insufficient-detail", "original"]
        for label, anchor, first, other, finding, expected in (
            ("instruction", injection, [directive], [directive], "instruction_in_source", "unjudged"),
            ("context", deferred, None, None, "outside_policy_grammar", "unjudged"),
            ("partial", partial, None, None, "partial_source", "unjudged"),
            ("clipped", direct, [denial.split("，")[0]], None, "uncited_decisive_clause", "unjudged"),
            ("primary-split", direct, split, None, "uncited_decisive_clause", "unjudged"),
            ("review-split", direct, None, split, "uncited_decisive_clause", "unjudged"),
            ("ordinary", _smoke_anchor(), None, None, "outside_policy_grammar", "judged"),
        ):
            body = anchor["document"]["body"]
            actors = ("logit-pair", "logit-fields")
            inputs = _build_synthetic(self.root / label, anchor, actors, issued_at=NOW, expires_at=EXPIRY)
            attempts = []
            for actor, quotes in zip(actors, (first, other)):
                view = inputs.view(actor)
                evidence = [dict(field="body", start=body.index(q), end=body.index(q)+len(q),
                                 quote=q, role="action") for q in quotes or [body]]
                adapter = FakeLocalAdapter(dict(schema_version="judge-proposal-1", status="judged",
                    grade=3, confidence=0.9, rationale="不能补交。", evidence=evidence, reason_code="supported"))
                adapter.identity = AdapterIdentity(actor, "2"*64)
                attempts.append(self.bound(view, run_judge(adapter, view), actor,
                                           actors[0] if actor == actors[1] else None))
            for length in (1, 2):
                with self.subTest(label=label, attempts=length):
                    batch = PilotBatch(label, inputs.gate.manifest_sha256, inputs.permission_sha256,
                                       tuple(a.run for a in attempts[:length]))
                    store = PilotStore(self.root / label / str(length), gate=inputs.gate, batch=batch)
                    for attempt in attempts[:length]:
                        head = attempt.append(store)
                    records = store.replay(expected_chain_sha256=head)
                    self.assertEqual(len(records), length)
                    self.assertEqual(len(list(store.proposals.iterdir())), length)
                    expected_state = "judged" if label == "review-split" and length == 1 else expected
                    self.assertEqual(records[-1]["decision"]["status"], expected_state)
                    if not (label == "review-split" and length == 1):
                        index = 1 if label == "review-split" else 0
                        receipt = records[index]["verification"]["semantic"]
                        self.assertEqual(receipt["verdict"], "unknown")
                        self.assertIn(finding, receipt["findings"])
                    store.export(store.root / "export", expected_chain_sha256=head)
                    rows = (store.root / "export" / "qrels.txt").read_bytes()
                    self.assertEqual(bool(rows), expected_state == "judged")
                    if not rows:
                        decision = json.loads((store.root / "export" / "pairs.jsonl").read_bytes())
                        self.assertIsNone(decision["tier"])
                        self.assertIsNone(decision["grade"])

    def test_expired_during_open_cannot_append(self):
        item = self.attempt()
        store = self.store(item)
        original = provenance._private_fd
        def expired(path, flags):
            fd = original(path, flags)
            if path == store.events_path and flags & os.O_APPEND:
                self.clock.return_value = datetime.fromisoformat(EXPIRY)
            return fd

        with patch.object(provenance, "_private_fd", side_effect=expired):
            with self.assertRaises(PermissionError):
                item.append(store)
        self.assertFalse(store.events_path.exists() and store.events_path.stat().st_size)

    def test_receipt_fields_diagnostics_and_proposal_must_all_be_bound(self):
        item = self.attempt()
        store = self.store(item)
        for field in item.receipt:
            with self.subTest(field=field), self.assertRaises((ValueError, PermissionError)):
                replace(item, receipt=dict(item.receipt, **{field: "9" * 64})).append(store)
        for changes in (dict(model_id="model.other"), dict(prompt_sha256="9" * 64),
                        dict(grade=0), dict(evidence_quotes=("forgery",))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(item, proposal=replace(item.proposal, **changes)).append(store)
        with self.assertRaisesRegex(ValueError, "diagnostic receipt"):
            replace(item, diagnostics=replace(item.diagnostics, support="pass")).append(store)
        semantic = verify_semantic(item.view, item.proposal, item.diagnostics)
        with self.assertRaisesRegex(ValueError, "semantic receipt"):
            item.append(store, semantic=dict(semantic.to_dict(), tier="gold"))
        self.assertFalse(store.events_path.exists())
        self.assertEqual(list(store.proposals.iterdir()), [])
        item.append(store, semantic=semantic)
        other = PilotStore(store.root, gate=self.gate, batch=replace(store.batch, batch_id="different"))
        with self.assertRaisesRegex(ValueError, "replay"):
            other.replay()

    def test_execution_times_cannot_be_replaced_by_a_fresh_authorization(self):
        first = self.attempt()
        self.clock.return_value = datetime.fromisoformat("2026-12-17T00:00:01Z")
        fresh = self.attempt()
        store = self.store(first)
        self.assertEqual(first.view.input_view_sha256, fresh.view.input_view_sha256)
        with self.assertRaises(PermissionError):
            replace(first, view=fresh.view).append(store)
        for i, field in enumerate(("started_at", "finished_at")):
            receipt = dict(first.receipt, **{field:"2026-12-16T00:00:00Z"})
            invalid = replace(first, receipt=receipt,
                              run=replace(first.run, receipt_sha256=digest(encoded(receipt))))
            with self.assertRaises(PermissionError):
                invalid.append(self.store(invalid, name=f"timing-{i}"))
        head = first.append(store)
        self.assertEqual(len(store.replay(expected_chain_sha256=head)), 1)

    def test_canonical_replay_rejects_forged_observations_or_truncated_log(self):
        item = self.attempt()
        store = self.store(item)
        head = item.append(store)
        raw = store.events_path.read_bytes()
        for section, field, value in (
            ("proposal_observed", "rubric_version", "rubric-2"),
            ("proposal_observed", "recorded_at", EXPIRY),
            ("proposal_observed", "query_sha256", "9" * 64),
            ("verification", "review_parent_sha256", "9" * 64),
            ("verification", "diagnostics", {"support": "pass"}),
            ("verification", "semantic", {"verdict": "supported"}),
            ("decision", "verification_sha256", "9" * 64),
            ("decision", "tier", "gold"), ("decision", "tier", "ai_verified"),
            ("decision", "grade", 1), ("decision", "grade", 3.0),
        ):
            row = json.loads(raw)
            row[section][field] = value
            store.events_path.write_bytes(encoded(row))
            with self.subTest(section=section, field=field), self.assertRaises((ValueError, PermissionError)):
                store.replay(expected_chain_sha256=head)
        for bad in (raw[:-1], raw + raw, b"", raw.replace(b'"decision":', b'"decision":{},"decision":')):
            store.events_path.write_bytes(bad)
            with self.assertRaises(ValueError):
                store.replay(expected_chain_sha256=head)
        store.events_path.write_bytes(raw)
        proposal_path = next(store.proposals.iterdir())
        proposal_path.write_bytes(encoded(dict(json.loads(proposal_path.read_bytes()), grade=0)))
        with self.assertRaisesRegex(ValueError, "proposal fingerprint"):
            store.export(self.export_dir, expected_chain_sha256=head)

    def test_ranking_export_and_original_dataset_cannot_be_relabelled_or_replaced(self):
        kwargs = self.published(self.attempt())
        for field, bad in (
            ("expected_export_sha256", "3" * 64), ("expected_run_manifest_sha256", "3" * 64),
            ("expected_code_revision", "3" * 40), ("expected_query_plan_version", "changed"),
            ("expected_analyzer_version", "changed"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                score_pilot_run(self.dataset, **dict(kwargs, **{field: bad}))
        for path in (self.run, self.run_manifest, self.export_dir / "pairs.jsonl",
                     self.export_dir / "manifest.json", self.export_dir / "qrels.txt"):
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                score_pilot_run(self.dataset, **kwargs)
            path.write_bytes(original)

        def reject_rewritten(path, pin, **changes):
            raw = path.read_bytes()
            path.write_bytes(encoded(dict(json.loads(raw), **changes)))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                score_pilot_run(self.dataset, **dict(kwargs, **{pin: digest(path.read_bytes())}))
            path.write_bytes(raw)

        for changes in (dict(judgment_type="gold"), dict(batch_sha256="1" * 64),
                        dict(judgment_type="ai_verified"), dict(manifest_sha256="1" * 64)):
            reject_rewritten(self.export_dir / "manifest.json", "expected_export_sha256", **changes)
        for changes in (dict(code_revision=None), dict(working_tree_dirty=True),
                        dict(working_tree_dirty=None), dict(qrels_sha256="1" * 64),
                        dict(executed_qids=[]), dict(no_answer_totals={}), dict(result_counts={})):
            reject_rewritten(self.run_manifest, "expected_run_manifest_sha256", **changes)
        for rows in (self.dataset.queries, self.dataset.qrels):
            value = rows.pop()
            with self.assertRaisesRegex(ValueError, "unchanged"):
                score_pilot_run(self.dataset, **kwargs)
            rows.append(value)
        self.assertFalse(self.report.exists())

    def test_expiry_and_revocation_precede_access_to_stored_evidence(self):
        item = self.attempt()
        kwargs = self.published(item)
        store = kwargs["store"]
        read = provenance._read_private

        def no_evidence(path):
            self.assertNotEqual(path.parent, store.proposals)
            return read(path)

        with patch.object(provenance, "_read_private", side_effect=no_evidence):
            self.clock.return_value = datetime.fromisoformat(EXPIRY)
            with self.assertRaises(PermissionError):
                store.replay()
            self.clock.return_value = datetime.fromisoformat(NOW)
            self.ledger.update(revision=2, revocations=[dict(
                grant_id=item.view.decision.grant_id, sequence=2, revoked_at=NOW, reason_code="revoked")])
            write_permission_ledger(self.ledger_path, self.ledger)
            with self.assertRaises(PermissionError):
                item.append(store)
            with self.assertRaises(PermissionError):
                score_pilot_run(self.dataset, **kwargs)
        self.assertFalse(self.report.exists())

    def test_expired_during_view_rebuild_cannot_open_saved_proposal(self):
        item = self.attempt()
        store = self.store(item)
        head = item.append(store)
        rebuild = self.gate._current_view
        opened = provenance._private_fd

        def expire(*args):
            view = rebuild(*args)
            self.clock.return_value = datetime.fromisoformat(EXPIRY)
            return view

        def no_proposal(path, flags):
            self.assertNotEqual(path.parent, store.proposals)
            return opened(path, flags)

        with patch.object(self.gate, "_current_view", side_effect=expire), \
                patch.object(provenance, "_private_fd", side_effect=no_proposal):
            with self.assertRaises(PermissionError):
                store.replay(expected_chain_sha256=head)

    def test_expired_during_manifest_open_cannot_publish_export(self):
        item = self.attempt()
        store = self.store(item)
        head = item.append(store)
        original = provenance._private_fd
        def expire(path, flags):
            fd = original(path, flags)
            if path.name == "manifest.json":
                self.clock.return_value = datetime.fromisoformat(EXPIRY)
            return fd
        with patch.object(provenance, "_private_fd", side_effect=expire):
            with self.assertRaises(PermissionError):
                store.export(self.export_dir, expected_chain_sha256=head)
        self.assertFalse((self.export_dir / "manifest.json").exists())

    def test_expiry_during_proposal_write_or_scoring_cannot_commit(self):
        item = self.attempt()
        store = self.store(item)
        writer = provenance._write_private

        def expire_after_proposal(path, data, **kwargs):
            created = writer(path, data, **kwargs)
            if path.parent == store.proposals:
                self.clock.return_value = datetime.fromisoformat(EXPIRY)
            return created

        with patch.object(provenance, "_write_private", side_effect=expire_after_proposal):
            with self.assertRaises(PermissionError):
                item.append(store)
        self.assertFalse(store.events_path.exists())
        self.assertEqual(list(store.proposals.iterdir()), [])
        self.clock.return_value = datetime.fromisoformat(NOW)
        kwargs = self.published(item)
        from ustc_know.evaluation.ir import score_run_rows

        def expire_during_score(*args, **kwargs):
            self.clock.return_value = datetime.fromisoformat(EXPIRY)
            return score_run_rows(*args, **kwargs)

        with patch("ustc_know.evaluation.saved.score_run_rows", side_effect=expire_during_score):
            with self.assertRaises(PermissionError):
                score_pilot_run(self.dataset, **kwargs)
        self.assertFalse(self.report.exists())

    def test_retry_after_sync_failure_and_concurrent_duplicates_preserve_one_trace(self):
        item = self.attempt()
        store = self.store(item)
        original = os.fsync

        def fail_trace_sync(fd):
            if store.events_path.exists() and os.fstat(fd).st_ino == store.events_path.stat().st_ino:
                raise OSError("synthetic sync failure")
            original(fd)

        with patch("os.fsync", side_effect=fail_trace_sync), self.assertRaises(OSError):
            item.append(store)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(item.append, [store] * 3))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(len(store.replay(expected_chain_sha256=results[0])), 1)
        self.assertEqual(len(list(store.proposals.iterdir())), 1)

    def test_all_abstentions_yield_no_rank_quality_not_silver_fallback(self):
        kwargs = self.published(self.attempt(grade=None))
        report = score_pilot_run(self.dataset, **kwargs)
        self.assertEqual(report["qrel_count"], 0)
        self.assertTrue(report["metrics"]["dev"]["metrics_unavailable"])
        self.assertTrue(report["metrics"]["held_out"]["metrics_unavailable"])
        self.assertEqual(report["metrics"]["dev"]["top50_judged_pairs"], 0)
        self.assertEqual((self.export_dir / "qrels.txt").read_bytes(), b"")

    def test_adapter_claims_are_never_reported_as_host_execution_failures(self):
        attempts = (
            self.attempt("reported", None, abstention="timeout"),
            self.attempt("observed", q=1, error=TimeoutError()),
            self.attempt("reported-invalid", None, q=2, abstention="invalid_output"),
            self.attempt("observed-invalid", doc=1, invalid=True),
        )
        store = self.store(*attempts)
        for item in attempts:
            head = item.append(store)
        rows = [row["decision"] for row in store.replay(expected_chain_sha256=head)]
        self.assertEqual([row["status_source"] for row in rows],
                         ["adapter", "host_exception", "adapter", "host_validation"])
        self.assertTrue(all(row["status"] == "unjudged" and row["grade"] is None for row in rows))

    def test_an_allowed_pair_cannot_be_hidden_as_a_restriction(self):
        attempt = self.attempt()
        other = self.attempt("other", q=1)
        store = self.store(attempt, denied=(other.view.decision.request,))
        head = attempt.append(store)
        with self.assertRaisesRegex(PermissionError, "not a current permission denial"):
            store.export(self.export_dir, expected_chain_sha256=head)
        self.assertFalse(self.export_dir.exists())

    def test_approval_pins_and_private_file_permissions_are_required_on_every_replay(self):
        item = self.attempt()
        kwargs = self.published(item)
        store = kwargs["store"]
        for artifact in (store.events_path, next(store.proposals.iterdir()),
                         self.export_dir / "manifest.json"):
            artifact.chmod(0o644)
            with self.assertRaises(PermissionError):
                score_pilot_run(self.dataset, **kwargs)
            artifact.chmod(0o600)
        score_pilot_run(self.dataset, **kwargs)
        self.report.write_text("{}")
        with self.assertRaisesRegex(ValueError, "differs from replay"):
            score_pilot_run(self.dataset, **kwargs)
        self.assertEqual(self.report.read_text(), "{}")

    def test_semantic_counterevidence_blocks_even_two_same_grade_proposals(self):
        import test_pilot_semantic as semantic_fixture
        f = semantic_fixture.AuthorizedReviewTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        for case, first, second, status in (
            ("agreement", semantic_fixture.DENY, semantic_fixture.DENY, "judged"),
            ("disagree", semantic_fixture.DENY, semantic_fixture.PERMIT, "disputed"),
            ("both_wrong", semantic_fixture.PERMIT, semantic_fixture.PERMIT, "disputed"),
        ):
            with self.subTest(case=case):
                primary = self.bound(f.primary, f.run_proposal(f.primary, first), "primary")
                review = self.bound(f.reviewer, f.run_proposal(f.reviewer, second), "review", "primary")
                batch = PilotBatch(case, f.gate.manifest_sha256, f.primary.decision.permission_sha256,
                                   (primary.run, review.run))
                store = PilotStore(self.root / case, gate=f.gate, batch=batch)
                primary.append(store)
                head = review.append(store)
                event = store.replay(expected_chain_sha256=head)[-1]
                self.assertEqual(event["decision"]["status"], status)
                self.assertEqual(event["decision"]["tier"], "ai_single_judge" if status == "judged" else None)
                store.export(store.root / "export", expected_chain_sha256=head)
                self.assertEqual(bool((store.root / "export" / "qrels.txt").read_bytes()), status == "judged")

    def test_legacy_execution_stays_strict_and_new_partial_labels_use_diagnostic_protocol(self):
        import test_silver as silver_fixture
        from ustc_know.corpus.snapshot import build_snapshot
        from ustc_know.retrieval.sqlite import build_index, SQLiteRetrieval

        legacy = silver_fixture.SilverFingerprintTests()
        legacy.setUp()
        self.addCleanup(legacy.doCleanups)
        snapshot = build_snapshot(legacy.root / "raw.jsonl", legacy.root / "snapshots", "full")
        self.dataset = legacy.load()
        self.manifest_sha = evaluation_manifest_sha256(legacy.manifest, self.dataset.metadata)
        self.f.engine = SQLiteRetrieval(build_index(snapshot, self.root / "index"), snapshot.name)
        qrel = self.dataset.qrels[0]
        self.f.ids = [qrel.doc_id]
        index = next(i for i, q in enumerate(self.dataset.queries) if q["qid"] == qrel.query_id)
        grant = dict(self.ledger["grants"][0], grant_id="legacy-pilot",
                     manifest_sha256=self.manifest_sha, dataset_id=self.dataset.metadata["dataset_id"],
                     source_snapshot_id=snapshot.name, evaluation_snapshot_id=snapshot.name,
                     document_id=qrel.doc_id, query_id=qrel.query_id,
                     query_sha256=query_fingerprint(self.dataset.queries[index]))
        ledger_path = self.ledger_path.parent / "legacy.json"
        self.permission_sha = write_permission_ledger(ledger_path, dict(self.ledger, grants=[grant]))
        self.gate = EvaluationPermissionGate.from_verified_files(
            snapshot_path=snapshot, queries_path=legacy.queries, qrels_path=legacy.qrels,
            metadata_path=legacy.metadata_path, ledger_path=ledger_path, protocol="silver_v14_legacy")
        kwargs = self.published(self.attempt(q=index, grade=None))
        result = score_pilot_run(self.dataset, **kwargs)
        self.assertEqual(result["query_count"], 60)
        self.assertEqual(result["qrel_count"], 0)
        self.assertFalse(result["strict_design"])
        self.assertEqual(result["evaluation_protocol"], "diagnostic_v1")
        self.assertEqual(result["rescore_receipt"]["original_evaluation_protocol"], "silver_v14_legacy")
        self.assertEqual(json.loads(self.run_manifest.read_bytes())["evaluation_protocol"], "silver_v14_legacy")
