# Validation and release boundaries

Latest follow-up: see the stopped-main baseline/private recovery candidate section at the
end and its linked regression report. Earlier counts and installed fingerprints
retain their historical revision scope. The new engine and file transaction are
source-tree infrastructure, not completed live recovery activation.

This continuation used source code, read-only test mounts, labeled disposable containers and explicitly owned VirtualBox VMs. The production NAS and phone library were not contacted or deployed to. A passing test count is not a reliability percentage.

## Observed evidence

- The Linux Python 3.12 suite passed **335 tests**, with no skips in the root run using real Restic 0.18.1/rsync, a full 8 MiB tmpfs and a read-only repository. It covers operation exclusion/interruption, durable configuration recovery, gateway peer credentials/authentication, encrypted backup corruption/wrong-key/staged recovery, mirror completeness, writer quiescence, safe profiles, folder pagination and bounded build retry. See [suite evidence](validation/backend-suite.json). The ordinary-user run passed 332 tests; three root-owned-pairing/mount cases had explicit skip reasons and passed in the root/VM runs.
- Ubuntu 24.04.5 x86-64 passed fresh installation, one-disk setup, protected import, actual reboot/upgrade, explicitly identified synthetic disk preparation, independent external backup/recovery and live migration with matching Samba paths. Capacity exhaustion and disk removal blocked data writers while management remained available. Hard power cuts during copy, release-directory swaps, storage-role publication and settings/proxy publication retained originals and exposed interruption/review instead of success. See [Ubuntu evidence](validation/ubuntu-vm.json).
- Debian 12 with 2 GiB RAM passed the earlier fresh install, one-disk setup, import, reboot, failed-activation rollback and upgrade. The newer release also exercises the non-root gateway/native Node path. Its distribution Restic 0.14 passed all 19 encrypted-backup compatibility tests after resolving its shortened snapshot IDs through authenticated metadata. A real Node dual-stack download failure led to a bounded alternate-network retry; preparation failures preserved the previous application. Latest recorded evidence and installed-source fingerprints are in [Debian evidence](validation/debian-vm.json). Earlier 3.11/3.13 container runs passed 145 tests on an older revision; they are not results for the expanded 335-test suite.
- Actual Ubuntu SMB clients uploaded/downloaded a generated file, were denied another user's private share including through an accessible parent alias, could not upload to a read-only share, were refused unusable private-folder grants, and were denied both a new session and file access through a previously authenticated session after account removal. Removing the final permitted account closed a directly addressed share; explicitly granting access again reopened it only for that account. Files were retained. An independent explicitly permitted parent alias remains a separate grant. A scheduled mirror on a separate virtual disk stopped/resumed Samba and checked copied content. A separately deployed Hub FileBrowser fixture also passed actual owner recovery/login, UID-1000 writes, quiescent SQLite integrity, application resumption and unverified-container refusal without changing the main configuration. Root-only synthetic configuration/fixture cleanup was restricted to that VM.
- A snapshot-isolated application bootstrap on the already packaged Ubuntu VM also passed fresh private state/first-owner pairing, one-disk wizard setup, usable initial LAN credentials, service activation and protected import. The original VM/private-file hashes were restored afterwards. This complements the earlier fresh-OS install; it does not relabel a packaged host as a fresh OS.
- Deliberate package-install and frontend-build failures retained the previous release and exact private configuration/file hashes with management still reachable. A foreign control-port listener was refused before package/service changes and left running. These are bounded cases, not the complete third-party host matrix.
- Real desktop Edge tests cover login/navigation, missing-live-disk management, private first-owner pairing, encrypted backup input safeguards and a complete encrypted backup/staged recovery form flow. Testing fixed a Host/forwarded-port origin defect and a confirmation-checkbox effect timing defect. See [healthy](validation/browser-healthy.json), [missing disk](validation/browser-missing-disk.json), [Debian](validation/browser-debian-healthy.json), [pairing](validation/browser-pairing.json) and [encrypted workflow](validation/browser-encrypted.json) reports. They do not constitute complete mobile/accessibility coverage.
- An actual same-version Immich v3.4.2 recovery restored generated photo/video originals, two accounts, favorites and shared-album permissions into fresh isolated containers; a viewer edit was rejected. See [Immich application recovery](validation/immich-recovery.json). A separate actual FileBrowser 2.0.2-stable drill recovered its database/files into fresh volumes, authenticated the recovered owner, listed the file and rejected a wrong password. See [FileBrowser application recovery](validation/filebrowser-recovery.json).
- Native installation rebuilt/typechecked the frontend and served every generated asset over HTTP. Known dependency scans were clean at the recorded advisory time; [dependency audit](validation/dependency-audit.json) is not a claim of absence of vulnerabilities. The local CI workflow installs rsync/Restic and checks Python 3.11–3.13; creating that workflow does not mean it has run on GitHub.

The subsequent mirror clock/retention follow-up passed the expanded container suite and 24 successful real-copy cycles across three deterministic seeds, with six corruption refusals and three simulated resumption refusals. Exact artifact selection, deferred retention and durability-failure checks are recorded in [follow-up evidence](validation/mirror-repeated-cycles.json). The later native follow-up rebuilt and installed the current revision on both VMs, matched all 130 selected production source files, and passed real reboot plus browser checks. Two 17-test fault rounds on each OS added 96 successful real-copy cycles, 24 expected corruption refusals and 12 simulated writer-resumption refusals. The actual Ubuntu SMB mirror also confirmed run-bound artifacts and retention at keep=1 despite future-dated history. See [native follow-up](validation/native-follow-up.json). These short cycles are not a long-duration or hardware test.

