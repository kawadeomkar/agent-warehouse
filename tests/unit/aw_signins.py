"""The sign-in stand-ins of a stand-in machine (tests/unit/aw_machine.py): `claude auth login` as Claude Code 2.1.333
and gh's device flow and logout as gh 2.106.0 behave held over ssh with no terminal (experiment X26's result, sections
3, 5, 7 and 8; docs/architecture/engine/10-guest.md). Every other call goes to today's fakes, tests/molecule's
fake_claude.sh and fake_gh.sh, sourced as they are, with their state files, which 2.x's tests keep.

- claude never ends at its input's end, only at SIGTERM (143), by its own outcome, or, so that a test that failed leaves
  none on a lane, 900 seconds (LONGEST) after its input's end (the seconds of a file fake-deadline, where there is one),
  logged "deadline", exit 1; prints the short page, then its prompt with no newline; with BROWSER set, listens on
  127.0.0.1 for its callback, with no lookup of the address's name, as Claude Code's own listener, and runs BROWSER with
  the full page, its input and output on /dev/null, so a page writer reaches the channel only through its parent's own
  output (/proc/$PPID/fd/1); answers a code with no "#" on standard error and waits again; refuses with "Couldn't log
  in: ..." and exit 1; and ends the attempt from its own callback, never through its standard input, refusing one of
  another attempt's state or with no code as it refuses a code (the strict side: X26 sent none). `--version` is
  2.1.333's, or 2.1.296's under fake-2.1.296; fake-absent is the fake's, a machine without Claude Code.
- gh prints every line of its device flow on standard error, an empty line first, and never reads its input; `auth
  logout` of a stored token with the `gho_` prefix, which the device flow gives, revokes it as gh 2.106.0 does
  (cli/cli's pkg/cmd/auth/logout): it prints gh's revoke line, records it in calls.log and puts the token on the
  stand-ins' GitHub's list of revoked tokens (REVOKED_LIST beside this file, which the wrapper names to today's fake as
  FAKE_GH_REVOKED, so a later `auth status` of that token on any machine is refused, HTTP 401); a token already revoked
  fails as gh fails (HTTP 404), its login kept, exit 1. With `--no-revoke` it revokes nothing and warns so. With no
  login stored, or a --user that is not the stored login, it refuses in gh's words, exit 1. `--version` is 2.106.0's, or
  fake-release's: a gh older than 2.106.0 revokes nothing and refuses `--no-revoke` as an unknown flag.

Run on a machine as `<python> -E -s <this file> claude|gh <the program's words>`, by the wrappers `programs()` writes,
with the standard library and tests/unit/servers.py, copied beside it: -I's path would leave its folder out.
"""

from __future__ import annotations

import base64
import http.server
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from servers import Server

CLAUDE_RELEASE = "2.1.333"
OLD_RELEASE = "2.1.296"
GH_RELEASE = "2.106.0"
# The first gh whose logout revokes, and takes --no-revoke.
REVOKING = (2, 106)

OPENING = "Opening browser to sign in…"
VISIT = "If the browser didn't open, visit:"
PROMPT = "Paste code here if prompted > "
SHORT_PAGE = "https://claude.ai/oauth/authorize?z-{challenge}"
CLIENT = "00000000-0000-4000-8000-0000000000aa"
SCOPE = (
    "org%3Acreate_api_key+user%3Aprofile+user%3Ainference+user%3Asessions%3Aclaude_code+user%3Amcp_servers"
    "+user%3Afile_upload+user%3Aplugins+user%3Aprivacy_consents%3Awrite+org%3Adesktop_config"
)
FULL_PAGE = (
    "https://claude.com/cai/oauth/authorize?code=true&client_id={client}&response_type=code"
    "&redirect_uri=http%3A%2F%2Flocalhost%3A{port}%2Fcallback&scope={scope}&code_challenge={challenge}"
    "&code_challenge_method=S256&state={state}"
)
FOREIGN_PAGE = (
    "https://evil.example/cai/oauth/authorize?redirect_uri=http%3A%2F%2Flocalhost%3A{port}%2Fcallback&state={state}"
)
NOT_WHOLE = {
    CLAUDE_RELEASE: "That doesn't look like the full code. Copy all of it, including the # in the middle.",
    OLD_RELEASE: "Invalid code. Please make sure the full code was copied.",
}
REFUSED = {
    CLAUDE_RELEASE: "Couldn't log in: That code wasn't accepted. It may be incomplete, expired, already used, or from"
    " an earlier sign-in attempt. Sign in again to get a new code.",
    OLD_RELEASE: "Login failed: Request failed with status code 400",
}
CALLBACK_REFUSED = {
    CLAUDE_RELEASE: "Couldn't log in: Request failed with status code 400",
    OLD_RELEASE: "Login failed: Request failed with status code 400",
}
SIGNED_IN = "Login successful."
SUCCESS_PAGE = "https://platform.claude.com/oauth/code/success?app=claude-code"
CREDENTIALS = '{"claudeAiOauth": {"accessToken": "fake-access-token-0000"}}\n'
TERM_STATUS = 143
ABSENT = "bash: line 1: claude: command not found"
VERSION = "{release} (Claude Code)"
LONGEST = 900

