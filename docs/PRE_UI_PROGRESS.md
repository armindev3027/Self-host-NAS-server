# Core work before dashboard redesign

Latest checkpoint: the pipeline now supports a verified stopped-main-SAM clone
as its private candidate baseline, with original context/UNIX bindings retained.
No main-file/share publication or access activation is authorized. Earlier
engine checkpoints retain their narrower historical scope.
Live recovery publication remains blocked; older counts and installed-release
fingerprints below describe their own historical revisions.

All work uses source code, read-only test mounts or explicitly owned disposable fixtures. The production NAS and phone library have not been contacted or deployed to. These results are evidence for bounded cases, not a statistical reliability percentage.

## Completed safeguards and observed cases

- [x] Unprivileged network gateway, credential-checked local administrative boundary, private Caddy admin socket and actual sandbox/peer-UID checks.
- [x] Native first-owner installation-code pairing, including an actual browser flow and code reuse/storage safeguards.
- [x] Restic encrypted independent-disk backup/staged recovery, saved-key/password safeguards and actual API/browser roundtrip.
- [x] Distribution Restic 0.14 compatibility: authenticated resolution of shortened snapshot IDs; actual Debian encryption/recovery tests.
- [x] Recoverable settings/proxy/Hub/mount-guard/Samba registry/timer publication; reload failure rollback and preservation/refusal of custom settings.
- [x] Actual hard VM power cuts through release swaps, storage-role publication and settings/proxy publication; interrupted work remains visible and requires review.
- [x] Managed-writer quiescence, actual SMB stop/resume mirror, checksum comparison, completed-generation artifact binding and unverified-container refusal.
- [x] Pinned FileBrowser deployment, actual offline owner recovery/login, runtime UID writes, stopped SQLite integrity, recovery into fresh volumes and separate web-account permissions.
- [x] LAN/web partial outcomes are explicit. An owner web recovery requires separate acknowledgement that the upstream CLI resets two-factor authentication.
- [x] New private-folder owner-only permissions, system-identity refusal, checked folder grants and preservation of existing directories/share policies. Last-account removal closes the direct share; account deletion cuts existing SMB sessions as well as new logins, verified by real clients.
- [x] Deterministic folder pagination beyond the first 200 entries and rejection of stale directory pages.
- [x] Bounded dependency-download retry, real package/build preparation failures with previous release preservation, and refusal of an unrelated control listener.
- [x] Ubuntu and low-RAM Debian native upgrades; independent management when the live disk is missing; original hashes retained.

## Final verification for this pass

- [x] Fresh application/bootstrap fixture: first-owner pairing, selected LAN credentials, one-disk scheduling and verified import passed; original VM snapshot and private-file hashes restored.
- [x] Permanent administrative identity capabilities verified with no temporary override; gateway retains zero effective capabilities.
- [x] Final source fingerprints match all 130 selected production files on Ubuntu and Debian. Both native installations and real reboots passed; affected SMB, encrypted recovery, gateway boundaries and browser navigation were rechecked. Root suite: 310 passed; ordinary-user suite: 307 passed / 3 explicitly explained skips.

## Boundaries before production trust

A visual redesign may proceed on disposable fixtures after the final checks above. A trusted production release still needs real-server read-only inventory, audit of legacy private-folder/parent permissions, a verified independent backup and restoration proof, plus deliberate deployment review. No current result establishes the safety of the existing phone library.

The local worker is still broad and root-privileged. Automatic resizing/merging of populated partitions, arbitrary hardware/filesystems/older CPUs/ARM, universal quotas and control of unrelated writers, cross-version photo-library migration, all external-account/container transactions and physical controller/cache failures are not demonstrated. Complete mobile/accessibility/repair workflows and the broader installation matrix remain separate release gates. Unsupported cases must be refused or reviewed rather than guessed.

## Follow-up hardening after this checkpoint

The scheduled-mirror path now binds snapshots to their exact run ID, verifies those exact artifacts instead of timestamp order, and defers retention until successful completion while pinning the current run. See [scheduled mirror policy](SCHEDULED_BACKUP.md) and the follow-up container evidence. The refreshed VM fingerprints now match the current revision on both operating systems; native fault rounds, actual SMB mirror, reboot and browser checks passed.

## High-trust release target

A passing count is not a confidence percentage. Before a high-trust release, require zero unexplained failures in the supported-host fault matrix, a successful independent backup and application recovery drill, a multi-day realistic soak with bounded resources, and clear user-visible outcomes for interruption, refusal and partial changes. Installation/repair/backup flows must be tested with inexperienced users. Independent security review and hardware/real-server validation remain separate gates. Unsupported layouts must be refused before destructive changes.

The CI workflow now includes the complete root container suite with a disposable 8 MiB full-disk fixture and a read-only repository mount. It has been exercised locally; no GitHub workflow run is claimed.

Follow-up result: full Linux root suite **321 passed / 0 skipped**; ordinary-user suite **318 passed / 3 explained skips**. Repeated-copy fault evidence is in [mirror-repeated-cycles.json](validation/mirror-repeated-cycles.json). The native recheck has now passed; see [native-follow-up.json](validation/native-follow-up.json).

