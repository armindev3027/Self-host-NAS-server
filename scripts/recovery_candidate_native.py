#!/usr/bin/env python3
"""Isolated native processing of unsealed private recovery candidates."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.services import samba_candidate_merge as merge,samba_sid_mapping as mapping,samba_policy_restore as gate
from app.services.samba_local_identity import confirm


def expected_candidate(before,source,rows,proof,domain='NASRECOVERY'):
    if not isinstance(proof,dict) or type(proof.get('format')) is not int or proof['format']!=1 or proof.get('access_enabled') is not False or proof.get('activation_authorized') is not False or proof.get('private_merge_verified') is not True or proof.get('sid_mapping_verified') is not True or type(proof.get('existing_accounts')) is not int or proof['existing_accounts']!=len(before['accounts']) or type(proof.get('added_accounts')) is not int or proof['added_accounts']!=len(source['accounts']):
        raise ValueError('Incomplete native candidate confirmation')
    if proof.get('source_fingerprint')!=hashlib.sha256(merge._encode(source)).hexdigest() or proof.get('destination_before_fingerprint')!=hashlib.sha256(merge._encode(before)).hexdigest():
        raise ValueError('Native confirmation belongs to other inputs')
    approved=mapping._identities(rows,set(source['accounts']),confirm)
    entries=proof.get('mapping')
    if not isinstance(entries,list) or len(entries)!=len(approved):raise ValueError('Incomplete SID mapping')
    translated=merge.validate_snapshot(source);translated['domain_sid']=before['domain_sid'];seen=set()
    used={a['user_sid'] for a in before['accounts'].values()}
    for row in entries:
        name=row.get('target') if isinstance(row,dict) else None
        if name not in approved or name in seen or set(row)!={'source','target','uid','gid','source_sid','target_sid'} or merge._encode({k:row[k] for k in approved[name]})!=merge._encode(approved[name]) or row['source_sid']!=source['accounts'][name]['user_sid']:
            raise ValueError('Unapproved SID mapping')
        saved=translated['accounts'][name]
        saved.update(user_sid=row['target_sid'],group_sid=before['domain_sid']+'-513',domain=domain,**mapping._mapped_paths(saved,name,domain))
        if saved['user_sid'] in used:raise ValueError('Destination SID collision')
        used.add(saved['user_sid']);seen.add(name)
    translated=merge.validate_snapshot(translated)
    expected={'domain_sid':before['domain_sid'],'accounts':{**before['accounts'],**translated['accounts']},'policies':{'format':1,'kind':'samba-native-account-policies','global':before['policies']['global'],'accounts':{**before['policies']['accounts'],**translated['policies']['accounts']}}}
    if len(expected['accounts'])!=len(before['accounts'])+len(source['accounts']) or source['policies']['global']!=before['policies']['global'] or proof.get('candidate_fingerprint')!=hashlib.sha256(merge._encode(expected)).hexdigest():
        raise ValueError('Candidate union differs from approved inputs')
    return expected


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--mode',choices=('capture','merge','verify'),required=True)
    parser.add_argument('--payload-fd',type=int)
    parser.add_argument('--netbios',default='NASRECOVERY');parser.add_argument('--workgroup',default='WORKGROUP')
    args=parser.parse_args();root_fd=None
    try:
        if os.geteuid()!=0:raise ValueError('Root required')
        config=Path(args.config);root_fd=os.open(config.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        check=lambda:gate.guard(config,root_fd,netbios=args.netbios,workgroup=args.workgroup)
        check()
        from samba.samba3 import passdb
        passdb.set_smb_config(str(config));db=passdb.PDB('tdbsam:'+str(config.parent/'private/passdb.tdb'))
        sid=str(passdb.get_global_sam_sid())
        if args.mode=='capture':result=merge.capture(db,sid,check)
        else:
            info=os.fstat(args.payload_fd);seals=fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=0 or not 0<info.st_size<=2*merge.MAX_BYTES or fcntl.fcntl(args.payload_fd,fcntl.F_GET_SEALS)&seals!=seals:raise ValueError('Sealed anonymous input required')
            payload=json.loads(os.pread(args.payload_fd,2*merge.MAX_BYTES+1,0))
            if not isinstance(payload,dict) or set(payload)!=({'before','source','rows'} if args.mode=='merge' else {'before','source','rows','proof'}):raise ValueError('Unexpected candidate payload')
            before=merge.validate_snapshot(payload['before']);source=merge.validate_snapshot(payload['source'])
            if before['domain_sid']!=sid:raise ValueError('Destination namespace changed')
            if args.mode=='merge':
                if merge.capture(db,sid,check)!=before:raise ValueError('Destination baseline changed')
                result=mapping.remap_and_merge(db,source,sid,args.netbios,payload['rows'],check,confirm)
            else:
                expected=expected_candidate(before,source,payload['rows'],payload['proof'],args.netbios)
                if merge._encode(merge.capture(db,sid,check))!=merge._encode(expected):raise ValueError('Fresh native candidate readback failed')
                result={'format':1,'native_readback_verified':True,'candidate_fingerprint':payload['proof']['candidate_fingerprint']}
        print(json.dumps(result,sort_keys=True,separators=(',',':')))
    except Exception:
        print('Private recovery candidate was not confirmed',file=sys.stderr)
        raise SystemExit(1)
    finally:
        if root_fd is not None:os.close(root_fd)


if __name__=='__main__':main()
