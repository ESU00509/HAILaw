"""Deterministic tools. All student answers and simulator output stay on the server."""
from knowledge import NOTES, search
import re
import random
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt
from scheduling import Schedule, cpu_tool
from paging import simulate, first_error


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Solve(Params):
    """计算页面置换或核对学生答案。只传用户明确给出的新字段，其余从当前题恢复。"""
    policy: Literal["FIFO", "LRU"] | None = None
    frames: int | None = Field(None, ge=1, le=16)
    refs: list[StrictInt] | None = Field(None, min_length=1, max_length=100)
    victim: int | None = Field(None, description="学生声称最后一步淘汰的页")
    faults: int | None = Field(None, description="学生声称的总缺页次数")
    prefix: list[bool] | None = Field(None, max_length=100, description="学生从第一步开始给出的缺页(true)与命中(false)序列")
    compare: bool = False


class Search(Params):
    """查询课程讲义中的定义、规则、依据。"""
    query: str = Field(min_length=1, max_length=300)


class Practice(Params):
    """应学生要求出一道不公开答案的变式题。"""


class Grade(Params):
    """学生回答当前练习，给出最后淘汰页号。"""
    page: int = Field(ge=0, le=9999)


class Clarify(Params):
    """缺少明确可执行的任务时请求补充。"""


TOOLS = {"schedule_cpu": Schedule, "simulate_paging": Solve, "search_notes": Search, "make_exercise": Practice,
         "grade_exercise": Grade, "clarify": Clarify}


def solve(state, params, out):
    args = params.model_dump(exclude_none=True)
    if any(p > 9999 or p < 0 for p in args.get("refs", [])):
        raise ValueError("页号范围为 0–9999")
    task = state.setdefault("task", {})
    if "refs" in args and "refs" in task:
        task.clear()
    elif any(k in args and task.get(k, args[k]) != args[k] for k in ("frames", "policy")):
        for key in ("victim", "prefix", "faults"):
            task.pop(key, None)
    if task.get("compare") and "policy" not in args and not args["compare"] and "policy" not in task:
        args["compare"]=True
    task.update(args)
    missing = [v for k,v in (("policy","算法 FIFO 或 LRU"), ("frames","页框数"), ("refs","访问序列"))
               if k not in task and not (k == "policy" and args["compare"])]
    if missing:
        out["status"] = "waiting"
        return "请补充" + "、".join(missing) + "。目前仅支持初始为空的页框。"
    task.setdefault("policy", "FIFO")
    policies = [task["policy"]]
    if args["compare"]:
        policies.append("LRU" if policies[0] == "FIFO" else "FIFO")
    out["runs"] = [simulate(task["refs"], task["frames"], p) for p in policies]
    run = out["runs"][0]
    lines = []
    for r in out["runs"]:
        last = r["trace"][-1]["evicted"]
        action = f"淘汰页 {last}" if last is not None else "无需淘汰"
        lines.append(f"{r['policy']} 共缺页 {r['faults']} 次，最后一步{action}。")
    err = None
    prefix = [{"fault": f} for f in task.get("prefix", [])]
    if prefix:
        err = first_error(run, prefix).get("step")
        if err:
            actual = "缺页" if run["trace"][err-1]["fault"] else "命中"
            lines.append(f"第 {err} 步首次不一致，正确结果是{actual}。")
    if "victim" in task and not err:
        row = run["trace"][-1]
        if row["evicted"] != task["victim"]:
            err = row["step"]
            label = "首次不一致" if len(prefix) >= err-1 else "淘汰结果不一致，前面步骤未全部核对"
            lines.append(f"第 {err} 步{label}。")
        else:
            lines.append("最后淘汰页与你的答案一致。")
    if "faults" in task:
        lines.append("总次数一致。" if task["faults"] == run["faults"] else "总次数不一致。")
        if not prefix:
            lines.append("仅凭总数无法定位首错，请补充每一步的缺页或命中记录。")
    if prefix or "victim" in task or "faults" in task:
        out["events"].append("check_steps")
    if err or ("faults" in task and task["faults"] != run["faults"]):
        out["mistake"] = dict(policy=policies[0],frames=task["frames"],refs=task["refs"],step=err,submitted={k:task[k] for k in ("faults","victim","prefix") if k in task},expected=run["faults"])
    if err:
        out["error_step"] = err
        state["weak_point"] = policies[0]
        if err > 1:
            lines.append(f"操作前淘汰顺序为 {run['trace'][err-2]['eviction_order']}，队首优先。")
    state["last_topic"] = " ".join(policies)
    out["sources"] = search(state["last_topic"])
    out["events"].append("search_notes")
    return "\n".join(lines + [s["text"] for s in out["sources"]])


def execute_tool(state, name, params, out):
    out["events"].append(name)
    if name == "schedule_cpu":
        result = cpu_tool(state, params, out)
        if out["status"] != "waiting":
            out["sources"] = search(state["last_topic"])
            out["events"].append("search_notes")
        return result
    if name == "simulate_paging":
        return solve(state, params, out)
    if name == "search_notes":
        notes = search(params.query)
        if not notes and re.search("讲义|依据|刚才",params.query):
            notes = search(state.get("last_topic",""))
        out["sources"] = notes
        if notes:
            state["last_topic"] = notes[0]["title"]
        return "\n".join(f"[{n['id']}] {n['title']} · {n['text']}" for n in notes) or "当前讲义没有匹配证据，请补充课程关键词。"
    if name == "make_exercise":
        if not state.get("exercise"):
            a,b,c = random.sample(range(1,10),3)
            policy = state.get("focus") or state.get("weak_point") or state.get("task",{}).get("policy","FIFO")
            state["exercise"] = {"policy":policy,"refs":[a,b,a,c],"frames":2}
        q = state["exercise"]
        out["status"] = "waiting"
        return f"{q['policy']}，两个空页框，依次访问 {q['refs']}。最后一步淘汰哪一页？请直接回复页号。"
    if name == "grade_exercise" and state.get("exercise"):
        q = state.pop("exercise")
        run = simulate(**q)
        out["runs"] = [run]
        target = run["trace"][-1]["evicted"]
        correct = params.page == target
        state["attempts"] = state.get("attempts",0)+1
        state["correct"] = state.get("correct",0)+int(correct)
        out["graded"] = {"correct":correct, "policy":q["policy"], "review_id":state.pop("review_id",None)}
        if not correct:
            out["mistake"] = dict(**q,step=len(q["refs"]),submitted={"victim":params.page},expected=run["faults"])
            state["weak_point"] = q["policy"]
        else:
            state.pop("weak_point", None)
        out["sources"] = search(q["policy"])
        return ("答对了。" if correct else "再看看第 3 步。") + f"应淘汰页 {target}。" + NOTES[q["policy"]]
    out["status"] = "waiting"
    return "请提供 FIFO 或 LRU、初始为空的页框数和访问序列，或询问课程概念。"
