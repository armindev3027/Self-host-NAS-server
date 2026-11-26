#!/usr/bin/env python3
"""Reserve locked nologin Linux accounts; do not import credentials or activate shares."""
import argparse
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import load_config
from app.operations import OperationBusy,RecoveryRequired,CoordinationUnavailable
from app.services.recovery_accounts import preview,create,TransferError


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('staged_directory')
    parser.add_argument('--account',action='append',required=True,metavar='SOURCE=FRESH_NAME')
    parser.add_argument('--create',action='store_true');parser.add_argument('--version');args=parser.parse_args()
    if os.name!='posix' or os.geteuid()!=0:parser.error('Run locally as Linux root')
    if args.create and not args.version:parser.error('--create requires the reviewed --version')
    mapping={}
    for pair in args.account:
        old,separator,new=pair.partition('=')
        if not separator or not old or not new or old in mapping:parser.error('Map each source account once')
        mapping[old]=new
    try:
        cfg=load_config();result=create(cfg,args.staged_directory,mapping,args.version) if args.create else preview(cfg,args.staged_directory,mapping)
    except TransferError as error:
        print(json.dumps({'creation_confirmed':False,'access_enabled':False,'code':error.code,'error':str(error)}));raise SystemExit(1)
    except (OSError,ValueError,TypeError,KeyError,OperationBusy,RecoveryRequired,CoordinationUnavailable):
        print(json.dumps({'creation_confirmed':False,'access_enabled':False,'error':'Account creation is unconfirmed; review local providers, stopped Samba and operation history. Reserved IDs and partial identities were retained.'}));raise SystemExit(1)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
