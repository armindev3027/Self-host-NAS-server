"""A fixed upstream-compatible profile; existing libraries require version review."""
import json
import re
from pathlib import Path

from .runner import run_cmd

IMMICH_VERSION = "v3.4.2"
SERVER_IMAGE = "ghcr.io/immich-app/immich-server:v3.4.2@sha256:fc880c1bf665b4aab1e74c15e56ab871225989cd546536e6b77e771869af06bd"
ML_IMAGE = "ghcr.io/immich-app/immich-machine-learning:v3.4.2@sha256:739405742a79bd7447227c553bb62ed5491aa36acf00bc667af7f9c93b6fae91"
DATABASE_IMAGE = "ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0@sha256:bcf63357191b76a916ae5eb93464d65c07511da41e3bf7a8416db519b40b1c23"
# Same digest as docker.io/valkey/valkey:9, served from GitHub's registry,
# which stays reachable where Docker Hub answers 403 (for example Iran).
REDIS_IMAGE = "ghcr.io/valkey-io/valkey:9@sha256:418652cfb58ef879d4978c33553735d7147016032d5aefaa14c828e611eb9dfd"


def require_compatible_immich(cfg, manifest=None):
    """Never silently change versions/mount layouts for a populated installation."""
    for subpath in (cfg.modules.immich.upload_subpath,'immich/pgdata','immich/model-cache'):
        folder=Path(cfg.storage.live_path)/subpath
        if folder.resolve()!=folder.absolute():
            raise ValueError('Redirected Immich storage requires separate review before deployment')
    name = cfg.modules.immich.server_container
    result = run_cmd(["docker", "ps", "-aq", "--filter", "name=^/" + re.escape(name) + "$"], timeout=10)
    if result.returncode:
        raise ValueError("Cannot inspect Immich version safely; no application update was performed")
    ids = result.stdout.split()
    if ids:
        inspected = run_cmd(["docker", "inspect", *ids], timeout=10)
        try:
            rows = json.loads(inspected.stdout) if inspected.returncode == 0 else []
            if len(rows) != 1 or rows[0]["Config"]["Image"] != SERVER_IMAGE:
                raise ValueError()
            library = str(Path(cfg.storage.live_path) / cfg.modules.immich.upload_subpath)
            if not any(m.get("Destination") == "/data" and m.get("Source") == library and m.get("Type") == "bind" for m in rows[0]["Mounts"]):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise ValueError("Existing Immich uses an unverified version or storage layout. Keep it intact; a verified backup and a separate version migration are required before Hub deployment or update") from None
    else:
        for folder in (Path(cfg.storage.live_path) / cfg.modules.immich.upload_subpath, Path(cfg.storage.live_path) / "immich/pgdata"):
            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise ValueError("Immich data already exists without a verified application container; restore or review it separately before deployment")
    if manifest is not None:
        import yaml
        document = yaml.safe_load(Path(manifest).read_text())
        services = document.get("services", {}) if isinstance(document, dict) else {}
        expected_mount = str(Path(cfg.storage.live_path) / cfg.modules.immich.upload_subpath) + ":/data"
        if (services.get("immich-server", {}).get("image") != SERVER_IMAGE
                or expected_mount not in services.get("immich-server", {}).get("volumes", [])
                or services.get("database", {}).get("image") != DATABASE_IMAGE):
            raise ValueError("The existing Immich manifest is outside the verified version/storage profile; no images were pulled or containers recreated")
