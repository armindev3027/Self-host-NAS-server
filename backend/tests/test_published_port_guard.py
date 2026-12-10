from app.config import HubConfig
from app.services import published_port_guard as guard, stack_generator
from app.services.runner import CmdResult


class FakeIptables:
    """Minimal iptables model: chains of rule-spec lists, -S/-C/-A/-I/-D/-N."""

    def __init__(self, docker_user=True):
        self.chains = {"DOCKER-USER": [["-j", "RETURN"]]} if docker_user else {}
        self.calls = []

    def __call__(self, argv, **kwargs):
        assert argv[:3] == ["iptables", "-w", "5"]
        self.calls.append(argv[3:])
        op, chain, *rest = argv[3:]
        rules = self.chains.get(chain)
        if op == "-N":
            if rules is not None:
                return CmdResult(1, "", "Chain already exists")
            self.chains[chain] = []
            return CmdResult(0, "", "")
        if rules is None:
            return CmdResult(1, "", "No chain/target/match by that name")
        if op == "-S":
            return CmdResult(0, "\n".join([f"-N {chain}", *(f"-A {chain} " + " ".join(r) for r in rules)]), "")
        if op == "-C":
            return CmdResult(0 if rest in rules else 1, "", "")
        if op == "-A":
            rules.append(rest)
        elif op == "-I":
            rules.insert(int(rest[0]) - 1, rest[1:])
        elif op == "-D":
            rules.pop(int(rest[0]) - 1)
        return CmdResult(0, "", "")


def immich_cfg(**networks):
    cfg = HubConfig()
    cfg.modules.immich.enabled = True
    cfg.modules.immich.managed_by_hub = True
    cfg.app.trusted_networks = networks.get("trusted", ["192.168.0.0/16", "fc00::/7"])
    return cfg


def test_policy_allows_trusted_ipv4_sources_and_drops_the_rest(monkeypatch):
    fake = FakeIptables()
    monkeypatch.setattr(guard, "run_cmd", fake)
    result = guard.ensure_published_port_guard(immich_cfg())
    assert result["ok"] and result["state"] == "applied"
    match = ["-p", "tcp", "-m", "conntrack", "--ctorigdstport", "2283", "--ctdir", "ORIGINAL"]
    assert fake.chains[guard.CHAIN] == [
        ["-s", "127.0.0.0/8", *match, "-j", "RETURN"],
        ["-s", "192.168.0.0/16", *match, "-j", "RETURN"],  # IPv6 entries are skipped
        [*match, "-j", "DROP"],
    ]
    # Our chain runs first; the owner's own DOCKER-USER rules stay after it.
    assert fake.chains["DOCKER-USER"] == [["-j", guard.CHAIN], ["-j", "RETURN"]]


def test_policy_is_idempotent_and_follows_setting_changes(monkeypatch):
    fake = FakeIptables()
    monkeypatch.setattr(guard, "run_cmd", fake)
    cfg = immich_cfg()
    guard.ensure_published_port_guard(cfg)
    fake.calls.clear()
    guard.ensure_published_port_guard(cfg)
    assert not any(call[0] in ("-A", "-I", "-D", "-N") for call in fake.calls)
    assert fake.chains["DOCKER-USER"].count(["-j", guard.CHAIN]) == 1

    cfg.modules.immich.port = 3000
    cfg.app.trusted_networks = ["10.10.10.0/24"]
    guard.ensure_published_port_guard(cfg)
    assert [rule[1] for rule in fake.chains[guard.CHAIN][:-1]] == ["127.0.0.0/8", "10.10.10.0/24"]
    assert all("3000" in rule for rule in fake.chains[guard.CHAIN])

    cfg.modules.immich.enabled = False
    assert guard.ensure_published_port_guard(cfg)["state"] == "idle"
    assert fake.chains[guard.CHAIN] == []


def test_rebuild_never_leaves_the_port_unfiltered(monkeypatch):
    fake = FakeIptables()
    monkeypatch.setattr(guard, "run_cmd", fake)
    cfg = immich_cfg()
    guard.ensure_published_port_guard(cfg)
    cfg.app.trusted_networks = ["10.0.0.0/8"]
    seen = []
    original = fake.__call__
    def watch(argv, **kwargs):
        result = original(argv, **kwargs)
        seen.append(any(rule[-1] == "DROP" for rule in fake.chains[guard.CHAIN]))
        return result
    monkeypatch.setattr(guard, "run_cmd", watch)
    guard.ensure_published_port_guard(cfg)
    assert all(seen)


def test_missing_docker_chain_is_reported_and_never_raises(monkeypatch):
    monkeypatch.setattr(guard, "run_cmd", FakeIptables(docker_user=False))
    result = guard.ensure_published_port_guard(immich_cfg())
    assert not result["ok"] and result["state"] == "unavailable"
    cfg = immich_cfg()
    cfg.modules.immich.enabled = False
    assert guard.ensure_published_port_guard(cfg)["ok"]

    def broken(argv, **kwargs):
        raise OSError("iptables missing")
    monkeypatch.setattr(guard, "run_cmd", broken)
    assert guard.ensure_published_port_guard(immich_cfg())["state"] == "failed"


def test_adopted_external_immich_is_left_alone():
    cfg = immich_cfg()
    cfg.modules.immich.managed_by_hub = False
    assert guard.desired_rules(cfg) == []


def test_docker_dropin_applies_policy_after_start_without_blocking_docker(cfg_env):
    cfg = HubConfig()
    files = stack_generator.render_mount_guards(cfg)
    docker = files[stack_generator.get_systemd_dir() / "docker.service.d" / "mounts.conf"].decode()
    assert "ExecStartPost=-/opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/port_guard.py\n" in docker
    smbd = files[stack_generator.get_systemd_dir() / "smbd.service.d" / "mounts.conf"].decode()
    assert "port_guard" not in smbd
    cfg.modules.immich.enabled = False
    files = stack_generator.render_mount_guards(cfg)
    assert b"port_guard" not in files[stack_generator.get_systemd_dir() / "docker.service.d" / "mounts.conf"]


def test_immich_is_published_on_ipv4_only():
    from app.services.stack_orchestrator import render_immich_compose
    assert '- "0.0.0.0:2283:2283"' in render_immich_compose(HubConfig(), {"tier": "balanced"})
