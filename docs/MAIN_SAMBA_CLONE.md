# Stopped main-Samba clone and private recovery candidate

`main_samba_clone.preview/prepare/verify` read and copy the actual stopped native
main Samba context to a new private, sealed bundle. `recovery_candidate` can now
use `baseline={"main_clone": "the-verified-name"}` alongside an existing verified
recovery selection. The resulting union is still private: `destination_is_main`
and all access/activation flags remain false. No main files or shares are
published by either service.

## Source contract

The managed `smbd.service` must be definitely inactive/failed; unknown/active
state fails. Only local files/systemd UNIX providers, standalone native `tdbsam`,
canonical paths, root-owned regular source files without extra links/xattrs and
supported native account layouts are accepted. Includes and registry-backed
configuration are refused. Paths containing Samba substitutions/delimiters fail.
The resolved private directory must match the configured managed SAM path.

The copied context contains `passdb.tdb`, sibling `secrets.tdb`, state-directory
`account_policy.tdb`, and an audit copy of the original Samba configuration.
Sensitive source database files must already be mode 0600. Source directories
may have the distribution's root-owned 0755 mode but must not be writable by
group/others; their metadata is bound to the source fingerprint. They are not
normalized or chmodded. New private clone directories/files are 0700/0600. The
separate live file publisher retains its stricter contract; successful copying
does not authorize changing source-directory permissions or publishing a SAM.

The native role, backend, NetBIOS name, workgroup and logon home/path/drive/script
defaults are resolved with `testparm`. Generated isolated configuration preserves
the supported canonical identity labels. Its effective logon/profile defaults
must agree with the original; custom differences require review. Other original
global/share settings are retained only as an audit copy and source fingerprint,
not promoted into the isolated configuration. Full live compatibility remains
explicitly unverified.

An actual Ubuntu fixture exposed a long Samba server label
(`NAS-DISPOSABLE-LAB`) stored under that exact secrets key. The profile now
preserves ASCII server labels up to 63 characters without truncation/renaming;
workgroup labels remain limited to 15. Exact native SID/record/image checks still
apply. This is preservation of observed Samba state, not a guarantee of legacy
NetBIOS wire compatibility for long names.

This assumes the supported managed Samba writer is stopped and NAS operation
coordination is held. It cannot exclude an unrelated root process modifying
files. Source byte/metadata/provider checks repeat before completion and during
verification; independent changes refuse success rather than being overwritten.

## Private proof and operation binding

The source's three database images are read/copied, never opened through native
Samba by the product clone service. Two fresh distribution-Python SDK processes
open only the generated private clone. Their complete supported account/policy/
SID snapshots and current UNIX name/UID/GID/group/home/shell bindings must agree.
Existing UNIX users may have normal login shells; they are preserved, not changed
into the new locked recovery-account profile. The native module still refuses
unsupported/custom SAM group layouts.

After both SDK reads, the cloned database/secrets/policy image bytes must still
equal their original hashes. An SDK upgrade/default write to those images causes
refusal rather than silently rewriting the baseline. The original context must
also remain identical. Source files are bounded to 16 MiB each, and the capacity
guard reserves 96 MiB beyond the configured free-space margin.

`main-native.json` contains sensitive credentials/history and stays mode 0600
behind the root gate. `main-clone-ready.json` binds the source fingerprint and
private manifest to a completed storage job/operation. Read-only verification
checks unchanged clone bytes/metadata, current source and current UNIX bindings;
it does not reopen a sealed bundle through Samba. A changed source intentionally
invalidates use of the clone as a current main baseline. Partial paths cannot be
reused and interrupted operations require review.

The private candidate pipeline verifies this main-clone baseline, captures only
another fresh copy, checks its full snapshot against the sealed baseline, and
merges the separately verified restored identities. It preserves original
NetBIOS/workgroup context for destination capture/merge/fresh readback. Incoming
accounts must have compatible global policies and distinct names/numeric IDs.
Existing main UNIX bindings are preserved and checked without applying the new
recovery-user lock requirements to existing users. The public field
`baseline_is_main_clone=true` distinguishes this proof from two recovered bundles;
it grants no permission to activate the output.

## Native evidence and remaining work

[Debian](validation/main-recovery-candidate-debian12.json) and
[Ubuntu](validation/main-recovery-candidate-ubuntu.json) proofs use the owned VM's
real main SAM paths. Fixture setup deliberately seeds synthetic main accounts
and compatible policy settings while Samba is stopped, then restores the exact
pre-fixture managed images in cleanup. The product path only reads/copies that
populated source. Three newly recovered identities are merged into a private
candidate; fresh SDK verification checks the complete old/new union and current
identity bindings. Actual SIGKILL after the candidate marker but before job/
operation completion is refused and requires review. The earlier completed
candidate remains valid within the unchanged fixture context.

The recovery preparation extends earlier encrypted staging with controlled
format-2 native policy metadata, not a new encrypted-source full-host recovery.
The two native OS proofs are source-tree executions using installed runtimes.
The direct [Debian clone](validation/main-samba-clone-debian12.json) and
[Ubuntu clone](validation/main-samba-clone-ubuntu.json) proofs also test image
identity, changed-clone refusal, sealed mutator refusal and process loss after
private passdb copy. See [final regression](validation/main-recovery-regression.json).

Reviewed physical data/ancestor/share paths, actual main-file publication and
service activation/rollback, complete application/host recovery, the installed
candidate and its final workload/fault matrix remain open. This is not an
installed upgrade, SMB login/share-access test, physical/VM power-loss proof for
this new flow, independent audit, novice-user/hardware acceptance or a reliability
percentage. The production NAS/phone library is untouched.
