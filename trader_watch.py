# -*- coding: utf-8 -*-
"""
交易员监控：持仓 + 成交记录 -> 控制台 / Bark

数据源（全部公开接口，不需要 API key、不需要登录）
  Hyperliquid   POST https://api.hyperliquid.xyz/info
        {"type":"clearinghouseState","user":"0x..."}   持仓、权益、强平价
        {"type":"userFills","user":"0x..."}            成交流水（最近 2000 笔，含已实现盈亏/手续费）
        {"type":"portfolio","user":"0x..."}            1d / 7d / 30d 盈亏曲线
  币安   GET /bapi/futures/v1/friendly/future/copy-trade/lead-data/positions?portfolioId=xxx
        （只公开持仓，无成交流水 → 用持仓差分还原「开/平/加/减」）
  OKX    GET /api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode=xxx

用法
  python trader_watch.py --once          跑一轮，打印报告
  python trader_watch.py --loop          常驻轮询（间隔 config.poll_seconds）
  python trader_watch.py --fills 30      只看各交易员最近 30 笔成交
  python trader_watch.py --once --no-push   跑一轮但不推 Bark
  python trader_watch.py --test          发一条自检推送（验证通道）
  python trader_watch.py --replay        补发失败队列里的消息

产物
  state_watch.json       每个交易员上次的持仓快照 + 已读成交游标
  data/journal-YYYY-MM.jsonl   全部事件留痕（新开/平仓/加减仓/成交/推送失败）
  data/push_queue.jsonl  推送失败待补发
  logs/watch.log         运行日志
"""

import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
STATE_PATH = os.path.join(BASE, "state_watch.json")
DATA_DIR = os.path.join(BASE, "data")
LOG_DIR = os.path.join(BASE, "logs")
LOG_PATH = os.path.join(LOG_DIR, "watch.log")

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HL_INFO = "https://api.hyperliquid.xyz/info"
BINANCE = "https://www.binance.com"
OKX = "https://www.okx.com"

_CFG = {}
STATE = {}


# ------------------------------------------------------------------ 基础

def log(msg, echo=True):
    os.makedirs(LOG_DIR, exist_ok=True)
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    if echo:
        try:
            print(line)
        except Exception:
            pass
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def opener(proxy=None):
    handlers = [urllib.request.HTTPSHandler(context=CTX)]
    p = (proxy if proxy is not None else (_CFG.get("proxy") or "")).strip()
    if p:
        handlers.insert(0, urllib.request.ProxyHandler({"http": p, "https": p}))
    return urllib.request.build_opener(*handlers)


def http_json(url, payload=None, proxy=None, timeout=25, retries=3):
    """payload 不为 None 时走 POST，否则 GET。"""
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
            raw = opener(proxy).open(req, timeout=timeout).read().decode("utf-8", "ignore")
            return json.loads(raw)
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise last


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def append_journal(rec):
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, f"journal-{datetime.now():%Y-%m}.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def num(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


def fmt(v, digits=None):
    """价格/金额格式化。"""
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


def ts_text(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%m-%d %H:%M:%S")
    except Exception:
        return str(ms)


# ------------------------------------------------------------------ Hyperliquid

def hl_positions(addr, proxy=None):
    d = http_json(HL_INFO, {"type": "clearinghouseState", "user": addr}, proxy)
    ms = d.get("marginSummary") or {}
    out = {
        "platform": "hyperliquid",
        "equity": num(ms.get("accountValue")),
        "notional": num(ms.get("totalNtlPos")),
        "margin_used": num(ms.get("totalMarginUsed")),
        "withdrawable": num(d.get("withdrawable")),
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
            "mark": None,                       # 由 fills/mid 补，见 enrich
            "position_value": num(p.get("positionValue")),
            "lever": lev.get("value") or "",
            "margin_used": num(p.get("marginUsed")),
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
            "fee": num(f.get("fee")),
            "notional": num(f.get("px")) * num(f.get("sz")),
            "start_pos": f.get("startPosition"),
        })
    out.sort(key=lambda x: x["time"])
    return out


