"""Offline, synthetic-only pilot. No document path or permission flags are accepted."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import digest
from ustc_know.evaluation.judgment import benchmark, benchmark_custody
from ustc_know.evaluation.judgment.provenance import _read_private, _private_directory
from ustc_know.evaluation.judgment.pilot_chain import smoke
from ustc_know.evaluation.judgment.pilot_controls import anchor_controls
from ustc_know.evaluation.judgment.pilot_eval import evaluate
from ustc_know.evaluation.judgment.pilot_plan import create_bundle, load_bundle, check_window


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("fit", "dev", "controls", "smoke", "freeze", "register", "test", "replay"):
        p = subs.add_parser(name, allow_abbrev=False)
        p.add_argument("directory", type=Path)
        if name == "fit":
            p.add_argument("--preflight", type=Path, required=True)
            p.add_argument("--preflight-sha256", required=True)
        else:
            p.add_argument("--plan-sha256", required=True)
        if name in {"register", "test", "replay"}:
            p.add_argument("--seal-sha256", required=name != "replay")
            p.add_argument("--credential", type=Path, required=name != "replay")
            p.add_argument("--credential-sha256", required=name != "replay")
        if name == "replay":
            p.add_argument("--report-sha256", required=True)
        if name == "smoke":
            p.add_argument("--replay-pin")
            p.add_argument("--scenario", choices=("keyword", "deadline", "single"), default="keyword")
    args = parser.parse_args()
    root = args.directory
    credential = None
    if args.command != "fit":
        _private_directory(root)
    if getattr(args, "credential", None) is not None:
        if args.credential.resolve().is_relative_to(root.resolve()):
            parser.error("credential must be independently retained outside the experiment")
        _private_directory(args.credential.parent)
        raw = _read_private(args.credential)
        if digest(raw) != args.credential_sha256:
            parser.error("unexpected external credential")
        credential = json.loads(raw)
    elif getattr(args, "credential_sha256", None) is not None:
        parser.error("missing credential")
    if args.command == "fit":
        result = {"plan_sha256":create_bundle(root, args.preflight, args.preflight_sha256)}
    elif args.command == "freeze":
        plan, _ = load_bundle(root, args.plan_sha256)
        check_window(plan, formal=True)
        pin = benchmark.freeze(root / "seal", plan)
        result = benchmark_custody.describe(root, pin)
    elif args.command == "register":
        plan, _ = load_bundle(root, args.plan_sha256)
        check_window(plan, formal=True)
        if args.plan_sha256 != credential["plan_sha256"]:
            parser.error("incorrect plan")
        result = {"registration_sha256":benchmark_custody.register(root, args.seal_sha256, credential)}
    elif args.command == "smoke":
        result = smoke(root, args.plan_sha256, replay_pin=args.replay_pin, scenario=args.scenario)
    elif args.command == "controls":
        result = anchor_controls(root, args.plan_sha256)
    else:
        pin, seconds = evaluate(root, args.plan_sha256, mode=args.command, credential=credential,
                                seal=getattr(args, "seal_sha256", None),
                                replay_pin=getattr(args, "report_sha256", None))
        result = {"report_sha256":pin, "host_elapsed_seconds":seconds}
        if args.command == "replay":
            location = root / ("holdout" if args.seal_sha256 else "dev")
            result["replay_sha256"] = digest(_read_private(location / "replay.json"))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
