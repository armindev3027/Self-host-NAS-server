# Bound private recovery candidate

`recovery_candidate.preview/prepare/verify` compose a verified baseline and a
private recovery preparation into a new sealed account candidate. The baseline
may be another recovered credential bundle or the separately verified
[stopped main-SAM clone](MAIN_SAMBA_CLONE.md), selected with `{"main_clone": name}`.
Every public result explicitly keeps `destination_is_main=false`,
`access_enabled=false` and `activation_authorized=false`.

This is internal source-tree infrastructure; no new UI/API activation route or
operator-facing command is added. Physical data and
ancestor paths, shares, live file publication/service recovery, and validation of
the installed release remain separate work.

## Inputs and preview

Each of the `baseline` and `incoming` selections contains the original
`staged_directory`, `account_journal`, `ownership_journal` and `bundle_name`.
The existing cross-component verifier checks staged receipt/data, successful
locked-account creation, verified closed ownership copies and sealed credentials
with restored native policies. Every account's current identity is rechecked.
Legacy policy-incomplete bundles are refused. Global policies must agree, names
and reserved numeric IDs must be disjoint, and the combined count is bounded.

The preview fingerprint binds these complete private inputs and the fresh
destination name. Existing or interrupted candidate/inspection paths are never
reused. Preparing requires the normal serialized storage operation lock and a
matching fresh preview. Public previews contain counts/paths/fingerprints, not
NT credentials, password history or private native documents.

## Isolated construction

Both original sealed bundles stay unopened by native Samba. They are copied to
fresh private 0700 siblings below `recovery-credentials`; each file is 0600.
Existing credential completion/policy markers are excluded and the generated
private Samba configuration is rewritten for the new path. Original inventory
changes are refused. Each source clone is bounded to 64 MiB, each copied file to
16 MiB; capacity checks reserve 160 MiB in addition to the configured free-space
margin. The incoming inspection clone is retained privately as working evidence,
not exposed as a verified credential bundle.

System Python and distribution Samba bindings run in separate native processes:
baseline capture, incoming capture, target merge, then fresh target verification.
Capture is tied back to staged credentials/password generation and exact mapped
policy metadata. Only one native configuration/database is open in each process.
The SID mapper reserves native destination RIDs and supports its existing strict
standard-group/UNC scope. Custom or incompatible layouts fail unsealed.

Sensitive native payloads use sealed anonymous memfds, never passwords/NT hashes
in argv or temporary export files. Output is bounded and captured privately;
native diagnostics are replaced with a static error. Native children inherit the
NAS operation lock; monitored failure stops the process group. The parent checks
private bundle gates and full current account confirmations during execution.
The isolated native helper additionally uses a stdlib local identity verifier
for exact numbers, home, groups, disabled shell and locked shadow entry.

The fresh verifier reconstructs the complete expected account/policy union from
the original captured inputs and explicit approved SID mapping. It checks the
assigned namespace, collision rules, source/destination fingerprints, counts,
unchanged credentials/restrictions and exact candidate fingerprint. No merge flag
alone substitutes for this independent readback.

## Completion and read-only verification

After rechecking both original preparations, the parent stores the native proof,
hardens/hashes the final candidate, and writes `candidate-ready.json`. The private
job is then marked `prepared_private`; the serialized operation must subsequently
finish successfully. The native mutator guard refuses both credential-ready and
candidate-ready bundles.

`verify` checks current original preparations, exact ready/job/input binding,
successful storage operation without review, manifest/inventory, every file's
bytes/owner/mode/link/attributes, generated configuration and the native proof
bound to that completed job. It rechecks inputs after hashing. It does not reopen
the sealed candidate through native Samba; native readback happened before
sealing, and subsequent verification checks unchanged bytes/provenance.

Any caught preparation error records an unconfirmed job and retains private
partial work. It does not claim success or allow reuse. Abrupt process loss is
handled by the operation journal's review gate. Even a ready file written just
before interruption cannot verify while its job/operation is incomplete. A
completed unrelated candidate remains valid. This scope does not require rolling
back private clone writes, and nothing starts services or publishes main files.

## Native and regression evidence

[Debian](validation/recovery-candidate-debian12.json) and
[Ubuntu](validation/recovery-candidate-ubuntu.json) proofs construct two actual
account/ownership/policy preparations, using six newly reserved locked Linux
identities, and verify a six-account merged private candidate. They use two
distinct mappings of the same controlled format-2 staging receipt, extending
earlier real encrypted staging with native policy capture. This is not a newly
encrypted-source end-to-end roundtrip or proof for two unrelated production
backups.

Actual native capture/merge/fresh verification and the sealed mutator guard pass.
An intact marker paired with a failed operation is refused. SIGKILL immediately
after marker replacement, before job commit/operation finish, leaves a marker
that cannot verify and requires operation review. Both source bundles and the
earlier completed candidate stay unchanged; main credential export/configuration
and the protected original synthetic file stay unchanged. No main database or
share is activated. See [final regression](validation/recovery-candidate-regression.json).

These are source-tree checks with installed runtimes, not an installed release
upgrade. They do not establish VM/physical power-loss behavior for this new
pipeline, full application/session/ACL/host recovery, final-candidate endurance,
independent security/usability/hardware acceptance or a reliability percentage.