## Native and user-flow follow-up completed

- [x] Current native releases on Ubuntu and Debian: 130 selected production files match; reboot and boundary checks pass.
- [x] Native repeated-copy fault rounds: 96 successful real-copy cycles across both OSes; prior snapshots retained on injected failures.
- [x] Fifteen request-safety unit tests, typecheck/build and native Node tests; uncertain mutation outcomes never auto-retry.
- [x] Actual accepted-backup response loss: visible guidance, closed confirmation, stale preview discarded, passphrase cleared and one submission only.
- [x] Emulated 390-pixel touch navigation/error guidance in Persian and English without page overflow.
- [x] Three-minute authenticated read workload per VM: 1,171 requests, no failures or management process restarts, source sample hashes retained.
- [ ] Realistic full-system/large-library load, independent security review, novice-user full installation/recovery assessment and later real-server/hardware validation remain distinct gates beyond the completed selected periodic regression profile.

## Extended pass and actual multi-day run

- [x] Operation-journal clock rollback/equal-time defect reproduced in six failures, fixed and regression-tested. Current full Linux suite: 327 passed / 0 skipped; ordinary-user suite: 324 passed / 3 explained skips.
- [x] Updated native installations/source fingerprints, reboot/boundary checks and two 23-test mirror/clock rounds per OS.
- [x] Hard VM power cut during active encrypted-pack writing: generated 256 MiB source retained; incomplete backup refused; fresh backup and staged recovery passed.
- [x] Real concurrent backup submissions and late replay: exclusion, overwrite refusal and continued repository verification.
- [x] Automated owner review/repair confirmation in Persian and English; cancellation preserves the block; review keeps the prior operation interrupted and does not start writers.
- [x] Ten-minute authenticated read workload per VM: 3,821 successful reads without HTTP errors or management process restarts.
- [x] The guarded 48-hour periodic Docker backup/recovery profile completed: 192 rounds, 50 selected cases per round, 9,600 successful executions. All round logs/source hashes and the clean container exit were verified; earlier interrupted runs are excluded.

Result check: `.venv\Scripts\python.exe scripts/lab_soak.py status`. The current profile completed and its container has stopped; the computer need not stay on for this finished job. The profile is capped at one CPU/2 GiB, has no network and writes only synthetic temporary data plus its owned lab artifacts. Changing data-layer source files invalidates its revision-specific result. Independent security review, an actual novice-user study and later production/hardware validation remain separate release gates.

The user-requested shutdown stopped the previous profile after 14 rounds / 588 successful test executions; those bounded results are archived separately. On resumption, a fresh 48-hour run was started with unchanged data-layer source hashes. Its rounds are not combined with the interrupted run. See the latest checkpoint for current progress.

The resumed long-run profile was subsequently found discontinuous (approximately 9.33 hours of wall/active-clock divergence). Eleven successful rounds remain valid bounded results, not a 48-hour pass. A tested clock-continuity guard now interrupts on divergence greater than 120 seconds, including across test execution and idle waits. The fresh profile includes eight guard cases and does not merge earlier runs; refer to [the continuity correction](validation/soak-continuity-guard.json) and the latest checkpoint.

After continuity-harness hardening, the complete Linux suite passed 335 tests with no skips; the ordinary-user run passed 332 with the same three explicitly explained skips. The first fresh guarded round passed 50 tests. That checkpoint preceded completion. The guarded profile has now passed all 192 required rounds; see [soak-final.json](validation/soak-final.json).

## Periodic endurance profile closed

Final verification on 2026-11-26 confirmed `succeeded` / `complete`, 48 hours of matching active/wall time, 192 sequential round logs, 9,600 successful executions of the same 50 selected tests, 104 matching source hashes and exit code 0 without OOM. No test container remains running for this profile. The recorded finish was 2026-11-25 at 12:21:59 Asia/Tehran. This closes the selected periodic endurance gate, not the remaining security/usability/hardware gates or an overall 99% claim.

## Concurrent-user integration follow-up

- [x] Three real simultaneous SMB users: uploads/downloads, shared renames/deletes, private ACL and parent-alias isolation, actual mirror pause/refusal/resume, and 39 final source hashes.
- [x] All 36 backup-point workload files recovered on the second VM into a fresh private directory with matching hashes; live host configuration was not activated.
- [x] Same-version FileBrowser recovered into fresh volumes after removal of its source container; three password accounts authenticated and owner file contents matched.
- [ ] Complete new-host activation remains: production account/share activation, storage identity remapping, session review/rotation and verified application activation need their own implementation and acceptance tests. The account proof below closes only the stated portable-credential and isolated-UID checks.

See [mixed-workload-follow-up.json](validation/mixed-workload-follow-up.json). A heavy Immich rerun was omitted because current host free space is below that harness's 25 GiB guard. No real NAS or phone library was accessed.

## Portable Samba identity follow-up

- [x] Encrypted backups carry the supported standalone Samba credential snapshot; public API previews omit its authentication secrets.
- [x] Recovery receipt and read-only CLI reject changed/private-metadata violations and existing Linux user/group conflicts. Original numeric IDs and privileged groups are not automatically granted.
- [x] Three native password accounts recovered on the second VM with fresh UIDs: same-password logins, file hashes and private-file isolation passed; existing target accounts and the main Samba configuration/passdb stayed unchanged.
- [ ] Production recovery activation and broader share/storage/session migration remain open. The native account proof activates only an isolated test instance; the LAN account CLI previews only.

