# -*- coding: utf-8 -*-
"""
Bitdge API：FastAPI，REST + WebSocket。

REST（前端只消费这些，见设计交接文档）：
  GET  /api/health       健康检查
  GET  /api/feed         动态流卡片（?type=all|tweet|trade&high=1&source=&limit=）
  GET  /api/alerts       原始告警事件（?unread=1）
  GET  /api/signals      信号（告警按类型+币种 1h 合并去重 + 证据/判断/动作）
  POST /api/alerts/read  标记全部已读（body: {"until_id": n}）
  GET  /api/watchlist    监控对象（只读；推特 KOL + 合约交易员，含实时状态）
  GET  /api/admin/ping   管理员口令校验（解锁名单管理）
  POST/PATCH/DELETE /api/admin/kols*  名单管理（仅管理员，需 X-Admin-Token）
  GET  /api/ai-insight   AI 聚合摘要（实时计算）
  GET  /api/events       原始事件增量（?since_id=，供 App 轮询同步）

WS：
  /ws                    新事件实时广播（安卓 App / 网页端直连）

安全：本进程只读密钥用于外发推送；任何接口不得返回 config 里的密钥字段。
名单安全：公开端只读；写操作只走 /api/admin/kols*，必须携带 X-Admin-Token
（环境变量 BITDGE_ADMIN_TOKEN；未配置时写接口一律 403 admin_disabled）。
"""

import asyncio
import hmac
import json
import os
import re
import time

from fastapi import FastAPI, Header, Query, WebSocket, WebSocketDisconnect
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


@app.middleware("http")
async def _html_no_cache(request, call_next):
    """首页 HTML 内联了全部 JS：必须每次回源校验，防止浏览器按启发式缓存旧首页——
    用户拿到旧 JS 时服务端修复不生效（ETag 存在，校验成本是一次 304 空响应）。"""
    resp = await call_next(request)
    if "text/html" in resp.headers.get("content-type", ""):
        resp.headers["Cache-Control"] = "no-cache"
    return resp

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


def _avatar_hd(url):
    """推特头像 normal(48px) → 200x200，避免卡片/名单头像糊。"""
    u = (url or "").strip()
    if not u:
        return ""
    return re.sub(r"_normal(\.[A-Za-z0-9]+)(\?.*)?$", r"_200x200\1\2", u)


def _profiles_map():
    """screen_name(lower) → 采集资料 profile（用于旧卡回填 / 实时广播补资料）。"""
    out = {}
    for a in _CFG.get("twitter_accounts") or []:
        key = a.get("name") or a.get("screen_name") or "未命名"
        st = (_STATE.get("twitter") or {}).get(key) or {}
        sn = (a.get("screen_name") or "").lower()
        if sn:
            out[sn] = st.get("profile") or {}
    return out


def _fill_kol_profile(card, profiles):
    """推文卡缺失昵称 / 头像 / 粉丝数时，用采集到的账号资料回填（旧事件也生效）。"""
    prof = profiles.get((card.get("screen_name") or "").lower()) or {}
    if not card.get("name") or card.get("name") == card.get("screen_name"):
        if prof.get("name"):
            card["name"] = prof["name"]
    if not card.get("avatar") and prof.get("avatar"):
        card["avatar"] = prof["avatar"]
    if not card.get("followers") and prof.get("followers"):
        card["followers"] = prof["followers"]
    if prof.get("verified"):
        card["verified"] = True
    card["avatar"] = _avatar_hd(card.get("avatar"))
    return card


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
            "kol", "screen_name", "name", "avatar", "followers", "verified", "text", "text_zh", "media",
            "coins", "replies", "retweets", "likes", "tweet_url", "is_retweet",
            "created_at")})
        # AI 中文要点（需求字段名；当前=规则翻译，接入 LLM 后同字段升级）
        card["ai_summary"] = d.get("text_zh") or ""
        # 昵称 / 头像按采集资料回填（WS 实时广播与 REST 同一口径）
        _fill_kol_profile(card, _profiles_map())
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
            # 成交卡字段（fill；仓位事件无这些字段=None）
            "px": d.get("px"), "sz": d.get("sz"), "notional": d.get("notional"),
            "closed_pnl": d.get("closed_pnl"), "dir": d.get("dir"),
        })
    elif ev["kind"] == "alert":
        card["card"] = "alert"
        card.update({k: d.get(k) for k in ("category", "level", "trader", "kol",
                                           "symbol", "coin", "dist", "pnl")})
        # big_open 告警的币种在 data.ref（持仓快照）里，顶层 symbol 可能为空
        if not card.get("symbol"):
            card["symbol"] = (d.get("ref") or {}).get("symbol") or ""
    return card


