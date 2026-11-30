#!/usr/bin/env python3
"""Stage trusted upstream build artifacts when OCI registry access is unavailable."""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

NODE_VERSION = "22.23.5"
CADDY_VERSION = "2.11.9"
NODE_ASSETS = {
    "x86_64": ("x64", "cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8"),
    "aarch64": ("arm64", "2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09"),
}
CADDY_ASSETS = {
    "x86_64": ("amd64", "5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb"),
    "aarch64": ("arm64", "5e377cff994fc9362a6fcf695c53f226cfca3a3ef85bd3a3687cf252d6310165"),
}


def download(url: str, expected: str, archive: Path) -> None:
    print(f"Downloading verified upstream artifact: {url}", flush=True)
    subprocess.run([
        "curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
        "--proto-redir", "=https", "--connect-timeout", "10", "--max-time", "180",
        "--max-filesize", str(48 * 1024**2), "--output", str(archive), url,
    ], check=True)
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Artifact SHA-256 did not match the release pin")


def extract_tools(archive: Path, destination: Path, *, node_root: str | None = None) -> None:
    # Copy regular files into a private destination. Ignore metadata, ownership,
    # links and unrelated archive entries such as manuals and examples.
    expanded = 0
    with tarfile.open(archive, "r:*") as bundle:
        for member in bundle:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or not member.isfile():
                continue
            if node_root:
                if not path.parts or path.parts[0] != node_root:
                    continue
                path = PurePosixPath(*path.parts[1:])
                if path.parts != ("bin", "node") and path.parts[:3] != ("lib", "node_modules", "npm"):
                    continue
            elif path.parts != ("caddy",):
                continue
            expanded += member.size
            if member.size < 0 or expanded > 160 * 1024**2:
                raise ValueError("Unexpected upstream archive size")
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
    if node_root:
        binary = destination / "bin/node"
        npm = destination / "lib/node_modules/npm/bin/npm-cli.js"
        binary.chmod(0o755)
        npm.chmod(0o755)
        (destination / "bin/npm").symlink_to("../lib/node_modules/npm/bin/npm-cli.js")
    else:
        (destination / "caddy").chmod(0o755)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=("node-build", "caddy"))
    parser.add_argument("staging", type=Path)
    args = parser.parse_args()
    machine = platform.machine()
    try:
        with tempfile.TemporaryDirectory(prefix=".install-artifact.", dir=args.staging) as directory:
            workspace = Path(directory)
            archive = workspace / "download"
            files = workspace / "tools"
            if args.tool == "caddy":
                arch, digest = CADDY_ASSETS[machine]
                name = f"caddy_{CADDY_VERSION}_linux_{arch}.tar.gz"
                download(f"https://github.com/caddyserver/caddy/releases/download/v{CADDY_VERSION}/{name}", digest, archive)
                extract_tools(archive, files)
                (files / "caddy").replace(args.staging / "bin/caddy")
            else:
                arch, digest = NODE_ASSETS[machine]
                name = f"node-v{NODE_VERSION}-linux-{arch}"
                download(f"https://nodejs.org/dist/v{NODE_VERSION}/{name}.tar.xz", digest, archive)
                extract_tools(archive, files, node_root=name)
                env = {**os.environ, "PATH": f"{files / 'bin'}:{os.environ['PATH']}"}
                subprocess.run(["sh", str(args.staging / "scripts/build_frontend.sh")],
                               cwd=args.staging / "frontend", env=env, check=True)
    except (OSError, KeyError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        print(f"Could not prepare {args.tool}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
