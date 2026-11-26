"""Fixed FileBrowser Quantum profile; no implicit migration of existing databases."""
import json
import re
from pathlib import Path

from .runner import run_cmd

FILEBROWSER_IMAGE = 'ghcr.io/gtsteffaniak/filebrowser:2.0.2-stable@sha256:de2b4c4d18485ea202ab2cdada5bd25d8f0b8ed071712c8216a67194c31285ae'


def data_directory(cfg):
    return Path(cfg.storage.live_path)/'appdata/filebrowser'


def require_compatible_filebrowser(cfg, manifest=None):
    ids = run_cmd(['docker','ps','-aq','--filter','name=^/'+re.escape(cfg.modules.filebrowser.container)+'$'],timeout=10)
    if ids.returncode:
        raise ValueError('Cannot inspect FileBrowser safely; no deployment was performed')
    directory = data_directory(cfg)
    if directory.resolve()!=directory.absolute():
        raise ValueError('Redirected FileBrowser data requires separate review')
    if ids.stdout.strip():
        result = run_cmd(['docker','inspect',*ids.stdout.split()],timeout=10)
        try:
            rows = json.loads(result.stdout)
            if result.returncode or len(rows)!=1 or rows[0]['Config']['Image']!=FILEBROWSER_IMAGE:
                raise ValueError()
            if not any(m.get('Type')=='bind' and m.get('Source')==str(directory) and m.get('Destination')=='/home/filebrowser/data' for m in rows[0]['Mounts']):
                raise ValueError()
        except (ValueError,KeyError,TypeError):
            raise ValueError('Existing FileBrowser version or storage is outside the fixed profile. Preserve it and review migration separately') from None
    elif directory.exists() and (not directory.is_dir() or any(p.name!='config.yaml' for p in directory.iterdir())):
        raise ValueError('Existing FileBrowser data has no verified application container; automatic deployment was refused')
    if manifest is not None:
        import yaml
        document=yaml.safe_load(Path(manifest).read_text(encoding='utf-8'))
        service=(document or {}).get('services',{}).get('filebrowser',{})
        if service.get('image')!=FILEBROWSER_IMAGE or str(directory)+':/home/filebrowser/data' not in service.get('volumes',[]):
            raise ValueError('FileBrowser manifest requires separate version/storage review')
