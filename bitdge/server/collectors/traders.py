# -*- coding: utf-8 -*-
"""
交易员合约开单监控：Hyperliquid / 币安 / OKX 公开接口。

数据源（全部公开接口，不需要 API key、不需要登录）：
  Hyperliquid  POST https://api.hyperliquid.xyz/info
        clearinghouseState / userFills / portfolio / allMids
  币安带单     GET /bapi/futures/v1/friendly/future/copy-trade/lead-data/positions?portfolioId=xxx
  OKX 带单     GET /api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode=xxx

产出统一事件（交给上层写 store + 推送）：
  open / close / add / reduce（持仓差分，三平台通用）
  fill（仅 Hyperliquid，有真实成交流水）

只负责"取数 + 差分识别事件"，不写库、不推送。
"""

import json
import ssl
import time
import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HL_INFO = "https://api.hyperliquid.xyz/info"
BINANCE = "https://www.binance.com"
OKX = "https://www.okx.com"

SIDE_CN = {"long": "多", "short": "空", "": "方向待定"}


def num(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


def fmt(v, digits=None):
    try:
        f = float(v)
    except Exception:
        return str(v)
    if digits is not None:
        return f"{f:,.{digits}f}"
    a = abs(f)
    if a >= 1000:
        return f"{f:,.2f}"
    if a >= 1:
        return f"{f:.3f}"
    if a >= 0.01:
        return f"{f:.5f}"
    return f"{f:.8f}"


def fmt_usd(v):
    try:
        f = float(v)
    except Exception:
        return str(v)
    a = abs(f)
    if a >= 1e8:
        return f"{f / 1e8:,.2f} 亿"
    if a >= 1e4:
        return f"{f / 1e4:,.1f} 万"
    return f"{f:,.0f}"


def _opener(proxy):
    handlers = [urllib.request.HTTPSHandler(context=CTX)]
    p = (proxy or "").strip()
    if p:
        handlers.insert(0, urllib.request.ProxyHandler({"http": p, "https": p}))
    return urllib.request.build_opener(*handlers)


def http_json(url, payload=None, proxy=None, timeout=25, retries=3):
    last = None
    for _ in range(retries):
        try:
            data = json.dumps(payload).encode() if payload is not None else None
            headers = {"User-Agent": UA, "accept": "application/json, text/plain, */*",
                       "clienttype": "web", "lang": "zh-CN"}
            if data:
                headers["content-type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers,
                                         method="POST" if data else "GET")
            raw = _opener(proxy).open(req, timeout=timeout).read().decode("utf-8", "ignore")
            return json.loads(raw)
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise last


# ------------------------------------------------------------------ Hyperliquid

def hl_positions(addr, proxy=None):
    d = http_json(HL_INFO, {"type": "clearinghouseState", "user": addr}, proxy)
    ms = d.get("marginSummary") or {}
    out = {
        "platform": "hyperliquid",
        "equity": num(ms.get("accountValue")),
        "notional": num(ms.get("totalNtlPos")),
        "margin_used": num(ms.get("totalMarginUsed")),
        "positions": [],
    }
    for item in d.get("assetPositions") or []:
        p = item.get("position") or {}
        szi = num(p.get("szi"))
        if abs(szi) < 1e-12:
            continue
        lev = p.get("leverage") or {}
        out["positions"].append({
            "platform": "hyperliquid",
            "symbol": p.get("coin") or "",
            "side": "long" if szi > 0 else "short",
            "qty": abs(szi),
            "entry": num(p.get("entryPx")),
            "mark": None,
            "position_value": num(p.get("positionValue")),
            "lever": lev.get("value") or "",
            "liq_px": num(p.get("liquidationPx")),
            "upl": num(p.get("unrealizedPnl")),
            "roe": num(p.get("returnOnEquity")) * 100,
            "raw_key": f"{p.get('coin')}|{'long' if szi > 0 else 'short'}",
        })
    return out


def hl_fills(addr, proxy=None):
    d = http_json(HL_INFO, {"type": "userFills", "user": addr, "aggregateByTime": False}, proxy)
    rows = d if isinstance(d, list) else []
    out = []
    for f in rows:
        out.append({
            "tid": f.get("tid"),
            "time": int(f.get("time") or 0),
            "symbol": f.get("coin") or "",
            "side": "buy" if f.get("side") == "B" else "sell",
            "px": num(f.get("px")),
            "sz": num(f.get("sz")),
            "dir": f.get("dir") or "",
            "closed_pnl": num(f.get("closedPnl")),
            "notional": num(f.get("px")) * num(f.get("sz")),
        })
    out.sort(key=lambda x: x["time"])
    return out


def hl_portfolio(addr, proxy=None):
    """权益历史曲线 [[ts_ms, value], ...]（合约面板权益曲线/回撤用）。

    HL 返回按周期分桶（week/month/allTime，值为 accountValueHistory），
    取 allTime 全量，窗口过滤交给前端/API。
    """
    d = http_json(HL_INFO, {"type": "portfolio", "user": addr}, proxy)
    buckets = {}
    if isinstance(d, list):
        for item in d:
            if isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[1], dict):
                buckets[str(item[0])] = item[1]
            elif isinstance(item, dict):
                buckets[str(item.get("period") or item.get("name") or "")] = item
    hist = []
    for key in ("allTime", "month", "week"):
        b = buckets.get(key)
        if b:
            hist = b.get("accountValueHistory") or []
            if hist:
                break
    if not hist:
        for b in buckets.values():
            hist = b.get("accountValueHistory") or b.get("pnlHistory") or []
            if hist:
                break
    out = []
    for pt in hist:
        try:
            out.append([int(pt[0]), float(pt[1])])
        except Exception:
            continue
    out.sort(key=lambda x: x[0])
    return out


