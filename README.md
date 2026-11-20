# Self-Host NAS Hub

A modular, lightweight control plane for turning an Ubuntu or Debian machine into a structured home NAS — combining guided disk assignment, optional application stacks (**Immich**, **FileBrowser Quantum**, **Samba**), real-time SMART/LVM monitoring, and automated cross-disk backup mirroring behind a single Caddy reverse proxy.

## Features

- **Unified Entry Point (Port `80` via Caddy & `<hostname>.local` via Avahi mDNS):** Hub UI at `/`, FileBrowser & WebDAV at `/files/`, API at `/api/`, with zero port juggling.
- **Resource-Aware Hardware Profiler & Guided Setup Wizard:** Automatically detects CPU, RAM tier (`minimal` / `balanced` / `full`), Swap, port conflicts, single-disk fallback (`/srv/selfhost-nas`), raw unformatted drives (guided safe `ext4` initialization), LVM pools, and cross-disk backup isolation.
- **Automatic Stack Orchestration & Existing Stack Adoption:** Deploys and tunes **Immich** (with optional ML toggle & memory limits for 2–4 GB hosts), **FileBrowser Quantum** (auto-hiding `lost+found`, synced web/WebDAV accounts), **Samba**, and automated cross-disk backups — while safely adopting pre-existing containers non-destructively.
- **Proactive Alerts & In-UI Archive Recovery:** Health alert banner across storage/SMART/backups/containers, optional Telegram Bot or Webhook alerts, interactive 30-day deleted-file browser/restore UI, and downloadable Postgres DB & config snapshots.
- **Bilingual Accessible UI (`EN` / `FA`):** React + TypeScript + Vite with URL hash routing, `Ctrl+K` quick jump, safe `<dialog>` confirmations, and automatic Light/Dark/System theme.

## Architecture

```text
Browser / Mobile ──▶ Port 80 (Caddy)
                       ├── /         ──▶ React + TypeScript SPA (static dist/)
                       ├── /api/*    ──▶ FastAPI Control Plane (127.0.0.1:8090, systemd)
                       └── /files/*  ──▶ FileBrowser Quantum (127.0.0.1:8082, baseURL /files)

Immich Mobile App ─▶ Port 2283       Immich Stack (stats & health surfaced in Hub)
Windows / macOS   ─▶ Port 445        Samba LAN Shares
```

## Quick Start (Ubuntu 22.04+ / Debian 12+)

One command installs system packages, Docker Engine/Compose (if absent), builds the Web UI (automatically via local Node >= 20 or a temporary `node:20-alpine` build container), configures Avahi/Samba, and starts the Hub:

```bash
git clone https://github.com/armindev3027/Self-host-NAS-server.git
cd Self-host-NAS-server
sudo ./scripts/install.sh
```

Then open `http://<server-ip>/` (or `http://<hostname>.local/`) in your browser to create your admin account and complete the 3-step Setup Wizard. Re-running `sudo ./scripts/install.sh` safely upgrades application files while preserving `/etc/selfhost-nas/config.yaml` and `.env`.

## Project Layout

```text
├── config.example.yaml          # Declarative configuration schema
├── deploy/
│   ├── docker-compose.yml       # Caddy reverse proxy container
│   ├── Caddyfile.template       # Single-port HTTP routing template
│   ├── stacks/                  # Optional Immich & FileBrowser compose templates
│   └── systemd/                 # Host FastAPI agent & backup mirror timer/service
├── scripts/
│   ├── install.sh               # Ubuntu/Debian installer
│   └── backup_mirror.py         # Config-driven rsync + pg_dumpall mirror engine
├── backend/
│   ├── app/
│   │   ├── routers/             # auth, wizard, system, storage, services, backups, shares, settings
│   │   └── services/            # disk/SMART/LVM, Docker/systemd, backup, Caddy, Samba, Immich
│   └── tests/                   # Offline pytest unit & API tests
└── frontend/
    └── src/
        ├── pages/               # Login, SetupWizard, Overview, Storage, Services, Backups, Shares, Settings
        ├── components/          # Accessible Shell, native <dialog>, CommandPalette, StatCard
        ├── i18n/                # EN / FA locales with automatic RTL direction
        └── styles/              # Cascading CSS layers & light-dark() design tokens
```

## Development & Testing

```bash
# Backend unit tests
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pytest -v

# Frontend typecheck & production build
cd ../frontend
npm ci
npm run typecheck
npm run build
```

## Security Notes

- Keep runtime secrets and host-specific configuration in `/etc/selfhost-nas/.env` and `/etc/selfhost-nas/config.yaml` (never commit them to git).
- The control plane binds exclusively to `127.0.0.1:8090` behind Caddy and protects mutating endpoints with CSRF header enforcement + signed session cookies.
- Raw disk initialization (`PrepareRawDiskModal`) is strictly locked to unpartitioned, non-OS, unmounted disks and requires manual device-name confirmation + explicit wipe consent; partitioned drives with data can be safely mounted without formatting.

## License

MIT