Evidence: [Samba identity recovery](validation/samba-identity-recovery.json), [encrypted backup behavior](ENCRYPTED_BACKUP.md). These data-layer changes postdate the completed 48-hour profile: that profile remains valid for its recorded earlier revision and is not a 48-hour result for the new identity code.

The complete new regression pass is **356 passed / 0 skipped** as root and
**355 passed / 1 explained skip** as UID 1000. Both include the bounded full-disk
and read-only-repository fixtures. The skip requires an actual root-owned pairing
installation file and is covered by the root/native runs. An initial launcher
error made `/var/tmp` read-only for executable test shims; supplying a bounded
writable tmpfs fixed the fixture, and both complete suites were rerun. See
[regression evidence](validation/samba-identity-regression.json).

The [new native release checks](validation/samba-identity-native.json) match 132
selected installed files per OS. Ubuntu and Debian passed installation, native
frontend tests, privilege-boundary checks and actual reboots. Debian's Restic
0.14 passed all 22 current encrypted-backup compatibility cases. File-only test
fixtures were isolated from native Samba configuration before the final reruns.
Both owned VMs are now powered off; no reliability job requires them to stay on.

## Mapped data recovery follow-up

- [x] Every staged file is rehashed before planning logical dataset copies, including control metadata that is not installed. Unlisted/missing/changed files and unsafe links, permissions and paths are refused.
- [x] Explicit mappings select fresh destination folders. Existing folders, protected data, filesystem aliases, changed UUIDs, active writers and insufficient combined filesystem capacity block the proposal.
- [x] Production copy code reuses the global operation lock and verified transfer guards. Private group journals distinguish copying, unconfirmed partial results and fully verified data copies. No automatic retry, account changes or live activation.
- [x] Native source-tree CLI copied 101 dataset files from the earlier real encrypted cross-host staging. A separate three-dataset fixture exercised the common OS reserve, and SIGKILL after the first actual copy left a nonverified journal with subsequent mutations blocked pending review.
- [x] A late change to the first dataset during verification of the last was reproduced, fixed with a final cross-dataset stability check, and covered in the 28-case recovery test suite.
- [x] This code has now been installed and checked on both native VMs; 134 selected production files per OS match the workspace. The 48-hour profile retains its earlier revision scope.
- [ ] General file-specific/shared ACL reconstruction, account and application/database/session activation, complete host switching and novice-user recovery UI remain open. The normalized private-home preparation below addresses only its explicitly supported policy.

See [workflow and boundaries](HOST_DATA_RECOVERY.md) and [native evidence](validation/host-data-recovery.json). Only synthetic owned-VM data was used; the production NAS and phone library were not contacted. The owned Debian VM was shut down after the proof.

After the final cross-dataset fix, both complete suites were rerun: **384 passed /
0 skipped** as root, **383 passed / 1 explained skip** as UID 1000. The new native
source-tree proof was also rerun successfully. [Regression evidence](validation/host-data-regression.json)
records source/log fingerprints and confirms both owned VMs are powered off.

## Installed data recovery release follow-up

- [x] Updated native installations, public asset/frontend checks, privilege boundaries and actual post-update reboots pass on Ubuntu and Debian.
- [x] All 68 installed recovery/identity/encryption cases pass per OS with no skips. Capacity fixtures now exercise the actual OS-disk reserve and Docker tmpfs layouts correctly.
- [x] The actual installed Debian CLI repeats the 101-file staged recovery, corruption/existing-target refusal, three-dataset copy and abrupt-process-death/review-gate proof. The installed production hashes match the workspace.
- [x] Complete Docker suites rerun after the fixture adjustment: 384 passed / 0 skipped as root, 383 passed / 1 explained pairing-fixture skip as UID 1000.
- [x] Both owned VMs are powered off. Three GiB of reproducible, unattached raw image-conversion cache was reclaimed after verifying the retained archive checksum; no registered VM disk was removed.

Current evidence: [installed release summary](validation/host-data-installed-release.json) and [installed CLI proof](validation/host-data-recovery-installed.json). This supersedes the earlier source-tree-only installation limitation, not the remaining account/ACL/application/session/complete-host activation gates or the revision-specific scope of the earlier 48-hour profile. The production NAS and phone data remain untouched.

## Normalized private-home ownership preparation