def hl_portfolio(addr, proxy=None):
    """返回 {'day': 盈亏, 'week': 盈亏, 'month': 盈亏, 'accountValue': 当前权益}"""
    d = http_json(HL_INFO, {"type": "portfolio", "user": addr}, proxy)
    res = {}
    if not isinstance(d, list):
        return res
    for item in d:
        name = item.get("name") or ""
        hist = item.get("pnlHistory") or []
        if hist:
            pnl = num(hist[-1][1]) - num(hist[0][1])
            res[name] = pnl
    return res


def hl_mids(coins):
    """取现货中间价，给 HL 持仓补现价。"""
    if not coins:
        return {}
    try:
        d = http_json(HL_INFO, {"type": "allMids"}, None)
        return {c: num(d.get(c)) for c in coins if c in d}
    except Exception:
        return {}


# ------------------------------------------------------------------ 币安

def binance_positions(pid, proxy=None):
    url = f"{BINANCE}/bapi/futures/v1/friendly/future/copy-trade/lead-data/positions?portfolioId={pid}"
    d = http_json(url, None, proxy)
    if d.get("success") is False or d.get("code") not in ("000000", None):
        raise RuntimeError(f"Binance: {d.get('message') or d.get('code')}")
    out = {"platform": "binance", "equity": None, "notional": 0.0,
           "margin_used": None, "withdrawable": None, "positions": []}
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
            "margin_used": num(p.get("isolatedMargin")),
            "liq_px": num(p.get("liquidationPrice")),
            "upl": u,
            "roe": (u / num(p.get("isolatedMargin")) * 100) if num(p.get("isolatedMargin")) else 0.0,
            "raw_key": f"{p.get('symbol')}|{side}",
        })
    return out


# ------------------------------------------------------------------ OKX

def okx_positions(code, proxy=None):
    url = f"{OKX}/api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode={code}"
    d = http_json(url, None, proxy)
    if d.get("code") != "0":
        raise RuntimeError(f"OKX: {d.get('msg') or d.get('code')}")
    out = {"platform": "okx", "equity": None, "notional": 0.0,
           "margin_used": None, "withdrawable": None, "positions": []}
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
            "margin_used": num(p.get("margin")),
            "liq_px": num(p.get("liqPx")),
            "upl": u,
            "roe": num(p.get("uplRatio")) * 100,
            "raw_key": f"{p.get('instId')}|{side}",
        })
    return out


# ------------------------------------------------------------------ 统一取数

def snapshot(trader):
    platform = (trader.get("platform") or "").lower()
    proxy = trader.get("proxy", None)          # 交易员级代理覆盖，null 表示沿用全局
    if platform == "hyperliquid":
        addr = (trader.get("address") or "").strip()
        if not addr:
            raise RuntimeError("未配置 address")
        snap = hl_positions(addr, proxy)
        mids = hl_mids([p["symbol"] for p in snap["positions"]])
        for p in snap["positions"]:
            p["mark"] = mids.get(p["symbol"]) or (p["position_value"] / p["qty"] if p["qty"] else 0)
        try:
            snap["pnl"] = hl_portfolio(addr, proxy)
        except Exception:
            snap["pnl"] = {}
        return snap
    if platform == "binance":
        pid = (trader.get("portfolio_id") or "").strip()
        if not pid:  # 允许只在 link 里贴带单链接，自动抠出 id
            import re
            m = re.search(r"lead-details/(\d{6,25})", trader.get("link") or "")
            pid = m.group(1) if m else ""
        if not pid:
            raise RuntimeError("未配置 portfolio_id（币安带单链接里的那串数字）")
        return binance_positions(pid, proxy)
    if platform == "okx":
        code = (trader.get("unique_code") or "").strip()
        if not code:
            raise RuntimeError("未配置 unique_code")
        return okx_positions(code, proxy)
    raise RuntimeError(f"未知平台 {platform}")


# ------------------------------------------------------------------ 事件识别

SIDE_CN = {"long": "多", "short": "空", "": "方向待定"}


