"""Paid follow-up only. A separate, temporary profile exercises the real HTTP handlers."""
import getpass
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from app import app
from benchmark import measure
from knowledge import encoder
from metering import usage


def memory_check():
    stats = dict(calls=0,input=0,output=0)
    usage.set(stats)
    from uuid import uuid4
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,HAI_DB=str(Path(folder)/"temp.db")), TestClient(app) as client:
        def thread():
            return "/api/threads/"+client.post("/api/threads").json()["id"]

        def send(url,q):
            res=client.post(url+"/turns", json=dict(request_id=str(uuid4()),message=q))
            res.raise_for_status()
            return res.json()

        initial=send(thread(),"LRU，2 个空页框，访问 1 2 1 3，前三步缺页、缺页、命中，我最后淘汰了 1。请找错。")
        profile=client.get("/api/memory").json()
        assert profile["focus"]=="LRU" and initial["error_step"]==4
        fresh=thread()
        quiz=send(fresh,"按我之前容易做错的规则，出一道题考我。")
        assert "LRU" in quiz["answer"] and "make_exercise" in quiz["events"]
        grade=send(fresh,"0")
        assert grade["graded"]["correct"] is False
        item=profile["items"][0]["id"]
        review=client.post(fresh+"/review/"+item).json()
        correct=review["answer"].split("[")[1].split(",")[1].strip()
        assert send(fresh,correct)["graded"]["correct"]
        assert any(i["status"]=="done" and i["id"]==item for i in client.get("/api/memory").json()["items"])
        return dict(passed=True,stats=stats,events=[initial["events"],quiz["events"],grade["events"]])


if __name__=="__main__":
    os.environ.update(HAI_DENSE="1",DEEPSEEK_MODEL="deepseek-flash")
    if not os.getenv("DEEPSEEK_API_KEY"):
        os.environ["DEEPSEEK_API_KEY"]=getpass.getpass("DeepSeek key: ").strip()
    if not os.environ["DEEPSEEK_API_KEY"]:
        raise SystemExit("Key missing")
    encoder()
    with Path("recheck.jsonl").open("x",encoding="utf8") as f:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for r in pool.map(measure,[("C",i) for i in range(51,60)]):
                f.write(json.dumps(r)+"\n")
                f.flush()
        try:
            info=memory_check()
        except Exception as e:
            info=dict(passed=False,error=type(e).__name__,stats=usage.get())
        f.write(json.dumps(dict(kind="memory",**info))+"\n")
        print("memory",info["passed"])
