# Self-Host NAS Hub

A modular, lightweight control plane for turning an Ubuntu or Debian machine into a structured home NAS — combining guided disk assignment, optional application stacks (**Immich**, **FileBrowser Quantum**, **Samba**), real-time SMART/LVM monitoring, and automated cross-disk backup mirroring behind a single Caddy reverse proxy.

## Features

- **Storage Proposals & Protected Areas:** Preview dedicated application folders and estimated usable space before setup. Owners can select existing personal files/folders to exclude from Hub writes and sharing; filesystem identity checks block ambiguous changes. Existing files are not automatically relocated and the OS space allowance is not a quota. See [reliability limits and release checks](docs/RELIABILITY.md).
- **Verified Personal-File Copy:** Preview size and destination space, copy offline personal files into a fresh private folder, compare SHA-256 contents, and download a verification report. Originals are retained; interrupted copies remain for review. This does not resize partitions or switch application storage.
- **External Backup & Staged Recovery:** Owners can select a mounted independent native-Linux disk, preview total space, save verified offline file data, private configuration and a logical PostgreSQL dump, then recover into a new folder. Sources remain untouched. Bundles default to Restic encryption (with legacy plaintext support); writers must be stopped, PostgreSQL kept running, and live database activation remains a separate recovery step.
- **Storage Headroom Protection:** Hub file copies and streaming database dumps check free space while writing; mirroring estimates transfer requirements. A periodic guard stops Hub-managed writers at critical headroom and never automatically resumes them. This is a safety mechanism, not a filesystem quota or a guarantee against unrelated writers.

- **Unified Entry Point (Port `80` via Caddy & `<hostname>.local` via Avahi mDNS):** Hub UI at `/`, FileBrowser & WebDAV at `/files/`, API at `/api/`, with zero port juggling.
- **Resource-Aware Hardware Profiler & Guided Setup Wizard:** Automatically detects CPU, RAM tier (`minimal` / `balanced` / `full`), Swap, port conflicts, single-disk fallback (`/srv/selfhost-nas`), raw unformatted drives (guided safe `ext4` initialization), LVM pools, and cross-disk backup isolation.
- **Automatic Stack Orchestration & Existing Stack Adoption:** Deploys **Immich**, **FileBrowser Quantum**, **Samba**, and automated cross-disk backups. The wizard recommends optional local machine learning based on host RAM. Immich keeps its upstream default memory limit unless the owner sets one.
- **Proactive Alerts & In-UI Archive Recovery:** Health alert banner across storage/SMART/backups/containers, optional Telegram Bot or Webhook alerts, interactive 30-day deleted-file browser/restore UI, and downloadable Postgres DB & config snapshots.
- **Bilingual Accessible UI (`EN` / `FA`):** React + TypeScript + Vite with URL hash routing, `Ctrl+K` quick jump, safe `<dialog>` confirmations, and automatic Light/Dark/System theme.
- **Coordinated Operations & Persistent History:** Host-wide exclusion across storage changes, backups, deployments, and installation; durable results, interrupted-job detection, and explicit owner review for interrupted storage or deployment work.

## Architecture

```text
Browser / Mobile ──▶ Port 80 (Caddy)
                       ├── /         ──▶ React + TypeScript SPA (static dist/)
                       ├── /api/*    ──▶ FastAPI Control Plane (127.0.0.1:8090, systemd)
                       └── /files/*  ──▶ FileBrowser Quantum (127.0.0.1:8082, baseURL /files)

Immich Mobile App ─▶ Port 2283       Immich Stack (stats & health surfaced in Hub)
Windows / macOS   ─▶ Port 445        Samba LAN Shares
```

## Quick Start (Ubuntu 24.04+ / Debian 12+)

One command installs the base packages and Docker Engine, builds the web UI, and starts the Hub. A compatible local Node 20.19+/22.12+ is used when available. Otherwise the installer uses a pinned Node image, with a checksum-verified Node.js download as a fallback. The installer also attempts to provision the optional Samba, Avahi and Compose packages from the host's repositories.

On a minimal image, install Git and Python first if `git --version` or `python3 --version` is unavailable.

```bash
sudo apt-get update
sudo apt-get install -y git python3
```

```bash
git clone https://github.com/armindev3027/Self-host-NAS-server.git
cd Self-host-NAS-server
sudo ./scripts/install.sh --check
sudo ./scripts/install.sh
```

