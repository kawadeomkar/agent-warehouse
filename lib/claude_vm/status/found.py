"""What a VM's reads mean: the probe's answers (guest/helper/status_probe.py) made the parts aw status's
model keeps, with the words the roles themselves say (claude_vm.status.lines).

The state is worked out here as the 2.x roles' vars/main.yml worked it out from their own reads, for ansible-core's
check mode, which is what aw status was to them: tests/unit/test_aw_status_roles.py holds the two equal on stand-in VMs,
the roles' answers frozen at their last commit (tests/unit/status_roles.json). Whatever a VM sent is data, read with
care for its shape: its root chooses every byte.

Nothing here reads or writes anything.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Collection

from ..guest import marker
from ..guest.keys import file_word
from ..proxmox import tailnet_ipv4
from ..text import one_line, plain_text
from . import model
from .lines import (
    APP_ACCOUNT,
    REFUSED,
    github_app_refused,
    github_login_report,
    github_not_given,
    github_refused,
    github_unchecked,
    tailscale_report,
)

UNIT_KEYS = ("LoadState", "ActiveState", "SubState", "NRestarts", "Result", "StateChangeTimestamp")
PATH_KEYS = ("LoadState", "ActiveState", "SubState")
VERSION = re.compile(r"^[0-9]+[.][0-9]+[.][0-9]+")


def _map(value: model.Json) -> model.Record:
    return value if isinstance(value, dict) else {}


def _parsed(text: model.Json) -> model.Record:
    """The JSON object a tool printed, or {}."""
    try:
        said = json.loads(text or "")
    except (RecursionError, TypeError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def parts_wanted(sections: Collection[str]) -> set[str]:
    """Which of a VM's reads these sections ask for, by the name each has in the probe's answer."""
    wanted: set[str] = set()
    if "system" in sections or "work" in sections:
        wanted.add("system")
    if "sign-ins" in sections:
        wanted |= {"claude", "github"}
    if "work" in sections:
        wanted.add("work")
    if "sign-ins" in sections or "access" in sections:
        wanted.add("tailscale")
    return wanted


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def system_found(part: model.Part) -> model.Record | None:
    """What the probe read of the system, the model's keys alone, each of the shape the report draws: a VM's root
    chooses what is sent."""
    system = model.status_system_read(part)
    if system is None:
        return None
    load = system.get("load")
    numbers = isinstance(load, list) and len(load) == 3 and all(isinstance(one, (int, float)) for one in load)
    system["load"] = load if numbers else []
    system["memory"] = {key: value for key, value in _map(system.get("memory")).items() if _count(value) is not None}
    for key in ("upgrades", "security"):
        system[key] = _count(system.get(key))
    for key in ("claude", "uptime", "vscode_windows", "editor_windows"):
        system[key] = _count(system.get(key)) or 0
    system["editor_windows_by"] = {
        k: v for k, v in _map(system.get("editor_windows_by")).items() if _count(v) is not None
    }
    packages = system.get("reboot_packages")
    system["reboot_packages"] = [str(one) for one in packages] if isinstance(packages, list) else []
    system["unread"] = _map(system.get("unread"))
    return system


def claude_found(part: model.Part, settings: model.Part) -> model.Record:
    target = os.path.basename(str(part.get("target") or ""))
    return {
        "installed": bool(part.get("installed")),
        "method": settings["method"],
        "version": target if VERSION.match(target) else "",
        "login_stored": bool(part.get("login")),
        "api_key": settings["api_key"],
        "remote_control_wanted": settings["remote_control_wanted"],
        "service": {key: value for key, value in _map(part.get("service")).items() if key in UNIT_KEYS},
        "path_unit": {key: value for key, value in _map(part.get("path")).items() if key in PATH_KEYS},
        "login_command": settings["login_command"],
        "unit": settings["unit"],
    }


def github_found(part: model.Part, settings: model.Part, host: str) -> model.Record:
    found = bool(part.get("found"))
    status = _map(part.get("status"))
    rc = status.get("rc", 0)
    stdout = str(status.get("stdout") or "")
    hosts = _parsed(stdout).get("hosts", {}) if rc == 0 and stdout.strip().startswith("{") else {}
    accounts = _map(hosts).get("github.com") or []
    account = next((one for one in accounts if isinstance(one, dict) and one.get("active")), dict[str, object]())
    state = str(account.get("state") or "")
    signed_in = state == "success"
    error = str(account.get("error") or "")
    refused = state == "error" and REFUSED.match(error) is not None
    unchecked = state not in ("", "success") and not refused
    if not signed_in:
        kind = "none"
    elif re.match(r".*_TOKEN\Z", str(account.get("tokenSource") or "")):
        kind = "env"
    elif APP_ACCOUNT.fullmatch(str(account.get("login") or "")):
        kind = "app"
    else:
        kind = part.get("kind") if part.get("kind") in ("pat", "oauth") else "other"
    ours = bool(part.get("marked"))
    is_ours = signed_in and ours
    # A VM an agent made has the owner's login only by a person's act, and a token of it runs out with none renewing it.
    lapsed = refused and (ours or APP_ACCOUNT.fullmatch(str(account.get("login") or "")) is not None)
    not_given = bool(settings.get("not_given") and settings["auth"] and found and rc == 0) and not (
        signed_in or unchecked or (refused and not lapsed)
    )
    report: dict[str, object]
    if not_given:
        tokened = settings["token_wanted"] and settings["token_set"]
        gives = settings["configure_command" if tokened else "login_command"]
        report = {"line": github_not_given(str(gives)), "left": False}
    elif unchecked:
        report = {"line": github_unchecked(str(account.get("login") or ""), plain_text(error).strip()), "left": False}
    elif refused:
        report = github_refused(
            {
                "account": str(account.get("login") or ""),
                "is_ours": ours,
                "error": plain_text(error).strip(),
                "auth": settings["auth"],
                "token_held": False,
                "app": settings.get("app") is True,
                "token_wanted": settings["token_wanted"],
                "token_set": settings["token_set"],
                "auth_method": settings["auth_method"],
                "configure_command": settings["configure_command"],
                "login_command": settings["login_command"],
                "unhosted": settings.get("unhosted", ""),
            }
        )
    else:
        report = github_login_report(
            {
                "gh_found": found,
                "status_rc": rc,
                "status_said": plain_text(status.get("stderr") or "").strip(),
                "signed_in": signed_in,
                "login_done": False,
                "account": account.get("login") or "",
                "kind": kind,
                "is_ours": is_ours,
                "lacks_workflow": bool(settings["workflow_asked"])
                and kind == "oauth"
                and "workflow" not in str(account.get("scopes") or ""),
                "user": settings["user"],
                "host": host,
                "via": settings.get("via", ""),
                "alias": settings.get("alias", ""),
                "auth": settings["auth"],
                "auth_method": settings["auth_method"],
                "token_name": settings.get("token_name", ""),
                "token_wanted": settings["token_wanted"],
                "token_set": settings["token_set"],
                "role_follows": False,
                "configure_command": settings["configure_command"],
                "login_command": settings["login_command"],
                **({"unhosted": settings["unhosted"]} if settings.get("unhosted") else {}),
                "app": settings.get("app") is True,
                "app_waits": settings.get("app_waits") is True,
            }
        )
    return {
        "installed": found,
        "readable": found and rc == 0,
        "signed_in": signed_in,
        "unchecked": unchecked,
        "error": error if unchecked else "",
        "account": str(account.get("login") or "") if signed_in else "",
        "kind": kind,
        "managed": settings["auth"],
        **({"refused": True} if refused and not not_given else {}),
        **(report if not_given else _app_refused(found, rc, state, error, account, settings, report, unchecked)),
        **({"not_given": True} if not_given else {}),
        **({"unnamed": str(settings["unnamed"])} if settings.get("unnamed") and not not_given else {}),
    }


def _app_refused(
    found: bool,
    rc: object,
    state: object,
    error: str,
    account: model.Part,
    settings: model.Part,
    report: dict[str, object],
    unchecked: bool,
) -> dict[str, object]:
    """The line and whether it is left: a login gh holds as a GitHub App's bot whose token GitHub refused is said as
    the App's, past its hour, with the mint its next step, as layer 2 says it; any other, the report's: one refused
    said with the step that gives gh a token GitHub takes, one unchecked with none (lines.py's github_refused and
    github_unchecked, live check F15)."""
    login = str(account.get("login") or "")
    if found and rc == 0 and state == "error" and not unchecked and settings["auth"] and APP_ACCOUNT.fullmatch(login):
        return {"line": github_app_refused(login, plain_text(error).strip()), "left": True}
    return {"line": report["line"], "left": report["left"]}


def _set_flags(prefs: model.Part, settings: model.Part) -> list[str]:
    """What tailscale set would change, as settings.yml holds the node to its settings."""
    flags: list[str] = []
    if prefs.get("Hostname", "") != settings["hostname"]:
        flags.append(f"--hostname={settings['hostname']}")
    if prefs.get("RunSSH", False) != settings["ssh"]:
        flags += [f"--ssh={str(settings['ssh']).lower()}", "--accept-risk=lose-ssh"]
    if prefs.get("RouteAll", False) != settings["accept_routes"]:
        flags.append(f"--accept-routes={str(settings['accept_routes']).lower()}")
    if prefs.get("CorpDNS", True) != settings["accept_dns"]:
        flags.append(f"--accept-dns={str(settings['accept_dns']).lower()}")
    return flags


def tailscale_found(part: model.Part, settings: model.Part, name: str, joined_before: bool) -> model.Record:
    wanted = settings["wanted"]
    package = part.get("package") == "installed"
    installed = package or bool(part.get("foreign"))
    marker = bool(part.get("marker"))
    ours = marker or not installed
    unmanaged = not wanted and marker and package
    read_state = wanted or unmanaged
    status = _map(part.get("status")) if package else {}
    up = status.get("rc", 1) == 0
    state = _parsed(status.get("stdout")) if up else {}
    backend = state.get("BackendState", "NoState")
    joined = bool(state.get("HaveNodeKey"))
    me = _map(state.get("Self"))
    key = str(me.get("PublicKey") or "")
    dns = re.sub(r"[.]$", "", str(me.get("DNSName") or ""))
    addresses = me.get("TailscaleIPs")
    ipv4 = tailnet_ipv4(addresses if isinstance(addresses, list) else [])
    no_login = backend == "NeedsLogin" and not joined
    key_wanted = settings["key_wanted"]
    signed_in = joined and backend in ("Running", "NeedsMachineAuth")
    text = str(part.get("joined") or "")
    pending = text == "pending"
    login_ours = bool(key) and ((joined and text == key) or (signed_in and pending))
    prefs = _parsed(_map(part.get("prefs")).get("stdout")) if _map(part.get("prefs")).get("rc") == 0 else {}
    tags = settings["advertise_tags"]
    mine = me.get("Tags") if isinstance(me.get("Tags"), list) else []
    label = settings["hostname"].lower()
    locally = settings["key_refused_locally"]
    report = tailscale_report(
        {
            "name": name,
            "hostname": settings["hostname"],
            "check_mode": True,
            "ours": ours,
            "check_without_package": not package,
            "daemon_up": up,
            "backend": backend,
            "joined": joined,
            "auth_url": state.get("AuthURL") or "",
            "first_join": no_login and not joined_before,
            "key_wanted": key_wanted,
            "key_refused_locally": locally,
            "key_not_allowed": settings.get("key_not_allowed") is True,
            "key_held_back": no_login and joined_before and key_wanted,
            "join_ran": False,
            "join_stderr": "",
            "refused_why": "oauth authkeys require --advertise-tags" if locally else "",
            "dns_name": dns,
            "self_name": me.get("HostName") or "",
            "tailnet": _map(state.get("CurrentTailnet")).get("Name") or "",
            "login_server": settings["login_server"],
            "ipv4": ipv4,
            "joined_now": False,
            "login_ours": login_ours,
            "name_taken": bool(re.match("^" + re.escape(label) + r"-[0-9]+\Z", dns.split(".")[0])),
            "set_changed": False,
            "set_cmd": [],
            "from_login": False,
            "set_flags": _set_flags(prefs, settings),
            "tags_missing": [tag for tag in dict.fromkeys(tags) if tag not in mine] if tags else [],
            "settle_seconds": 0,
            "expired_elsewhere": joined and not login_ours and not pending,
            "joined_before": joined_before,
            "sign_in_follows": False,
            "auth_method": settings["auth_method"],
            "admin_page": settings["admin_page"],
            "configure_command": settings["configure_command"],
            "login_command": settings["login_command"],
            **({"unhosted": settings["unhosted"]} if settings.get("unhosted") else {}),
            # The line that configures it again and the key's name and vault line, where the settings give them.
            **{key: settings[key] for key in ("reconfigure_command", "key_name", "vault_command") if settings.get(key)},
        },
        # The program the line names where it names one of its own.
        settings["program"],
    )
    case = report["case"] if wanted else "unmanaged" if unmanaged else "off"
    return {
        "enabled": wanted,
        "installed": installed,
        "ours": ours,
        "daemon_up": up if read_state else False,
        "backend": backend if read_state else "",
        "case": case,
        "dns_name": dns if read_state else "",
        "ipv4": ipv4 if read_state else "",
        "key_expiry": (me.get("KeyExpiry") or "") if read_state else "",
        "line": report["line"] if wanted else "",
        "left": report["left"] if wanted else False,
    }


def _part(
    side: model.Part, key: str, make: Callable[[model.Part], model.Record | None], unread: dict[str, str]
) -> model.Record | None:
    """``make`` of the probe's answer for ``key``, or None with why it was not read in ``unread``."""
    part = side.get(key)
    if not isinstance(part, dict):
        unread[key] = str(side.get("msg") or "it said nothing")
        return None
    if part.get("failed"):
        unread[key] = str(part.get("msg") or "it failed")
        return None
    try:
        return make(part)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        unread[key] = f"its answer could not be read: {error}"
        return None


FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}\Z")
UNLISTED_MOST = 64


def _unlisted(given: object) -> list[dict[str, str]]:
    shape = isinstance(given, list) and len(given) <= UNLISTED_MOST
    if not shape or not all(
        isinstance(one, dict)
        and set(one) == {"file", "fingerprint"}
        and file_word(one["file"])
        and isinstance(one["fingerprint"], str)
        and FINGERPRINT.match(one["fingerprint"])
        for one in given
    ):
        raise ValueError("its key lines are not a list of files and fingerprints")
    return [{"file": one["file"], "fingerprint": one["fingerprint"]} for one in given]


def keys_found(part: model.Part) -> model.Record:
    """The probe's keys read (aw status's): the fingerprints of the listed keys the VM user's authorized_keys does not
    hold, and, where any, each key line of the files sshd reads that no list names, by its file and fingerprint, with
    how many more past UNLISTED_MOST (unlisted_more); defaults where sshd did not answer and lines.KEY_FILES were read,
    with sshd_said, why in the probe's words, as one plain line, where the probe was root."""
    missing = part["missing"]
    if not isinstance(missing, list) or not all(isinstance(one, str) and FINGERPRINT.match(one) for one in missing):
        raise ValueError("its keys are not a list of fingerprints")
    unlisted = _unlisted(part.get("unlisted", []))
    more = part.get("unlisted_more", 0)
    if type(more) is not int or more < 0 or (more and len(unlisted) < UNLISTED_MOST):
        raise ValueError("its count of key lines past those named is not one")
    defaults = part.get("defaults", False)
    if type(defaults) is not bool:
        raise ValueError("its mark of the default files is not true or false")
    said = part.get("sshd_said")
    if said is not None and (not isinstance(said, str) or not defaults):
        raise ValueError("its words of sshd are not a line where the default files were read")
    shown = {"unlisted": unlisted, **({"unlisted_more": more} if more else {})} if unlisted else {}
    unasked = {"sshd_said": one_line(said) or "it said nothing"} if said is not None else {}
    return {"missing": list(missing), **shown, **({"defaults": True} if defaults else {}), **unasked}


