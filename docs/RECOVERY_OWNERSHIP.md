# Preparing private-home ownership

The existing encrypted format does not record a portable, complete Linux
ownership/ACL policy for arbitrary data. Recovery therefore must not guess the
original owners of shared files or silently grant source groups. This feature
prepares a **normalized owner-only policy** for the supported managed private
Samba homes. It is not arbitrary original ACL restoration or live activation.

## Supported inputs

Use the unchanged private output of verified encrypted recovery. Every staged
file is rehashed, including control files that will not be installed. A supported
Samba identity snapshot must describe each account's direct private directory
`CloudData/SOURCE`, with that account alone in `valid users`, no guest access,
and a writable private share. Known managed masks and `force user = SOURCE`
directives are recognized, then normalized; they are never replayed as config.
Other custom directives require review. Every captured account must have this
supported private home and an explicit destination account mapping.

The destination accounts must already exist. Preparation does not create, rename,
unlock or modify them. Their current numeric IDs are bound into the proposal;
source numeric IDs are not applied. Target accounts must use a nologin shell,
have locked Unix passwords, an own-name primary group and no supplementary
groups except their own group and `sambashare`. System identities, UID 1000,
privileged groups, ambiguous/duplicate target UIDs and shared primary groups
are refused. Account state is rechecked around ownership changes.

The separate [locked account reservation step](RECOVERY_ACCOUNTS.md) can create
fresh destination identities first; it does not import credentials or enable
access, and ownership preparation still keeps its root gate closed.

## Local operator workflow

The local command runs as root on the supported Linux host. Stop Samba and
conflicting writers first. Choose an existing operator-owned data parent that
others cannot write to and a new workspace name. Preview creates no workspace:

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/recovery_ownership.py \
  /mnt/usb/Recovered /mnt/newdata Prepared-Private \
  --account sourceuser=recovereduser
```

Specify every account in this snapshot, review the paths/current UID bindings,
then repeat with `--prepare --version VERSION_FROM_PREVIEW`. New identities,
data, settings or storage conditions invalidate the reviewed proposal. Existing
or partial workspaces are never reused, even if empty. The default CLI action is
read-only; argument errors return 2 and unconfirmed/refused work returns 1.

## What preparation changes

Preparation copies the recovered CloudData dataset to a fresh workspace, checks
its hashes, and changes ownership only inside that new copy. Mapped private
homes become owned by the selected target UID/GID, with directories 0700 and
ordinary files 0600. Other CloudData content stays operator-owned and private;
unhandled share names are reported for later policy review. No original data,
source staging, existing recovered workspace, account, passdb or configuration
is changed. Other datasets and control metadata are not installed.

The workspace remains **root-owned 0700**, and its `data` directory also remains
root-owned 0700. Target owners cannot traverse this gate. All inherited extended
attributes, including access/default ACLs and capability attributes, are removed
from the new workspace and copied entries. File descriptors are opened without
following links, compared with the inspected entries and verified after chown.
Whole-tree hashes, identities and permissions are checked before completion.

The shared storage-operation lock and private durable journal protect the
operation. Journals under `/var/lib/selfhost-nas/recoveries/` link to the operation
ID and distinguish `preparing`, `unconfirmed` and `verified_private`. An error
retains originals and the private partial copy. Process loss requires operation
review and does not retry or publish the workspace. A verified preparation is
not a perpetual activation certificate; identity, storage and policy must be
checked again before any later activation.

**`access_enabled` remains false.** This command never opens the root gate,
changes ancestor permissions, starts Samba, installs shares or activates app
databases. Accessible-ancestor selection and safe publication remain later work.
Folders on a single physical disk also do not become independent backups merely
because another copy exists.

## Observed proof and boundaries

The [owned native proof](validation/recovery-ownership-native.json) uses the
earlier actual encrypted cross-host staging and three existing locked target
accounts. It verifies different source/destination UIDs, real chown/mode results,
removal of an inherited default POSIX ACL, unchanged source/account/config/passdb
state, owner read/write and other-user read/write denial. The actual single-disk
live root remains 0700. Permission probes use a temporary bind alias and explicit
test-only traversal grants, both removed/reclosed after the probes; production
preparation never grants that access.

SIGKILL immediately after the first non-root chown leaves a root-private,
unverified workspace and blocks subsequent mutations pending review. A process
kill is not evidence for all physical/VM power-loss boundaries. Root regression
cases also cover symlink substitution without changing an outside sentinel,
stale target identities, unsupported directives and injected chown failure.

Arbitrary shared ACLs, original file-specific ownership, account creation and
credential activation, live publication, app/database/session activation and
complete host switching remain separate gates. The earlier 48-hour result
continues to describe its recorded earlier revision.

The [installed release/regression summary](validation/recovery-ownership-regression.json)
confirms 136 matching selected production files on each OS, 92 installed recovery
cases per OS without skips, 408 complete root-suite passes and 402 ordinary-user
passes with six explained root-only fixture/capability skips. Native installation,
frontend, privilege-boundary and actual reboot checks passed. Both owned VMs are
powered off; no real NAS or phone library was accessed.

## Rechecking a closed private copy

New preparations bind their journal to the exact staged receipt, target account
properties, parent filesystem identity, workspace device/inode and final data
inventory. Before any later publication, the closed copy can be checked again:

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/recovery_ownership.py \
  /mnt/usb/Recovered --verify-journal \
  /var/lib/selfhost-nas/recoveries/OWNERSHIP_JOURNAL_ID.ownership.json
```

This command rehashes staging and copied files, compares exact source/destination
file and directory inventories, verifies current locked target identities and
checks owner/group, private modes, hardlinks, attributes, root gate and successful
operation provenance. It rechecks data, staging, journal and identities around
the scan. A changed mode/owner/inventory is refused; resetting a mode does not
erase the recorded ctime change. Older journals without the new bindings are
refused rather than silently adopted or rewritten. A retained partial workspace
is never made ready by this verifier.

It leaves recovered data, ownership, source staging and the ownership journal
unchanged. Operation-history reads may record an abandoned worker as interrupted
through the existing coordinator. Other pending reviews do not turn inspection
of a good copy into authorization to mutate: `activation_authorized` and
`access_enabled` remain false. This is an integrity/provenance inspection, not a
lock held for a later activation or a signature against a malicious root user.

The follow-up source-tree proofs for [Ubuntu](validation/ownership-verification-ubuntu.json)
and [Debian](validation/ownership-verification-debian12.json) use three actual
locked accounts and the earlier real encrypted staging. They verify unchanged
file hashes/metadata/journal, refusal after permission changes and preservation
of the private live root and main credentials/configuration. This initial phase
used source-tree code; its preceding installed-release evidence retains its older
source fingerprints. See the
[current regression summary](validation/ownership-verification-regression.json).

The subsequent [installed release validation](validation/ownership-verification-installed-release.json)
closes that source-only limitation. The normal installer updates both Ubuntu and
Debian; all 165 installed selected cases pass per OS without skips, and 140
selected production files per OS match the workspace. Actual installed CLI proofs
repeat the three-account preparation, read-only verification and permission-change
refusals. After an actual reboot on each OS, installed code verifies both an older
pre-update copy and a newly prepared copy, plus the earlier private credential
bundle. API/protected-file/service, frontend/public-asset and privilege-boundary
checks pass. Both owned VMs are powered off. No product code changed during this
installation follow-up; previous full root/ordinary-user regression results retain
their recorded scope. This does not authorize live activation or close the
remaining complete-recovery/policy/ACL/application/security/usability/hardware gates.
