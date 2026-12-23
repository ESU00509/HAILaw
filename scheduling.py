"""Single CPU, no preemption. Ties use arrival time then input order."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,11}$")
    arrival: int = Field(ge=0, le=10000)
    burst: int = Field(ge=1, le=10000)


class Schedule(BaseModel):
    """非抢占式 CPU 调度。每个进程有 name、arrival 到达时刻和 burst 运行时间。对比时 policy 选 BOTH。追问时可省略 jobs。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    policy: Literal["FCFS", "SJF", "BOTH"] | None = None
    jobs: list[Job] | None = Field(None, min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique(self):
        if self.jobs and len({j.name for j in self.jobs}) != len(self.jobs):
            raise ValueError("进程名需要唯一")
        return self


def schedule(jobs, policy):
    pending = list(enumerate(jobs))
    now = 0
    spans, rows = [], []
    while pending:
        ready = [(i, j) for i, j in pending if j.arrival <= now]
        if not ready:
            start = min(j.arrival for _, j in pending)
            spans.append(dict(name=None, start=now, end=start))
            now = start
            continue
        def priority(pair):
            i, j = pair
            return (j.burst if policy == "SJF" else 0, j.arrival, i)
        i, j = min(ready, key=priority)
        pending.remove((i, j))
        end = now + j.burst
        spans.append(dict(name=j.name, start=now, end=end))
        rows.append(dict(**j.model_dump(), start=now, end=end, wait=now-j.arrival,
                         turnaround=end-j.arrival))
        now = end
    return dict(kind="cpu", policy=policy, spans=spans, rows=rows,
                mean_wait=sum(r["wait"] for r in rows)/len(rows),
                mean_turnaround=sum(r["turnaround"] for r in rows)/len(rows))


def cpu_tool(state, params, out):
    if params.jobs:
        state["cpu"] = {"jobs": [j.model_dump() for j in params.jobs],
                        "policy": params.policy or (state.get("cpu",{}).get("policy") if not state.get("cpu",{}).get("jobs") else None)}
    current = state.setdefault("cpu", {})
    if params.policy:
        current["policy"] = params.policy
    if not current.get("jobs") or not current.get("policy"):
        out["status"] = "waiting"
        return "请给出调度策略 FCFS 或 SJF，以及每个进程的到达和运行时间，例如 P1(0,6) P2(1,3)。"
    jobs = [Job(**j) for j in current["jobs"]]
    policies = ["FCFS","SJF"] if current["policy"] == "BOTH" else [current["policy"]]
    out["runs"] = [schedule(jobs, p) for p in policies]
    state["last_topic"] = " ".join(policies)
    lines = []
    for r in out["runs"]:
        order = " → ".join(j["name"] for j in r["rows"])
        lines.append(f"{r['policy']}　{order}\n平均等待 {r['mean_wait']:.2f}，平均周转 {r['mean_turnaround']:.2f}。")
    return "\n".join(lines)
