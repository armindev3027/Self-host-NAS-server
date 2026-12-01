# Interrupted application activation

Application activation now has a durable journal outside `/opt/selfhost-nas`. A power cut between moving the previous release and placing the candidate must not leave the recovery program inside the missing directory.

This mechanism restores application directories, selected systemd units/drop-ins and the owned proxy configuration. It never restores, deletes or relocates NAS data, `config.yaml` or `.env`. OS package, firewall and host-setting changes remain outside the rollback boundary. Storage-role configuration publication has a separate [recovery journal](STORAGE_RECOVERY.md); other multi-file workflows remain unfinished.

## Activation and boot behavior

1. Finish the build/import checks and synchronize candidate files/directories. Reject special files rather than blocking on a FIFO.
2. Record exact random release IDs, the installer operation ID, previous/candidate directory paths, old/new service contents and an independent proxy rollback plan. The private journal is atomically replaced with a checksum envelope. No fallback selects a directory by modification time.
3. Move the old application to its recorded previous path and synchronize the parent directory. Then place the candidate and publish validated service files. Journal phases are durable; recovery also checks actual directory IDs because a cut can occur between a rename and its phase update.
4. Commit only after the installer verifies backend/proxy health. A committed release is not automatically downgraded. If the journal's final completion write is interrupted, the operation still requires review.
5. At boot, an independent OS-Python service reverses an uncommitted activation before management/data startup. It retains the candidate for diagnosis and checks identities/content before overwriting anything. If it finds an unexpected release, an independent service/proxy edit or a damaged journal, it refuses to guess.

`selfhost-nas-install-recovery.service` and its helper under `/usr/local/lib/selfhost-nas/` remain outside release-directory swaps. Persistent dependency drop-ins keep Docker, Samba and the mirror stopped if recovery fails or installer review is pending. The management services are ordered after recovery but can start when data services are blocked. This was tested on existing native-proxy Ubuntu and Debian installations.

An installer holding the installation lock owns activation; the boot helper does not perform a competing recovery. The installer and helper also share the NAS operation lock. There is no time-based lock expiry.

## Explicit recovery review

Normally, an existing native management proxy becomes available after the old application is restored. Inspect storage/services and the interrupted operation, then acknowledge it as the owner. Acknowledgement never marks the interrupted upgrade successful or repeats it.

If an installer was interrupted before activation, or initial setup never provided a management page, run from the **separate source checkout used for the update**:

```sh
sudo bash ./scripts/install.sh --recover
```

The stable helper also supports:

```sh
sudo python3 /usr/local/lib/selfhost-nas/install_recovery.py status
sudo python3 /usr/local/lib/selfhost-nas/install_recovery.py review
```

`status` returns only the transaction ID, operation ID and phase. It does not expose private snapshots. `review` requires OS root, verifies the recovered application identity/health when an application exists, and records review of interrupted **installer** records. It leaves their status interrupted and does not acknowledge file-copy/deployment jobs or automatically start data services. The installer can then be rerun from the source checkout. Running installation/upgrades from the live `/opt/selfhost-nas` directory is refused.

For an initial installation with no previous application, rollback preserves the synchronized candidate, removes only newly published managed service files and leaves configuration/data intact. The operator explicitly reviews/retries installation; recovery does not pretend that a previous release existed.

Legacy Docker-only proxy transitions are a separate boundary. A boot cannot safely start the entire Docker daemon just to inspect/restore the old proxy while installer review is pending. The original container, restart policy and volumes are retained; when such a proxy policy was changed, automatic root review refuses and requests manual proxy recovery. The observed automatic dashboard recovery result applies to native-to-native upgrades, not every historical deployment.

## Observed fault tests

Unit checks cover cuts before/after each application rename, cuts during rollback, committed releases, unknown release IDs, independent unit/proxy edits, checksum corruption, first-install file rollback and review isolation from copy jobs.

The disposable-VM drill injects a pause into **only the guest's uploaded test source**, immediately after moving the old release. It verifies that `/opt/selfhost-nas` is absent, abruptly powers off that owned VM, boots it, and requires the exact previous release ID, identical private configuration/environment/original-sample hashes, a healthy management API/proxy, stopped data writers and an interrupted operation awaiting review. Reviewing it must leave the outcome interrupted. It then restores clean uploaded source. After a completed fault drill, bootstrap the clean independent helper from that source and reload systemd; the injected helper must not be left installed:

```sh
sudo python3 /home/ubuntu/nas-source/scripts/install_recovery.py bootstrap
sudo systemctl daemon-reload
```

The injected source is confined to the disposable VM.

```powershell
python scripts/lab_install_powercut.py
python scripts/lab_install_powercut.py --variant debian12
```

These commands require the owned disposable VM fixtures prepared by [the lab procedure](UBUNTU_LAB.md), including a completed normal upgrade with release IDs. They never connect to the production NAS. An existing interrupted test can be inspected with `--verify-only`; strict original-configuration hashes can intentionally reject a late retry after another login changed account metadata.

This proves the specified virtual power-cut scenario, not physical controller/cache behavior, loss of the OS disk, every package-installation interruption or every legacy proxy migration. Keep independent verified backups before any production rollout.
