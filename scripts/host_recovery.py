#!/usr/bin/env python3
"""Plan or copy verified staged data to fresh folders without live activation."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import load_config
from app.services.host_recovery import preview,copy_data
from app.operations import OperationBusy,RecoveryRequired,CoordinationUnavailable


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('staged_directory')
    parser.add_argument('--target',action='append',required=True,metavar='SOURCE=/absolute/fresh-folder')
    parser.add_argument('--copy',action='store_true',help='Copy into fresh private folders; never activate services')
    parser.add_argument('--version',help='Version from the reviewed preview; required with --copy')
    args=parser.parse_args()
    if os.name!='posix' or os.geteuid()!=0:parser.error('Run locally as root on the recovery Linux host')
    if args.copy and not args.version:parser.error('--copy requires the reviewed --version')
    targets={}
    for item in args.target:
        name,separator,path=item.partition('=')
        if not separator or not name or not path or name in targets:parser.error('Specify each SOURCE=/absolute/fresh-folder once')
        targets[name]=path
    try:
        cfg=load_config()
        result=copy_data(cfg,args.staged_directory,targets,args.version) if args.copy else preview(cfg,args.staged_directory,targets)
    except (OSError,ValueError,TypeError,KeyError,OperationBusy,RecoveryRequired,CoordinationUnavailable):
        print(json.dumps({'verified':False,'activation_performed':False,'error':'Recovery is unconfirmed. Review staging, mappings, free space, stopped writers and operation history. Originals and any partial destinations were retained.'}))
        raise SystemExit(1)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
