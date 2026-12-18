"""Create a deduplicated TREC candidate pool from multiple ranked runs."""
import argparse
import json
from pathlib import Path
from ustc_know.evaluation.ir import pool_runs

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",type=Path,action="append",required=True,
                   help="TREC run file; repeat once per retrieval system")
    p.add_argument("--depth",type=int,default=20)
    p.add_argument("--output",type=Path,required=True,help="System/rank audit JSONL (keep private)")
    p.add_argument("--blind-output",type=Path,required=True,help="System-anonymized TSV for relevance review")
    args=p.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.blind_output.parent.mkdir(parents=True,exist_ok=True)
    print(json.dumps(pool_runs(args.run,args.output,depth=args.depth,blind_output=args.blind_output),indent=2))

if __name__=="__main__":main()
