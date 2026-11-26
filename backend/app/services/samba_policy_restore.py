"""Restore supported user fields only inside a new private credential bundle."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from . import samba_policy as policy


def fingerprint(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def private_config(bundle, *, netbios='NASRECOVERY', workgroup='WORKGROUP'):
    if any(not isinstance(value,str) or not re.fullmatch('[A-Z0-9][A-Z0-9_-]{0,'+str(limit-1)+'}',value) for value,limit in ((netbios,63),(workgroup,15))):
        raise ValueError('Canonical standalone NetBIOS/workgroup names are required')
    lines = ['[global]', 'server role = standalone server', 'security = user', 'workgroup = '+workgroup, 'netbios name = '+netbios,
             'map to guest = Never', 'server min protocol = SMB2', 'interfaces = 127.0.0.1', 'bind interfaces only = yes',
             'smb ports = 1445', 'disable netbios = yes', 'load printers = no', 'passdb backend = tdbsam:' + str(bundle/'private/passdb.tdb')]
    for key, directory in [('private dir','private'), ('state directory','state'), ('lock directory','lock'),
                           ('cache directory','cache'), ('pid directory','pid'), ('ncalrpc dir','rpc')]:
        lines.append(key + ' = ' + str(bundle/directory))
    return ('\n'.join(lines)+'\n').encode()


def guard(config, root_fd, *, netbios='NASRECOVERY', workgroup='WORKGROUP'):
    config = Path(config); bundle = config.parent
    if config.name != 'smb.conf' or not bundle.is_absolute() or bundle.resolve() != bundle.absolute() or bundle.parent.name != 'recovery-credentials' or not re.fullmatch('[a-z][a-z0-9_-]{1,48}', bundle.name):
        raise ValueError('Select a canonical private credential preparation')
    for parent in (bundle.parent, bundle.parent.parent):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('Private preparation parents changed')
    opened = os.fstat(root_fd); current = bundle.lstat()
    if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino) or current.st_uid != 0 or stat.S_IMODE(current.st_mode) != 0o700 or os.listxattr(root_fd):
        raise ValueError('Private preparation gate changed')
    if any(os.path.lexists(bundle/name) for name in ('credentials-ready.json','candidate-ready.json','main-clone-ready.json')):
        raise ValueError('Never modify an already sealed private bundle')
    for path in (bundle, *bundle.rglob('*')):
        info = path.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or info.st_dev != opened.st_dev or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)) or stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise ValueError('Private preparation inventory is unsafe')
    if config.stat().st_size > 65536 or config.read_bytes() != private_config(bundle,netbios=netbios,workgroup=workgroup):
        raise ValueError('Only the generated private configuration is supported')
    if not (bundle/'private/passdb.tdb').is_file():
        raise ValueError('Import portable credentials before policy restoration')


def restore_database(database, document, expected_accounts, check):
    """Globals were applied to the private config before this fresh SDK process."""
    names = [row['name'] for row in expected_accounts]
    policy.validate(document, names)
    check()
    # Validate the exact imported NT/password generation before any user update.
    policy.capture_database(database, expected_accounts)
    if dict(database.get_account_policy()) != document['global']:
        raise ValueError('Private global policies were not restored exactly')
    for row in expected_accounts:
        check()
        user = database.getsampwnam(row['name']); saved = document['accounts'][row['name']]
        for field in (*policy.COUNT_FIELDS, 'workstations', 'logon_divs', 'hours_len'):
            setattr(user, field, saved[field])
        user.hours = [b if b < 128 else b-256 for b in bytes.fromhex(saved['hours'])]
        user.pw_history = bytes.fromhex(saved['pw_history'])
        for field in policy.TIME_FIELDS:
            if field != 'pass_must_change_time':
                setattr(user, field, saved[field])
        # pass_must_change_time is derived/read-only in the supported bindings.
        # Never ignore its value: the full comparison below must still match it.
        database.update_sam_account(user)
    return verify_database(database, document, expected_accounts, check)


def verify_database(database, document, expected_accounts, check):
    policy.validate(document, [row['name'] for row in expected_accounts])
    check()
    actual = policy.capture_database(database, expected_accounts)
    if actual != document:
        raise ValueError('Private user policies differ after restoration')
    check()
    return {'format': 1, 'policies_verified': True, 'policy_fingerprint': fingerprint(document)}