The request client also passed [15 frontend safety tests](validation/frontend-request-safety.json) locally and through native Node 22 on both VMs. A real server-accepted encrypted backup had its browser response deliberately dropped: the UI showed uncertainty, closed confirmation, discarded the stale preview, cleared its passphrase and made only one submission while the server finished a verified backup. [Emulated mobile navigation](validation/browser-mobile.json) passed in Persian and English without page overflow, including visible disconnected-read guidance. These are smoke checks, not a comprehensive novice-user/accessibility evaluation.

Each VM also passed a 180-second authenticated read workload: Ubuntu 576 and Debian 595 requests, no hidden retries, HTTP failures or management PID changes, with synthetic original hashes retained. This is 1,171 observed successful reads, not a multi-day soak or a reliability percentage. Latency and sampled memory are recorded in the native follow-up report; physical hardware and real-library scale are not inferred.

A later extended pass reproduced and fixed six operation-journal clock-order failures: a newer failed backup could previously be hidden by a future-dated old success. Native repeated-copy/clock rounds passed on both refreshed releases. Actual Ubuntu power loss during encrypted-pack writing preserved a generated 256 MiB source, left an interrupted operation and an unverified partial repository, and allowed a fresh verified backup/staged recovery. Two real simultaneous submissions accepted one operation and refused the other; a late replay failed without overwriting the completed repository. An automated [owner review flow](validation/browser-repair.json) passed in both languages, including cancellation, required acknowledgement and no automatic writer start. See [extended evidence](validation/extended-reliability.json).

The extended authenticated read workloads ran for 600 seconds per VM: Ubuntu 1,884 and Debian 1,937 successful requests (3,821 total), with no HTTP failures or management PID changes. The subsequent guarded **48-hour periodic Docker profile completed successfully** from 2026-11-23 08:51:59 UTC to 2026-11-25 08:51:59 UTC: **192 rounds × the same 50 selected cases = 9,600 successful test executions**, with no failed rounds or skipped cases recorded. All 192 timestamped round logs were checked, all 104 source fingerprints still match, and the container exited with code 0 without an OOM event. Active and wall elapsed time both measured 172,800.01 seconds. Earlier interrupted runs are excluded. See [final evidence](validation/soak-final.json) and the reconciled [checkpoint](validation/soak-checkpoint.json). The profile used a read-only repository/root filesystem, no network and a 2 GiB/one-CPU cap; it has stopped automatically. This is a completed periodic synthetic backup/recovery regression profile, not 9,600 distinct tests, continuous production NAS load, an independent security audit or a statistical reliability percentage.

## Reproduce isolated tests

```sh
docker build -t selfhost-nas-reliability:local -f deploy/testing/Dockerfile backend
docker run --rm \
  --mount type=bind,source="$PWD",target=/workspace,readonly \
  --tmpfs /tmp --tmpfs /limited:size=8m \
  -e NAS_TEST_LIMITED_DIR=/limited -e NAS_TEST_READONLY_DIR=/workspace \
  selfhost-nas-reliability:local
```

The image build context excludes private files. Fault tests use synthetic temporary storage, never real block devices. Do not run full-disk fault injection on a personal data partition. See [owned-VM procedures](UBUNTU_LAB.md), [activation recovery](INSTALL_RECOVERY.md), [configuration recovery](STORAGE_RECOVERY.md), [privilege boundary](PRIVILEGE_BOUNDARY.md), [encrypted backup](ENCRYPTED_BACKUP.md), [scheduled mirrors](SCHEDULED_BACKUP.md) and [FileBrowser account scope](FILEBROWSER_PROFILE.md).

The refreshed native-VM export matches all 130 selected production files on both VMs. Both booted again after the final native upgrade. The post-reboot Ubuntu encrypted roundtrip verified the expanded synthetic file set. During concurrent background OS package work, a brief administrative-service 503 was observed; management recovered and subsequent checks passed. This is not evidence of uninterrupted availability through arbitrary OS updates.

## Gates that remain explicit

| Area | Practical boundary / remaining evidence |
| --- | --- |
| Supported host | Dedicated systemd Ubuntu 24.04 / Debian 12 x86-64 with native Linux filesystems is the tested basis. ARM64, old physical CPUs, broad filesystem/hardware combinations and arbitrary existing services are not validated. Docker-wide storage guards affect unrelated workloads. |
| Installation | The tested native release, staging failures and rollback cases pass. Complete first-install interruptions, all external Docker/Caddy configurations, hostile ownership changes, OS package/firewall rollback and legacy Docker-only proxy boot recovery remain outside the demonstrated matrix. |
| Power loss | VM cuts through release/storage/settings publication and active encrypted-pack writing pass the stated scenarios. Physical disks/controllers/caches, every dump/mirror/account/runtime boundary, loss of the OS/state disk and cross-host recovery are separate gates. VirtualBox/Hyper-V SMP/timing behavior also limits host-performance conclusions. |
| Privileges | TCP parsing/static serving uses an unprivileged gateway and Caddy has a private Unix admin socket. The local administrative worker still runs broad application code as root; it is not a minimal audited command helper. |
| Backup | Restic encryption and independent-disk staged recovery are implemented/tested. A mutable plaintext mirror is not an authenticated immutable archive. Managed writers are quiesced; arbitrary local/root writers, universal quotas, real-library scale and complete automatic live reactivation are not covered. |
| Accounts and apps | File/config publication is recoverable. Cross-application credentials/sessions, external account revocation, deployment state and migrations are not one atomic transaction. Samba and FileBrowser permissions are independent and are no longer silently equated. |
| Storage changes | Existing data can be protected and copied with original retention. Automatic resizing/merging of populated partitions and universal relocation are not implemented and must not be offered as safe automatic actions. |
| UI and production | Complete first-run/share/repair browser workflows, mobile/accessibility and production read-only inventory plus a separately verified real-data backup remain before treating the current personal NAS as validated. Dashboard theme/layout redesign has not started. |

