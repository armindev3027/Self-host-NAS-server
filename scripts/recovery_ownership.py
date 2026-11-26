#!/usr/bin/env python3
"""Prepare private ownership copies; never publish shares or enable access."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import load_config
from app.operations import OperationBusy,RecoveryRequired,CoordinationUnavailable
from app.services.recovery_ownership import preview,prepare,verify


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('staged_directory');parser.add_argument('parent',nargs='?');parser.add_argument('name',nargs='?')
    parser.add_argument('--account',action='append',metavar='SOURCE=TARGET')
    action=parser.add_mutually_exclusive_group()
    action.add_argument('--prepare',action='store_true');action.add_argument('--verify-journal',metavar='PATH')
    parser.add_argument('--version')
    args=parser.parse_args()
    if os.name!='posix' or os.geteuid()!=0:parser.error('Run locally as Linux root')
    if args.prepare and not args.version:parser.error('--prepare requires the reviewed --version')
    if args.verify_journal:
        if args.parent or args.name or args.account or args.version:parser.error('--verify-journal accepts only the staged directory and journal path')
    elif not args.parent or not args.name or not args.account:parser.error('Preview/preparation requires parent, name and explicit --account mappings')
    bindings={}
    for pair in args.account or []:
        old,separator,new=pair.partition('=')
        if not separator or not old or not new or old in bindings:parser.error('Map each source account once')
        bindings[old]=new
    try:
        if args.verify_journal:result=verify(args.staged_directory,args.verify_journal)
        else:
            cfg=load_config()
            result=prepare(cfg,args.staged_directory,args.parent,args.name,bindings,args.version) if args.prepare else preview(cfg,args.staged_directory,args.parent,args.name,bindings)
    except (OSError,ValueError,KeyError,TypeError,OperationBusy,RecoveryRequired,CoordinationUnavailable):
        print(json.dumps({'ownership_prepared':False,'access_enabled':False,'error':'Ownership preparation is unconfirmed. Review the staged data, supported private-share policy, locked target accounts, storage and operation history. Originals and partial copies were retained.'}))
        raise SystemExit(1)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
