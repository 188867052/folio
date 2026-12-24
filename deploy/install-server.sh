#!/usr/bin/env bash
# Folio 远端安装脚本：解压发布包、准备运行环境、切换 current 并重启服务。
set -Eeuo pipefail

archive="${1:?deployment archive required}"
release_id="${2:?release id required}"
http_port="${3:?HTTP port required}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run this installer as root." >&2
  exit 1
fi
if [[ ! "$release_id" =~ ^[0-9]{8}T[0-9]{6}Z$ ]]; then
  echo "Invalid release id." >&2
  exit 1
fi
if [[ ! "$http_port" =~ ^[0-9]{1,5}$ ]] || (( http_port < 1 || http_port > 65535 )); then
  echo "Invalid HTTP port." >&2
  exit 1
fi

for command_name in tar systemctl curl python3; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Required command is missing: $command_name" >&2
    exit 1
  fi
done

if ! id folio >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/folio --shell /sbin/nologin folio
fi

install -d -m 0755 /opt/folio/releases /etc/folio
install -d -o folio -g folio -m 0750 /var/lib/folio

release_dir="/opt/folio/releases/$release_id"
staging_dir="/opt/folio/releases/.${release_id}.staging"
rm -rf -- "$staging_dir"
install -d -m 0755 "$staging_dir"
tar -xzf "$archive" -C "$staging_dir"

if [[ ! -f "$staging_dir/backend/app/main.py" || ! -f "$staging_dir/static/index.html" ]]; then
  echo "The uploaded bundle is missing backend/app/main.py or static/index.html." >&2
  rm -rf -- "$staging_dir"
  exit 1
fi

# 运行环境（venv）只需安装一次依赖；后续发布复用。
if [[ ! -x /opt/folio/venv/bin/uvicorn ]]; then
  echo "==> Creating Python virtualenv at /opt/folio/venv"
  python3 -m venv /opt/folio/venv
  /opt/folio/venv/bin/pip install -q --disable-pip-version-check \
    -i https://mirrors.tencent.com/pypi/simple --trusted-host mirrors.tencent.com \
    -r "$staging_dir/backend/requirements.txt"
fi

find "$staging_dir" -type d -exec chmod 0755 {} +
find "$staging_dir" -type f -exec chmod 0644 {} +
chown -R root:root "$staging_dir"
rm -rf -- "$release_dir"
mv -- "$staging_dir" "$release_dir"

cat > /etc/folio/folio.env <<EOF
FOLIO_DATA_DIR=/var/lib/folio
FOLIO_STATIC_DIR=/opt/folio/current/static
EOF
chmod 0644 /etc/folio/folio.env

sed "s/__PORT__/$http_port/" /tmp/folio.service > /etc/systemd/system/folio.service
chmod 0644 /etc/systemd/system/folio.service

ln -sfn "$release_dir" /opt/folio/current.next
mv -Tf /opt/folio/current.next /opt/folio/current

if systemctl is-active --quiet firewalld; then
  firewall-cmd --permanent "--add-port=${http_port}/tcp" >/dev/null || true
  firewall-cmd --reload >/dev/null || true
fi

systemctl daemon-reload
systemctl enable folio.service >/dev/null 2>&1 || true
systemctl restart folio.service

ready=0
for _ in $(seq 1 30); do
  if curl --fail --silent "http://127.0.0.1:${http_port}/api/health" >/dev/null; then
    ready=1
    break
  fi
  sleep 1
done

if [[ "$ready" -ne 1 ]]; then
  systemctl --no-pager --full status folio.service || true
  journalctl -u folio.service -n 60 --no-pager || true
  exit 1
fi

echo "Deployment ready: http://$(hostname -I | awk '{print $1}'):${http_port}"
echo "API health: http://127.0.0.1:${http_port}/api/health"
echo "SQLite data: /var/lib/folio/folio.db"