# ------------------------------------------------------------------ REST

@app.get("/api/health")
def health():
    return {"ok": True, "ts": time.time(), "version": "1.0.0"}


_MERGE_WINDOW = 1800   # 同交易员+同币种同方向连续成交/加仓的展示合并窗口（秒，30 分钟一波）


def _merge_fills(cards):
    """成交/仓位变动卡展示层合并（防刷屏，DB 与 /api/perp 交易明细保留逐笔）。

    合并键：fill=交易员+币种+开/平；add/reduce=交易员+币种+动作；big_open 告警=交易员+币种。
    龙王式高频加仓约 80 秒一波、每波拆几十笔同秒成交（2026-12-25 动态流 100 卡 69 张龙王）：
    同 key 在 600 秒窗口内一律并入同一张摘要卡（不要求相邻，中间夹推文/别的卡也不断链），
    卡片时间/持仓状态取窗口内最新一笔，DB 逐笔不变。direction 取 dir 的 Open/Close。
    """
    out = []
    groups = {}   # key -> 进行中的摘要卡（窗口以组内最新一笔时间计）
    for c in cards:
        k = c.get("kind")
        if not c.get("trader") or (k != "fill" and k not in ("add", "reduce")
                                   and not (k == "alert" and c.get("category") == "big_open")):
            out.append(c)
            continue
        if k == "alert":
            key = (c.get("trader"), c.get("symbol"), "big_open")
        elif k == "fill":
            key = (c.get("trader"), c.get("symbol"),
                   "close" if "Close" in (c.get("dir") or "") else "open")
        else:
            key = (c.get("trader"), c.get("symbol"), k)
        g = groups.get(key)
        if g is not None and abs(float(c.get("ts") or 0) - float(g.get("ts") or 0)) > _MERGE_WINDOW:
            g = None                      # 窗口过期：另起新组
        if g is None:
            c["_mkey"] = key
            c["_n"] = 1
            out.append(c)
            groups[key] = c
            continue
        g["_n"] = g.get("_n", 1) + 1
        g["_sz"] = g.get("_sz", 0.0) + float(c.get("sz") or 0)
        g["_pnl"] = g.get("_pnl", 0.0) + float(c.get("closed_pnl") or 0)
        g["_pxvol"] = g.get("_pxvol", 0.0) + float(c.get("px") or 0) * float(c.get("sz") or 0)
        g["ts"] = max(float(g.get("ts") or 0), float(c.get("ts") or 0))
        g["id"] = max(int(g.get("id") or 0), int(c.get("id") or 0))
        g["body"] = c.get("body") or g.get("body")   # 仓位/告警类合并展示最新状态
        if k in ("add", "reduce"):   # 仓位卡渲染读顶层字段，同步成最新一笔的持仓状态
            for f in ("entry", "mark", "liq_px", "position_value", "lever", "margin", "upl", "roe"):
                g[f] = c.get(f)
    for g in out:
        n = g.pop("_n", 1)
        g.pop("_mkey", None)
        if n <= 1:
            continue
        g["merged"] = n
        g["time"] = _iso_cn(g.get("ts"))
        k = g.get("kind")
        if k == "fill":
            sz = g.pop("_sz", 0.0)
            pnl = g.pop("_pnl", 0.0)
            pxvol = g.pop("_pxvol", 0.0)
            px_avg = pxvol / sz if sz else 0.0
            act_cn = "平仓" if "Close" in (g.get("dir") or "") else "开仓"
            g["title"] = f"【{g.get('trader')}】{act_cn} {g.get('symbol')} ×{n}"
            parts = [f"{sz:.4g} 个 @ 均价 {px_avg:,.0f}"]
            if abs(pnl) > 1e-9:
                parts.append(("合计已实现 " + ("+" if pnl > 0 else "−") + f"${abs(pnl):,.0f}"))
            g["body"] = "｜".join(parts)
            # 回填聚合值到卡片顶层（渲染器读顶层）
            g["sz"], g["px"] = sz, px_avg
            g["notional"] = pxvol
            g["closed_pnl"] = pnl
        else:
            g.pop("_sz", None); g.pop("_pnl", None); g.pop("_pxvol", None)
            if k == "alert":
                g["title"] = f"【{g.get('trader')}】大额{'开仓' if '开仓' in (g.get('title') or '') else '加仓'} {g.get('symbol')} ×{n}"
            else:
                act_cn = "加仓" if k == "add" else "减仓"
                g["title"] = f"【{g.get('trader')}】{act_cn} {g.get('symbol')} ×{n}"
            g["body"] = (g.get("body") or "") + f"｜{_MERGE_WINDOW // 60} 分钟内第 {n} 次"
    return out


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

    # 行窗口必须远大于事件总量：批量回填会把"高id但旧时间"的行刷进来，
    # 按 id 取窗口会把真正的新推文挤出feed（2026-12-23 回填事故）
    rows = store.latest_events(limit=3000)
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
    # 按时间倒序：推文=原文发布时间，开单/成交/告警=事件时间（入库序不等于时间序）
    def _t(c):
        if c.get("card") == "tweet":
            return float(c.get("created_at") or c.get("ts") or 0)
        return float(c.get("ts") or 0)
    cards.sort(key=_t, reverse=True)
    cards = _merge_fills(cards)          # 批量成交合并为摘要卡（防刷屏，DB 不动）
    cards = cards[:min(limit, 300)]
    counts = {"all": 0, "tweet": 0, "trade": 0, "fill": 0, "high": 0}
    for c in cards:   # 复用已构建卡片统计（旧代码对 rows 二次 _card，浪费且口径不一致）
        if c["card"] == "tweet":
            counts["tweet"] += 1
        elif c.get("kind") == "fill":
            counts["fill"] += 1
        elif c["card"] == "trade":
            counts["trade"] += 1
        if c["card"] == "alert" or c.get("category") in HIGH_CATEGORIES \
           or (c["card"] == "tweet" and c.get("coins")):
            counts["high"] += 1
    counts["all"] = counts["tweet"] + counts["trade"] + counts["fill"]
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


