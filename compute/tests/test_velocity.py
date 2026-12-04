import base64
import json
from pathlib import Path

import pytest

from kernel_compute.cli import configuration, main, parser, provider_factory
from kernel_compute.common import digest
from kernel_compute.models import VelocityConfig, WaterlooConfig
from kernel_compute.providers import remote


def test_velocity_registration_and_configuration(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.toml"
    config.write_text('[providers.velocity]\nuser = "researcher"\naccount = "students"\n')
    monkeypatch.setenv("KCOMPUTE_SSH_USER", "datasci-user")
    monkeypatch.delenv("KCOMPUTE_VELOCITY_SSH_USER", raising=False)
    args = parser().parse_args(["doctor", "--provider", "velocity", "--config", str(config)])
    provider = configuration(args)
    assert provider.config.user == "researcher"
    assert provider.config.host == "max-velocity.uwaterloo.ca"
    assert provider.config.node is None
    restored = provider_factory(provider.id, provider.snapshot())
    assert restored.snapshot() == provider.snapshot()
    monkeypatch.setenv("KCOMPUTE_VELOCITY_SSH_USER", "velocity-user")
    assert configuration(args).config.user == "velocity-user"
    assert main(["providers", "list", "--provider", "velocity", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out)[0]["id"] == "velocity"


@pytest.mark.parametrize(
    "model,provider_id,node",
    [
        (VelocityConfig, "velocity", None),
        (WaterlooConfig, "waterloo-datasci", "gpu-8-vm"),
    ],
)
def test_slurm_setup_submit_and_recovery(tmp_path, monkeypatch, model, provider_id, node):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    config = model(account="students", qos="normal").model_dump()
    calls = []

    def run(args):
        calls.append(args)
        assert args[0] == "sbatch"
        return "123;cluster"

    monkeypatch.setattr(remote, "run", run)
    lock = b"test lock"
    lock_hash = digest(lock)
    setup = remote.setup(
        config,
        {
            "lock_hash": lock_hash,
            "lock": base64.b64encode(lock).decode(),
            "bootstrap": "pass",
        },
    )
    assert setup["native_id"] == "123"
    env = remote.environment_path(config, lock_hash)
    (env / "ready.json").write_text("{}")
    run_id = "a" * 32
    directory = remote.run_path(config, run_id)
    directory.mkdir(parents=True)
    request = {
        "provider": provider_id,
        "run_id": run_id,
        "request_hash": "b" * 64,
        "created_at": "2026-12-03T00:00:00+00:00",
        "environment_lock_hash": lock_hash,
        "task": {"resources": {"cpu_cores": 4, "host_memory_gib": 8, "wall_time_s": 60}},
    }
    (directory / "request.json").write_text(json.dumps(request))
    result = remote.submit(config, request)
    assert result["handle"]["provider"] == provider_id
    assert result["handle"]["cluster"] == config["host"]
    for args in calls:
        assert args[args.index("--partition") + 1] == config["partition"]
        assert args[args.index("--account") + 1] == "students"
        assert args[args.index("--qos") + 1] == "normal"
        assert "--gres=gpu:1" in args
        if node:
            assert args[args.index("--nodelist") + 1] == node
        else:
            assert "--nodelist" not in args
    assert len(calls) == 2
    assert remote.submit(config, request) == result
    assert len(calls) == 2


def test_velocity_doctor_queries_partition_without_node(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    calls = []

    def run(args):
        calls.append(args)
        return "slurm 25" if "--version" in args else "max-compute-11|idle|gpu:l40s:3"

    monkeypatch.setattr(remote, "run", run)
    result = remote.dispatch(VelocityConfig().model_dump(), "doctor", {"lock_hash": "a" * 64})
    assert result["node"].startswith("max-compute-11")
    assert not result["environment_ready"]
    assert "--nodes" not in calls[-1]
    assert calls[-1][calls[-1].index("--partition") + 1] == "normal"


@pytest.mark.parametrize("field", ["node", "account", "qos"])
def test_velocity_rejects_unsafe_scheduler_identifiers(field):
    with pytest.raises(ValueError):
        VelocityConfig(**{field: "--bad;command"})