def ssh_found(
    read: model.Part, settings: model.Part, name: str, host: str, sections: Collection[str], joined_before: bool
) -> model.Record:
    """A VM's "ssh" part of what the report keeps, from what its probe found."""
    unread = dict.fromkeys(("system", "claude", "github", "tailscale", "work"), "")
    if read.get("unreachable"):
        said = str(read.get("msg") or "")
        # The VM block's workspace, which a refused key's line at a controller checks against the gate (card L93).
        folder = str(settings.get("projects_dir") or "")
        return {
            "reached": False,
            "unreachable": said,
            "refusal": "floor" if read.get("refusal") == "floor" else model.status_refusal(said),
            **({"projects_dir": folder} if folder else {}),
            "system": None,
            "claude": None,
            "github": None,
            "tailscale": None,
            "vpn": None,
            "work": None,
            "unread": unread,
        }
    wanted = parts_wanted(sections)
    failed = str(read.get("msg") or "it failed") if read.get("failed") else ""
    user, root = _map(read.get("user")), _map(read.get("root"))
    if failed:
        user, root = {"msg": failed}, {"msg": failed}
    system = _part(user, "system", system_found, unread) if "system" in wanted else None
    claude = (
        _part(user, "claude", lambda part: claude_found(part, settings["claude"]), unread)
        if "claude" in wanted
        else None
    )
    github = (
        _part(user, "github", lambda part: github_found(part, settings["github"], host), unread)
        if "github" in wanted
        else None
    )
    work = (
        _part(user, "work", lambda part: model.status_work_read(part, settings["projects_dir"] or "~/projects"), unread)
        if "work" in wanted
        else None
    )
    tailscale = (
        _part(root, "tailscale", lambda part: tailscale_found(part, settings["tailscale"], name, joined_before), unread)
        if "tailscale" in wanted
        else None
    )
    vpn = None
    if settings["vpn"] == "tailscale" and tailscale is not None:
        vpn = {
            "kind": "tailscale",
            "address": tailscale["ipv4"],
            "case": tailscale["case"],
            "line": tailscale["line"],
            "left": tailscale["left"],
        }
    found = {
        "reached": True,
        "unreachable": "",
        "refusal": "",
        "system": system,
        "claude": claude,
        "github": github,
        "tailscale": tailscale,
        "vpn": vpn,
        "work": work,
        "unread": unread,
    }
    # aw status's alone (cli/status_inputs.py asks it).
    if "keys" in user:
        found["keys"] = _part(user, "keys", keys_found, unread) or {"unread": unread.pop("keys")}
    if "adopted" in user:
        found["marker"] = held(user["adopted"], str(settings.get("fleet_id") or ""))
        found["unfinished"] = found["marker"] == {"state": marker.THIS, "unfinished": True}
    return found


def held(answer: object, fleet: str) -> dict[str, object] | None:
    """What the probe's read of a listed machine's marker (guest/helper/marker_read.py's at) says for the fleet fleet,
    by guest/marker.py's read_line and state: its state and the values a person is shown (§16.4: the reason, IDs held
    to their pattern, never a byte of it), for this fleet's whether it is unfinished; why it was not read, for a read
    that failed or an answer of no such shape (card J21, review 557's L1). None for no fleet."""
    read = marker.read_line(answer)
    if isinstance(read, marker.NotReached):
        if isinstance(answer, dict) and answer.get("failed"):
            return {"unread": str(answer.get("msg") or "it failed")}
        return {"unread": read.why}
    if not fleet:
        return None
    state = marker.state(fleet, read)
    if isinstance(read, marker.Unreadable):
        return {"state": state, "reason": read.reason}
    if state == marker.THIS:
        return {"state": state, "unfinished": marker.unfinished(fleet, read)}
    if isinstance(read, marker.Fields):
        return {"state": state, "fleet": read.fleet, "controller": read.controller}
    return {"state": state}
