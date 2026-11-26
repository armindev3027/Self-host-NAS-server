#!/usr/bin/env python3
"""Capture a generated private clone; never open the original main SAM."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.services import samba_candidate_merge as merge,samba_policy_restore as policy
from app.services.main_samba_snapshot import unix_bindings


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True);parser.add_argument('--netbios',required=True);parser.add_argument('--workgroup',required=True)
    args=parser.parse_args();fd=None
    try:
        if os.geteuid()!=0:raise ValueError('Root required')
        config=Path(args.config);fd=os.open(config.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        check=lambda:policy.guard(config,fd,netbios=args.netbios,workgroup=args.workgroup)
        check()
        from samba.samba3 import passdb
        passdb.set_smb_config(str(config));db=passdb.PDB('tdbsam:'+str(config.parent/'private/passdb.tdb'))
        sid=str(passdb.get_global_sam_sid())
        names=[row['account_name'] for row in db.search_users(0)];before=unix_bindings(names)
        snapshot=merge.capture(db,sid,check)
        if set(snapshot['accounts'])!=set(names) or unix_bindings(names)!=before:raise ValueError('Local account context changed')
        print(json.dumps({'snapshot':snapshot,'unix':before},sort_keys=True,separators=(',',':')))
    except Exception:
        print('Private main-Samba clone could not be confirmed',file=sys.stderr);raise SystemExit(1)
    finally:
        if fd is not None:os.close(fd)


if __name__=='__main__':main()
