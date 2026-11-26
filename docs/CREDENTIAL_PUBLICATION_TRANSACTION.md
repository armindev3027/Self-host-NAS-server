# Credential/configuration file transaction

This source-tree infrastructure publishes a validated binary Samba database and
its matching Samba configuration with one durable undo journal. An optional Hub
configuration can join the same transaction. It does not merge recovered users
with existing users, authorize shares, prepare ancestor paths, start Samba or
complete the live recovery controller. Activation remains blocked.

## Caller and supported paths

`storage_transaction.publish_credentials` requires a caller-held NAS operation
and configuration lock, an independently validated merged SAM candidate, and
stopped native `smbd.service`. Only a definite inactive/failed systemd result is
accepted; active or unknown state is refused. Service state is checked again at
each replacement and before commit. An unrelated administrator must not restart
Samba or edit these files concurrently; the file transaction alone cannot lock
out external root processes.

The managed database defaults to `/var/lib/samba/private/passdb.tdb` and may be
set by the dedicated `SELFHOST_NAS_SAM_DB` path variable. Its canonical absolute
path must end in `passdb.tdb` and differ from the configuration roles. The
existing database and both candidate images are bounded to 16 MiB. The database
must be operator-owned, regular, mode 0600, without additional hard links or
extended attributes, inside an operator-owned canonical 0700 directory.

Version-2 journals require a private operator-owned 0700 state directory and a
0600 single-link journal, bounded to 64 MiB. They contain sensitive before/after
database bytes; public status exposes no images. Existing uid/gid/mode metadata
is preserved. Unsafe metadata changes, file xattrs and inherited default ACLs
are refused rather than silently discarded. Unsupported installations require
review; they are not automatically normalized.

## Commit and rollback

All undo bytes are fsynced before the first replacement. Each replacement uses
a temporary file, fixed ownership/mode, file fsync, atomic rename and directory
fsync. Version 2 records the exact SAM/Samba pair and optional Hub configuration.
Only after all replacements succeed is a committed journal written. A committed
transaction is not automatically rolled back.

For a prepared transaction, recovery first checks every file against its recorded
before/after images and validates permissions/service state. Any independent edit
blocks automatic recovery before the first restore. Files are then restored in
reverse order with repeated checks; another process loss can be recovered by
running recovery again. Already-restored files are left in place. A changed file
detected during rollback remains for explicit review. Neither publication nor
recovery resumes data services. The interrupted operation still requires review
after file rollback.

Existing version-1 configuration transactions retain their format and do not
require a valid SAM path or a Samba service check. Journal reads now share the
64 MiB bound. The new standalone `storage_recovery.py` reader accepts the SAM
path from the installed private environment file without shell evaluation. The
updated stdlib helper and transaction module must be deployed before a live
version-2 publisher is enabled; this pass does not upgrade the installed release.

The activation assessment also blocks missing/different main global account
policies. Restoring a private bundle cannot justify changing restrictions for
existing accounts. Compatibility/adoption is still a later controller decision.

## Evidence and limits

The isolated unit/fault cases cover explicit commits, private journal rules,
actual child-process loss at journal/database/config boundaries, ENOSPC rollback,
service-state refusal, metadata preservation and independent edits.

Native [Debian](validation/credential-transaction-debian12.json) and
[Ubuntu](validation/credential-transaction-ubuntu.json) proofs use valid private
SAM clones. The candidate adds only a synthetic metadata key while preserving
every existing record value: this is not a semantic merged-user candidate.
Four SIGKILL boundaries include journal, database, Samba and Hub replacement.
Another process loss during rollback is followed by successful completion.

An isolated mount namespace overlays only the test process's environment-file
view. The actual standalone recovery CLI runs with system Python `-I -S`, without
application packages; the real host environment/configuration/passdb source and
protected test file hashes remain unchanged. This tests boot-style code, not an
actual reboot or physical power loss. It does not establish live share access,
SAM/SID/group/session/ACL compatibility, full-host recovery or a reliability
percentage. See [regression evidence](validation/credential-publication-regression.json).
