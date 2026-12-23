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
import re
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


class ManageError(Exception):
    """只读查询错误（如 /api/perp 找不到交易员返回 404），由 api.py 异常处理器转为 JSON。"""
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


class AdminError(Exception):
    """管理员名单接口错误（401 unauthorized / 403 admin_disabled / 404 / 409 / 422）。"""
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


# ------------------------------------------------------------------ 名单管理（仅管理员口令通过后经 API 调用）
#
# 写入口只在 App「我的 → 管理推特 KOL」，服务端要求 X-Admin-Token（环境变量 BITDGE_ADMIN_TOKEN）。
# 只改 config.json 的 twitter_accounts，不触碰密钥字段；原子写入 + 热更新 _CFG。
_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_ADMIN_LOCK = threading.Lock()


def _norm_handle(h):
    return (h or "").strip().lstrip("@").strip()


def _save_accounts(mutate):
    with _ADMIN_LOCK:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            raw = json.load(f)
        accounts = [dict(a) for a in (raw.get("twitter_accounts") or [])]
        out = mutate(accounts)
        raw["twitter_accounts"] = accounts
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, CONFIG_PATH)
        load_config()  # 热更新 _CFG / _pusher，保留环境变量覆盖（密钥不落盘）
        return out


def admin_add_kol(handle, name="", enabled=True):
    h = _norm_handle(handle)
    if not _HANDLE_RE.match(h):
        raise AdminError(422, "invalid_handle")

    def mutate(accounts):
        for a in accounts:
            if (a.get("screen_name") or "").lower() == h.lower():
                raise AdminError(409, "duplicate_handle")
        acct = {"screen_name": h, "name": (name or "").strip() or h, "enabled": bool(enabled)}
        accounts.append(acct)
        return acct

    return _save_accounts(mutate)


def admin_update_kol(handle, name=None, new_handle=None, enabled=None):
    h = _norm_handle(handle)

    def mutate(accounts):
        for i, a in enumerate(accounts):
            if (a.get("screen_name") or "").lower() != h.lower():
                continue
            nh = _norm_handle(new_handle) if new_handle is not None else (a.get("screen_name") or h)
            if not _HANDLE_RE.match(nh):
                raise AdminError(422, "invalid_handle")
            if nh.lower() != h.lower():
                for b in accounts:
                    if b is not a and (b.get("screen_name") or "").lower() == nh.lower():
                        raise AdminError(409, "duplicate_handle")
            updated = dict(a)
            if name is not None:
                updated["name"] = str(name).strip() or nh
            if new_handle is not None:
                updated["screen_name"] = nh
            if enabled is not None:
                updated["enabled"] = bool(enabled)
            accounts[i] = updated
            return updated
        raise AdminError(404, "not_found")

    return _save_accounts(mutate)


def admin_remove_kol(handle):
    h = _norm_handle(handle)

    def mutate(accounts):
        for i, a in enumerate(accounts):
            if (a.get("screen_name") or "").lower() == h.lower():
                return accounts.pop(i)
        raise AdminError(404, "not_found")

    return _save_accounts(mutate)


# ------------------------------------------------------------------ 最近推文回填（管理员 CLI --backfill）

def _import_recent_tweets(account_cfg, n=10):
    """把该 KOL 最近 n 条推文写入动态流（仅写库不推送，含中文翻译；去重靠采集基线 seen_ids）。

    仅供管理员手动执行 `python monitor.py --backfill` 补数据使用；
    名单维护改为直接编辑 server/config.json 并重启，不再提供在线增删改。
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
    # timeout_graceful_shutdown=5：SIGTERM 后 5 秒强关，避免 WS 长连接拖住优雅停机
    # （不设置时重启会卡到 systemd 超时，API 中断 20-90s，前端显示"API 连接失败"）
    # ws_ping_interval=20：协议级 ping 每 20s 一帧，nginx 默认 60s 读超时不触发，WS 不再周期性断连
    uvicorn.run(api.app, host=host, port=port, log_level="warning",
                timeout_graceful_shutdown=5,
                ws_ping_interval=20, ws_ping_timeout=30)


def main():
    if not os.path.exists(CONFIG_PATH):
        print(f"config.json 不存在，请先复制 config.example.json：\n  cp server/config.example.json server/config.json")
        return
    load_config()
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
        # 导入每个 KOL 最近 N 条推文进动态流（管理员手动补数据用，不修改名单）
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
