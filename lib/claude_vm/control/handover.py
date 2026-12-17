"""The hand-over's steps as root on the control VM (card L18c; docs/architecture/engine/11-control.md §16.11): one step
a run, `python -I -m claude_vm.control.handover <step>` from the release current names, its request one JSON object on
standard input, every secret in it, and its answer one JSON line, ok and said, on standard output. Each step reads what
is there before it acts, so a run that stopped is run again; nothing it is given is written or put on a command line."""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.keys import slots
from claude_vm.control.service.api import Refused

if TYPE_CHECKING:
    import subprocess

STORE: Final = "store"
TAILNET: Final = "tailnet"
STEPS: Final = (STORE, TAILNET)
REQUEST_MOST: Final = 65_536
TAILSCALE: Final = ("tailscale",)
RUNNING: Final = "Running"
UNSETTLED: Final = ("NoState", "Starting")
KEYLESS: Final = "NeedsLogin"
SETTLE_MOST: Final = 30.0
PAUSE: Final = 1.0
HTTPS: Final = 443
JOIN_MOST: Final = 120.0
CALL_MOST: Final = 30.0
STORE_FIELDS: Final = frozenset({"passphrase", "machine", "secrets"})
TAILNET_FIELDS: Final = frozenset({"key", "hostname", "https"})
UNOPENED: Final = (
    "The passphrase given does not open the store this control VM keeps: give the one it was made with, and run control"
    " again."
)
WAITS: Final = "The key holder takes no passphrase for {seconds} s after the last that failed: run control again then."
UNTAGGED: Final = (
    "The control VM joined the tailnet as no tagged node, so it was logged out again: make a single-use key that is"
    " tagged and pre-authorised (the guide, A control VM), and run control again with it."
)
UNSERVED: Final = "Tailscale Serve did not take the page's socket: {why}"
HELD: Final = "The control VM's Tailscale is {state}, so no key was asked: {way}"
HELD_WAYS: Final = MappingProxyType(
    {
        "Stopped": "it has a login and is stopped; start it there (tailscale up), and run control again.",
        "NeedsMachineAuth": "its device waits to be approved in the tailnet's admin console; approve it, and run"
        " control again.",
        "NeedsLogin": "it has a node key, a login that ended; a key is never given to a node with a login, so log it"
        " out there (tailscale logout), and run control again.",
        "NoState": "its daemon did not settle in 30 s; see to tailscaled there, and run control again.",
    }
)
UNHELD_WAY: Final = "the hand-over joins only a node with no login; see to it there, and run control again."
GIVEN: Final = "The key was given to tailscale up, and the control VM's Tailscale is {state}: {way}"
UNTAKEN_WAY: Final = "it took no login from the key; make another single-use key, and run control again with it."
STATELESS: Final = "tailscale status names no state of the control VM's Tailscale: nothing was asked."

type Ask = Callable[[str, Mapping[str, str]], object]
type Run = Callable[..., subprocess.CompletedProcess[bytes]]


class Unhanded(Exception):
    """A step stopped, said in one sentence that holds nothing it was given."""


def stored(
    request: Mapping[str, Any], ask: Ask = slots.asked, make: Callable[[], str] = slots.make, slot: str = names.SLOT_KEY
) -> dict[str, object]:
    """Step 5's store: made with its passphrase slot where none is, else opened by that passphrase; its machine slot
    made where asked and none is; the fleet key and the probe key made by the key holder where it keeps none; then each
    secret put. The answer: whether the store was made, the machine slot's key, and the two keys' public lines."""
    passphrase, machine, secrets = _store_request(request)
    status = _asked(ask, "status", {})
    made = not (isinstance(status, Mapping) and status.get("made") is True)
    if made:
        _asked(ask, "slot.add", {"slot": "passphrase", "secret": passphrase})
    else:
        _opened(ask, passphrase)
    try:
        key = None if slots.recorded(slot) == slots.NONE else slots.recorded(slot)
    except ValueError:
        raise Unhanded("The machine slot's record names no key this code knows: nothing more was done.") from None
    if machine and key is None:
        try:
            key = make()
        except slots.Unmade as unmade:
            raise Unhanded(f"The machine slot was not made: {unmade}") from None
    keys = _asked(ask, "keys.make", {})
    public = keys.get("public") if isinstance(keys, Mapping) else None
    for entry, value in secrets.items():
        _asked(ask, "secret.put", {"name": entry, "value": value})
    said = "made with its passphrase" if made else "opened by its passphrase"
    slotted = f", its machine slot sealed to {key}" if key else ", with no machine slot"
    return {
        "ok": True,
        "said": f"The key holder's store is {said}{slotted}, and keeps the fleet key and {len(secrets)} tokens.",
        "made": made,
        "slot": key,
        "public": public,
    }


