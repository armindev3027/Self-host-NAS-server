# Disposable Ubuntu lab

This lab was run on Windows with VirtualBox 7.0.18 and Docker Desktop. It uses the official Ubuntu 24.04 cloud OVA and verifies its SHA-256 against the official HTTPS checksum list. The observed guest was Ubuntu 24.04.5, x86-64, with 6 GiB RAM and a sparse 48 GiB OS disk. It started with 4 vCPUs; virtual SMP boots and a later run showed guest kernel RCU stalls in this VirtualBox/Hyper-V environment. The final repeated checks used one vCPU. This is a test-environment limitation, not proof that every Linux host behaves the same way.

The harness creates a uniquely named VM, records its VBox UUID and a random ownership marker, and validates both before VM mutations. Guest disk tests additionally require the matching DMI UUID and VirtualBox identity. Only two synthetic 12 GiB disks with exact lab serials can be prepared. There are no shared host folders, physical-disk passthrough, bridged adapters or production credentials. SSH and HTTP forwarding bind only to host loopback. Existing user VMs are not used.

## Reproduction

Run from a Python 3.11+ environment on the Windows host with VirtualBox and Docker available. At least 25 GiB of host free space is required before initial preparation. Installation pulls OS packages, Python/Node dependencies and container images, so network access is required.

```powershell
python scripts/vm_lab.py prepare
python scripts/vm_lab.py start
python scripts/vm_lab.py upload
python scripts/vm_lab.py ssh 'sudo bash /home/ubuntu/nas-source/scripts/install.sh'
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py baseline'
python scripts/vm_lab.py reboot
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py after-reboot'
python scripts/vm_lab.py add-disks
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py external'
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py migration'
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py capacity'
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py lost-disk'
python scripts/lab_powercut.py
python scripts/vm_lab.py ssh 'sudo python3 /home/ubuntu/nas-source/scripts/lab_guest_checks.py upgrade-failure'
python scripts/lab_missing_disk.py
python scripts/export_lab_evidence.py ubuntu
python scripts/vm_lab.py shutdown
```

`add-disks` takes a clean installed baseline snapshot before first attachment. `restore-baseline` rolls back only this VM's OS snapshot and reattaches the same synthetic disks; data disks are not cleared or reformatted. Reinstall the current uploaded source after restoring a snapshot to test upgrading the saved older release.

The capacity phase allocates unwritten extents only on the identified synthetic live disk, removes its own fixture in `finally`, and checks that writer resumption is manual. The power-cut phase creates an 8 GiB sparse synthetic source, syncs it, pauses and abruptly powers off only the owned VM while the API reports `copying_files`. It checks the complete original SHA-256 after boot and explicitly records review of this synthetic interrupted job; review must leave its status interrupted. `--verify-only` resumes verification of the saved power-cut proof without injecting another cut. Virtual power loss does not reproduce every controller/cache/physical-disk failure.

The failed-activation phase modifies only the guest's uploaded source so `/api/health` returns 503, runs the actual installer, restores the uploaded source, and requires the previous healthy application and unchanged configuration/credentials/original-file hashes. Diagnostic logs are private inside the VM. OS package installations, firewall and host settings are outside the installer rollback boundary.

## Findings and fixes

1. Immediately after formatting, cached udev metadata could still report no filesystem. Mounting now probes the actual superblock and refreshes udev; a failed mount explicitly says not to format again.
2. Systemd hardening gave the API a private mount namespace. A mount performed there was invisible to the host/Docker. Fixed mount/unmount commands now enter PID 1's mount namespace and verify the resulting filesystem UUID and mount target before success. This retains hardening but is not full privilege separation.
3. A verified live-pool copy did not update dependent Samba share paths. Relocation now plans share/watch changes before copying, preserves Samba access rules, validates the candidate with `testparm`, and rolls back that file if saving Hub configuration fails. Original files are retained. Storage-role Hub/Samba/mount-guard publication now has its own durable journal and passed a real Ubuntu VM power cut; other configuration workflows remain outside that transaction.
4. Missing-live-disk boot prevented fallback-root writes but initially blocked the Docker-hosted proxy. The installer now runs a pinned Caddy binary as an independent non-root systemd service, preserves the owned legacy container/state for rollback, and retains Docker/Samba guards. Missing-disk boot and real browser login/read navigation passed while data writers stayed stopped. The harness always attempts reattachment, verifies normal proxy startup and hashes the imported samples on the reconnected live disk.
5. Browser testing through a forwarded port found that `Host {host}` stripped the original port and caused legitimate Origin validation to fail. Generated/template proxy configurations now use `{hostport}`. Installer migration changes only that known directive, preserves custom rules and saves the original for rollback; cross-origin changes remain rejected.
6. A runtime test unmounted only the identified synthetic live disk. The watchdog stopped Samba, direct service/container starts now check UUIDs before execution, and reconnecting does not automatically resume writers. Watchdog intervals use monotonic time. An additional hard VM power-cut copy test verified boot-time writer blocking until owner review while management stayed available.