Do not label these remaining gates passed because a suite is green, or convert synthetic test counts into “99% reliable.” The real phone library needs its own verified independent backup and restoration evidence before deployment.

## Continuity correction after a resumed host

A later inspection found 11 successful rounds / 462 test executions, but approximately 11.95 wall-clock hours versus 2.62 active hours: the earlier monotonic-only delay guard missed an approximately 9.33-hour divergence. The precise cause was not established. That profile was stopped and archived as [discontinuous](validation/soak-discontinuous-20261123.json), not counted as a continuous pass. The harness now compares wall and active elapsed time around rounds, during waiting and before completion; divergence beyond 120 seconds records interruption. Eight [guard regression tests](validation/soak-continuity-guard.json), including actual checkpoint-state assertions, passed. The subsequent revision-pinned profile included those cases and has now completed all 192 rounds successfully. The final report supersedes the earlier incomplete checkpoints and finish-time estimates.

The observed Windows power plan disables automatic sleep on AC power but enables it after one hour on battery. No power settings were changed. For future uninterrupted profiles, keep AC connected and avoid manual Sleep/hibernation; the completed profile no longer requires the computer to remain on. Screen blanking is separate from system sleep.

## Completion of the periodic endurance gate

The 48-hour selected backup/recovery regression gate is passed for the recorded source revision. Dashboard design work may proceed using synthetic fixtures. Independent security review, realistic full-system/large-library load, novice-user installation/recovery validation and later real-server inventory plus a separately verified real-data backup remain explicit release boundaries. The production NAS was not contacted.

## Concurrent users and cross-host recovery follow-up

Three native SMB accounts ran concurrently against the owned Ubuntu VM: 48 pre-backup upload/download pairs, 12 shared-file renames, 12 deletions and three post-resumption read/write pairs. Direct private shares and private files reached through a usable parent alias rejected other accounts. The actual scheduled mirror quiesced Samba; all three clients observed a refused write while it was down, then resumed successfully. Source hashes matched for 39 final files, and all 36 files present at the backup point were recovered into a fresh private directory on the separate Debian VM with matching SHA-256. The source configuration/service activity was restored and original sample hashes retained. The cross-host stage transfers verified mirror files; it does not activate accounts or application configuration.

The actual same-version FileBrowser drill was also extended to three password accounts. Its source container was cleanly stopped and removed before the recovered application started on fresh metadata/data volumes. All three logins, owner listing, wrong-password rejection and file hashes passed; owned Docker resources were then removed. Non-owner path scopes are not inferred from login success. See [mixed-workload evidence](validation/mixed-workload-follow-up.json), [SMB/cross-host detail](validation/concurrent-smb-cross-host.json) and [FileBrowser detail](validation/filebrowser-recovery.json).

A complete new-host NAS activation remains a separate feature/gate. The subsequent encrypted-account proof below adds portable Samba credentials and isolated UID mapping; it does not turn the earlier cross-host file stage into a complete host restore. The heavy Immich rerun was not attempted with approximately 8 GiB host free space because its harness requires 25 GiB; earlier same-version application recovery evidence is retained.

## Encrypted Samba identity recovery

The encrypted format now captures supported standalone Samba accounts, verifies
matching Linux identities, refuses unsupported/unreadable state, and refuses to
confirm a backup if credentials change during it. Public previews expose account
counts, never the private credential document. Staged recovery includes a private
verification receipt; the local recovery CLI only previews fresh-account mappings
and conflicts, without changing users or services.

The [native two-VM proof](validation/samba-identity-recovery.json) passed three
same-password account logins and SHA-256 content checks after Ubuntu-to-Debian
recovery. Source UIDs 1013–1015 were mapped to fresh destination UIDs 1007–1009.
Own-file reads and other-user private-file denials passed through a usable parent
share. Existing-name and repeated-recovery conflicts were refused; source
privileged groups were not granted; existing target users, main Samba settings and
main passdb stayed unchanged. Activation was confined to an isolated test instance
on loopback 1445. Production account/share activation, storage remapping, session
review and full host recovery remain open gates.

These production source changes postdate the completed 48-hour profile. Its 192
successful rounds remain evidence for the recorded previous revision; no new
48-hour pass is claimed for the identity code. See [encrypted-backup scope and CLI
usage](ENCRYPTED_BACKUP.md).

