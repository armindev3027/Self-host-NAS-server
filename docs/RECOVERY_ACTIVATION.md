# Recovery activation assessment

This is an inspection of the combined backup/account/ownership/credential chain.
It does not publish shares, open a private root gate, modify the main passdb or
start a service. A successful private preparation alone is not sufficient to
activate a recovered account.

## What is checked

Run locally as Linux root with all operation journals in the same NAS state
directory. Samba must already be deliberately stopped, and no operation may be
running or awaiting interruption review. The assessment invokes the existing
staging, account, ownership and private credential verifiers. It checks that all
private homes and credentials map to exactly the same source accounts and current
target names, UIDs and GIDs. A target name already used by a main Samba account or
share is refused.

The complete check is repeated and compared, including source receipts/inventory,
private journal/ready-marker hashes, mappings, local account-provider policy, main
Samba inventory/configuration and operation history. A late change cannot receive
a stable matching-input report. Recovered data, ownership, source staging and the
private preparation journals remain unchanged. Existing operation-history reads
may record an abandoned worker as interrupted.

```sh
sudo /opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/recovery_activation.py \
  /mnt/usb/Recovered \
  /var/lib/selfhost-nas/recovery-accounts/ACCOUNT_OPERATION_ID.json \
  /var/lib/selfhost-nas/recoveries/OWNERSHIP_JOURNAL_ID.ownership.json \
  prepared-credentials
```

There is no `--prepare`, publication command or executable proposal token. A
completed inspection with blockers returns JSON with `assessment_completed=true`,
`verified_inputs_match=true`, `activation_eligible=false`, `activation_authorized=false`
and `access_enabled=false`, and exits **2**. An inspection that cannot confirm the
inputs returns `assessment_completed=false` and exits **1**. Argument errors can
also exit 2 without a completed report, so automation must inspect the JSON and
must never treat an exit status as activation permission. `--help` is not a check.

## Explicit activation blockers

Current format-1 identity backups include portable credential fields, but not
verified logon-hour/workstation restrictions or all expiry/security policies.
Activation cannot claim to preserve those restrictions. Adding an arbitrary
`complete` flag to old metadata does not establish policy capture and does not
remove this blocker. New format-2 snapshots have a [structured native policy
capture](SAMBA_POLICY.md). If the private bundle has no supported successful
restoration proof, it receives `private_credential_policies_not_restored`.
[Private policy restoration](PRIVATE_POLICY_RESTORE.md) now creates such a bound
proof for new format-2 preparations. Inspection removes only that policy blocker;
it retains ancestor/publication/unhandled-share gates and never grants activation
permission. Recording restrictions alone is not evidence of applying them.

Private copies also retain their closed root gate. Reviewed publication paths and
ancestor access, plus a durable main-passdb/share/service publication transaction
with interruption recovery, are still required. Extra source shares are listed
as unhandled and require separate mapping/policy review. The assessment states
these missing steps even when all existing preparations match.

This report is not a lock held for a later action, a signature against a malicious
root operator, a complete-host recovery certificate or permission to reset unknown
account restrictions. Live publication remains unimplemented.

## Evidence and release scope

The [native Debian source-tree proof](validation/activation-assessment-debian12.json)
uses earlier real encrypted staging and six fresh locked accounts across two
independent mappings. A matching three-account file/credential chain reports
explicit blockers. An independently verified copy with other account IDs is
refused, as is assessment during an active operation. Data, private credentials,
journals, main Samba credentials/configuration and the private live root stay
unchanged by inspection. No network access is enabled.

The [regression summary](validation/activation-assessment-regression.json) records
the current full root and ordinary-user runs. This assessment has source-tree
native evidence; the installed releases still have the preceding 140-file/
165-selected-case revision. Installed coverage is prepared to include this module
and CLI in the next release. The earlier 48-hour profile retains its older source
scope. No production NAS/phone data was contacted and no reliability percentage
is inferred.
