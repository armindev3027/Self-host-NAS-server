# Encrypted independent backups

After verified staged recovery, the separate [mapped data recovery workflow](HOST_DATA_RECOVERY.md)
can copy logical datasets into fresh selected folders. It does not activate a
running NAS, restore accounts or overwrite live settings/databases.

## LAN account recovery material

Encrypted backups now include a private portable snapshot of password-protected
standalone Samba accounts when the native Samba configuration exists. Samba
must be stopped, its role/backend must be the supported standalone `tdbsam`
profile, and each Samba UID must match its Linux account. Unsupported or unreadable
identity state prevents a confirmed encrypted backup rather than silently omitting
accounts. Account changes during the operation prevent publication of the completion
locator. The legacy plaintext export does not collect this new identity snapshot.

NT password hashes are authentication secrets. They are staged only in a private
OS/state directory, included inside the encrypted snapshot, and excluded from public
preview responses. Failed private staging may retain them; this feature does not
encrypt the OS/state disk. Unix login password hashes are not exported.

Verified staged recovery now writes a private `NAS-RECOVERY.json` receipt. On the
Linux recovery host, `sudo /opt/selfhost-nas/.venv/bin/python
/opt/selfhost-nas/scripts/samba_recovery.py /absolute/Recovered` produces a **read-only**
identity plan. Optional `--rename OLD=NEW` mappings select fresh names. Existing Linux
users or same-name groups block eligibility; original numeric IDs and source
supplementary/privileged groups are never automatically granted. This command does
not create users, start services or activate recovered data. Its exit codes are 0
for eligible, 2 for conflicts, and 1 for unavailable/unsupported recovery metadata.

The [owned cross-host proof](validation/samba-identity-recovery.json) recovered three
accounts from Ubuntu to Debian, using their original passwords with newly allocated
Linux UIDs in an isolated Samba instance on loopback port 1445. File hashes, own-file
access, refusal of another user's private files, existing-name conflicts and repeated
recovery conflicts passed. Existing target users and the main Samba configuration
and passdb were unchanged. Activation in that proof is deliberately owned test code;
production automatic activation, arbitrary share policies, domain accounts, storage
remapping and complete host recovery remain separate work.

The portable format follows Samba's official [pdbedit documentation](https://www.samba.org/samba/docs/current/man-html/pdbedit.8.html)
and [smbpasswd file format](https://devel.samba.org/samba/docs/current/man-html/smbpasswd.5.html).

The external-backup flow now defaults to an encrypted, fresh local Restic repository. The existing plaintext format remains an explicit legacy/export option. An encrypted backup requires a physically separate destination disk from the OS and every selected source, a fresh destination name, an offline/stable source proposal, a repeated passphrase and acknowledgement that a separate safe copy of that passphrase is needed.

The repository uses Restic format 2 with Restic 0.14 or newer. The passphrase is supplied only through the child process environment; it is not placed in command arguments, operation results, application configuration or plaintext files beside the repository. The browser clears it after a successful start and does not put it in local storage. Python/OS memory and swap are not guaranteed to be zeroized. Use trusted HTTPS for credentials/passphrases in transit; encryption of a repository does not itself encrypt an HTTP management connection.

Original media/files are read directly into Restic. No plaintext media bundle is first written onto the external disk. Small control-file copies and a logical PostgreSQL dump, when enabled, are staged privately on the OS/state filesystem with capacity checks. Successful backup removes that unique staging folder; failure retains it privately for diagnosis and must not be treated as a verified backup. The OS/state disk is not encrypted by this feature.

Source signatures/hashes and configuration identity are checked around the operation. Restic must report a successful complete snapshot; full `check --read-data` and authenticated metadata/inventory checks pass before the public completion locator is written. A changed source, partial/error exit, wrong password, damaged ciphertext, unrecognized snapshot, symlink/special entry or inconsistent manifest is refused. Existing backup folders are never overwritten, pruned or unlocked automatically.

The public `NAS-ENCRYPTED.json` locator contains snapshot/bundle identifiers and the encrypted metadata location, not recovery passwords or source contents. Confidential file paths/hashes/settings remain within the encrypted snapshot. This format still exposes basic repository/locator metadata; it does not promise to conceal backup existence, approximate size or every host-path component in the locator.

Recovery requires the passphrase and verified snapshot. It writes into a fresh private folder, checks restored content against the authenticated SHA-256 manifest, rejects unexpected entries and removes executable/special permissions, ownership and extended attributes from staged files. Current live settings/databases are not replaced. Repo/recovery writes are pinned to open directory descriptors to avoid following a replaced public mount path. A moved/replaced recovery directory cannot be reported successful.

Losing the passphrase makes this backup unrecoverable. Keep a safe copy outside the NAS; a recovery code stored only on the lost NAS is not independent protection. An interrupted backup without a completion locator remains unconfirmed. Advanced direct Restic recovery may be possible, but the Hub does not silently approve it.

## Observed checks and scope

Real Linux Restic tests passed encrypted backup, wrong-password rejection, ciphertext corruption, retained originals, staged recovery, changed sources, missing markers, overwrite refusal, descriptor/path replacement and an authenticated hostile symlink snapshot. The owned Ubuntu VM also passed the real API backup/recovery workflow on its separate synthetic disks and checked that the passphrase was absent from config, operation history and repository files. The actual browser workflow is tested separately; do not infer accessibility/mobile coverage from API tests.

This is an encrypted full-backup/staged-file-recovery path. Automated key escrow, incremental repository management, remote cloud repositories, cross-version application migration, automatic live database activation and guaranteed protection against simultaneous loss of all disks remain outside it. Same-version Immich recovery is documented separately. The test disks are independent virtual devices, not independent physical host hardware.

See the [Restic repository/password documentation](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html), [backup semantics](https://restic.readthedocs.io/en/stable/040_backup.html) and [repository verification](https://restic.readthedocs.io/en/stable/045_working_with_repos.html). No project-specific encryption scheme is implemented.

Debian's distribution Restic 0.14 reports a shortened snapshot ID after backup. The Hub resolves that prefix through authenticated repository metadata, requires exactly one matching full ID and bundle tag, and still stores/requires full IDs in completion locators. Ambiguity or mismatch is refused. The actual distribution version passed the encryption/wrong-key/corruption/staged-recovery tests in synthetic temporary folders; independent-disk API/browser coverage is recorded separately on Ubuntu.

If a mutation response is lost or unreadable, the UI says the outcome is unknown and directs the owner to operation status/history instead of retrying automatically. External-backup confirmation closes, its old preview is discarded and passphrase inputs are cleared. An actual browser fixture accepted a backup on the owned server, dropped its response and confirmed one submission, visible guidance and a verified server-side completion. This is not general request idempotency across every API.

A subsequent owned-VM drill hard-powered off Ubuntu while an active Restic backup had written encrypted packs for a generated 256 MiB source. After reboot the original SHA-256 matched, the operation was interrupted without a success result, the incomplete repository and destination reuse were refused, and a fresh backup plus staged recovery passed. A separate actual HTTP race accepted one of two simultaneous submissions and refused the other as busy; a delayed replay failed without changing the completed locator and the original repository still verified. These are bounded virtual-machine fault cases, not physical disk/controller failure evidence.