## Debian and browser checks

`scripts/debian_lab.py` keeps a separate ownership registry under `.nas-lab/debian12/`. It downloads the official Debian 12 **generic** amd64 archive, verifies SHA-512, extracts only its regular raw disk into the scoped cache and converts that to a new VDI. The genericcloud kernel lacked the VirtualBox SATA drivers and was not used for successful installation. The Debian VM has 2 GiB RAM, 2 vCPUs and a 48 GiB sparse OS disk. Fresh installation, one-disk setup/import, real reboot, failed-activation rollback, a later successful upgrade and browser login/navigation passed. This does not validate ARM or old physical CPUs.

Use `python scripts/debian_lab.py prepare`, `start`, `upload`, `ssh`, `reboot` and `shutdown` with the same guest installation/check commands above. `python scripts/export_lab_evidence.py debian12` exports its nonsecret evidence.

For the optional browser smoke test, use an installed Microsoft Edge and an isolated host-only tooling dependency:

```powershell
npm install --prefix .nas-lab/tooling --no-save --package-lock=false playwright@1.65.1
node scripts/lab_browser_check.cjs healthy
python scripts/lab_missing_disk.py --browser
node scripts/lab_browser_check.cjs debian-healthy
```

The browser uses a fresh headless profile and only the owned VM's synthetic account. It does not use personal browser sessions. Screenshots remain ignored under `.nas-lab/browser-proof/`; exported reports contain no passwords or cookies. These are login/read-navigation smoke tests, not complete accessibility, mobile or repair-workflow coverage.

For same-version real Immich recovery, run `python scripts/immich_recovery_drill.py --report docs/validation/immich-recovery.json` from an environment containing backend dependencies. It uses labeled disposable containers/volumes on two internal Docker networks, no host data mounts or published ports, and removes only resources with its matching ownership label. Generated photo/video originals, two accounts, favorites, shared album membership and a viewer's rejected edit are verified after restoring the Hub's logical dump and an offline media archive into a fresh instance. It does not restore or migrate the production phone library, external libraries or ML state.

Private VM files, SSH keys and synthetic credentials stay in ignored `.nas-lab/`; the installer excludes that directory. The guest report is `/var/lib/nas-lab-tests/report.json`. Export only the nonsecret report, never `test-account.json`, SSH keys or private Hub configuration. The checked-in [Ubuntu evidence](validation/ubuntu-vm.json) and [Debian evidence](validation/debian-vm.json) contain paths, operation IDs, public source hashes and explicit limitations. Installed/public workspace hashes are compared explicitly; do not imply that a manually patched test VM contains every later source change.

## Interrupted installer activation

After a normal release-ID upgrade, run python scripts/lab_install_powercut.py or add --variant debian12. The harness pauses the guest-only test installer after the old release has moved, confirms the live application directory is absent, cuts VM power and verifies boot recovery. Both fixtures passed with exact old-release identity, unchanged private configuration/original hashes, healthy management and blocked data services until owner review. Successful runs restore clean source and bootstrap the clean independent recovery helper. See [activation recovery](INSTALL_RECOVERY.md) for the rollback boundary and legacy-proxy limits.

python scripts/lab_native_node.py exercises the host-Node build branch using official Node tooling extracted into a private lab-only directory. It verifies actual public asset responses and the original sample after an upgrade; it does not install Node on the Windows host.

## Storage-role configuration power cut

After installing the storage-transaction revision, run python scripts/lab_storage_powercut.py. The guarded fixture performs a real verified API migration to a fresh child on the identified synthetic live disk and hard-cuts power after Samba publication while Hub settings/mount guards retain old bytes. It checks previous configuration/credential hashes, original and candidate data hashes, management access and blocked writers pending owner review. It restores the guest-only injected module after success. A later migration phase verifies normal publication and records the committed bundle. See [storage recovery](STORAGE_RECOVERY.md) for private-journal handling and scope limits.
