# db.py：岗位猎手 SQLite 存储（WAL + 幂等去重）
# -*- coding: utf-8 -*-
"""
db.py - 岗位猎手 SQLite 存储（WAL + 幂等去重）

表：
  jobs        岗位（去重键 = job_id，即详情 URL 的 /job_detail/xxx，无则 md5(url)[:16]）
  history     状态流转事件
  risk_events 风控事件
状态机：pending -> filtered|ready -> approved|skipped -> sent -> replied/... 
"""

import hashlib
import json
import os
import sqlite3
import time

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DB_PATH = os.path.join(DATA_DIR, "jobs.db")


def get_db(path=None):
    os.makedirs(DATA_DIR, exist_ok=True)
    db = sqlite3.connect(path or DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    _init_schema(db)
    return db


def _init_schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
      id TEXT PRIMARY KEY,
      title TEXT, company TEXT, salary TEXT, city TEXT,
      experience TEXT, jd TEXT, hr_name TEXT, hr_title TEXT, hr_active INTEGER DEFAULT 0,
      company_size TEXT, company_industry TEXT, url TEXT,
      grp TEXT, source TEXT, published_at TEXT,
      match_score REAL DEFAULT 0,
      quick_score INTEGER DEFAULT 100,
      score REAL DEFAULT 0, score_reason TEXT,
      status TEXT DEFAULT 'pending',
      greeting TEXT,
      created_at TEXT, updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS history (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      job_id TEXT, event TEXT, detail TEXT, created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS risk_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      event TEXT, detail TEXT, created_at TEXT
    );
    """)


def job_id_from_url(url):
    """去重键：详情 URL 的 /job_detail/xxx；无则 md5(url)[:16]。"""
    url = url or ""
    for marker in ("/job_detail/", "/jobDetail/", "/job/"):
        idx = url.find(marker)
        if idx >= 0:
            rest = url[idx + len(marker):]
            token = rest.split("?")[0].split("/")[0].strip()
            if token and not token.startswith(("http", "www")):
                return token
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:16]


def insert_job(db, job):
    """幂等插入（INSERT OR IGNORE）。返回 'inserted' | 'exists'。"""
    jid = job.get("id") or job_id_from_url(job.get("url", ""))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "id": jid,
        "title": job.get("title", ""),
        "company": job.get("company", ""),
        "salary": job.get("salary", ""),
        "city": job.get("city", ""),
        "experience": job.get("experience", ""),
        "jd": job.get("jd", ""),
        "hr_name": job.get("hr_name", ""),
        "hr_title": job.get("hr_title", ""),
        "hr_active": 1 if job.get("hr_active") else 0,
        "company_size": job.get("company_size", ""),
        "company_industry": job.get("company_industry", ""),
        "url": job.get("url", ""),
        "grp": job.get("group", ""),
        "source": job.get("source", ""),
        "published_at": job.get("published_at", ""),
        "match_score": float(job.get("match_score", 0) or 0),
        "quick_score": int(job.get("quick_score", 100) or 100),
        "status": job.get("status", "pending"),
        "created_at": now,
        "updated_at": now,
    }
    cur = db.execute(
        "INSERT OR IGNORE INTO jobs (id,title,company,salary,city,experience,jd,hr_name,hr_title,"
        "hr_active,company_size,company_industry,url,grp,source,published_at,match_score,quick_score,status,created_at,updated_at)"
        " VALUES (:id,:title,:company,:salary,:city,:experience,:jd,:hr_name,:hr_title,"
        ":hr_active,:company_size,:company_industry,:url,:grp,:source,:published_at,:match_score,:quick_score,:status,:created_at,:updated_at)",
        row,
    )
    db.commit()
    return "inserted" if cur.rowcount else "exists"


def job_exists(db, jid):
    return db.execute("SELECT 1 FROM jobs WHERE id=?", (jid,)).fetchone() is not None


def get_jobs(db, status=None, grp=None, source=None, limit=None):
    sql = "SELECT * FROM jobs"
    conds, params = [], []
    if status:
        conds.append("status=?"); params.append(status)
    if grp:
        conds.append("grp=?"); params.append(grp)
    if source:
        conds.append("source=?"); params.append(source)
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY created_at ASC"
    if limit:
        sql += " LIMIT ?"; params.append(limit)
    return [dict(r) for r in db.execute(sql, params).fetchall()]


def update_status(db, jid, status, detail=""):
    db.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (status, time.strftime("%Y-%m-%d %H:%M:%S"), jid))
    if detail:
        add_history(db, jid, status, detail)
    db.commit()


def update_score(db, jid, score, reason, quick_score=None):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    if quick_score is not None:
        db.execute("UPDATE jobs SET score=?, score_reason=?, quick_score=?, updated_at=? WHERE id=?",
                   (float(score), reason, int(quick_score), now, jid))
    else:
        db.execute("UPDATE jobs SET score=?, score_reason=?, updated_at=? WHERE id=?",
                   (float(score), reason, now, jid))
    db.commit()


def update_greeting(db, jid, greeting):
    db.execute("UPDATE jobs SET greeting=?, updated_at=? WHERE id=?", (greeting, time.strftime("%Y-%m-%d %H:%M:%S"), jid))
    db.commit()


def add_history(db, jid, event, detail=""):
    db.execute("INSERT INTO history (job_id,event,detail,created_at) VALUES (?,?,?,?)",
               (jid, event, detail, time.strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()


def add_risk_event(db, event, detail=""):
    db.execute("INSERT INTO risk_events (event,detail,created_at) VALUES (?,?,?)",
               (event, detail, time.strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()