# ------------------------------------------------------------------ 信号（原告警中心重构）

_SIGNAL_TYPES = {
    "repeat_mention": ("consensus", "consensus", "高优先"),
    "big_open": ("big", "big_open", "高优先"),
    "liquidation": ("risk", "risk", "需留意"),
}


def _signal_why(kind):
    return {
        "consensus": "多位 KOL 集中提及，短线关注度升温；留意是否与监控持仓同向。",
        "big_open": "大额仓位变动，留意其对短期价格与情绪的影响。",
        "risk": "接近强平，留意被动平仓带来的短时波动。",
    }.get(kind, "")


@app.get("/api/signals")
def signals(limit: int = Query(50)):
    """信号 = 告警事件按「类型 + 币种」1 小时内合并去重，补证据 / 判断 / 动作。

    close_pnl 等不进入信号（动态流仍保留原始事件）。
    """
    rows = store.latest_events(kind="alert", limit=min(limit * 4, 300))
    last_read = int(store.get_state("last_read_alert_id", 0) or 0)
    merged, index = [], {}
    for ev in rows:
        c = _card(ev)
        cat = c.get("category") or ""
        if cat not in _SIGNAL_TYPES:
            continue
        kind, typ, prio = _SIGNAL_TYPES[cat]
        d = ev.get("data") or {}
        coin = d.get("coin") or d.get("symbol") or ""
        key = (typ, coin or c.get("title", ""))
        ts = float(ev.get("ts") or 0)
        if key in index and abs(index[key]["ts"] - ts) <= 3600:
            s = index[key]
            s["count"] += 1
            s["unread"] = 1 if (s["unread"] or ev["id"] > last_read) else 0
            continue
        sig = {
            "id": ev["id"], "type": typ, "kind": kind, "priority": prio,
            "title": c.get("title", ""), "coin": coin,
            "trader": d.get("trader") or "", "kol": d.get("kol") or "",
            "evidence": [c.get("body", "")] if c.get("body") else [],
            "why": _signal_why(kind), "time": c.get("time", ""), "ts": ts,
            "unread": 1 if ev["id"] > last_read else 0, "count": 1,
            "actions": ([{"label": "看动态", "tab": "feed"}] if kind == "consensus"
                        else [{"label": "看持仓", "tab": "monitor", "trader": d.get("trader") or ""}]),
        }
        index[key] = sig
        merged.append(sig)
    merged.sort(key=lambda s: s["ts"], reverse=True)
    out = merged[:min(limit, 100)]
    # 时效标注：信号价值随时间衰减，>60 分钟视为过期（信号本体就是"近1小时合并"口径）
    now = time.time()
    for s in out:
        ts = float(s.get("ts") or 0)
        s["age_min"] = int((now - ts) // 60) if ts else None
        s["stale"] = bool(ts and now - ts > 3600)
        if s["count"] > 1:
            s["evidence"] = list(s["evidence"]) + [f"近 1 小时同类合并 {s['count']} 条"]
    return {"signals": out, "counts": {
        "total": len(out),
        "high": sum(1 for s in out if s["priority"] == "高优先"),
        "unread": sum(1 for s in out if s["unread"]),
    }}


# ------------------------------------------------------------------ 监控名单（公开只读 + 管理员写）

def _require_admin(token):
    want = (os.environ.get("BITDGE_ADMIN_TOKEN") or "").strip()
    if not want:
        raise monitor.AdminError(403, "admin_disabled")
    if not token or not hmac.compare_digest((token or "").strip(), want):
        raise monitor.AdminError(401, "unauthorized")


@app.get("/api/admin/ping")
def admin_ping(x_admin_token: str = Header(None)):
    """口令校验（App「我的 → 管理推特 KOL」解锁用，不返回任何业务数据）。"""
    _require_admin(x_admin_token)
    return {"ok": True}


@app.post("/api/admin/kols")
def admin_kol_add(body: dict = None, x_admin_token: str = Header(None)):
    _require_admin(x_admin_token)
    body = body or {}
    a = monitor.admin_add_kol(body.get("handle") or body.get("screen_name") or "",
                              body.get("name") or "", bool(body.get("enabled", True)))
    return {"ok": True, "kol": _kol_entry(a, {})}


@app.patch("/api/admin/kols/{handle}")
def admin_kol_update(handle: str, body: dict = None, x_admin_token: str = Header(None)):
    _require_admin(x_admin_token)
    body = body or {}
    a = monitor.admin_update_kol(
        handle,
        body.get("name") if "name" in body else None,
        body.get("handle") if "handle" in body else None,
        body.get("enabled") if "enabled" in body else None)
    return {"ok": True, "kol": _kol_entry(a, {})}


@app.delete("/api/admin/kols/{handle}")
def admin_kol_delete(handle: str, x_admin_token: str = Header(None)):
    _require_admin(x_admin_token)
    a = monitor.admin_remove_kol(handle)
    return {"ok": True, "removed": a.get("screen_name") or handle}

# ------------------------------------------------------------------ 监控名单（只读）

@app.exception_handler(monitor.ManageError)
async def _manage_err(req, exc):
    return JSONResponse({"error": exc.code}, status_code=exc.status)


@app.exception_handler(monitor.AdminError)
async def _admin_err(req, exc):
    return JSONResponse({"error": exc.code}, status_code=exc.status)


def _kol_entry(a, st):
    """名单条目统一对外结构（只读 GET /api/watchlist 使用）。

    昵称 / 头像 / 粉丝数 / 认证 以推特采集资料（st.profile）为准；config 的 name 仅作管理员别名 alias。
    """
    prof = st.get("profile") or {}
    conf_name = a.get("name") or a.get("screen_name") or ""
    return {
        "id": a.get("id") or "",
        "alias": conf_name,
        "handle": a.get("screen_name") or "",
        "name": prof.get("name") or a.get("screen_name") or conf_name,
        "screen_name": a.get("screen_name") or "",
        "avatar": _avatar_hd(prof.get("avatar") or a.get("avatar")),
        "followers": prof.get("followers") or a.get("followers") or 0,
        "verified": bool(prof.get("verified") or a.get("verified")),
        "enabled": bool(a.get("enabled", True)),
        "status": "监控中" if a.get("enabled", True) else "已暂停",
        "online": bool(st.get("last_scan")),
        "last_scan": st.get("last_scan") or 0,
        "n_tracked": st.get("n_tracked", 0),
        "channel": st.get("channel") or "",
    }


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
        "fills": list(reversed(wfills[-30:])),  # 前端表格展示上限 30（与 index.html slice(0,30) 对齐；旧值 8 只够半天数据）
        "fills_total": len(wfills),
        "fills_note": snap.get("fills_note") or "",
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
