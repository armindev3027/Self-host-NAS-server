#!/usr/bin/env python3
"""Prepare a private Samba credential bundle, without running or publishing it."""
import argparse
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import load_config
from app.operations import OperationBusy,RecoveryRequired,CoordinationUnavailable
from app.services.recovery_credentials import preview,prepare,verify,TransferError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('staged_directory');parser.add_argument('account_journal');parser.add_argument('name')
    action=parser.add_mutually_exclusive_group();action.add_argument('--prepare',action='store_true');action.add_argument('--verify',action='store_true')
    parser.add_argument('--version');args=parser.parse_args()
    if os.name!='posix' or os.geteuid()!=0:parser.error('Run locally as Linux root')
    if args.prepare and not args.version:parser.error('--prepare requires the reviewed --version')
    try:
        cfg=load_config()
        result=verify(cfg,args.staged_directory,args.account_journal,args.name) if args.verify else prepare(cfg,args.staged_directory,args.account_journal,args.name,args.version) if args.prepare else preview(cfg,args.staged_directory,args.account_journal,args.name)
    except TransferError as error:
        print(json.dumps({'credentials_prepared':False,'access_enabled':False,'code':error.code,'error':str(error)}));raise SystemExit(1)
    except (OSError,ValueError,TypeError,KeyError,OperationBusy,RecoveryRequired,CoordinationUnavailable):
        print(json.dumps({'credentials_prepared':False,'access_enabled':False,'error':'Private credential preparation is unconfirmed. Review staging, the successful account journal, stopped Samba and operation history.'}));raise SystemExit(1)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
