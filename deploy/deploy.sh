#!/usr/bin/env bash
# Folio 非交互部署脚本（天翼云：本地构建前端 → 打包后端与静态资源 → 上传 → 远端安装）。
# 默认目标 117.62.207.234:8085，可通过环境变量覆盖：DEPLOY_SERVER / DEPLOY_USER / DEPLOY_SSH_PORT / DEPLOY_HTTP_PORT
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="${DEPLOY_SERVER:-117.62.207.234}"
REMOTE_USER="${DEPLOY_USER:-root}"
SSH_PORT="${DEPLOY_SSH_PORT:-22}"
HTTP_PORT="${DEPLOY_HTTP_PORT:-8085}"
RELEASE_ID="$(date -u +%Y%m%dT%H%M%SZ)"
ARCHIVE="/tmp/folio-${RELEASE_ID}.tar.gz"
PUBLISH_DIR="$ROOT/artifacts/linux-x64-${RELEASE_ID}"
TARGET="${REMOTE_USER}@${SERVER}"
SSH_OPTS=(-o StrictHostKeyChecking=yes -o ConnectTimeout=20)

cleanup() {
  if [[ -f "$ARCHIVE" ]]; then rm -f "$ARCHIVE" || true; fi
}
trap cleanup EXIT

for tool in npm ssh scp tar curl python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing command: $tool" >&2; exit 1; }
done

echo "==> Build frontend"
(cd "$ROOT/frontend" && npm run build)

echo "==> Assemble $PUBLISH_DIR"
rm -rf "$PUBLISH_DIR"
mkdir -p "$PUBLISH_DIR/backend" "$PUBLISH_DIR/static"
cp -R "$ROOT/backend/app" "$PUBLISH_DIR/backend/app"
cp "$ROOT/backend/requirements.txt" "$PUBLISH_DIR/backend/requirements.txt"
find "$PUBLISH_DIR/backend" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
cp -R "$ROOT/frontend/dist/." "$PUBLISH_DIR/static/"

if [[ ! -f "$PUBLISH_DIR/static/index.html" || ! -f "$PUBLISH_DIR/backend/app/main.py" ]]; then
  echo "Publish output is incomplete." >&2
  exit 1
fi

echo "==> Archive $RELEASE_ID"
tar -czf "$ARCHIVE" -C "$PUBLISH_DIR" .

echo "==> Upload to $TARGET"
scp -P "$SSH_PORT" "${SSH_OPTS[@]}" "$ARCHIVE" "$ROOT/deploy/install-server.sh" "$ROOT/deploy/folio.service" "$TARGET:/tmp/"

echo "==> Install and restart service"
ssh -p "$SSH_PORT" "${SSH_OPTS[@]}" "$TARGET" "bash /tmp/install-server.sh /tmp/$(basename "$ARCHIVE") $RELEASE_ID $HTTP_PORT"

echo "==> Remote health check"
curl --fail --silent --max-time 15 "http://$SERVER:$HTTP_PORT/api/health" && echo

echo "Deployment complete: http://$SERVER:$HTTP_PORT"
