"""Translate a captured private SAM into a guarded destination namespace.

Only fresh locked local identities and the standard domain primary group are
supported. RID allocation modifies the disposable target clone, never the host.
No controller, completion marker, file publication or service start is provided.
"""
from __future__ import annotations

import hashlib
import re

from . import samba_candidate_merge as merge

PATH_FIELDS = ('home_dir','dir_drive','logon_script','profile_path','munged_dial')


def _mapped_paths(saved, name, target_domain):
    old_home = '\\\\' + saved['domain'] + '\\' + name
    new_home = '\\\\' + target_domain + '\\' + name
    if any(saved[field] for field in ('dir_drive','logon_script','munged_dial')) or saved['home_dir'] not in ('',old_home) or saved['profile_path'] not in ('',old_home+'\\profile'):
        raise ValueError('Custom home/profile/script metadata requires separate review')
    return {'home_dir':new_home if saved['home_dir'] else '',
            'profile_path':new_home+'\\profile' if saved['profile_path'] else ''}


def _identities(rows, names, confirm):
    if not isinstance(rows,list) or len(rows) != len(names):
        raise ValueError('Every incoming identity needs its original confirmed mapping')
    by_name = {}; numbers = set(); sources = set()
    for row in rows:
        if not isinstance(row,dict) or set(row) != {'source','target','uid','gid'} or any(not isinstance(row[k],str) or not re.fullmatch(r'[a-z][a-z0-9_-]{1,24}',row[k]) for k in ('source','target')):
            raise ValueError('Invalid confirmed local identity mapping')
        if row['target'] not in names or row['target'] in by_name or row['source'] in sources or any(type(row[k]) is not int or not 20000 <= row[k] < 60000 for k in ('uid','gid')) or row['uid'] != row['gid'] or row['uid'] in numbers:
            raise ValueError('Fresh distinct local identity reservations are required')
        actual = confirm(dict(row))
        if not isinstance(actual,dict) or actual.get('name') != row['target'] or type(actual.get('uid')) is not int or actual['uid'] != row['uid'] or type(actual.get('gid')) is not int or actual['gid'] != row['gid'] or actual.get('unix_password_locked') is not True or actual.get('shell') not in ('/usr/sbin/nologin','/sbin/nologin') or actual.get('groups') != [row['target']]:
            raise ValueError('The current locked local identity differs from its reservation')
        by_name[row['target']] = dict(row); numbers.add(row['uid']); sources.add(row['source'])
    return by_name


def remap_and_merge(target, incoming, target_sid, target_domain, rows, check, confirm, *, make_user=merge.native_user):
    """Use native reserved RIDs, preserving everything except SID/domain labels.

    Caller validates the target SID/domain against its generated configuration,
    binds the original source/journals, holds the private unsealed clone guard,
    and supplies recovery_accounts._confirm (or an equally strict verifier).
    Source names already refer to newly reserved destination UNIX accounts.
    A failure after RID allocation leaves private incomplete work, never ready.
    """
    source = merge.validate_snapshot(incoming)
    before = merge.capture(target,target_sid,check)
    if source['domain_sid'] == target_sid:
        raise ValueError('Use the unchanged-namespace merge for an identical SID namespace')
    if not isinstance(target_domain,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,62}',target_domain):
        raise ValueError('A verified canonical destination NetBIOS name is required')
    if not source['accounts'] or len(before['accounts']) + len(source['accounts']) > 1024 or source['policies']['global'] != before['policies']['global']:
        raise ValueError('Incoming inventory and global account restrictions are incompatible')
    if set(source['accounts']) & set(before['accounts']):
        raise ValueError('Never replace a destination account during SID translation')
    for name,saved in source['accounts'].items():
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,62}',saved['domain']) or saved['nt_username'] not in ('',name):
            raise ValueError('Custom domain, NT name or profile/path metadata requires separate review')
        _mapped_paths(saved,name,target_domain)
    mapped_rows = _identities(rows,set(source['accounts']),confirm)
    translated = merge.validate_snapshot(source)
    translated['domain_sid'] = target_sid
    used = {saved['user_sid'] for saved in before['accounts'].values()}
    mapping = []
    check()
    for name in sorted(source['accounts']):
        check()
        # Native allocator reservations are confined to the unsealed clone.
        # Never infer a RID from UNIX uid or silently recycle a reserved RID.
        rid = target.new_rid()
        check()
        if type(rid) is not int or not 1000 <= rid < 2**32 or target_sid+'-'+str(rid) in used:
            raise ValueError('Native destination RID allocation could not be confirmed')
        sid = target_sid+'-'+str(rid); used.add(sid)
        translated['accounts'][name].update(user_sid=sid,group_sid=target_sid+'-513',domain=target_domain,
                                            **_mapped_paths(source['accounts'][name],name,target_domain))
        mapping.append({**mapped_rows[name],'source_sid':source['accounts'][name]['user_sid'],'target_sid':sid})
    translated = merge.validate_snapshot(translated)
    if _identities(rows,set(source['accounts']),confirm) != mapped_rows or merge.capture(target,target_sid,check) != before:
        raise ValueError('Local identities or destination accounts changed during RID reservation')
    result = merge.merge_database(target,translated,target_sid,check,make_user=make_user)
    if _identities(rows,set(source['accounts']),confirm) != mapped_rows:
        raise ValueError('Local identities changed during private candidate addition')
    check()
    return {**result,'sid_mapping_verified':True,'mapping':mapping,
            'source_fingerprint':hashlib.sha256(merge._encode(source)).hexdigest(),
            'destination_before_fingerprint':hashlib.sha256(merge._encode(before)).hexdigest()}
