# Self-Host NAS Hub

**English** · [فارسی](README.fa.md) · [Quick start](#quick-start) · [Documentation](#documentation) · [Releases](https://github.com/armindev3027/Self-host-NAS-server/releases)

Turn a supported Ubuntu or Debian machine into a home NAS. Manage disks, file shares, photo storage, backups, and service health from one web dashboard. Enable Immich, FileBrowser Quantum, and Samba as needed.

![English desktop dashboard showing server status, system metrics, storage, and the latest backup](docs/images/dashboard-en.png)

*Desktop overview with sample data.*

## What you can do

- **Set up storage.** Review the hardware profile and storage plan, mount existing disks, or initialize an eligible blank disk. Monitor disks with SMART and inspect LVM volumes. Mark existing folders as protected to keep them out of Hub writes and sharing.
- **Share and browse files.** Use Samba for LAN shares and FileBrowser Quantum for browser and WebDAV access. Manage Samba and FileBrowser accounts separately.
- **Back up photos.** Enable Immich for mobile photo uploads and library browsing. The setup wizard recommends whether to enable local machine learning based on available RAM.
- **Back up and recover data.** Schedule a verified mirror on a separate disk, browse and restore files from the 30-day mirror archive, or create an encrypted external backup with Restic. Verified file copy can also copy selected personal files into a new private folder, compare SHA-256 checksums, and produce a downloadable report.
- **Monitor the NAS.** Check service status, storage and backup alerts, and operation history. The responsive dashboard includes English and Persian, light and dark themes, and `Ctrl+K` quick navigation. Telegram and webhook alerts are optional.

## Quick start

Installation is verified on **Ubuntu 24.04 LTS and Debian 12 (x86-64)** with systemd. The installer targets Ubuntu 24.04+ and Debian 12+ with Python 3.11+. See the [validation notes](docs/VALIDATION.md) for the tested environments and coverage.

On a minimal system, install Git and Python if needed.

~~~bash
sudo apt-get update
sudo apt-get install -y git python3
~~~

Clone the project and run the read-only preflight check. It reports missing dependencies and conflicts on the default web and internal ports (80 and 8090).

~~~bash
git clone https://github.com/armindev3027/Self-host-NAS-server.git
cd Self-host-NAS-server
sudo ./scripts/install.sh --check
~~~

The last line says `RESULT: Ready` or lists what to fix. `OPTIONAL` lines are not problems; the installer adds those packages itself. If the check reports something, see [Before you install](#before-you-install). When it is ready, install from the same directory.

~~~bash
sudo ./scripts/install.sh
~~~

The installer prepares the base packages and Docker Engine, builds the dashboard, and registers the systemd services. Application files live in `/opt/selfhost-nas` and host settings in `/etc/selfhost-nas`. The installer uses a compatible local Node.js when available, with a pinned build image and a checksum-verified download as fallbacks. It also configures logind to ignore lid closure and idle actions.

1. Open the private first-owner setup link printed by the installer, from a computer or phone on the same network. If the first address does not open, try the other addresses it printed, or open `http://<NAS-IP>/` and type the installation code (spaces and dashes are ignored). To show the code again, run `sudo cat /etc/selfhost-nas/setup-token` on the server. Keep this code private.
2. Create the owner account. New passwords require at least 12 characters and at most 72 UTF-8 bytes.
3. Review the disk and application plan before confirming, then follow deployment under **Services**. If the browser loses the setup response, use **Check setup status** before submitting again.

### Before you install

- **Docker from Snap.** If you selected Docker while installing Ubuntu Server, remove it first with `sudo snap remove docker`. The installer sets up Docker itself.
- **Debian 12.** If `sudo` is missing, run `su -`, then `apt-get install -y sudo && usermod -aG sudo YOUR_USER`, and log out and back in. Debian does not ship Docker Compose v2: to use Immich or FileBrowser, add [Docker's official APT repository](https://docs.docker.com/engine/install/debian/) before running the installer.
- **Port 80 in use.** The dashboard needs TCP 80. `--check` names the program that uses it. If you do not need that program, stop it (for example `sudo systemctl disable --now apache2`) and run the check again.

### Filtered networks and proxies

The installer downloads from the Ubuntu or Debian mirrors, PyPI, npm, nodejs.org, GitHub and container registries. Docker Hub answers `403 Forbidden` in some countries, including Iran. The installer does not depend on it: it falls back to verified downloads from nodejs.org and GitHub, and every application image (Immich, its database and cache, FileBrowser) comes from ghcr.io. If one of these sources is blocked or very slow on your network, use a proxy.

Replace `PROXY:PORT` with your HTTP proxy, then run the installer again. It is safe to rerun.

~~~bash
# APT packages
sudo tee /etc/apt/apt.conf.d/95proxy <<'EOF'
Acquire::http::Proxy "http://PROXY:PORT";
Acquire::https::Proxy "http://PROXY:PORT";
EOF

# Docker image downloads (Docker ignores shell proxy variables)
sudo apt-get install -y docker.io
sudo mkdir -p /etc/systemd/system/docker.service.d
sudo tee /etc/systemd/system/docker.service.d/http-proxy.conf <<'EOF'
[Service]
Environment="HTTP_PROXY=http://PROXY:PORT" "HTTPS_PROXY=http://PROXY:PORT" "NO_PROXY=127.0.0.1,localhost"
EOF
sudo systemctl daemon-reload && sudo systemctl restart docker

# Python and Node packages: -E keeps the proxy variables through sudo
export HTTP_PROXY=http://PROXY:PORT HTTPS_PROXY=http://PROXY:PORT NO_PROXY=127.0.0.1,localhost
sudo -E ./scripts/install.sh
~~~

A registry mirror in `/etc/docker/daemon.json` (`"registry-mirrors"`) only covers Docker Hub, so it does not help with ghcr.io.

### Enable Immich or FileBrowser later

Compose v2 is required to deploy these applications. On Ubuntu the installer installs it automatically, so you only need these steps if **Services** reports that Compose is missing, for example on Debian 12. You can finish basic setup first if Compose is unavailable.

1. Install the system-wide [Compose v2 plugin](https://docs.docker.com/compose/install/linux/) for your Docker Engine. Ubuntu's `docker.io` package uses `docker-compose-v2` on Ubuntu 24.04. Docker's official APT repository uses `docker-compose-plugin`.
2. Run `sudo docker compose version --short`. In **About & updates → Installation and upgrade readiness**, select **Check host** and verify that Docker Compose shows **Ready**.
3. Open **Settings → Modules & Thresholds**, enable the modules you want, and save. Use **Check Docker again** if the options are still unavailable. On hosts below roughly 8 GiB RAM, leave Immich's local AI off. Follow deployment in **Services**. Image downloads can take several minutes.
4. If an image download fails, address the reported error and retry from **Services → More Options → Deploy / Sync Managed Stacks**.

## Access and architecture

Use the NAS IP address or `http://<hostname>.local/` when Avahi discovery is available.

| Access | What it opens |
| --- | --- |
| `/` on port `80` | React and TypeScript dashboard served by Caddy |
| `/files/` | FileBrowser Quantum and WebDAV when enabled |
| `/api/` | FastAPI through Caddy, backed by an unprivileged gateway and a local worker |
| TCP `2283` by default | Immich for the web and mobile app when enabled |
| TCP `445` | Samba shares on the LAN when enabled |

The native Caddy proxy runs as its own systemd service. The internal FastAPI gateway listens on `127.0.0.1:8090`. Windows clients can open `\\nas-ip\share` and macOS clients can use `smb://nas-ip/share`.

## Backups and recovery

- **Scheduled mirror.** Choose a physically separate backup disk. On a one-disk NAS, use an independent external backup disk. The mirror verifies file contents before marking its generation complete. During the copy, the Hub temporarily stops eligible managed writers such as Samba and app containers. PostgreSQL stays online for its logical dump. The dashboard can track progress while writes through the paused services are unavailable. [Scheduled mirror behavior](docs/SCHEDULED_BACKUP.md)
- **Encrypted external backup.** Use an independent mounted Linux disk. Restic encryption is enabled by default. Keep the recovery passphrase somewhere you can access separately from the NAS. For complete Immich coverage, include the verified database dump. The **Files only** option covers media without the database. [Backup contents and requirements](docs/ENCRYPTED_BACKUP.md)
- **Staged recovery.** Restore and verify files, configuration, and database snapshots in a fresh directory. Applying recovered data to live applications is a separate step. [Staged recovery guide](docs/ENCRYPTED_BACKUP.md)
- **Storage headroom.** Hub copy and dump operations check free space. A periodic guard can stop managed writers at critical headroom. Restarting them requires resolving the storage issue and reviewing service state. [Storage guard and reliability limits](docs/RELIABILITY.md)

## Updates and troubleshooting

- **Check the host.** Run `sudo ./scripts/install.sh --diagnose` or use **About & updates → Installation and upgrade readiness**. The report covers dependencies, ports, and upgrade checks, including storage and APT metadata on installed hosts.
- **Upgrade.** When no backup is running, update the folder you installed from and run the installer again: `cd ~/Self-host-NAS-server && git pull && sudo ./scripts/install.sh`. Your settings and data are kept. Do not run it from `/opt/selfhost-nas`. It stages the build, preserves `/etc/selfhost-nas/config.yaml` and `.env`, and attempts to roll back the application if startup checks fail. System package changes are outside that rollback. Dashboard upgrades require an administrator-configured release verification key and a signed release. [Dashboard upgrade setup](docs/DASHBOARD_UPGRADE.md)
- **Recover an interrupted installation.** If the installer asks for recovery review, run `sudo bash ./scripts/install.sh --recover` from that source checkout. If an older installation is missing disk identities after upgrading, use **Storage → Confirm existing disks** and match the original UUIDs before confirming. [Installer recovery](docs/INSTALL_RECOVERY.md) · [Storage recovery](docs/STORAGE_RECOVERY.md)

## Network and data safety

- Use the Hub on a trusted LAN or through a VPN. Keep HTTP, SMB, and published container ports off the public internet. The generated Caddy policy restricts the dashboard and proxied FileBrowser to trusted networks. Docker-published ports bypass UFW, so the Hub also keeps an iptables chain (`SELFHOST-NAS-PORTS`, first in `DOCKER-USER`) that limits Immich's port to the same trusted networks. Check it with `sudo iptables -S SELFHOST-NAS-PORTS`. The dashboard session cookie is scoped to `/api`, so FileBrowser and other proxied apps never receive it.
- Keep host-specific configuration, secrets, and setup codes private. Local HTTPS requires the NAS hostname to resolve and the local Caddy CA to be trusted by clients. Retrieve the public CA certificate at `/var/lib/selfhost-nas-proxy/data/caddy/pki/authorities/local/root.crt` over a trusted connection.
- Confirm the disk identity before formatting. Raw disk initialization requires explicit wipe consent. The proxy and HTTP gateway are unprivileged, while the administrative worker has root access. [Privilege boundary](docs/PRIVILEGE_BOUNDARY.md)

## Mobile preview

<img src="docs/images/notifications-mobile-en.png" width="390" alt="English notifications center on mobile in dark mode, with blue unread counters and color-coded statuses">

*Mobile notification center with sample data.*

## Documentation

- [Reliability and release checks](docs/RELIABILITY.md) · [Validation and test coverage](docs/VALIDATION.md)
- [Scheduled mirrors](docs/SCHEDULED_BACKUP.md) · [Encrypted backup and staged recovery](docs/ENCRYPTED_BACKUP.md)
- [Installer recovery](docs/INSTALL_RECOVERY.md) · [Storage recovery](docs/STORAGE_RECOVERY.md) · [Signed dashboard upgrades](docs/DASHBOARD_UPGRADE.md)
- [FileBrowser setup and accounts](docs/FILEBROWSER_PROFILE.md) · [Samba share policy](docs/SAMBA_POLICY.md) · [Example configuration](config.example.yaml)

## Development

The [frontend](frontend/) uses React, TypeScript, and Vite. The [backend](backend/) uses FastAPI on Python 3.11+. The [deployment files](deploy/) contain Caddy, systemd, and optional application templates. The [scripts](scripts/) include the installer and mirror runner.

Run the backend tests on Linux from the repository root.

~~~bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pytest -q
~~~

Run the frontend tests and build from the repository root with Node.js 20.19+ on the 20.x line, or 22.12+.

~~~bash
cd frontend
npm ci
npm test
npm run typecheck
npm run build
~~~

See [validation](docs/VALIDATION.md) for the isolated Linux tests that exercise disk-space failures and recovery.

## License

[MIT](LICENSE)
