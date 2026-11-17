# Self-Host NAS Hub

A modular, lightweight control plane for turning an Ubuntu or Debian machine into a structured home NAS — combining guided disk assignment, optional application stacks (**Immich**, **FileBrowser Quantum**, **Samba**), real-time SMART/LVM monitoring, and automated cross-disk backup mirroring behind a single Caddy reverse proxy.

## Features

- **Unified Entry Point (Port `80` via Caddy):** Hub UI at `/`, FileBrowser & WebDAV at `/files/`, API at `/api/`, with zero port juggling.
- **First-Run Security & Guided Wizard:** Creates a `bcrypt`-secured admin account (`HttpOnly` HMAC-signed cookie sessions), discovers mounted filesystems and physical block devices (`lsblk`, LVM, `smartctl`), and warns if a backup path shares a physical HDD with your live data pool.
- **Modular Core + Optional Stacks (`config.yaml`):** Run only **Immich**, only **Files + Samba**, or the full stack with automated cross-disk PostgreSQL dumps, `rsync` mirrors, 30-day deleted-file retention, and optional custom watch directories.
- **Bilingual Minimal UI:** Built with React + TypeScript + Vite (`EN` LTR and `FA` RTL switcher, automatic Light/Dark/System color scheme, and `Ctrl+K` quick jump palette).
- **Clean Modular Codebase:** Single-purpose FastAPI routers/services and focused React pages with zero monolithic files.

## Architecture

```text
Browser / Mobile ──▶ Port 80 (Caddy)
                       ├── /         ──▶ React + TypeScript SPA (static dist/)
                       ├── /api/*    ──▶ FastAPI Control Plane (127.0.0.1:8090, systemd)
                       └── /files/*  ──▶ FileBrowser Quantum (127.0.0.1:8082, baseURL /files)

Immich Mobile App ─▶ Port 2283       Immich Stack (stats & health surfaced in Hub)
Windows / macOS   ─▶ Port 445        Samba LAN Shares
```

## Quick Start (Ubuntu / Debian)

```bash
git clone https://github.com/armindev3027/Self-host-NAS-server.git
cd Self-host-NAS-server

# Build frontend static bundle (Node.js >= 20)
cd frontend && npm ci && npm run build && cd ..

# Install backend runtime, systemd services, and Caddy reverse proxy
sudo ./scripts/install.sh
```

Then open `http://<server-ip>/` in your browser to create the administrator account and complete the 3-step Setup Wizard.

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
- Destructive disk formatting is intentionally excluded from the web wizard; prepare/format drives safely via OS tooling before assigning mount paths in the Hub.

## License

MIT
