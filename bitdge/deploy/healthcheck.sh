#!/usr/bin/env bash
# Bitdge 6 小时巡检（cron 驱动，/etc/cron.d/bitdge-healthcheck 每天 00/06/12/18 时 17 分）。
#
# 范围（三层）：
#   A. 网站全栈：health/feed/watchlist/perp/首页/WS 握手（HTTP+内容契约）
#   B. 本地服务：bitdge/nginx systemd 状态
#   C. 数据源核查：交易员采集新鲜度(last_scan<15m)、KOL 采集新鲜度(<90m)、
#      动态流新鲜度(最新推文<48h)、译文链(近48h外文推文必带 text_zh)、HL 成交窗口
# 自动修复：任一 FAIL → 重启 bitdge → 全量复查 → 未恢复再重启 nginx → 复查；
#           Bark 告警带失败项名字；Bark 通道异常/发送失败走 TG 兜底。
# 日志：/opt/bitdge/server/logs/healthcheck.log
# 演练：BITDGE_SITE=https://127.0.0.1:9 DRY_RUN=1 bash healthcheck.sh（不真重启/推送）
set -u
LOG=/opt/bitdge/server/logs/healthcheck.log
SITE=${BITDGE_SITE:-https://bitdge.com}
BARK_SERVER=${BARK_SERVER:-https://api.day.app}
DRY_RUN=${DRY_RUN:-0}
FAIL_NAMES=""

note(){ echo "$(date '+%F %T') $1" >>"$LOG"; }

run_cmd(){
  if [ "$DRY_RUN" = "1" ]; then note "DRY-RUN 将执行: $*"; else "$@"; fi
}

# ---------------------------------------------------------------- A+B 检查
site_checks(){
  local fail=0 body code
  check(){ # $1=名字 $2=URL $3=必须包含的子串（可选）
    local b
    if ! b=$(curl -fsS --max-time 25 "$2" 2>/dev/null); then
      note "FAIL $1 (http)"; FAIL_NAMES="$FAIL_NAMES $1"; fail=1; return
    fi
    if [ -n "${3:-}" ] && ! grep -qF "$3" <<<"$b"; then
      note "FAIL $1 (content)"; FAIL_NAMES="$FAIL_NAMES $1"; fail=1; return
    fi
    note "ok   $1"
  }
  check health    "$SITE/api/health"                 '"ok":true'
  check feed      "$SITE/api/feed?type=all&limit=3"  '"cards"'
  check watchlist "$SITE/api/watchlist"              '"traders"'
  check perp      "$SITE/api/perp/%E7%86%AC%E9%B9%B0" '"fills_total"'
  check homepage  "$SITE/"                           '连接中断，重试中'
  # WS 握手：101 后连接挂起等数据，curl 会等到超时——只取状态码判断，退出码忽略
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 --http1.1 \
      -H "Connection: Upgrade" -H "Upgrade: websocket" \
      -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
      "$SITE/ws" 2>/dev/null || true)
  if [ "$code" = "101" ]; then
    note "ok   ws-handshake"
  else
    note "FAIL ws-handshake (http=$code)"; FAIL_NAMES="$FAIL_NAMES ws"; fail=1
  fi
  local st
  for svc in bitdge nginx; do
    st=$(systemctl is-active "$svc" 2>/dev/null || true)
    if [ "$st" = "active" ]; then note "ok   service:$svc"; else note "FAIL service:$svc=$st"; FAIL_NAMES="$FAIL_NAMES $svc"; fail=1; fi
  done
  return $fail
}

# ---------------------------------------------------------------- C 数据源核查
data_checks(){
  [ "$DRY_RUN" = "1" ] && { note "DRY-RUN 跳过数据源核查"; return 0; }
  local out rc
  out=$(/opt/bitdge/venv/bin/python - "$SITE" <<'PY'
import json, sys, time, urllib.request
site = sys.argv[1]
now = time.time()
def get(path):
    with urllib.request.urlopen(site + path, timeout=25) as r:
        return json.loads(r.read().decode())

# 1) 交易员采集：online 且 last_scan < 15 分钟（采集循环 60s/轮）
w = {}
try:
    w = get("/api/watchlist")
    for t in w.get("traders") or []:
        age = now - float(t.get("last_scan") or 0)
        if not t.get("online") or age > 900:
            print(f"FAIL trader-{t.get('name')}(online={t.get('online')},scan_ago={int(age)}s)")
    print(f"ok data-traders({len(w.get('traders') or [])}人)")
except Exception as e:
    print("FAIL watchlist-parse", type(e).__name__)

# 2) KOL 采集：last_scan < 90 分钟（间隔 ~20m+抖动，401/403 退避 30m 属设计内）
try:
    kol_fails = []
    for k in w.get("kols") or []:
        if not k.get("enabled", True):
            continue
        age = now - float(k.get("last_scan") or 0)
        if not k.get("online") or age > 5400:
            kol_fails.append(f"kol-{k.get('handle')}(scan_ago={int(age)}s)")
    print(f"ok data-kols({len(w.get('kols') or [])}人)")
    for f in kol_fails:
        print("FAIL", f)
except Exception as e:
    print("FAIL kol-parse", type(e).__name__)

# 3) 动态流新鲜度 + 4) 译文链：近 48h 必有推文；近 48h 外文推文必带 text_zh
try:
    d = get("/api/feed?type=tweet&limit=100")
    cards = d.get("cards") or []
    newest = max((float(c.get("created_at") or 0) for c in cards), default=0)
    age_h = (now - newest) / 3600 if newest else 999
    if age_h > 48:
        print(f"FAIL data-fresh(最新推文{age_h:.0f}h前)")
    else:
        print(f"ok data-fresh(最新{age_h:.0f}h)")
    def cjk_ratio(s):
        s = s or ""
        cjk = sum(1 for ch in s if "一" <= ch <= "鿿")
        return cjk / max(len(s), 1)
    miss = []
    for c in cards:
        ts = float(c.get("created_at") or 0)
        text = c.get("text") or ""
        if now - ts > 48 * 3600 or not text:
            continue
        if cjk_ratio(text) < 0.1 and len(text) > 40 and not c.get("text_zh"):
            miss.append(c.get("id"))
    if miss:
        print(f"FAIL data-translate({len(miss)}条外文推文缺text_zh:id={miss[:3]})")
    else:
        print("ok data-translate")
except Exception as e:
    print("FAIL data-parse", type(e).__name__)

# 5) HL 成交窗口：龙王 userFills 全历史，1 周窗口应 >0
try:
    p = get("/api/perp/%E9%BE%99%E7%8E%8B")
    if int(p.get("fills_total") or 0) > 0:
        print("ok data-hl-fills")
    else:
        print("FAIL data-hl-fills(龙王1周窗口0成交)")
except Exception as e:
    print("FAIL data-hl", type(e).__name__)

# 5b) 熬鹰币安成交流水：last-good 机制下 fills_total 应恒 >0（掉到0=采集断）
try:
    p = get("/api/perp/%E7%86%AC%E9%B9%B0")
    if int(p.get("fills_total") or 0) > 0:
        print("ok data-aoying-fills")
    else:
        print("FAIL data-aoying-fills(熬鹰成交流水为空," + str(p.get("fills_note") or "") + ")")
except Exception as e:
    print("FAIL data-aoying", type(e).__name__)

# 6) 截断审计：top100 推文中"…+链接/结尾"或尾部…的卡片应 ≤2（GraphQL 补全文后的容差）
try:
    import re
    d = get("/api/feed?type=tweet&limit=100")
    def trunc(t):
        if not t:
            return False
        t = t.rstrip()
        return bool(re.search(r"…\s*(https?://|$|pic\.)", t)) or t.endswith("…")
    n = sum(1 for c in (d.get("cards") or []) if trunc(c.get("text")) or trunc(c.get("text_zh")))
    if n > 2:
        print(f"FAIL data-truncated(top100中{n}条截断)")
    else:
        print(f"ok data-truncated({n}条)")
except Exception as e:
    print("FAIL data-trunc", type(e).__name__)

# 7) 源站比对审计：最新 20 张推文卡逐条对源站（GraphQL 权威全文）——文字/媒体不一致>2 即 FAIL
try:
    import re as _re, sys as _sys
    _sys.path.insert(0, "/opt/bitdge/server")
    from collectors import twitter as _tw
    d = get("/api/feed?type=tweet&limit=20")
    bad = 0
    checked = 0
    for c in (d.get("cards") or []):
        m = _re.search(r"/status/(\d+)", c.get("tweet_url") or c.get("link") or "")
        if not m:
            continue
        tid = m.group(1)
        checked += 1
        try:
            src = _tw.fetch_tweet_detail(tid)
        except Exception:
            continue   # 源站偶发失败不算不一致（删除/限流等）
        stored = (c.get("text") or "").strip()
        def _norm(t):
            t = _re.sub(r"\s*https://t\.co/\w+\s*$", "", (t or "").strip())
            t = _re.sub(r"^RT @\w+:\s*", "", t)
            return _re.sub(r"\s+", " ", t)
        if _norm(stored) != _norm(src["text"]):
            bad += 1
            print(f"FAIL data-srcdiff(id={c.get('id')},stored{len(stored)}vs src{len(src['text'])})")
    if bad > 2:
        print(f"FAIL data-srcdiff-total({bad}/{checked}条与源站不一致)")
    else:
        print(f"ok data-srcdiff({checked}条比对,{bad}条差异)")
except Exception as e:
    print("FAIL data-srcdiff", type(e).__name__)
PY
)
  rc=0
  while IFS= read -r line; do
    note "$line"
    case "$line" in
      FAIL*) FAIL_NAMES="$FAIL_NAMES ${line#FAIL }"; rc=1 ;;
    esac
  done <<<"$out"
  return $rc
}

