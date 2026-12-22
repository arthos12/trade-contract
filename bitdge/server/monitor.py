# -*- coding: utf-8 -*-
"""
Bitdge 监控主程序（腾讯云常驻）：

  python monitor.py            # 常驻：采集循环 + uvicorn API（同进程）
  python monitor.py --once     # 只跑一轮采集（调试）
  python monitor.py --api-only # 只起 API（调试前端）
  python monitor.py --replay   # 补发推送队列
  python monitor.py --test     # 发一条自检推送

流程：采集器(推特/合约) -> 事件入库 -> 告警规则 -> 转发(Bark/Telegram + WS 广播)
"""

import json
import os
import sys
import threading
import time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

# 以脚本方式运行（systemd: python monitor.py）时，模块名是 __main__；
# api.py 里 import monitor 会再加载一份空配置实例，导致管理接口读不到 _CFG。
# 这里把 __main__ 注册为 "monitor"，保证全进程单实例。
if __name__ == "__main__":
    sys.modules["monitor"] = sys.modules["__main__"]

import analysis
import store
from collectors import traders as T
from collectors import twitter as TW
from push import Pusher

CONFIG_PATH = os.path.join(BASE, "config.json")
DATA_DIR = os.path.join(ROOT, "data")
LOG_DIR = os.path.join(BASE, "logs")
QUEUE_PATH = os.path.join(DATA_DIR, "push_queue.jsonl")

_CFG = {}
_STATE = {}
_pusher = None

_MGMT_LOCK = threading.Lock()


