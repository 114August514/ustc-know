"""Offline, synthetic-only pilot. No document path or permission flags are accepted."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ustc_know.evaluation.judgment import benchmark
from ustc_know.evaluation.judgment.pilot_chain import smoke
from ustc_know.evaluation.judgment.pilot_controls import anchor_controls
from ustc_know.evaluation.judgment.pilot_eval import evaluate
from ustc_know.evaluation.judgment.pilot_plan import create_bundle, load_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("fit", "dev", "controls", "smoke", "freeze", "test", "replay"):
        p = subs.add_parser(name)
        p.add_argument("directory", type=Path)
        if name == "fit":
            p.add_argument("--preflight", type=Path, required=True)
            p.add_argument("--preflight-sha256", required=True)
        else:
            p.add_argument("--plan-sha256", required=True)
        if name in {"test", "replay"}:
            p.add_argument("--seal-sha256", required=name == "test")
        if name == "replay":
            p.add_argument("--report-sha256", required=True)
        if name == "smoke":
            p.add_argument("--replay-pin")
    args = parser.parse_args()
    root = args.directory
    if args.command == "fit":
        result = {"plan_sha256":create_bundle(root, args.preflight, args.preflight_sha256)}
    elif args.command == "freeze":
        plan, _ = load_bundle(root, args.plan_sha256)
        result = {"seal_sha256":benchmark.freeze(root / "seal", plan)}
    elif args.command == "smoke":
        result = smoke(root, args.plan_sha256, replay_pin=args.replay_pin)
    elif args.command == "controls":
        result = anchor_controls(root, args.plan_sha256)
    else:
        pin, seconds = evaluate(root, args.plan_sha256, seal=getattr(args, "seal_sha256", None),
                                replay_pin=getattr(args, "report_sha256", None))
        result = {"report_sha256":pin, "host_elapsed_seconds":seconds}
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