DEVICE_PAGE = "https://github.com/login/device"
DEVICE_CODE = "FAKE-C0DE"
DEVICE_TOKEN = "gho_device0000000000"
CLIPBOARD = (
    "! Failed to copy one-time code to clipboard",
    "  No clipboard utilities available. Please install xsel, xclip, wl-clipboard or Termux:API add-on for"
    " termux-clipboard-get/set.",
)
FIRST_COPY = "! First copy your one-time code: {code}"
OPEN_PAGE = "Open this URL to continue in your web browser: {page}"
APPROVED = (
    "✓ Authentication complete.",
    "- gh config set -h github.com git_protocol {protocol}",
    "✓ Configured git protocol",
    "! Authentication credentials saved in plain text",
)
LOGGED_IN = "✓ Logged in as {login}"
EXPIRED = "failed to authenticate via web browser: context deadline exceeded"
NO_CODE = "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com\n"
TWO_ACCOUNTS = "unable to determine which account to log out of, please specify `--hostname` and `--user`"
REVOKED = "✓ Revoked GitHub CLI OAuth token for {login} (github.com)"
LOGGED_OUT = "✓ Logged out of github.com account {login}"
NOT_LOGGED_IN = "not logged in to any hosts"
NOT_THAT_ACCOUNT = "not logged in to github.com account {login}"
NOT_REVOKED = "! Authentication token was not revoked."
REVOKE_FAILED = (
    "failed to revoke GitHub CLI OAuth token: HTTP 404 (Not Found)\nLocal credentials were kept.\nRetry, or log out"
    " locally without revoking:\n  gh auth logout --hostname github.com --user {login} --no-revoke"
)
UNKNOWN_FLAG = "unknown flag: --no-revoke"
GH_VERSION = "gh version {release} (2026-11-25)\nhttps://github.com/cli/cli/releases/tag/v{release}"
REVOKED_LIST = "github-revoked"

DEVICE_FLOW = '"auth login --hostname github.com --git-protocol "*" --web --skip-ssh-key"*'
LOGOUT = '"auth logout --hostname github.com"|"auth logout --hostname github.com "*'


def programs(folder: Path, python: str) -> dict[str, str]:
    """The machine's claude and gh: each takes its sign-in to this file, copied into folder, and sources today's fake,
    copied there too, for every other call, $0 and the words kept."""
    here = folder / "signins.py"
    return {
        "claude": (
            '#!/bin/sh\ncase "$1 $2" in\n'
            f'  "auth login"|"--version ") exec "{python}" -E -s "{here}" claude "$@" ;;\nesac\n'
            f'. "{folder / "fake_claude.sh"}"\n'
        ),
        "gh": (
            f'#!/bin/sh\nFAKE_GH_REVOKED="{folder / REVOKED_LIST}"\nexport FAKE_GH_REVOKED\n'
            f'case "$*" in\n  {DEVICE_FLOW}|{LOGOUT}|--version) exec "{python}" -E -s "{here}" gh "$@" ;;\nesac\n'
            f'. "{folder / "fake_gh.sh"}"\n'
        ),
    }


def _write(fd: int, text: str) -> None:
    try:
        os.write(fd, text.encode())
    except OSError:
        pass


def _out(text: str) -> None:
    _write(1, text)


def _err(text: str) -> None:
    _write(2, text)


def _note(log: Path, line: str) -> None:
    with log.open("a") as kept:
        kept.write(line + "\n")


