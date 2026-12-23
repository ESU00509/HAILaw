import io
import os
import struct
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from fastapi.testclient import TestClient
from app import app
from materials import parse


class Intake(unittest.TestCase):
    def test_ooxml_order(self):
        output = io.BytesIO()
        with ZipFile(output, "w") as z:
            z.writestr(
                "ppt/slides/slide10.xml",
                "<a><p><t>物价指数衡量价格水平变化。</t></p></a>",
            )
            z.writestr(
                "ppt/slides/slide2.xml",
                "<a><p><t>市场均衡是需求量等于供给量。</t></p></a>",
            )
        pages, _ = parse(output.getvalue(), "test.pptx")
        self.assertEqual(len(pages), 2)
        self.assertTrue(pages[0]["text"].startswith("市场均衡"))

    def test_legacy_stream(self):
        text = "加速度是速度变化量与时间之比。"
        data = text.encode("utf-16le")
        with patch("materials.olefile.OleFileIO") as mock:
            mock.return_value.__enter__.return_value.openstream.return_value = (
                io.BytesIO(struct.pack("<HHI", 0, 4000, len(data)) + data)
            )
            self.assertEqual(parse(b"x", "sample.ppt")[0][0]["text"], text)

    def test_empty(self):
        with self.assertRaises(ValueError):
            parse(b"", "sample.txt")


class Courses(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(
            os.environ,
            HAI_DB=str(Path(tmp.name) / "test.db"),
            HAI_DENSE="0",
            DEEPSEEK_API_KEY="",
            HAI_API_KEY="",
        )
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.root = "/api/courses"
        self.client.get(self.root)
        self.url = self.create("经济学")
        self.doc = "需求定律是商品价格上升时需求量通常下降。机会成本是放弃的最佳替代选择的价值。边际成本是每多生产一件产品增加的成本。"

    def create(self, name):
        data = dict(
            name=name, exam_date=str(date.today() + timedelta(days=6)), minutes=45
        )
        return self.root + "/" + self.client.post(self.root, json=data).json()["id"]

    def upload(self):
        return self.client.post(
            self.url + "/upload",
            data={"kind": "教材"},
            files={"file": ("单元一.txt", self.doc.encode())},
        )

    def act(self, op, **kw):
        res = self.client.post(self.url + "/action", json=dict(op=op, **kw))
        self.assertEqual(res.status_code, 200, res.text[:150])
        return res.json()

    def test_local_consent(self):
        with (
            patch.dict(os.environ, DEEPSEEK_API_KEY="fake"),
            patch("study.complete") as ask,
        ):
            c = self.upload().json()
            self.assertEqual(len(c["plan"]), 7)
            self.assertEqual(c["plan"][-1]["goal"], "模拟考试与订正")
            self.assertEqual(self.upload().status_code, 409)
            response = self.act("ask", text="什么是机会成本")["chat"][0]
            self.assertIn("机会成本", response["answer"])
            self.assertEqual(response["sources"], [c["parts"][0]["id"]])
            self.act("exam")
            ask.assert_not_called()

    def test_course_isolation(self):
        self.upload()
        with TestClient(app) as other:
            self.assertEqual(other.get(self.root).json()["courses"], [])
            self.assertEqual(other.get(self.url).status_code, 404)
            self.assertEqual(other.delete(self.url).status_code, 200)
        self.assertEqual(len(self.client.get(self.url).json()["docs"]), 1)
        self.url = self.create("高等数学")
        self.assertFalse(self.act("ask", text="什么是机会成本")["chat"][0]["sources"])

    def test_exam_and_retries(self):
        self.upload()
        exam = self.act("exam", count=2)["papers"][0]
        self.assertEqual(len(exam["questions"]), 2)
        self.assertNotIn("answer", exam["questions"][0])
        args = dict(target=exam["id"], answers=["错误", "错误"])
        d = self.act("submit", **args)
        self.assertEqual(len(d["errors"]), 2)
        self.assertEqual(d["errors"], self.act("submit", **args)["errors"])
        error = d["errors"][0]
        for step, days in enumerate([3, 7, 7], 1):
            review = self.act("review", target=error["id"])["papers"][0]
            stem = review["questions"][0]["stem"]
            answer = next(
                t
                for t in ("机会成本", "需求定律", "边际成本")
                if stem.split("：", 1)[1].replace("______", t) in self.doc
            )
            error = self.act("submit", target=review["id"], answers=[answer])["errors"][
                0
            ]
            self.assertEqual(error["streak"], step)
            self.assertEqual(error["due"], str(date.today() + timedelta(days=days)))
        self.assertTrue(error["mastered"])

    def test_model_grading_and_fallback(self):
        cid = self.upload().json()["parts"][0]["id"]
        with (
            patch.dict(os.environ, DEEPSEEK_API_KEY="fake"),
            patch("study.complete") as generate,
        ):
            self.act("ai")
            generate.return_value = dict(answer="没有依据", ids=["invalid"])
            self.assertEqual(
                self.act("ask", text="机会成本")["chat"][0]["mode"], "原文摘录"
            )
            generate.return_value = dict(
                questions=[
                    dict(
                        source=cid,
                        kind="简答",
                        stem="解释机会成本",
                        answer="放弃的最佳替代选项的价值",
                        explain="教材",
                        rubric=["最佳替代"],
                    )
                ]
            )
            paper = self.act("practice", count=1)["papers"][0]
            generate.return_value = {}
            c = self.act("submit", target=paper["id"], answers=["放弃的收益"])
            self.assertFalse(c["errors"])
            self.assertIsNone(c["papers"][0]["questions"][0]["points"])
            self.assertEqual(
                len(self.act("manual", target=paper["id"], correct=False)["errors"]), 1
            )

    def test_remove(self):
        c = self.upload().json()
        self.act("practice")
        cleaned = self.act("remove", target=c["docs"][0]["id"])
        self.assertFalse(cleaned["papers"] or cleaned["parts"])
        self.client.delete(self.url)
        self.assertEqual(self.client.get(self.url).status_code, 404)
