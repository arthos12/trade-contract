#!/usr/bin/env python3
# Bitdge 全量自检——把 2026-12-23 手工排查过的所有项目固化成一键测试。
# 用法: cd /opt/bitdge && set -a && . ./bitdge.env && set +a && venv/bin/python deploy/selftest.py [-v]
# 退出码: 0=全过 1=有 FAIL。日常巡检(healthcheck)管"活没活"，本脚本管"对不对"。
import json, os, re, sqlite3, sys, time, urllib.request

SITE = os.environ.get("BITDGE_SITE", "https://bitdge.com")
BARK_SERVER = os.environ.get("BARK_SERVER", "https://api.day.app")
VERBOSE = "-v" in sys.argv
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # /opt/bitdge
DB = os.path.join(ROOT, "data", "bitdge.db")
sys.path.insert(0, os.path.join(ROOT, "server"))

PASS, FAIL = "ok  ", "FAIL"
results = []   # (ok, name, detail)


def check(name, ok, detail=""):
    results.append((bool(ok), name, detail))
    print(f"{PASS if ok else FAIL} {name}" + (f" | {detail}" if detail else ""), flush=True)


def get(path, timeout=25):
    with urllib.request.urlopen(SITE + path, timeout=timeout) as r:
        return r.status, r.read().decode()


def norm(t):
    t = re.sub(r"(?:\s*https://t\.co/\w+)+\s*$", "", (t or "").strip())
    t = re.sub(r"^RT @\w+:\s*", "", t)
    return re.sub(r"\s+", " ", t)


def trunc_bad(t):
    if not t:
        return False
    t = t.rstrip()
    return bool(re.search(r"…\s*(https?://|$|pic\.)", t)) or t.endswith("…")


# ---------------------------------------------------------------- A. 接口契约
print("== A. 接口契约")
try:
    st, body = get("/api/health")
    check("health", st == 200 and '"ok":true' in body, f"http={st}")
except Exception as e:
    check("health", False, str(e)[:80])
try:
    st, body = get("/api/feed?type=all&limit=5")
    d = json.loads(body)
    check("feed", st == 200 and len(d.get("cards") or []) > 0, f"{len(d.get('cards') or [])}卡")
except Exception as e:
    check("feed", False, str(e)[:80])
try:
    st, body = get("/api/watchlist")
    w = json.loads(body)
    check("watchlist", st == 200 and len(w.get("kols") or []) >= 10 and len(w.get("traders") or []) == 5,
          f"{len(w.get('kols') or [])} KOL / {len(w.get('traders') or [])} 交易员")
except Exception as e:
    check("watchlist", False, str(e)[:80])
try:
    st, body = get("/api/signals?limit=10")
    sg = json.loads(body)
    has_age = all("age_min" in s and "stale" in s for s in (sg.get("signals") or []))
    check("signals", st == 200 and has_age, f"{len(sg.get('signals') or [])}条" + (", 时效字段齐" if has_age else ", 缺时效字段"))
except Exception as e:
    check("signals", False, str(e)[:80])
try:
    st, _ = get("/api/calendar/events?from=2026-12-23&to=2026-12-24", timeout=30)
    check("calendar", st == 200)
except Exception as e:
    check("calendar", False, str(e)[:80])

# ---------------------------------------------------------------- B. 网页与 WS
print("== B. 网页/WS")
try:
    req = urllib.request.Request(SITE + "/")
    with urllib.request.urlopen(req, timeout=20) as r:
        html = r.read().decode()
        cc = r.headers.get("Cache-Control", "")
    check("首页标记", "连接中断，重试中" in html and "🔒 名单由管理员维护" in html)
    check("HTML no-cache", cc == "no-cache", f"Cache-Control={cc!r}")
except Exception as e:
    check("首页标记", False, str(e)[:80])
try:
    import subprocess
    code = subprocess.run(
        ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "8", "--http1.1",
         "-H", "Connection: Upgrade", "-H", "Upgrade: websocket",
         "-H", "Sec-WebSocket-Version: 13", "-H", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
         SITE + "/ws"], capture_output=True, text=True).stdout.strip()
    check("ws-handshake", code == "101", f"http={code}")
except Exception as e:
    check("ws-handshake", False, str(e)[:80])