# ---------------------------------------------------------------- 通知
bark_notify(){ # $1=消息；返回非零=发送失败
  [ "$DRY_RUN" = "1" ] && { note "DRY-RUN 将发 Bark: $1"; return 0; }
  set -a; . /opt/bitdge/bitdge.env; set +a
  python3 - "$1" <<'PY'
import os, sys, urllib.parse, urllib.request
# BARK_KEY 支持逗号分隔多 key（2026-12-25 起双 key 并行）：逐个推送，任一失败即返回非零
keys = [k.strip() for k in (os.environ.get("BARK_KEY") or "").split(",") if k.strip()]
if not keys:
    sys.exit(2)
server = (os.environ.get("BARK_SERVER") or "https://api.day.app").rstrip("/")
fails = []
for key in keys:
    url = (f"{server}/{key}/{urllib.parse.quote('Bitdge巡检')}/{urllib.parse.quote(sys.argv[1])}"
           f"?group=Bitdge&sound=alarm&level=timeSensitive")
    try:
        urllib.request.urlopen(url, timeout=15)
    except Exception as e:
        fails.append(f"{key[:4]}…: {e}")
if fails:
    print(f"bark send failed: {' | '.join(fails)}", file=sys.stderr)
    sys.exit(1)
PY
}

tg_notify(){ # $1=消息（Bark 通道异常/发送失败时兜底）
  [ "$DRY_RUN" = "1" ] && { note "DRY-RUN 将发 TG: $1"; return 0; }
  set -a; . /opt/bitdge/bitdge.env; set +a
  python3 - "$1" <<'PY'
import json, os, sys, urllib.parse, urllib.request
tok = (os.environ.get("TG_BOT_TOKEN") or "").strip()
cid = (os.environ.get("TG_CHAT_ID") or "").strip()
if not tok or not cid:
    sys.exit(2)
url = (f"https://api.telegram.org/bot{tok}/sendMessage?chat_id={cid}&"
       + urllib.parse.urlencode({"text": sys.argv[1]}))
try:
    with urllib.request.urlopen(url, timeout=15) as r:
        if not json.load(r).get("ok"):
            sys.exit(1)
except Exception as e:
    print(f"tg send failed: {e}", file=sys.stderr)
    sys.exit(1)
PY
}

