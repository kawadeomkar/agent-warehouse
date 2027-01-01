"""What is said of a VM's sign-ins, as functions of what is known of it: the line, and whether it leaves something
to do.

One definition for every one who says it: layer 2's sign-ins (guest/layer2/), and aw status, which reads the same
state its own way (claude_vm.status.found) and shows the same line. NEXT STEPS and the report never say
two things of one VM.

Nothing here reads or writes anything, and no token or key reaches it: each takes whether one is set. A command a
line names is given in its facts (configure_command, login_command, reconfigure_command, vault_command), made by the
caller with the host's flag; where a sentence names the program itself, its name is the parameter program, which every
caller gives.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ..text import one_line, plain_text

REKEY_WAY = (
    "run {deploy} at a terminal, which shows both keys and, on your y, puts the new one in place of the old here and in"
    " the fleet's vault"
)

# What a line is said from, as found.py and layer 2 make it; each line reads the facts it names.
type Facts = Mapping[str, Any]
# The kind of controller job that mints a GitHub App's token for a machine (claude_vm.names' MINT_GITHUB).
MINT = "credentials.mint"
# The files sshd reads by default, which the probe reads where sshd did not answer (guest/helper/status_probe.py's).
KEY_FILES = (".ssh/authorized_keys", ".ssh/authorized_keys2")


def github_too_old_said(auth: object) -> str:
    """What follows gh's own words when it could not report its state: a gh too old for --json, the only one that
    fails it."""
    fix = (
        "Install gh from GitHub's apt repository (dev_tools_install_gh: true), or set github_auth: false to leave gh"
        " alone."
        if auth
        else "This project leaves gh alone there (github_auth: false)."
    )
    return f"`gh auth status --json` needs gh 2.81.0 or newer. {fix}"


def _shell(facts: Facts) -> str:
    """The words a person's ssh to the VM takes before a command at a terminal: a listed machine's alias where facts
    name one (card J12a), else the account at the host through via."""
    if facts.get("alias"):
        return f"ssh -t {facts['alias']}"
    return f"ssh{' ' + facts['via'] if facts.get('via') else ''} -t {facts['user']}@{facts['host']}"


def github_login_report(facts: Facts) -> dict[str, object]:
    """How gh is signed in, as {"line", "left"}: the line login_report.yml says, and whether NEXT STEPS records it - a
    gh too old to say where gh is the role's business, a device-flow login without the workflow scope, a sign-out that
    nothing in this run ends. A command that ends the line has no full stop after it: one would be pasted along."""
    auth = facts["auth"]
    how = {
        "pat": "with the personal access token this project put there"
        if facts["is_ours"]
        else "with a personal access token of your own",
        "oauth": "through a device-flow login",
        "env": "through a GH_TOKEN or GITHUB_TOKEN in its environment, which this role leaves alone",
        "app": "with the GitHub App's hourly token, which the controller mints",
        "other": "in a way this role does not manage",
    }
    out = "not signed in to GitHub, so only public repositories are cloned and git push fails there."
    workflow = facts["lacks_workflow"] and not facts.get("app")
    both = facts["token_wanted"] and facts["token_set"]
    token = facts.get("token_name") or "vault_github_token"
    if not facts["gh_found"]:
        line = "gh is not installed (dev_tools_install_gh), so there is nothing to sign in."
    elif facts["status_rc"] != 0:
        line = f"gh could not report its login state ({facts['status_said'] or 'no output'}); " + github_too_old_said(
            auth
        )
    elif facts["signed_in"]:
        line = (
            f"{'signed in' if facts['login_done'] else 'already signed in'} to GitHub as {facts['account'] or '?'}"
            f" {how[facts['kind']]}."
        )
        if workflow:
            line += (
                " Its token lacks the workflow scope, so a push that changes .github/workflows/ is refused; add it"
                f" with: {_shell(facts)} gh auth refresh -h github.com -s workflow"
            )
    elif not auth:
        line = "not signed in to GitHub, and this project leaves gh alone there (github_auth: false)."
    elif both and facts["role_follows"]:
        line = f"{out} {token} is set, and the role signs gh in with it next, in this run."
    elif both:
        line = (
            f"{out} {token} is set, so configuration signs gh in with it, or says what stops it: "
            + facts["configure_command"]
        )
    elif facts["auth_method"] == "token":
        line = f"{out} github_auth_method is token, so set {token}, then run {facts['configure_command']}"
    elif facts.get("app"):
        line = f"{out} {GITHUB_APP_MINTS}"
    elif not facts["login_command"]:
        line = f"{out} {_capital(facts['unhosted'])}."
    else:
        line = (
            f"{out} Run {facts['login_command']} to sign in by the device flow; that run clones the private"
            " repositories too."
        )
    if facts.get("app_waits") and auth:
        line = f"{APP_WAITS} {line}"
    left = facts["gh_found"] and (
        (facts["status_rc"] != 0 and auth)
        or workflow
        or (not facts["signed_in"] and auth and not (both and facts["role_follows"]))
    )
    return {"line": line, "left": bool(left)}


NOT_GIVEN = "not given (an agent's VM)"
# §16.10
GITHUB_APP_MINTS = (
    f"Under the GitHub App opt-in the controller's mint signs it in with the App's token: a mint now ({MINT})"
)
OWN_LEFT = (
    "Under the GitHub App opt-in it is left as it is, and no mint signs in over it: to sign gh in with a token instead,"
    " set github_token and github_auth_method: token, then run {configure}"
)
APP_WAITS = (
    "github_app is on, but the fleet's record names no controller, whose mint it waits on, so gh is signed in as with"
    " it off:"
)


NO_CONTROLLER = "none"


def github_app_on(value: object, controller: str | None) -> bool:
    """Whether the GitHub App's opt-in takes effect: github_app on, and the fleet's record naming a controller (its ID;
    None for no record, NO_CONTROLLER, fleet/record.py's NONE, for none), whose mint it waits on. With none, every road
    is as with it off (§16.10)."""
    return value is True and controller is not None and controller != NO_CONTROLLER


def github_not_given(command: str) -> str:
    """gh with no login on a VM an agent made, which has the owner's only by a person's act: command, the line that
    gives it. Nothing is left to do."""
    said = f"{NOT_GIVEN}, so only public repositories are cloned and git push fails there."
    return f"{said} A person gives it with: {command}" if command else said


def github_refused(facts: Facts) -> dict[str, object]:
    """A login gh holds whose token GitHub refused (REFUSED), but the GitHub App's under its opt-in
    (github_app_refused), as {"line", "left"}: whose it is, gh's words, and the step that gives gh a token GitHub
    takes, never "not signed in"; layer 2's sign-in and aw status say it alike (live check F15). token_held: the login
    is known to be github_token's, which status, reading no token, never knows. Wherever a token is the method, the step
    is configure's: aw login starts no device flow there. A command that ends the line has no full stop."""
    whose = "this product's token" if facts["is_ours"] else "a login of your own"
    said = (
        f"gh holds a login to GitHub as {facts['account'] or '?'} by {whose}, whose token GitHub refused"
        f" ({facts['error'] or 'no answer'})."
    )
    configure = facts["configure_command"]
    if not facts["auth"]:
        return {"line": f"{said} This project leaves gh alone there (github_auth: false).", "left": False}
    if facts["token_held"]:
        said += f" It is github_token: set a token GitHub takes, then run {configure}"
    elif facts.get("app") and facts["is_ours"]:
        said += (
            " Under the GitHub App opt-in the controller's mint signs gh in over it with the App's token: a mint now"
            f" ({MINT})"
        )
    elif facts.get("app"):
        said += f" {OWN_LEFT.format(configure=configure)}"
    elif facts["is_ours"] and facts["token_wanted"] and facts["token_set"]:
        said += f" github_token is set, so configuration signs gh in with it, or says what stops it: {configure}"
    elif facts["auth_method"] == "token" and facts["token_set"]:
        said += f" github_auth_method is token, so configuration signs gh in with github_token over it: {configure}"
    elif facts["auth_method"] == "token":
        said += f" github_auth_method is token, so set github_token, then run {configure}"
    elif facts["token_wanted"]:
        said += f" github_token only lists beside it: set github_auth_method: token and run {configure}"
    elif facts["login_command"]:
        said += f" Sign gh in again with {facts['login_command']}"
    else:
        said += f" {_capital(str(facts['unhosted']))}."
    return {"line": said, "left": True}


def github_unchecked(account: str, error: str) -> str:
    """aw status's line of a login gh holds whose check met no refusal of GitHub's (REFUSED): GitHub out of reach, the
    check out of time (gh's state timeout), or an answer that refuses nothing, error in gh's words. No sign-in mends
    that, so none is advised (live check F15)."""
    return (
        f"gh holds a login to GitHub as {account or '?'}, which it could not check with GitHub"
        f" ({error or 'no answer'}): the check failed, not the login, so it needs no new sign-in."
    )


def checkouts_unnamed(configure_command: str) -> str:
    """The line of a machine whose checkouts and derived git identity are passed over, github_username naming no
    GitHub account: the setting, how it is set, and configure_command, which then clones them. A command that ends the
    line has no full stop."""
    return (
        "no repository is cloned and no git identity is derived, as github_username names no GitHub account: name the"
        " account whose repositories are cloned with aw settings github_username --value followed by its name, then run"
        f" {configure_command}"
    )


def unlisted_keys(found: list[Mapping[str, str]], remove_command: str, more: int = 0, defaults: bool = False) -> str:
    """The one line of a machine whose account's files hold key lines that vm_ssh_public_keys does not list, found,
    each by its fingerprint and file, and more not named: that each is the person's to read, which to list, and
    remove_command, the form of the line that takes one off; defaults, where sshd did not answer as the probe was not
    root and KEY_FILES were read. A command that ends the line has no full stop."""
    count = len(found) + more
    named = ", ".join(f"{each['fingerprint']} in {each['file']}" for each in found)
    named += f", and {more} more" if more else ""
    lines, verb = ("a key line", "logs") if count == 1 else (f"{count} key lines", "log")
    read = " and ".join(KEY_FILES)
    only = f"; only {read} were read, as sshd tells root alone which files it reads" if defaults else ""
    return (
        f"{lines} of its account that no list names {verb} in ({named}){only}: add each of yours to"
        f" vm_ssh_public_keys, and take any other off with {remove_command}"
    )


def sshd_unasked(said: str) -> str:
    """The one line of a machine whose root asked sshd -T which files it reads for the account and had no answer, said,
    why in the probe's whole words: that KEY_FILES alone were read for its key lines, whatever else they held."""
    return (
        f"the files sshd reads for its account could not be asked, as {said}: only"
        f" {' and '.join(KEY_FILES)} were read for its key lines"
    )


def listed_unnamed(listed: str) -> str:
    """The refusal of listed, a list of repositories to clone, where github_username names no GitHub account to compare
    its names with: the deploy's at its start and the clones step's."""
    return (
        f"{listed} names repositories to clone, but github_username names no GitHub account to compare them with, so"
        " none is cloned: set github_username to the account that owns them"
    )


# gh's check of a login refused by GitHub, as gh's state error says it, a 401 alone; any other error, a 403 among
# them, is a login gh could not check with GitHub: layer 2's sign-in and aw status read it alike.
REFUSED = re.compile(r"HTTP 401")


def github_app_refused(account: str, error: str) -> str:
    """The line of gh's login as a GitHub App's bot whose token GitHub refused, its hour out, and the mint as its next
    step: layer 2's sign-in and aw status say it alike. A command that ends the line has no full stop."""
    return (
        f"gh holds a login to GitHub as {account}, the GitHub App's, whose token GitHub refused ({error}). Its hour is"
        f" out: a mint now ({MINT}) signs gh in with the GitHub App's next token"
    )


# The account gh records for a GitHub App installation's token, the App's bot (experiment X78): gh's own word for that
# kind of login, which layer 2's sign-in and aw status read alike.
APP_ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*\[bot\]")

# The cases that leave something to do whatever else holds.
TAILSCALE_OPEN = frozenset(
    {
        "check-no-package",
        "check-daemon-down",
        "connecting",
        "would-join",
        "page-pending",
        "expired",
        "refused",
        "NeedsMachineAuth",
        "Stopped",
    }
)


def _tailscale_case(facts: Facts) -> str:
    """Which of the report's lines applies: a case of its own, else the backend's state."""
    backend, check = facts["backend"], facts["check_mode"]
    needs_login = backend == "NeedsLogin"
    if not facts["ours"]:
        return "not-ours"
    if facts["check_without_package"]:
        return "check-no-package"
    if check and not facts["daemon_up"]:
        return "check-daemon-down"
    if backend in ("NoState", "Starting"):
        return "connecting"
    if check and facts["first_join"] and facts["key_wanted"] and not facts["key_refused_locally"]:
        return "would-join"
    if needs_login and facts["auth_url"]:
        return "page-pending"
    if needs_login and facts["joined"]:
        return "expired"
    if (
        needs_login
        and facts["key_wanted"]
        and not facts["key_held_back"]
        and (facts["join_ran"] or facts["key_refused_locally"])
    ):
        return "refused"
    return backend


def _capital(said: str) -> str:
    return said[:1].upper() + said[1:]


def _login(facts: Facts, does: str, *, start: bool = False) -> str:
    """The facts' login_command and what it does; where they give none (a name two hosts hold, read at a controller:
    §16.11), unhosted, theirs, which says why no line signs the VM in, in its place, a capital first where it starts a
    sentence (start): never a command's, which is pasted as it stands."""
    login = facts["login_command"]
    return f"{login} {does}" if login else _capital(str(facts["unhosted"])) if start else str(facts["unhosted"])


def _key(facts: Facts) -> str:
    """The name the caller's vault keeps the key under (key_name), else the fleet's secret store's."""
    return str(facts.get("key_name") or "tailscale_auth_key")


def _tailscale_refused(facts: Facts) -> str:
    configure, or_browser, key = facts["configure_command"], "", _key(facts)
    if facts["auth_method"] != "key" and facts["login_command"]:
        or_browser = f", or sign in by the browser: {facts['login_command']}"
    why = facts["refused_why"]
    if facts["key_refused_locally"]:
        return (
            f"Tailscale refused {key} ({why}): an OAuth client secret needs the tags it may apply"
            f" in tailscale_advertise_tags. Set them and run {configure}"
        )
    if why:
        return (
            f"Tailscale refused {key} ({why}) - it has expired, been used up or been revoked. Put"
            f" a new one in the vault (reusable, pre-approved, tagged) and run {configure}{or_browser}"
        )
    said = one_line(facts["join_stderr"], None) or "no reason given"
    return f"Tailscale did not join with {key} ({said}). {configure} tries again{or_browser}"


def _tailscale_expired(facts: Facts) -> str:
    if facts["expired_elsewhere"]:
        return (
            "signed out of Tailscale (its key expired). It was signed in outside this project, so it is left as it"
            " is: sign it in again on the VM, the way it was signed in."
        )
    if facts["auth_method"] != "key":
        return f"signed out of Tailscale (its key expired). {_login(facts, 'signs it in again', start=True)}."
    tag = ", delete the line joined: tailscale from its notes in Proxmox" if facts["joined_before"] else ""
    return (
        "signed out of Tailscale (its key expired), and tailscale_auth_method key never signs a VM in by the browser"
        f" nor sends the key to a node that had a login: run sudo tailscale logout on it{tag}, then"
        f" {facts['configure_command']} joins it with the key."
    )


def _vault(facts: Facts, program: str) -> str:
    """The command that files the key: the caller's vault_command; ValueError where the caller gives none, as
    _again's."""
    given = facts.get("vault_command")
    if given:
        return str(given)
    raise ValueError(f"{program}'s lines name the vault's own name for the key: give key_name and vault_command")


def _tailscale_needs_login(facts: Facts, program: str) -> str:
    """The NeedsLogin line. key_wanted is whether a key is filed under auto and key (never the key itself): the key is
    named as joining the VM only where one is filed and the VM never joined, and never on a listed machine
    (key_not_allowed, which 2.x never sets), which no key joins (§16.10)."""
    configure, method = facts["configure_command"], facts["auth_method"]
    filed, key = facts["key_wanted"], _key(facts)
    browser = _login(facts, "signs it in from your browser")

    def alternative(lead: str) -> str:
        return f"{lead}{browser}." if facts["login_command"] else f". {_capital(facts['unhosted'])}."

    if facts["sign_in_follows"] and method != "key":
        return f"Tailscale is installed; {program} deploy signs it in next, in this run."
    if method == "key" and facts.get("key_not_allowed"):
        return (
            f"Tailscale is installed but not signed in, and tailscale_auth_method is key, but {key} is never sent to a"
            " machine machines.yml lists, so no key joins it; set tailscale_auth_method to auto or web"
            + alternative(", and ")
        )
    if method == "key" and facts["key_held_back"]:
        return (
            f"Tailscale is installed but not signed in, and {key} is not sent again to a VM that joined before"
            + alternative("; with tailscale_auth_method auto, ")
        )
    if method == "key" and facts["joined_before"]:
        return (
            "Tailscale is installed but not signed in, and tailscale_auth_method key sends no key to a VM that joined"
            " before, filed or not" + alternative("; with tailscale_auth_method auto, ")
        )
    if method == "key" and not filed:
        vault = _vault(facts, program)
        return (
            f"Tailscale is installed but not signed in, and tailscale_auth_method is key with no {key} filed: put"
            f" one in the vault ({vault}), then {configure} joins it"
            + alternative("; or, with tailscale_auth_method auto, ")
        )
    if method == "key":
        return (
            f"Tailscale is installed but not signed in. {configure} joins it with {key} (tailscale_auth_method: key)."
        )
    after = "."
    if facts["key_held_back"]:
        after = f"; {key} is not sent again to a VM that joined before."
    elif method == "auto" and filed:
        after = f"; {key} joins it on the next {program} deploy --only configure."
    signs = _login(facts, "signs it in from your browser", start=True)
    return f"Tailscale is installed but not signed in. {signs}{after}"


def _again(facts: Facts, program: str) -> str:
    """The command that configures the VM again, for check mode's two lines: the caller's reconfigure_command, made with
    the host's flag; ValueError where it gives none, so that no line names a VM without its host. Check mode's alone:
    status reads no run in check mode, and names no such command."""
    given = facts.get("reconfigure_command")
    if given:
        return given
    raise ValueError(
        f"{program}'s lines name a VM's command whole, from the printer with its host: give reconfigure_command"
    )


def _tailscale_line(case: str, facts: Facts, program: str) -> str:
    """One line: how the VM is on Tailscale, and the command that does the next thing where there is one. What the VM
    reports - its name, its tailnet - goes through plain_text, since the VM's user chooses it. The tailnet is said so
    that a login someone else approved first shows by a name the user knows; not under a control server of the user's
    own, where only its admin approves a login, and Headscale sends its own constant ("headscale")."""
    vm, backend = facts["name"], facts["backend"]
    shown = plain_text(facts["dns_name"] or facts["self_name"] or facts["hostname"])
    tailnet = (
        f"in the tailnet {plain_text(facts['tailnet'])} " if facts["tailnet"] and not facts["login_server"] else ""
    )
    where = f"{tailnet}as {shown} ({facts['ipv4'] or 'no IPv4 address yet'})"
    configure, admin = facts["configure_command"], facts["admin_page"]
    if case == "check-no-package":
        return f"Tailscale is not installed, and check mode installs nothing; {_again(facts, program)} installs it."
    if case == "check-daemon-down":
        return f"tailscaled is not running, and check mode starts nothing; {_again(facts, program)} starts it."
    if case == "not-ours":
        said = (
            f"on Tailscale {where}; installed"
            if backend == "Running"
            else f"Tailscale is installed ({backend if facts['daemon_up'] else 'its daemon is not running'})"
        )
        return f"{said} outside this project, so it is left as it is."
    if case == "connecting":
        return (
            f"Tailscale is still connecting ({backend}) after {facts['settle_seconds']} seconds, so nothing was"
            f" changed. {configure} reads it again."
        )
    if case == "Running":
        parts = [
            ("joined Tailscale " if facts["joined_now"] else "on Tailscale ")
            + where
            + (
                "."
                if facts["login_ours"]
                else "; signed in outside this project, so its settings are left as they are."
            )
        ]
        if facts["name_taken"]:
            parts.append(
                f"A device named {facts['hostname']} is already in your tailnet, likely the VM this one replaced:"
                f" delete it at {admin}, then rename this one to {facts['hostname']} there."
            )
        if facts["set_changed"] and not facts["from_login"]:
            parts.append(f"Changed: tailscale {' '.join(facts['set_cmd'])}.")
        elif facts["check_mode"] and facts["login_ours"] and facts["set_flags"]:
            parts.append(f"Check mode: tailscale set {' '.join(facts['set_flags'])} would run.")
        if facts["tags_missing"]:
            parts.append(
                f"It lacks {', '.join(facts['tags_missing'])}, which tailscale_advertise_tags asks for: set its tags"
                f" in the admin console (Machines, {shown.split('.')[0]}, Edit ACL tags)."
            )
        return " ".join(parts)
    if case == "NeedsMachineAuth":
        return (
            f"signed in to Tailscale and waiting for an admin to approve it at {admin}; it connects by itself once"
            " approved."
        )
    if case == "Stopped":
        return "Tailscale is down (tailscale down on the VM). sudo tailscale up there brings it back."
    if case == "expired":
        return _tailscale_expired(facts)
    if case == "refused":
        return _tailscale_refused(facts)
    if case == "would-join":
        return f"Tailscale would join with {_key(facts)}; check mode sends nothing. {configure} joins it."
    if case == "page-pending":
        return (
            f"not signed in to Tailscale yet - the page stays valid for 7 days and {vm} joins by itself once you"
            f" approve it; {_login(facts, 'gives a fresh page')}."
        )
    if case == "NeedsLogin":
        return _tailscale_needs_login(facts, program)
    return f"Tailscale is {backend}."


def tailscale_report(facts: Facts, program: str) -> dict[str, object]:
    """How the VM is on Tailscale, as {"case", "line", "left"}. ``left`` is whether NEXT STEPS records the line: a page
    waiting, a login expired, a key refused, a node stopped or still connecting, an approval or a sign-in to come, a
    name taken or tags missing; never a node that runs as it should, or a Tailscale this role leaves alone. program is
    the name the line's own words give the program (the module's docstring)."""
    case = _tailscale_case(facts)
    left = (
        case in TAILSCALE_OPEN
        or (case == "NeedsLogin" and not (facts["sign_in_follows"] and facts["auth_method"] != "key"))
        or (case == "Running" and bool(facts["name_taken"] or facts["tags_missing"]))
    )
    return {"case": case, "line": _tailscale_line(case, facts, program), "left": left}