The new [complete regression pass](validation/samba-identity-regression.json)
recorded 356 passed / 0 skipped as root and 355 passed / 1 explained skip as
UID 1000. Both exercised the bounded full-disk and read-only-repository fixtures.
The ordinary-user skip requires a root-owned pairing installation file. A prior
attempt had three fixture setup errors because the test launcher made `/var/tmp`
read-only; both suites were rerun successfully with a bounded executable tmpfs.
The installed CLI also passed existing-user conflict (exit 2), fresh-name
preview (exit 0) and missing-staging (exit 1) checks without credential fields or
tracebacks in its output. No CLI activation was performed.

The [native update](validation/samba-identity-native.json) verifies 132 matching
installed source files on each OS, successful native frontend tests, privilege
boundaries and actual post-update reboots. Debian's distribution Restic 0.14
passed all 22 current encrypted compatibility tests after file-only fixtures
were isolated from native Samba configuration. Both complete Docker suites were
rerun after that fixture correction. Both owned VMs have been powered off.

## Mapped staged-data recovery

The new [data recovery workflow](HOST_DATA_RECOVERY.md) verifies every staged
checksum before planning and copying explicitly selected logical datasets to
fresh private folders. It reuses the operation lock, protected-storage checks,
offline writer guards, transfer checksums and filesystem identities, and checks
combined capacity per filesystem. Whole-group verification rechecks earlier
datasets after hashing the later ones; a reproduced late-tampering case now
prevents group completion. Private durable journals keep partial/unconfirmed
copies distinct from verified groups. No existing paths are overwritten, and
accounts, ownership policy and live configuration/services are not activated.

The [native source-tree proof](validation/host-data-recovery.json) copied 101 files
from the prior actual encrypted cross-host restore, refused corrupt staging and
repeated destination use, and preserved source data and live settings. A separate
three-dataset synthetic fixture passed on the single OS disk. Actual SIGKILL
after the first dataset copy left an unfinished journal, and subsequent mutations
were blocked pending review. The new module passed its 28 focused tests.

That initial proof used the installed Python runtime to execute current source,
before the native release follow-up below. It did not test VM/physical power loss, activate
a full host, or extend the old revision-specific 48-hour result. Account/ACL,
application/database/session activation and novice-user UI remain separate gates.

The final [full regression reruns](validation/host-data-regression.json) passed
384 cases with no skips as root, and 383 with one root-owned-pairing-fixture skip
as UID 1000. Both used read-only repository/container roots, no network, and the
bounded full-disk fixture. The native proof was rerun after the final stability
fix; its source hashes match current code. Both owned VMs are powered off.

## Installed recovery release follow-up

The [new installed release summary](validation/host-data-installed-release.json)
verifies 134 matching production files on Ubuntu and Debian, 68 installed
recovery/identity/encryption cases per OS with zero failures/skips, public asset
and frontend checks, privilege boundaries and actual post-update reboots. Ubuntu's
installed encrypted API roundtrip also passed. Capacity fixtures now calculate
the reserve appropriate to the actual OS disk versus Docker tmpfs, and both
complete Docker suites were rerun: 384 passed / 0 skipped as root, 383 passed /
1 explained pairing-fixture skip as UID 1000.

The [installed Debian CLI proof](validation/host-data-recovery-installed.json)
repeats the 101-file recovery, corruption/existing-target refusal, three-dataset
copy and SIGKILL/review-gate cases from the actual installed backend and CLI.
Both owned VMs are powered off. This closes the source-tree-only installation
limitation. It does not activate a full host or close the remaining account/ACL,
database/application/session, independent review, novice-user or physical
hardware gates, and does not claim a new 48-hour profile for this revision.

## Private-home ownership preparation

The [normalized private-home preparation](RECOVERY_OWNERSHIP.md) maps supported
private homes to explicitly selected locked nologin Linux accounts, prepares
only fresh copies and keeps the root gate closed. It does not guess arbitrary
original ACLs, grant source groups, modify accounts, relax live ancestors or
publish shares. Files/directories are normalized to owner-only 0600/0700; source
data and unknown policies remain retained/private.

The [installed native proof](validation/recovery-ownership-native.json) passes
three real UID mappings, inherited default-ACL removal, owner read/write,
cross-user denial and SIGKILL during chown. A temporary bind alias was used for
permission probes because the real single-disk root intentionally stays 0700;
the alias was unmounted and traversal grants reclosed. Interrupted work remains
private/unverified and subsequent mutations require review.

The [release/regression summary](validation/recovery-ownership-regression.json)
records 408 root passes, 402 ordinary-user passes with six explained skips, and
92 installed recovery cases per OS with no skips. Both native releases match
136 selected production files and pass frontend, privilege-boundary and real
reboot checks. Both owned VMs are powered off. These results do not close general
ACL, account/credential/live-activation, independent review, usability or hardware
gates, and do not extend the old 48-hour profile to this revision.

## Locked account reservation and composition

The [new recovery account workflow](RECOVERY_ACCOUNTS.md) reserves explicit fresh
Linux identities, excludes existing/source/reserved IDs, declared primary GIDs
and subordinate delegations, and refuses unreviewed providers or missing native
Samba configuration. It creates locked nologin identities with no home/subordinate
delegation and never imports credentials or starts services. Durable intent and
ID reservations precede OS commands; partial accounts and IDs are retained.

The [installed Debian proof](validation/recovery-accounts-native.json) composes
three new accounts with private ownership preparation and passes SIGKILL after
the first actual useradd. Subsequent mutations require review. After a real
warm reboot, account locks, UID/GID bindings, reservations and private-copy
ownership remain correct; new account names are absent from Samba's passdb.

