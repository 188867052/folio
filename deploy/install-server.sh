#!/usr/bin/env bash
# Folio 天翼云安装脚本：独立服务 folio.service / 端口 8085 / 数据库 SQL Server(folio)，
# 不碰同机上的 quant(8080)、ledger(8081)、jira(8082)、sso(8083)、workspace(8088)。
set -Eeuo pipefail

archive="${1:?deployment archive required}"
release_id="${2:?release id required}"
http_port="${3:?HTTP port required}"

SSO_SERVER_URL="${SSO_SERVER_URL:-http://117.62.207.234:8083}"
SQL_SERVER="${FOLIO_DB_SERVER:-127.0.0.1,1433}"
SQL_DATABASE="${FOLIO_DB_NAME:-folio}"
PUBLIC_HOST="${FOLIO_PUBLIC_HOST:-${SSO_SERVER_URL#*://}}"
PUBLIC_HOST="${PUBLIC_HOST%%:*}"
PUBLIC_HOST="${PUBLIC_HOST%%/*}"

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
if [[ ! "$SQL_DATABASE" =~ ^[A-Za-z0-9_]+$ ]]; then
    echo "Invalid SQL Server database name: $SQL_DATABASE" >&2
    exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
    echo "This bundle requires an x86_64 Linux host." >&2
    exit 1
fi
for command_name in tar systemctl curl ss python3 sha256sum; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        echo "Missing command: $command_name" >&2
        exit 1
    fi
done

# 端口隔离：只允许本服务自己的进程占用目标端口，发现被其他服务占用即中止。
if systemctl is-active --quiet folio.service 2>/dev/null; then
    folio_pid="$(systemctl show -p MainPID --value folio.service)"
else
    folio_pid="0"
fi
occupied="$(ss -ltnpH "sport = :${http_port}" 2>/dev/null | sed -n 's/.*pid=\([0-9][0-9]*\).*/\1/p' | sort -u || true)"
for pid in $occupied; do
    if [[ "$pid" != "$folio_pid" ]]; then
        echo "Port ${http_port} is already bound by pid ${pid}; refusing to take over another service's port." >&2
        exit 1
    fi
done

# 同机 SSO（8083）的环境文件：提供 SQL Server sa 密码与 folio 客户端密钥。
sso_env=/etc/sso/sso.env
sa_password=""
if [[ -f "$sso_env" ]]; then
    sa_password="$(sed -n 's/^ConnectionStrings__Default=.*[Pp]assword=\([^;]*\).*/\1/p' "$sso_env" | head -n1)"
fi
if [[ -z "$sa_password" ]]; then
    echo "Cannot read SQL Server sa password from $sso_env (ConnectionStrings__Default)." >&2
    exit 1
fi
sso_secret="$(sed -n 's/^Sso__Clients__folio__Secret=//p' "$sso_env" 2>/dev/null | head -n1)"
if [[ -z "$sso_secret" ]]; then
    echo "WARNING: $sso_env has no Sso__Clients__folio__Secret; SSO login will fail until SSO is configured." >&2
fi

sqlcmd=""
for candidate in /opt/mssql-tools18/bin/sqlcmd /opt/mssql-tools/bin/sqlcmd "$(command -v sqlcmd 2>/dev/null || true)"; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then
        sqlcmd="$candidate"
        break
    fi
done
if [[ -z "$sqlcmd" ]]; then
    echo "sqlcmd is required to ensure database ${SQL_DATABASE} exists." >&2
    exit 1
fi
echo "==> Ensuring SQL Server database ${SQL_DATABASE} on ${SQL_SERVER}"
SQLCMDPASSWORD="$sa_password" "$sqlcmd" -S "$SQL_SERVER" -U sa -C -b \
    -Q "IF DB_ID(N'${SQL_DATABASE}') IS NULL CREATE DATABASE [${SQL_DATABASE}];" >/dev/null

if ! id folio >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/folio --shell /sbin/nologin folio
fi
install -d -m 0755 /opt/folio/releases /etc/folio
# 仅存放附件原文件（元数据在 SQL Server）；folio 用户独立属主，其他服务不可见。
install -d -o folio -g folio -m 0750 /var/lib/folio

release_dir="/opt/folio/releases/$release_id"
staging_dir="/opt/folio/releases/.${release_id}.staging"
rm -rf -- "$staging_dir"
install -d -m 0755 "$staging_dir"
tar -xzf "$archive" -C "$staging_dir"

