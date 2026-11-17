#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root: sudo ./scripts/install.sh"
  exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/opt/selfhost-nas"
CFG_DIR="/etc/selfhost-nas"

echo "[1/5] Installing system packages (python3-venv, rsync, smartmontools, samba, lvm2)..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  python3 python3-venv python3-pip rsync smartmontools lvm2 samba curl git

echo "[2/5] Copying application files to ${APP_DIR}..."
mkdir -p "${APP_DIR}" "${CFG_DIR}"
rsync -a --delete --exclude='.git' --exclude='node_modules' --exclude='.venv' "${REPO_DIR}/" "${APP_DIR}/"

echo "[3/5] Setting up Python virtual environment..."
rm -rf "${APP_DIR}/.venv"
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --quiet --upgrade pip
"${APP_DIR}/.venv/bin/pip" install --quiet -r "${APP_DIR}/backend/requirements.txt"

echo "[4/5] Initializing default config and runtime .env..."
if [ ! -f "${CFG_DIR}/config.yaml" ]; then
  cp "${APP_DIR}/config.example.yaml" "${CFG_DIR}/config.yaml"
  chmod 0600 "${CFG_DIR}/config.yaml"
fi

if [ ! -f "${CFG_DIR}/.env" ]; then
  SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  cat <<EOF > "${CFG_DIR}/.env"
SELFHOST_NAS_CONFIG=${CFG_DIR}/config.yaml
SELFHOST_NAS_SECRET=${SECRET}
SELFHOST_NAS_HOST=127.0.0.1
SELFHOST_NAS_PORT=8090
CADDY_PORT=80
EOF
  chmod 0600 "${CFG_DIR}/.env"
fi

if [ ! -f "${CFG_DIR}/Caddyfile" ]; then
  cp "${APP_DIR}/deploy/Caddyfile.template" "${CFG_DIR}/Caddyfile"
fi

echo "[5/5] Installing systemd services and starting Caddy..."
cp "${APP_DIR}/deploy/systemd/selfhost-nas.service" /etc/systemd/system/selfhost-nas.service
cp "${APP_DIR}/deploy/systemd/nas-mirror.service" /etc/systemd/system/nas-mirror.service
cp "${APP_DIR}/deploy/systemd/nas-mirror.timer" /etc/systemd/system/nas-mirror.timer
systemctl daemon-reload
systemctl enable --now selfhost-nas.service

if command -v docker >/dev/null 2>&1; then
  if [ -d "${APP_DIR}/frontend/dist" ]; then
    docker compose -f "${APP_DIR}/deploy/docker-compose.yml" up -d --force-recreate
  else
    echo "NOTE: frontend/dist not built yet. Build frontend with 'cd frontend && npm ci && npm run build' then start deploy/docker-compose.yml."
  fi
fi

echo "Done! Open http://<server-ip>/ to run First-Time Setup Wizard."