def _on_term(log: Path) -> None:
    def ended(*_: object) -> None:
        _note(log, "TERM")
        os._exit(TERM_STATUS)

    signal.signal(signal.SIGTERM, ended)


def _token() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def _knob(state: Path, name: str) -> bytes | None:
    try:
        return (state / name).read_bytes()
    except FileNotFoundError:
        return None


def _signed_in(home: Path, log: Path, how: str) -> None:
    credentials = home / ".claude" / ".credentials.json"
    credentials.parent.mkdir(parents=True, exist_ok=True)
    old = os.umask(0o077)
    try:
        credentials.write_text(CREDENTIALS)
    finally:
        os.umask(old)
    _note(log, how)
    _out(SIGNED_IN + "\n")


class _Callback(http.server.BaseHTTPRequestHandler):
    server: _Listener

    def do_GET(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/callback":
            self.send_error(404)
            return
        query = urllib.parse.parse_qs(url.query)
        if not query.get("code", [""])[0] or query.get("state", [""])[0] != self.server.attempt:
            self.send_error(400)
            self.server.outcome = "refused"
            return
        rejected = _knob(self.server.state, "fake-reject") is not None
        self.send_response(400 if rejected else 302)
        if not rejected:
            self.send_header("Location", SUCCESS_PAGE)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.server.outcome = "rejected" if rejected else "accepted"

    def log_message(self, *_: object) -> None:
        pass


class _Listener(Server):
    """Bound as Claude Code binds its callback's port, with no lookup of the address's name (card F42), before BROWSER
    runs."""

    def __init__(self, state: Path, log: Path, attempt: str) -> None:
        super().__init__(("127.0.0.1", 0), _Callback)
        self.state, self.log, self.attempt = state, log, attempt
        self.outcome: str | None = None


def _serve(listener: _Listener, home: Path, release: str) -> None:
    while listener.outcome is None:
        listener.handle_request()
    _note(listener.log, "callback")
    if listener.outcome in ("rejected", "refused"):
        _note(listener.log, listener.outcome)
        _err(CALLBACK_REFUSED[release] + "\n")
        os._exit(1)
    _signed_in(home, listener.log, "accepted")
    os._exit(0)


def _wait_for_ever(log: Path, state: Path) -> None:
    ends = time.monotonic() + _seconds(state, "fake-deadline", LONGEST)
    while time.monotonic() < ends:
        time.sleep(0.5)
    _note(log, "deadline")
    os._exit(1)


def claude(words: list[str]) -> int:
    home = Path(os.environ["HOME"])
    state = home / ".claude" / "fake"
    state.mkdir(parents=True, exist_ok=True)
    log = state / "calls.log"
    _on_term(log)
    _note(log, " ".join(words))
    if (state / "fake-absent").exists():
        _err(ABSENT + "\n")
        return 127
    release = OLD_RELEASE if (state / f"fake-{OLD_RELEASE}").exists() else CLAUDE_RELEASE
    if words == ["--version"]:
        _out(VERSION.format(release=release) + "\n")
        return 0
    no_page = _knob(state, "fake-no-page")
    if no_page is not None:
        _write(2, no_page.decode("utf-8", "replace"))
        return 1
    challenge, attempt = _token(), _token()
    _out(f"{OPENING}\n{VISIT}\n{SHORT_PAGE.format(challenge=challenge)}\n{PROMPT}")
    browser = os.environ.get("BROWSER")
    if browser:
        listener = _Listener(state, log, attempt)
        port = listener.server_address[1]
        threading.Thread(target=_serve, args=(listener, home, release), daemon=True).start()
        page = FOREIGN_PAGE if (state / "fake-foreign-page").exists() else FULL_PAGE
        page = page.format(client=CLIENT, port=port, scope=SCOPE, challenge=challenge, state=attempt)
        try:
            subprocess.Popen(
                [browser, page], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except OSError as error:
            _note(log, f"BROWSER not run: {error.strerror}")
    if (state / "fake-gone").exists():
        _note(log, "gone")
        return 1
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            _note(log, "eof")
            _wait_for_ever(log, state)
        code, hash_, rest = line.decode("utf-8", "replace").strip().partition("#")
        if not hash_ or not code or not rest:
            _note(log, "invalid")
            _err(NOT_WHOLE[release] + "\n")
            continue
        if (state / "fake-reject").exists():
            _note(log, "rejected")
            _err(REFUSED[release] + "\n")
            return 1
        refusal = _knob(state, "fake-refusal")
        if refusal is not None:
            _note(log, "refused")
            _write(2, refusal.decode("utf-8", "replace"))
            return 1
        _signed_in(home, log, "accepted")
        return 0


def _seconds(state: Path, name: str, default: float) -> float:
    given = (_knob(state, name) or b"").decode().strip()
    return float(given) if given else default


def _after(words: list[str], option: str) -> str | None:
    return words[words.index(option) + 1] if option in words[:-1] else None


def gh_device_flow(words: list[str], state: Path) -> int:
    no_code = _knob(state, "fake-no-code")
    if no_code is not None:
        _write(2, no_code.decode("utf-8", "replace") or NO_CODE)
        return 1
    if (state / "fake-hang").exists():
        time.sleep(600)
        return 1
    page = (_knob(state, "fake-page") or DEVICE_PAGE.encode()).decode().strip()
    _err("\n" + "\n".join([*CLIPBOARD, FIRST_COPY.format(code=DEVICE_CODE), OPEN_PAGE.format(page=page)]) + "\n")
    if (state / "fake-quit").exists():
        return 1
    if (state / "fake-expire").exists():
        time.sleep(_seconds(state, "fake-expire", 1))
        _err(EXPIRED + "\n")
        return 1
    held = time.monotonic() + LONGEST
    while (state / "fake-approve-held").exists() and time.monotonic() < held:
        time.sleep(0.05)
    time.sleep(_seconds(state, "fake-approve-after", 2))
    token = state / "fake-token"
    token.write_text(DEVICE_TOKEN + "\n")
    token.chmod(0o600)
    protocol = _after(words, "--git-protocol") or "https"
    _err("\n".join(APPROVED).format(protocol=protocol) + "\n")
    said = _knob(state, "fake-said")
    login = (_knob(state, "fake-login") or b"molecule").decode().strip()
    if said is not None:
        _write(2, said.decode("utf-8", "replace"))
    else:
        _err(LOGGED_IN.format(login=login) + "\n")
    return 0


def _release(state: Path) -> str:
    return (_knob(state, "fake-release") or GH_RELEASE.encode()).decode().strip()


def _revoking(state: Path) -> bool:
    return tuple(int(part) for part in _release(state).split(".")[:2]) >= REVOKING


def _revoked(state: Path) -> Path:
    return Path(os.environ.get("FAKE_GH_REVOKED") or state / "fake-revoked")


def gh_logout(words: list[str], state: Path, log: Path) -> int:
    user = _after(words, "--user")
    kept = "--no-revoke" in words
    if kept and not _revoking(state):
        _err(UNKNOWN_FLAG + "\n")
        return 1
    if (state / "fake-two-accounts").exists() and user is None:
        _err(TWO_ACCOUNTS + "\n")
        return 1
    token = state / "fake-token"
    held = (_knob(state, "fake-token") or b"").decode().strip()
    if not held:
        _err(NOT_LOGGED_IN + "\n")
        return 1
    login = (_knob(state, "fake-login") or b"molecule").decode().strip()
    if user is not None and user != login:
        _err(NOT_THAT_ACCOUNT.format(login=user) + "\n")
        return 1
    if held.startswith("gho_") and not kept and _revoking(state):
        revoked = _revoked(state)
        if held in (revoked.read_text().split() if revoked.exists() else ()):
            _err(REVOKE_FAILED.format(login=login) + "\n")
            return 1
        _note(revoked, held)
        _err(REVOKED.format(login=login) + "\n")
        _note(log, f"revoked github.com {login}")
    token.unlink(missing_ok=True)
    (state / "fake-source").unlink(missing_ok=True)
    _err(LOGGED_OUT.format(login=login) + "\n")
    if kept:
        _err(NOT_REVOKED + "\n")
    return 0


def gh(words: list[str]) -> int:
    state = Path(os.environ["HOME"]) / ".config" / "gh"
    state.mkdir(parents=True, exist_ok=True)
    log = state / "calls.log"
    _on_term(log)
    _note(log, " ".join(words))
    if words[:2] == ["auth", "logout"]:
        return gh_logout(words, state, log)
    if words == ["--version"]:
        _out(GH_VERSION.format(release=_release(state)) + "\n")
        return 0
    return gh_device_flow(words, state)


def main(argv: list[str]) -> int:
    program, *words = argv
    return claude(words) if program == "claude" else gh(words)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
