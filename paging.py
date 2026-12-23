"""HAI 的候选工具原型。只用标准库，不会发出网络请求。"""
from collections import deque
from itertools import product

def simulate(refs, frames, policy="FIFO"):
    """从空内存开始。轨迹按物理槽编号排列，不代表淘汰优先级。"""
    if type(frames) is not int or not 1 <= frames <= 16:
        raise ValueError("页框数必须是 1..16 的整数")
    if policy not in ("FIFO", "LRU"):
        raise ValueError("仅支持 FIFO、LRU")
    if not isinstance(refs, (list, tuple)) or not 1 <= len(refs) <= 100:
        raise ValueError("访问序列长度应为 1..100")
    if any(type(p) is not int or not 0 <= p <= 9999 for p in refs):
        raise ValueError("页号必须是 0..9999 的整数")
    order = deque()
    slots = [None]*frames
    trace = []
    faults = 0
    for i, page in enumerate(refs, 1):
        missed = page not in order
        victim = None
        if missed:
            faults += 1
            if len(order) == frames:
                victim = order.popleft()
            slots[slots.index(victim)] = page
            order.append(page)
        elif policy == "LRU":
            order.remove(page)
            order.append(page)
        trace.append(dict(step=i, page=page, fault=missed, evicted=victim,
                          slots=slots.copy(), eviction_order=list(order), faults=faults))
    return dict(policy=policy, frames=frames, faults=faults, trace=trace)

def first_error(result, submitted):
    """核对连续前缀的学生作答。缺页、淘汰页、驻留页集合均可单独提交。"""
    if not isinstance(submitted,list) or not 1 <= len(submitted) <= len(result["trace"]):
        raise ValueError("请提交从第 1 步起的非空轨迹前缀")
    for i, ans in enumerate(submitted,1):
        if not isinstance(ans,dict) or not ans or not set(ans) <= {"fault","evicted","resident"}:
            raise ValueError("每步必须给出 fault、evicted、resident 中的至少一项")
        row = result["trace"][i-1]
        for k,v in ans.items():
            if k=="resident":
                if not isinstance(v,list) or any(type(x) is not int for x in v) or len(v)!=len(set(v)):
                    raise ValueError("resident 必须是无重复整数列表")
                expected = sorted(p for p in row["slots"] if p is not None)
                v = sorted(v)
            else:
                if (k=="fault" and type(v) is not bool) or (k=="evicted" and v is not None and type(v) is not int):
                    raise ValueError("fault 为布尔值，evicted 为整数或空")
                expected = row[k]
            if expected != v:
                return dict(step=i, field=k, submitted=v, expected=expected,
                            prior_order=result["trace"][i-2]["eviction_order"] if i>1 else [])
    return dict(checked=len(submitted), mismatch=None)

def find_counterexample():
    """在有界搜索空间内找出两种算法首次能观察到不同淘汰页的短序列。"""
    for n in range(1,6):
        for refs in product(range(1,4), repeat=n):
            f,l = [simulate(refs,2,alg)["trace"][-1] for alg in ("FIFO","LRU")]
            if f["evicted"]!=l["evicted"]:
                return list(refs),f["evicted"],l["evicted"]
    return None

if __name__=="__main__":
    refs=[1,2,3,4,1,2,5,1,2,3,4,5]
    print("相同访问序列",refs,"，初始页框均为空")
    for alg in ("FIFO","LRU"):
        for n in (3,4):
            print(f"{alg}，{n} 个页框，缺页 {simulate(refs,n,alg)['faults']} 次")
    seq,f,l=find_counterexample()
    print("短反例",seq,"，2 个页框，最后一步 FIFO 淘汰",f,"，LRU 淘汰",l)
    sample=[{"fault":True},{"fault":True},{"fault":False},{"evicted":2}]
    print("如果学生用 FIFO 却在最后一步淘汰 2：",first_error(simulate([1,2,1,3],2),sample))