def diff_positions(trader, prev, cur):
    """币安 / OKX：用持仓差分还原开平加减。"""
    events = []
    name = trader.get("name")
    for k, p in cur.items():
        if k not in prev:
            events.append({"type": "open", "trader": name, "platform": p["platform"], "pos": p})
        else:
            q0, q1 = num(prev[k].get("qty")), num(p.get("qty"))
            if q0 and abs(q1 - q0) / q0 > 0.02:
                events.append({"type": "add" if q1 > q0 else "reduce", "trader": name,
                               "platform": p["platform"], "pos": p, "prev": prev[k]})
    for k, p in prev.items():
        if k not in cur:
            events.append({"type": "close", "trader": name, "platform": p["platform"], "pos": p})
    return events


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
    return (f"{hl_dir_cn(f['dir'])} {f['symbol']} {f['side'] == 'buy' and '买' or '卖'}"
            f" {fmt(f['sz'])} @ {fmt(f['px'])}"
            f"｜名义 ${fmt_usd(f['notional'])}"
            + (f"｜已实现 {f['closed_pnl']:+,.0f}" if f["closed_pnl"] else ""))


# ------------------------------------------------------------------ 推送

QUEUE_PATH = os.path.join(DATA_DIR, "push_queue.jsonl")


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return opener(None).open(req, timeout=timeout).read().decode("utf-8", "ignore")


def _bark_send(title, body, link=None, cfg=None):
    """https 失败退回 http。返回 (ok, err)。"""
    cfg = cfg or _CFG
    key = (cfg.get("bark_key") or "").strip()
    server = (cfg.get("bark_server") or "https://api.day.app").rstrip("/")
    q = urllib.parse.quote
    params = {"group": cfg.get("bark_group", "交易信号"),
              "sound": cfg.get("sound", "alarm"), "level": "timeSensitive"}
    if link:
        params["url"] = link
    path = f"/{key}/{q(title)}/{q(body)}?{urllib.parse.urlencode(params)}"
    err = ""
    for base in (server, server.replace("https://", "http://")):
        try:
            resp = _get(base + path)
            if '"code":200' in resp or '"code": 200' in resp:
                return True, ""
            err = resp[:120]
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
    return False, err


def _telegram_send(title, body, link=None, cfg=None):
    cfg = cfg or _CFG
    tg = cfg.get("telegram") or {}
    token, chat = (tg.get("bot_token") or "").strip(), (tg.get("chat_id") or "").strip()
    if not token or not chat:
        return False, "未配置"
    text = f"*{title}*\n{body}" + (f"\n{link}" if link else "")
    payload = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                      "parse_mode": "Markdown", "disable_web_page_preview": "true"}).encode()
    try:
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                     data=payload, headers={"User-Agent": UA})
        resp = opener(None).open(req, timeout=15).read().decode("utf-8", "ignore")
        return ('"ok":true' in resp), "" if '"ok":true' in resp else resp[:120]
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def bark(title, body, link=None, cfg=None):
    """多通道推送；全挂则入补发队列。"""
    cfg = cfg or _CFG
    channels = cfg.get("channels") or ["bark"]
    dry = not (cfg.get("bark_key") or (cfg.get("telegram") or {}).get("bot_token"))
    if dry:
        log(f"[DRY-RUN] {title} | {body}")
        return True

    errs = []
    for ch in channels:
        if ch == "bark":
            ok, err = _bark_send(title, body, link, cfg)
        elif ch == "telegram":
            ok, err = _telegram_send(title, body, link, cfg)
        else:
            ok, err = False, f"未知通道 {ch}"
        if ok:
            log(f"push ok({ch}) {title}", echo=False)
            return True
        errs.append(f"{ch}:{err}")

    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "title": title, "body": body, "link": link}
    append_journal({"type": "push_failed", **rec})
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log(f"push 全部失败（已入队待补发） {' | '.join(errs)}", echo=False)
    return False


def replay_queue():
    """把队列里的消息重发一遍，成功即删除。"""
    if not os.path.exists(QUEUE_PATH):
        print("补发队列为空")
        return
    rows = [json.loads(x) for x in open(QUEUE_PATH, encoding="utf-8") if x.strip()]
    if not rows:
        print("补发队列为空")
        return
    left = []
    ok = 0
    for r in rows:
        if bark(r["title"], r["body"], r.get("link")):
            ok += 1
        else:
            left.append(r)
    with open(QUEUE_PATH, "w", encoding="utf-8") as f:
        for r in left:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"补发 {ok} 条，剩余 {len(left)} 条")


# ------------------------------------------------------------------ 报告

