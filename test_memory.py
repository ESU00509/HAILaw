import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from app import app


class MemoryTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,HAI_DB=str(Path(temp.name)/"test.db"),HAI_API_KEY="",
                       DEEPSEEK_API_KEY="",HAI_DENSE="0")
        env.start()
        self.addCleanup(env.stop)
        self.client=TestClient(app)
        self.addCleanup(self.client.close)
        self.new()

    def new(self):
        self.url="/api/threads/"+self.client.post("/api/threads").json()["id"]

    def ask(self,text,key=None):
        response=self.client.post(self.url+"/turns",json={"message":text,"request_id":key or str(uuid4())})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def book(self):
        return self.client.get("/api/memory").json()

    def mistake(self):
        key=str(uuid4())
        for _ in range(2):
            self.ask("LRU，2 个空框，访问 1 2 1 3，最后淘汰了 1",key)
        return self.book()["items"][0]

    def test_transfer(self):
        item=self.mistake()
        self.assertEqual(item["failures"],1)
        self.assertEqual(item["task"]["correction"]["evicted"],2)
        self.new()
        self.assertIn("LRU",self.ask("考我")["answer"])
        with patch.dict(os.environ,DEEPSEEK_API_KEY="mock"),patch("agent.request_model") as fn:
            out=self.ask("0")
            fn.assert_not_called()
            self.assertFalse(out["graded"]["correct"])
        self.assertEqual(self.book()["stats"][0]["count"],1)

    def test_review(self):
        item=self.mistake()
        self.new()
        path=self.url+"/review/"+item["id"]
        question=self.client.post(path).json()["answer"]
        self.assertEqual(self.client.post(path).status_code,409)
        page=question.split("[")[1].split(",")[1].strip()
        self.assertTrue(self.ask(page)["graded"]["correct"])
        self.assertEqual(self.book()["items"][0]["status"],"done")
        self.assertIsNone(self.book()["focus"])
        self.client.post(path)
        self.ask("0")
        self.assertEqual(self.book()["items"][0]["status"],"open")
        self.client.delete("/api/memory/"+item["id"])
        self.assertFalse(self.book()["items"])

    def test_isolation(self):
        item=self.mistake()
        with TestClient(app) as other:
            other.post("/api/threads")
            self.assertFalse(other.get("/api/memory").json()["items"])
            self.assertEqual(other.get(self.url).status_code,404)
            other.delete("/api/memory/"+item["id"])
        self.assertTrue(self.book()["items"])
        self.client.delete("/api/memory")
        self.assertFalse(self.book()["items"])
        self.assertEqual(self.client.get(self.url).status_code,404)

    def test_knowledge(self):
        response=self.client.get("/api/knowledge",params={"q":"快表"}).json()
        self.assertEqual(response["docs"][0]["title"],"TLB")
        self.assertGreater(response["docs"][0]["line"],0)
        self.assertFalse(self.client.get("/api/knowledge",params={"q":"xyzxyz"}).json()["docs"])
        out=self.ask("什么是死锁")
        self.assertIn(out["sources"][0]["id"],out["answer"])
