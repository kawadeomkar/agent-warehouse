"""Which of lib/'s files import Ansible: those ALLOWED names and no other (card K27).

The controller's package reads no setting through Ansible and runs no play with Ansible's own engine: what imports it
is what Ansible itself loads in layer 1's child (the guest's callback and lookup), and what draws the repository's own
`just lint` and `just test` (run/parts.py, tools/live's, Open point 10). An import anywhere in a file counts, at its top
or inside a function, by `import`, `from` or importlib's import_module given a literal name.
"""

from __future__ import annotations

import ast

import pytest
from harness import REPO, repo_files

ALLOWED = {
    # Layer 1's callback, which Ansible loads in the play's child (guest/layer1.py).
    "lib/claude_vm/guest/ansible/callback_plugins/aw_events.py",
    # Layer 1's lookup of a secret the run hands the play, loaded there too.
    "lib/claude_vm/guest/ansible/lookup_plugins/aw_secret.py",
    # The helper's modules and what they share, which import ansible.module_utils as the script defines it on a machine,
    # with no Ansible there (guest/bundle.py).
    "lib/claude_vm/guest/helper/account.py",
    "lib/claude_vm/guest/helper/claude_config_carry.py",
    "lib/claude_vm/guest/helper/claude_config_info.py",
    "lib/claude_vm/guest/helper/claude_sessions_copy.py",
    "lib/claude_vm/guest/helper/claude_sessions_info.py",
    "lib/claude_vm/guest/helper/git_checkouts.py",
    "lib/claude_vm/guest/helper/git_checkouts_info.py",
    "lib/claude_vm/guest/helper/git_sync.py",
    "lib/claude_vm/guest/helper/git_sync_apply.py",
    "lib/claude_vm/guest/helper/git_sync_info.py",
    "lib/claude_vm/guest/helper/keylines.py",
    "lib/claude_vm/guest/helper/marker.py",
    "lib/claude_vm/guest/helper/runlock.py",
    "lib/claude_vm/guest/helper/status_probe.py",
    # tools/live's run in parts, which draws ansible-lint's and Molecule's output with Ansible's display.
    "lib/claude_vm/run/parts.py",
}


def _imports_ansible(source: str) -> bool:
    """Whether source imports ansible or a module of it anywhere."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] if node.level == 0 else []
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "import_module":
            names = [arg.value for arg in node.args[:1] if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        else:
            continue
        if any(name.split(".")[0] == "ansible" for name in names):
            return True
    return False


def test_only_the_listed_files_of_lib_import_ansible() -> None:
    texts = {path: path.read_text() for path in repo_files("lib", untracked=True) if path.suffix == ".py"}
    found = {
        str(path.relative_to(REPO)) for path, text in texts.items() if "ansible" in text and _imports_ansible(text)
    }
    assert found == ALLOWED


@pytest.mark.parametrize(
    ("source", "imports"),
    [
        ("import ansible", True),
        ("from ansible.utils.display import Display", True),
        ("def f():\n    import ansible.constants as C", True),
        ("import importlib\nimportlib.import_module('ansible.template')", True),
        ("from importlib import import_module\nimport_module('ansible')", True),
        ("import ansible_lint", False),
        ("from .ansible import x", False),
        ("from claude_vm.guest import ansible", False),
        ("text = 'import ansible'", False),
    ],
)
def test_the_scan_finds_an_import_of_ansible_wherever_it_is_made(source: str, imports: bool) -> None:
    assert _imports_ansible(source) is imports
