# -*- coding: utf-8 -*-
"""
告警规则 + AI 聚合（规则版 v1，不接 LLM）。

告警（写入 kind="alert" 事件）：
  big_open    大额开单：新开仓名义 ≥ min_notify_notional（默认 $100K）
  liquidation 清算风险：持仓标记价距强平价 < 5%
  repeat_mention 连续提及：同一 KOL 1h 内对同一币种提及 ≥ 3 次
  close_pnl   大额平仓：平仓（事件）——通知即可

AI 聚合（/api/ai-insight 每次请求实时计算，不落库）：
  - 近 1h 各 KOL 币种提及频次 top
  - 各交易员近期加仓/开仓动态
  - 清算风险持仓提示
"""

import time

from collectors import traders as T


# ------------------------------------------------------------------ 告警

def check_trade_event(ev, cfg, state):
    """对一条合约事件（open/close/add/reduce/fill）产出 0..n 条告警事件。"""
    alerts = []
    name = ev["data"].get("trader") or ev["source"]
    min_notify = float(cfg.get("min_notify_notional") or 100000)
    ts = time.time()

    if ev["type"] in ("open", "add"):
        notional = float(ev["data"].get("position_value") or 0)
        if notional >= min_notify:
            alerts.append({
                "type": "alert",
                "title": f"【{name}】大额{'开仓' if ev['type'] == 'open' else '加仓'} {ev['data'].get('symbol', '')}",
                "body": ev["body"],
                "link": ev.get("link", ""),
                "data": {"category": "big_open", "level": "red",
                         "trader": name, "ref": ev["data"]},
            })

    # 清算风险：用持仓快照里的强平价（mark 来自事件或快照）
    p = ev["data"]
    liq = p.get("liq_px") or 0
    mark = p.get("mark") or 0
    if liq and mark:
        dist = abs(mark - liq) / mark * 100
        if dist < 5:
            key = f"liqwarn|{name}|{p.get('symbol')}"
            last = state.get(key) or 0
            if ts - last > 3600:  # 同一持仓 1h 只报一次
                state[key] = ts
                side_cn = T.SIDE_CN.get(p.get("side"), "?")
                alerts.append({
                    "type": "alert",
                    "title": f"【{name}】{p.get('symbol', '')} {side_cn}单接近清算价",
                    "body": (f"标记价 {T.fmt(mark)} · 清算价 {T.fmt(liq)} · 距离 {dist:.1f}%"),
                    "link": ev.get("link", ""),
                    "data": {"category": "liquidation", "level": "amber",
                             "trader": name, "symbol": p.get("symbol"), "dist": dist},
                })

    if ev["type"] == "close":
        pnl = float(p.get("upl") or 0)
        icon = "📈" if pnl >= 0 else "📉"
        alerts.append({
            "type": "alert",
            "title": f"{icon} 【{name}】平仓 {p.get('symbol', '')}",
            "body": ev["body"],
            "link": ev.get("link", ""),
            "data": {"category": "close_pnl", "level": "red" if pnl >= 0 else "green",
                     "trader": name, "pnl": pnl},
        })
    return alerts


def check_tweet_event(ev, cfg, state):
    """同一 KOL 1h 内对同一币种提及 ≥ 3 次 -> 连续提及告警。"""
    alerts = []
    d = ev["data"]
    kol = d.get("kol") or ev["source"]
    coins = d.get("coins") or []
    if not coins:
        return alerts
    now = time.time()
    window = 3600
    need = 3
    for coin in coins[:3]:
        key = f"mentions|{kol}|{coin}"
        hist = [t for t in (state.get(key) or []) if now - t < window]
        hist.append(now)
        state[key] = hist
        if len(hist) == need:
            alerts.append({
                "type": "alert",
                "title": f"【{kol}】连续提及 ${coin}",
                "body": f"近 1 小时内第 {need} 次提及 ${coin}",
                "link": ev.get("link", ""),
                "data": {"category": "repeat_mention", "level": "sky",
                         "kol": kol, "coin": coin, "count": need},
            })
    return alerts


# ------------------------------------------------------------------ AI 聚合

def ai_insight(store, cfg):
    """近 1h 聚合，返回设计稿口径的 AI 洞察文本与结构化摘要。"""
    now = time.time()
    hour_ago = now - 3600

    mentions = {}
    for ev in store.latest_events(kind="tweet", limit=200):
        if ev["ts"] < hour_ago:
            continue
        kol = ev["data"].get("kol") or ev["source"]
        for coin in ev["data"].get("coins") or []:
            k = (kol, coin)
            mentions[k] = mentions.get(k, 0) + 1

    top_mentions = sorted(mentions.items(), key=lambda kv: -kv[1])[:5]

    trades = []
    for ev in store.latest_events(kind="fill", limit=50) + store.latest_events(kind="add", limit=50):
        if ev["ts"] < hour_ago:
            continue
        trades.append(ev)

    liq_risks = []
    for ev in store.latest_events(kind="alert", limit=50):
        if ev["data"].get("category") == "liquidation":
            liq_risks.append(ev)

    parts = []
    if top_mentions:
        kols = "、".join(f"@{k[0]}（${k[1]}×{v}）" for k, v in top_mentions[:3])
        parts.append(f"近 1 小时提及热度：{kols}")
    if trades:
        t0 = trades[0]["data"]
        parts.append(f"交易员 {t0.get('trader', '')} 最新操作 {t0.get('symbol', '')}（{trades[0]['title']}）")
    if liq_risks:
        r = liq_risks[0]["data"]
        parts.append(f"风险提示：{r.get('trader', '')} {r.get('symbol', '')} 空单距清算价 {r.get('dist', 0):.1f}%，留意被动平仓引发波动")

    return {
        "generated_at": now,
        "window": "1h",
        "headline": "；".join(parts) if parts else "近 1 小时无显著信号，继续观察。",
        "top_mentions": [{"kol": k[0], "coin": k[1], "count": v} for k, v in top_mentions],
        "recent_trades": [{"title": e["title"], "ts": e["ts"]} for e in trades[:5]],
        "risks": [{"trader": e["data"].get("trader"), "symbol": e["data"].get("symbol"),
                   "dist": e["data"].get("dist")} for e in liq_risks[:3]],
    }
