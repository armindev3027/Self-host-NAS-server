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
    exec python3 -B "$CHECK_SCRIPT" --json
  fi
  exec python3 -B "$CHECK_SCRIPT" --summary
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
CHECK_SCRIPT="${REPO_DIR}/scripts/install_check.py"
if command -v python3 >/dev/null 2>&1; then
  python3 -B "$CHECK_SCRIPT" || fail "Read-only installation checks failed. No package or service changes were started."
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
UPGRADE_JOB_ARGS=()
if [ -n "${SELFHOST_NAS_UPGRADE_JOB:-}${SELFHOST_NAS_UPGRADE_FROM:-}" ]; then
  [[ "${SELFHOST_NAS_UPGRADE_JOB:-}" =~ ^[a-f0-9]{32}$ ]] || fail "Invalid dashboard upgrade job."
  [[ "${SELFHOST_NAS_UPGRADE_FROM:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "Invalid installed version for dashboard upgrade."
  [ -f "${APP_DIR}/VERSION" ] && [ "$(cat "${APP_DIR}/VERSION")" = "$SELFHOST_NAS_UPGRADE_FROM" ] ||
    fail "The installed version changed. Check for updates again."
  python3 -B "$CHECK_SCRIPT" --upgrade-ready || fail "The host is no longer ready for a dashboard upgrade."
  UPGRADE_JOB_ARGS=(--id "$SELFHOST_NAS_UPGRADE_JOB")
fi
AVAILABLE_KB=$(df -Pk /opt | awk 'NR==2 {print $4}')
[ "${AVAILABLE_KB}" -ge 2097152 ] || fail "At least 2 GiB free on /opt is required for staging and rollback."
STAGING=""
PREVIOUS=""
SWAPPED=0
UNITS_SNAPSHOT=""
TIMER_WAS_ACTIVE=""
TIMER_STOP_REQUESTED=0
INSTALL_OPERATION_ID=""
PROXY_EXTRACT_ID=""
PROXY_EXTRACT_FILE=""
BOUNDED_PID=""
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
  curl --noproxy "*" --fail --silent --retry 10 --retry-delay 1 --retry-connrefused --retry-all-errors --max-time 5 http://127.0.0.1:8090/api/health >/dev/null &&
  systemctl is-active --quiet selfhost-nas.service &&
  { if [ -f /etc/systemd/system/selfhost-nas-proxy.service ]; then
      systemctl is-active --quiet selfhost-nas-proxy.service
    else
      [ "$(docker inspect --format '{{.State.Running}}' selfhost-nas-caddy)" = true ]
    fi; } &&
  check_proxy_health "${1:-any}"
}
check_proxy_health() {
  local response ca=/var/lib/selfhost-nas-proxy/data/caddy/pki/authorities/local/root.crt
  for _ in {1..12}; do
    if [ "$1" != "https" ]; then
      response=$(curl -fs --noproxy '*' --max-time 3 http://127.0.0.1/api/health) || true
      if [ "$response" = '{"status":"ok"}' ]; then return 0; fi
    fi
    if [ -r "$ca" ]; then
      response=$(curl -fs --noproxy '*' --max-time 3 --cacert "$ca" --resolve localhost:443:127.0.0.1 https://localhost/api/health) || true
      if [ "$response" = '{"status":"ok"}' ]; then return 0; fi
    fi
    sleep 1
  done
  echo "Local proxy health could not be confirmed over HTTP or trusted local HTTPS." >&2
  return 1
}
rollback() {
  rc=$?
  trap '' INT TERM HUP
  if [ -n "$BOUNDED_PID" ]; then
    kill -TERM "$BOUNDED_PID" 2>/dev/null || true
    wait "$BOUNDED_PID" || true
  fi
  if [ -z "$PROXY_EXTRACT_ID" ] && [ -n "$PROXY_EXTRACT_FILE" ] && [ -s "$PROXY_EXTRACT_FILE" ]; then
    read -r PROXY_EXTRACT_ID < "$PROXY_EXTRACT_FILE" || true
    [[ "$PROXY_EXTRACT_ID" =~ ^[a-f0-9]{64}$ ]] || PROXY_EXTRACT_ID=""
  fi
  [ -z "$PROXY_EXTRACT_ID" ] || docker rm "$PROXY_EXTRACT_ID" >/dev/null 2>&1 || true
  if [ "$rc" -ne 0 ]; then
    rollback_result=not_started
    case "$rc" in
      129|130|143) echo "Installation interrupted. Verifying recovery; NAS data has not been removed." >&2 ;;
      124) echo "An installation step reached its time limit. Check network and package availability before retrying." >&2 ;;
      *) echo "Installation failed. Runtime configuration and NAS data have not been removed." >&2 ;;
    esac
    if [ -n "${STEP:-}" ]; then
      echo "Failed during: ${STEP}" >&2
      case "$STEP" in
        "[1/7]"*|"[2/7]"*|"[5/7]"*|"[6/7]"*)
          echo "This step downloads packages (Ubuntu/Debian mirrors, Docker, PyPI, npm). Check the internet connection and DNS, then run the installer again. On a filtered network, see 'Filtered networks and proxies' in the README." >&2 ;;
      esac
      echo "It is safe to run sudo ./scripts/install.sh again after fixing the cause." >&2
    fi
    if [ "$SWAPPED" -eq 1 ]; then
      recovery_ok=1
      systemctl stop selfhost-nas-proxy.service || true
      systemctl stop selfhost-nas.service || true
      systemctl stop selfhost-nas-core.service || true
      if ! activation recover; then
        recovery_ok=0
        echo "Durable activation recovery requires review; no release directories were discarded." >&2
      fi
      if [ -n "$PROXY_SNAPSHOT" ] && [ -f "$PROXY_SNAPSHOT" ]; then
        if ! python3 "${REPO_DIR}/scripts/proxy_migration.py" rollback "$PROXY_SNAPSHOT"; then
          recovery_ok=0
          echo "Proxy rollback needs manual review; the legacy container and TLS volumes were retained." >&2
        fi
      fi
      if [ "$HAD_PREVIOUS" -eq 1 ] && [ -f "${UNITS_SNAPSHOT}/selfhost-nas-proxy.service" ]; then
        systemctl restart selfhost-nas-proxy.service || true
      fi
      if [ "$HAD_PREVIOUS" -eq 1 ] && [ "$recovery_ok" -eq 1 ] && check_runtime_health; then
        rollback_result=restored
        echo "Restored the previous application release; backend and proxy health verified." >&2
      else
        rollback_result=unconfirmed
        echo "Automatic recovery could not confirm a healthy previous release. Review the retained files and service logs." >&2
      fi
    fi
    if [ "$TIMER_STOP_REQUESTED" -eq 1 ] && [ "$TIMER_WAS_ACTIVE" = "active" ]; then
      systemctl start nas-mirror.timer || echo "The previous backup schedule could not be restarted." >&2
    fi
    [ -z "$STAGING" ] || echo "Staged files retained for diagnosis: $STAGING" >&2
    if [ -n "$INSTALL_OPERATION_ID" ]; then
      operation_journal external-finish --id "$INSTALL_OPERATION_ID" --rollback "$rollback_result" --error "Installation exited with status ${rc}; check the rollback report."
    fi
  fi
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