class ManageError(Exception):
    """KOL/交易员名单管理错误。code 对应需求文档：kol_not_found / already_watching / not_found。"""
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def _persist_cfg_accounts():
    """把当前 traders/twitter_accounts 写回 config.json（原子写；不碰盘上其他字段，密钥原位保留）。"""
    with open(CONFIG_PATH, encoding="utf-8") as f:
        disk = json.load(f)
    disk["traders"] = _CFG.get("traders") or []
    disk["twitter_accounts"] = _CFG.get("twitter_accounts") or []
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(disk, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def _next_id(prefix):
    seq = 0
    for grp in ("traders", "twitter_accounts"):
        for it in _CFG.get(grp) or []:
            i = str(it.get("id") or "")
            if len(i) > 1 and i[0] in "kt" and i[1:].isdigit():
                seq = max(seq, int(i[1:]))
    return f"{prefix}{seq + 1}"


def _ensure_ids():
    """启动时给名单项补稳定 id（PATCH/DELETE /api/watchlist/{id} 依赖），有变化即落盘。"""
    changed = False
    for grp, pfx in (("traders", "t"), ("twitter_accounts", "k")):
        for item in _CFG.get(grp) or []:
            if not item.get("id"):
                item["id"] = _next_id(pfx)
                changed = True
    if changed:
        _persist_cfg_accounts()


# ------------------------------------------------------------------ 推特 KOL 增删改（需求 3.2.1）

def _import_recent_tweets(account_cfg, n=10):
    """把该 KOL 最近 n 条推文写入动态流（仅写库不推送，含中文翻译；去重靠采集基线 seen_ids）。

    用于添加 KOL / 更换链接后的即时可见性（用户需求：添加后动态流立刻有内容）。
    """
    from collectors import twitter as TW
    name = account_cfg.get("name") or account_cfg.get("screen_name") or "未命名"
    try:
        tweets, channel = TW.fetch_account(account_cfg, _CFG)
    except Exception as e:
        log(f"回填 {name} 失败：{e}")
        return 0
    tweets = sorted(tweets, key=lambda t: t["created_at"], reverse=True)[:n]
    for t in reversed(tweets):
        data = {"kol": name, **t}
        if _CFG.get("translate_to_zh", True):
            zh = TW.translate_zh(t["text"])
            if zh:
                data["text_zh"] = zh
        store.add_event("tweet", name,
                        f"【{name}】发推",
                        (t["text"][:120] + "…") if len(t["text"]) > 120 else t["text"],
                        t["tweet_url"], data)
    if tweets:
        log(f"回填 {name}：{len(tweets)} 条进动态流（通道 {channel}）")
    return len(tweets)


def add_kol(url, enabled=None):
    """新增 KOL：解析 handle → 查重 → 在线识别（昵称/头像/粉丝）→ 落配置 + 建空采集状态。

    422 kol_not_found（链接无效/账号识别不到）｜409 already_watching。
    """
    from collectors import twitter as TW
    sn = TW.parse_handle(url)
    if not sn:
        raise ManageError(422, "kol_not_found")
    with _MGMT_LOCK:
        for a in _CFG.get("twitter_accounts") or []:
            if (a.get("screen_name") or "").lower() == sn.lower():
                raise ManageError(409, "already_watching")
        try:
            prof = TW.probe_account(sn, _CFG)
        except Exception:
            raise ManageError(422, "kol_not_found")
        entry = {
            "id": _next_id("k"),
            "screen_name": prof["screen_name"],
            "name": prof["name"],
            "avatar": prof.get("avatar") or "",
            "followers": prof.get("followers") or 0,
            "enabled": True if enabled is None else bool(enabled),
        }
        _CFG.setdefault("twitter_accounts", []).append(entry)
        # 空 state：采集线程下个 tick 为其建基线（不重复推送）；同时回填最近 10 条进动态流
        _STATE.setdefault("twitter", {})[entry["name"]] = {}
        _persist_cfg_accounts()
        _import_recent_tweets(entry, 10)
        log(f"新增 KOL @{entry['screen_name']}（{entry['name']}），下个采集周期开始监控")
        return entry


def update_kol(kid, alias=None, url=None, enabled=None):
    """修改 KOL：改备注名/主页链接/启停。404 not_found｜409 already_watching｜422 kol_not_found。

    改链接 = 旧账号停抓、新账号入流（state 重置建基线）；只改备注名不影响抓取；
    历史推文与告警一律保留。
    """
    from collectors import twitter as TW
    with _MGMT_LOCK:
        accounts = _CFG.get("twitter_accounts") or []
        target = next((a for a in accounts if a.get("id") == kid), None)
        if not target:
            raise ManageError(404, "not_found")
        old_name = target.get("name") or target.get("screen_name") or "未命名"
        st = _STATE.setdefault("twitter", {})
        if url is not None:
            sn = TW.parse_handle(url)
            if not sn:
                raise ManageError(422, "kol_not_found")
            dup = next((a for a in accounts
                        if a is not target and (a.get("screen_name") or "").lower() == sn.lower()), None)
            if dup:
                raise ManageError(409, "already_watching")
            if sn.lower() != (target.get("screen_name") or "").lower():
                try:
                    prof = TW.probe_account(sn, _CFG)
                except Exception:
                    raise ManageError(422, "kol_not_found")
                target["screen_name"] = prof["screen_name"]
                target["name"] = prof["name"]
                target["avatar"] = prof.get("avatar") or ""
                target["followers"] = prof.get("followers") or 0
                st[old_name] = {}  # 换号重置基线
                _import_recent_tweets(target, 10)  # 新号历史入动态流，旧号历史保留
        new_name = old_name
        if alias is not None and alias.strip():
            new_name = alias.strip()[:30]
            if new_name != old_name:
                target["name"] = new_name
                if old_name in st:
                    st[new_name] = st.pop(old_name)
        if enabled is not None:
            target["enabled"] = bool(enabled)
        _persist_cfg_accounts()
        log(f"修改 KOL {kid}：alias={new_name} enabled={target.get('enabled')}")
        return target


def remove_kol(kid):
    """删除 KOL：停止抓取、移出名单与采集状态；历史 feed/alerts 保留不可恢复性由前端确认。"""
    with _MGMT_LOCK:
        accounts = _CFG.get("twitter_accounts") or []
        target = next((a for a in accounts if a.get("id") == kid), None)
        if not target:
            raise ManageError(404, "not_found")
        accounts.remove(target)
        name = target.get("name") or target.get("screen_name") or "未命名"
        (_STATE.get("twitter") or {}).pop(name, None)
        _persist_cfg_accounts()
        log(f"删除 KOL @{target.get('screen_name')}（{name}），历史事件保留")
        return target


def remove_trader(name):
    """删除合约交易员（README 契约补充端点，App 用）：停监控、移出配置；历史保留。"""
    with _MGMT_LOCK:
        traders = _CFG.get("traders") or []
        target = next((t for t in traders if (t.get("name") or "") == name), None)
        if not target:
            raise ManageError(404, "not_found")
        traders.remove(target)
        (_STATE.get("traders") or {}).pop(name, None)
        _persist_cfg_accounts()
        log(f"删除交易员 {name}（{target.get('platform', '')}），历史事件保留")
        return target


def log(msg):
    os.makedirs(LOG_DIR, exist_ok=True)
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        print(line)
    except Exception:
        pass
    with open(os.path.join(LOG_DIR, "monitor.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_config():
    global _CFG, _pusher
    with open(CONFIG_PATH, encoding="utf-8") as f:
        _CFG = json.load(f)
    # 环境变量覆盖（密钥优先走环境，不进仓库）
    if os.environ.get("TWITTER_AUTH_TOKEN"):
        _CFG["twitter_auth_token"] = os.environ["TWITTER_AUTH_TOKEN"]
    if os.environ.get("TWITTER_CT0"):
        _CFG["twitter_ct0"] = os.environ["TWITTER_CT0"]
    if os.environ.get("BARK_KEY"):
        _CFG["bark_key"] = os.environ["BARK_KEY"]
    tg = _CFG.get("telegram") or {}
    if os.environ.get("TG_BOT_TOKEN"):
        tg["bot_token"] = os.environ["TG_BOT_TOKEN"]
    if os.environ.get("TG_CHAT_ID"):
        tg["chat_id"] = os.environ["TG_CHAT_ID"]
    _CFG["telegram"] = tg
    _pusher = Pusher(_CFG, QUEUE_PATH)


def _emit(ev, push=True):
    """事件入库 + 广播（归一化卡片）+ 外发推送。"""
    import api
    ev_id = store.add_event(
        ev["type"], ev.get("data", {}).get("trader") or ev.get("data", {}).get("kol") or "",
        ev.get("title", ""), ev.get("body", ""), ev.get("link", ""), ev.get("data"))
    ev_out = dict(ev)
    ev_out["id"] = ev_id
    ev_out["ts"] = time.time()
    api.broadcast({"event": "new", "card": api._card(
        {"id": ev_id, "ts": ev_out["ts"], "kind": ev["type"], "data": ev.get("data")})})
    if push and ev["type"] != "tweet":  # 推文默认只进动态流不 Bark，避免刷屏
        _pusher.push(ev.get("title", ""), ev.get("body", ""), ev.get("link", ""))
    elif push and ev["type"] == "tweet" and (ev.get("data", {}).get("coins")):
        _pusher.push(ev.get("title", ""), ev.get("body", ""), ev.get("link", ""))
    return ev_id


def run_once():
    alert_state = store.get_state("alert_state", {}) or {}

    # ---- 合约交易员
    for trader in _CFG.get("traders") or []:
        name = trader.get("name") or "未命名"
        if not trader.get("enabled", True):
            continue
        tstate = _STATE.setdefault("traders", {}).setdefault(name, {})
        try:
            events, snap, tstate = T.collect_trader(trader, tstate)
        except Exception as e:
            log(f"{name} 采集失败：{e}")
            continue
        for ev in events:
            _emit(ev)
            for al in analysis.check_trade_event(ev, _CFG, alert_state):
                _emit(al)
        _STATE["traders"][name] = tstate

    # ---- 推特 KOL
    for account in _CFG.get("twitter_accounts") or []:
        name = account.get("name") or account.get("screen_name") or "未命名"
        if not account.get("enabled", True):
            continue
        tstate = _STATE.setdefault("twitter", {}).setdefault(name, {})
        try:
            events, tstate = TW.collect_account(account, _CFG, tstate)
        except Exception as e:
            log(f"{name} 推特采集失败：{e}")
            continue
        for ev in events:
            _emit(ev)
            for al in analysis.check_tweet_event(ev, _CFG, alert_state):
                _emit(al)
        _STATE["twitter"][name] = tstate

    store.set_state("alert_state", alert_state)
    store.set_state("collect_state", _STATE)  # 采集游标/持仓快照必须持久化，否则重启后全量重推
    store.set_state("runtime_state", {
        "traders": {k: {"last_scan": v.get("last_scan", 0),
                        "n_positions": (v.get("snapshot") or {}).get("n_positions", 0)}
                    for k, v in (_STATE.get("traders") or {}).items()},
        "twitter": {k: {"last_scan": v.get("last_scan", 0),
                        "n_tracked": v.get("n_tracked", 0)}
                    for k, v in (_STATE.get("twitter") or {}).items()},
    })


def collector_loop():
    poll = int(_CFG.get("poll_seconds") or 60)
    log(f"采集循环启动：{len(_CFG.get('traders') or [])} 交易员 / "
        f"{len(_CFG.get('twitter_accounts') or [])} KOL，间隔 {poll}s")
    while True:
        try:
            run_once()
        except Exception as e:
            log(f"采集循环异常：{e}")
        time.sleep(poll)


def _restore_state():
    global _STATE
    _STATE = store.get_state("collect_state", {}) or {}


def serve():
    import api
    import uvicorn
    api.set_context(_CFG, _STATE)
    web_dir = os.path.join(ROOT, "web")
    api.mount_web(web_dir)
    host = _CFG.get("api_host", "0.0.0.0")
    port = int(_CFG.get("api_port", 8000))
    log(f"API 启动：http://{host}:{port}（web_dir={'有' if os.path.isdir(web_dir) else '无'}）")
    uvicorn.run(api.app, host=host, port=port, log_level="warning")


def main():
    if not os.path.exists(CONFIG_PATH):
        print(f"config.json 不存在，请先复制 config.example.json：\n  cp server/config.example.json server/config.json")
        return
    load_config()
    _ensure_ids()
    db_path = _CFG.get("db_path") or "data/bitdge.db"
    if not os.path.isabs(db_path):
        db_path = os.path.join(ROOT, db_path)
    store.init(db_path)
    _restore_state()

    if "--replay" in sys.argv:
        ok, left = _pusher.replay()
        print(f"补发 {ok} 条，剩余 {left} 条")
        return

    if "--test" in sys.argv:
        ok = _pusher.push("【Bitdge】监控自检", "推送通道正常，监控已就绪", "", force=True)
        print("测试推送：", "ok（已发出）" if ok and _CFG.get("channels")
              else "ok（外发已关闭，仅入库+WS）" if ok else "失败（检查 bark_key/telegram 配置）")
        return

    if "--once" in sys.argv:
        run_once()
        return

    if "--backfill" in sys.argv:
        # 导入每个 KOL 最近 N 条推文进动态流（手动补数据用；添加/换链接已自动回填）
        n = 10
        i = sys.argv.index("--backfill")
        if i + 1 < len(sys.argv) and sys.argv[i + 1].isdigit():
            n = int(sys.argv[i + 1])
        for account in _CFG.get("twitter_accounts") or []:
            if not account.get("enabled", True):
                continue
            _import_recent_tweets(account, n)
        print(f"回填完成：每个 KOL 最近 {n} 条")
        return

    if "--api-only" in sys.argv:
        serve()
        return

    t = threading.Thread(target=collector_loop, daemon=True)
    t.start()
    serve()


if __name__ == "__main__":
    main()
