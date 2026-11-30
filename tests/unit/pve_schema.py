"""The oracle of the Proxmox client's requests (docs/architecture/testing.md §11.4): an extract of Proxmox VE 9.2's own
API schema, which nothing commits, and a recorder that holds every request a test of tests/unit/test_aw_pve_*.py sends
on the API's transport to it, failing the test that sent one the schema does not define. Run as a script on the API
viewer's schema file, pve-docs' api-viewer/apidoc.js, it makes the extract and fetches nothing:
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
API = "/api2/json"
INDEXED = re.compile(r"([a-z][a-z_-]*?)([0-9]+)")
NEEDS_EXTRACT = pytest.mark.skipif(
    not EXTRACT.is_file(),
    reason=f"no extract of Proxmox VE 9.2's API schema at tests/unit/{EXTRACT.name}:"
    " tools/env-run python tests/unit/pve_schema.py <apidoc.js> makes it",
)

Extract = dict[str, dict[str, dict[str, int | None]]]
Sent = tuple[str, str, list[tuple[Any, Any]]]


def extract(apidoc: str) -> Extract:
    """apidoc.js's text, read as its apiSchema: each path, each of its methods, and each parameter of a method with
    its maxLength, or None where the schema gives none."""
    tree, _ = json.JSONDecoder().raw_decode(apidoc, apidoc.index("[", apidoc.index("apiSchema")))
    found: Extract = {}
    nodes = list(tree)
    while nodes:
        node = nodes.pop()
        found[node["path"]] = {
            method: {
                name: kept.get("maxLength")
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

    paths: Mapping[str, Mapping[str, Mapping[str, int | None]]]

    def route(self, path: str) -> str | None:
        """The schema's path a request's path below the API is, its %-escapes decoded, a {name} standing for any one
        segment and a literal one preferred where two match: None where none does."""
        sent = _segments(path)
        matched: list[tuple[list[bool], str]] = []
        for known in self.paths:
            parts = _segments(known)
            if len(parts) == len(sent) and all(
                _named(part) or part == one for part, one in zip(parts, sent, strict=True)
            ):
                matched.append(([_named(part) for part in parts], known))
        return min(matched)[1] if matched else None

    @staticmethod
    def parameter(known: Mapping[str, int | None], name: Any) -> str | None:
        """The schema's name of a parameter sent as name: itself, or a name and a number (ipconfig7) as the schema
        lists such keys (ipconfig[n]); None where the method defines neither."""
        if name in known:
            return name
        indexed = INDEXED.fullmatch(name) if isinstance(name, str) else None
        if indexed is not None and f"{indexed.group(1)}[n]" in known:
            return f"{indexed.group(1)}[n]"
        return None

    def faults(self, method: str, path: str, pairs: Iterable[tuple[Any, Any]]) -> list[str]:
        """What the schema does not define of a request, method path below the API with its query's and form's pairs:
        its path, its method, a parameter, or a value longer than its parameter's maxLength (a Secret's is not read)."""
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
            key = self.parameter(known, name)
            if key is None:
                found.append(f"{asked}: the schema's {method} {route} defines no parameter {name}")
                continue
            most = known[key]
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
    """Every request a transport of the API's (its base API) is asked to send while it is open, recorded before it is
    sent: its method, its path below the API, and its query's and its form's pairs."""
    from claude_vm.vendors import transport

    sent: list[Sent] = []
    original = transport.Transport.request

    @functools.wraps(original)
    def request(self, method, path, headers=None, query=None, form=None, json=None, stream=None, deadline=None):
        query, form = (one if one is None or isinstance(one, Mapping) else list(one) for one in (query, form))
        if self._base == API:
            sent.append((method, path, [*_pairs(query), *_pairs(form)]))
        return original(self, method, path, headers, query, form, json, stream, deadline)

    transport.Transport.request = request
    try:
        yield sent
    finally:
        transport.Transport.request = original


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
    """Writes the extract of the apidoc.js argv names at EXTRACT, or at the second path argv names."""
    if len(argv) not in (2, 3):
        print("usage: tools/env-run python tests/unit/pve_schema.py <apidoc.js> [<extract>]", file=sys.stderr)
        return 2
    found = extract(Path(argv[1]).read_text(encoding="utf-8"))
    out = Path(argv[2]) if len(argv) == 3 else EXTRACT
    out.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{out}: {len(found)} paths")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