STEP=""
step() {
  STEP="$1"
  echo "$1"
}

apt_get() {
  apt-get "$@" -o Acquire::Retries=1 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30
}

# Bash can handle a terminal interruption immediately while waiting on a child
# job. Stop the timeout supervisor first so it can clean its process group.
run_bounded() {
  local status=0
  timeout --kill-after=20s "$@" &
  BOUNDED_PID=$!
  wait "$BOUNDED_PID" || status=$?
  BOUNDED_PID=""
  return "$status"
}

# Journal as early as the standard-library-only CLI can run, before package or
# service changes. Hosts without Python still need the OS bootstrap first.
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; assert sys.version_info >= (3, 11)' 2>/dev/null; then
  activation recover
  INSTALL_OPERATION_ID=$(operation_journal external-start --kind upgrade "${UPGRADE_JOB_ARGS[@]}")
fi

step "[1/7] Installing core system packages and checking optional features..."
# One refused source (for example download.docker.com answering 403 in Iran)
# makes apt-get update fail although every other list refreshed. Keep going
# with the lists on this machine; a package that truly cannot be installed
# still stops the installer below with this step named.
if ! apt_get update -qq; then
  echo "Warning: some package sources could not be refreshed (see the E: lines above). Continuing with the package lists already on this machine." >&2
  echo "If a package fails to install below, fix or disable that source in /etc/apt/sources.list.d/, or use a proxy (README: Filtered networks and proxies)." >&2
fi
if ! command -v python3 >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt_get install -y -qq python3
  python3 -B "$CHECK_SCRIPT" || fail "Resolve the reported host conflicts before continuing installation."
