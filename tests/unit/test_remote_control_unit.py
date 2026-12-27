"""Remote Control's service unit renders as it did for every VM: a service unit whose text changed is restarted on the
next configure, which ends every Remote Control session under it, on every VM at once. Layer 2 renders it
(guest/layer2/remote_control.py's render), here in process with the values a VM has, held byte for byte to the text 2.5
shipped for them (tests/unit/units/, kept verbatim); and with a value systemd would expand, quoted as systemd reads it.
The path unit is not held to 2.5's text: layer 2 renders it only while the login is the one thing missing, when the
service is stopped, and a changed one is installed and reloaded, never restarted, so its words end no session."""

from __future__ import annotations

from pathlib import Path

import pytest

from claude_vm.guest.layer2 import remote_control

SERVICE = "claude-remote-control.service"
BEFORE = Path(__file__).resolve().parent / "units"
VALUES = {
    "ansible_managed": "Ansible managed",
    "claude_code_user": "dev",
    "claude_code_home": "/home/dev",
    "claude_code_remote_control_bin": "/home/dev/.local/bin/claude",
    "claude_code_remote_control_target_dir": "/home/dev/projects",
    "claude_code_remote_control_name": "alpha",
    "claude_code_remote_control_permission_mode": "default",
    "claude_code_remote_control_spawn": "same-dir",
    "claude_code_remote_control_service": "claude-remote-control",
}


def test_a_vm_s_units_render_as_they_did():
    assert remote_control.render(f"{SERVICE}.j2", VALUES) == (BEFORE / f"{SERVICE}.2.5").read_text()


@pytest.mark.parametrize(
    ("name", "said"),
    [("web 2", '--name "web 2"'), ("web%h", '--name "web%%h"'), ("a,b", "--name a,b"), ("$HOME", '--name "$$HOME"')],
)
def test_a_value_systemd_would_split_or_expand_is_quoted_as_systemd_reads_it(name, said):
    service = remote_control.render(f"{SERVICE}.j2", {**VALUES, "claude_code_remote_control_name": name})
    (start,) = [line for line in service.splitlines() if line.startswith("ExecStart=")]
    assert said in start, start
    if "%" in name:
        (description,) = [line for line in service.splitlines() if line.startswith("Description=")]
        assert "%%" in description, description
