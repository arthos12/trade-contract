# -*- coding: utf-8 -*-
"""
Bitdge API：FastAPI，REST + WebSocket。

REST（前端只消费这些，见设计交接文档）：
  GET  /api/health       健康检查
  GET  /api/feed         动态流卡片（?type=all|tweet|trade&high=1&source=&limit=）
  GET  /api/alerts       告警列表（?unread=1）
  POST /api/alerts/read  标记全部已读（body: {"until_id": n}）
  GET  /api/watchlist    监控对象（推特 KOL + 合约交易员，含实时状态）
  GET  /api/ai-insight   AI 聚合摘要（实时计算）
  GET  /api/events       原始事件增量（?since_id=，供 App 轮询同步）

WS：
  /ws                    新事件实时广播（安卓 App / 网页端直连）

安全：本进程只读密钥用于外发推送；任何接口不得返回 config 里的密钥字段。
"""

import asyncio
import json
import os
import time

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import analysis
import monitor
import store

app = FastAPI(title="Bitdge", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_CFG = {}
_STATE = {}          # monitor 写入的运行时状态（监控对象在线状态/快照）
_WS_CLIENTS = set()
_LOOP = None         # uvicorn 的事件循环（startup 时捕获，供采集线程跨线程广播）


def set_context(cfg, state):
    global _CFG, _STATE
    _CFG = cfg
    _STATE = state


@app.on_event("startup")
def _capture_loop():
    global _LOOP
    _LOOP = asyncio.get_event_loop()


# ------------------------------------------------------------------ WS 广播

async def _broadcast(ev):
    dead = []
    text = json.dumps(ev, ensure_ascii=False)
    for ws in list(_WS_CLIENTS):
        try:
            await ws.send_text(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _WS_CLIENTS.discard(ws)


def broadcast(ev):
    """monitor 采集线程调用：把事件广播给所有 WS 客户端。"""
    if _LOOP and _LOOP.is_running():
        asyncio.run_coroutine_threadsafe(_broadcast(ev), _LOOP)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    _WS_CLIENTS.add(ws)
    try:
        while True:
            await ws.receive_text()  # 保活读
    except WebSocketDisconnect:
        pass
    finally:
        _WS_CLIENTS.discard(ws)


# ------------------------------------------------------------------ 卡片归一化

TRADE_KINDS = {"open", "close", "add", "reduce", "fill"}
HIGH_CATEGORIES = {"big_open", "liquidation", "repeat_mention"}


def _iso_cn(ts):
    """unix 秒 → ISO8601 北京时间（红线 4.1：YYYY-MM-DD HH:MM+08:00）。"""
    try:
        import datetime as _dt
        return (_dt.datetime.utcfromtimestamp(float(ts)) + _dt.timedelta(hours=8)) \
            .strftime("%Y-%m-%d %H:%M+08:00")
    except Exception:
        return ""


def _card(ev):
    """事件 -> 前端卡片（data 里字段已齐，前端按 kind 渲染）。"""
    d = ev.get("data") or {}
    card = {
        "id": ev["id"],
        "ts": ev["ts"],
        "kind": ev["kind"],
        "title": ev.get("title", ""),
        "body": ev.get("body", ""),
        "link": ev.get("link", ""),
        "source": ev.get("source", ""),
    }
    # 时间口径（红线 4.1）：推文=原文 created_at；成交=Hyperliquid 成交时间；其余=触发/入库时间
    t_src = d.get("created_at") or (float(d.get("time")) / 1000 if d.get("time") else None) or ev["ts"]
    card["time"] = _iso_cn(t_src)
    if ev["kind"] == "tweet":
        card["card"] = "tweet"
        card.update({k: d.get(k) for k in (
            "kol", "screen_name", "name", "followers", "verified", "text", "text_zh",
            "coins", "replies", "retweets", "likes", "tweet_url", "is_retweet",
            "created_at")})
        # AI 中文要点（需求字段名；当前=规则翻译，接入 LLM 后同字段升级）
        card["ai_summary"] = d.get("text_zh") or ""
    elif ev["kind"] in TRADE_KINDS:
        card["card"] = "trade"
        lev = d.get("lever") or 0
        pv = float(d.get("position_value") or 0)
        upl = float(d.get("upl") or 0)
        margin = pv / float(lev) if lev else 0
        roe = (upl / margin * 100) if margin else 0
        card.update({
            "trader": d.get("trader"),
            "platform": d.get("platform"),
            "address": d.get("address", ""),
            "symbol": d.get("symbol"),
            "side": d.get("side"),
            "action": ev["kind"],
            "entry": d.get("entry"),
            "mark": d.get("mark"),
            "liq_px": d.get("liq_px"),
            "position_value": pv,
            "lever": lev,
            "margin": margin,
            "upl": upl,
            "roe": roe,
        })
    elif ev["kind"] == "alert":
        card["card"] = "alert"
        card.update({k: d.get(k) for k in ("category", "level", "trader", "kol",
                                           "symbol", "coin", "dist", "pnl")})
    return card


# ------------------------------------------------------------------ REST

@app.get("/api/health")
def health():
    return {"ok": True, "ts": time.time(), "version": "1.0.0"}


@app.get("/api/feed")
def feed(type: str = Query("all"),
         high: int = Query(0),
         source: str = Query(""),
         limit: int = Query(100)):
    kinds = None
    if type == "tweet":
        kinds = {"tweet"}
    elif type == "trade":
        kinds = TRADE_KINDS

    rows = store.latest_events(limit=500)
    cards = []
    for ev in rows:
        if kinds and ev["kind"] not in kinds:
            continue
        if high and not (ev["kind"] == "alert"
                         or (ev["data"] or {}).get("category") in HIGH_CATEGORIES
                         or (ev["kind"] == "tweet" and (ev["data"] or {}).get("coins"))
                         or (ev["kind"] in ("open", "add")
                             and float((ev["data"] or {}).get("position_value") or 0)
                             >= float(_CFG.get("min_notify_notional") or 100000))):
            continue
        if source and ev.get("source") != source:
            continue
        cards.append(_card(ev))
        if len(cards) >= min(limit, 300):
            break
    counts = {
        "all": 0, "tweet": 0, "trade": 0, "high": 0,
    }
    for ev in rows:
        c = _card(ev)
        if c["card"] == "tweet":
            counts["tweet"] += 1
        elif c["card"] == "trade":
            counts["trade"] += 1
        if c["card"] == "alert" or (ev["data"] or {}).get("category") in HIGH_CATEGORIES \
           or (ev["kind"] == "tweet" and (ev["data"] or {}).get("coins")):
            counts["high"] += 1
    counts["all"] = counts["tweet"] + counts["trade"]
    return {"cards": cards, "counts": counts}


@app.get("/api/alerts")
def alerts(unread: int = Query(0), limit: int = Query(100)):
    rows = store.latest_events(kind="alert", limit=min(limit, 300))
    last_read = int(store.get_state("last_read_alert_id", 0) or 0)
    out = []
    for ev in rows:
        c = _card(ev)
        c["unread"] = 1 if ev["id"] > last_read else 0
        out.append(c)
    if unread:
        out = [c for c in out if c["unread"]]
    return {"alerts": out, "unread": sum(c["unread"] for c in out)}


@app.post("/api/alerts/read")
def alerts_read(body: dict = None):
    body = body or {}
    until = int(body.get("until_id") or 0)
    if not until:
        rows = store.latest_events(kind="alert", limit=1)
        until = rows[0]["id"] if rows else 0
    store.set_state("last_read_alert_id", until)
    return {"ok": True, "last_read_alert_id": until}


# ------------------------------------------------------------------ 名单管理（需求 3.2.1 / §5 接口契约）

from pydantic import BaseModel
from fastapi import Response


class KolAddIn(BaseModel):
    type: str = "kol"
    url: str = ""
    enabled: bool | None = None


class KolPatchIn(BaseModel):
    alias: str | None = None
    url: str | None = None
    enabled: bool | None = None


class KolIdentifyIn(BaseModel):
    url: str = ""


@app.exception_handler(monitor.ManageError)
async def _manage_err(req, exc):
    return JSONResponse({"error": exc.code}, status_code=exc.status)


def _kol_entry(a, st):
    """名单条目统一对外结构（GET/POST/PATCH 共用）。"""
    return {
        "id": a.get("id") or "",
        "alias": a.get("name") or a.get("screen_name") or "",
        "handle": a.get("screen_name") or "",
        "name": a.get("name") or a.get("screen_name") or "",
        "screen_name": a.get("screen_name") or "",
        "avatar": a.get("avatar") or "",
        "followers": a.get("followers") or 0,
        "enabled": bool(a.get("enabled", True)),
        "status": "监控中" if a.get("enabled", True) else "已暂停",
        "online": bool(st.get("last_scan")),
        "last_scan": st.get("last_scan") or 0,
        "n_tracked": st.get("n_tracked", 0),
        "channel": st.get("channel") or "",
    }


@app.post("/api/kols/identify")
def kols_identify(body: KolIdentifyIn):
    """识别推特账号（添加/改链接前的预览，无副作用）。422 kol_not_found。"""
    from collectors import twitter as TW
    sn = TW.parse_handle(body.url)
    if not sn:
        raise monitor.ManageError(422, "kol_not_found")
    try:
        return {"ok": True, "profile": TW.probe_account(sn, _CFG)}
    except Exception:
        raise monitor.ManageError(422, "kol_not_found")


@app.post("/api/watchlist")
def watchlist_add(body: KolAddIn):
    if body.type != "kol":
        return JSONResponse({"error": "unsupported_type"}, status_code=422)
    entry = monitor.add_kol(body.url, enabled=body.enabled)
    st = (_STATE.get("twitter") or {}).get(entry.get("name") or "") or {}
    return {"ok": True, "entry": _kol_entry(entry, st)}


@app.patch("/api/watchlist/{kid}")
def watchlist_patch(kid: str, body: KolPatchIn):
    entry = monitor.update_kol(kid, alias=body.alias, url=body.url, enabled=body.enabled)
    st = (_STATE.get("twitter") or {}).get(entry.get("name") or "") or {}
    return {"ok": True, "entry": _kol_entry(entry, st)}


@app.delete("/api/watchlist/{kid}")
def watchlist_del(kid: str):
    monitor.remove_kol(kid)
    return Response(status_code=204)


@app.delete("/api/watchlist/traders/{name}")
def watchlist_del_trader(name: str):
    monitor.remove_trader(name)
    return Response(status_code=204)


@app.get("/api/watchlist")
def watchlist():
    traders = []
    for t in _CFG.get("traders") or []:
        name = t.get("name") or "未命名"
        st = (_STATE.get("traders") or {}).get(name) or {}
        snap = st.get("snapshot") or {}
        traders.append({
            "name": name,
            "platform": t.get("platform"),
            "address": t.get("address") or t.get("portfolio_id") or t.get("unique_code") or "",
            "link": t.get("link") or "",
            "enabled": bool(t.get("enabled", True)),
            "online": bool(st.get("last_scan")),
            "last_scan": st.get("last_scan") or 0,
            "n_positions": snap.get("n_positions", 0),
            "equity": snap.get("equity"),
            "notional": snap.get("notional"),
            "pnl": snap.get("pnl") or {},
            "positions": snap.get("positions") or [],
        })
    kols = []
    for a in _CFG.get("twitter_accounts") or []:
        name = a.get("name") or a.get("screen_name") or "未命名"
        st = (_STATE.get("twitter") or {}).get(name) or {}
        kols.append(_kol_entry(a, st))
    return {
        "traders": traders,
        "kols": kols,
        "n_traders": len(traders),
        "n_kols": len(kols),
        "n_enabled_traders": len([t for t in traders if t["enabled"]]),
        "n_enabled_kols": len([k for k in kols if k["enabled"]]),
    }


@app.get("/api/perp/{name}")
def perp_detail(name: str, period: str = Query("1w")):
    """合约面板数据源（设计说明 §8）：身份/资产卡/业绩/方向偏向/权益曲线/持仓/成交。

    数据自洽（红线 §7）：ROE=uPnL÷保证金；杠杆率=持仓名义÷权益；回撤=曲线峰谷。
    """
    t = next((x for x in (_CFG.get("traders") or []) if (x.get("name") or "") == name), None)
    if not t:
        raise monitor.ManageError(404, "not_found")
    st = (_STATE.get("traders") or {}).get(name) or {}
    snap = st.get("snapshot") or {}
    pos = snap.get("positions") or []
    curve = [[float(a) / 1000, float(b)] for a, b in (snap.get("curve") or [])]
    fills = snap.get("fills") or []

    equity = float(snap.get("equity") or 0)
    notional = float(snap.get("notional") or 0)
    margin_used = float(snap.get("margin_used") or 0)
    available = max(equity - margin_used, 0.0)
    upl = sum(float(p.get("upl") or 0) for p in pos)
    long_ntl = sum(float(p.get("position_value") or 0) for p in pos if p.get("side") == "long")
    short_ntl = sum(float(p.get("position_value") or 0) for p in pos if p.get("side") == "short")
    bias_ntl = long_ntl + short_ntl

    WIN = {"1w": 7 * 86400, "1m": 31 * 86400, "3m": 92 * 86400, "all": 10 ** 10}
    w = WIN.get(period, 7 * 86400)
    now = time.time()
    wfills = [f for f in fills if now - float(f.get("time") or 0) / 1000 <= w]
    closes = [f for f in wfills if float(f.get("closed_pnl") or 0) != 0]
    wins = [f for f in closes if float(f.get("closed_pnl") or 0) > 0]
    cwin = [[a, b] for a, b in curve if now - a <= w]
    pnl_win = (cwin[-1][1] - cwin[0][1]) if len(cwin) > 1 else 0.0
    peak, max_dd = 0.0, 0.0
    for _, v in cwin:
        peak = max(peak, v)
        if peak > 0:
            max_dd = max(max_dd, (peak - v) / peak * 100)

    return {
        "name": name,
        "platform": t.get("platform"),
        "address": t.get("address") or t.get("portfolio_id") or t.get("unique_code") or "",
        "link": t.get("link") or "",
        "enabled": bool(t.get("enabled", True)),
        "online": bool(st.get("last_scan")),
        "equity": equity, "notional": notional,
        "margin_used": margin_used, "available": available,
        "leverage": (notional / equity) if equity else 0,
        "upl": upl,
        "spot_est": max(equity - notional, 0.0),
        "positions": pos,
        "curve": cwin[-400:],
        "fills": list(reversed(wfills[-8:])),
        "fills_total": len(wfills),
        "bias": {
            "long_pct": (long_ntl / bias_ntl * 100) if bias_ntl else 0,
            "short_pct": (short_ntl / bias_ntl * 100) if bias_ntl else 0,
            "long_notional": long_ntl, "short_notional": short_ntl,
        },
        "perf": {
            "win_rate": (len(wins) / len(closes) * 100) if closes else 0,
            "max_dd": max_dd,
            "n_trades": len(wfills),
            "n_closes": len(closes),
            "upl": upl,
            "pnl": pnl_win,
        },
        "period": period,
    }


@app.get("/api/calendar/events")
def calendar_events(frm: str = Query(""), to: str = Query(""), types: str = Query("")):
    """金融日历（设计说明 §8）：事件模型见需求文档，含 policyFocus / riskAlerts。"""
    import fincal
    tlist = [x for x in (types or "").split(",") if x] or None
    return fincal.build_calendar(frm or _today_bj(), to or _month_end_bj(), tlist)


def _today_bj():
    import datetime as _dt
    return (_dt.datetime.utcnow() + _dt.timedelta(hours=8)).date().isoformat()


def _month_end_bj():
    import datetime as _dt
    d = (_dt.datetime.utcnow() + _dt.timedelta(hours=8)).date()
    nxt = (d.replace(day=28) + _dt.timedelta(days=6)).replace(day=1)
    return (nxt - _dt.timedelta(days=1)).isoformat()


@app.get("/api/calendar/remind")
def calendar_remind():
    import fincal
    return {"remind": fincal.load_reminders()}


@app.post("/api/calendar/remind")
def calendar_remind_set(body: dict = None):
    import fincal
    body = body or {}
    fincal.set_reminder(str(body.get("event_id") or ""), bool(body.get("on")))
    return {"ok": True, "remind": fincal.load_reminders()}


@app.get("/api/ai-insight")
def ai_insight():
    return analysis.ai_insight(store, _CFG)


@app.get("/api/events")
def events(since_id: int = Query(0), kind: str = Query(""), limit: int = Query(200)):
    rows = store.query_events(since_id=since_id, kind=kind or None, limit=min(limit, 500))
    return {"events": [_card(ev) for ev in rows]}


# ------------------------------------------------------------------ 静态网页（可选）

def mount_web(web_dir):
    """若 web/ 目录存在则挂载到 /（bitdge.com 单页）。"""
    if not os.path.isdir(web_dir):
        return
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