fi
BASE_PACKAGES=$(python3 "$CHECK_SCRIPT" --packages base)
read -r -a packages <<< "$BASE_PACKAGES"
DEBIAN_FRONTEND=noninteractive apt_get install -y -qq "${packages[@]}"
for profile in samba encrypted_backup discovery smart lvm disk_tools; do
  FEATURE_PACKAGES=$(python3 "$CHECK_SCRIPT" --packages "$profile")
  read -r -a packages <<< "$FEATURE_PACKAGES"
  if ! DEBIAN_FRONTEND=noninteractive apt_get install -y -qq "${packages[@]}"; then
    echo "Optional profile '${profile}' could not be installed. See the readiness report in Services." >&2
  fi
done
DEBIAN_FRONTEND=noninteractive apt_get install -y -qq wsdd >/dev/null 2>&1 || true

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

step "[2/7] Ensuring Docker Engine & Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt_get install -y -qq docker.io || fail "Install a supported local Docker Engine and retry."
fi
systemctl enable docker
if ! systemctl is-active --quiet docker; then
  systemctl start docker
fi
if ! python3 "$CHECK_SCRIPT" --compose; then
  # Ubuntu ships Compose as docker-compose-v2; Docker's own APT repository
  # (needed on Debian 12) calls it docker-compose-plugin. Try the likely name
  # first and hide the expected "Unable to locate package" from the other.
  if [ "${ID:-}" = ubuntu ]; then COMPOSE_PACKAGES=(docker-compose-v2 docker-compose-plugin); else COMPOSE_PACKAGES=(docker-compose-plugin docker-compose-v2); fi
  COMPOSE_INSTALLED=0
  for package in "${COMPOSE_PACKAGES[@]}"; do
    if DEBIAN_FRONTEND=noninteractive apt_get install -y -qq "$package" >/dev/null 2>&1; then COMPOSE_INSTALLED=1; break; fi
  done
  [ "$COMPOSE_INSTALLED" -eq 1 ] ||
    echo "Docker Compose could not be installed, so Immich and FileBrowser cannot be deployed yet. The rest of the NAS still installs. On Debian 12, add Docker's official APT repository (see README), install docker-compose-plugin, then use Check Docker again in Settings." >&2
fi
docker info >/dev/null 2>&1 || fail "Docker daemon is unavailable. Check it with: sudo systemctl status docker"
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ is required"'
[ -n "$INSTALL_OPERATION_ID" ] || INSTALL_OPERATION_ID=$(operation_journal external-start --kind upgrade "${UPGRADE_JOB_ARGS[@]}")

step "[3/7] Preparing LAN discovery and Samba group..."
getent group sambashare >/dev/null 2>&1 || groupadd --system sambashare
# An upgrade must preserve a deliberately stopped data service while staging.
# Samba activation belongs to confirmed setup/share operations, after guards.
systemctl enable --now avahi-daemon || true

step "[4/7] Staging application files; keeping the installed release running..."
mkdir -p "${CFG_DIR}/stacks"
STAGING=$(mktemp -d /opt/selfhost-nas-stage.XXXXXX)
rsync -a --include='.env.example' --exclude='.env*' --exclude='*.local.yaml' --exclude='.nas-release-id' --exclude='.git' --exclude='.nas-lab' --exclude='node_modules' --exclude='.venv' --exclude='frontend/dist' --exclude='__pycache__' --exclude='.pytest_cache' --exclude='config.yaml' --exclude='data' --exclude='logs' "${REPO_DIR}/" "${STAGING}/"
chown -R root:root "${STAGING}"
find "${STAGING}" -type d -exec chmod 0755 {} +
find "${STAGING}" -type f -exec chmod 0644 {} +
chmod 0755 "${STAGING}/scripts/install.sh" "${STAGING}/scripts/backup_mirror.py"

step "[5/7] Setting up Python virtual environment..."
python3 -m venv "${STAGING}/.venv"
"${STAGING}/.venv/bin/python" -m pip install --quiet --timeout 20 --retries 2 -r "${STAGING}/backend/requirements.lock"
# This environment contains public runtime code only. The HTTP gateway must
# be able to execute/import it without access to private NAS configuration.
chmod -R a+rX "${STAGING}/.venv"

step "[6/7] Building Web UI if needed & preserving existing configs..."
NODE_IMAGE='node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a'
CADDY_IMAGE='caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0'
if python3 "$CHECK_SCRIPT" --host-build; then
  run_bounded 10m sh -c 'cd "$1/frontend" && exec sh "$1/scripts/build_frontend.sh"' sh "$STAGING"
elif docker image inspect "$NODE_IMAGE" >/dev/null 2>&1 || run_bounded 5m docker pull -q "$NODE_IMAGE" >/dev/null 2>&1; then
  echo "Building the UI with the pinned Node 22 container."
  run_bounded 10m docker run --pull=never --rm -v "${STAGING}:/workspace" -w /workspace/frontend "$NODE_IMAGE" sh /workspace/scripts/build_frontend.sh
