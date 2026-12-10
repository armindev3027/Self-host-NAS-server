"""Restrict Docker-published app ports to the dashboard's trusted networks.

Docker publishes container ports with its own iptables rules, which run before
UFW, so a host firewall does not protect them. The Caddy policy only covers
the dashboard, so Immich's direct port would be open to every network that
can reach the host. Keep a dedicated chain, jumped to first from DOCKER-USER:
it returns (lets through) trusted sources and drops everyone else for the
ports this NAS publishes. Other DOCKER-USER rules are never changed.

Docker publishes these ports on IPv4 only (see ``render_immich_compose``), so
an iptables chain covers them completely.
"""
from __future__ import annotations

import logging
from ipaddress import IPv4Network, ip_network

from ..config import HubConfig
from .runner import run_cmd

CHAIN = "SELFHOST-NAS-PORTS"
PARENT = "DOCKER-USER"
_LOGGER = logging.getLogger(__name__)
_last_state: str | None = None


def published_ports(cfg: HubConfig) -> list[int]:
    """Host ports of Hub-managed apps that Docker publishes on every interface."""
    immich = cfg.modules.immich
    if immich.enabled and immich.managed_by_hub and 0 < int(immich.port) < 65536:
        return [int(immich.port)]
    return []


def trusted_ipv4_sources(cfg: HubConfig) -> list[str]:
    networks = [ip_network("127.0.0.0/8")]
    networks.extend(ip_network(entry) for entry in cfg.app.trusted_networks)
    return list(dict.fromkeys(str(net) for net in networks if isinstance(net, IPv4Network)))


def desired_rules(cfg: HubConfig) -> list[list[str]]:
    """Rule specs for CHAIN, in order. Match the original destination port, so
    the rule sees the host port the client connected to, before Docker's DNAT."""
    rules: list[list[str]] = []
    for port in published_ports(cfg):
        match = ["-p", "tcp", "-m", "conntrack", "--ctorigdstport", str(port), "--ctdir", "ORIGINAL"]
        rules.extend(["-s", source, *match, "-j", "RETURN"] for source in trusted_ipv4_sources(cfg))
        rules.append([*match, "-j", "DROP"])
    return rules


def _iptables(*args: str):
    return run_cmd(["iptables", "-w", "5", *args], timeout=10)


def _chain_matches(rules: list[list[str]]) -> bool:
    listed = _iptables("-S", CHAIN)
    if listed.returncode != 0:
        return False
    present = [line for line in listed.stdout.splitlines() if line.startswith("-A ")]
    if len(present) != len(rules):
        return False
    return all(_iptables("-C", CHAIN, *rule).returncode == 0 for rule in rules)


def _rebuild_chain(rules: list[list[str]]) -> None:
    if _iptables("-S", CHAIN).returncode != 0:
        created = _iptables("-N", CHAIN)
        if created.returncode != 0:
            raise RuntimeError(created.stderr.strip() or "could not create the port policy chain")
    # Append the new policy first, then remove the old rules from the top, so
    # there is no moment when the published port is unfiltered.
    old_count = len([line for line in _iptables("-S", CHAIN).stdout.splitlines() if line.startswith("-A ")])
    for rule in rules:
        added = _iptables("-A", CHAIN, *rule)
        if added.returncode != 0:
            raise RuntimeError(added.stderr.strip() or "could not add a port policy rule")
    for _ in range(old_count):
        removed = _iptables("-D", CHAIN, "1")
        if removed.returncode != 0:
            raise RuntimeError(removed.stderr.strip() or "could not remove an outdated port policy rule")


def ensure_published_port_guard(cfg: HubConfig) -> dict:
    """Idempotently apply the policy. Never raises; the result says what happened."""
    global _last_state
    rules = desired_rules(cfg)
    try:
        if _iptables("-S", PARENT).returncode != 0:
            # No Docker iptables integration (Docker stopped, or a firewall
            # backend without DOCKER-USER): nothing is published through it yet.
            result = {"ok": not rules, "state": "unavailable",
                      "detail": "Docker's DOCKER-USER firewall chain is not available"}
        else:
            if not _chain_matches(rules):
                _rebuild_chain(rules)
            if _iptables("-C", PARENT, "-j", CHAIN).returncode != 0:
                jumped = _iptables("-I", PARENT, "1", "-j", CHAIN)
                if jumped.returncode != 0:
                    raise RuntimeError(jumped.stderr.strip() or "could not link the port policy chain")
            result = {"ok": True, "state": "applied" if rules else "idle",
                      "detail": f"Published ports {published_ports(cfg)} limited to trusted networks" if rules else "No published app ports"}
    except Exception as exc:  # A firewall failure must not stop the guardian.
        result = {"ok": False, "state": "failed", "detail": str(exc)}
    if result["state"] != _last_state:
        _last_state = result["state"]
        log = _LOGGER.info if result["ok"] else _LOGGER.warning
        log("Published port policy: %s (%s)", result["state"], result["detail"])
    return result
