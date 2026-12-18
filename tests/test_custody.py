"""Custodian protocol tests. Only fabricated manifests and a stub opener are used."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import benchmark, benchmark_custody as custody


def private(path, data):
    raw = encoded(data)
    path.write_bytes(raw)
    path.chmod(0o600)
    return digest(raw)


def fake_seal(root, *, model="fake", frozen="2020-01-01T00:00:00Z", batch="a"):
    directory = root / "seal"
    directory.mkdir(mode=0o700, parents=True)
    plan = {
        "model_id": model, "model_family": "fixture", "model_sha256": "1" * 64,
        "quantization": "none", "inference_version": "fake", "prompt_sha256": "2" * 64,
        "sampling": "fixture", "verifier_sha256": "3" * 64, "runner_sha256": "4" * 64,
        "environment": "test", "budgets": "fixture", "timeout_seconds": 1,
        "retries": 0, "repeats": 3, "preflight_sha256": "5" * 64,
    }
    return private(directory / "manifest.json", {
        "version": benchmark.VERSION, "synthetic_only": True, "frozen_at": frozen,
        "plan": plan, "splits": {"holdout": {"anchor_sha256": batch * 64,
                                              "assignment_sha256": digest(batch.encode())}},
    })


def credential(root, sha):
    return {**custody.describe(root, sha), "registered_at": "2020-01-04T00:00:00+00:00",
            "registration_id": "issue-101#issuecomment-202"}


def snapshot(directory):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}


class CustodyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.run = self.base / "run"
        self.vault = self.base / "state" / "ustc-know" / "custody"
        self.enterContext(patch.dict(os.environ, {"XDG_STATE_HOME": str(self.base / "state")}))
        self.open = self.enterContext(patch.object(benchmark, "open_holdout", side_effect=self.stub))
        self.enterContext(patch.object(benchmark, "_prepare", side_effect=AssertionError("never regenerate")))
        self.sha = fake_seal(self.run)
        self.pin = credential(self.run, self.sha)
        self.args = self.run, self.sha, self.pin

    def stub(self, directory, manifest_sha256):
        self.assertTrue(list(self.vault.glob("claim-*.json")), "reserve the batch before opening")
        private(directory / "consumed.json", {"manifest_sha256": manifest_sha256,
                                              "consumed_at": datetime.now(timezone.utc).isoformat()})
        return ("fake material",)

    def test_no_implicit_registration_and_no_replay_side_effect(self):
        self.assertEqual(custody.default_directory(), self.vault)
        for action in (custody.open_registered, custody.verify_replay):
            with self.assertRaises(FileNotFoundError):
                action(*self.args)
        self.assertFalse(self.vault.exists())
        custody.register(*self.args)
        before = snapshot(self.vault)
        with self.assertRaises(FileNotFoundError):
            custody.verify_replay(*self.args)
        self.assertEqual(snapshot(self.vault), before)
        self.assertFalse((self.run / "seal/consumed.json").exists())
        self.open.assert_not_called()

    def test_independent_pin_is_exact_and_requires_external_chronology(self):
        for edit in ({"registration_id": ""}, {"registration_id": "invalid id"},
                     {"registration_id": "../unsafe"}, {"extra": 1},
                     {"registered_at": "2019-12-31T13:00:00Z"}, {"registered_at": "2020-02-01"},
                     {"registered_at": "2999-01-01T00:00:00Z"}, {"frozen_at": "2020-01-02T00:00:00Z"},
                     {"plan_sha256": "a" * 64}, {"holdout_sha256": "a" * 64}, {"seal_sha256": "a" * 64}):
            with self.assertRaises(ValueError):
                custody.register(self.run, self.sha, {**self.pin, **edit})
        with self.assertRaises(ValueError):
            custody.register(self.run, self.sha, custody.describe(self.run, self.sha))
        self.assertFalse(self.vault.exists())
        self.open.assert_not_called()

    def test_registration_stays_immutable_and_completed_replay_is_pure(self):
        registration = custody.register(*self.args)
        pinned = snapshot(self.vault)
        self.assertFalse(self.vault.stat().st_mode & 0o077)
        with self.assertRaises(FileExistsError):
            custody.register(*self.args)
        self.assertEqual(custody.open_registered(*self.args), ("fake material",))
        self.open.assert_called_once_with(self.run / "seal", self.sha)
        files = snapshot(self.vault)
        self.assertTrue(all(files[k] == record for k, record in pinned.items()))
        self.assertTrue(all(not (p.stat().st_mode & 0o077) for p in self.vault.iterdir()))
        original_seal = snapshot(self.run / "seal")
        receipt = custody.verify_replay(*self.args)
        self.assertEqual(registration, receipt["registration_sha256"])
        final = next(self.vault.glob("consumption-*.json"))
        self.assertEqual(digest(final.read_bytes()), receipt["consumption_sha256"])
        self.assertEqual(receipt, custody.verify_replay(*self.args))
        self.assertEqual(snapshot(self.vault), files)
        self.assertEqual(snapshot(self.run / "seal"), original_seal)
        self.open.assert_called_once()

    def test_refreeze_copy_rename_and_removal_never_reset_the_slot(self):
        custody.register(*self.args)
        clone = self.base / "clone"
        shutil.copytree(self.run, clone)
        custody.open_registered(*self.args)
        self.run.rename(self.base / "archived")
        shutil.rmtree(self.base / "archived")
        # A removed or renamed experiment cannot take the independent state with it.
        with self.assertRaises(FileExistsError):
            custody.open_registered(clone, self.sha, self.pin)
        renamed = clone.rename(self.base / "renamed")
        with self.assertRaises(FileExistsError):
            custody.open_registered(renamed, self.sha, self.pin)
        for index, edits in enumerate(({}, {"model": "another"}, {"frozen": "2020-01-02T00:00:00Z"})):
            directory = self.base / str(index)
            sha = fake_seal(directory, **edits)
            pin = dict(credential(directory, sha), registration_id=f"different-{index}")
            self.assertEqual(pin["holdout_sha256"], self.pin["holdout_sha256"])
            with self.assertRaises(FileExistsError):
                custody.register(directory, sha, pin)
            with self.assertRaises(ValueError):
                custody.open_registered(directory, sha, pin)
            with self.assertRaises(ValueError):
                custody.verify_replay(directory, sha, pin)
        self.open.assert_called_once()

    def test_exclusive_global_claim_survives_concurrent_copies(self):
        custody.register(*self.args)
        clone = self.base / "clone"
        shutil.copytree(self.run, clone)

        def attempt(root):
            try:
                custody.open_registered(root, self.sha, self.pin)
            except FileExistsError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt, (self.run, clone))), [False, True])
        self.open.assert_called_once()
        self.assertEqual(len(list(self.vault.glob("claim-*.json"))), 1)

    def test_external_id_cannot_be_assigned_to_another_holdout(self):
        custody.register(*self.args)
        other = self.base / "other"
        sha = fake_seal(other, batch="b")
        pin = credential(other, sha)
        self.assertNotEqual(pin["holdout_sha256"], self.pin["holdout_sha256"])
        with self.assertRaises(FileExistsError):
            custody.register(other, sha, pin)
        custody.register(other, sha, dict(pin, registration_id="second-id"))
        self.open.assert_not_called()

    def test_crash_after_claim_cannot_be_retried_or_replayed(self):
        custody.register(*self.args)
        self.open.side_effect = InterruptedError("simulated crash")
        with self.assertRaises(InterruptedError):
            custody.open_registered(*self.args)
        self.assertTrue(list(self.vault.glob("claim-*.json")))
        with self.assertRaises(FileExistsError):
            custody.open_registered(*self.args)
        with self.assertRaises(FileNotFoundError):
            custody.verify_replay(*self.args)
        self.open.assert_called_once()

    def test_unfinished_local_marker_is_not_a_release(self):
        custody.register(*self.args)

        def interrupted(directory, seal_sha):
            self.stub(directory, seal_sha)
            raise InterruptedError

        self.open.side_effect = interrupted
        with self.assertRaises(InterruptedError):
            custody.open_registered(*self.args)
        with self.assertRaises(FileNotFoundError):
            custody.verify_replay(*self.args)
        with self.assertRaises(FileExistsError):
            custody.open_registered(*self.args)
        self.open.assert_called_once()

    def test_replay_rejects_changed_registration_claim_marker_and_seal(self):
        custody.register(*self.args)
        custody.open_registered(*self.args)
        for path in [*self.vault.iterdir(), *(self.run / "seal").iterdir()]:
            raw = path.read_bytes()
            private(path, {**json.loads(raw), "forged": True})
            with self.assertRaises(ValueError):
                custody.verify_replay(*self.args)
            path.write_bytes(raw)
        with self.assertRaises(ValueError):
            custody.verify_replay(self.run, self.sha, dict(self.pin, registration_id="another"))
        self.open.assert_called_once()

    def test_reject_in_tree_relative_world_readable_and_symlink_state(self):
        for directory in (self.run / "vault", self.base, Path("relative")):
            with self.assertRaises(ValueError):
                custody.register(*self.args, custody_dir=directory)
        link = self.base / "alias"
        target = self.base / "private"
        target.mkdir(mode=0o700)
        link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(OSError):
            custody.register(*self.args, custody_dir=link)
        self.assertFalse(list(target.iterdir()))
        target.chmod(0o755)
        with self.assertRaises(PermissionError):
            custody.register(*self.args, custody_dir=target)
        with patch.dict(os.environ, {"XDG_STATE_HOME": "relative"}):
            with self.assertRaises(ValueError):
                custody.register(*self.args)
        custody.register(*self.args)
        entry = next(self.vault.glob("registration-*.json"))
        entry.chmod(0o644)
        with self.assertRaises(PermissionError):
            custody.open_registered(*self.args)
        self.assertFalse(list(self.vault.glob("claim-*.json")))
        self.open.assert_not_called()

    def test_reject_retrospective_registration_and_seal_tampering(self):
        marker = self.run / "seal/consumed.json"
        private(marker, {"manifest_sha256": self.sha, "consumed_at": "2020-01-02T00:00:00Z"})
        with self.assertRaises(FileExistsError):
            custody.register(*self.args)
        self.assertFalse(self.vault.exists())
        path = self.run / "seal/manifest.json"
        data = json.loads(path.read_bytes())
        data["plan"]["model_id"] = "changed"
        changed = private(path, data)
        with self.assertRaises(ValueError):
            custody.describe(self.run, self.sha)
        with self.assertRaises(ValueError):
            custody.register(self.run, changed, dict(self.pin, seal_sha256=changed))
        self.open.assert_not_called()

    def test_open_rechecks_claim_before_releasing_any_rows(self):
        custody.register(*self.args)

        def changed(directory, sha):
            rows = self.stub(directory, sha)
            claim = next(self.vault.glob("claim-*.json"))
            private(claim, {**json.loads(claim.read_bytes()), "plan_sha256": "0" * 64})
            return rows

        self.open.side_effect = changed
        with self.assertRaises(ValueError):
            custody.open_registered(*self.args)
        self.assertFalse(list(self.vault.glob("consumption-*.json")))
        with self.assertRaises(FileExistsError):
            custody.open_registered(*self.args)
        self.open.assert_called_once()

    def test_alternate_external_record_cannot_rebind_the_same_seal(self):
        custody.register(*self.args)
        changed = dict(self.pin, registration_id="issue-101#issuecomment-303")
        with self.assertRaises(ValueError):
            custody.open_registered(self.run, self.sha, changed)
        self.assertFalse(list(self.vault.glob("claim-*.json")))
        self.open.assert_not_called()

    def test_unavailable_custody_and_unsafe_files_never_trigger_an_open(self):
        custody.register(*self.args)
        registered = next(self.vault.glob("registration-*.json"))
        target = self.base / "copy"
        registered.rename(target)
        registered.symlink_to(target)
        with self.assertRaises(OSError):
            custody.open_registered(*self.args)
        registered.unlink()
        os.link(target, registered)
        with self.assertRaises(PermissionError):
            custody.open_registered(*self.args)
        self.open.assert_not_called()