else
  echo "Docker Hub did not provide the Node build image (blocked or offline). That is fine: building with a verified release from nodejs.org instead."
  run_bounded 10m python3 "$REPO_DIR/scripts/install_artifacts.py" node-build "$STAGING" ||
    fail "Could not prepare Node. Check access to nodejs.org and the npm registry, or install a compatible host Node.js and npm."
fi
[ -s "${STAGING}/frontend/dist/index.html" ] || fail "Frontend build did not produce index.html."
# Host npm inherits the private installer umask. Static assets are public code
# and must remain readable by the independent, unprivileged proxy.
chmod -R a+rX "${STAGING}/frontend/dist"
# Extract the official image's standalone binary without starting a second
# listener. The management proxy then runs independently of Docker/data mounts.
install -d -m 0755 "${STAGING}/bin"
if docker image inspect "$CADDY_IMAGE" >/dev/null 2>&1 || run_bounded 5m docker pull -q "$CADDY_IMAGE" >/dev/null 2>&1; then
  PROXY_EXTRACT_FILE="${STAGING}/.proxy-extract-id"
  run_bounded 1m docker create --pull=never --network none --label selfhost-nas.role=proxy-extract "$CADDY_IMAGE" > "$PROXY_EXTRACT_FILE"
  read -r PROXY_EXTRACT_ID < "$PROXY_EXTRACT_FILE"
  [[ "$PROXY_EXTRACT_ID" =~ ^[a-f0-9]{64}$ ]] || fail "Docker did not return a valid proxy container ID."
  rm -f "$PROXY_EXTRACT_FILE"
  PROXY_EXTRACT_FILE=""
  docker cp "${PROXY_EXTRACT_ID}:/usr/bin/caddy" "${STAGING}/bin/caddy"
  chmod 0755 "${STAGING}/bin/caddy"
  docker rm "$PROXY_EXTRACT_ID" >/dev/null
  PROXY_EXTRACT_ID=""
else
  echo "Docker Hub did not provide the Caddy image (blocked or offline). That is fine: using the verified Caddy release from GitHub instead."
  run_bounded 5m python3 "$REPO_DIR/scripts/install_artifacts.py" caddy "$STAGING" ||
    fail "Could not prepare Caddy. Check access to the official Caddy GitHub release assets."
fi
"${STAGING}/bin/caddy" version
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
  (cd "${STAGING}/backend" && SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" ../.venv/bin/python - "${CFG_DIR}/Caddyfile" <<'PY'
from pathlib import Path
import sys
from app.config import load_config
from app.services.atomic_file import replace_bytes
from app.services.stack_generator import render_caddyfile

replace_bytes(Path(sys.argv[1]), render_caddyfile(load_config()).encode(), 0o600)
PY
  )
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
CADDY_POLICY="${UNITS_SNAPSHOT}/proxy-policy.json"
(cd "${STAGING}/backend" && SELFHOST_NAS_CONFIG="${CFG_DIR}/config.yaml" ../.venv/bin/python - <<'PY'
import json
from app.config import load_config
from app.services.stack_generator import legacy_caddyfiles, render_caddyfile

config = load_config()
print(json.dumps({
    "legacy": legacy_caddyfiles(config),
    "candidate": render_caddyfile(config),
    "health_mode": "https" if config.modules.caddy_https else "any",
}))
PY
) > "$CADDY_POLICY"
PROXY_HEALTH_MODE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["health_mode"])' "$CADDY_POLICY")
python3 "${REPO_DIR}/scripts/proxy_migration.py" snapshot "$PROXY_SNAPSHOT" --policy "$CADDY_POLICY"
NEW_UNITS=$(mktemp -d /opt/selfhost-nas-new-units.XXXXXX)
for unit in selfhost-nas.service selfhost-nas-core.service selfhost-nas-proxy.service nas-mirror.service nas-mirror.timer; do
  cp "${STAGING}/deploy/systemd/${unit}" "${NEW_UNITS}/${unit}"
done
# The dashboard writes the owner's chosen schedule to the installed timer.
if [ -f "${UNITS_SNAPSHOT}/nas-mirror.timer" ]; then
  cp "${UNITS_SNAPSHOT}/nas-mirror.timer" "${NEW_UNITS}/nas-mirror.timer"
