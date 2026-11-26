# Reserving locked recovery accounts

This step creates fresh local Linux identities from the account names in verified
encrypted staging. It does not import Samba password hashes, enable login,
publish shares, start services or activate applications. It can be followed by
[private ownership preparation](RECOVERY_OWNERSHIP.md) using the resulting map.

## Preconditions and explicit preview

Run locally as root on the supported dedicated Ubuntu/Debian host. Samba must be
stopped. A reviewed native standalone `tdbsam` configuration is required even if
the Samba module is disabled, so old credential state cannot be skipped merely
because a configuration file is missing. Unreadable/orphaned/unsupported Samba
state blocks account creation. Target names must be fresh across Linux users,
groups and the inspected Samba state. Existing accounts are never adopted or
modified. The target provider policy must use local `files`/`systemd` passwd,
group and shadow sources; LDAP/SSS/winbind/compat and unknown policies need review.

Preview rehashes every staged file and requires an explicit mapping for every
saved account. It does not reserve IDs or run groupadd/useradd:

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/recovery_accounts.py \
  /mnt/usb/Recovered --account sourceuser=freshuser
```

Repeat with `--create --version VERSION_FROM_PREVIEW` after reviewing the mapping.
Changed names, IDs, reservations, providers, staging, Samba state or settings
invalidate the proposal. Argument errors return 2; refused/unconfirmed work
returns 1. Safe refusal reasons are shown without subprocess credential output.

## Identity policy and durable reservations

UID/GID pairs are selected from 20000–59999, excluding current user/group IDs,
the saved source IDs and IDs already reserved by this NAS state directory.
Exact UID/GID lookups supplement enumeration. No original numeric IDs, source
groups or source Unix password hashes are applied.

Declared primary GIDs are excluded even if their group record is missing.
Local subordinate-ID owners and ranges are inspected too: numeric owners and
overlapping ranges are excluded, stale named delegation refuses that target,
and malformed or nonlocal subordinate providers require review. This prevents
silent reuse of an ID already delegated to a rootless container. File-based
delegation state is bound into the proposal and checked around OS changes.

Every planned pair is durably reserved **before the first OS mutation**, under
`/var/lib/selfhost-nas/recovery-accounts/reservations.json`. A private journal
links to the shared storage operation and records intentions before groupadd and
useradd. The global host lock covers the whole operation and its child commands.

Each new account has its own fresh primary group, a locked Unix password from
creation, `/usr/sbin/nologin`, home path `/nonexistent` with no home creation,
no supplementary groups and no subordinate UID/GID delegation. Postchecks verify
these attributes and input stability before recording `locked_accounts_verified`.
No credential is added to Samba; `access_enabled` remains false. Samba stays in
the stopped state selected by the operator.

Errors retain partial locked identities/groups and burn their reserved IDs.
There is no automatic userdel/groupdel, recycling, password reset, retry or
adoption of partial names. Process loss leaves unfinished intent and requires
operation review before subsequent mutations. Acknowledgement is not successful
account creation. A corrupt reservation ledger is never reset automatically.

Free Unix IDs plus this reservation ledger are **not a whole-filesystem audit of
historical/orphan file ownership**. External/manual account deletion, unrelated
services, custom login rules and lost/replaced NAS state require separate review
before reserving identities on a reused/cohosted OS or activating access. This
does not audit every existing unit, scheduled job or historical entitlement.
The reservation result alone is not a login
or share activation certificate. Keep the NAS state directory persistent.
The reservation ledger governs this recovery workflow; unrelated/manual user
provisioners do not consult it. Their behavior and historical UID entitlements
must also be reviewed before enabling access on an existing host.

## Evidence and boundaries

The [owned native proof](validation/recovery-accounts-native.json) consumes actual
earlier encrypted cross-host staging, creates three fresh locked accounts and
composes them with private ownership preparation. It verifies fresh current
UID/GID bindings, no home/subordinate delegation, unchanged existing administrator,
staging/settings/passdb, existing-name refusal and a closed preparation gate.

An actual SIGKILL immediately after the first successful useradd leaves a locked
partial identity, all planned IDs reserved and subsequent mutations blocked for
review. The child checks reservations before executing each real OS command.
This is not exhaustive power-loss coverage inside the system account utilities.

Credential/session migration, live publication, historical entitlement audits,
arbitrary ACLs, app/database recovery and complete host switching remain separate
gates. No real NAS or phone data is used by the owned-VM proof, and the earlier
48-hour profile does not cover this new revision.

New successful account journals also record the staged receipt SHA-256 for
[private Samba credential preparation](RECOVERY_CREDENTIALS.md). That separate
step refuses older journals without this binding rather than silently adopting
them. It prepares a private database only; live credential/session/share
activation remains separate.
