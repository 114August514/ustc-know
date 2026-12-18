"""Re-score a saved, receipt-backed TREC run without contacting a search backend."""
import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot
from ustc_know.evaluation.ir import load_dataset, load_diagnostic_dataset
from ustc_know.evaluation.saved import score_saved_run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--qrels", type=Path, required=True)
    parser.add_argument("--dataset-metadata", type=Path, required=True)
    parser.add_argument("--protocol", choices=("silver_v14_legacy", "diagnostic_v1"), default="silver_v14_legacy")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--run-manifest", type=Path)
    parser.add_argument("--report-out", type=Path, required=True)
    args = parser.parse_args()

    manifest = verify_snapshot(args.snapshot)
    try:
        loader = load_dataset if args.protocol == "silver_v14_legacy" else load_diagnostic_dataset
        dataset = loader(manifest, args.queries, args.qrels, args.dataset_metadata)
        run_manifest = args.run_manifest or Path(str(args.run) + ".manifest.json")
        report = score_saved_run(dataset, run_path=args.run, run_manifest_path=run_manifest,
                                 report_path=args.report_out)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
