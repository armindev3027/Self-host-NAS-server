# Native account-policy capture

New encrypted-backup identity snapshots use format 2. They include the existing
portable NT credential records and structured native Samba policies. Format 1
remains readable for private data/account/credential recovery; extra metadata
flags or automatic adoption cannot make its missing policies complete.
Format-2 snapshots require the updated reader; the preceding installed release
does not understand that new identity format. Existing format-1 data stays readable
by the updated code, and this follow-up does not rewrite old backups.

The distribution `python3-samba` package reads the standalone native tdbsam
database through Samba's own getters. The installer now explicitly installs that
package; the backend virtual environment does not need Samba bindings from pip.

The capture records the supported ten global policy keys, including password age,
length/history and bad-attempt lockout/reset/duration. Per-account fields include
account-control bits, workstation restrictions, the standard 168-hour / 21-byte
logon bitmap, kickoff/logoff and password timestamps, bad-password/logon counters
and timestamps, and password history bytes. Signed bitmap bytes are normalized
without losing restrictions. Unknown keys, missing fields, unsupported layouts,
invalid types/ranges and oversized records cause refusal.

Native NT hashes and password generation times must match the expected portable
export, received privately over stdin rather than command arguments. Native
policies are read twice; the caller rechecks the portable export and source
configuration. Loading a format-2 snapshot additionally cross-checks the policy
password timestamp against its portable credential record.

The helper contains no account/policy update calls. Failed native capture blocks
the new identity backup rather than silently omitting policies or falling back to
format 1. The structured document is validated before entering encrypted backup
metadata. Public preview filtering removes `_samba_snapshot`; no policy records
are added to public previews. Backend errors never echo expected credentials or
native diagnostics.

NT hashes and password history are authentication secrets. They use the private
pipeline and the existing root-private staging used by encrypted backup. Helper
JSON is for that private caller, not a public report or ordinary console export.
Plaintext memory, OS disk and swap are not encrypted or guaranteed zeroized here.

## Capture is not restoration or activation

The original capture-only revision kept private policy restoration false.
[Private policy restoration](PRIVATE_POLICY_RESTORE.md) now applies and verifies
format-2 policies before sealing a new bundle. Only the bound successful proof
can report `account_policies_restored=true`. Legacy snapshots and older
portable-only bundles retain the missing/unrestored-policy blockers. Capture
alone, arbitrary flags and successful private restoration never authorize access.

This is not full SAM/SID/group/session migration or a claim to restore all original
domain, script/profile or shared ACL behavior. Reviewed ancestor access and a
durable interruption-safe live publication transaction remain open. Production
NAS and phone data were not contacted or upgraded.
All original global smb.conf access filters and dynamically included server
configuration are outside this account-policy capture; publication must also
review that source-profile compatibility rather than infer it from account data.

## Evidence and references

The owned [Debian](validation/samba-policy-debian12.json) and
[Ubuntu](validation/samba-policy-ubuntu.json) proofs modify only a disposable
credential database clone: workstation, logon bitmap, kickoff time, bad-password
count, global minimum password length, maximum age and lockout threshold. Actual
capture preserves these values, repeats stably and leaves clone passdb bytes
unchanged. Main credentials/configuration and the protected original are checked.

Both OSes run policy tests and the real format-2 encrypted Restic roundtrip using
the installed Python runtime/distribution Restic. Pytest mount/service fixtures
are simulated, separate from the actual SDK probe. The
[regression summary](validation/samba-policy-regression.json) records full suites,
source fingerprints and limits. This is source-tree evidence; installed
application releases have not been upgraded with the feature.

Global CLI policies and logon-hours reset are described in the
[official Samba pdbedit manual](https://www.samba.org/samba/docs/current/man-html/pdbedit.8.html).
Field types/read behavior were checked against the actual distribution bindings
on both owned VMs. No reliability percentage, new long-duration profile or
physical power-loss result is inferred.