if [[ ! -f "$staging_dir/backend/app/main.py" || ! -f "$staging_dir/static/index.html" || ! -f "$staging_dir/backend/requirements.txt" ]]; then
    echo "The uploaded bundle is missing backend/app/main.py, backend/requirements.txt or static/index.html." >&2
    rm -rf -- "$staging_dir"
    exit 1
fi

# 运行环境（venv）：首次创建，并在 requirements.txt 变化时重装依赖（以内容哈希判定）。
if [[ ! -x /opt/folio/venv/bin/python ]]; then
    echo "==> Creating Python virtualenv at /opt/folio/venv"
    rm -rf /opt/folio/venv
    # 最小化 Ubuntu 的 python3 可能没有 ensurepip：先不带 pip 建环境，下面用 get-pip 引导。
    python3 -m venv --without-pip /opt/folio/venv
fi
if [[ ! -x /opt/folio/venv/bin/pip ]]; then
    echo "==> Bootstrapping pip inside /opt/folio/venv"
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /tmp/folio-get-pip.py
    /opt/folio/venv/bin/python /tmp/folio-get-pip.py -q --disable-pip-version-check --no-warn-script-location \
        -i https://mirrors.tencent.com/pypi/simple --trusted-host mirrors.tencent.com
    rm -f /tmp/folio-get-pip.py
fi
req_hash="$(sha256sum "$staging_dir/backend/requirements.txt" | awk '{print $1}')"
installed_hash="$(cat /opt/folio/requirements.sha256 2>/dev/null || true)"
if [[ ! -x /opt/folio/venv/bin/uvicorn || "$installed_hash" != "$req_hash" ]]; then
    echo "==> Installing Python dependencies"
    /opt/folio/venv/bin/pip install -q --disable-pip-version-check \
        -i https://mirrors.tencent.com/pypi/simple --trusted-host mirrors.tencent.com \
        -r "$staging_dir/backend/requirements.txt"
    printf '%s\n' "$req_hash" > /opt/folio/requirements.sha256
fi
if ! /opt/folio/venv/bin/python -c "import pyodbc" >/dev/null 2>&1; then
    echo "pyodbc is not importable in /opt/folio/venv (ODBC Driver 18 for SQL Server required)." >&2
    rm -rf -- "$staging_dir"
    exit 1
fi

find "$staging_dir" -type d -exec chmod 0755 {} +
find "$staging_dir" -type f -exec chmod 0644 {} +
chown -R root:root "$staging_dir"
rm -rf -- "$release_dir"
mv -- "$staging_dir" "$release_dir"

# 每次部署重写环境文件，保证数据库连接、SSO 地址与回调地址与当前环境一致。
umask 077
cat > /etc/folio/folio.env <<EOF
FOLIO_DATA_DIR=/var/lib/folio
FOLIO_STATIC_DIR=/opt/folio/current/static
FOLIO_DB_SERVER=${SQL_SERVER}
FOLIO_DB_NAME=${SQL_DATABASE}
FOLIO_DB_USER=sa
FOLIO_DB_PASSWORD="${sa_password}"
FOLIO_SSO_ENABLED=true
FOLIO_SSO_SERVER_URL=${SSO_SERVER_URL}
FOLIO_SSO_CLIENT_ID=folio
FOLIO_SSO_CLIENT_SECRET="${sso_secret}"
FOLIO_SSO_REDIRECT_URI=http://${PUBLIC_HOST}:${http_port}/api/auth/sso/callback
EOF
chmod 0600 /etc/folio/folio.env
umask 022

sed "s/__PORT__/$http_port/" /tmp/folio.service > /etc/systemd/system/folio.service
chmod 0644 /etc/systemd/system/folio.service

ln -sfn "$release_dir" /opt/folio/current.next
mv -Tf /opt/folio/current.next /opt/folio/current

if systemctl is-active --quiet firewalld 2>/dev/null; then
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

echo "Deployment ready: http://${PUBLIC_HOST}:${http_port}"
echo "API health: http://127.0.0.1:${http_port}/api/health"
echo "Database: SQL Server ${SQL_SERVER} / ${SQL_DATABASE}"
echo "Uploads: /var/lib/folio/uploads"