The [release/regression summary](validation/recovery-accounts-regression.json)
records 432 full-root passes, 426 ordinary-user passes with six explained skips,
116 installed recovery cases per OS with no skips, and 138 matching production
files on each VM. Frontend, privilege-boundary, Ubuntu encrypted API and actual
reboot checks pass; both owned VMs are powered off. This does not audit every
historical entitlement/unrelated provisioner, activate credentials/shares/apps,
complete host recovery, or extend the old 48-hour profile to this revision.

## Private Samba credential preparation release

The [credential preparation workflow](RECOVERY_CREDENTIALS.md) now binds a
successful locked-account journal to the staged backup receipt and prepares a
separate root-private Samba database. A sealed anonymous memory file supplies
portable credential records; exact round-trip checks precede the ready marker.
Verification checks file integrity, private permissions and successful operation
provenance. Production preparation starts no server and changes no main passdb,
configuration or shares. NT hashes remain authentication-equivalent secrets;
this feature does not encrypt the OS disk or swap.

The installed [Ubuntu](validation/recovery-credentials-ubuntu-native.json) and
[Debian](validation/recovery-credentials-native.json) proofs each pass three
same-password authentications on a disposable clone, wrong-password rejection,
private-home isolation and SIGKILL after actual private import. Original bundles
stay verified after clone logins. Real reboot checks preserve bundle integrity
and provenance with no new main Samba credentials. The Ubuntu test daemon first
hit the Unix socket path limit; short disposable runtime paths fixed the harness
before the successful reruns, without changing production preparation.

The [regression summary](validation/recovery-credentials-regression.json) records
455 full-root passes and 449 ordinary-user passes with six explained skips
(five root-only chown cases and one root-owned pairing fixture, covered in the
root/native runs). Both OSes pass 139 installed cases without skips and match
140 selected production files. Frontend, privilege-boundary and real reboot
checks pass. Both owned VMs are verified powered off; production NAS and phone
data were not contacted. Only unattached checksum-verified download caches were
reclaimed, retaining registered VDI disks, snapshots, state and reports.

Live credential/share/config publication, full policy/SID/group/ACL restoration,
application/session/complete-host activation, independent security review and
novice-user/hardware checks remain separate gates. These results neither extend
the earlier revision-specific 48-hour profile nor measure a 99% reliability rate.

## Closed private-copy reverification