def pos_line(p):
    pnl_txt = f"浮盈 {p['upl']:+,.0f}" + (f"（{p['roe']:+.1f}%）" if p.get("roe") else "")
    liq = f"｜强平 {fmt(p['liq_px'])}" if p.get("liq_px") else ""
    return (f"  {p['symbol']:<12} {SIDE_CN.get(p.get('side'), '?'):<2} "
            f"{str(p.get('lever')) + 'x':<5} 仓 {fmt(p['qty'])}  "
            f"均价 {fmt(p['entry'])}  现价 {fmt(p.get('mark'))}  "
            f"名义 ${fmt_usd(p['position_value'])}{liq}  {pnl_txt}")


def print_snapshot(trader, snap):
    name = trader.get("name") or "未命名"
    plat = {"hyperliquid": "Hyperliquid", "binance": "币安", "okx": "OKX"}.get(snap["platform"], snap["platform"])
    head = f"【{name} · {plat}】"
    if snap.get("equity"):
        head += f" 权益 ${fmt_usd(snap['equity'])}"
    if snap.get("notional"):
        head += f" 名义 ${fmt_usd(snap['notional'])}"
        if snap.get("equity"):
            head += f"（{snap['notional'] / snap['equity']:.1f}x）"
    pnl = snap.get("pnl") or {}
    if pnl.get("day") is not None:
        head += f"｜日内 {pnl['day']:+,.0f}｜周 {pnl.get('week', 0):+,.0f}｜月 {pnl.get('month', 0):+,.0f}"
    print(head)
    if not snap["positions"]:
        print("  无持仓")
    for p in sorted(snap["positions"], key=lambda x: -abs(x["position_value"])):
        print(pos_line(p))


# ------------------------------------------------------------------ 一轮

def run_once(no_push=False):
    traders = _CFG.get("traders") or []
    min_notify = num(_CFG.get("min_notify_notional"), 100000)
    pushed = 0
    for trader in traders:
        name = trader.get("name") or "未命名"
        platform = (trader.get("platform") or "").lower()
        if not trader.get("enabled", True):
            continue
        try:
            snap = snapshot(trader)
        except Exception as e:
            log(f"{name} 取数失败：{e}")
            continue

        tstate = STATE.setdefault("traders", {}).setdefault(name, {})
        prev = tstate.get("positions", {})
        initialized = tstate.get("initialized", False)
        cur = {p["raw_key"]: p for p in snap["positions"]}

        print_snapshot(trader, snap)

        # ---- Hyperliquid：真实成交流水
        if platform == "hyperliquid":
            addr = trader.get("address")
            try:
                fills = hl_fills(addr, trader.get("proxy", None))
            except Exception as e:
                log(f"{name} 成交拉取失败：{e}")
                fills = []
            seen = set(tstate.get("seen_tids") or [])
            new = [f for f in fills if f["tid"] not in seen]
            if not initialized:
                tstate["seen_tids"] = [f["tid"] for f in fills][-3000:]
                tstate["positions"] = cur
                tstate["initialized"] = True
                log(f"{name} 首次运行，已记录 {len(cur)} 个持仓、{len(fills)} 条成交（不推送）")
                print(f"  近 5 笔：")
                for f in fills[-5:]:
                    print("   ", ts_text(f["time"]), fill_text(f))
                continue

            if new:
                print(f"  新成交 {len(new)} 笔：")
                for f in new[-8:]:
                    print("   ", ts_text(f["time"]), fill_text(f))
                for f in new:
                    append_journal({"ts": datetime.now().isoformat(timespec="seconds"),
                                    "trader": name, "platform": platform, "type": "fill", **f})
                # 聚合同币种同方向，避免高频刷屏
                agg = {}
                for f in new:
                    key = (f["symbol"], hl_dir_cn(f["dir"]))
                    a = agg.setdefault(key, {"n": 0, "notional": 0.0, "px": [], "pnl": 0.0})
                    a["n"] += 1
                    a["notional"] += f["notional"]
                    a["px"].append(f["px"])
                    a["pnl"] += f["closed_pnl"]
                if not no_push:
                    big = {k: v for k, v in agg.items() if v["notional"] >= min_notify}
                    if big:
                        lines = []
                        for (sym, act), v in sorted(big.items(), key=lambda kv: -kv[1]["notional"]):
                            pw = sum(v["px"]) / len(v["px"])
                            s = f"{act}{sym} {v['n']}笔 约${fmt_usd(v['notional'])} @{fmt(pw)}"
                            if v["pnl"]:
                                s += f" 已实现{v['pnl']:+,.0f}"
                            lines.append(s)
                        bark(f"【{name}】新成交 {len(new)} 笔", "；".join(lines[:4]), trader.get("link"))
                        pushed += 1
            tstate["seen_tids"] = list(dict.fromkeys((tstate.get("seen_tids") or []) + [f["tid"] for f in new]))[-3000:]
            tstate["positions"] = cur

        # ---- 币安 / OKX：持仓差分
        else:
            if not initialized:
                tstate["positions"] = cur
                tstate["initialized"] = True
                log(f"{name} 首次运行，已记录 {len(cur)} 个持仓（不推送）")
                continue
            for ev in diff_positions(trader, prev, cur):
                p = ev["pos"]
                rec = {"ts": datetime.now().isoformat(timespec="seconds"), "trader": name,
                       "platform": platform, "type": ev["type"], "symbol": p["symbol"],
                       "side": p["side"], "qty": p["qty"], "entry": p["entry"],
                       "mark": p.get("mark"), "lever": p.get("lever"),
                       "notional": p["position_value"], "upl": p["upl"]}
                append_journal(rec)
                act = {"open": "新开仓", "close": "平仓", "add": "加仓", "reduce": "减仓"}[ev["type"]]
                body = (f"{SIDE_CN.get(p['side'], '?')} {p.get('lever')}x 仓 {fmt(p['qty'])} "
                        f"均价 {fmt(p['entry'])} 现价 {fmt(p.get('mark'))} 名义 ${fmt_usd(p['position_value'])}")
                if ev["type"] in ("add", "reduce"):
                    body = f"仓 {fmt(ev['prev']['qty'])} → {fmt(p['qty'])}｜" + body
                print(f"  ▶ {act} {p['symbol']}：{body}")
                if not no_push:
                    bark(f"【{name}】{act} {p['symbol']}", body, trader.get("link"))
                    pushed += 1
            tstate["positions"] = cur

        tstate["last_scan"] = datetime.now().isoformat(timespec="seconds")

    save_json(STATE_PATH, STATE)
    return pushed


