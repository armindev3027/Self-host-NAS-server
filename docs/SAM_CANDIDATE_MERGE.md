# Private additive Samba candidate engine

Follow-up: the separate [SID mapping engine](SAM_SID_MAPPING.md) now supports
guarded different-namespace private candidates with native RID reservation and
locked local-identity confirmation. The unchanged-namespace engine below retains
its strict scope; the enclosing production recovery controller remains open.

`samba_candidate_merge` adds compatible accounts to an unsealed disposable SAM
clone. It is an internal engine, not a public CLI, a ready-marker workflow, or a
live recovery publisher. No account/share access or activation is authorized by
its result. It must never receive the main database handle.

## Strict supported scope

Both inventories must belong to the same verified standalone SID namespace and
have identical captured global account policies. Names and user SIDs must be
distinct; each user RID is at least 1000 and each primary group is the domain's
standard RID 513. Different namespaces, custom groups, reserved/overlapping SIDs,
unknown native account fields, unsupported names/types and incomplete policies
are refused. No SID, name, UID or group translation occurs.

This function deliberately refuses the independently prepared private bundle's
different SID namespace. The separate mapping engine handles its supported
translation/locked-identity cases; original source/identity-journal bindings and
the full activation workflow still require the enclosing recovery controller.

## Native process isolation and verification

The source configuration/database must be read in a separate native process.
An early disposable test showed that keeping two differently configured native
PDB handles in one process did not provide database isolation: deleting from one
fixture affected subsequent reads through the other handle. The implementation
therefore accepts a detached source document, never a second native PDB handle.
Only one Samba configuration/database is used in each native process.

`capture` reads the complete supported native Samu property inventory twice,
including credentials, SIDs, strings, timestamps, counters, hours and password
history, plus global/per-user restrictions. Search inventory RIDs/flags must
agree with each record. New SDK properties require explicit support. Source
documents are bounded to 16 MiB and the combined account count to 1024.

The target process reconstructs all supported writable native fields. The SDK's
read-only password expiry is checked exactly after database insertion. Source
account fields and policy metadata must agree; unsupported/coerced types cannot
silently pass canonical comparisons. The complete target inventory is checked
again immediately before additions and compared with the exact expected union
afterwards, including every original account field and all policies.

The caller must hold an unsealed root-private bundle guard throughout the call,
validate the verified namespace, bind and protect the source payload, and run a
fresh independent readback before sealing anything. Source snapshots contain
authentication material; they must not enter public status, argv or logs. The
native harness uses private 0600 payload files inside its fresh 0700 fixture;
this is a test transport, not the production payload workflow.

Failed or interrupted work is not a verified candidate. The engine does not
write a completion marker or journal a global NAS operation. The future wrapper
must bind its success to source identity/account journals and operation review,
refuse partial reuse, and preserve the original sealed bundle. No main-file
transaction or service resume can follow this internal result automatically.

## Observed native evidence

The [Debian](validation/sam-candidate-merge-debian12.json) and
[Ubuntu](validation/sam-candidate-merge-ubuntu.json) source-tree harnesses split
clones of one existing private three-account bundle into a target with two
accounts and a source with one. Only the fresh fixture copies are unsealed.
The incoming account has actual workstation/hour restrictions, disabled state,
bad-password count and password history. Addition and a fresh process's exact
native readback pass. Independent opaque TDB reads also show that every existing
key/value in these target fixtures is retained and the incoming database stays
unchanged. This bounded case is not a general opaque-TDB schema preservation
guarantee for arbitrary Samba versions.

An overlapping account is refused without target changes. SIGKILL immediately
after a real native addition leaves the private interrupted copy without a ready
marker. Original sealed source/configuration/protected test-file hashes remain
unchanged. There is no server login/share test, installed-release upgrade, real
reboot/power-loss evidence, cross-host SID translation, or reliability percentage
for this engine. See [full regression](validation/sam-candidate-merge-regression.json).
