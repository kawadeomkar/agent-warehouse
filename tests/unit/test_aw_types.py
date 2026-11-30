"""The type gate, `just lint types`: Pyrefly's strict preset over the new engine's code (toolchain.md, §13).

pyproject.toml's [tool.pyrefly] is its one configuration. Its exemptions are the files that failed the preset when the
gate came, a list that only shrinks: a file leaves it in the change that makes it pass, and a new file is held from its
first commit."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import tomllib

REPO = Path(__file__).resolve().parents[2]
NEW = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")
HELD = (*(f"lib/claude_vm/{package}" for package in NEW), "lib/claude_vm/secret.py", "tools/aw")
EXEMPT_AT_THE_START = frozenset(
    {
        "lib/claude_vm/cli/mcp_backend.py",
        "lib/claude_vm/cli/mcp_runs.py",
        "lib/claude_vm/cli/mcp_serve.py",
        "lib/claude_vm/cli/parse.py",
        "lib/claude_vm/cli/reference.py",
        "lib/claude_vm/cli/status_inputs.py",
        "lib/claude_vm/cli/status_pool.py",
        "lib/claude_vm/engine/access.py",
        "lib/claude_vm/engine/aliases.py",
        "lib/claude_vm/engine/certificate.py",
        "lib/claude_vm/engine/code.py",
        "lib/claude_vm/engine/configure.py",
        "lib/claude_vm/engine/create.py",
        "lib/claude_vm/engine/deploy.py",
        "lib/claude_vm/engine/destroy.py",
        "lib/claude_vm/engine/fleet.py",
        "lib/claude_vm/engine/golden.py",
        "lib/claude_vm/engine/init.py",
        "lib/claude_vm/engine/init_checks.py",
        "lib/claude_vm/engine/release.py",
        "lib/claude_vm/engine/routes.py",
        "lib/claude_vm/engine/template.py",
        "lib/claude_vm/fleet/files.py",
        "lib/claude_vm/fleet/host_verb.py",
        "lib/claude_vm/fleet/hosts.py",
        "lib/claude_vm/fleet/opened.py",
        "lib/claude_vm/fleet/overrides.py",
        "lib/claude_vm/fleet/passthrough.py",
        "lib/claude_vm/fleet/paths.py",
        "lib/claude_vm/fleet/registry.py",
        "lib/claude_vm/fleet/sealed.py",
        "lib/claude_vm/fleet/settings_verb.py",
        "lib/claude_vm/fleet/vault_verb.py",
        "lib/claude_vm/fleet/vaultkey.py",
        "lib/claude_vm/guest/ansible/callback_plugins/aw_events.py",
        "lib/claude_vm/guest/ansible/filter_plugins/aw_filters.py",
        "lib/claude_vm/guest/events.py",
        "lib/claude_vm/guest/export.py",
        "lib/claude_vm/guest/helper/basic.py",
        "lib/claude_vm/guest/helper/clones.py",
        "lib/claude_vm/guest/helper/export.py",
        "lib/claude_vm/guest/helper/main.py",
        "lib/claude_vm/guest/image.py",
        "lib/claude_vm/guest/keys.py",
        "lib/claude_vm/guest/layer1.py",
        "lib/claude_vm/guest/layer2/claude_install.py",
        "lib/claude_vm/guest/layer2/claude_settings.py",
        "lib/claude_vm/guest/layer2/clones.py",
        "lib/claude_vm/guest/layer2/remote_control.py",
        "lib/claude_vm/guest/layer2/tailscale.py",
        "lib/claude_vm/guest/remote.py",
        "lib/claude_vm/guest/signin/tailscale.py",
        "lib/claude_vm/guest/states.py",
        "lib/claude_vm/guest/system.py",
        "lib/claude_vm/guest/variables.py",
        "lib/claude_vm/guest/wiring.py",
        "lib/claude_vm/pve/answers.py",
        "lib/claude_vm/pve/client.py",
        "lib/claude_vm/pve/commands.py",
        "lib/claude_vm/pve/pin.py",
        "lib/claude_vm/pve/record.py",
        "lib/claude_vm/pve/template.py",
        "lib/claude_vm/runs/__init__.py",
        "lib/claude_vm/runs/ask.py",
        "lib/claude_vm/runs/attached.py",
        "lib/claude_vm/runs/children.py",
        "lib/claude_vm/runs/detached.py",
        "lib/claude_vm/runs/job.py",
        "lib/claude_vm/runs/live.py",
        "lib/claude_vm/runs/locks.py",
        "lib/claude_vm/runs/model.py",
        "lib/claude_vm/runs/prune.py",
        "lib/claude_vm/runs/stop.py",
        "lib/claude_vm/runs/view.py",
        "lib/claude_vm/schema/check.py",
        "lib/claude_vm/schema/printer.py",
        "lib/claude_vm/secret.py",
        "lib/claude_vm/ssh/connections.py",
        "lib/claude_vm/ssh/runner.py",
        "lib/claude_vm/vendors/proxy.py",
        "lib/claude_vm/vendors/transport.py",
    }
)


def _config() -> dict:
    return tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pyrefly"]


def _failing(paths: list[str]) -> set[str]:
    """The paths of those given in which the gate's configuration, its exemptions emptied, finds an error."""
    pyrefly = Path(sys.executable).parent / "pyrefly"
    ran = subprocess.run(
        [str(pyrefly), "check", "--config", "pyproject.toml", "--python-interpreter-path", sys.executable]
        + ["--project-excludes", "**/__pycache__/**", "--output-format", "json", *paths],
        cwd=REPO,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert ran.returncode in (0, 1), ran.stderr
    return {error["path"] for error in json.loads(ran.stdout)["errors"]}


def test_the_gate_is_the_strict_preset_over_the_new_code_at_the_floor_s_python():
    config = _config()
    assert config["preset"] == "strict"
    assert config["python-version"] == "3.13"
    assert config["search-path"] == ["lib"]
    assert tuple(config["project-includes"]) == HELD


def test_the_new_code_s_packages_are_every_package_the_gate_holds():
    """A package of the new engine's that the gate leaves out is code no type is checked in."""
    on_disk = {path.parent.name for path in (REPO / "lib" / "claude_vm").glob("*/__init__.py")}
    assert set(NEW) <= on_disk, set(NEW) - on_disk
    tree = ast.parse((REPO / "tools" / "comments").read_text())
    (said,) = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and [getattr(target, "id", "") for target in node.targets] == ["NEW"]
    ]
    assert said == NEW, "the comment rule's new code and the type gate's are one list"


def test_an_exemption_is_one_of_the_files_that_failed_at_the_start_and_still_exists():
    exempt = _config()["project-excludes"]
    assert exempt == sorted(set(exempt)), "the exemptions are sorted, each once"
    added = set(exempt) - EXEMPT_AT_THE_START
    assert not added, f"a file is held from its first commit: fix it rather than exempt it: {sorted(added)}"
    gone = [path for path in exempt if not (REPO / path).is_file()]
    assert not gone, f"take a file that no longer exists off [tool.pyrefly]'s project-excludes: {gone}"


def test_every_exempted_file_still_fails_the_preset():
    exempt = _config()["project-excludes"]
    passing = sorted(set(exempt) - _failing(exempt))
    assert not passing, f"these pass the preset now: take them off [tool.pyrefly]'s project-excludes: {passing}"
