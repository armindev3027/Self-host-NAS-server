# Mapped recovery of staged data

After verified data recovery, [private ownership preparation](RECOVERY_OWNERSHIP.md)
can create a separate normalized owner-only copy of supported private homes.
It keeps the root gate closed and does not activate accounts or shares.

This is the next step after a successful encrypted restore into a private staging
directory. It copies logical datasets to explicitly chosen **fresh** folders on
the recovery host. It does not activate a host image, change accounts, grant
ownership/ACLs, replace settings/databases, format partitions or start services.

The staging directory must be the unchanged private output of encrypted recovery:
`NAS-RECOVERY.json` plus `contents/`. The receipt is a trusted local recovery
record, not a signature for arbitrary JSON someone supplies. Do not manufacture
receipts for downloaded or untrusted trees. All listed files, including private
control material outside the selected datasets, are rehashed before copying.
Missing/extra files, symlinks, special files, hard links, redirected paths,
publicly accessible files/directories, unexpected owners and changes during
inspection are refused. Supported logical datasets are directories; a source
record pointing to a single file requires a separate supported recovery flow.

## Local operator workflow

The command runs locally as root on a supported Linux host. Use the host's current
configuration and available data locations. Stop Samba and conflicting managed
writers before preview/copy; the existing transfer guards are reused. The default
action is read-only and does not create destination folders:

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/host_recovery.py \
  /mnt/usb/Recovered \
  --target CloudData=/srv/selfhost-nas/Recovered-CloudData \
  --target AppData=/srv/selfhost-nas/Recovered-AppData
```

Specify exactly the source names present in this recovery; not every backup
contains both example datasets. Each destination parent must exist, and the
destination itself must not exist, even if it would be empty. Source/destination
overlap, bind-mount aliases, unknown filesystem identities, protected data,
unsupported storage and active writers block the proposal. Capacity is checked
for the **combined** datasets per filesystem. The common OS safety reserve is
counted once, with per-dataset copy margins added.

Review the dataset paths, sizes and filesystem identities, then repeat the same
command with `--copy --version VERSION_FROM_PREVIEW`. A changed proposal/version
is refused. Copying uses the shared host operation lock and durable operation
history, with additional private group journals under
`/var/lib/selfhost-nas/recoveries/`. There is no automatic retry or resumption.
The CLI returns 0 on a successful preview/copy and 1 on an unconfirmed/refused
operation. Argument errors return 2.

Every destination is a new private directory with ordinary private files, owned
by the recovery operator. Individual copy checksums are verified against the
staged receipt, followed by a final stability check across **all** datasets.
Control metadata outside the selected data sources is not installed or copied
into live configuration. Existing data and original staging are retained.

An error retains partial destinations and records `unconfirmed` when the journal
can still be written. An abrupt process death leaves the durable group state
`copying`, not `verified`; interrupted storage operations require review before
subsequent mutations. A previously successful individual dataset is not proof
that the whole group completed. Existing/partial destinations are never reused
by another invocation. Review and choose fresh destinations rather than retrying
blindly. Do not treat an operation-history acknowledgement as a completed restore.

These are file copies, not automatic independent backups. Two folders or
partitions on one physical disk do not protect against that disk's failure.

## Observed evidence and limits

The [owned Debian proof](validation/host-data-recovery.json) consumed the earlier
actual Ubuntu-to-Debian encrypted staging and copied 101 dataset files using the
new source-tree CLI. It verified repeat-destination refusal, corruption refusal
before destination creation and unchanged live Hub/Samba settings. A separate
synthetic receipt-shaped three-dataset fixture exercised combined single-OS-disk
capacity and successful copy. Killing a child process with SIGKILL immediately
after the first real copy left a nonverified journal and blocked later mutations
pending review. This is process-death evidence, not a VM/physical power cut.

The initial checkpoint used the source tree with the installed Python runtime.
The subsequent [installed release checks](validation/host-data-installed-release.json)
now match 134 selected production files on each native OS and pass all 68 installed
recovery/identity/encryption cases per OS without skips. Both passed frontend,
privilege-boundary and real reboot checks. The [installed Debian CLI proof](validation/host-data-recovery-installed.json)
also repeats actual file recovery and the abrupt-process-death/refusal cases.
Both owned VMs are now powered off. The complete Docker reruns pass 384 tests as
root and 383 with one explained pairing-fixture skip as UID 1000.

Only a reproducible, unattached raw image-conversion cache was removed to reclaim
space after verifying the retained compressed archive checksum. Registered VM
disks and their data were retained. No new VM image or heavy application recovery
was started. The earlier 48-hour profile remains revision-specific.

Automatic account/share activation, ownership/ACL reconstruction, application
database activation, session review, whole-host switching, novice-user UI and
physical hardware recovery remain separate work. A passing file-copy group is
not a complete running NAS recovery or a global reliability percentage.
