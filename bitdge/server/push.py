# -*- coding: utf-8 -*-
"""
转发推送：Bark（iOS/安卓 Bark App）+ Telegram Bot。

- Bark / Telegram 密钥只存在于服务端 config.json / 环境变量，绝不下发前端。
- 失败入补发队列（data/push_queue.jsonl），可用 --replay 补发。
- 安卓 App 与网页端的"推送"走 WebSocket 实时下发（见 api.py 的 /ws），
  这里只负责 App 外推送通道。
"""

import json
import os
import ssl
import time
import urllib.parse
import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _opener(proxy):
    handlers = [urllib.request.HTTPSHandler(context=CTX)]
    p = (proxy or "").strip()
    if p:
        handlers.insert(0, urllib.request.ProxyHandler({"http": p, "https": p}))
    return urllib.request.build_opener(*handlers)


class Pusher:

    def __init__(self, cfg, queue_path):
        self.cfg = cfg
        self.queue_path = queue_path

    # ---------------------------------------------------------------- Bark

    def _bark(self, title, body, link=""):
        # bark_key 支持逗号分隔多 key（2026-12-25 用户定"老的也要继续使用"）：逐个推送，全部成功才算成功
        keys = [k.strip() for k in str(self.cfg.get("bark_key") or "").split(",") if k.strip()]
        if not keys:
            return False, "未配置 bark_key"
        server = (self.cfg.get("bark_server") or "https://api.day.app").rstrip("/")
        q = urllib.parse.quote
        params = {"group": self.cfg.get("bark_group", "Bitdge"),
                  "sound": self.cfg.get("sound", "alarm"),
                  "level": "timeSensitive"}
        if link:
            params["url"] = link
        qs = "?" + urllib.parse.urlencode(params)
        errs = []
        for key in keys:
            path = f"/{key}/{q(title)}/{q(body)}{qs}"
            err = ""
            ok = False
            for base in (server, server.replace("https://", "http://")):
                try:
                    req = urllib.request.Request(base + path, headers={"User-Agent": UA})
                    resp = _opener(self.cfg.get("proxy")).open(req, timeout=15).read().decode("utf-8", "ignore")
                    if '"code":200' in resp or '"code": 200' in resp:
                        ok = True
                        break
                    err = resp[:120]
                except Exception as e:
                    err = f"{type(e).__name__}: {e}"
            if not ok:
                errs.append(f"{key[:4]}…:{err}")
        return (not errs), "; ".join(errs)

    # ---------------------------------------------------------------- Telegram

    def _telegram(self, title, body, link=""):
        tg = self.cfg.get("telegram") or {}
        token, chat = (tg.get("bot_token") or "").strip(), (tg.get("chat_id") or "").strip()
        if not token or not chat:
            return False, "未配置 telegram"
        text = f"*{title}*\n{body}" + (f"\n{link}" if link else "")
        payload = urllib.parse.urlencode({
            "chat_id": chat, "text": text, "parse_mode": "Markdown",
            "disable_web_page_preview": "true"}).encode()
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=payload, headers={"User-Agent": UA})
            resp = _opener(self.cfg.get("proxy")).open(req, timeout=15).read().decode("utf-8", "ignore")
            return ('"ok":true' in resp), "" if '"ok":true' in resp else resp[:120]
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    # ---------------------------------------------------------------- 统一入口

    CHANNELS = {"bark": "_bark", "telegram": "_telegram"}

    def push(self, title, body, link="", force=False):
        """按 config.channels 依次推送，任一成功即返回 True；全失败入补发队列。

        force=True 时无视 channels 开关（用于自检）。
        channels 为空列表 = 外发推送关闭（事件仍入库 + WS 广播，只不推 Bark/TG）。
        """
        channels = self.cfg.get("channels")
        if not channels:
            if force:
                print("[push] 外发推送已关闭（channels 为空）：事件仅入库 + WS 广播")
            return True
        if not (self.cfg.get("bark_key") or (self.cfg.get("telegram") or {}).get("bot_token")):
            print(f"[DRY-RUN] {title} | {body}")
            return True

        errs = []
        for ch in channels:
            fn = getattr(self, self.CHANNELS.get(ch, ""), None)
            if fn is None:
                errs.append(f"{ch}:未知通道")
                continue
            ok, err = fn(title, body, link)
            if ok:
                return True
            errs.append(f"{ch}:{err}")

        rec = {"ts": time.time(), "title": title, "body": body, "link": link}
        os.makedirs(os.path.dirname(self.queue_path) or ".", exist_ok=True)
        with open(self.queue_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[push] 全部失败（已入队） {' | '.join(errs)}")
        return False

    def replay(self):
        if not os.path.exists(self.queue_path):
            return 0, 0
        rows = [json.loads(x) for x in open(self.queue_path, encoding="utf-8") if x.strip()]
        left, ok = [], 0
        for r in rows:
            if self.push(r["title"], r["body"], r.get("link", "")):
                ok += 1
            else:
                left.append(r)
        with open(self.queue_path, "w", encoding="utf-8") as f:
            for r in left:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return ok, len(left)
