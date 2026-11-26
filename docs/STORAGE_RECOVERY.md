# Recoverable storage-role publication

The `/api/storage/assign-role` workflow publishes the Hub configuration, any relocated Samba configuration and generated systemd mount guards through a durable multi-file journal. Verified copies finish before this publication; originals and interrupted candidates are retained.

The private journal is `/var/lib/selfhost-nas/storage-transaction.json` (or the configured shared state directory). It contains credential-bearing configuration snapshots and must never be exported as a public test report. An atomic checksum envelope detects corruption; it is not protection against a malicious OS root. Public operation status exposes only IDs, phase and whether recovery is needed.

Before replacing any selected file, the operation synchronizes all undo/candidate bytes in the journal. Each file replacement and its parent directory are synchronized. The transaction commits only after every file has been published. Other in-process configuration saves share the configuration lock and cannot write over an unfinished transaction. A stale configuration revision is refused. This is not a general cross-process configuration lock: unrelated administrative edits are detected when observed, but an uncooperative writer can still race publication.

At boot, `selfhost-nas-storage-recovery.service` uses an independent OS-Python helper under `/usr/local/lib/selfhost-nas/`. It takes the NAS operation lock, checks every managed file against its recorded before/after bytes, then restores all previous files for an uncommitted transaction. An unknown edit, symlink, unsupported destination, corrupt journal or held lock stops recovery rather than selecting a guessed version. Repeating recovery after a second interruption is supported. A committed transaction is not automatically rolled back.

Docker, Samba and the default mirror depend on this recovery service. Their startup guard also refuses unresolved storage transactions. The management application attempts recovery on startup and remains available if recovery needs manual intervention. Valid owner login still works without writing optional login metadata. Mutations and operation acknowledgement remain blocked while the storage transaction is unresolved. An interrupted operation stays interrupted after acknowledgement; recovery never resumes data services or repeats a migration.

For manual recovery on the installed Linux host:

```sh
sudo python3 /usr/local/lib/selfhost-nas/storage_recovery.py
```

Then inspect storage/service status and acknowledge the interrupted operation in management. If the helper reports an independent edit or damaged journal, preserve the private journal and files for OS-admin diagnosis; do not remove the journal to bypass the guard. Never post its snapshots in public reports.

## Observed tests

- Linux subprocesses were abruptly terminated after the journal, Samba file, mount guard and Hub configuration were written. Recovery restored the exact previous bytes, removed only newly introduced managed guard files and left an interrupted operation for review.
- A second abrupt process termination during rollback, operation-lock contention, corrupt journals, independent edits, symlinks, write failure and authenticated management access were checked.
- The owned Ubuntu VM performed a real API migration with verified synthetic copies. A guest-only checkpoint paused publication after Samba changed while Hub settings/guards still contained their old bytes. The VM was hard-powered off. Boot recovery restored all selected configuration hashes and unchanged credentials, preserved both original/candidate data hashes, kept data services stopped and left management usable. A later ordinary API migration committed successfully; a further healthy reboot retained the committed role, matching Samba path and healthy management/data services.
- `python scripts/lab_storage_powercut.py` reproduces the VM scenario only against the registered disposable fixture. It patches only that VM's installed test module, retains its clean bytes privately and restores the module after successful verification. Repository production code contains no checkpoint injection.

## Boundary

The recoverable file-publication foundation now also covers settings/proxy configuration, wizard/Samba share registries and the installed mirror timer. Ubuntu passed a real settings-API cut after proxy-file publication, as well as the earlier storage-role cut. Runtime reload/rollback failures remain visible and unresolved recovery blocks mutations. This does not make account credentials, sessions, container deployments, fstab/partition operations or every external side effect transactional. OS packages, hardware caches, filesystem failure, hostile root edits and complete loss of the OS/state disk are outside the demonstrated rollback. The configuration hard-cut scenarios were tested on Ubuntu x86-64; Debian/ARM hard-cut coverage for these additional workflows remains open. No production NAS or phone library was used.
