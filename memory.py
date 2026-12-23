"""Local learner profiles. Never transfer the original wrong answer to a new model session."""
import json
import sqlite3
from uuid import uuid4

from fastapi import HTTPException
from paging import simulate


def init(c: sqlite3.Connection):
    c.execute("CREATE TABLE IF NOT EXISTS owners (thread TEXT PRIMARY KEY, learner TEXT NOT NULL)")
    c.execute("""CREATE TABLE IF NOT EXISTS mistakes
        (id TEXT PRIMARY KEY, learner TEXT, item TEXT, status TEXT DEFAULT 'open',
         failures INTEGER DEFAULT 1, reviews INTEGER DEFAULT 0,
         changed TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(learner,item))""")
    c.execute("""CREATE TABLE IF NOT EXISTS attempts
        (learner TEXT, policy TEXT, correct INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)""")


def authorize(c,tid,learner):
    if not learner or not c.execute("SELECT 1 FROM owners WHERE thread=? AND learner=?",
                                    (str(tid),learner)).fetchone():
        raise HTTPException(404,"会话不存在，请新建会话")


def summary(c, learner):
    rows=c.execute("""SELECT id,item,status,failures,reviews,changed FROM mistakes
        WHERE learner=? ORDER BY status DESC, changed DESC,rowid DESC""",(learner,))
    items=[]
    weights={}
    for key,data,status,failures,reviews,changed in rows:
        task=json.loads(data)
        if status=="open":
            p=task["policy"]
            weights[p]=weights.get(p,0)+failures
        items.append(dict(id=key,task=task,status=status,failures=failures,reviews=reviews,changed=changed))
    stats=[dict(policy=p,count=n,correct=k) for p,n,k in c.execute(
        "SELECT policy,count(*),sum(correct) FROM attempts WHERE learner=? GROUP BY policy",(learner,))]
    return dict(items=items,focus=max(weights,key=weights.get) if weights else None,stats=stats)


def memorize(c,learner,out):
    grade=out.get("graded")
    if grade:
        c.execute("INSERT INTO attempts(learner,policy,correct) VALUES (?,?,?)",
                  (learner,grade["policy"],int(grade["correct"])))
        if grade.get("review_id"):
            c.execute("""UPDATE mistakes SET reviews=reviews+1,status=?,failures=failures+?,
                changed=CURRENT_TIMESTAMP WHERE id=? AND learner=?""",
                ("done" if grade["correct"] else "open",int(not grade["correct"]),grade["review_id"],learner))
            return
    if item:=out.get("mistake"):
        run=simulate(item["refs"],item["frames"],item["policy"])
        if item["step"]:
            item["correction"]=run["trace"][item["step"]-1]
        c.execute("""INSERT INTO mistakes (id,learner,item) VALUES(?,?,?)
          ON CONFLICT(learner,item) DO UPDATE SET failures=failures+1,status='open',changed=CURRENT_TIMESTAMP""",
          (str(uuid4()),learner,json.dumps(item,sort_keys=True)))


def attach(c,learner,state):
    info=summary(c,learner)
    state.pop("focus",None)
    state.pop("weak_point",None)
    if info["focus"]:
        state["focus"]=info["focus"]
    state["learning"]={"practice":info["stats"],"to_review":sum(x["status"]=="open" for x in info["items"])}
