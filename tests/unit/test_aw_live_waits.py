"""What a person must read of a wait for them is said above the live region (lib/claude_vm/runs/live.py,
lib/claude_vm/runs/view.py; docs/architecture/engine/8-runs.md §16.8; card C59).

At a pseudo-terminal of 80 columns under the region (tests/unit/vt.py's screen), a run made as
tests/unit/test_aw_live.py's canned runs are, a fleet of two at its sign-ins: GitHub's line with the code handed to the
terminal's seam (runs/live.py's hand), the wait it opens, and after the region's redraws and a report of the other
machine's, the screen holds the code line whole and the region's line holds the code; a wait with a page (Tailscale's
web login) said above whole, its page on a line of its own; a question's own wait not said again, and a wait opened
while the question is up said once it ends, after the answer. `aw login --only github` on the stand-in machines, through
the flow itself, is tests/unit/test_aw_login_github.py's.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import test_aw_live as canned
from vt import VT

from claude_vm.guest.signin import github as device

COLS, ROWS = 80, 40
CODE = "WXYZ-2345"
ALPHA = SimpleNamespace(name="alpha")
LINE = device.shown(ALPHA, CODE, device.Count(), opens=True, foreign=False)
WAITS = device.waits(ALPHA, "terminal", device.Count())
DOING = device.DOING.format(code=CODE)
TAILSCALE = "https://login.tailscale.com/a/5d6e7f"
SIGN_IN = f"alpha: sign in to Tailscale at {TAILSCALE} and approve the VM. This run waits up to five minutes."
BETA_PAGE = "https://login.tailscale.com/a/9a8b7c"
BETA_SIGN_IN = f"beta: sign in to Tailscale at {BETA_PAGE} and approve the VM. This run waits up to five minutes."
QUESTION = "Open alpha in VS Code?"
BETA_SAID = "beta: Claude Code 2.1.308 is installed"
REPORTED = BETA_SAID.removeprefix("beta: ").encode()
STEPS = """        if kind == "hand":
            live.hand(ctx.job, machine, text, data["doing"])
            continue
        if kind == "ask":
            with live.Live.of(ctx.job).aside(text):
                ctx.emit("waiting", machine, text)
                sys.stdout.write(text + " ")
                sys.stdout.flush()
                ctx.emit(*data["inside"][:3], **data["inside"][3])
                await asyncio.sleep(0.3)
                sys.stdout.write("yes\\n")
                sys.stdout.flush()
                ctx.emit("waiting", machine, "")
            continue
        ctx.emit(kind, machine, text, **data)
"""


def _run() -> str:
    """test_aw_live.py's child, of two machines, with a hand to the seam and a question as runs/ask.py asks one."""
    emit, machines = "        ctx.emit(kind, machine, text, **data)\n", '    ["alpha"],\n'
    assert canned.RUN.count(emit) == 1 and canned.RUN.count(machines) == 1
    return canned.RUN.replace(emit, STEPS).replace(machines, '    ["alpha", "beta"],\n')


def _step(machine: str, key: str, **data: object) -> list:
    return ["step", machine, key, {"stage": "sign-in", **data}]


def _events(folder: Path) -> None:
    paused = [
        [0.03, ["stage", None, "template", {}]],
        [0.03, ["stage", None, "template", {"outcome": "done"}]],
        [0.03, ["stage", "beta", "sign-in", {}]],
        [0.03, _step("alpha", "claude")],
        [0.03, _step("alpha", "claude", outcome="done")],
        [0.03, _step("alpha", "github")],
        [0.03, ["hand", "alpha", LINE, {"doing": DOING}]],
        [0.03, ["waiting", "alpha", WAITS, {"page": device.PAGE, "handed": False}]],
        [0.3, ["report", "beta", BETA_SAID, {}]],
        [0.03, ["await", None, "seen", {}]],
        [0.03, ["waiting", "alpha", "", {}]],
        [0.03, _step("alpha", "github", outcome="done")],
        [0.03, _step("alpha", "tailscale")],
        [0.03, ["waiting", "alpha", SIGN_IN, {"page": TAILSCALE}]],
        [0.3, ["waiting", "alpha", "", {}]],
        [0.03, _step("alpha", "tailscale", outcome="done")],
        [0.03, ["ask", "alpha", QUESTION, {"inside": ["waiting", "beta", BETA_SIGN_IN, {"page": BETA_PAGE}]}]],
        [0.3, ["waiting", "beta", "", {}]],
    ]
    (folder / "events.json").write_text(json.dumps(paused))


def _joined(lines: list[str]) -> str:
    return " ".join(" ".join(lines).split())


def test_a_wait_is_said_above_whole_and_github_s_code_stays_on_the_screen_and_in_the_region(
    home, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(canned, "CHILD", [canned.sys.executable, "-I", "-X", "utf8", "-c", _run()])
    _events(tmp_path)
    region = re.compile(rf"^ ⏸ sign in {{6}}{re.escape(DOING)} · alpha · \d:\d\d$")
    seen: dict[str, list[str]] = {}

    def act(output: bytes, screen: VT, master: int, folder: Path) -> None:
        if "lines" in seen or screen.in_frame or REPORTED not in output:
            return
        if output.split(REPORTED, 1)[1].count(canned.SYNC_ON) >= 2:
            seen["lines"] = [line.rstrip() for line in screen.lines]
            (folder / "seen").write_text("")

    ran = canned._at_a_terminal(home, tmp_path, "0", cols=COLS, rows=ROWS, act=act).ran
    ran.assert_drawn_and_gone()
    lines = seen["lines"]
    shown = _joined(lines)
    said = " ".join(f"alpha {LINE.removeprefix('alpha: ')}".split())
    assert said in shown and shown.index(said) < shown.index("Claude Code 2.1.308"), "\n".join(lines)
    assert [line for line in lines if region.match(line)], "\n".join(lines)
    transcript = [line.rstrip() for line in ran.screen.transcript()]
    every = _joined(transcript)
    for text in (WAITS, SIGN_IN):
        assert " ".join(f"alpha {text.removeprefix('alpha: ')}".split()) in every, "\n".join(transcript)
    assert f"         {device.PAGE}" in transcript and f"         {TAILSCALE}" in transcript, "\n".join(transcript)
    answered = transcript.index(f"{QUESTION} yes")
    assert transcript.index(f"        {BETA_PAGE}") > answered and every.count(QUESTION) == 1, "\n".join(transcript)
