#!/usr/bin/env bash
set -euo pipefail
umask 077

fail() { echo "ERROR: $*" >&2; exit 1; }

if [ "${1:-}" = "--recover" ]; then
  [ "$#" -le 2 ] || fail "Usage: sudo ./scripts/install.sh --recover [--acknowledge-legacy-proxy]"
  [ "$(uname -s)" = Linux ] || fail "Installer recovery requires the Linux host where the NAS was installed."
  command -v python3 >/dev/null 2>&1 || fail "Python 3 is needed for recovery diagnostics; finish the OS Python bootstrap first."
  if [ "$#" -eq 2 ]; then
    [ "$2" = "--acknowledge-legacy-proxy" ] || fail "Usage: sudo ./scripts/install.sh --recover [--acknowledge-legacy-proxy]"
    exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install_recovery.py" review --acknowledge-legacy-proxy
  fi
  exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install_recovery.py" review
fi

if [ "${1:-}" = "--check" ] || [ "${1:-}" = "--diagnose" ]; then
  [ "$#" -eq 1 ] || fail "Usage: ./scripts/install.sh [--check|--diagnose]"
  command -v python3 >/dev/null 2>&1 || fail "Install Python 3 first to run read-only diagnostics."
  CHECK_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install_check.py"
  if [ "$1" = "--diagnose" ]; then
    exec python3 "$CHECK_SCRIPT" --json
  fi
  exec python3 "$CHECK_SCRIPT"
fi

if [ "$(uname -s)" != "Linux" ] || [ ! -f /etc/os-release ]; then
  fail "This installer requires Ubuntu 24.04+ or Debian 12+ with systemd."
fi
. /etc/os-release
case "${ID:-}" in
  ubuntu) dpkg --compare-versions "${VERSION_ID:-0}" ge 24.04 || fail "Ubuntu 24.04+ is required (Python 3.11+)." ;;
  debian) dpkg --compare-versions "${VERSION_ID:-0}" ge 12 || fail "Debian 12+ is required." ;;
  *) fail "Unsupported OS: ${PRETTY_NAME:-unknown}. Use Ubuntu 24.04+ or Debian 12+." ;;
esac
[ -d /run/systemd/system ] || fail "systemd must be running; ordinary Docker containers and WSL without systemd are not supported."
case "$(uname -m)" in
  x86_64|aarch64) ;;
  *) fail "Only 64-bit x86 and ARM hosts are supported." ;;
esac
[ "$#" -eq 0 ] || fail "Usage: sudo ./scripts/install.sh [--check|--diagnose]"

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root: sudo ./scripts/install.sh"
  exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if command -v python3 >/dev/null 2>&1; then
  python3 "${REPO_DIR}/scripts/install_ports.py" || fail "Control listener ownership could not be confirmed. No package or service changes were started."
  python3 "${REPO_DIR}/scripts/install_check.py" || fail "Read-only installation checks failed. Resolve the reported conflicts before retrying."
fi
APP_DIR="/opt/selfhost-nas"
CFG_DIR="/etc/selfhost-nas"
[ "$(readlink -m "$REPO_DIR")" != "$(readlink -m "$APP_DIR")" ] || fail "Run installation or upgrade from a separate source checkout, not from the installed /opt/selfhost-nas directory. This keeps the running release and recovery tools independent."
exec 9>/run/selfhost-nas-install.lock
flock -n 9 || fail "Another installation is in progress."
# The API, background workers, and scheduled mirror share this same OS lock.
STATE_DIR="${SELFHOST_NAS_STATE_DIR:-/var/lib/selfhost-nas}"
if [ -f "${CFG_DIR}/.env" ]; then
  CONFIGURED_STATE_DIR=$(sed -n 's/^[[:space:]]*SELFHOST_NAS_STATE_DIR[[:space:]]*=[[:space:]]*//p' "${CFG_DIR}/.env" | tail -n 1 | sed 's/[[:space:]]*$//')
  case "${CONFIGURED_STATE_DIR}" in
    \"*\"|\'*\') CONFIGURED_STATE_DIR="${CONFIGURED_STATE_DIR:1:-1}" ;;
  esac
  if [ -n "${CONFIGURED_STATE_DIR}" ]; then
    [ -z "${SELFHOST_NAS_STATE_DIR:-}" ] || [ "$SELFHOST_NAS_STATE_DIR" = "$CONFIGURED_STATE_DIR" ] || fail "Operation state directory differs from the installed service configuration."
    STATE_DIR="${CONFIGURED_STATE_DIR}"
  elif [ "$STATE_DIR" != "/var/lib/selfhost-nas" ]; then
    fail "Set the custom SELFHOST_NAS_STATE_DIR in the installed .env first so the API, backup timer, and installer share one lock."
  fi
