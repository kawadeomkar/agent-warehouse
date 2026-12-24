"""The oracle of the Proxmox client's requests (docs/architecture/testing.md §11.4): an extract of Proxmox VE 9.2's API
schema, from pve-docs 9.2.21's api-viewer/apidoc.js, which nothing commits, and a recorder that holds every request the
client sends in a test of tests/unit/test_aw_pve_*.py to it, failing the test that sent one the schema does not define.
Run as a script on apidoc.js, it makes the extract and fetches nothing:
tools/env-run python tests/unit/pve_schema.py <apidoc.js>."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import json
import re
import sys
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

EXTRACT = Path(__file__).with_name("pve_schema.json")
CLIENTS = "test_aw_pve_"
INDEXED = re.compile(r"([a-z][a-z_-]*?)(0|[1-9][0-9]*)")
RANGE = re.compile(r"\(n is 0 to ([0-9]+)\)")
NEEDS_EXTRACT = pytest.mark.skipif(
    not EXTRACT.is_file(),
    reason=f"no extract of Proxmox VE 9.2's API schema at tests/unit/{EXTRACT.name}:"
    " tools/env-run python tests/unit/pve_schema.py <apidoc.js> makes it",
)

Extract = dict[str, dict[str, dict[str, dict[str, int]]]]
Sent = tuple[str, str, list[tuple[Any, Any]]]


def _kept(name: str, info: Mapping[str, Any]) -> dict[str, int]:
    kept = {"maxLength": info["maxLength"]} if "maxLength" in info else {}
    bound = RANGE.search(info.get("description") or "") if name.endswith("[n]") else None
    if bound is not None:
        kept["most"] = int(bound.group(1))
    return kept


def extract(apidoc: str) -> Extract:
    """apidoc.js's text, read as its apiSchema: each path, each of its methods, and each parameter of a method with
    its maxLength, and an indexed one's most n where its description says "(n is 0 to N)"."""
    tree, _ = json.JSONDecoder().raw_decode(apidoc, apidoc.index("[", apidoc.index("apiSchema")))
    found: Extract = {}
    nodes = list(tree)
    while nodes:
        node = nodes.pop()
        found[node["path"]] = {
            method: {
                name: _kept(name, kept)
                for name, kept in ((info.get("parameters") or {}).get("properties") or {}).items()
            }
            for method, info in (node.get("info") or {}).items()
        }
        nodes.extend(node.get("children") or [])
    return dict(sorted(found.items()))


def _segments(path: str) -> list[str]:
    return [urllib.parse.unquote(part) for part in path.strip("/").split("/")]


def _named(segment: str) -> bool:
    return segment.startswith("{") and segment.endswith("}")


