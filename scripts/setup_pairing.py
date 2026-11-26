#!/usr/bin/env python3
"""Show/rotate the local first-owner code; refuses to reset initialized accounts."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.services.setup_pairing import ensure_token

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rotate',action='store_true')
    value=ensure_token(rotate=parser.parse_args().rotate)
    if value:
        print(value)
