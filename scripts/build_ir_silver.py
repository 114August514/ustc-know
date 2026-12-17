import argparse
import json
from pathlib import Path
from ustc_know.evaluation.silver import build_silver_dataset

def main():
    p=argparse.ArgumentParser(description="Build a local-only 60-query Silver IR dataset")
    p.add_argument("--snapshot",type=Path,required=True)
    p.add_argument("--knowledge",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    print(json.dumps(build_silver_dataset(args.snapshot,args.knowledge,args.output),
                     ensure_ascii=False,indent=2))

if __name__=="__main__":main()
