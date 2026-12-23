#!/usr/bin/env bash
# Bitdge 6 小时巡检（cron 驱动，/etc/cron.d/bitdge-healthcheck 每天 00/06/12/18 时 17 分）。
# 范围：网站全栈（health/feed/watchlist/首页/WS 握手）+ 本地服务（bitdge/nginx）+ Bark 通道。
# 自动修复：网站异常 → 重启 bitdge → 复查 → 未恢复再重启 nginx → 复查；
#           Bark 服务端不可达 → TG 兜底通知（bark 不能给自己报丧）。
# 日志：/opt/bitdge/server/logs/healthcheck.log（每次巡检逐项 ok/FAIL + 修复动作）。
# 测试：BITDGE_SITE=https://127.0.0.1:9 DRY_RUN=1 bash healthcheck.sh 可演练故障路径（不重启/不推送）。
set -u
LOG=/opt/bitdge/server/logs/healthcheck.log
SITE=${BITDGE_SITE:-https://bitdge.com}
BARK_SERVER=${BARK_SERVER:-https://api.day.app}
DRY_RUN=${DRY_RUN:-0}

note(){ echo "$(date '+%F %T') $1" >>"$LOG"; }

run_cmd(){ # DRY_RUN 时只记录不执行
  if [ "$DRY_RUN" = "1" ]; then note "DRY-RUN 将执行: $*"; else "$@"; fi
}

# ---------------------------------------------------------------- 网站五项检查
site_checks(){ # 返回 0=全过 1=有失败（逐项写日志）
  local fail=0 body code
  check(){ # $1=名字 $2=URL $3=必须包含的子串（可选）
    local b
    if ! b=$(curl -fsS --max-time 25 "$2" 2>/dev/null); then
      note "FAIL $1 (http)"; fail=1; return
    fi
    if [ -n "${3:-}" ] && ! grep -qF "$3" <<<"$b"; then
      note "FAIL $1 (content)"; fail=1; return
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
    note "FAIL ws-handshake (http=$code)"; fail=1
  fi
  for svc in bitdge nginx; do
    local st
    st=$(systemctl is-active "$svc" 2>/dev/null || true)
    if [ "$st" = "active" ]; then note "ok   service:$svc"; else note "FAIL service:$svc=$st"; fail=1; fi
  done
  return $fail
}

# ---------------------------------------------------------------- 通知
bark_notify(){ # $1=消息；返回非零=发送失败
  [ "$DRY_RUN" = "1" ] && { note "DRY-RUN 将发 Bark: $1"; return 0; }
  set -a; . /opt/bitdge/bitdge.env; set +a
  python3 - "$1" <<'PY'
import os, sys, urllib.parse, urllib.request
key = (os.environ.get("BARK_KEY") or "").strip()
if not key:
    sys.exit(2)
server = (os.environ.get("BARK_SERVER") or "https://api.day.app").rstrip("/")
url = (f"{server}/{key}/{urllib.parse.quote('Bitdge巡检')}/{urllib.parse.quote(sys.argv[1])}"
       f"?group=Bitdge&sound=alarm&level=timeSensitive")
try:
    urllib.request.urlopen(url, timeout=15)
except Exception as e:
    print(f"bark send failed: {e}", file=sys.stderr)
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
  tg_notify "Bitdge 巡检：Bark 推送通道异常（api.day.app 不可达），网站本身不受影响；Bark 服务端故障非本机可修复，已如实记录。" \
    && note "NOTICE 已通过 TG 告知 Bark 通道异常" \
    || note "NOTICE TG 兜底也失败，仅本地日志记录"
fi

if site_checks; then
  note "巡检通过"
  exit 0
fi

note "ACTION 网站异常，第一步：重启 bitdge"
run_cmd systemctl restart bitdge
sleep 5
if site_checks; then
  note "FIXED 重启 bitdge 后恢复"
  bark_notify "网站巡检异常，已自动重启 bitdge 并恢复" || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常已自动重启 bitdge 恢复（Bark 发送失败，改用 TG）"; }
  exit 0
fi

note "ACTION 重启 bitdge 未恢复，第二步：重启 nginx"
run_cmd systemctl restart nginx
sleep 3
if site_checks; then
  note "FIXED 重启 nginx 后恢复"
  bark_notify "网站巡检异常，重启 bitdge 未恢复，重启 nginx 后恢复" || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常，重启 nginx 后恢复（Bark 发送失败，改用 TG）"; }
  exit 0
fi

note "CRITICAL 自动修复失败（bitdge+nginx 重启后仍异常）"
bark_notify "网站巡检异常，自动重启 bitdge+nginx 后仍失败，请人工处理" \
  || { note "NOTICE Bark 告警发送失败，转 TG"; tg_notify "网站巡检异常，重启 bitdge+nginx 后仍失败，请人工处理（Bark 发送失败，改用 TG）"; }
exit 1