# ---------------------------------------------------------------- 主流程
note "---- 巡检开始 ($SITE)"

# Bark 通道探测：服务端不可达=通道异常（bark 无法给自己报丧，走 TG 兜底）
if curl -fsS --max-time 10 "$BARK_SERVER/healthz" >/dev/null 2>&1; then
  note "ok   bark-server"
else
  note "FAIL bark-server（$BARK_SERVER/healthz 不可达）"
  tg_notify "Bitdge 巡检：Bark 推送通道异常（api.day.app 不可达），网站本身不受影响；已如实记录。" \
    && note "NOTICE 已通过 TG 告知 Bark 通道异常" \
    || note "NOTICE TG 兜底也失败，仅本地日志记录"
fi

FAIL_NAMES=""
if site_checks && data_checks; then
  note "巡检通过"
  exit 0
fi
ALERT_REASON="[$FAIL_NAMES ]"
ALERT_REASON="${ALERT_REASON//  / }"

note "ACTION 检测到异常$ALERT_REASON，第一步：重启 bitdge"
run_cmd systemctl restart bitdge
sleep 5
FAIL_NAMES=""
if site_checks && data_checks; then
  note "FIXED 重启 bitdge 后恢复$ALERT_REASON"
  bark_notify "网站巡检异常$ALERT_REASON，已自动重启 bitdge 并恢复" || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常$ALERT_REASON，已自动重启恢复（Bark 发送失败，改用 TG）"; }
  exit 0
fi
ALERT_REASON2="[$FAIL_NAMES ]"; ALERT_REASON2="${ALERT_REASON2//  / }"

note "ACTION 重启 bitdge 未恢复$ALERT_REASON2，第二步：重启 nginx"
run_cmd systemctl restart nginx
sleep 3
FAIL_NAMES=""
if site_checks && data_checks; then
  note "FIXED 重启 nginx 后恢复$ALERT_REASON2"
  bark_notify "网站巡检异常$ALERT_REASON2，重启 bitdge 未恢复，重启 nginx 后恢复" || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常$ALERT_REASON2，重启 nginx 后恢复（Bark 发送失败，改用 TG）"; }
  exit 0
fi

note "CRITICAL 自动修复失败$ALERT_REASON2（bitdge+nginx 重启后仍异常）"
bark_notify "网站巡检异常$ALERT_REASON2，自动重启 bitdge+nginx 后仍失败，请人工处理" \
  || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常$ALERT_REASON2，重启 bitdge+nginx 后仍失败，请人工处理（Bark 发送失败，改用 TG）"; }
exit 1