def hl_mids(coins, proxy=None):
    if not coins:
        return {}
    try:
        d = http_json(HL_INFO, {"type": "allMids"}, proxy)
        return {c: num(d.get(c)) for c in coins if c in d}
    except Exception:
        return {}


# ------------------------------------------------------------------ 币安

def binance_positions(pid, proxy=None):
    url = f"{BINANCE}/bapi/futures/v1/friendly/future/copy-trade/lead-data/positions?portfolioId={pid}"
    d = http_json(url, None, proxy)
    if d.get("success") is False or d.get("code") not in ("000000", None):
        raise RuntimeError(f"Binance: {d.get('message') or d.get('code')}")
    out = {"platform": "binance", "equity": None, "notional": 0.0, "positions": []}
    for p in d.get("data") or []:
        if not isinstance(p, dict):
            continue
        amt = num(p.get("positionAmount"))
        if abs(amt) < 1e-12:
            continue
        ps = (p.get("positionSide") or "BOTH").upper()
        e, m, u = num(p.get("entryPrice")), num(p.get("markPrice")), num(p.get("unrealizedProfit"))
        if ps == "LONG":
            side = "long"
        elif ps == "SHORT":
            side = "short"
        else:
            side = "long" if (m - e) * u >= 0 else "short" if e and u else ""
        nv = abs(num(p.get("notionalValue")))
        out["notional"] += nv
        out["positions"].append({
            "platform": "binance",
            "symbol": p.get("symbol") or "",
            "side": side,
            "qty": abs(amt),
            "entry": e,
            "mark": m,
            "position_value": nv,
            "lever": p.get("leverage") or "",
            "liq_px": num(p.get("liquidationPrice")),
            "upl": u,
            "roe": 0.0,
            "raw_key": f"{p.get('symbol')}|{side}",
        })
    return out


# ------------------------------------------------------------------ 币安

