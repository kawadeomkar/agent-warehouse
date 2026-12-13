"""The filters the tracked YAML and templates Ansible reads call (roles/, playbooks/, molecule/, tests/molecule/): each
is Jinja's or Ansible's own, or one of the one adapter's (lib/claude_vm/guest/ansible/filter_plugins/aw_filters.py's
FILTERS), and each of the adapter's is called (docs/architecture/custom-code.md §7.10).

The roles' templates layer 2 renders with a Jinja of its own are held to the filters that Jinja adds: systemd_arg,
which guest/layer2/remote_control.py's render gives. A filter is read wherever Ansible reads one: a templated string, a
bare conditional (when and its like, an assert's that, loop_control's break_when), debug's var, a template file, and
the name map is given."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path

import ansible.plugins.filter
import jinja2
import jinja2.defaults
import jinja2.nodes
import yaml
from harness import REPO, load_module, repo_files

from claude_vm.guest.layer2 import remote_control

FOLDERS = ("roles", "playbooks", "molecule", "tests/molecule")
TESTED = ("when", "until", "failed_when", "changed_when", "that")
# Bare only under their own key: debug's var and loop_control's break_when.
BARE_UNDER = {"var": {"debug", "ansible.builtin.debug"}, "break_when": {"loop_control"}}
ADAPTER = load_module("lib/claude_vm/guest/ansible/filter_plugins/aw_filters.py", "aw_filters_scanned", register=False)
OURS = {name for names in ADAPTER.FILTERS.values() for name in names}
# Templates rendered by a Jinja of the engine's own, never Ansible's, with the filters it adds.
ELSEWHERE = {remote_control.TEMPLATES: {"systemd_arg"}}
ENV = jinja2.Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])


def _ansible_s() -> set[str]:
    names: set[str] = set()
    for found in pkgutil.iter_modules(ansible.plugins.filter.__path__):
        module = importlib.import_module(f"ansible.plugins.filter.{found.name}")
        names |= set(module.FilterModule().filters()) if hasattr(module, "FilterModule") else set()
    return names


BUILT_IN = set(jinja2.defaults.DEFAULT_FILTERS) | _ansible_s()


class _Loader(yaml.SafeLoader):
    """YAML as Ansible reads it: a value tagged !unsafe is never templated, and another of its tags (!vault) is read
    as the scalar it tags."""


_Loader.add_constructor("!unsafe", lambda _loader, _node: None)
_Loader.add_multi_constructor("!", lambda loader, _suffix, node: loader.construct_scalar(node))


def _texts(node: object, key: str = "", under: str = "") -> list[str]:
    if isinstance(node, dict):
        return [text for name, value in node.items() for text in _texts(value, str(name), key)]
    if isinstance(node, list):
        return [text for value in node for text in _texts(value, key, under)]
    bare = key in TESTED or under in BARE_UNDER.get(key, set())
    if not isinstance(node, str) or not (bare or "{{" in node or "{%" in node):
        return []
    return [node if "{{" in node or "{%" in node else "{{ " + node + " }}"]


def _calls(text: str) -> set[str]:
    filters = list(ENV.parse(text).find_all(jinja2.nodes.Filter))
    names = {node.name for node in filters}
    names |= {
        node.args[0].value
        for node in filters
        if node.name == "map" and node.args and isinstance(node.args[0], jinja2.nodes.Const)
    }
    return {name.removeprefix("ansible.builtin.") for name in names}


def _called(paths: list[Path]) -> dict[Path, set[str]]:
    called = {}
    for path in paths:
        text = path.read_text()
        texts = [text] if path.suffix == ".j2" else _texts(list(yaml.load_all(text, Loader=_Loader)))
        called[path] = {name for one in texts for name in _calls(one)}
    return called


def _refused(called: dict[Path, set[str]]) -> list[str]:
    return [
        f"{path.relative_to(REPO) if path.is_relative_to(REPO) else path.name}: {name}"
        for path, names in called.items()
        for name in sorted(names - BUILT_IN - OURS - ELSEWHERE.get(path.parent, set()))
    ]


def test_every_filter_called_is_jinja_s_ansible_s_or_the_adapter_s_and_each_of_the_adapter_s_is_called() -> None:
    paths = [path for path in repo_files(*FOLDERS) if path.suffix in (".yml", ".yaml", ".j2")]
    called = _called(paths)
    assert len(called) > 50 and _refused(called) == []
    by_ansible = {name for path, names in called.items() if path.parent not in ELSEWHERE for name in names}
    assert sorted(OURS - by_ansible) == [], "a filter of the adapter's no tracked file calls: take it out"
    for folder, names in ELSEWHERE.items():
        assert {name for path, found in called.items() if path.parent == folder for name in found} & names == names
        assert all(f'environment.filters["{name}"]' in inspect.getsource(remote_control.render) for name in names)


def test_the_scan_sees_each_way_a_filter_is_called(tmp_path) -> None:
    tasks = tmp_path / "main.yml"
    tasks.write_text(
        yaml.safe_dump(
            [
                {"name": "a", "ansible.builtin.debug": {"msg": "{{ x | one_line | ansible.builtin.to_json }}"}},
                {"name": "b", "ansible.builtin.assert": {"that": ["y | map('route_said')"]}, "when": "z | vm_hop"},
                {"name": "c", "ansible.builtin.debug": {"var": "v | known_hosts_due"}},
                {"name": "d", "debug": {"msg": "e"}, "loop": [1], "loop_control": {"break_when": ["i | unheld_said"]}},
                {"name": "e", "ansible.builtin.set_fact": {"var": "a word", "break_when": "another"}},
            ]
        )
        + "---\n- unsafe: !unsafe '{{ w | proxmox_marks }}'\n  plain: '{% if w | proxmox_tags_moved %}{% endif %}'\n"
    )
    template = tmp_path / "unit.j2"
    template.write_text("{% filter unheld_said %}{{ a | plain_text }}{% endfilter %}\n")
    refused = _refused(_called([tasks, template]))
    assert refused == [
        "main.yml: known_hosts_due",
        "main.yml: one_line",
        "main.yml: proxmox_tags_moved",
        "main.yml: route_said",
        "main.yml: unheld_said",
        "main.yml: vm_hop",
        "unit.j2: unheld_said",
    ]
