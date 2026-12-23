"""Opt-in smoke test. Uses a hidden prompt and synthetic OS exercises only."""
import os
import getpass
import httpx
from agent import run


def main():
    if not os.getenv("DEEPSEEK_API_KEY"):
        os.environ["DEEPSEEK_API_KEY"] = getpass.getpass("DeepSeek API Key: ").strip()
    if not os.environ["DEEPSEEK_API_KEY"]:
        raise SystemExit("Missing key")
    cases = [
        ("FIFO，两个空框，访问 1 2 1 3，前三步缺页、缺页、命中，最后淘汰了 2，哪里错了？",
         lambda r: r.get("error_step")==4 and r["runs"][0]["trace"][-1]["evicted"]==1),
        ("换成 LRU 呢？", lambda r: r["runs"][0]["policy"]=="LRU" and r["runs"][0]["trace"][-1]["evicted"]==2),
        ("比较 FCFS 和 SJF，进程为 P1(0,6) P2(1,4) P3(2,1)，分别给出平均等待时间。",
         lambda r: [round(x["mean_wait"],3) for x in r["runs"]]==[4.333,3.333]),
    ]
    state={}
    for i,(q,check) in enumerate(cases,1):
        try:
            state,r=run(q,state)
            passed=r["status"]=="ok" and r["mode"]=="model" and check(r)
            print(i, "PASS" if passed else "FAIL",r["events"],r.get("model_calls"),
                  r.get("prompt_tokens"),r.get("completion_tokens"),r["elapsed_ms"],flush=True)
            if not passed:
                raise SystemExit(1)
        except httpx.HTTPStatusError as exc:
            raise SystemExit(f"HTTP {exc.response.status_code}") from None
        except Exception as exc:
            raise SystemExit(f"Case {i}: {type(exc).__name__}") from None


if __name__=="__main__":
    main()
