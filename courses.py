"""Browser-scoped learning workspaces with optimistic writes and sealed submissions."""

import hashlib, json, os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Request, Response, UploadFile, File, Form
from pydantic import BaseModel, Field
from typing import Literal
import materials, study
from agent import online


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS courses(
      id TEXT PRIMARY KEY,learner TEXT NOT NULL,name TEXT NOT NULL,
      version INTEGER DEFAULT 1,payload TEXT NOT NULL)""")


def owner(req):
    return req.cookies.get("hai_learner", "")


def load(db, req, cid):
    with db() as c:
        init(c)
        row = c.execute(
            "SELECT version,payload FROM courses WHERE learner=? AND id=?",
            (owner(req), cid),
        ).fetchone()
        if not row:
            raise HTTPException(404, "未找到课程")
        data = json.loads(row[1])
        data["version"] = row[0]
        return data


def save(db, req, d):
    version = d.pop("version")
    with db() as c:
        ok = c.execute(
            """UPDATE courses SET payload=?,version=version+1
            WHERE learner=? AND id=? AND version=?""",
            (json.dumps(d, ensure_ascii=False), owner(req), d["id"], version),
        )
        if not ok.rowcount:
            raise HTTPException(409, "课程已在其他页面更新，请刷新重试")
    d["version"] = version + 1


def view(d):
    papers = []
    for p in d["papers"]:
        if p.get("submitted"):
            papers.append(p)
        else:
            papers.append(
                dict(
                    id=p["id"],
                    kind=p["kind"],
                    day=p["day"],
                    questions=[
                        {k: q[k] for k in ("stem", "kind", "options", "origin")}
                        for q in p["questions"]
                    ],
                )
            )
    return {
        **d,
        "papers": papers,
        "plan": study.plan(d),
        "today": date.today().isoformat(),
        "model_available": online(),
        "dense": os.getenv("HAI_DENSE") == "1",
    }


class Settings(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    exam_date: date
    minutes: int = Field(ge=5, le=480)
    ai: bool = False


class Action(BaseModel):
    op: Literal[
        "ask",
        "practice",
        "exam",
        "review",
        "submit",
        "toggle",
        "ai",
        "remove",
        "study",
        "manual",
        "reschedule",
    ]
    target: str = ""
    text: str = Field("", max_length=1500)
    count: int = Field(5, ge=1, le=15)
    answers: list[str] = Field(default_factory=list, max_length=15)
    index: int = Field(0, ge=0, le=14)
    correct: bool = False
    exam_date: date | None = None
    minutes: int = Field(30, ge=5, le=480)


def find(rows, key):
    obj = next((r for r in rows if r["id"] == key), None)
    if not obj:
        raise HTTPException(404, "记录不存在")
    return obj


def schedule_errors(d, paper):
    for i, item in enumerate(paper["questions"]):
        if item.get("recorded") or item.get("points") is None:
            continue
        item["recorded"] = True
        error = None
        if paper.get("review"):
            error = find(d["errors"], paper["review"])
        else:
            error = next(
                (
                    x
                    for x in d["errors"]
                    if x["stem"] == item["stem"] and x["source"] == item["source"]
                ),
                None,
            )
        if item["points"] < 1:
            if not error:
                error = {
                    "id": uuid4().hex,
                    "source": item["source"],
                    "stem": item["stem"],
                    "failures": 0,
                }
                d["errors"].append(error)
            error.update(
                failures=error["failures"] + 1,
                streak=0,
                mastered=False,
                due=(date.today() + timedelta(days=1)).isoformat(),
                last=item["submitted"],
                answer=item["answer"],
                explain=item["explain"],
                stem=item["stem"],
            )
        elif error and paper.get("review"):
            streak = error["streak"] + 1
            error.update(
                streak=streak,
                mastered=streak >= 3,
                due=(
                    date.today() + timedelta(days=3 if streak == 1 else 7)
                ).isoformat(),
            )


def validate_date(day):
    if not day or not 0 <= (day - date.today()).days <= 365:
        raise HTTPException(422, "请选择今天至未来 365 天内的考试日期")


def router(db):
    api = APIRouter(prefix="/api/courses")

    @api.get("")
    def catalog(request: Request, response: Response):
        uid = owner(request)
        if not uid:
            uid = str(uuid4())
            response.set_cookie(
                "hai_learner", uid, httponly=True, samesite="strict", max_age=31536000
            )
        with db() as c:
            init(c)
            rows = c.execute(
                "SELECT id,name FROM courses WHERE learner=? ORDER BY rowid DESC",
                (uid,),
            )
            return {
                "courses": [dict(id=k, name=v) for k, v in rows],
                "online": online(),
                "today": date.today().isoformat(),
            }

    @api.post("")
    def create(request: Request, settings: Settings):
        if not owner(request):
            raise HTTPException(401, "请启用 Cookie 后刷新页面")
        validate_date(settings.exam_date)
        if not settings.name.strip():
            raise HTTPException(422, "课程名不能为空")
        d = dict(
            id=uuid4().hex,
            name=settings.name.strip(),
            start=date.today().isoformat(),
            exam_date=settings.exam_date.isoformat(),
            minutes=settings.minutes,
            ai=bool(settings.ai and online()),
            docs=[],
            parts=[],
            errors=[],
            done=[],
            chat=[],
            papers=[],
        )
        with db() as c:
            init(c)
            c.execute(
                "INSERT INTO courses(id,learner,name,payload) VALUES(?,?,?,?)",
                (d["id"], owner(request), d["name"], json.dumps(d, ensure_ascii=False)),
            )
        return view(d)

    @api.get("/{cid}")
    def get(request: Request, cid: str):
        return view(load(db, request, cid))

    @api.delete("/{cid}")
    def delete(request: Request, cid: str):
        with db() as c:
            init(c)
            c.execute(
                "DELETE FROM courses WHERE id=? AND learner=?", (cid, owner(request))
            )
        return {"ok": True}

    @api.post("/{cid}/upload")
    def upload(
        request: Request, cid: str, file: UploadFile = File(...), kind: str = Form(...)
    ):
        d = load(db, request, cid)
        if kind not in ("课件", "教材", "试卷", "笔记"):
            raise HTTPException(422, "资料类别无效")
        raw = file.file.read(materials.LIMIT + 1)
        sig = hashlib.sha256(raw).hexdigest()
        if any(x["id"] == sig for x in d["docs"]):
            raise HTTPException(409, "该文件已导入")
        name = Path((file.filename or "文档").replace("\\", "/")).name[-160:]
        try:
            pages, skipped = materials.parse(raw, name)
        except (ValueError, UnicodeError) as e:
            raise HTTPException(422, str(e)[:160]) from None
        except Exception:
            raise HTTPException(
                422, "解析失败，请检查格式或导出为可复制文字的 PDF 后重试"
            ) from None
        doc = dict(
            name=name,
            id=sig,
            kind=kind,
            pages=len(pages),
            skipped=skipped,
            ocr=sum(p["ocr"] for p in pages),
        )
        parts = list(study.chunks(doc, pages))
        if not parts:
            raise HTTPException(422, "未发现可用的课程段落")
        for p in parts:
            p["doc"] = sig
        study.outline(parts, d["ai"] and online())
        d["parts"].extend(parts)
        d["docs"].append(doc)
        save(db, request, d)
        return view(d)

    @api.post("/{cid}/action")
    def act(request: Request, cid: str, a: Action):
        d = load(db, request, cid)
        op = a.op
        if op == "ai":
            if not d["ai"] and not online():
                raise HTTPException(409, "请配置模型后重启服务")
            d["ai"] = not d["ai"]
        elif op == "reschedule":
            validate_date(a.exam_date)
            d.update(
                exam_date=a.exam_date.isoformat(),
                minutes=a.minutes,
                start=date.today().isoformat(),
                done=[],
            )
        elif op == "remove":
            find(d["docs"], a.target)
            ids = {p["id"] for p in d["parts"] if p["doc"] == a.target}
            d["parts"] = [p for p in d["parts"] if p["id"] not in ids]
            d["docs"] = [x for x in d["docs"] if x["id"] != a.target]
            d["chat"] = []
            d["papers"] = []
            d["errors"] = [x for x in d["errors"] if x["source"] not in ids]
            d["done"] = []
        elif op == "toggle":
            if a.target not in {x["date"] for x in study.plan(d)}:
                raise HTTPException(422, "日期无效")
            if a.target in d["done"]:
                d["done"].remove(a.target)
            else:
                d["done"].append(a.target)
        else:
            if (
                d["ai"]
                and not online()
                and op in ("ask", "study", "practice", "exam", "submit", "review")
            ):
                raise HTTPException(409, "请先关闭本课程的模型辅助或重新配置模型")
            if op == "study":
                if not d["ai"]:
                    raise HTTPException(409, "请先开启模型辅助")
                study.outline(d["parts"], True)
            elif op == "ask":
                if not a.text.strip():
                    raise HTTPException(422, "请输入问题")
                d["chat"] = d["chat"][-49:] + [
                    dict(question=a.text, **study.answer(d, a.text))
                ]
            elif op in ("practice", "exam", "review"):
                focus = None
                if op == "review":
                    focus = find(d["errors"], a.target)["source"]
                elif op == "practice" and a.target:
                    focus = find(d["parts"], a.target)["id"]
                try:
                    questions = study.generate(
                        d, 1 if focus else a.count, op == "exam", focus
                    )
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from None
                d["papers"].insert(
                    0,
                    dict(
                        id=uuid4().hex,
                        kind=op,
                        day=date.today().isoformat(),
                        questions=questions,
                        review=a.target if op == "review" else None,
                    ),
                )
            elif op in ("submit", "manual"):
                p = find(d["papers"], a.target)
                if op == "submit":
                    if p.get("submitted"):
                        return view(d)
                    if len(a.answers) != len(p["questions"]) or any(
                        len(x) > 3000 for x in a.answers
                    ):
                        raise HTTPException(422, "作答数量或长度无效")
                    p.update(questions=study.grade(d, p, a.answers), submitted=True)
                else:
                    if (
                        not p.get("submitted")
                        or a.index >= len(p["questions"])
                        or p["questions"][a.index]["points"] is not None
                    ):
                        raise HTTPException(409, "该题无需自评")
                    p["questions"][a.index].update(
                        points=int(a.correct), feedback="自行核对"
                    )
                schedule_errors(d, p)
        save(db, request, d)
        return view(d)

    return api
