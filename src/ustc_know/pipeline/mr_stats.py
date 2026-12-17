"""Hadoop streaming mapper/reducer: independent source/format/status count."""
import json
import sys
from itertools import groupby


def mapper(lines):
    for line in lines:
        r = json.loads(line)
        yield "|".join([r["source_id"],r["format"],r["parse_status"]])+"\t1"


def reducer(lines):
    for key, values in groupby(lines, key=lambda line: line.rstrip("\n").rsplit("\t",1)[0]):
        yield key.replace("|","\t")+"\t"+str(sum(int(line.rstrip("\n").rsplit("\t",1)[1]) for line in values))


if __name__ == "__main__":
    if sys.argv[1:] not in (["map"],["reduce"]):
        raise SystemExit("usage: mr_stats.py map|reduce")
    for line in (mapper if sys.argv[1]=="map" else reducer)(sys.stdin):
        print(line)
