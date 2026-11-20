#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root: sudo ./scripts/install.sh"
  exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/opt/selfhost-nas"
CFG_DIR="/etc/selfhost-nas"

echo "[1/7] Installing core OS packages (Python, Samba, SMART, LVM, Parted, Avahi, NTFS/exFAT)..."
apt-get update -qq || true
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  python3 python3-venv python3-pip rsync smartmontools lvm2 samba samba-common-bin parted e2fsprogs ntfs-3g exfatprogs avahi-daemon curl git
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq wsdd >/dev/null 2>&1 || true

# Prevent laptop NAS hosts from sleeping when lid is closed
mkdir -p /etc/systemd/logind.conf.d
cat <<'EOF' > /etc/systemd/logind.conf.d/selfhost-nas-nosleep.conf
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF
systemctl reload-or-restart systemd-logind >/dev/null 2>&1 || true

echo "[2/7] Ensuring Docker Engine & Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-plugin || curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker
if ! docker compose version >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-compose-plugin || true
fi

echo "[3/7] Enabling LAN discovery and Samba services..."
getent group sambashare >/dev/null 2>&1 || groupadd --system sambashare
systemctl enable --now avahi-daemon smbd nmbd || true

echo "[4/7] Syncing application files to ${APP_DIR}..."
mkdir -p "${APP_DIR}" "${CFG_DIR}/stacks"
rsync -a --delete --exclude='.git' --exclude='node_modules' --exclude='.venv' --exclude='frontend/dist' "${REPO_DIR}/" "${APP_DIR}/"
chown -R root:root "${APP_DIR}"
find "${APP_DIR}" -type d -exec chmod 0755 {} +
find "${APP_DIR}" -type f -exec chmod 0644 {} +
chmod 0755 "${APP_DIR}/scripts/install.sh" "${APP_DIR}/scripts/backup_mirror.py"

echo "[5/7] Setting up Python virtual environment..."
rm -rf "${APP_DIR}/.venv"
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --quiet --upgrade pip
"${APP_DIR}/.venv/bin/pip" install --quiet -r "${APP_DIR}/backend/requirements.txt"

echo "[6/7] Building Web UI if needed & preserving existing configs..."
if [ -d "${REPO_DIR}/frontend/dist" ]; then
  rm -rf "${APP_DIR}/frontend/dist"
  cp -a "${REPO_DIR}/frontend/dist" "${APP_DIR}/frontend/dist"
elif command -v node >/dev/null 2>&1 && [ "$(node -v | sed 's/v//' | cut -d. -f1)" -ge 20 ]; then
  (cd "${APP_DIR}/frontend" && npm ci --quiet && npm run build)
elif command -v docker >/dev/null 2>&1; then
  echo "Node.js >= 20 not found on host; building UI bundle cleanly via node:20-alpine container..."
  docker run --rm -v "${APP_DIR}/frontend:/app" -w /app node:20-alpine sh -c "npm ci --quiet && npm run build"
fi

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

echo "[7/7] Installing systemd units, firewall ports & starting Caddy proxy..."
cp "${APP_DIR}/deploy/systemd/selfhost-nas.service" /etc/systemd/system/selfhost-nas.service
cp "${APP_DIR}/deploy/systemd/nas-mirror.service" /etc/systemd/system/nas-mirror.service
cp "${APP_DIR}/deploy/systemd/nas-mirror.timer" /etc/systemd/system/nas-mirror.timer
systemctl daemon-reload
systemctl enable --now selfhost-nas.service

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 80/tcp comment "Self-Host NAS Hub" || true
  ufw allow 445/tcp comment "Samba LAN" || true
  ufw allow 2283/tcp comment "Immich Photos" || true
  ufw allow 5353/udp comment "Avahi mDNS" || true
fi

if command -v docker >/dev/null 2>&1 && [ -d "${APP_DIR}/frontend/dist" ]; then
  docker compose -f "${APP_DIR}/deploy/docker-compose.yml" up -d --force-recreate
fi

LAN_IP=$(hostname -I | awk '{print $1}')
echo "Done! Open http://${LAN_IP}/ or http://$(hostname).local/ to run the Setup Wizard."
