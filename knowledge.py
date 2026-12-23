"""Local Markdown index. BM25 always works; opt into local-only BGE-M3 with HAI_DENSE=1."""
import hashlib
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).parent / "notes"
ALIASES = {"先进先出":"FIFO","最近最少":"LRU","最久未":"LRU","先来先服务":"FCFS",
           "短作业":"SJF","异常":"Belady","周转时间":"周转时间","等待时间":"等待时间",
           "调页":"缺页","快表":"TLB","时间片":"RR","死锁":"死锁","页表":"页表"}
LOCK = Lock()


def read_docs():
    docs=[]
    for path in sorted(ROOT.glob("*.md")):
        data=path.read_text(encoding="utf-8-sig")
        for m in re.finditer(r"^# (.+)\n([\s\S]*?)(?=^# |\Z)", data, re.M):
            title, text=m.group(1).strip(),m.group(2).strip()
            for off in range(0, len(text), 400):
                piece=text[off:off+450]
                docs.append(dict(title=title,text=piece,source=path.name,
                    line=data[:m.start()].count("\n")+1,
                    id=hashlib.sha256((path.name+title+piece+str(off)).encode()).hexdigest()[:12]))
                if off+450>=len(text):
                    break
    return docs


def tokens(text):
    for w in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+",text.lower()):
        if w.isascii():
            yield w
        else:
            yield from (w[i:i+2] for i in range(len(w)-1))


DOCS=read_docs()
BAGS=[Counter(tokens(d["title"]+" "+d["title"]+" "+d["text"])) for d in DOCS]
DF=Counter(term for b in BAGS for term in b)
AVG=sum(sum(b.values()) for b in BAGS)/max(1,len(BAGS))
NOTES={d["title"]:d["text"] for d in DOCS}


def lexical(q):
    terms=set(tokens(q))
    scores=[]
    for b in BAGS:
        length=sum(b.values())
        scores.append(sum(math.log(1+(len(BAGS)-DF[t]+.5)/(DF[t]+.5))*b[t]*2.2/
                          (b[t]+1.2*(.25+.75*length/AVG)) for t in terms if b[t]))
    return scores


@lru_cache(maxsize=1)
def encoder():
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(4)
    model=SentenceTransformer("BAAI/bge-m3",device="cpu",local_files_only=True)
    docs=model.encode([d["title"]+"\n"+d["text"] for d in DOCS],normalize_embeddings=True,
                      show_progress_bar=False)
    return model,docs


@lru_cache(maxsize=256)
def dense(q):
    with LOCK:
        model,mat=encoder()
        return (mat @ model.encode([q],normalize_embeddings=True,show_progress_bar=False)[0]).tolist()


def search(query, mode=None, limit=3):
    q=query.strip()
    if not q or not DOCS:
        return []
    mode=mode or ("hybrid" if os.getenv("HAI_DENSE")=="1" else "bm25")
    bm=lexical(q)
    vec=dense(q) if mode in ("hybrid","dense") else [0.0]*len(DOCS)
    ranks=Counter()
    for values in ([bm,vec] if mode=="hybrid" else [vec if mode=="dense" else bm]):
        for rank,i in enumerate(sorted(range(len(DOCS)),key=values.__getitem__,reverse=True)[:10],1):
            if values[i]>0:
                ranks[i]+=1/(60+rank)
    hits=[]
    for i,d in enumerate(DOCS):
        title=d["title"]
        explicit=title.lower() in q.lower() or any(alias in q and tag==title for alias,tag in ALIASES.items())
        if not explicit and (bm[i]<1.8 and vec[i]<.54):
            continue
        if not explicit and q in NOTES:
            continue
        score=ranks[i]+(.05 if explicit else 0)
        if score:
            hits.append(dict(**d,score=round(score,6),bm25=round(bm[i],3),cosine=round(vec[i],4),mode=mode))
    return sorted(hits,key=lambda d:-d["score"])[:limit]
