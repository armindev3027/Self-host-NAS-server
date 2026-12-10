#!/usr/bin/env python3
"""Apply the published-port firewall policy as soon as Docker has started.

Runs as docker.service ExecStartPost (failures are ignored there so Docker is
never blocked); the control worker re-checks the policy every minute.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import load_config
from app.services.published_port_guard import ensure_published_port_guard


if __name__ == "__main__":
    result = ensure_published_port_guard(load_config())
    print(json.dumps(result))
    raise SystemExit(0 if result["ok"] else 1)
