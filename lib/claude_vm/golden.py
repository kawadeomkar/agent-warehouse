"""A golden template's key and the walk of a role's entry point that guest/image.py's digest is made from: every file
the entry reaches (reached), so the digest changes with any of them and with nothing else. It knows no hypervisor: the
provider adds its base's identity and its build number to make the key (golden_key), so a second provider brings its
own base and nothing here changes (docs/architecture/custom-code.md §7.13). The walk is the static guard's too
(tests/unit/test_golden.py). Stdlib and PyYAML only."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Final

# The roles whose image options a golden template is built with: common's and dev_tools' image entry points, and
# Claude Code's install, layer 2's (guest/image.py).
BAKED: Final = ("common", "dev_tools", "claude_code")
# The scrub the build runs on the image: in the digest, so a scrub made safer makes a new golden rather than leave the
# old ones selectable for the rest of their life.
SCRUB: Final = ("playbooks/tasks/golden_generalize.yml",)

_REPO: Final = Path(__file__).resolve().parents[2]
_INCLUDES: Final = ("ansible.builtin.include_tasks", "ansible.builtin.import_tasks")
_SOURCES: Final = {"ansible.builtin.template": "templates", "ansible.builtin.copy": "files"}
_FILE_LOOKUP: Final = re.compile(r"""lookup\(\s*['"]ansible\.builtin\.file['"]\s*,\s*['"]([^'"{}]+)['"]\s*\)""")
# A task as YAML's safe loader reads it from a role's file: each key's value read where the walk uses it (§7.13).
type Task = dict[str, Any]


def tasks(items: Iterable[Task] | None) -> Iterator[Task]:
    """Every task of a task list, those inside a block's block, rescue and always included."""
    for task in items or ():
        yield task
        for part in ("block", "rescue", "always"):
            yield from tasks(task.get(part))


def _included(task: Task) -> str | None:
    for key in _INCLUDES:
        if key in task:
            value = task[key]
            name = value if isinstance(value, str) else value.get("file", "")
            if "{{" in name:
                raise ValueError(f"{key} of a templated file name, {name!r}: the walk cannot follow it")
            return name
    return None


def reached(role: str, entry: str = "image", repo: Path = _REPO) -> list[Path]:
    """Every file of the role its entry point reaches: the task files it includes, by their literal names, the templates
    and files those name, the role's defaults and internals, and a module of its own library a task calls."""
    import yaml  # here, as a core module loads nothing heavy when it is imported (test_claude_vm.py)

    root = repo / "roles" / role
    seen: list[Path] = []
    queue = [root / "tasks" / f"{entry}.yml"]
    found: set[Path] = set()
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        if not path.is_file():
            raise ValueError(f"{path.relative_to(repo)}, which {role}'s {entry} entry point reaches, does not exist")
        seen.append(path)
        for task in tasks(yaml.safe_load(path.read_text())):
            name = _included(task)
            if name:
                queue.append(root / "tasks" / name)
            for module, folder in _SOURCES.items():
                args = task.get(module)
                if isinstance(args, dict) and isinstance(args.get("src"), str) and not args.get("remote_src"):
                    found.add(root / folder / args["src"])
            for name in _FILE_LOOKUP.findall(json.dumps(task, default=str)):
                found.add(root / "files" / name)
            for key in task:
                module = root / "library" / f"{key}.py"
                if module.is_file():
                    found.add(module)
    for each in ("defaults/main.yml", "vars/main.yml"):
        if (root / each).is_file():
            found.add(root / each)
    return sorted({*seen, *found})


def golden_key(build: Any, base: str, digest: str) -> str:
    """A golden template's key: its build number, the identity of the base it is built from - the provider's to say -
    and the toolchain digest."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise ValueError(f"a toolchain digest is 64 hexadecimal digits, got {digest!r}")
    if not base:
        raise ValueError("a golden template's key needs its base's identity")
    return hashlib.sha256(f"golden/1\0{build}\0{base}\0{digest}".encode()).hexdigest()
