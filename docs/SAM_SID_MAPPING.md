# Private candidate mapping between different standalone SIDs

`samba_sid_mapping.remap_and_merge` extends the private candidate engine to a
different verified destination SID namespace. It is an internal source-tree
engine, not the production recovery controller, a public CLI, or permission to
publish files/start services. It never changes the original sealed source or
the main passdb. Only disposable, guarded, unsealed target clones are allowed.

## Supported mapping

Incoming native account names already refer to the fresh UNIX identities created
by the recovery-account workflow. No additional account rename is performed.
Every row must match the original `source/target/uid/gid` reservation; target
UID/GID are equal, distinct integers in the reserved 20000–59999 range. A supplied
strict verifier must confirm the current name/numbers, locked UNIX password,
disabled login shell and only that account's own primary group. The native proof
uses the real `recovery_accounts._confirm`, including its home/subordinate-ID
checks, in a separate application-runtime process.

The engine verifies identities before allocating RIDs, again before account
addition and after addition. The caller must additionally bind these rows to the
source receipt, successful account operation and immutable ready/policy proof.
This provenance/controller wrapper is not implemented here; a supplied mapping
or engine result alone cannot establish that binding.

The destination SID and canonical NetBIOS name must be verified against its
private generated configuration by the caller. Each destination user RID is
reserved with the native target `PDB.new_rid()` allocator, never inferred from
a UNIX UID or copied from the source. Unknown, reserved, duplicated or colliding
allocator results fail with no fallback. RID-counter changes are confined to the
private clone. Allocation alone does not make a complete candidate.

User SIDs become `destination-SID/reserved-RID`; the standard primary SAM group
becomes the destination's RID 513 and the account's native domain label becomes
the verified destination NetBIOS name. Names, credentials, flags, counters,
password history, hours and other supported account fields/restrictions remain
exact. Both global account-policy sets must already agree, including on an empty
destination. Custom group/ACL/session migration and policy adoption are not
implemented.

Empty home/profile metadata is preserved. The exact standard UNC home
`\\SOURCE-NETBIOS\account` and profile suffix `\profile` can be rebased to the
verified destination name. Arbitrary home/profile paths, logon scripts, drive
metadata, dial metadata or different native NT names are refused. Rewriting a
UNC metadata field does not create or grant access to a share. Reviewed physical
data/ancestor paths and share publication are separate work.

## Process and completion boundary

Source native capture runs in a separate process from the destination. The
shared snapshot validator checks schema, canonical types, namespace/SID layout,
complete native properties and agreement between account fields and policy
metadata before translation. Sensitive snapshots remain private. The engine
then detaches/translates the captured document and uses the existing exact
native merge/readback checks. No silent policy relaxation or account replacement
is allowed.

The caller must hold the generated private-bundle guard throughout, preserve the
original source, verify the candidate in a fresh process and bind its completion
to the operation/source/identity journals before sealing anything. Production
payload transport and completion-marker/operation-review integration remain open.
Native test payloads use 0600 files below the fixture's 0700 gate; they are not a
new production transport. The engine writes no completion marker and resumes no
services. Any failed/interrupted attempt remains unsealed private work; do not
reuse that clone or its RID reservations as a successful proposal.

## Observed evidence

Actual [Debian](validation/sam-sid-mapping-debian12.json) and
[Ubuntu](validation/sam-sid-mapping-ubuntu.json) proofs create a fresh native
destination with a SID different from the source private bundle. Two accounts
are mapped into it, then another restricted/disabled account is added while
preserving both old account records and their RID-index record values. The
native allocator may change private metadata counters; those are not claimed to
remain byte-identical. The fresh verifier reads the exact expected native union
and resolves each assigned SID back to the intended account.

The real locked local reservations from earlier fixtures are confirmed, without
creating new UNIX users. The test injects a source global-policy mismatch and an
inconsistent identity confirmation, and checks an actually existing name; all
three are refused before RID/account changes. SIGKILL immediately after a real
mapped addition leaves no ready marker. Source bundle/ready marker, actual main
passdb, host configuration and protected synthetic-file hashes remain unchanged.

Both native sides are private configurations within each VM; no two production
hosts communicate and no SMB login/share activation is tested. Native labels
retain the generated `NASRECOVERY` name; unit tests additionally exercise a
different destination label and standard UNC rebasing. This is not a new
encrypted-backup roundtrip or full-host recovery. There is no installed upgrade,
actual reboot/physical power loss, new soak or reliability percentage. See
[final regression](validation/sam-sid-mapping-regression.json) and
[remaining release work](PRE_UI_PROGRESS.md).
