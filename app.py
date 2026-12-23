"""Local single-user API. Each turn is persisted exactly once per client request ID."""
import json
import os
import sqlite3
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4
from contextlib import contextmanager

import httpx
from fastapi import FastAPI, HTTPException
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
            yield conn
    finally:
        conn.close()


class Input(BaseModel):
    request_id: UUID
    message: str = Field(min_length=1,max_length=1500)


@app.post("/api/threads")
def create():
    tid=str(uuid4())
    with db() as c:
        c.execute("INSERT INTO threads VALUES (?, '{}')",(tid,))
    return {"id":tid}


@app.get("/api/threads/{tid}")
def history(tid:UUID):
    with db() as c:
        if not c.execute("SELECT id FROM threads WHERE id=?",(str(tid),)).fetchone():
            raise HTTPException(404)
        rows=c.execute("SELECT result FROM turns WHERE thread=? ORDER BY rowid",(str(tid),))
        model = os.getenv("DEEPSEEK_MODEL","deepseek-flash") if os.getenv("DEEPSEEK_API_KEY") else os.getenv("HAI_MODEL")
        return {"mode":"model" if online() else "local","model":model,"turns":[json.loads(x[0]) for x in rows]}


@app.post("/api/threads/{tid}/turns")
def submit(tid:UUID,data:Input):
    key=(str(tid),str(data.request_id))
    with locks[tid.int % len(locks)]:
        with db() as c:
            prior=c.execute("SELECT message,result FROM turns WHERE thread=? AND request=?",key).fetchone()
            if prior:
                if data.message!=prior[0]:
                    raise HTTPException(409,"同一请求编号不能用于不同问题")
                return json.loads(prior[1])
            row=c.execute("SELECT state FROM threads WHERE id=?",(key[0],)).fetchone()
            if not row:
                raise HTTPException(404)
        try:
            state,result=run(data.message.strip(),json.loads(row[0]))
        except httpx.HTTPError:
            raise HTTPException(502,"模型服务请求失败，未提交本轮。请检查服务配置。") from None
        except (ValueError, KeyError, TypeError, IndexError):
            raise HTTPException(422,"请检查输入或工具参数。支持 1–16 个初始空框，1–100 个页号。") from None
        result.update(message=data.message,id=key[1])
        with db() as c:
            c.execute("UPDATE threads SET state=? WHERE id=?",(json.dumps(state),key[0]))
            c.execute("INSERT INTO turns VALUES (?,?,?,?)",(*key,data.message,json.dumps(result)))
        return result


app.mount("/", StaticFiles(directory=Path(__file__).parent/"web",html=True),name="web")