- [x] Explicit source-to-target account bindings use current Linux UID/GID values. Locked nologin accounts with an own-name primary group are required; UID 1000, system identities, privileged supplementary groups, duplicate target UIDs and ambiguous private policies are refused.
- [x] A fresh CloudData copy is prepared behind a root-owned 0700 gate. Supported private homes become owner-only (0700 directories / 0600 files); inherited ACLs/attributes are stripped. Other content stays root-private. Existing accounts, staging and live settings are not changed, and access is not enabled.
- [x] Real three-account Debian probes verify different source/destination UIDs, owner read/write, cross-user read/write denial, inherited default-ACL removal, repeat refusal and SIGKILL during chown. Temporary test bind/traversal grants were removed/reclosed; the actual private live root was not relaxed.
- [x] The installed backend/CLI repeat the native proof. Both OS releases match 136 selected production files; all 92 installed recovery/identity/encryption cases per OS pass with no skips. Frontend, privilege-boundary and post-update reboot checks pass.
- [x] Complete regression: 408 passed / 0 skipped as root; 402 passed / 6 explained skips as UID 1000 (five actual-chown cases and one root-owned pairing fixture). All skipped cases run in the root/native coverage. Both owned VMs are powered off.
- [ ] Arbitrary original ownership/ACL restoration, credential activation, usable-ancestor selection and live share/app/database/session publication remain separate work. Fresh locked account reservation is covered below; these steps do not complete full-host recovery.

See [private ownership workflow](RECOVERY_OWNERSHIP.md), [installed native proof](validation/recovery-ownership-native.json) and [regression/release summary](validation/recovery-ownership-regression.json). The production NAS and phone library were not accessed. The earlier 48-hour profile remains evidence for its recorded previous revision.

## Fresh locked recovery accounts

- [x] Explicit fresh names and UID/GID pairs are reserved before OS changes. Existing users/groups/Samba credentials, saved IDs, declared primary GIDs, reserved IDs and subordinate-ID owners/ranges are excluded or refused. Local provider and reviewed native Samba state are required; missing config cannot skip old-credential checks.
- [x] New accounts have locked Unix passwords, nologin shells, no home creation, own primary groups, no supplementary memberships or subordinate delegation. Credentials are not imported and shares/services are not activated. Errors retain partial identities and reserved IDs; no deletion, adoption or automatic retry.
- [x] The installed Debian proof creates three accounts and composes them with private ownership preparation. SIGKILL after the first real useradd leaves planned IDs reserved and subsequent mutations blocked pending review. Warm reboot preserves locks, IDs, reservations and private ownership; no new Samba credentials appear.
- [x] Final suites: 432 passed / 0 skipped as root; 426 passed / 6 explained skips as UID 1000. Both OSes pass all 116 installed recovery cases without skips, frontend/privilege-boundary/reboot checks, and 138 selected production files match current code. Both owned VMs are powered off.
- [ ] Samba credential activation, reviewed share publication/ancestor access, general original ACLs, app/database/session recovery and complete host switching remain open. Historical/unrelated UID entitlements and provisioners need separate review; the new ledger is not a global OS entitlement audit.

See [account reservation workflow](RECOVERY_ACCOUNTS.md), [installed native proof](validation/recovery-accounts-native.json) and [release/regression summary](validation/recovery-accounts-regression.json). Production NAS and phone data were untouched. No overall reliability percentage or new 48-hour result is claimed.

## Private Samba credential preparation

- [x] A successful account journal is bound to the exact staged backup receipt. Explicit fresh target identities and their current locked-account properties are rechecked before preparing credentials.
- [x] Saved portable credentials are imported through a sealed anonymous memory file into a new root-private Samba database. Export verification checks exact users, UIDs, NT hashes, flags and last-change values. No portable credential import file is written to disk; no main passdb, share, configuration or daemon is changed by this step.
- [x] Read-only verification checks the complete private bundle, journal/operation provenance and backup/account bindings. Partial preparation stays private without a ready marker; interrupted mutations require review.
- [x] Actual installed Ubuntu and Debian proofs each authenticate three mapped accounts with their previous passwords against a disposable database clone, reject a wrong password, and enforce private-home isolation. SIGKILL after actual private import and post-reboot integrity checks pass. The original main credentials and configuration remain unchanged.
- [x] Final regression: 455 passed / 0 skipped as root; 449 passed / 6 explained skips as UID 1000. Each OS passes all 139 installed recovery cases without skips; 140 selected production files match the workspace. Frontend, privilege-boundary and real reboot checks pass. Both owned VMs are powered off.
- [ ] Live main-passdb/config/share publication, reviewed ancestor access, general ACLs and complete app/database/session/host activation remain open. Portable credential fields do not restore all account policies or SID/group mappings. This is not an activation authorization.

See [credential workflow and limits](RECOVERY_CREDENTIALS.md), [Ubuntu proof](validation/recovery-credentials-ubuntu-native.json), [Debian proof](validation/recovery-credentials-native.json) and [regression summary](validation/recovery-credentials-regression.json). Only owned synthetic environments were used; production NAS and phone data remain untouched. The older 48-hour profile does not cover this revision. Checksum-verified unattached download caches were reclaimed; registered VM disks and snapshots were retained.

## Reverification before any private-share activation