def binance_fills(pid, proxy=None):
    """币安带单成交流水（bapi 官方接口，旧项目 orderwatch 生产验证数月）。

    逐笔：时间/币种/方向/均价/数量/已实现盈亏。软限流（11012005）单 tick 放弃下轮补。
    翻页取最近 3 页（150 笔，覆盖活跃交易员约 6-8 周）；该接口无 orderId，
    tid 用 时间|币种|方向|数量|均价 并在同 tick 同键时追加序号防重。
    """
    if not pid:
        raise RuntimeError("未配置 portfolio_id")
    url = f"{BINANCE}/bapi/futures/v1/friendly/future/copy-trade/lead-portfolio/order-history"
    orders = []
    for page in (1, 2, 3):
        d = None
        for attempt in range(3):  # 软限流 11012005 在 tick 内退避重试（6s/12s，旧 orderwatch 验证策略）
            if attempt:
                time.sleep(6 * attempt)
            d = http_json(url, {"portfolioId": int(pid), "pageNumber": page, "pageSize": 50}, proxy)
            if d.get("code") in ("000000", None):
                break
            if str(d.get("code")) != "11012005":
                raise RuntimeError(f"Binance: {d.get('message') or d.get('code')}")
        if d.get("code") not in ("000000", None):
            raise RuntimeError(f"Binance: {d.get('message') or d.get('code')}")
        items = ((d.get("data") or {}).get("list") or [])
        orders.extend(items)
        if len(items) < 50:
            break
        time.sleep(1)
    out = []
    seen_tid = set()
    for o in orders:
        qty, px = num(o.get("executedQty")), num(o.get("avgPrice"))
        ps = (o.get("positionSide") or "LONG").upper()
        side_raw = (o.get("side") or "").upper()
        is_open = (side_raw, ps) in (("BUY", "LONG"), ("SELL", "SHORT"))
        sym = (o.get("symbol") or "")
        for suf in ("USDT", "USDC", "USD"):
            if sym.endswith(suf):
                sym = sym[:-len(suf)]
                break
        tid = f"{o.get('orderTime')}|{sym}|{side_raw}|{qty}|{px}"
        n = 1
        while tid in seen_tid:
            tid = f"{o.get('orderTime')}|{sym}|{side_raw}|{qty}|{px}#{n}"
            n += 1
        seen_tid.add(tid)
        out.append({
            "tid": tid,
            "time": int(o.get("orderTime") or 0),
            "symbol": sym,
            "side": "buy" if side_raw == "BUY" else "sell",
            "px": px,
            "sz": qty,
            "dir": ("Open " if is_open else "Close ") + ps.capitalize(),
            "closed_pnl": num(o.get("totalPnl")),
            "notional": px * qty,
        })
    out.sort(key=lambda x: x["time"])
    return out


# ------------------------------------------------------------------ OKX

def okx_positions(code, proxy=None):
    url = f"{OKX}/api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode={code}"
    d = http_json(url, None, proxy)
    if d.get("code") != "0":
        raise RuntimeError(f"OKX: {d.get('msg') or d.get('code')}")
    out = {"platform": "okx", "equity": None, "notional": 0.0, "positions": []}
    for p in d.get("data") or []:
        if not p:
            continue
        side = (p.get("posSide") or "").lower()
        o, m, u = num(p.get("openAvgPx")), num(p.get("markPx")), num(p.get("upl"))
        if side not in ("long", "short"):
            side = "long" if (m - o) * u >= 0 else "short" if o and u else ""
        nv = num(p.get("notionalUsd")) or abs(num(p.get("subPos")) * m)
        out["notional"] += nv
        out["positions"].append({
            "platform": "okx",
            "symbol": p.get("instId") or "",
            "side": side,
            "qty": num(p.get("subPos")),
            "entry": o,
            "mark": m,
            "position_value": nv,
            "lever": p.get("lever") or "",
            "liq_px": num(p.get("liqPx")),
            "upl": u,
            "roe": num(p.get("uplRatio")) * 100,
            "raw_key": f"{p.get('instId')}|{side}",
        })
    return out


# ------------------------------------------------------------------ 统一取数

