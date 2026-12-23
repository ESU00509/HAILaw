"""Reproducible synthetic regression checks. Offline by default; no credentials required."""
import argparse
import json
import os
from collections import Counter
from random import Random
from time import perf_counter

from agent import run


def reference(seq, frames, policy):
    stamps, misses = {}, []
    for tick, page in enumerate(seq):
        missed = page not in stamps
        misses.append(missed)
        if missed and len(stamps) == frames:
            del stamps[min(stamps, key=stamps.get)]
        if missed or policy == "LRU":
            stamps[page] = tick
    return misses


def cases():
    rng = Random(410)
    used = set()
    for kind, count in [("concept",12),("count",16),("error",16),("follow",12),
                        ("missing",12),("quiz",12)]:
        for i in range(count):
            policy = ("FIFO","LRU")[i%2]
            frames = 2 + i%3
            while True:
                seq = rng.choices(range(1,7), k=7+i%5)
                mapping = {}
                shape = tuple(mapping.setdefault(p,len(mapping)) for p in seq)
                if shape not in used:
                    used.add(shape)
                    break
            stem = f"{policy}，{frames} 个空框，访问 "+" ".join(map(str,seq))
            misses = reference(seq,frames,policy)
            if kind == "concept":
                term = ["缺页","FIFO","LRU","FCFS","SJF","Belady"][i//2]
                prompts = [("什么是" if i%2 else "请查讲义中的")+term+"？"]
                expected = term
            elif kind == "count":
                prompts, expected = [stem+"，共几次缺页？"], sum(misses)
            elif kind == "error":
                wrong = rng.randrange(len(seq))
                misses[wrong] = not misses[wrong]
                prompts = [stem+"。我的记录为"+"、".join("缺页" if m else "命中" for m in misses)+"。请核对。"]
                expected = wrong+1
            elif kind == "follow":
                other = "LRU" if policy=="FIFO" else "FIFO"
                prompts = [stem, f"改用{other}呢？"]
                expected = [sum(misses), other, sum(reference(seq,frames,other))]
            elif kind == "missing":
                prompts = [stem.replace(f"{frames} 个空框，","")]
                expected = "页框数"
            else:
                prompts = [stem, "出一道同类题考我", "<student>"]
                expected = i%4<2
            yield dict(id=f"{kind}-{i:02}", kind=kind, prompts=prompts, expected=expected)


def check(case):
    state, records = {}, []
    for q in case["prompts"]:
        if q == "<student>":
            quiz = state["exercise"]
            page = quiz["refs"][0 if quiz["policy"]=="FIFO" else 1]
            q = str(page if case["expected"] else 0)
        state, r = run(q, state)
        records.append(r)
    kind = case["kind"]
    target = case["expected"]
    if kind == "concept":
        ok = any(n["title"]==target for n in r["sources"])
    elif kind == "count":
        ok = r["runs"][0]["faults"]==target
    elif kind == "error":
        ok = r.get("error_step")==target
    elif kind == "follow":
        ok = [records[0]["runs"][0]["faults"],r["runs"][0]["policy"],r["runs"][0]["faults"]]==target
    elif kind == "missing":
        ok = target in r["answer"] and r["status"]=="waiting" and not r["runs"]
    else:
        ok = (records[1]["status"]=="waiting" and not records[1]["runs"] and
              r["attempts"]==1 and r["correct"]==int(target))
    return bool(ok and all(x["status"]!="partial" for x in records))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deepseek",action="store_true",help="paid calls; requires an explicit limit")
    parser.add_argument("--limit",type=int,choices=range(1,81),metavar="1..80")
    parser.add_argument("--export",action="store_true",help="emit JSONL without calling a model")
    args=parser.parse_args()
    if args.deepseek and (not args.limit or not os.getenv("DEEPSEEK_API_KEY")):
        parser.error("provide DEEPSEEK_API_KEY and --limit for paid execution")
    if not args.deepseek:
        os.environ.pop("DEEPSEEK_API_KEY",None)
        os.environ.pop("HAI_API_KEY",None)
    suite=list(cases())[:args.limit]
    if args.export:
        for case in suite:
            print(json.dumps(case,ensure_ascii=False))
        raise SystemExit()
    start=perf_counter()
    totals, passed = Counter(), Counter()
    for item in suite:
        totals[item["kind"]]+=1
        try:
            if check(item):
                passed[item["kind"]]+=1
            else:
                print("FAIL",item["id"])
        except Exception as exc:
            print("ERROR",item["id"],type(exc).__name__)
    print("deepseek" if args.deepseek else "offline",sum(passed.values()),"/",len(suite))
    for k,v in totals.items():
        print(k,passed[k],"/",v)
    print("seconds",round(perf_counter()-start,2))
    raise SystemExit(int(passed!=totals))
