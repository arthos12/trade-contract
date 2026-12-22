# -*- coding: utf-8 -*-
"""
事件存储层：SQLite。

表：
  events   所有事件（合约开/平/加/减、成交、推文）
  state    采集游标等键值状态（JSON）

事件统一结构：
  id      INTEGER PRIMARY KEY AUTOINCREMENT（单调递增，客户端用 since_id 增量拉取）
  ts      REAL    unix 秒
  kind    TEXT    tweet | open | close | add | reduce | fill
  source  TEXT    交易员名 / 推特账号 screen_name
  title   TEXT    推送标题（已本地化）
  body    TEXT    推送正文
  link    TEXT    可空
  data    TEXT    JSON 原始结构化数据（持仓字段 / 推文字段）
"""

import json
import os
import sqlite3
import threading
import time

_LOCK = threading.Lock()

_CONN = None
_DB_PATH = None


def init(db_path):
    global _CONN, _DB_PATH
    _DB_PATH = db_path
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    _CONN = sqlite3.connect(db_path, check_same_thread=False)
    _CONN.row_factory = sqlite3.Row
    with _LOCK:
        _CONN.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id    INTEGER PRIMARY KEY AUTOINCREMENT,
            ts    REAL NOT NULL,
            kind  TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            body  TEXT NOT NULL DEFAULT '',
            link  TEXT DEFAULT '',
            data  TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_events_id ON events(id);
        CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind, id);
        CREATE TABLE IF NOT EXISTS state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL DEFAULT ''
        );
        """)
        _CONN.commit()


def add_event(kind, source, title, body, link="", data=None):
    """写入事件，返回事件 id。data 为 dict 时序列化存储。"""
    if _CONN is None:
        raise RuntimeError("store.init() 未调用")
    payload = json.dumps(data or {}, ensure_ascii=False)
    with _LOCK:
        cur = _CONN.execute(
            "INSERT INTO events(ts, kind, source, title, body, link, data)"
            " VALUES(?,?,?,?,?,?,?)",
            (time.time(), kind, source, title, body, link or "", payload))
        _CONN.commit()
        return cur.lastrowid


def query_events(since_id=0, kind=None, limit=200):
    """按 id 增量拉取。返回 list[dict]，按 id 升序。"""
    if _CONN is None:
        return []
    sql = "SELECT * FROM events WHERE id > ?"
    args = [since_id]
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    sql += " ORDER BY id ASC LIMIT ?"
    args.append(int(limit))
    with _LOCK:
        rows = _CONN.execute(sql, args).fetchall()
    return [_row_to_dict(r) for r in rows]


def latest_events(kind=None, limit=100):
    """最新 N 条（倒序返回）。"""
    if _CONN is None:
        return []
    sql = "SELECT * FROM events"
    args = []
    if kind:
        sql += " WHERE kind = ?"
        args.append(kind)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with _LOCK:
        rows = _CONN.execute(sql, args).fetchall()
    return [_row_to_dict(r) for r in rows]


def _row_to_dict(r):
    d = dict(r)
    try:
        d["data"] = json.loads(d.get("data") or "{}")
    except Exception:
        d["data"] = {}
    return d


def get_state(key, default=None):
    if _CONN is None:
        return default
    with _LOCK:
        row = _CONN.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return default


def set_state(key, value):
    if _CONN is None:
        return
    with _LOCK:
        _CONN.execute(
            "INSERT INTO state(key, value) VALUES(?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)))
        _CONN.commit()
