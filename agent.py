"""One bounded LangGraph turn. Keep computed facts separate from model prose."""
import json
import os
import re
from time import perf_counter
from typing import TypedDict

import httpx
from metering import meter
from langgraph.graph import StateGraph, START, END
from tools_os import TOOLS, execute_tool


class Turn(TypedDict, total=False):
    text: str
    state: dict
    messages: list
    result: dict
    call: dict
    done: bool
    count: int


def online():
    return bool(os.getenv("DEEPSEEK_API_KEY")) or bool(os.getenv("HAI_API_KEY") and os.getenv("HAI_MODEL"))


def local_route(text, state):
    s = text.upper().translate(str.maketrans("一二三四五六七八九两", "1234567892"))
    if state.get("exercise") and (m := re.fullmatch(r"(?:淘汰|页|答案是)?\s*(\d+)[。！]?",s)):
        return "grade_exercise", {"page":int(m[1])}
    if re.search("出.*题|考我|练习|再来.*题", s):
        return "make_exercise", {}
    if re.search("依据|讲义|定义|什么是|规则|BELADY|异常|概念",s):
        return "search_notes", {"query":s}
    jobs = re.findall(r"([A-Z][A-Z0-9_]*)\s*[(（]\s*(\d+)\s*[,，]\s*(\d+)\s*[)）]",s)
    cpu = set(re.findall("FCFS|SJF",s))
    if cpu or jobs:
        return "schedule_cpu", {
            "policy": "BOTH" if len(cpu)==2 else next(iter(cpu),None),
            "jobs": [dict(name=n,arrival=int(a),burst=int(b)) for n,a,b in jobs] or None}
    args = {}
    policies = set(re.findall("FIFO|LRU",s))
    if len(policies)==1:
        args["policy"] = next(iter(policies))
    if len(policies)==2 or re.search("对比|比较|为什么.*算成",s):
        args["compare"]=True
    if m:=re.search(r"(\d+)\s*个?\s*空?(?:页框|框)",s):
        args["frames"]=int(m[1])
    if m:=re.search(r"(?:访问(?:序列)?|序列|^)\s*[为是：:\[]*\s*(\d+(?:[ ,，、]+\d+)+)",s):
        args["refs"]=[int(x) for x in re.findall(r"\d+",m[1])]
    if m:=re.search(r"淘汰[了的页是为 ]*(\d+)",s):
        args["victim"]=int(m[1])
    if m:=re.search(r"(\d+)\s*次缺页",s):
        args["faults"]=int(m[1])
    if re.search(r"(?:缺页|命中)[、，, ]+(?:缺页|命中)|前\d步",s):
        args["prefix"]=[x=="缺页" for x in re.findall("(?<!次)缺页|命中",s)]
    if set(args)=={"policy"} and not state.get("task"):
        return "search_notes", {"query":s}
    return ("simulate_paging",args) if args else ("search_notes",{"query":s[:300]})


def request_model(messages):
    tools=[{"type":"function","function":{"name":name,"description":cls.__doc__,
            "parameters":cls.model_json_schema()}} for name,cls in TOOLS.items()]
    deepseek = os.getenv("DEEPSEEK_API_KEY")
    url = "https://api.deepseek.com" if deepseek else os.getenv("HAI_BASE_URL","https://api.openai.com/v1").rstrip("/")
    model = os.getenv("DEEPSEEK_MODEL","deepseek-flash") if deepseek else os.environ["HAI_MODEL"]
    body = dict(model=model, messages=messages, tools=tools, tool_choice="auto", max_tokens=768)
    if deepseek:
        body.update(thinking={"type":"disabled"}, temperature=0)
    res=httpx.post(url+"/chat/completions",timeout=15,
        headers={"Authorization":"Bearer "+(deepseek or os.environ["HAI_API_KEY"])},
        json=body)
    res.raise_for_status()
    data=res.json()
    meter(data.get("usage",{}))
    msg=data["choices"][0]["message"]
    msg["_usage"]={k:data.get("usage",{}).get(k,0) for k in ("prompt_tokens","completion_tokens")}
    return msg


def start(t):
    state=t["state"]
    prompt=("你是操作系统助教。每轮必须调用工具，不凭空作答。每次只发一个调用。CPU 调度用 schedule_cpu；页面置换用 simulate_paging。没有给页框数也要调用模拟工具，省略缺失参数。用户报错时提取 victim、prefix、faults，不能自行填入正确答案。"
            "概念问答先 search_notes，再仅依据返回片段用一两句话作答，逐句引用方括号内原始片段ID，如 [123456789abc]。无证据则回复 DONE。非概念计算已解决就回复 DONE。计算结果由服务端直接展示。"
            "不要猜测缺失参数。仅当学生明确交卷才评分。初始非空不支持。"
            "同一题追问时只提交变更值，若比较两算法用 compare。当前会话："+json.dumps(state,ensure_ascii=False))
    return {"messages":[{"role":"system","content":prompt},{"role":"user","content":t["text"]}],
            "count":0, "result":{"events":[],"runs":[],"sources":[],"answer":"","status":"ok",
                                "mode":"model" if online() else "local"}}