@dataclasses.dataclass(frozen=True)
class Schema:
    """An extract's paths, each its methods' parameters and their maxLength."""

    paths: Mapping[str, Mapping[str, Mapping[str, Mapping[str, int]]]]

    def route(self, path: str) -> str | None:
        """The schema's path a request's path below the API is, its %-escapes decoded, a {name} standing for any one
        segment that is not empty and a literal one preferred where two match: None where none does."""
        sent = _segments(path)
        matched: list[tuple[list[bool], str]] = []
        for known in self.paths:
            parts = _segments(known)
            if len(parts) == len(sent) and all(
                (_named(part) and one != "") or part == one for part, one in zip(parts, sent, strict=True)
            ):
                matched.append(([_named(part) for part in parts], known))
        return min(matched)[1] if matched else None

    @staticmethod
    def parameter(known: Mapping[str, Mapping[str, int]], name: Any) -> tuple[str, int | None] | None:
        """The schema's name of a parameter sent as name, and its index: itself, never one the schema lists indexed
        (ipconfig[n]); or a name and a number with no leading zero (ipconfig7) as the schema lists such keys,
        (ipconfig[n], 7); None where the method defines neither."""
        if not isinstance(name, str):
            return None
        if name in known and not name.endswith("[n]"):
            return name, None
        indexed = INDEXED.fullmatch(name)
        if indexed is not None and f"{indexed.group(1)}[n]" in known:
            return f"{indexed.group(1)}[n]", int(indexed.group(2))
        return None

    def faults(self, method: str, path: str, pairs: Iterable[tuple[Any, Any]]) -> list[str]:
        """What the schema does not define of a request, method path below the API with its query's and form's pairs:
        its path, its method, a parameter, an index past its most n, or a value past its maxLength, a Secret's
        unread."""
        from claude_vm.secret import Secret

        asked = f"{method} {path}"
        route = self.route(path)
        if route is None:
            return [f"{asked}: the schema has no such path"]
        known = self.paths[route].get(method)
        if known is None:
            return [f"{asked}: the schema's {route} has no {method}, only {', '.join(sorted(self.paths[route]))}"]
        found = []
        for name, value in pairs:
            named = self.parameter(known, name)
            if named is None:
                found.append(f"{asked}: the schema's {method} {route} defines no parameter {name}")
                continue
            key, index = named
            if index is not None and index > known[key].get("most", index):
                found.append(f"{asked}: {name} is past the schema's {key}, n 0 to {known[key]['most']}")
            most = known[key].get("maxLength")
            for one in value if isinstance(value, list | tuple) else (value,):
                if most is not None and not isinstance(one, Secret) and len(str(one)) > most:
                    found.append(f"{asked}: {name} is {len(str(one))} characters, past the schema's maxLength {most}")
        return found


@functools.cache
def schema() -> Schema:
    """The extract at EXTRACT, read once."""
    return Schema(json.loads(EXTRACT.read_text(encoding="utf-8")))


def _pairs(values: Any) -> list[tuple[Any, Any]]:
    if values is None:
        return []
    return list(values.items() if isinstance(values, Mapping) else values)


@contextlib.contextmanager
def recording() -> Iterator[list[Sent]]:
    """Every request the Proxmox client sends while it is open, on whichever transport it holds, recorded past its
    refusals and before it is sent: its method, its path below the API, and its query's and its form's pairs."""
    from claude_vm.pve.client import Proxmox

    sent: list[Sent] = []
    original = Proxmox._deliver

    @functools.wraps(original)
    def deliver(self, method, path, query, form, deadline, agent, body=None):
        query, form = (one if one is None or isinstance(one, Mapping) else list(one) for one in (query, form))
        sent.append((method, path, [*_pairs(query), *_pairs(form)]))
        return original(self, method, path, query, form, deadline, agent, body)

    Proxmox._deliver = deliver
    try:
        yield sent
    finally:
        Proxmox._deliver = original


class OffSchema(AssertionError):
    """A test sent the API what Proxmox VE 9.2's schema does not define."""


def _held(item: pytest.Item) -> Iterator[None]:
    if not (item.path.name.startswith(CLIENTS) and EXTRACT.is_file()):
        return (yield)
    with recording() as sent:
        result = yield
    faults = [fault for one in sent for fault in schema().faults(*one)]
    if faults:
        raise OffSchema("\n".join(faults))
    return result


pytest_runtest_setup = pytest.hookimpl(wrapper=True)(_held)
pytest_runtest_call = pytest.hookimpl(wrapper=True)(_held)
pytest_runtest_teardown = pytest.hookimpl(wrapper=True)(_held)


def main(argv: list[str]) -> int:
    """Writes the extract of the apidoc.js argv names at EXTRACT, which .gitignore keeps out of git."""
    if len(argv) != 2:
        print("usage: tools/env-run python tests/unit/pve_schema.py <apidoc.js>", file=sys.stderr)
        return 2
    found = extract(Path(argv[1]).read_text(encoding="utf-8"))
    EXTRACT.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{EXTRACT}: {len(found)} paths")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