fi
[[ "${STATE_DIR}" = /* ]] || fail "SELFHOST_NAS_STATE_DIR must be an absolute path."
case "$(readlink -m "${STATE_DIR}")" in
  /|/etc|/usr|/var|/var/lib|/opt|/home|/root) fail "Operation state needs its own dedicated directory." ;;
esac
install -d -m 0700 "${STATE_DIR}"
exec 8>"${STATE_DIR}/operation.lock"
flock -n 8 || fail "A NAS operation is running. Wait for it to finish before installing or upgrading."
[ ! -L "${APP_DIR}" ] || fail "Application directory must not be a symlink."
AVAILABLE_KB=$(df -Pk /opt | awk 'NR==2 {print $4}')
[ "${AVAILABLE_KB}" -ge 2097152 ] || fail "At least 2 GiB free on /opt is required for staging and rollback."
STAGING=""
PREVIOUS=""
SWAPPED=0
UNITS_SNAPSHOT=""
TIMER_WAS_ACTIVE=""
INSTALL_OPERATION_ID=""
PROXY_EXTRACT_ID=""
PROXY_SNAPSHOT=""
GUARD_FILES=()
HAD_PREVIOUS=0
NEW_UNITS=""
RECOVERY_TOOL="${REPO_DIR}/scripts/install_recovery.py"
activation() {
  SELFHOST_NAS_STATE_DIR="${STATE_DIR}" python3 "$RECOVERY_TOOL" "$@" --install-fd 9 --operation-fd 8
}
operation_journal() {
  SELFHOST_NAS_STATE_DIR="${STATE_DIR}" PYTHONPATH="${REPO_DIR}/backend" python3 -m app.operations "$@" --fd 8
}
check_runtime_health() {
  curl --fail --silent --show-error --retry 10 --retry-delay 1 --retry-connrefused --retry-all-errors --max-time 5 http://127.0.0.1:8090/api/health >/dev/null &&
  curl --fail --silent --show-error --retry 10 --retry-delay 1 --retry-connrefused --retry-all-errors --max-time 5 http://127.0.0.1/api/health >/dev/null &&
  systemctl is-active --quiet selfhost-nas.service &&
  { if [ -f /etc/systemd/system/selfhost-nas-proxy.service ]; then
      systemctl is-active --quiet selfhost-nas-proxy.service
    else
      [ "$(docker inspect --format '{{.State.Running}}' selfhost-nas-caddy)" = true ]
    fi; }
}
rollback() {
  rc=$?
  [ -z "$PROXY_EXTRACT_ID" ] || docker rm "$PROXY_EXTRACT_ID" >/dev/null 2>&1 || true
  if [ "$rc" -ne 0 ]; then
    echo "Installation failed. Runtime configuration and NAS data have not been removed." >&2
    if [ "$SWAPPED" -eq 1 ]; then
      systemctl stop selfhost-nas-proxy.service || true
      systemctl stop selfhost-nas.service || true
      systemctl stop selfhost-nas-core.service || true
      activation recover || echo "Durable activation recovery requires review; no release directories were discarded." >&2
      if [ -n "$PROXY_SNAPSHOT" ] && [ -f "$PROXY_SNAPSHOT" ]; then
        python3 "${REPO_DIR}/scripts/proxy_migration.py" rollback "$PROXY_SNAPSHOT" || echo "Proxy rollback needs manual review; the legacy container and TLS volumes were retained." >&2
      fi
      if [ "$HAD_PREVIOUS" -eq 1 ] && [ -f "${UNITS_SNAPSHOT}/selfhost-nas-proxy.service" ]; then
        systemctl restart selfhost-nas-proxy.service || true
      fi
      if [ "$HAD_PREVIOUS" -eq 1 ] && check_runtime_health; then
        echo "Restored the previous application release; backend and proxy health verified." >&2
      else
        echo "Automatic recovery could not confirm a healthy previous release. Review the retained files and service logs." >&2
      fi
      [ "$TIMER_WAS_ACTIVE" != "active" ] || systemctl start nas-mirror.timer || true
    fi
    [ -z "$STAGING" ] || echo "Staged files retained for diagnosis: $STAGING" >&2
    if [ -n "$INSTALL_OPERATION_ID" ]; then
      operation_journal external-finish --id "$INSTALL_OPERATION_ID" --error "Installation exited with status ${rc}; check the rollback report."
    fi
  fi
}
trap rollback EXIT

# Journal as early as the standard-library-only CLI can run, before package or
# service changes. Hosts without Python still need the OS bootstrap first.
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; assert sys.version_info >= (3, 11)' 2>/dev/null; then
  activation recover
  INSTALL_OPERATION_ID=$(operation_journal external-start --kind upgrade)
fi

echo "[1/7] Installing core OS packages (Python, Samba, SMART, LVM, Parted, Avahi, NTFS/exFAT)..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  python3 python3-venv python3-pip python3-samba rsync restic smartmontools lvm2 samba samba-common-bin parted e2fsprogs btrfs-progs ntfs-3g exfatprogs avahi-daemon curl git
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
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is unavailable. Install the Compose plugin, then rerun this installer."
docker info >/dev/null 2>&1 || fail "Docker daemon is unavailable."
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ is required"'
[ -n "$INSTALL_OPERATION_ID" ] || INSTALL_OPERATION_ID=$(operation_journal external-start --kind upgrade)

echo "[3/7] Preparing LAN discovery and Samba group..."
getent group sambashare >/dev/null 2>&1 || groupadd --system sambashare
# An upgrade must preserve a deliberately stopped data service while staging.
# Samba activation belongs to confirmed setup/share operations, after guards.
systemctl enable --now avahi-daemon || true

echo "[4/7] Staging application files; keeping the installed release running..."
mkdir -p "${CFG_DIR}/stacks"
STAGING=$(mktemp -d /opt/selfhost-nas-stage.XXXXXX)
rsync -a --include='.env.example' --exclude='.env*' --exclude='*.local.yaml' --exclude='.nas-release-id' --exclude='.git' --exclude='.nas-lab' --exclude='node_modules' --exclude='.venv' --exclude='frontend/dist' --exclude='__pycache__' --exclude='.pytest_cache' --exclude='config.yaml' --exclude='data' --exclude='logs' "${REPO_DIR}/" "${STAGING}/"
chown -R root:root "${STAGING}"
find "${STAGING}" -type d -exec chmod 0755 {} +
find "${STAGING}" -type f -exec chmod 0644 {} +
chmod 0755 "${STAGING}/scripts/install.sh" "${STAGING}/scripts/backup_mirror.py"

echo "[5/7] Setting up Python virtual environment..."
python3 -m venv "${STAGING}/.venv"
"${STAGING}/.venv/bin/python" -m pip install --quiet -r "${STAGING}/backend/requirements.lock"
# This environment contains public runtime code only. The HTTP gateway must
# be able to execute/import it without access to private NAS configuration.
chmod -R a+rX "${STAGING}/.venv"

echo "[6/7] Building Web UI if needed & preserving existing configs..."
if command -v node >/dev/null 2>&1 && node -e 'const [m,n]=process.versions.node.split(".").map(Number); process.exit((m===20&&n>=19)||(m===22&&n>=12)||m>22?0:1)'; then
  (cd "${STAGING}/frontend" && sh "${STAGING}/scripts/build_frontend.sh")
elif command -v docker >/dev/null 2>&1; then
  echo "Compatible Node.js not found on host; building UI bundle via a temporary Node 22 container..."
  docker run --rm -v "${STAGING}:/workspace" -w /workspace/frontend node:22-alpine sh /workspace/scripts/build_frontend.sh
fi
[ -s "${STAGING}/frontend/dist/index.html" ] || fail "Frontend build did not produce index.html."
# Host npm inherits the private installer umask. Static assets are public code
# and must remain readable by the independent, unprivileged proxy.
chmod -R a+rX "${STAGING}/frontend/dist"
# Extract the official image's standalone binary without starting a second
# listener. The management proxy then runs independently of Docker/data mounts.
install -d -m 0755 "${STAGING}/bin"
PROXY_EXTRACT_ID=$(docker create --network none --label selfhost-nas.role=proxy-extract caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0)
docker cp "${PROXY_EXTRACT_ID}:/usr/bin/caddy" "${STAGING}/bin/caddy"
chmod 0755 "${STAGING}/bin/caddy"
"${STAGING}/bin/caddy" version
docker rm "$PROXY_EXTRACT_ID" >/dev/null
PROXY_EXTRACT_ID=""
(cd "${STAGING}/backend" && "${STAGING}/.venv/bin/python" -c 'from app.main import app; print("Backend imports verified")')

if [ ! -f "${CFG_DIR}/config.yaml" ]; then
  cp "${STAGING}/config.example.yaml" "${CFG_DIR}/config.yaml"
  chmod 0600 "${CFG_DIR}/config.yaml"
fi

if [ ! -f "${CFG_DIR}/.env" ]; then
  SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  cat <<EOF > "${CFG_DIR}/.env"
SELFHOST_NAS_CONFIG=${CFG_DIR}/config.yaml
SELFHOST_NAS_SECRET=${SECRET}
SELFHOST_NAS_STATE_DIR=${STATE_DIR}
SELFHOST_NAS_HOST=127.0.0.1
SELFHOST_NAS_PORT=8090
CADDY_PORT=80
EOF
  chmod 0600 "${CFG_DIR}/.env"
fi

if [ ! -f "${CFG_DIR}/Caddyfile" ]; then
  cp "${STAGING}/deploy/Caddyfile.template" "${CFG_DIR}/Caddyfile"
fi

SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" "${STAGING}/.venv/bin/python" -c 'import sys; sys.path.insert(0, sys.argv[1]); from app.config import load_config; load_config()' "${STAGING}/backend"
SETUP_TOKEN=$(SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" "${STAGING}/.venv/bin/python" "${STAGING}/scripts/setup_pairing.py")
MIRROR_UNIT=$(SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" "${STAGING}/.venv/bin/python" -c 'import sys,re; sys.path.insert(0,sys.argv[1]); from app.config import load_config; name=load_config().modules.mirror_backup.service_unit; assert re.fullmatch(r"[A-Za-z0-9_.@-]+", name); assert name not in ("docker.service","smbd.service") and not name.startswith("selfhost-nas"); print(name)' "${STAGING}/backend")
GUARD_FILES=(docker.service.d/mounts.conf smbd.service.d/mounts.conf "${MIRROR_UNIT}.d/mounts.conf")
UNITS_SNAPSHOT=$(mktemp -d /opt/selfhost-nas-units.XXXXXX)
for unit in selfhost-nas.service selfhost-nas-core.service selfhost-nas-proxy.service nas-mirror.service nas-mirror.timer "${GUARD_FILES[@]}"; do
  mkdir -p "${UNITS_SNAPSHOT}/$(dirname "$unit")"
  [ ! -f "/etc/systemd/system/${unit}" ] || cp "/etc/systemd/system/${unit}" "${UNITS_SNAPSHOT}/${unit}"
done
PROXY_SNAPSHOT="${UNITS_SNAPSHOT}/proxy-state.json"
python3 "${REPO_DIR}/scripts/proxy_migration.py" snapshot "$PROXY_SNAPSHOT"
NEW_UNITS=$(mktemp -d /opt/selfhost-nas-new-units.XXXXXX)
for unit in selfhost-nas.service selfhost-nas-core.service selfhost-nas-proxy.service nas-mirror.service nas-mirror.timer; do
  cp "${STAGING}/deploy/systemd/${unit}" "${NEW_UNITS}/${unit}"
done
SELFHOST_NAS_SYSTEMD_DIR="$NEW_UNITS" SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" "${STAGING}/.venv/bin/python" -c 'import sys; sys.path.insert(0,sys.argv[1]); from app.config import load_config; from app.services.stack_generator import ensure_mount_guards; ensure_mount_guards(load_config())' "${STAGING}/backend"
getent group nas-web >/dev/null 2>&1 || groupadd --system nas-web
id -u nas-web >/dev/null 2>&1 || useradd --system --gid nas-web --home-dir /nonexistent --shell /usr/sbin/nologin nas-web
python3 -c 'import os,pwd,grp; u=pwd.getpwnam("nas-web"); g=grp.getgrnam("nas-web"); assert u.pw_uid>0 and u.pw_gid==g.gr_gid and u.pw_dir=="/nonexistent" and u.pw_shell=="/usr/sbin/nologin" and set(os.getgrouplist("nas-web",u.pw_gid))=={g.gr_gid}, "Existing nas-web account is not a dedicated restricted system account; review it before installation"'
ensure_proxy_account() {
  getent group selfhost-nas-proxy >/dev/null 2>&1 || groupadd --system selfhost-nas-proxy
  id -u selfhost-nas-proxy >/dev/null 2>&1 || useradd --system --gid selfhost-nas-proxy --home-dir /nonexistent --shell /usr/sbin/nologin selfhost-nas-proxy
  python3 -c 'import os,pwd,grp; u=pwd.getpwnam("selfhost-nas-proxy"); g=grp.getgrnam("selfhost-nas-proxy"); assert u.pw_uid>0 and u.pw_gid==g.gr_gid and u.pw_dir=="/nonexistent" and u.pw_shell=="/usr/sbin/nologin" and set(os.getgrouplist("selfhost-nas-proxy",u.pw_gid))=={g.gr_gid}, "Existing selfhost-nas-proxy account is not a dedicated restricted system account; review it before installation"'
}
if grep -q '^selfhost-nas-proxy:' /etc/passwd || ! id -u selfhost-nas-proxy >/dev/null 2>&1; then
  ensure_proxy_account
else
  python3 -c 'import pwd; u=pwd.getpwnam("selfhost-nas-proxy"); assert u.pw_gecos == "Dynamic User", "Existing selfhost-nas-proxy account is not a dedicated restricted system account; review it before installation"'
fi
activation bootstrap
RECOVERY_TOOL=/usr/local/lib/selfhost-nas/install_recovery.py
systemctl daemon-reload
systemctl enable selfhost-nas-install-recovery.service selfhost-nas-storage-recovery.service
TIMER_WAS_ACTIVE=$(systemctl is-active nas-mirror.timer || true)
systemctl stop nas-mirror.timer || true
if systemctl is-active --quiet nas-mirror.service; then
  [ "$TIMER_WAS_ACTIVE" != "active" ] || systemctl start nas-mirror.timer
  fail "A backup is running. Wait for completion and retry the upgrade."
fi
PREVIOUS="${APP_DIR}.previous.$(date +%Y%m%d%H%M%S).$$"
[ ! -d "$APP_DIR" ] || HAD_PREVIOUS=1
activation prepare --staging "$STAGING" --previous "$PREVIOUS" --new-units "$NEW_UNITS" --old-units "$UNITS_SNAPSHOT" --proxy-state "$PROXY_SNAPSHOT" --operation-id "$INSTALL_OPERATION_ID" --proxy-helper "${REPO_DIR}/scripts/proxy_migration.py"
systemctl stop selfhost-nas.service || true
systemctl stop selfhost-nas-core.service || true
SWAPPED=1
activation activate
STAGING=""

echo "[7/7] Installing systemd units, firewall ports & starting Caddy proxy..."
if ! grep -q '^selfhost-nas-proxy:' /etc/passwd; then
  systemctl stop selfhost-nas-proxy.service || true
  ensure_proxy_account
fi
if [ -L /var/lib/selfhost-nas-proxy ] && [ -d /var/lib/private/selfhost-nas-proxy ]; then
  rm -f /var/lib/selfhost-nas-proxy
  mv /var/lib/private/selfhost-nas-proxy /var/lib/selfhost-nas-proxy
fi
if [ -d /var/lib/selfhost-nas-proxy ]; then
  chown -R selfhost-nas-proxy:selfhost-nas-proxy /var/lib/selfhost-nas-proxy
fi
python3 "${REPO_DIR}/scripts/proxy_migration.py" handoff "$PROXY_SNAPSHOT"
activation publish-units
systemctl daemon-reload
systemctl enable selfhost-nas.service
systemctl enable selfhost-nas-core.service
systemctl restart selfhost-nas-core.service
systemctl restart selfhost-nas.service
systemctl enable selfhost-nas-proxy.service
systemctl restart selfhost-nas-proxy.service

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 80/tcp comment "Self-Host NAS Hub" || true
  ufw allow 445/tcp comment "Samba LAN" || true
  ufw allow 2283/tcp comment "Immich Photos" || true
  ufw allow 5353/udp comment "Avahi mDNS" || true
fi

check_runtime_health
[ "$TIMER_WAS_ACTIVE" != "active" ] || systemctl start nas-mirror.timer
activation commit
SWAPPED=0
operation_journal external-finish --id "$INSTALL_OPERATION_ID"
INSTALL_OPERATION_ID=""
[ "$HAD_PREVIOUS" -eq 0 ] || echo "Previous release retained for rollback: $PREVIOUS"

LAN_IP=$(hostname -I | awk '{print $1}')
echo "Done! Open http://${LAN_IP}/ or http://$(hostname).local/ to run the Setup Wizard."
if [ -n "$SETUP_TOKEN" ]; then
  echo "First-owner setup link (keep private): http://${LAN_IP}/#setup=${SETUP_TOKEN}"
  echo "Only this installation code can create the first owner. Keep the link private until setup is complete."
fi