- [x] New ownership preparations bind the exact backup receipt, complete target identities, parent filesystem, workspace device/inode and final inventory in the private operation journal.
- [x] A separate inspection CLI rehashes staging/copies, compares all files/directories and verifies current identities, ownership, modes, attributes, links and successful operation provenance. Late changes and older journals lacking these bindings are refused; no journal is silently adopted or upgraded.
- [x] Both native source-tree proofs use three real locked accounts and earlier encrypted staging. File hashes, metadata and the journal stay unchanged during inspection. Permission changes are refused even after the old mode is restored; the live private root and main Samba settings/credentials stay unchanged. Inspection passes again after a real reboot on each OS.
- [x] Full current regression: 481 passed / 0 skipped as root; 449 passed / 32 explained skips as UID 1000 (31 actual-root chown/verification cases and one root-owned pairing fixture). Root coverage runs every skipped case; actual account integration is additionally exercised in both native proofs. Both owned VMs are powered off.
- [x] Installed-release validation is completed in the follow-up below. The initial source-only report and prior 139-case results retain their historical revision scope.
- [ ] Compose verified ownership and private credentials into a reviewed live publication transaction, preserve/refuse unsupported account policies, test interruption/recovery of publication and complete application/session/host restoration before declaring full recovery ready.

See [reverification workflow](RECOVERY_OWNERSHIP.md#rechecking-a-closed-private-copy) and [current evidence](validation/ownership-verification-regression.json). This inspection never enables access or authorizes activation. Production NAS/phone data were untouched. No new 48-hour result or overall reliability probability is claimed.

## Installed ownership verifier follow-up

- [x] The normal installer updates both owned native VMs. Host Node builds, all 15 frontend request-safety tests and generated asset HTTP checks pass on both OSes. No dashboard redesign was made.
- [x] All 165 installed recovery/identity/encryption/ownership/account/credential tests pass per OS, with zero failures, errors or skips. The actual installed backend/CLI also prepares and verifies three-account private copies and refuses permission changes without touching source data, the main credentials/configuration or the private live root.
- [x] Both updated releases pass the administrative/network privilege-boundary checks. Each actual reboot is followed by API/service/protected-file checks and installed-code verification of ownership copies created both before and after the update, plus the earlier private credential bundle. No recovered account is inserted in the main Samba passdb.
- [x] Each OS matches 140 selected production files against the current workspace. Both owned VMs are powered off. The previous full-container results (481 root passes; 449 ordinary-user passes / 32 explained skips) remain applicable to the unchanged product code/tests; this follow-up changed lab harnesses and documentation only.
- [ ] Live publication of reviewed shares/credentials, interruption-safe publication recovery, unsupported account-policy/ACL decisions and full application/session/host recovery remain open before declaring complete recovery ready. Independent security, novice-user and physical-hardware validation remain separate gates.

See [installed release evidence](validation/ownership-verification-installed-release.json), [Ubuntu installed CLI proof](validation/ownership-verification-ubuntu-installed.json) and [Debian installed CLI proof](validation/ownership-verification-debian12-installed.json). To retain test-disk headroom, only the checksum-verified registered disk of the historical failed-boot genericcloud VM was moved to a dedicated archive on drive M; no VM disk or snapshot was deleted and the two active labs' disks were not moved. Production NAS/phone data were not accessed. No new 48-hour run or 99% reliability probability is claimed.

## Combined activation assessment — activation remains closed

- [x] A root-local inspection composes the staging, successful account journal, ownership verifier and private credential verifier. Source identities and target names/UIDs/GIDs must agree exactly; conflicting main Samba account/share names are refused. Active operations or pending interruption reviews block inspection.
- [x] Repeated checks refuse changed input journals, mappings, staging, main Samba state, provider policy or operation history. Reports contain no credentials and no executable publication token; even matching inputs never authorize activation.
- [x] The native Debian source-tree proof uses six actual locked accounts across two mappings. A matching chain reports blockers; an independently valid ownership copy for other account IDs and an active-operation case are refused. Inspection leaves private data/credentials/journals and main configuration/credentials unchanged; no access is enabled.
- [x] Full current container regression passes: 500 tests / 0 skips as root; 468 passes / 32 explained skips as UID 1000 (31 actual-root cases and one root-owned pairing fixture). All 19 new assessment cases run in both profiles. These results are separate from the preceding installed 165-case native suites.
- [x] Structured native format-2 account-policy capture is implemented below. Legacy format-1 backups remain incomplete, and applying/verifying captured policies in the private database is still required before claiming live restrictions are preserved.
- [ ] Reviewed ancestor access and a durable main-passdb/share/service publication transaction with interruption recovery remain open. Extra source shares, complete application/session/host recovery and broader validation remain open as previously recorded.

See [assessment semantics and exit codes](RECOVERY_ACTIVATION.md) and [current evidence](validation/activation-assessment-regression.json). The installed 140-file/165-case revision is still the preceding release; the new assessment has not been installed there. Both owned VMs are powered off; production NAS and phone data remain untouched.

## Remaining work packages after live activation

These are five broad acceptance packages, not a probability score or a fixed
number of test/fix cycles. New failures may require fixes and relevant reruns.

1. Complete application/database/session/host recovery: verify original test data, accounts and application behavior on a recovered host.
2. Hard failure matrix: power/process loss, full/unavailable storage and disconnected media, with preserved originals and clear interruption outcomes.
3. A long-duration workload on the final candidate, tied to that exact code revision; the older soak is not substituted for this evidence.
4. Independent security review and closure of its material findings. The agent's own tests are not an independent audit.
5. Novice-user installation/recovery trials and supported real-hardware tests, resolving confusing choices and verifying safe defaults. Later dashboard changes require relevant workflow checks again.

Finishing these packages supports an evidence-based release decision within the
tested support scope; it does not establish that the system never makes a mistake
or measure a universal 99% reliability probability.

## Native policy capture for new encrypted backups

- [x] New identity snapshots use format 2 and include the supported native global account policies and per-account workstation/logon bitmap/kickoff/logoff/password timestamps, account controls, counters and password history. The installer explicitly includes `python3-samba`; the helper uses distribution bindings via isolated system Python.
- [x] Policy reads are tied to the exact NT credential/password generation over private stdin, read twice and checked against a repeated portable export/config hash. Serialized format-2 records also cross-check password-generation metadata. Missing/unknown/unsupported data fails rather than silently falling back to a policy-incomplete backup.
- [x] Actual Ubuntu and Debian source-tree proofs each capture three accounts from a disposable clone with real restrictions. Captured workstation, logon bitmap, kickoff, bad-password count and global age/length/lockout values remain exact and stable, with clone passdb bytes and main credentials/configuration/protected original unchanged. Both OSes pass the policy and real encrypted format-2 roundtrip selected cases without skips.
- [x] Private credential preparation/verification explicitly reports `account_policies_restored=false`. Activation distinguishes missing legacy metadata from captured-but-unrestored native policies; neither case enables access. Public backup previews retain the existing private-snapshot filter.
- [x] Final full regression passes: 534 / 0 skips as root; 502 / 32 explained skips as UID 1000 (31 actual-root cases and one root-owned pairing fixture). Each native OS passes all 32 selected policy/encrypted-roundtrip cases without failures or skips. The final runs include the additional serialized password-generation consistency check.
- [x] Private policy application and exact native roundtrip verification are completed in the follow-up below. Reviewed ancestor access, interruption-safe live publication and source-global/SAM/SID/group/ACL/session compatibility remain open.
- [ ] Install this new capture/assessment revision and validate the installed release. Existing installed 140-file/165-case reports retain their preceding revision scope; new format-2 identity metadata requires the updated reader.

See [scope and compatibility](SAMBA_POLICY.md), [Ubuntu proof](validation/samba-policy-ubuntu.json), [Debian proof](validation/samba-policy-debian12.json) and [full regression evidence](validation/samba-policy-regression.json). Both owned VMs are powered off. Production NAS and phone data remain untouched. These capture checks do not complete live activation, full recovery or a 99% reliability proof.

## Private policy restoration and verified readback

- [x] New format-2 credential preparation applies the mapped native global/user restrictions only inside a fresh private bundle. Canonical root-private parents/gate, exact generated config, safe inventory and absence of a ready marker are checked before global writes and throughout processing. Main/arbitrary/sealed configurations are refused.
- [x] Sealed anonymous input carries expected credentials/policies; native setters are followed by exact full policy readback and another fresh verify-only process. Portable NT/flag/LCT state is rechecked. Unsupported or mismatched restrictions fail without a valid completion marker; no silent defaulting or fallback occurs.
- [x] The format-2 ready marker requires a hashed policy proof bound to the expected mapped policies, a matching private job and successful operation. A flag alone, missing/changed proof or failed job cannot claim policy restoration. Legacy bundles keep their previous scope; no automatic upgrade/adoption occurs.
- [x] Real Ubuntu/Debian source-tree proofs use new names/UIDs and verify workstation/hours/kickoff/counters/history plus a disabled account, with fresh and independent clone readback. SIGKILL after one real private global write leaves private unsealed work and a review gate; the original good bundle stays verified and unchanged.
- [x] Final full regression: 557 passes / 0 skips as root; 509 passes / 48 explained skips as UID 1000 (31 prior root-only ownership cases, seven new private-gate cases, nine policy-preparation cases and one root-owned pairing fixture). Every skipped case runs in the root profile; actual native restoration is additionally checked on both OSes.
- [ ] Install and validate this capture/assessment/restoration revision. Existing 140-file/165-case installed-release evidence remains historical; current native proofs use source code and installed runtimes.
- [ ] Implement reviewed ancestor paths and a durable main-passdb/share/service publication transaction with interruption recovery. Extra shares, global source options/includes, broader identity/ACL/session semantics and complete application/host recovery remain open.

See [workflow and limits](PRIVATE_POLICY_RESTORE.md) and [current regression](validation/private-policy-regression.json). Policy completion removes only its own assessment blocker; all activation permission/access flags remain false. Both owned VMs are powered off. Production NAS and phone data were not touched; no new soak/physical-power-loss/99% reliability result is claimed.

## Credential/configuration transaction checkpoint — 2026-11-27

- [x] Explicit version-2 file publication pairs the binary SAM database with Samba settings and optional Hub configuration. Private bounded undo bytes are durable before replacement; existing uid/gid/mode metadata is preserved. Active/unknown Samba state and unsafe permissions/links/attributes are refused.
- [x] Recovery preflights all file images before restoring any, preserves independent edits, can finish after another process loss during rollback, and never starts data services. Interrupted operations still require review.
- [x] Actual Debian/Ubuntu proofs pass four SIGKILL boundaries and a second rollback interruption, using private valid SAM clones. The actual stdlib boot-style CLI works without application packages in an isolated mount namespace; main configuration, original sealed database and protected test-file hashes remain unchanged.
- [x] Activation now explicitly blocks missing/different target global account policies, preventing private policy restoration from implying permission to change existing users' restrictions.
- [x] Full regression: **579 passed / 0 skipped** as root; **531 passed / 48 explained skips** as UID 1000. All skipped root-only cases pass in the root suite. Both runs have one test-client dependency deprecation warning and no failures.
- [ ] Build and validate the semantic SAM candidate retaining existing and recovered accounts, including SID/global-policy/group/session compatibility; prepare reviewed ancestor/data paths; integrate the controller and service publication/recovery. The file engine alone does not complete these tasks or enable access.
- [ ] Deploy the updated standalone helper and application to disposable installations, then validate the installed revision. The historical 140-file/165-case installed release has not been upgraded in this pass.

See [transaction contract and limits](CREDENTIAL_PUBLICATION_TRANSACTION.md) and
[verified regression evidence](validation/credential-publication-regression.json).
Both owned VMs are powered off. Production NAS/phone data remain untouched.
The valid native candidate changes only synthetic metadata, not recovered users.
No actual reboot/power-loss/new-soak or statistical 99% result is claimed for this
revision. The broader application/host recovery, security/usability/hardware and
final-candidate workload gates above remain open.

## Private same-namespace SAM candidate engine — 2026-11-27

- [x] An internal additive engine reads all supported native account fields and restrictions twice, refuses name/SID/global-policy conflicts and unsupported SDK fields, and compares the complete expected union after native addition. No source account replaces an existing account.
- [x] Native process isolation: an early two-handle disposable test failed to isolate the databases. Source capture now runs in a separate native process; the target process accepts a detached private document and opens one Samba configuration/database only.
- [x] Final frozen-source full regression: **600 passed / 0 skipped** as root and **552 passed / 48 explained skips** as UID 1000. All skipped root-only cases pass in the root profile. Both runs have one pre-existing test-client dependency deprecation warning and no failures. Both native source fingerprints match and both owned VMs are verified powered off.
- [x] Debian and Ubuntu private-clone proofs each retain two old accounts and add one restricted/disabled account. Fresh-process exact native readback passes. In these fixtures every existing opaque TDB key/value remains intact, the incoming database is unchanged, overlapping-account merge is refused before writes, and SIGKILL after addition leaves an unsealed private clone.
- [ ] Support and validate the actual recovered bundle's different SID namespace with explicit SID/group/local-identity mapping. Current engine deliberately refuses that case; no cross-host SID translation is implemented.
- [ ] Add the enclosing controller's UID/GID/provenance/payload/completion-marker/operation-review workflow, ancestor/data-path preparation and live publication/service integration. An internal merge result cannot authorize access. Validate the eventual installed release and remaining broader release gates.

See [supported scope and caller obligations](SAM_CANDIDATE_MERGE.md) and
[final regression evidence](validation/sam-candidate-merge-regression.json).
Only source code and disposable private clones were used. No production NAS or
phone-library deployment, live share activation or installed upgrade occurred.

## Private different-SID mapping engine — 2026-11-27

- [x] Strict detached snapshot validation now checks canonical native account fields, SID/schema/type bounds and exact agreement with captured restrictions before any translation. Source and target native contexts remain in separate processes.
- [x] The new private mapping engine uses native target RID reservations and verifies every current locked UNIX identity against the supplied original mapping before allocation, before additions and after additions. Names/credentials/restrictions remain intact; only supported SID/domain/standard UNC metadata is translated. Custom groups/scripts/paths and incompatible global policies are refused.
- [x] Actual Debian and Ubuntu proofs each use genuinely different native SID namespaces. Two accounts are mapped into a fresh target, then a restricted/disabled third account is added. Fresh-process complete readback and SID-to-name lookup pass, existing account/RID-index records remain unchanged, and the real locked local identities are confirmed. Source/global-policy, identity-confirmation and existing-name incompatibilities are refused before allocation. SIGKILL after native addition leaves an unsealed private clone.
- [x] Full final regression: **627 passed / 0 skipped** as root and **579 passed / 48 explained skips** as UID 1000. All 27 new SID-mapping cases run in both profiles; all root-only skips pass in the root profile. Each run retains one existing test-client dependency deprecation warning and no failures. Native hashes match; both owned VMs are verified powered off.
- [ ] Implement the enclosing production wrapper: bind source/account/ownership/credential proofs and payloads, persist the operation/completion marker, refuse interrupted reuse, and perform independent final-candidate verification. Current native identity checks reuse previously reserved fixture users; no new complete encrypted-source/host recovery workflow is claimed.
- [ ] Prepare reviewed physical data/ancestor paths and Samba/Hub shares; connect validated candidates to the file transaction and service activation/recovery; upgrade/validate the installed release. Full application/host, final-candidate workload, independent review, novice-user and hardware gates remain open.

See [SID mapping scope and caller contract](SAM_SID_MAPPING.md) and
[final source-bound evidence](validation/sam-sid-mapping-regression.json).
The production NAS/phone library were not contacted. Actual main passdb/config,
original sealed fixture and protected synthetic-file hashes remain unchanged.
No live access, installed upgrade, actual reboot/power loss, new soak or
statistical 99% reliability result is claimed.

## Bound private recovery candidate — 2026-11-27

- [x] Internal preview/prepare/verify now compose two actual verified recovery preparations: staging, successful locked-account journals, closed ownership copies and format-2 credentials with restored policies. Names/UIDs must be disjoint; input fingerprints and fresh destination paths are mandatory.
- [x] Native Samba opens only fresh private clones. Separate capture/merge/fresh-verifier processes use sealed anonymous payloads, bounded private output and inherited operation locks. Captured credentials/policies are bound back to the staged source. Current identities are checked by both the parent and an isolated stdlib helper.
- [x] A ready marker, manifest and native proof are bound to the exact input preparations, private job and successfully completed storage operation. Failed/unfinished operations cannot verify even with an intact marker. The native mutator guard refuses sealed candidate bundles; partial paths cannot be reused.
- [x] Actual Debian/Ubuntu proofs each create six fresh locked Linux identities, prepare their real ownership/credentials/policies and verify a six-account private union. SIGKILL immediately after marker replacement, before job commit/operation finish, is refused and requires operation review. Both source bundles and the previously completed candidate stay unchanged; main credential export/configuration/protected originals stay unchanged.
- [x] Final full regression: **645 passed / 0 skipped** as root; **596 passed / 49 explained skips** as UID 1000. All 17 new pipeline cases run in both profiles; the additional root-only sealed-candidate guard case passes in the root run. Each run retains one existing test-client deprecation warning and no failures. Native source hashes match; both owned VMs are verified powered off.
- [ ] Build and validate a private clone of the actual stopped main SAM/configuration/identity context, retaining all existing accounts and restrictions. This pipeline currently merges TWO recovered private preparations: `destination_is_main=false` is mandatory. It cannot be substituted for that main-clone workflow.
- [ ] Add reviewed physical data/ancestor/share paths, validated-candidate file publication and service activation/recovery; upgrade and validate the installed release. Full encrypted/application/host recovery, final-candidate workload, independent security/usability/hardware gates remain open.

See [private candidate contract](PRIVATE_RECOVERY_CANDIDATE.md) and
[final source-bound evidence](validation/recovery-candidate-regression.json).
Native tests use two mappings of the same controlled format-2 staging receipt
extended from earlier encrypted staging; they are not a fresh encrypted-source
roundtrip or a production main-SAM merge. No NAS/phone-library contact, live
access, installed upgrade, reboot/physical-power-loss/new-soak or reliability
percentage is claimed.

## Stopped-main baseline and private recovered-account union — 2026-11-27

- [x] The actual stopped managed main SAM, secrets and account-policy images can now be read/copied into a fresh sealed private clone. Native SDK reads only the clone, twice in independent processes. Source bytes/metadata, original identity labels/default profile context and current UNIX bindings are bound; changed/unsafe/custom contexts fail without source writes.
- [x] The private recovery pipeline accepts a separately verified main clone as baseline, retains the destination NetBIOS/workgroup/SID context and verifies the full expected old/new account/policy union in a fresh native process. `baseline_is_main_clone=true` distinguishes it; output remains private with `destination_is_main=false` and no access/activation permission.
- [x] Real Ubuntu/Debian main-SAM fixture proofs seed two synthetic main accounts, add three genuinely prepared recovered identities to a private candidate and preserve every old native field/restriction. Source images stay unchanged during product processing; pre-fixture managed images are restored by harness cleanup. SIGKILL after private copying and after the candidate marker leaves incomplete work that cannot verify and requires operation review. Completed unrelated work remains valid within its unchanged source context.
- [x] An actual Ubuntu long-name failure was reproduced and fixed: the existing `NAS-DISPOSABLE-LAB` Samba identity is retained exactly, including its secrets/SID context, without truncation or rename. Native image/readback checks pass. Legacy NetBIOS wire compatibility remains outside the private proof.
- [x] Final complete regression: **663 passed / 0 skipped** as root; **597 passed / 66 explained skips** as UID 1000. New root-only source/clone metadata cases and the main-seal guard run in the root profile; the new long-label mapping case runs in both. Every skip has a root profile counterpart. Both suites retain one existing test-client dependency deprecation warning and no failures. Four native reports match current source hashes and both owned VMs are verified powered off.
- [ ] Review/prepare physical file/ancestor/share publication paths, connect the verified candidate to actual main-file publication and service activation/rollback, and test successful/failed real SMB access across interruption. The source directories' safe read-only permissions do not automatically satisfy the stricter live-publisher contract.
- [ ] Upgrade and validate the final installed test release, then run its complete supported-host fault/application-recovery/workload matrix. Independent security review, novice-user/hardware acceptance and later production inventory/independent backup remain distinct gates.

See [main clone and candidate contract](MAIN_SAMBA_CLONE.md) and
[four native proofs plus full regression](validation/main-recovery-regression.json).
This advances the actual-main private baseline/merge gate; it does not complete
live publication, installed release acceptance, a new encrypted-source full-host
roundtrip or a statistical 99% proof. Production NAS/phone data remain untouched.
