# Private Samba credential preparation

This step prepares a separate standalone Samba passdb from verified encrypted
staging. It never replaces the main passdb/configuration, publishes shares,
changes Linux accounts or starts a server. The database contains authentication
secrets and stays in a root-private directory. This is not live activation.

## Provenance and preconditions

Use the successful account journal produced by [locked account reservation](RECOVERY_ACCOUNTS.md).
New account journals bind the exact verified staging receipt; older journals
without that binding are refused rather than silently upgraded/adopted. Every
saved account must map to one distinct confirmed target. The original account
operation must have succeeded, current UID/GID/nologin/password-lock/delegation
checks must still pass, and the main reviewed Samba configuration must be stopped.
Existing main Samba credentials for a target name cause refusal.

The state directory and credential parent must remain private/canonical. The
default CLI action previews without creating a bundle:

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/recovery_credentials.py \
  /mnt/usb/Recovered \
  /var/lib/selfhost-nas/recovery-accounts/ACCOUNT_OPERATION_ID.json \
  prepared-credentials
```

After reviewing the proposal, repeat with `--prepare --version VERSION`. The
folder name must be fresh; existing/partial bundles are never overwritten or
reused. Repeat with `--verify` for a read-only integrity/provenance check.
Verification does not authorize activation and can inspect a good bundle even
when a separate interrupted operation still blocks subsequent mutations.

## Secret handling and completion

Target usernames/current UIDs and the saved NT hash, account flags and last-change
value are imported through a sealed Linux memfd passed to pdbedit. No portable
plaintext smbpasswd import file is written to disk or placed in argv. LM hashes
are not imported. Command output stays private; failures expose safe messages,
not exports or subprocess stderr. Python/OS memory and swap are not guaranteed
to be zeroized or encrypted.

The tool-only config points all Samba state/private/cache/runtime paths inside
the new bundle and contains no data shares. It is **not a production service
configuration**. A future publisher must generate reviewed live/runtime paths;
in particular, Unix socket paths have short kernel limits. Production preparation
does not run smbd even though the file is usable by Samba's database tools.

The private export must match every intended username, current UID, NT hash,
LM-disabled state, flags (including disabled accounts) and last-change value.
Source staging, the account journal and main Samba state are checked again.
Generated files/directories are normalized to private 0600/0700 without inherited
attributes. Files are synced and hashed before `credentials-ready.json` and the
private operation-linked job are committed. A successful operation is required
by the verifier; a ready-looking marker from an interrupted/failed operation is
insufficient. Hashes, exact inventory, config bytes, targets and both journal/
receipt bindings are checked without starting a server or reading the database
through Samba tools again.

For format-1 snapshots only portable credential fields are reconstructed. Original
logon-hour/workstation restrictions, additional expiry/security policies, SIDs,
group mappings and sessions are not asserted to be restored. Those need separate
review or richer backup metadata before live publication; this is not a drop-in
replacement for the source SAM database.

The private TDB itself is not encrypted by this feature; neither is its OS disk.
Keep its root gate closed. Source encrypted backups remain the recovery basis.
No source data or existing accounts are deleted, and a failure retains a private
unconfirmed bundle. SIGKILL leaves unfinished work and a review gate, with no
automatic retry or publication. A prepared bundle alone is not a complete host,
credential/session migration or authorization to replace a running passdb.

## Native evidence

The owned Ubuntu and Debian proofs use actual earlier encrypted staging, fresh
locked accounts and prepared owner-only data. Real SMB logins on loopback 1445
use the original passwords with renamed accounts/current UIDs; own-file hashes
and cross-user private-file denial are verified through direct/parent aliases.
Only disposable clones of the credential database are used for authentication,
so login/failure counters do not mutate the sealed original. Temporary data bind
aliases and traversal grants are removed/reclosed; main credentials/settings
stay unchanged. Ubuntu's initial test-server startup hit the Unix socket path
limit; short test-only runtime directories resolved it without relaxing system
permissions or changing production configuration.

An actual SIGKILL after private import leaves an inaccessible partial bundle
without a ready marker; subsequent mutations require review. This is process
interruption evidence, not exhaustive physical/VM power-loss testing. General
shared ACLs, live passdb/config publication, session review, applications/databases
and complete host switching remain separate gates. No new 48-hour result or
overall reliability percentage is inferred from these checks.

Final installed-release evidence is recorded for
[Ubuntu](validation/recovery-credentials-ubuntu-native.json) and
[Debian](validation/recovery-credentials-native.json), including successful
wrong-password rejection and post-reboot bundle/provenance verification with no
new main credentials. The [regression summary](validation/recovery-credentials-regression.json)
records 455 full-root passes, 449 ordinary-user passes with six explained skips,
139 installed cases without skips per OS and 140 matching production files per
OS. Both owned VMs are powered off. No production NAS was contacted.

New format-2 backups include [native account-policy metadata](SAMBA_POLICY.md).
New preparations now use [private policy restoration](PRIVATE_POLICY_RESTORE.md)
and require exact native roundtrips, a fresh-process check and a bound successful
proof before reporting policy restoration true. Captured policies alone and
legacy/older portable-only bundles retain restoration false. No result here
authorizes publication or claims full SAM/SID/group/session/profile/ACL migration.
