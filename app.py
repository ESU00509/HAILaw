"""Local single-user API. Each turn is persisted exactly once per client request ID."""
import json
import os
import sqlite3
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4
from contextlib import contextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
import memory
import courses
from knowledge import DOCS, search
from tools_os import Practice, execute_tool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import run, online

app=FastAPI(title="HAI-Agent")
locks=[Lock() for _ in range(64)]


@contextmanager
def db():
    conn=sqlite3.connect(os.getenv("HAI_DB","hai.db"))
    try:
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, state TEXT)")
            conn.execute("""CREATE TABLE IF NOT EXISTS turns
                (thread TEXT, request TEXT, message TEXT, result TEXT, UNIQUE(thread, request))""")
            memory.init(conn)
            yield conn
    finally:
        conn.close()


class Input(BaseModel):
    request_id: UUID
    message: str = Field(min_length=1,max_length=1500)


@app.post("/api/threads")
def create(request:Request,response:Response):
    learner=request.cookies.get("hai_learner") or str(uuid4())
    response.set_cookie("hai_learner",learner,httponly=True,samesite="strict",max_age=31536000)
    tid=str(uuid4())
    with db() as c:
        c.execute("INSERT INTO threads VALUES (?, '{}')",(tid,))
        c.execute("INSERT INTO owners VALUES (?,?)",(tid,learner))
    return {"id":tid}


@app.get("/api/threads/{tid}")
def history(tid:UUID,request:Request):
    with db() as c:
        memory.authorize(c,tid,request.cookies.get("hai_learner"))
        if not c.execute("SELECT id FROM threads WHERE id=?",(str(tid),)).fetchone():
            raise HTTPException(404)
        rows=c.execute("SELECT result FROM turns WHERE thread=? ORDER BY rowid",(str(tid),))
        model = os.getenv("DEEPSEEK_MODEL","deepseek-flash") if os.getenv("DEEPSEEK_API_KEY") else os.getenv("HAI_MODEL")
        return {"mode":"model" if online() else "local","model":model,"turns":[json.loads(x[0]) for x in rows]}


@app.post("/api/threads/{tid}/turns")
def submit(tid:UUID,data:Input,request:Request):
    learner=request.cookies.get("hai_learner")
    key=(str(tid),str(data.request_id))
    with locks[tid.int % len(locks)]:
        with db() as c:
            memory.authorize(c,tid,learner)
            prior=c.execute("SELECT message,result FROM turns WHERE thread=? AND request=?",key).fetchone()
            if prior:
                if data.message!=prior[0]:
                    raise HTTPException(409,"同一请求编号不能用于不同问题")
                return json.loads(prior[1])
            row=c.execute("SELECT state FROM threads WHERE id=?",(key[0],)).fetchone()
            if not row:
                raise HTTPException(404)
            state=json.loads(row[0])
            memory.attach(c,learner,state)
        try:
            state,result=run(data.message.strip(),state)
        except httpx.HTTPError:
            raise HTTPException(502,"模型服务请求失败，未提交本轮。请检查服务配置。") from None
        except (ValueError, KeyError, TypeError, IndexError):
            raise HTTPException(422,"请检查输入或工具参数。支持 1–16 个初始空框，1–100 个页号。") from None
        result.update(message=data.message,id=key[1])
        with db() as c:
            memory.authorize(c,tid,learner)
            memory.memorize(c,learner,result)
            c.execute("UPDATE threads SET state=? WHERE id=?",(json.dumps(state),key[0]))
            c.execute("INSERT INTO turns VALUES (?,?,?,?)",(*key,data.message,json.dumps(result)))
        return result


@app.get("/api/knowledge")
def lookup(q:str=""):
    return {"mode":"hybrid" if os.getenv("HAI_DENSE")=="1" else "bm25",
            "docs":search(q[:300]) if q.strip() else DOCS}


@app.get("/api/memory")
def recall(request:Request):
    with db() as c:
        return memory.summary(c,request.cookies.get("hai_learner"))


@app.post("/api/threads/{tid}/review/{mid}")
def review(tid:UUID,mid:UUID,request:Request):
    learner=request.cookies.get("hai_learner")
    with locks[tid.int % len(locks)], db() as c:
        memory.authorize(c,tid,learner)
        row=c.execute("SELECT item FROM mistakes WHERE learner=? AND id=?",(learner,str(mid))).fetchone()
        if not row:
            raise HTTPException(404)
        state=json.loads(c.execute("SELECT state FROM threads WHERE id=?",(str(tid),)).fetchone()[0])
        if state.get("exercise"):
            raise HTTPException(409,"请先完成当前练习，或新建会话")
        state.update(review_id=str(mid), focus=json.loads(row[0])["policy"])
        out=dict(id=str(uuid4()),message="用同一规则出一道复习题",mode="local",status="waiting",
                 events=[],runs=[],sources=[],elapsed_ms=0,correct=state.get("correct",0),attempts=state.get("attempts",0))
        out["answer"]=execute_tool(state,"make_exercise",Practice(),out)
        c.execute("UPDATE threads SET state=? WHERE id=?",(json.dumps(state),str(tid)))
        c.execute("INSERT INTO turns VALUES (?,?,?,?)",(str(tid),out["id"],out["message"],json.dumps(out)))
        return out


@app.delete("/api/memory/{mid}")
def forget(mid:UUID,request:Request):
    with db() as c:
        c.execute("DELETE FROM mistakes WHERE learner=? AND id=?",(request.cookies.get("hai_learner"),str(mid)))
    return {"ok":True}


@app.delete("/api/memory")
def clear(request:Request):
    learner=request.cookies.get("hai_learner")
    with db() as c:
        c.execute("DELETE FROM turns WHERE thread IN (SELECT thread FROM owners WHERE learner=?)",(learner,))
        c.execute("DELETE FROM threads WHERE id IN (SELECT thread FROM owners WHERE learner=?)",(learner,))
        courses.init(c)
        for table in ("owners","attempts","mistakes","courses"):
            c.execute(f"DELETE FROM {table} WHERE learner=?",(learner,))
    return {"ok":True}


app.include_router(courses.router(db))
app.mount("/", StaticFiles(directory=Path(__file__).parent/"web",html=True),name="web")