fi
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
TIMER_STOP_REQUESTED=1
systemctl stop nas-mirror.timer 2>/dev/null || true
if systemctl is-active --quiet nas-mirror.service; then
  [ "$TIMER_WAS_ACTIVE" != "active" ] || systemctl start nas-mirror.timer
  fail "A backup is running. Wait for completion and retry the upgrade."
fi
PREVIOUS="${APP_DIR}.previous.$(date +%Y%m%d%H%M%S).$$"
[ ! -d "$APP_DIR" ] || HAD_PREVIOUS=1
activation prepare --staging "$STAGING" --previous "$PREVIOUS" --new-units "$NEW_UNITS" --old-units "$UNITS_SNAPSHOT" --proxy-state "$PROXY_SNAPSHOT" --operation-id "$INSTALL_OPERATION_ID" --proxy-helper "${REPO_DIR}/scripts/proxy_migration.py"
SWAPPED=1
systemctl stop selfhost-nas.service 2>/dev/null || true
systemctl stop selfhost-nas-core.service 2>/dev/null || true
activation activate
STAGING=""

step "[7/7] Installing systemd units & starting the Caddy proxy..."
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

check_runtime_health "$PROXY_HEALTH_MODE"
[ "$TIMER_WAS_ACTIVE" != "active" ] || systemctl start nas-mirror.timer
# Close the health-checked activation and journal together before handling
# another terminal signal. Neither step runs network or build work.
trap '' INT TERM HUP
activation commit
SWAPPED=0
operation_journal external-finish --id "$INSTALL_OPERATION_ID"
INSTALL_OPERATION_ID=""
[ "$HAD_PREVIOUS" -eq 0 ] || echo "Previous release retained for rollback: $PREVIOUS"

# Keep only this run's rollback copy and unit snapshots. Older copies are no
# longer referenced by the committed activation journal and would otherwise
# fill /opt until the 2 GiB staging check blocks future upgrades.
prune_old_releases() {
  local path
  for path in /opt/selfhost-nas.previous.* /opt/selfhost-nas-units.* /opt/selfhost-nas-new-units.*; do
    [ -d "$path" ] && [ ! -L "$path" ] || continue
    case "$path" in "$PREVIOUS"|"$UNITS_SNAPSHOT"|"$NEW_UNITS") continue ;; esac
    if mountpoint -q "$path"; then continue; fi
    rm -rf --one-file-system -- "$path"
  done
}
prune_old_releases || echo "Some old release copies in /opt could not be removed; they are safe to delete manually." >&2
# After a committed, health-checked install the stopped legacy Docker proxy is
# only clutter (it shows as an exited container). Never fatal.
python3 "${REPO_DIR}/scripts/proxy_migration.py" retire 2>/dev/null || echo "The old Docker proxy container was left in place; it is safe to remove it manually." >&2

# Offer every address a browser on the LAN might use. hostname -I has no
# defined order and includes Docker bridges and VPN tunnels.
LAN_IPS=$(ip -4 -o addr show scope global 2>/dev/null |
  awk '$2 !~ /^(docker|br-|veth|virbr|lxc|tun|tap|wg|zt|tailscale)/ {split($4, a, "/"); print a[1]}' | head -n 3 || true)
[ -n "$LAN_IPS" ] || LAN_IPS=$(hostname -I 2>/dev/null | awk '{print $1}' || true)
HUB_URLS=()
for ip in $LAN_IPS; do HUB_URLS+=("http://${ip}/"); done
[ "${#HUB_URLS[@]}" -gt 0 ] || HUB_URLS=("http://$(hostname -s).local/")
if [ "$PROXY_HEALTH_MODE" = "https" ]; then
  HUB_URLS=("https://$(hostname -s).local/")
fi
echo
if [ -n "$SETUP_TOKEN" ]; then
  echo "Done! Open ${HUB_URLS[0]} in a browser on the same network to run the Setup Wizard."
else
  echo "Done! The dashboard is at ${HUB_URLS[0]} (your settings and data were kept)."
fi
[ "${#HUB_URLS[@]}" -le 1 ] || echo "If that address does not open, try: ${HUB_URLS[*]:1}"
if [ -n "$SETUP_TOKEN" ]; then
  echo
  echo "First-owner setup link (keep private):"
  for url in "${HUB_URLS[@]}"; do echo "  ${url}#setup=${SETUP_TOKEN}"; done
  echo "Installation code, if you type it by hand: $(echo "$SETUP_TOKEN" | sed -E 's/(.{8})/\1-/g; s/-$//')"
  echo "Only this code can create the first owner. Keep it private until setup is complete."
  echo "Show it again later with: sudo cat ${CFG_DIR}/setup-token"
fi