# ---------------------------------------------------------------- C. 动态流数据质量
print("== C. 动态流质量")
try:
    st, body = get("/api/feed?type=tweet&limit=100")
    cards = json.loads(body)["cards"]
    ts = [float(c.get("created_at") or 0) for c in cards]
    check("排序倒序", all(ts[i] >= ts[i + 1] for i in range(len(ts) - 1)),
          f"最新 {time.strftime('%m-%d %H:%M', time.localtime(ts[0])) if ts else '-'}")
    bad = [c for c in cards if trunc_bad(c.get("text")) or trunc_bad(c.get("text_zh"))]
    check("截断审计", len(bad) <= 2, f"{len(bad)}条截断" + (f" id={[c['id'] for c in bad[:3]]}" if bad else ""))
    no_id = [c for c in cards if not c.get("name") or not c.get("avatar")]
    check("昵称头像", len(no_id) == 0, f"{len(no_id)}张缺" + (f" id={[c['id'] for c in no_id[:3]]}" if no_id else ""))
    def cjk(s):
        s = s or ""
        return sum(1 for ch in s if "一" <= ch <= "鿿") / max(len(s), 1)
    miss_zh = [c for c in cards if (c.get("text") or "") and cjk(c.get("text")) < 0.1
               and len(c.get("text") or "") > 40 and not c.get("text_zh")]
    check("译文链", len(miss_zh) == 0, f"{len(miss_zh)}条外文缺译文")
    nl = sum(1 for c in cards if "\n" in (c.get("text") or ""))
    check("换行保留", nl >= 10, f"{nl}/100条带段落")
    # 媒体可达性（抽5）
    urls = []
    for c in cards:
        for m in (c.get("media") or []):
            if m.get("url"):
                urls.append(m["url"])
    sample = urls[:5]
    ok_n = 0
    for u in sample:
        try:
            rr = urllib.request.Request(u, headers={"Referer": "https://x.com/"})
            with urllib.request.urlopen(rr, timeout=10) as r:
                ok_n += 1 if r.status == 200 else 0
        except Exception:
            pass
    check("媒体URL可达", len(sample) == 0 or ok_n == len(sample), f"{ok_n}/{len(sample)}")
except Exception as e:
    check("feed质量", False, str(e)[:80])

# ---------------------------------------------------------------- D. 源站比对（最新12条）
print("== D. 源站比对")
try:
    from collectors import twitter as TW
    st, body = get("/api/feed?type=tweet&limit=12")
    cards = json.loads(body)["cards"]
    bad, checked, skipped = [], 0, 0
    for c in cards:
        m = re.search(r"/status/(\d+)", c.get("tweet_url") or c.get("link") or "")
        if not m:
            skipped += 1
            continue
        checked += 1
        try:
            src = TW.fetch_tweet_detail(m.group(1))
        except Exception:
            skipped += 1
            continue
        if norm(c.get("text")) != norm(src["text"]):
            bad.append(c.get("id"))
        time.sleep(0.6)
    check("与源站一致", len(bad) <= 1 and checked >= 8, f"比对{checked}条(跳过{skipped}) 差异{len(bad)}" + (f" id={bad[:3]}" if bad else ""))
except Exception as e:
    check("与源站一致", False, str(e)[:80])

# ---------------------------------------------------------------- E. 交易员数据
print("== E. 交易员数据")
try:
    st, body = get("/api/perp/%E7%86%AC%E9%B9%B0")
    p = json.loads(body)
    check("熬鹰成交", int(p.get("fills_total") or 0) > 0, f"fills_total={p.get('fills_total')} note={p.get('fills_note') or '-'}")
except Exception as e:
    check("熬鹰成交", False, str(e)[:80])
try:
    st, body = get("/api/perp/%E9%BE%99%E7%8E%8B")
    p = json.loads(body)
    check("龙王成交", int(p.get("fills_total") or 0) > 0, f"fills_total={p.get('fills_total')}")
except Exception as e:
    check("龙王成交", False, str(e)[:80])
try:
    st, body = get("/api/watchlist")
    w = json.loads(body)
    now = time.time()
    t_bad = [t["name"] for t in w.get("traders") or [] if not t.get("online") or now - float(t.get("last_scan") or 0) > 900]
    k_bad = [k.get("handle") for k in w.get("kols") or [] if k.get("enabled", True) and (not k.get("online") or now - float(k.get("last_scan") or 0) > 5400)]
    check("交易员采集新鲜", not t_bad, f"异常={t_bad or '无'}")
    check("KOL采集新鲜", not k_bad, f"异常={k_bad or '无'}")
except Exception as e:
    check("采集新鲜度", False, str(e)[:80])

# ---------------------------------------------------------------- F. DB 完整性
print("== F. DB 完整性")
try:
    db = sqlite3.connect(DB)
    rows = db.execute("SELECT json_extract(data,'$.tweet_id') FROM events WHERE kind='tweet'").fetchall()
    from collections import Counter
    dup = sum(1 for _, n in Counter(t for (t,) in rows if t).items() if n > 1)
    check("tweet_id 无重复", dup == 0, f"重复组={dup}")
    fresh = db.execute("SELECT count(*) FROM events WHERE kind='tweet' AND json_extract(data,'$.created_at') > ?",
                       (time.time() - 48 * 3600,)).fetchone()[0]
    check("48h内有推文", fresh >= 5, f"{fresh}条")
except Exception as e:
    check("DB", False, str(e)[:80])

# ---------------------------------------------------------------- G. 推送通道
print("== G. 推送通道")
try:
    rr = urllib.request.Request(BARK_SERVER + "/healthz")
    with urllib.request.urlopen(rr, timeout=10) as r:
        check("bark-server", r.status == 200)
except Exception as e:
    check("bark-server", False, str(e)[:80])

# ---------------------------------------------------------------- 汇总
n_fail = sum(1 for ok, _, _ in results if not ok)
print(f"\n== 汇总: {len(results) - n_fail}/{len(results)} 通过" + (f"，{n_fail} 项 FAIL" if n_fail else ""))
sys.exit(1 if n_fail else 0)
