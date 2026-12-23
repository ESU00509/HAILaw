"""Offline summary of committed per-task measurements."""
import json
import math
import statistics
from pathlib import Path

def load(name):
    path = Path(__file__).parent/"evals"/"deepseek"/name
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def totals(rows):
    return {k: sum(r["stats"][k] for r in rows) for k in ("calls","input","output")}


if __name__ == "__main__":
    rows, rerun = load("initial.jsonl"),load("recheck.jsonl")
    assert len(rows)==144 and len(rerun)==10
    assert len(set((r["arm"],r["id"]) for r in rows))==144
    for arm,n in [("A",42),("B",42),("C",42),("C",60)]:
        group=[r for r in rows if r["arm"]==arm and r["id"]<=n]
        assert len(group)==n
        elapsed=sorted(r["ms"] for r in group)
        print(arm, sum(r["passed"] for r in group),"/",n,totals(group),
              "p50",statistics.median(elapsed),"p95",elapsed[math.ceil(.95*n)-1])
        for k in sorted(set(r["kind"] for r in group)):
            tasks=[r for r in group if r["kind"]==k]
            print(" ",k,sum(r["passed"] for r in tasks),"/",len(tasks))
    print("quiz rerun",sum(r["passed"] for r in rerun if r["kind"]=="quiz"),"/ 9")
    print("memory",[r["passed"] for r in rerun if r["kind"]=="memory"])
    print("total",totals(rows+rerun))
