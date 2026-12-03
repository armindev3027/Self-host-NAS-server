# Dashboard upgrades

An owner can check for a signed stable Hub update in **About & updates → NAS Hub upgrade**. The preview shows the installed, target and minimum supported source versions. Review any host blockers in the readiness card. Starting an upgrade requires explicit confirmation. The owner can close the dashboard during installation and return later to see the outcome.

Use **Cancel upgrade** while the host is checking or downloading a release. The dashboard shows when the server has accepted the cancellation and when preparation has stopped. Once the local installer begins, follow the installation or rollback result. Closing the browser leaves server-side work running. An upgrade preserves the installed mirror backup schedule.

The updater reads the latest published stable release from the project's fixed GitHub repository. It verifies the manifest signature against a key trusted by the host, then compares the manifest to the preview and verifies the source archive checksum before extraction. The local installer rechecks readiness and the installed version under the shared NAS lock. Background backups, storage changes and competing upgrades use that lock during installation. The download phase can overlap another NAS operation. If that operation still holds the lock when installation starts, check for the update and confirm it again after the operation ends.

Successful activation requires the installer to verify the management backend and proxy. If the updater reports a verified rollback, the previous application release and management service passed that same check after restoration. Review interrupted upgrades in the operation history before retrying. If management stays offline, use the independent [installer recovery procedure](INSTALL_RECOVERY.md) and inspect the OS journal with `sudo journalctl -u selfhost-nas-hub-upgrade.service`. The application rollback covers application directories, managed unit files and owned proxy configuration. It does not reverse system package changes.

## Provision the release public key

Install an updater-capable version once with the command-line installer. Obtain the maintainer's public signing key and confirm its fingerprint against an independently trusted source. Then install the PEM as the OS administrator.

```sh
openssl pkey -pubin -in update-signing.pem -outform DER | sha256sum
sudo install -o root -g root -m 0644 update-signing.pem /etc/selfhost-nas/update-signing.pem
```

Until that key is provisioned and a compatible signed release is available, use the command-line installer. Release checks require outgoing HTTPS access to the GitHub API and the GitHub release download hosts. Docker, Samba, Immich and FileBrowser deployment controls stay separate from Hub upgrades.

## Package a release as the maintainer

Keep the release-signing private key outside the repository and off NAS hosts. Generate the public key from that private key and distribute it via an authenticated channel. Use a dedicated signing key with OpenSSL SHA-256 support, such as ECDSA P-256. To rotate the key, have administrators independently verify and install the replacement public key.

Choose the minimum supported source version from the validated upgrade matrix. Commit the new three-part version in `VERSION` and tag that exact commit as `vX.Y.Z`. For example, for a release tested from `1.0.0`:

```sh
set -eu
version=1.0.1
minimum=1.0.0
out=$(mktemp -d)
test "$(git show "v${version}:VERSION")" = "$version"
git archive --format=tar.gz --output="$out/nas-source.tar.gz" "v${version}"
python3 - "$out" "$version" "$minimum" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

directory, version, minimum = sys.argv[1:]
directory = Path(directory)
with (directory / "nas-source.tar.gz").open("rb") as bundle:
    digest = hashlib.file_digest(bundle, "sha256").hexdigest()
manifest = {
    "schema": 1, "project": "armindev3027/Self-host-NAS-server",
    "version": version, "min_version": minimum, "sha256": digest,
}
(directory / "nas-update.json").write_text(json.dumps(manifest) + "\n")
PY
openssl dgst -sha256 -sign /path/to/private/release-key.pem \
  -out "$out/nas-update.json.sig" "$out/nas-update.json"
openssl dgst -sha256 -verify /path/to/trusted/update-signing.pem \
  -signature "$out/nas-update.json.sig" "$out/nas-update.json"
printf '%s\n' "$out"
```

Upload `nas-source.tar.gz`, `nas-update.json` and `nas-update.json.sig` as assets on the matching stable GitHub Release before publishing it. Publish only after the install, upgrade and rollback checks pass. The dashboard accepts three-part stable versions, rejects downgrades and stops if the signed manifest changes after the owner previews it.

## Verified scenarios

On an isolated Debian 12 VM, the owner dashboard activated a locally signed test release and displayed the result after the services restarted. A second signed test release failed after activation. The previous release ID, proxy health, environment checksum, sample file and settings were verified after rollback. The Persian dashboard also showed the missing-key blocker with no install action available. The native test substituted local files for GitHub downloads, so publishing and fetching a real release still need an end-to-end check.

On an isolated Ubuntu VM, cancelling a slow verified download through the owner dashboard reached a terminal cancelled state. The installer never started, the installed version stayed the same, and the dashboard remained available.