The next source revision adds [ownership reverification](RECOVERY_OWNERSHIP.md#rechecking-a-closed-private-copy).
New journals bind the backup receipt, current locked identities, filesystem,
workspace inode and final data inventory. The inspection rehashes both staged
and copied files and refuses changed data, ownership, modes, attributes, links,
inventories, operation provenance or late modifications. It does not repair or
adopt older/partial journals, change data/ownership or enable access. Existing
operation-history inspection can still record an abandoned worker as interrupted.

Both native source-tree CLI proofs pass with three actual accounts and the prior
encrypted staging, including permission-change refusal, unchanged data/metadata/
journal and post-reboot verification. Restoring an altered mode is insufficient
to match the original metadata history. Main Samba credentials/configuration and
the real private live root stay unchanged. These are source-tree proofs using
the installed Python runtime, not an upgrade of the installed application.

The [current summary](validation/ownership-verification-regression.json) records
481 full-root passes without skips and 449 ordinary-user passes with 32 explained
skips: 31 actual-root chown/verification cases and one root-owned pairing fixture.
Every skipped case runs in the full root suite. Both owned VMs are powered off.
The preceding installed 140-file/139-case evidence retains its earlier revision;
the new verifier still needs installed-release validation. Live publication,
unsupported policies/ACLs, application/session/full-host recovery and broader
independent/usability/hardware gates remain open. No production NAS access or
new 48-hour/99% reliability claim is made.

## Installed ownership verifier release

The [installed follow-up summary](validation/ownership-verification-installed-release.json)
supersedes the initial source-only installation limitation above. Both native
VMs were updated using the normal installer. All 165 installed selected recovery
cases pass per OS with no failures/errors/skips, and all 140 selected production
files per OS match the workspace. Native host-Node frontend builds, 15 request-
safety tests, public asset HTTP checks and privilege-boundary checks pass.

The actual installed [Ubuntu](validation/ownership-verification-ubuntu-installed.json)
and [Debian](validation/ownership-verification-debian12-installed.json) CLI proofs
repeat real three-account private preparation, read-only verification and refusal
of altered permissions. Actual post-update reboots preserve both pre-update and
new ownership copies and the earlier private credential bundles. Protected
synthetic originals, management services and main-passdb isolation are checked.
No recovered access is enabled; both owned VMs are powered off.

No product code/tests changed during this follow-up, so the preceding 481 root
passes and 449 ordinary-user passes / 32 explained skips were retained rather
than rerun. The lab harnesses now support installed-mode and repeatable reboot
proofs. A historical failed-boot genericcloud VM's registered disk was moved to
a dedicated M-drive archive with SHA-256 checked before/after and its medium UUID
retained; no VM disk/snapshot was deleted or active lab disk moved. This supplied
host headroom for the updates without a global Docker cleanup. Production NAS
and phone data were not contacted. Live publication/full-host recovery and the
independent/usability/hardware gates remain open; no new 48-hour profile or
reliability probability is inferred.

## Combined recovery activation assessment

The [new assessment](RECOVERY_ACTIVATION.md) checks the backup, successful account
journal, private ownership copy and private credential bundle together. The
source account inventory and target names/UIDs/GIDs must agree; existing main
Samba account/share names, active work, pending interruption review and late
input/provider/configuration/history changes are refused. Checks run twice and
are compared. Reports contain no authentication material or executable proposal
token and always retain `activation_authorized=false` / `access_enabled=false`.

Format-1 identity snapshots do not contain verified complete logon-hour,
workstation and additional expiry/security policy capture. This is an explicit
activation blocker, alongside reviewed ancestor access and an interruption-safe
publication transaction. Extra source shares are explicitly unhandled. Claimed
policy-completeness flags in legacy metadata do not bypass the blocker. No live
publication was implemented or claimed in this step.

The [native Debian source-tree proof](validation/activation-assessment-debian12.json)
uses earlier real encrypted staging and six fresh locked accounts in two
mappings. The matching three-account chain reports blockers with exit 2; an
independently verified ownership copy for other target IDs and active-operation
inspection are refused with exit 1. Private data/credentials/journals, main
configuration/credentials and the private live root remain unchanged by the
inspection. No network account access is enabled.

The [current regression summary](validation/activation-assessment-regression.json)
records 500 root passes without skips and 468 ordinary-user passes with 32
explained skips (31 actual-root cases and one root-owned pairing fixture). All
19 new assessment cases run in both profiles. Both owned VMs are powered off.
These are new source-tree results, not an upgrade of the preceding installed
140-file/165-case release. Installed test/export harnesses have been extended
for the next release; no passing native installed count for this assessment is
claimed. The older soak remains revision-specific; no production NAS/phone data
was contacted and no overall reliability probability is measured.

## Native Samba account-policy capture

New format-2 identity metadata now includes the supported structured native
account policies, read through the distribution Samba Python bindings. Values
are bound to the portable NT/password-generation record, read twice and rechecked
against source credentials/configuration. Parsing the stored format also checks
password-generation consistency. Missing/unknown/unsupported policy metadata
refuses capture instead of silently falling back to format 1. Public previews
continue to filter the complete private `_samba_snapshot`.

Actual source-tree [Ubuntu](validation/samba-policy-ubuntu.json) and
[Debian](validation/samba-policy-debian12.json) probes capture restrictions from
three-account disposable database clones. Workstation, restricted hours, kickoff,
bad-password count and global minimum length/maximum age/lockout values are
preserved, repeated captures are stable and clone passdb bytes stay unchanged.
Main configuration/credentials and the synthetic original file are checked.
Each OS additionally passes the policy suite and a real format-2 encrypted
Restic roundtrip case with simulated mount/service fixtures.

See [capture/reader/secret-handling limits](SAMBA_POLICY.md) and the
[current full regression](validation/samba-policy-regression.json). This is
source-tree proof, not an upgrade of the earlier installed application. The
final complete runs pass 534 tests without skips as root and 502 with 32 explained
skips as UID 1000 (31 actual-root cases and one root-owned pairing fixture).
Both native systems pass all 32 selected policy/encrypted-roundtrip cases without
failures/errors/skips. Both owned VMs are powered off. The
updated installer includes `python3-samba`; the old reader does not understand
format-2 identity metadata, while the updated reader retains format-1 support.
Private credentials explicitly remain policy-unrestored and activation stays
closed. Full policy application, source global-option/include review, ancestor
access, durable publication and application/session/full-host recovery remain
open. No new long-duration/physical-power-loss/99% reliability result is claimed.

## Verified private policy restoration

New format-2 credential preparation now [restores captured native policies](PRIVATE_POLICY_RESTORE.md)
inside a fresh closed bundle. A pinned canonical root-private target and exact
generated config are checked before any global write. Policies are remapped to
confirmed target accounts, carried in a sealed anonymous memfd and applied only
to the private database. Exact full native readback and another fresh verify-only
process must agree with the expected policy fingerprint; portable NT/flag/LCT
state is rechecked too. Read-only derived expiry must match rather than being
silently dropped. Failed/mismatched confirmation cannot seal the result.

The new ready format requires a hashed policy proof, matching private job and
successful operation. Inspection confirms that bound proof and unchanged bundle
bytes without reopening the original sealed database through Samba. A flag alone
cannot upgrade old/portable-only bundles. Successful restoration removes only the
assessment's policy blocker; access and activation flags remain false.

Actual [Ubuntu](validation/policy-restore-ubuntu.json) and
[Debian](validation/policy-restore-debian12.json) source-tree proofs restore three
fresh names/UIDs and preserve workstation/hours/kickoff/counters/history plus a
disabled account. They independently read a disposable clone through native SDK
getters. The controlled format-2 staging receipt extends earlier real encrypted
staging with actual native capture; it is not a new encrypted-source backup.
SIGKILL after a real first private global-policy write leaves private unsealed
work and subsequent mutations require review. The earlier good bundle remains
verified and unchanged; main credentials/configuration/protected originals remain
unchanged. This is process-loss evidence, not physical/VM power loss.

The [final regression](validation/private-policy-regression.json) records 557
root passes without skips and 509 ordinary-user passes with 48 explained skips:
31 prior actual-root ownership cases, seven new root-owned gate cases, nine
private policy-preparation cases and one pairing fixture. Every skipped case runs
in the root suite, with native integration also tested on both OSes. Both owned
VMs are powered off. This remains source-tree proof using installed runtimes;
the application release has not been upgraded here. Live publication/ancestor/
source-global/SID/group/ACL/session/full-host, independent/usability/hardware and
final-candidate endurance gates remain open. No reliability percentage is claimed.

## Credential/configuration file transaction — 2026-11-27

The [current full regression](validation/credential-publication-regression.json)
passes **579 tests / no skips as root** and **531 tests / 48 explained skips as
UID 1000**. The skips retain the prior root-only ownership/private-policy/pairing
scope and all run in the root profile. Each suite has one Starlette test-client
httpx deprecation warning, with no failures. Repository/root mounts are read-only,
network is disabled and writable temporary storage is bounded.

The new version-2 journal pairs private binary SAM bytes with Samba settings and
optional Hub configuration. It preserves ownership/mode, checks stopped service
state at replacement boundaries, refuses unsafe metadata or independent edits,
and can recover a partially completed rollback. Existing version-1 configuration
publication remains supported. Missing/different target global account policies
now add an explicit activation blocker.

Native [Ubuntu](validation/credential-transaction-ubuntu.json) and
[Debian](validation/credential-transaction-debian12.json) proofs exercise four
real SIGKILL boundaries and another process loss during rollback. An isolated
mount namespace supplies the fixture environment to the actual standalone
recovery CLI, run with system Python `-I -S` without application packages. Actual
host configuration, original private database and protected synthetic-file hashes
stay unchanged. These are valid private TDB clones with only a synthetic metadata
change; this does not validate a semantic user merge or actual share activation.

Both owned VMs are verified powered off. No installed application/helper upgrade,
actual reboot or VM/physical power cut, production NAS contact, new endurance run
or reliability percentage is claimed. The merged-user candidate, reviewed data/
ancestor paths, full controller/service publication, installed-release validation
and broader release gates remain open. See [the caller contract and limits](CREDENTIAL_PUBLICATION_TRANSACTION.md).

## Private same-namespace candidate engine — 2026-11-27

The final frozen-source full regression passes **600 tests / no skips as root**
and **552 tests / 48 explained skips as UID 1000**, with no failures. Every skip
is one of the prior actual-root ownership/private-policy/pairing cases and passes
in the root profile; all 21 new merge cases run in both profiles. Both runs have
one existing Starlette test-client dependency deprecation warning. The final
native source hashes match and both owned VMs are verified powered off.

The internal candidate engine is separate from live activation. A source account
inventory is captured in one native process; the target's isolated process
reconstructs supported writable fields and verifies all original/new native
fields, credentials and policies. Compatible standalone namespaces and global
policies are required; custom group SIDs, unknown SDK fields, collisions and
unverified or inconsistent source records are refused. A failed early disposable
two-handle attempt exposed shared native process state and is excluded from
passing evidence. The final architecture uses one Samba configuration/database
per native process.

Final native [Debian](validation/sam-candidate-merge-debian12.json) and
[Ubuntu](validation/sam-candidate-merge-ubuntu.json) runs split private clones of
one bundle into two existing accounts and one incoming account, with actual
workstation/hours/disabled/counter/history restrictions. Exact readback in a
fresh process passes; independent TDB inspection preserves every old fixture
key/value and the incoming database is unchanged. A conflict is refused before
writes. SIGKILL after a native addition leaves the private work unsealed. The
original sealed source, host configuration and protected test file remain
unchanged.

This is not an actual cross-host recovered-user merge: translating different SID
namespaces, native UID/GID mapping, authenticated source-journal/payload binding,
completion-marker/operation review, ancestor/data paths, live controller/service
publication and installed-release validation remain open. No login/share access,
actual reboot/power loss, new endurance profile or reliability percentage is
claimed. See [engine contract](SAM_CANDIDATE_MERGE.md) and
[final regression report](validation/sam-candidate-merge-regression.json).

## Private different-SID mapping engine — 2026-11-27

The [final complete regression](validation/sam-sid-mapping-regression.json)
passes **627 tests / no skips as root** and **579 tests / 48 explained skips as
UID 1000**, with no failures. All 27 new mapping cases run in both profiles;
the 48 root-only ownership/private-policy/pairing cases pass in the root suite.
Both runs have one existing Starlette test-client dependency deprecation warning.

The new engine validates detached native source schema/types/credentials/policy
agreement, confirms reserved locked local identities three times, reserves RIDs
through the native target allocator and verifies the complete mapped union.
It does not guess identifiers or relax existing restrictions. Only standard
domain primary groups and exact empty/default UNC metadata are supported;
arbitrary groups/paths/scripts require review. Local/account/source provenance
and the final completion marker still require the enclosing production wrapper.

Native [Debian](validation/sam-sid-mapping-debian12.json) and
[Ubuntu](validation/sam-sid-mapping-ubuntu.json) proofs create a fresh destination
SID different from the captured private source. Two mapped accounts survive
addition of a third with actual disabled/workstation/hour/counter/history
restrictions. Fresh-process readback and native SID lookup match; old account and
RID-index key/values remain exact. RID allocation can change private metadata
counters. Real locked local reservations are confirmed without creating new
UNIX users. Injected source-policy/identity-confirmation mismatches and an actual
name overlap are refused before allocation/account changes. SIGKILL after native
addition leaves private unsealed work.

Source bundle/ready marker, actual main passdb, host configuration and protected
synthetic-file hashes remain unchanged. Both native source fingerprints match,
and both owned VMs are verified powered off. Native configurations share the
generated NetBIOS label within each VM; unit tests additionally check a different
destination label and standard UNC rebasing. There is no new complete encrypted
recovery roundtrip, network login/share access, installed upgrade, actual reboot/
power loss or reliability percentage. Controller/provenance/payload/operation/
marker, physical ancestor/data/share/service publication and broader release
gates remain open. See [the contract and remaining scope](SAM_SID_MAPPING.md).

## Bound private recovery candidate — 2026-11-27

The [final full regression](validation/recovery-candidate-regression.json) passes
**645 tests / no skips as root** and **596 tests / 49 explained skips as UID
1000**, without failures. All 17 new composition/payload/completion cases run in
both profiles. The skip count grows by one actual-root sealed-candidate guard
case; the prior 48 retain their ownership/private-policy/pairing scope. Every
skip passes in the root run. Each suite has the existing single Starlette
test-client dependency deprecation warning.

The private-candidate pipeline binds source staging, locked-account journals,
verified ownership and restored-policy credentials before cloning. Native
contexts are isolated; anonymous sealed payloads and current identity checks feed
an additive merge and a fresh independent verifier. The final manifest/proof is
bound to both exact preparations, the private job and the successfully completed
storage operation. Read-only verification then checks unchanged bytes/provenance
without reopening the sealed candidate through Samba. No flag/marker alone
authorizes successful completion or live access.

Native [Ubuntu](validation/recovery-candidate-ubuntu.json) and
[Debian](validation/recovery-candidate-debian12.json) each create six fresh locked
users and two real ownership/credential/policy preparations, then verify the
six-account private union. The two preparations use distinct mappings of one
controlled format-2 receipt, extending prior encrypted staging with native policy
capture. This is not a new encrypted-source roundtrip. An intact marker with a
failed operation is refused. Actual SIGKILL after marker replacement but before
job/operation completion leaves unverifiable work and an operation-review gate.
Original sealed bundles and the earlier complete candidate remain unchanged;
main credential export/configuration/protected synthetic-file hashes stay
unchanged. Both native source fingerprints match and owned VMs are verified off.

The baseline is another recovered private bundle, not a verified main-SAM clone;
`destination_is_main=false` remains mandatory. Main clone/context preservation,
physical data/ancestor/share paths, live file/service publication and installed
release validation remain open, along with broader release gates. No access,
installed upgrade, VM/physical power loss, actual reboot, new soak or statistical
reliability percentage is claimed. See [the workflow and limits](PRIVATE_RECOVERY_CANDIDATE.md).

## Stopped-main baseline/private recovery candidate — 2026-11-27

The [final source-bound regression](validation/main-recovery-regression.json)
passes **663 tests / no skips as root** and **597 tests / 66 explained skips as
UID 1000**, without failures. The skip count adds 16 actual-root main source/
clone cases and one main-seal guard to the earlier 49; all run in the root suite.
The long-server-label mapping case runs in both profiles. Both suites have one
existing Starlette test-client dependency deprecation warning.

The actual stopped main SAM, secrets and policy images are copied without native
Samba opening the originals. Independent native clone captures preserve supported
accounts/policies/SID context and current UNIX bindings, while the cloned image
bytes must equal the original hashes. A sealed main baseline can now feed the
private recovery pipeline, preserving original identity labels and verifying the
complete old/new union in a fresh process. Original source/UNIX context changes,
unsupported profiles and incomplete operations prevent successful verification.

Both [Ubuntu main candidates](validation/main-recovery-candidate-ubuntu.json) and
[Debian main candidates](validation/main-recovery-candidate-debian12.json) preserve
two synthetic accounts deliberately seeded into the owned VM's main SAM and add
three separately prepared recovered identities. Original source images remain
unchanged during the product workflow; harness cleanup restores pre-fixture
managed images. SIGKILL after candidate marker replacement cannot verify and
requires operation review. Source/policy metadata derives from earlier encrypted
staging plus controlled native format-2 capture, not a new encrypted-source
full-host roundtrip.

Direct [Ubuntu](validation/main-samba-clone-ubuntu.json) and
[Debian](validation/main-samba-clone-debian12.json) clone proofs additionally check
source image identity, changed-clone and sealed-mutator refusal, and real process
loss after private passdb copying. The completed clone/candidate checks apply
within their unchanged fixture source context; restoring/changing main images
after the test intentionally invalidates current-source binding.

An initial Ubuntu failure revealed the existing long Samba server label and
matching secrets key. Validation now retains that exact label rather than
truncating or renaming it; the final native SDK/image/union checks pass. This does
not certify legacy NetBIOS wire behavior. Four final native proof fingerprints
match the current source and both owned VMs are verified powered off.

No actual main-file/share/service publication, live access, installed upgrade,
reboot/VM or physical power loss for this new workflow, new soak, independent
audit or reliability percentage is claimed. Physical ancestor/data/share paths,
activation/rollback and final installed-host fault/application/workload validation
remain open, as do broader security/usability/hardware/production gates. See
[the source contract and remaining scope](MAIN_SAMBA_CLONE.md).