The read-only check reports missing dependencies and detects unrelated services on the default web and internal control ports (80 and 8090). Resolve blocked base checks before running the installer. VM-verified support in v1.0 covers **Ubuntu 24.04 LTS and Debian 12 (x86-64)** on a booted systemd host; bare-metal physical hardware matrices, other distributions, ARM64 boards, and arbitrary non-standard host services are not yet verified. Python 3.11+ is required, and an ordinary application container is not an installation target.

`sudo ./scripts/install.sh --diagnose` returns the same read-only host checks as **About & updates → Installation and upgrade readiness** in the owner dashboard. `ready` means the base checks passed, `can_install` allows missing base packages that the installer can provision, and `upgrade_ready` also checks installed settings, configured storage and signed APT repository metadata. The APT probe uses a temporary index and does not change installed packages or the host's package lists. Release compatibility and download availability are checked separately when preparing an update. The report lists the configured Caddy and direct access paths and leaves network policy to the administrator.

Samba, Restic, discovery and disk tools are optional profiles. Docker Engine is needed to prepare the release. If the host check reports that Compose is unavailable, you can finish basic setup and [add Immich and FileBrowser later](#add-immich-and-filebrowser-after-basic-setup).

The installer uses the tested Linux dependency versions in `backend/requirements.lock`. Run release validation after updating the lock.

The installer installs system packages, puts the application in `/opt/selfhost-nas` and settings in `/etc/selfhost-nas`, and registers systemd services. It also writes `/etc/systemd/logind.conf.d/selfhost-nas-nosleep.conf` so logind ignores lid closure and idle actions.

Open the private first-owner setup link shown at the end of installation. If the printed address is unreachable from your browser, open the NAS dashboard at its reachable address and enter the code after `#setup=` in the setup form. Keep this code private. New admin passwords require at least 12 characters and at most 72 UTF-8 bytes; existing credentials continue to work.

Review the suggested disk and apps, then confirm setup. Closing the confirmation leaves the proposed setup unapplied. After confirmation, the server saves the configuration and reports application deployment on **Services**. If the browser misses the result, use **Check setup status** before sending the request again.

After pressing Ctrl+C, wait for the installer to return to the shell before retrying. If it reports that recovery needs review, or if the server loses power or the installer is forcibly killed during activation, run the recovery command below from the same source checkout. The installer retains staged files and operation history for inspection.

Upgrades build a staged release before stopping the Hub, preserve `/etc/selfhost-nas/config.yaml` and `.env`, and retain the previous application directory. Failed startup checks attempt to restore the previous application and systemd units. OS package changes are not rolled back. Do not upgrade while a mirror backup is running. See [reliability and release checks](docs/RELIABILITY.md) before using an upgrade with irreplaceable data.

The public HTTP gateway runs as a dedicated unprivileged account and sends validated API requests to a local Unix control worker. Native first-owner setup requires the private installation code printed by the installer. The administrative worker still has broad root privileges; see [the actual privilege boundary](docs/PRIVILEGE_BOUNDARY.md).

External backup defaults to standard Restic encryption, confirms that the recovery passphrase has been saved, and in v1.0 provides **Staged Recovery** (restoring and verifying files, configs, and DB snapshots into a fresh folder; automated one-click live host/passdb activation is planned for a future release). Same-disk partitions do not qualify as independent backup storage. The scheduled mirror stops verified managed writers, verifies file contents and tracks complete generations; a failed or interrupted run is never presented as a completed generation. See [encrypted recovery](docs/ENCRYPTED_BACKUP.md), [scheduled backups](docs/SCHEDULED_BACKUP.md) and [independent FileBrowser accounts](docs/FILEBROWSER_PROFILE.md).

The management proxy runs as a separate non-root systemd service so the dashboard remains reachable when data-disk guards stop Docker. The installer takes Caddy from a pinned image or verifies the official release archive checksum. The proxy has no Docker runtime dependency. New Immich deployments use a fixed v3.4.2 profile with the current `/data` media layout. Older or unverified Immich installations are kept intact and require a separate verified version migration before deployment/update. See [observed tests and remaining gates](docs/VALIDATION.md).

Upgrades use durable release IDs and an independent boot recovery service for interrupted directory swaps. Run the installer from a separate source checkout. `sudo bash ./scripts/install.sh --recover` provides explicit OS-root installer recovery/review; it does not resume data services or mark interrupted work successful. See [activation recovery and its boundaries](docs/INSTALL_RECOVERY.md).

The owner dashboard has a **About & updates → NAS Hub upgrade** card for signed GitHub releases. It shows the installed version, compatible version and any preflight blockers before asking for confirmation. The host verifies the signature and archive checksum before it runs the installer. The card resumes checking status after a dashboard restart and shows whether rollback was confirmed. The first upgrade to this capability uses the command-line installer. An OS administrator must configure the trusted release public key before dashboard upgrades are available. See [dashboard upgrade setup and release packaging](docs/DASHBOARD_UPGRADE.md).

After upgrading an older installation, use **Storage → Confirm existing disks** if disk identities are missing. Match the UUIDs to your original disks before confirming. This records the identities without formatting, moving data, or starting services.

For external Immich backup, complete coverage requires the verified PostgreSQL dump. An owner can explicitly choose **Files only** to retain media without the database. The backup and recovery screens show which coverage was verified.

### Add Immich and FileBrowser after basic setup

1. Install the Compose v2 plugin for your existing Docker Engine. On Ubuntu 24.04 with Ubuntu's `docker.io` package, run `sudo apt-get update` and `sudo apt-get install docker-compose-v2`. If your engine came from Docker's official APT repository, use `sudo apt-get install docker-compose-plugin`. If you install the plugin manually, use Docker's system-wide location so the Hub can see it. [Docker Compose plugin installation](https://docs.docker.com/compose/install/linux/)
2. On the NAS, run `sudo docker compose version --short` to verify that Compose is available to the system. In the Hub, open **About & updates → Installation and upgrade readiness → Check host** and confirm that **Docker Compose** shows **Ready**.
3. Go to **Settings → Modules & Thresholds**, select Immich or FileBrowser, and choose **Save Changes**. If the options are still unavailable after installing Compose, click **Check Docker again**. On a host below roughly 8 GiB RAM, leave **Run Immich local AI / face search** off under the additional module options. Follow the deployment in **Services**. The first download of the container images can take several minutes. FileBrowser is available at `/files/` and Immich uses port `2283` by default.
4. If an image download fails, read the reported error in **Services**. After fixing the connection to the registry, open **More Options** on that page and click **Deploy / Sync Managed Stacks**. You can retry the deployment without reinstalling the Hub.

## Project Layout

```text
├── config.example.yaml          # Declarative configuration schema
├── deploy/
│   ├── docker-compose.yml       # Legacy Caddy container / rollback reference
│   ├── Caddyfile.template       # Single-port HTTP routing template
│   ├── stacks/                  # Optional Immich & FileBrowser compose templates
│   └── systemd/                 # Host agent, independent proxy & backup timer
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

The disposable Linux fault-test image and PostgreSQL recovery drill are documented in [validation and remaining release gates](docs/VALIDATION.md). The PostgreSQL drill uses synthetic data and does not validate a real Immich application recovery.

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

- **Network Scope (LAN-First & Optional VPN):** Self-Host NAS Hub is built for trusted home and local area networks (LAN-first) and must not be exposed directly to the public internet. If you want remote access outside your home, layer your own VPN (such as WireGuard, Tailscale, Headscale, or a router VPN) in front of the host rather than port-forwarding Hub or application ports publicly.
- The generated Caddy policy limits the dashboard and proxied FileBrowser to trusted source networks. Owners can set the CIDRs in **Settings → Modules**. Existing custom proxy policies remain administrator-managed. The installer adds no firewall exceptions. Keep direct Samba and Docker-published Immich ports behind LAN/VPN restrictions, and review any old host firewall exceptions when upgrading. Docker-published ports require filtering at the Docker or network boundary.
- Local HTTPS redirects to `https://<hostname>.local/`. Verify that the name resolves before enabling it. After activation, retrieve the public CA certificate from `/var/lib/selfhost-nas-proxy/data/caddy/pki/authorities/local/root.crt` through a trusted host connection and install it on each client before signing in over HTTPS.
- Keep runtime secrets and host-specific configuration in `/etc/selfhost-nas/.env` and `/etc/selfhost-nas/config.yaml` (never commit them to git).
- The control plane binds exclusively to `127.0.0.1:8090` behind Caddy and protects mutating endpoints with CSRF header enforcement + signed session cookies.
- Raw disk initialization (`PrepareRawDiskModal`) is strictly locked to unpartitioned, non-OS, unmounted disks and requires manual device-name confirmation + explicit wipe consent; partitioned drives with data can be safely mounted without formatting.
- Missing expected containers, failed verification commands, missing backup sources, and overlapping storage paths must not be reported as healthy or successful.
- A matching file count and size is a preliminary comparison. Fast verification compares metadata; deep verification compares file content checksums. Neither replaces a database restore drill or an independent backup.
- Pool migration refuses containers referencing either pool, including stopped containers, and requires Samba to be inactive. Retargeting existing application stacks remains an offline administration task.

## License

MIT
