#!/usr/bin/env bash
# Bitdge 腾讯云部署：复制到 /opt/bitdge + venv + systemd + 开机自启
# 用法：sudo bash deploy/install.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/opt/bitdge

echo "==> 复制 $SRC -> $DEST"
mkdir -p "$DEST"
rsync -a --delete \
  --exclude 'data/bitdge.db' --exclude 'logs/' --exclude '__pycache__/' \
  --exclude 'server/config.json' \
  "$SRC/server" "$SRC/web" "$SRC/deploy" "$SRC/README.md" "$DEST/"

# 版本可追溯：部署即记录 git 版本（线上跑的是哪个版本随时可查，见 AGENTS.md 版本纪律）
GIT_HASH=$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo unknown)
echo "$GIT_HASH $(date '+%F %T') install.sh deploy" > "$DEST/VERSION"

[ -f "$DEST/server/config.json" ] || cp "$DEST/server/config.example.json" "$DEST/server/config.json"
echo "!! 请先编辑 $DEST/server/config.json（traders / twitter_accounts / channels）"
echo "!! 密钥建议写 $DEST/bitdge.env：TWITTER_AUTH_TOKEN=... BARK_KEY= ..."

echo "==> python venv + 依赖"
if [ ! -x "$DEST/venv/bin/python" ]; then
  python3 -m venv "$DEST/venv"
fi
"$DEST/venv/bin/pip" install -q --upgrade pip
"$DEST/venv/bin/pip" install -q fastapi "uvicorn[standard]"

echo "==> systemd"
cp "$DEST/deploy/bitdge.service" /etc/systemd/system/bitdge.service
systemctl daemon-reload
systemctl enable bitdge
systemctl restart bitdge

echo "==> 完成"
systemctl --no-pager --full status bitdge | head -12 || true
echo "看日志：journalctl -u bitdge -f"