def show_fills(n=20):
    for trader in _CFG.get("traders") or []:
        if (trader.get("platform") or "").lower() != "hyperliquid":
            continue
        name = trader.get("name")
        try:
            fills = hl_fills(trader.get("address"), trader.get("proxy", None))
        except Exception as e:
            print(f"{name} 成交拉取失败：{e}")
            continue
        print(f"\n【{name}】最近 {min(n, len(fills))} 笔成交")
        for f in fills[-n:]:
            print(" ", ts_text(f["time"]), fill_text(f))


def main():
    global _CFG, STATE
    _CFG = load_json(CONFIG_PATH, {})
    if not _CFG:
        print("config.json 不存在或为空")
        return
    STATE = load_json(STATE_PATH, {})

    no_push = "--no-push" in sys.argv
    poll = int(_CFG.get("poll_seconds", 180))

    if "--replay" in sys.argv:
        replay_queue()
        return

    if "--test" in sys.argv:
        n_on = len([t for t in (_CFG.get("traders") or []) if t.get("enabled", True)])
        ok = bark("【监控自检】通道正常",
                  f"交易员持仓监控已就绪，{n_on} 个对象，间隔 {poll}s",
                  (_CFG.get("traders") or [{}])[0].get("link"))
        print("Bark 测试推送：", "ok" if ok else "失败")
        return

    if "--fills" in sys.argv:
        i = sys.argv.index("--fills")
        n = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 and sys.argv[i + 1].isdigit() else 20
        show_fills(n)
        return

    if "--loop" not in sys.argv:
        run_once(no_push=no_push)
        return

    log(f"常驻启动：{len(_CFG.get('traders') or [])} 个交易员，间隔 {poll}s，proxy={_CFG.get('proxy') or '直连'}")
    while True:
        print(f"\n{'=' * 78}\n{datetime.now():%Y-%m-%d %H:%M:%S} 轮询")
        try:
            run_once(no_push=no_push)
        except Exception as e:
            log(f"轮询异常：{e}")
        time.sleep(poll)


if __name__ == "__main__":
    main()