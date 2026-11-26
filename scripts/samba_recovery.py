#!/usr/bin/env python3
"""Read-only LAN identity recovery plan from a verified encrypted staging folder."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.services.samba_identity import preview,staged_snapshot


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('staged_directory')
    parser.add_argument('--rename',action='append',default=[],metavar='OLD=NEW')
    args=parser.parse_args()
    if os.name!='posix' or os.geteuid()!=0:parser.error('Run locally as root on the recovery Linux host')
    mapping={}
    for pair in args.rename:
        old,separator,new=pair.partition('=')
        if not separator or not old or not new or old in mapping:parser.error('Use each OLD=NEW mapping once')
        mapping[old]=new
    try:
        result=preview(staged_snapshot(args.staged_directory),mapping)
    except (OSError,ValueError,TypeError,KeyError):
        print(json.dumps({'eligible':False,'activation_performed':False,'error':'Recovery metadata is unavailable, changed or unsupported; no users or services were changed'}))
        raise SystemExit(1)
    print(json.dumps(result,indent=2))
    if not result['eligible']:raise SystemExit(2)


if __name__=='__main__':main()