def snapshot(trader):
    platform = (trader.get("platform") or "").lower()
    proxy = trader.get("proxy", None)
    if platform == "hyperliquid":
        addr = (trader.get("address") or "").strip()
        if not addr:
            raise RuntimeError("未配置 address")
        snap = hl_positions(addr, proxy)
        mids = hl_mids([p["symbol"] for p in snap["positions"]], proxy)
        for p in snap["positions"]:
            p["mark"] = mids.get(p["symbol"]) or (p["position_value"] / p["qty"] if p["qty"] else 0)
        try:
            snap["curve"] = hl_portfolio(addr, proxy)
        except Exception:
            snap["curve"] = []
        return snap
    if platform == "binance":
        pid = (trader.get("portfolio_id") or "").strip()
        if not pid:
            import re
            m = re.search(r"lead-details/(\d{6,25})", trader.get("link") or "")
            pid = m.group(1) if m else ""
        if not pid:
            raise RuntimeError("未配置 portfolio_id")
        return binance_positions(pid, proxy)
    if platform == "okx":
        code = (trader.get("unique_code") or "").strip()
        if not code:
            raise RuntimeError("未配置 unique_code")
        return okx_positions(code, proxy)
    raise RuntimeError(f"未知平台 {platform}")


def diff_positions(prev, cur):
    """持仓差分 -> open/close/add/reduce 事件列表。"""
    events = []
    for k, p in cur.items():
        if k not in prev:
            events.append({"type": "open", "pos": p})
        else:
            q0, q1 = num(prev[k].get("qty")), num(p.get("qty"))
            if q0 and abs(q1 - q0) / q0 > 0.02:
                events.append({"type": "add" if q1 > q0 else "reduce",
                               "pos": p, "prev": prev[k]})
    for k, p in prev.items():
        if k not in cur:
            events.append({"type": "close", "pos": p})
    return events


# ------------------------------------------------------------------ 事件文案

ACT_CN = {"open": "新开仓", "close": "平仓", "add": "加仓", "reduce": "减仓"}


def pos_body(p, prev=None):
    body = (f"{SIDE_CN.get(p['side'], '?')} {p.get('lever')}x 仓 {fmt(p['qty'])} "
            f"均价 {fmt(p['entry'])} 现价 {fmt(p.get('mark'))} "
            f"名义 ${fmt_usd(p['position_value'])}")
    if prev is not None:
        body = f"仓 {fmt(prev['qty'])} → {fmt(p['qty'])}｜" + body
    return body


def hl_dir_cn(d):
    d = d or ""
    if "Liquidat" in d:
        return "强平"
    if ">" in d:
        return "反手"
    if d.startswith("Open"):
        return "开仓"
    if d.startswith("Close"):
        return "平仓"
    if "Long" in d:
        return "多单"
    if "Short" in d:
        return "空单"
    return d or "成交"


def fill_text(f):
    return (f"{hl_dir_cn(f['dir'])} {f['symbol']} {'买' if f['side'] == 'buy' else '卖'}"
            f" {fmt(f['sz'])} @ {fmt(f['px'])}"
            f"｜名义 ${fmt_usd(f['notional'])}"
            + (f"｜已实现 {f['closed_pnl']:+,.0f}" if f["closed_pnl"] else ""))


# ------------------------------------------------------------------ 一轮采集

