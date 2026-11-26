# Private native-policy restoration

Format-2 private credential preparation now applies and verifies the captured
native account policies before sealing its new bundle. This is still a closed
private preparation: no main passdb/config/share publication, ancestor permission
change or server start occurs.

## Guarded target and private payload

The preparer accepts a fresh root-private bundle under the NAS state directory.
Before the first global policy command, and throughout processing, it validates
the pinned root gate, canonical private parents, generated config bytes, file
ownership/types/links and absence of a ready marker. The generated configuration
contains no shares and keeps all private/state/cache/runtime paths inside the
bundle. Existing sealed bundles and arbitrary/main configurations are refused.

The source policy account keys are remapped to the confirmed target names/UIDs
already bound to the staged receipt/account journal. Global values are set only
through the private config; unsigned CLI values preserve captured -1 sentinels.
A sealed anonymous memfd carries mapped policies and expected NT/password
generation records to isolated system Python. No portable import file or secret
command argument is introduced. Payload shape/size and native account bindings
are checked before native user updates.

Samba's distribution bindings apply workstation restrictions, standard logon
bitmap, writable timestamps, account controls, counters and password history.
The supported read-only `pass_must_change_time` is derived from native state:
it is never silently skipped in verification. If it cannot match the captured
value, the preparation fails instead of claiming preservation.

All captured global and per-account values are read twice and compared exactly.
The parent then starts another fresh process in verify-only mode. Both structured
confirmations must match the expected fingerprint, including JSON types. Portable
NT/LM-disabled/flag/LCT values are also re-exported and checked after restoration.

## Durable proof and inspection

Only after successful readback does the parent write `policy-restored.json`, sync
and hash the complete private tree, record the proof in the operation-linked job
and write a format-2 ready marker. The policy proof is bound to the exact expected
mapped policy fingerprint and covered by the bundle file manifest. Failed work
retains its closed private partial bundle without a valid completion claim.

Read-only credential inspection requires matching staging/account provenance,
successful operation/job, exact file inventory/hashes and the matching policy
proof in both file and job before reporting `account_policies_restored=true`.
It does not reopen the original sealed database through Samba tools. This is
evidence of the successful roundtrip plus unchanged bytes, not an authorization
to publish or a fresh server-enforcement audit after arbitrary OS changes.

Legacy format-1 bundles remain inspectable with policy restoration false. Existing
policy-incomplete bundles are not adopted or upgraded by changing a flag. A
format-2 source with an older portable-only bundle still cannot claim restored
policies. NT hashes/history remain authentication secrets; OS memory/disk/swap are
not encrypted or guaranteed zeroized by this feature.

## Evidence and remaining boundary

The owned [Debian](validation/policy-restore-debian12.json) and
[Ubuntu](validation/policy-restore-ubuntu.json) proofs build controlled format-2
staging from earlier real encrypted staging plus actual native policy capture.
The fixture receipt is recomputed; this is explicitly not claimed as a new
end-to-end encrypted-source backup. Each creates three fresh locked accounts,
prepares owner-only data and restores credentials/policies under new names/UIDs.
Workstation, hours, kickoff, counters, history and a disabled account are checked.
A separate disposable clone independently matches native SDK readback, preserving
the sealed original's hashes.

SIGKILL after an actual first private global-policy write leaves an unsealed
root-private partial bundle and requires review before later mutations. The
earlier good bundle still verifies without enabling access. Main credentials,
configuration, protected synthetic originals and private live-root modes remain
unchanged. This is process-loss evidence, not physical/VM power-loss coverage.

The [regression summary](validation/private-policy-regression.json) records the
full root/ordinary-user runs, native source fingerprints and limits. These are
source-tree proofs using installed Python runtimes/native Samba, not an upgrade
of the installed application release.

Activation assessment removes only the policy-restoration blocker for a proven
matching format-2 preparation. It retains reviewed ancestor-access, live
publication-transaction and unhandled-share gates. Full SAM/SID/group/session/ACL
and source-global/include compatibility, interruption-safe publication, complete
application/host recovery and independent/usability/hardware validation remain
separate. No reliability percentage or new long-duration profile is claimed.
