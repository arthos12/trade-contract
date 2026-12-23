#!/usr/bin/env bash
# Bitdge 6 小时巡检（cron 驱动，/etc/cron.d/bitdge-healthcheck 每 6 小时触发）。
# 检查 https://bitdge.com 全栈（health/feed/watchlist/首页/WS 握手），
# 任一失败 → 重启 bitdge → 复查 → Bark 告警（复用 bitdge.env 的 BARK_KEY）。
# 日志：/opt/bitdge/server/logs/healthcheck.log（每次巡检一行 ok/FAIL 明细）。
set -u
LOG=/opt/bitdge/server/logs/healthcheck.log
SITE=https://bitdge.com
FAIL=0

note(){ echo "$(date '+%F %T') $1" >>"$LOG"; }

check(){ # $1=名字 $2=URL $3=响应必须包含的子串（可选）
  local body
  if ! body=$(curl -fsS --max-time 25 "$2" 2>/dev/null); then
    note "FAIL $1 (http)"; FAIL=1; return
  fi
  if [ -n "${3:-}" ] && ! grep -qF "$3" <<<"$body"; then
    note "FAIL $1 (content)"; FAIL=1; return
  fi
  note "ok   $1"
}

check health    "$SITE/api/health"                 '"ok":true'
check feed      "$SITE/api/feed?type=all&limit=3"  '"cards"'
check watchlist "$SITE/api/watchlist"              '"traders"'
check homepage  "$SITE/"                           '连接中断，重试中'

# WS 握手（走 nginx Upgrade，正常应 101；101 后连接挂起等数据，curl 会等到超时，
# 所以只取状态码判断，不能看退出码）
code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 --http1.1 \
    -H "Connection: Upgrade" -H "Upgrade: websocket" \
    -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
    "$SITE/ws" 2>/dev/null || true)
if [ "$code" = "101" ]; then
  note "ok   ws-handshake"
else
  note "FAIL ws-handshake (http=$code)"; FAIL=1
fi

[ "$FAIL" -eq 0 ] && exit 0

note "ACTION 接口异常，执行 systemctl restart bitdge"
systemctl restart bitdge
sleep 5
if curl -fsS --max-time 20 "$SITE/api/health" >/dev/null 2>&1; then
  msg="接口异常，已自动重启 bitdge 并恢复"
else
  msg="接口异常，自动重启后仍失败，请人工处理"
fi
note "ALERT $msg"

set -a; . /opt/bitdge/bitdge.env; set +a
python3 - "$msg" <<'PY'
import os, sys, urllib.parse, urllib.request
key = (os.environ.get("BARK_KEY") or "").strip()
if not key:
    sys.exit(0)
server = (os.environ.get("BARK_SERVER") or "https://api.day.app").rstrip("/")
msg = sys.argv[1]
url = f"{server}/{key}/{urllib.parse.quote('Bitdge巡检')}/{urllib.parse.quote(msg)}?group=Bitdge&sound=alarm&level=timeSensitive"
try:
    urllib.request.urlopen(url, timeout=15)
except Exception as e:
    print(f"bark send failed: {e}", file=sys.stderr)
PY