def _store_request(request: Mapping[str, Any]) -> tuple[str, bool, dict[str, str]]:
    from claude_vm.fleet.secrets import KINDS

    passphrase, machine, secrets = (request.get(field) for field in ("passphrase", "machine", "secrets"))
    if set(request) != STORE_FIELDS or not isinstance(passphrase, str) or not KINDS["password"].allows(passphrase):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    if type(machine) is not bool or not isinstance(secrets, dict):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    if not all(isinstance(name, str) and isinstance(value, str) for name, value in secrets.items()):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    return passphrase, machine, secrets


def _opened(ask: Ask, passphrase: str) -> None:
    try:
        ask("unlock", {"slot": "passphrase", "secret": passphrase})
    except Refused as refused:
        if refused.code == "unlock.refused":
            raise Unhanded(UNOPENED) from None
        if refused.code == "unlock.wait":
            raise Unhanded(WAITS.format(seconds=refused.facts.get("seconds", "some"))) from None
        raise Unhanded(f"The key holder refused unlock: {refused.code}.") from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The key holder was not reached ({type(error).__name__}).") from None


def _asked(ask: Ask, method: str, params: Mapping[str, str]) -> Any:
    try:
        return ask(method, params)
    except Refused as refused:
        raise Unhanded(f"The key holder refused {method}: {refused.code}.") from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The key holder was not reached ({type(error).__name__}).") from None


def joined(
    request: Mapping[str, Any], tailscale: Sequence[str] = TAILSCALE, run: Run | None = None
) -> dict[str, object]:
    """Step 6's tailnet, its state settled first: joined with the single-use key on tailscale's standard input from a
    settled NeedsLogin with no node key alone, as a tagged node or logged out again, any other state refused (HELD,
    GIVEN after up); Serve to the page's socket where https and it has none. The answer: joined, its name, stable node
    ID and addresses, and whether Serve is on; or, from NeedsLogin with no key given, not joined, which asks for one."""
    import subprocess

    run = run or subprocess.run
    key, hostname, https = _tailnet_request(request)
    found = _settled(tailscale, run)
    if _state(found) != RUNNING:
        if not _keyless(found):
            raise Unhanded(_held(found))
        if key is None:
            return {"ok": True, "joined": False, "said": "The control VM is not on the tailnet yet."}
        words = [*tailscale, "up", "--auth-key=file:/dev/stdin", f"--hostname={hostname}"]
        _ran(run, words, key.encode(), JOIN_MOST, "tailscale up")
        found = _settled(tailscale, run)
        if _state(found) != RUNNING:
            way = UNTAKEN_WAY if _keyless(found) else HELD_WAYS.get(_state(found), UNHELD_WAY)
            raise Unhanded(GIVEN.format(state=_state(found), way=way))
    node = _node(found)
    if not node["tags"]:
        _ran(run, [*tailscale, "logout"], b"", CALL_MOST, "tailscale logout")
        raise Unhanded(UNTAGGED)
    served = https and _served(tailscale, run, str(node["name"]))
    if https and not served:
        mount = f"unix:{names.PAGE_SOCKET}"
        _ran(run, [*tailscale, "serve", "--bg", f"--https={HTTPS}", mount], b"", CALL_MOST, "tailscale serve")
        served = _served(tailscale, run, str(node["name"]))
        if not served:
            raise Unhanded(UNSERVED.format(why=f"serve status names no {node['name']}:{HTTPS}."))
    said = f"The control VM is on the tailnet as {node['name']}" + (", the page served there." if served else ".")
    return {"ok": True, "joined": True, "served": served, "said": said, **node}


def _state(found: Mapping[str, Any]) -> str:
    state = found.get("BackendState")
    if not (isinstance(state, str) and state):
        raise Unhanded(STATELESS)
    return state


def _keyless(found: Mapping[str, Any]) -> bool:
    return _state(found) == KEYLESS and found.get("HaveNodeKey") is not True


