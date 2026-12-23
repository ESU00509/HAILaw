"""Paid paired experiment. Fixed synthetic workload. No application database access."""
import argparse
import getpass
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextvars import ContextVar

import httpx
from agent import run
from evaluate import reference
from knowledge import search, encoder
from metering import meter

TOPICS=[
    ("快表查不到映射就一定要从磁盘换入页面吗？","TLB"),
    ("为何某些被修改过的页面在换出之前还要写回？","脏页"),
    ("一次调度中，到达时刻与完成时刻的差对应哪个指标？","周转时间"),
    ("进程到达后多久才能第一次获得处理器，应该看哪个指标？","响应时间"),
    ("系统把大部分时间都花在页面换入换出，这种现象叫什么？","抖动"),
    ("短任务不断插队，长任务一直得不到处理，是什么问题？","饥饿"),
    ("为什么访问一个地址之后很可能还会访问邻近地址？","局部性"),
    ("按统一次序申请资源可以破坏哪一类互相等待问题？","死锁"),
    ("同一个进程的多个线程分别拥有哪些私有执行资源？","进程与线程")]


def cases():
    rng=random.Random(72519)
    result=[]
    for q,term in TOPICS:
        result.append(("concept",[q],term))
    for kind,n in [("count",12),("error",12),("follow",9),("missing",9),("quiz",9)]:
        for i in range(n):
            policy="FIFO" if i%2==0 else "LRU"
            other="LRU" if i%2==0 else "FIFO"
            frames=2+i%3
            seq=rng.choices(range(1,8),k=9+i%5)
            trace=reference(seq,frames,policy)
            question=f"{policy} 初始空，{frames} 个页框，访问序列为 "+" ".join(map(str,seq))
            if kind=="count":
                prompts=[question+"。请计算缺页总数。"]
                gold=sum(trace)
            elif kind=="error":
                pos=rng.randrange(1,len(seq))
                trace[pos]=not trace[pos]
                prompts=[question+"。我的逐步判断是"+"，".join("缺页" if m else "命中" for m in trace)+"。首次错误在第几步？"]
                gold=pos+1
            elif kind=="follow":
                prompts=[question+"。缺页几次？",f"其余条件不变，只改成 {other} 呢？"]
                gold=[sum(trace),sum(reference(seq,frames,other))]
            elif kind=="missing":
                prompts=[question.replace(f"{frames} 个页框，","")+"。缺页几次？"]
                gold="frames"
            else:
                prompts=[question+"。计算缺页次数。","再出一道同类练习题考我，先不公布答案。","<submit>"]
                gold=i%2==0
            result.append((kind,prompts,gold))
    return result


def baseline(client, arm, q, history, kind):
    ctx=search(q)
    system=("你是操作系统助教。根据给出的讲义和问题自行求解。只输出一个 JSON 对象，不要代码围栏。"
            '格式 {"value":整数,"source":"一个最相关的讲义标题","answer":"简短解释"}。'
            "概念题给出依据标题和解释。计算题 value 是缺页总数，找错题 value 是首个错误步骤编号，从1开始。"
            "无法判断用 null。讲义："+json.dumps(ctx,ensure_ascii=False))
    msgs=[{"role":"system","content":system}]+(history if arm=="B" else [])+[{"role":"user","content":q}]
    res=client.post("https://api.deepseek.com/chat/completions",
        headers={"Authorization":"Bearer "+os.environ["DEEPSEEK_API_KEY"]},
        json={"model":"deepseek-flash","thinking":{"type":"disabled"},"messages":msgs,
              "response_format":{"type":"json_object"},"temperature":0,"max_tokens":768})
    res.raise_for_status()
    obj=res.json()
    meter(obj.get("usage",{}))
    text=obj["choices"][0]["message"]["content"]
    history.extend([msgs[-1],{"role":"assistant","content":text}])
    answer=json.loads(text)
    if kind=="concept":
        return answer.get("source") if answer.get("source") in [x["title"] for x in ctx] else None
    return answer.get("value")


def measure(arg):
    from metering import usage
    arm,index=arg
    kind,prompts,gold=cases()[index]
    stats={"calls":0,"input":0,"output":0}
    usage.set(stats)
    record=dict(arm=arm,id=index+1,kind=kind,gold=gold,passed=False,stats=stats,values=[],events=[])
    state,history={},[]
    t=time.perf_counter()
    try:
        with httpx.Client(timeout=20) as client:
            for q in prompts:
                if arm!="C":
                    value=baseline(client,arm,q,history,kind)
                else:
                    if q=="<submit>":
                        quiz=state["exercise"]
                        q=str(quiz["refs"][0 if quiz["policy"]=="FIFO" else 1] if gold else 0)
                    state,out=run(q,state)
                    record["events"].append(out["events"])
                    if out["status"]=="partial":
                        raise RuntimeError("partial")
                    if kind=="concept":
                        used=[n["title"] for n in out["sources"] if "["+n["id"]+"]" in out["answer"]]
                        record["grounding"]=out.get("grounding","extract")
                        value=used[0] if used else None
                    elif kind=="error":
                        value=out.get("error_step")
                    elif kind=="missing":
                        value="frames" if "页框数" in out["answer"] and not out["runs"] else None
                    elif kind=="quiz":
                        value=out.get("graded",{}).get("correct") if len(record["values"])==2 else out["status"]
                        if len(record["values"])==1 and (out["runs"] or "exercise" not in state):
                            raise RuntimeError("no quiz")
                    else:
                        value=out["runs"][0]["faults"]
                record["values"].append(value)
        observed=record["values"] if kind=="follow" else record["values"][-1]
        record["passed"]=observed==gold and (kind!="quiz" or record["values"][:2]==["ok","waiting"])
    except Exception as exc:
        record["error"]=type(exc).__name__
        if isinstance(exc,httpx.HTTPStatusError):
            record["http"]=exc.response.status_code
    record["ms"]=round((time.perf_counter()-t)*1000)
    return record


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--paid",action="store_true")
    parser.add_argument("--out",default="results.jsonl")
    opts=parser.parse_args()
    if not opts.paid:
        print("Use --paid for 144 paid task executions.")
        raise SystemExit()
    os.environ.update(HAI_DENSE="1",DEEPSEEK_MODEL="deepseek-flash")
    if not os.getenv("DEEPSEEK_API_KEY"):
        os.environ["DEEPSEEK_API_KEY"]=getpass.getpass("DeepSeek key: ").strip()
    if not os.environ["DEEPSEEK_API_KEY"]:
        raise SystemExit("Key missing")
    encoder()
    jobs=[(a,i) for i in range(60) for a in ("ABC" if i<42 else "C")]
    with Path(opts.out).open("x",encoding="utf8") as f, ThreadPoolExecutor(max_workers=5) as pool:
        for j,r in enumerate(pool.map(measure,jobs),1):
            f.write(json.dumps(r,ensure_ascii=False)+"\n")
            f.flush()
            if j%12==0:
                print("completed",j,flush=True)