def collect_trader(trader, tstate):
    """采集一个交易员，返回 (events, snapshot, tstate更新后)。

    events: list of dict {type, title, body, link, data}
    首次运行只建立基线不产出事件（避免开服刷屏）。
    """
    name = trader.get("name") or "未命名"
    platform = (trader.get("platform") or "").lower()
    link = trader.get("link") or ""
    snap = snapshot(trader)
    cur = {p["raw_key"]: p for p in snap["positions"]}
    prev = tstate.get("positions", {})
    initialized = tstate.get("initialized", False)

    events = []

    if platform == "hyperliquid":
        addr = trader.get("address")
        fills = hl_fills(addr, trader.get("proxy", None))
        snap["fills"] = fills[-200:]  # 合约面板交易记录用（含时间线/胜率/回撤计算）
        seen = set(tstate.get("seen_tids") or [])
        new = [f for f in fills if f["tid"] not in seen]
        if not initialized:
            tstate["seen_tids"] = [f["tid"] for f in fills][-3000:]
            tstate["positions"] = cur
            tstate["initialized"] = True
            tstate["snapshot"] = _snap_brief(snap)
            return [], snap, tstate
        if new:
            for f in new:
                events.append({
                    "type": "fill",
                    "title": f"【{name}】成交 {f['symbol']}",
                    "body": fill_text(f),
                    "link": link,
                    "data": {"trader": name, "platform": platform,
                             "address": trader.get("address", ""), **f},
                })
        tstate["seen_tids"] = list(dict.fromkeys(
            (tstate.get("seen_tids") or []) + [f["tid"] for f in new]))[-3000:]
    elif platform == "binance":
        # 币安带单成交流水（bapi 官方接口，旧项目 orderwatch 生产验证）：与 HL 同款 fills
        pid = (trader.get("portfolio_id") or "").strip()
        if not pid:
            import re as _re
            m = _re.search(r"lead-details/(\d{6,25})", trader.get("link") or "")
            pid = m.group(1) if m else ""
        try:
            bfills = binance_fills(pid, trader.get("proxy", None))
            snap["fills"] = bfills[-200:]
            snap["fills_note"] = "币安带单成交流水（bapi 官方接口）"
        except Exception:
            # 失败保留上次成功数据（币安限流是瞬时的，不清空——用户看到"没数据"的元凶），
            # 无历史则如实标注，下一轮自动重试；bfills 必须置空列表，
            # 否则下方 seen_tids 建基线处引用未赋值变量直接崩掉整个 tick
            bfills = []
            last_good = ((tstate.get("snapshot") or {}).get("fills")) or []
            snap["fills"] = last_good
            snap["fills_note"] = ("币安成交流水暂不可用（限流/网络），显示最近成功数据"
                                  if last_good else "币安成交流水拉取失败，下轮自动重试")
        # 成交进动态流（与 HL 同口径）；老状态无 seen_tids 时静默建基线，不补发历史（防刷屏）
        if tstate.get("seen_tids") is None:
            tstate["seen_tids"] = [f["tid"] for f in bfills][-3000:]
        else:
            seen = set(tstate.get("seen_tids") or [])
            for f in bfills:
                if f["tid"] in seen:
                    continue
                events.append({
                    "type": "fill",
                    "title": f"【{name}】成交 {f['symbol']}",
                    "body": fill_text(f),
                    "link": link,
                    "data": {"trader": name, "platform": platform,
                             "address": trader.get("address", ""), **f},
                })
            tstate["seen_tids"] = list(dict.fromkeys(
                (tstate.get("seen_tids") or []) + [f["tid"] for f in bfills]))[-3000:]
        if not initialized:
            tstate["positions"] = cur
            tstate["initialized"] = True
            tstate["snapshot"] = _snap_brief(snap)
            return [], snap, tstate
    else:
        snap["fills"] = []
        snap["fills_note"] = "OKX 带单页不公开逐笔成交，仅持仓差分"
        if not initialized:
            tstate["positions"] = cur
            tstate["initialized"] = True
            tstate["snapshot"] = _snap_brief(snap)
            return [], snap, tstate

    for ev in diff_positions(prev, cur):
        p = ev["pos"]
        act = ACT_CN[ev["type"]]
        events.append({
            "type": ev["type"],
            "title": f"【{name}】{act} {p['symbol']}",
            "body": pos_body(p, ev.get("prev")),
            "link": link,
            "data": {"trader": name, "platform": p["platform"],
                     "address": trader.get("address", ""), **p},
        })

    tstate["positions"] = cur
    tstate["snapshot"] = _snap_brief(snap)
    tstate["last_scan"] = time.time()
    return events, snap, tstate


def _snap_brief(snap):
    return {
        "platform": snap.get("platform"),
        "equity": snap.get("equity"),
        "notional": snap.get("notional"),
        "margin_used": snap.get("margin_used"),
        "pnl": snap.get("pnl") or {},
        "curve": snap.get("curve") or [],
        "fills": snap.get("fills") or [],
        "fills_note": snap.get("fills_note") or "",
        "n_positions": len(snap.get("positions") or []),
        "positions": snap.get("positions") or [],
    }
