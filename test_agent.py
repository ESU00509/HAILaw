import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app import app
from agent import run


class AgentTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,HAI_DENSE="0",HAI_DB=str(Path(temp.name)/"test.db"),HAI_API_KEY="",DEEPSEEK_API_KEY="")
        env.start()
        self.addCleanup(env.stop)
        self.client=TestClient(app)
        self.addCleanup(self.client.close)
        self.path="/api/threads/"+self.client.post("/api/threads").json()["id"]

    def submit(self,text,key=None):
        return self.client.post(self.path+"/turns",json={"request_id":key or str(uuid4()),"message":text})

    def test_examples(self):
        for line in Path("evals/dev_examples.jsonl").read_text(encoding="utf-8").splitlines():
            case=json.loads(line)
            state={}
            records=[]
            for question in case["turns"]:
                state,out=run(question,state)
                records.append(out)
            r=out["runs"][0]
            fields={"first_error":out.get("error_step"),"evicted":r["trace"][-1]["evicted"],
                    "faults":r["faults"],"ask_for_steps":"请补充每一步" in out["answer"]}
            if len(records)==3:
                fields.update(clarify="frames" if "页框数" in records[0]["answer"] else None,
                              fifo_faults=records[1]["runs"][0]["faults"],
                              lru_faults=r["faults"],lru_last_victim=fields["evicted"])
                self.assertEqual(r["policy"],"LRU")
            for k,v in case["expect"].items():
                self.assertEqual(fields[k],v,case["id"])

    def test_grade_once(self):
        quiz=self.submit("考我").json()
        self.assertFalse(quiz["runs"])
        page=quiz["answer"].split("[")[1].split(",")[0]
        key=str(uuid4())
        first=self.submit(page,key).json()
        self.assertEqual(first["correct"],1)
        self.assertEqual(first,self.submit(page,key).json())
        self.assertEqual(self.submit("不同",key).status_code,409)
        self.assertEqual(len(self.client.get(self.path).json()["turns"]),2)

    def test_invalid(self):
        self.assertEqual(self.submit("FIFO，0 个框，访问 1 2").status_code,422)
        self.assertEqual(self.client.get(self.path).json()["turns"],[])

    def test_compare(self):
        _,out=run("比较 FIFO 和 LRU，3 个框，访问 1 2 3 4 1 2 5 1 2 3 4 5",{})
        self.assertEqual([r["faults"] for r in out["runs"]],[9,10])

    def test_model_protocol(self):
        def choose(messages):
            if len(messages)==2:
                return {"tool_calls":[{"id":"t1","type":"function","function":{
                    "name":"simulate_paging","arguments":json.dumps({"frames":2,"refs":[1,2,1,3],"policy":"FIFO"})}}]}
            self.assertEqual(messages[-1]["tool_call_id"],"t1")
            self.assertIn("淘汰页 1",messages[-1]["content"])
            return {"content":"模型猜错的数字 999"}
        with patch.dict(os.environ,HAI_API_KEY="fake",HAI_MODEL="fake"), patch("agent.request_model",side_effect=choose):
            r=self.submit("计算").json()
            self.assertEqual(r["mode"],"model")
            self.assertNotIn("999",r["answer"])

    def test_model_down(self):
        with patch.dict(os.environ,HAI_API_KEY="fake",HAI_MODEL="fake"), patch("agent.request_model",side_effect=httpx.ReadTimeout("timeout")):
            self.assertEqual(self.submit("计算").status_code,502)
            self.assertFalse(self.client.get(self.path).json()["turns"])

    def test_partial(self):
        _,out=run("FIFO，2 个框，访问 1 2 1 3，最后淘汰 2",{})
        self.assertIn("未全部核对",out["answer"])
        self.assertNotIn("首次",out["answer"])

    def test_repair_once(self):
        def tool(args):
            return {"tool_calls":[{"id":"fix","type":"function","function":{
                "name":"simulate_paging","arguments":json.dumps(args)}}]}
        bad=tool({"frames":0})
        good=tool({"policy":"FIFO","frames":2,"refs":[1,2]})
        with patch.dict(os.environ,HAI_API_KEY="fake",HAI_MODEL="fake"), patch(
                "agent.request_model",side_effect=[bad,good,{"content":"DONE"},bad,bad]):
            r=self.submit("FIFO 两框，访问 1 2").json()
            self.assertEqual(r["repairs"],1)
            self.assertEqual(r["model_calls"],3)
            self.assertEqual(r["runs"][0]["faults"],2)
            self.assertEqual(self.submit("错误").status_code,422)

    def test_partial_failure(self):
        ok={"tool_calls":[{"id":"x","type":"function","function":{
            "name":"search_notes","arguments":json.dumps({"query":"FIFO"})}}]}
        with patch.dict(os.environ,HAI_API_KEY="fake",HAI_MODEL="fake"), patch(
                "agent.request_model",side_effect=[ok,httpx.ReadTimeout("timeout")]):
            r=self.submit("FIFO").json()
            self.assertEqual(r["status"],"partial")
            self.assertEqual(r["sources"][0]["title"],"FIFO")