def _held(found: Mapping[str, Any]) -> str:
    return HELD.format(state=_state(found), way=HELD_WAYS.get(_state(found), UNHELD_WAY))


def _settled(tailscale: Sequence[str], run: Run) -> dict[str, Any]:
    """tailscale status read until it is neither NoState nor Starting, PAUSE apart, for SETTLE_MOST at most."""
    until = time.monotonic() + SETTLE_MOST
    found = _status(tailscale, run)
    while _state(found) in UNSETTLED and time.monotonic() < until:
        time.sleep(PAUSE)
        found = _status(tailscale, run)
    return found


def _tailnet_request(request: Mapping[str, Any]) -> tuple[str | None, str, bool]:
    from claude_vm.fleet.secrets import KINDS
    from claude_vm.pve.client import VM_NAME

    key, hostname, https = (request.get(field) for field in ("key", "hostname", "https"))
    if set(request) != TAILNET_FIELDS or type(https) is not bool:
        raise Unhanded("The tailnet's request is not of its form: nothing was done.")
    if not (isinstance(hostname, str) and VM_NAME.fullmatch(hostname)):
        raise Unhanded("The tailnet's request is not of its form: nothing was done.")
    if key is not None and not (isinstance(key, str) and KINDS["auth_key"].allows(key)):
        raise Unhanded("The key given is no Tailscale auth key: nothing was done.")
    return key, hostname, https


def _ran(run: Run, words: Sequence[str], given: bytes, most: float, what: str) -> bytes:
    import subprocess

    try:
        done = run(list(words), input=given, capture_output=True, timeout=most, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unhanded(f"{what} did not run: {type(error).__name__}.") from None
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip().splitlines()
        raise Unhanded(f"{what} ended with exit {done.returncode}: {said[-1][:300] if said else 'it said nothing'}.")
    return done.stdout


def _status(tailscale: Sequence[str], run: Run) -> dict[str, Any]:
    try:
        found = json.loads(_ran(run, [*tailscale, "status", "--json"], b"", CALL_MOST, "tailscale status"))
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise Unhanded("tailscale status said no status.")
    return found


def _node(found: Mapping[str, Any]) -> dict[str, object]:
    from claude_vm.control.service.page.guard import STABLE_ID

    own = found.get("Self")
    own = own if isinstance(own, dict) else {}
    name, node, addresses, tags = (own.get(field) for field in ("DNSName", "ID", "TailscaleIPs", "Tags"))
    if not (isinstance(name, str) and name.strip(".") and isinstance(node, str) and STABLE_ID.fullmatch(node)):
        raise Unhanded("tailscale status names no node of the control VM's own.")
    if not (isinstance(addresses, list) and all(isinstance(each, str) for each in addresses)):
        raise Unhanded("tailscale status names no address of the control VM's own.")
    listed = tags if isinstance(tags, list) and all(isinstance(each, str) for each in tags) else []
    return {"name": name.rstrip("."), "node": node, "addresses": addresses, "tags": listed}


def _served(tailscale: Sequence[str], run: Run, name: str) -> bool:
    try:
        found = json.loads(_ran(run, [*tailscale, "serve", "status", "--json"], b"", CALL_MOST, "tailscale serve"))
    except ValueError:
        return False
    web = found.get("Web") if isinstance(found, dict) else None
    return isinstance(web, dict) and f"{name}:{HTTPS}" in web


def main(argv: Sequence[str] | None = None) -> int:
    """One step, its request read on standard input: 0 with its answer, 1 with a refusal's, a line each."""
    words = list(sys.argv[1:] if argv is None else argv)
    raw = sys.stdin.buffer.read(REQUEST_MOST + 1)
    try:
        request = json.loads(raw) if len(raw) <= REQUEST_MOST else None
        if len(words) != 1 or words[0] not in STEPS or not isinstance(request, dict):
            raise Unhanded(f"control's hand-over takes one of {', '.join(STEPS)} and one request: nothing was done.")
        answer = stored(request) if words[0] == STORE else joined(request)
    except Unhanded as unhanded:
        answer = {"ok": False, "said": str(unhanded)}
    except ValueError:
        answer = {"ok": False, "said": "The request is no JSON: nothing was done."}
    print(json.dumps(answer), flush=True)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