def decide(t):
    # An unambiguous answer to a pending question must not depend on the router.
    if t["state"].get("exercise") and re.fullmatch(r"[0-9]{1,4}",t["text"].strip()):
        t["result"]["mode"]="direct"
        return {"result":t["result"],"call":{"id":"submit","function":{
            "name":"grade_exercise","arguments":json.dumps({"page":int(t["text"])})}}}
    if not online():
        name,args=local_route(t["text"],t["state"])
        return {"call":{"id":"local","function":{"name":name,"arguments":json.dumps(args)}}}
    try:
        msg=request_model(t["messages"])
    except httpx.HTTPError:
        if not t["result"]["answer"]:
            raise
        out=t["result"]
        out["status"]="partial"
        out["answer"]+="\n后续模型请求失败，仅显示已完成的工具结果。"
        return {"done":True,"result":out}
    usage=msg.pop("_usage",{})
    out=t["result"]
    out["model_calls"]=out.get("model_calls",0)+1
    for k,v in usage.items():
        out[k]=out.get(k,0)+v
    calls=msg.get("tool_calls") or []
    if not calls:
        if not t["result"]["answer"]:
            raise ValueError("模型没有选择工具")
        if out["events"] == ["search_notes"] and out["sources"]:
            answer=(msg.get("content") or "").strip()
            ids=set(re.findall(r"\[([0-9a-f]{12})\]",answer))
            allowed={d["id"] for d in out["sources"]}
            if ids and ids <= allowed and set(re.findall(r"\[([^\]]*)\]",answer))==ids:
                out["answer"]=answer
                out["grounding"]="generated"
            else:
                out["grounding"]="extract"
        return {"done":True, "result":out}
    if len(calls)!=1:
        raise ValueError("仅支持串行工具调用")
    return {"call":calls[0],"result":out}


def act(t):
    out,state=t["result"],t["state"]
    call=t["call"]
    fn=call["function"]
    name=fn["name"]
    try:
        params=TOOLS[name].model_validate_json(fn["arguments"])
    except (ValueError, KeyError):
        if not online() or out.get("repairs") or t["count"] >= 2:
            raise
        out["repairs"] = 1
        out["events"].append("invalid_arguments")
        return {"result":out, "count":t["count"]+1, "done":False,
                "messages":t["messages"]+[{"role":"assistant","content":None,"tool_calls":[call]},
                 {"role":"tool","tool_call_id":call["id"],
                  "content":"工具或参数不符合 schema。只根据学生提供的条件修正一次，不要推测缺失值。"}]}
    signature=name+params.model_dump_json()
    if signature in state.setdefault("_seen",[]):
        return {"done":True}
    state["_seen"].append(signature)
    if name=="grade_exercise" and [int(n) for n in re.findall(r"\d+",t["text"])] != [params.page]:
        raise ValueError("请用数字提交答案")
    if name=="make_exercise" and not re.search("题|考我|练习|再来|quiz",t["text"],re.I):
        raise ValueError("请明确要求出题")
    previous=out["runs"]
    started=perf_counter()
    answer=execute_tool(state,name,params,out)
    out.setdefault("tools",[]).append(dict(name=name, args=params.model_dump(exclude_none=True),
                                          elapsed_ms=round(1000*(perf_counter()-started),2)))
    if previous and out["runs"] is not previous:
        out["runs"]=previous+out["runs"]
    out["answer"]=(out["answer"]+"\n"+answer).strip()
    count=t["count"]+1
    done=not online() or count>=3 or out["status"]=="waiting" or name=="grade_exercise"
    return {"result":out,"state":state,"done":done,"count":count,
            "messages":t["messages"]+[{"role":"assistant","content":None,"tool_calls":[call]},
            {"role":"tool","tool_call_id":call["id"],"content":answer}]}


flow=StateGraph(Turn)
for node in (start,decide,act):
    flow.add_node(node.__name__,node)
flow.add_edge(START,"start")
flow.add_edge("start","decide")
flow.add_conditional_edges("decide",lambda t: END if t.get("done") else "act")
flow.add_conditional_edges("act",lambda t: END if t.get("done") else "decide")
graph=flow.compile()


def run(text, state):
    begin=perf_counter()
    if re.search("初始(?:状态)?(?:为)?非空|初始不为空|初始已有",text):
        raise ValueError("当前仅支持初始为空的页框")
    t=graph.invoke({"text":text,"state":state},{"recursion_limit":10})
    state=t["state"]
    state.pop("_seen",None)
    out=t["result"]
    out.update(elapsed_ms=round(1000*(perf_counter()-begin)),correct=state.get("correct",0),
               attempts=state.get("attempts",0))
    return state,out
