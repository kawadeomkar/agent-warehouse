"""The marker scenario's driver: the helper's marker verbs run on a container through `docker exec`, as the engine runs
them on a machine over SSH (docs/architecture/testing.md §11.3).

converge.yml runs `driver.py write <container>`: marker-write as root, MARKER after the script, one line of JSON, the
verb's `changed`. verify.yml runs `driver.py verify <container>`: root's cases of tests/unit/test_aw_marker.py and
tests/unit/test_aw_marker_swap.py, each read back as the person's side reads it (guest/marker.py's `read_outcome`,
`changed_outcome`, `seen_outcome` and `swapped_outcome`), and race.py's and swap_race.py's runs; one line of JSON, the
cases that failed among it, and exit 0 only where none did.
"""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "lib"))

from claude_vm.guest import bundle, marker, remote

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
MARKER = marker.render("marker-test", datetime.date(2026, 12, 6), FLEET)
NEWER = marker.render("marker-test", datetime.date(2026, 12, 7), FLEET)
FOLDER = "/var/lib/agent-warehouse"
NAME = f"{FOLDER}/adopted"
TARGET = "/etc/agent-warehouse-marker-target"
ACCOUNT = "nobody"
COPIED = "/root/aw-marker"
SECONDS = 4
TRIALS = 300
ELSEWHERE = "/srv/agent-warehouse-elsewhere"


def verb(
    container: str, name: str, stdin: bytes = b"", *, user: str = "root", umask: str = "", expect: str = ""
) -> remote.Outcome:
    """name, a marker verb, run on container as user by the helper's script, stdin after it, under umask where given,
    asked to expect the token expect where given: its outcome as remote.py gives one that ran, or NotRun where the
    bootstrap's line never came."""
    shell = ["sh", "-c", f'umask {umask} && exec "$@"', "sh"] if umask else []
    argv = ["docker", "exec", "-i", "-u", user, container, *shell, *bundle.command()]  # noqa: TID251
    script = bundle.script([name], {"expect": expect} if expect else {}).encode()  # noqa: TID251
    done = subprocess.run(argv, input=script + stdin, capture_output=True, timeout=60, check=False)
    lines = done.stdout.decode().splitlines()
    if lines[:1] != [bundle.STARTED]:
        return remote.NotRun(done.stderr.decode(errors="replace"), sudo=False)
    return remote.Answer(done.returncode, tuple(json.loads(line) for line in lines[1:]), done.stderr.decode())


def sh(container: str, command: str, *, user: str = "root") -> str:
    """command run by sh on container as user: what it printed, stripped. CalledProcessError where it failed."""
    argv = ["docker", "exec", "-u", user, container, "sh", "-c", command]
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=True).stdout.strip()


def compared(container: str, held: Callable[[str, object, bool], None]) -> None:
    """Root's cases of the compare-and-write: marker-look, marker-swap and marker-drop on the real walk from /."""
    owned = ["root:root 755 directory", "root:root 644 regular file"]
    sh(container, f"rm -rf {FOLDER}")
    first = marker.seen_outcome(verb(container, "marker-look"))
    made = marker.swapped_outcome(verb(container, "marker-swap", MARKER, umask="077", expect=marker.ABSENT_TOKEN))
    modes = sh(container, f"stat -c '%U:%G %a %F' {FOLDER} {NAME}").splitlines()
    made_held = first == marker.Seen(marker.ABSENT_TOKEN) and made == marker.Done(True) and modes == owned
    held("swapped over no marker", (first, made, modes), made_held)
    shown = marker.read_outcome(verb(container, "marker-read", user=ACCOUNT))
    seen = marker.seen_outcome(verb(container, "marker-look"))
    shown_token = marker.token(shown) if isinstance(shown, marker.Fields) else ""
    held("root's token the account's read's", (shown, seen), bool(shown_token) and seen == marker.Seen(shown_token))
    stale = marker.swapped_outcome(verb(container, "marker-swap", NEWER, expect=marker.ABSENT_TOKEN))
    held("a stale swap refused", stale, stale == marker.Differs(shown_token))
    newer = marker.swapped_outcome(verb(container, "marker-swap", NEWER, expect=shown_token))
    after = marker.read_outcome(verb(container, "marker-read", user=ACCOUNT))
    newer_token = marker.token(after) if isinstance(after, marker.Fields) else ""
    held("swapped over the read's", (newer, after), newer == marker.Done(True) and newer_token not in ("", shown_token))
    late = marker.swapped_outcome(verb(container, "marker-drop", expect=shown_token))
    dropped = marker.swapped_outcome(verb(container, "marker-drop", expect=newer_token))
    gone = marker.seen_outcome(verb(container, "marker-look"))
    none = marker.swapped_outcome(verb(container, "marker-drop", expect=marker.ABSENT_TOKEN))
    drop_held = late == marker.Differs(newer_token) and dropped == marker.Done(True) and none == marker.Done(False)
    held("dropped only over the read's", (late, dropped, gone, none), drop_held and gone == marker.Seen("absent"))

    sh(container, f"printf 'the target\\n' > {TARGET} && rm -rf {NAME} && ln -s {TARGET} {NAME}")
    link = marker.seen_outcome(verb(container, "marker-look"))
    kept = marker.swapped_outcome(verb(container, "marker-drop", expect="unreadable:link"))
    over = marker.swapped_outcome(verb(container, "marker-swap", MARKER, expect="unreadable:link"))
    stands = (sh(container, f"stat -c %F {NAME}"), sh(container, f"cat {TARGET}"))
    link_held = link == marker.Seen("unreadable:link") and kept == marker.Refused(4, "link")
    link_held = link_held and over == marker.Done(True) and stands == ("regular file", "the target")
    held("a link at the name kept by a drop, replaced by a swap", (link, kept, over, stands), link_held)

    lib = sh(container, "stat -c %a /var/lib")
    for name, made_by, undone_by, reason in (
        ("/var/lib others may write", "chmod 0775 /var/lib", f"chmod {lib} /var/lib", "unsafe-path"),
        ("/var/lib only others may write", "chmod 0757 /var/lib", f"chmod {lib} /var/lib", "unsafe-path"),
        (
            "/var/lib a link",
            "mv /var/lib /var/lib.kept && ln -s /var/lib.kept /var/lib",
            "rm /var/lib && mv /var/lib.kept /var/lib",
            "linked-folder",
        ),
        ("the folder another account's", f"mkdir {FOLDER} && chown {ACCOUNT} {FOLDER}", "true", "unsafe-path"),
        ("/var another account's", f"chown {ACCOUNT} /var", "chown root /var", "unsafe-path"),
        ("/var/lib another account's", f"chown {ACCOUNT} /var/lib", "chown root /var/lib", "unsafe-path"),
        (
            "the folder a link",
            f"mkdir {ELSEWHERE} && ln -s {ELSEWHERE} {FOLDER}",
            f"rm -rf {ELSEWHERE}",
            "linked-folder",
        ),
        ("the folder a file", f"touch {FOLDER}", "true", "not-a-directory"),
    ):
        sh(container, f"rm -rf {FOLDER} && {made_by}")
        looked = marker.seen_outcome(verb(container, "marker-look"))
        swapped = marker.swapped_outcome(verb(container, "marker-swap", MARKER, expect=marker.ABSENT_TOKEN))
        dropped = marker.swapped_outcome(verb(container, "marker-drop", expect=marker.ABSENT_TOKEN))
        written = sh(container, f"find {FOLDER}/ {ELSEWHERE}/ -name adopted 2>/dev/null || true")
        sh(container, f"{undone_by} && rm -rf {FOLDER}")
        refused = swapped == dropped == marker.Refused(4, reason) and not written
        held(name, (looked, swapped, dropped, written), refused and looked == marker.Seen(f"unreadable:{reason}"))


def cases(container: str) -> dict[str, object]:
    """Each of root's cases by name, to what it found, and the names of those that did not hold."""
    found: dict[str, object] = {}
    failed: list[str] = []

    def held(name: str, seen: object, ok: bool) -> None:
        found[name] = repr(seen)
        if not ok:
            failed.append(name)

    sh(container, f"rm -rf {FOLDER}")
    wrote = marker.changed_outcome(verb(container, "marker-write", MARKER, umask="077"))
    modes = sh(container, f"stat -c '%U:%G %a %F' {FOLDER} {NAME}").splitlines()
    owned = ["root:root 755 directory", "root:root 644 regular file"]
    held("made", (wrote, modes), wrote == marker.Done(True) and modes == owned)
    back = marker.read_outcome(verb(container, "marker-read", user=ACCOUNT))
    held("read back as the account", back, back == marker.Fields(FLEET, marker.NONE))
    inode = sh(container, f"stat -c %i {NAME}")
    again = marker.changed_outcome(verb(container, "marker-write", MARKER))
    held("the same again", again, again == marker.Done(False) and sh(container, f"stat -c %i {NAME}") == inode)

    sh(container, f"printf 'the target\\n' > {TARGET} && touch -d '2026-01-01 00:00' {TARGET}")
    before = sh(container, f"stat -c '%Y %s' {TARGET} && sha256sum {TARGET}")
    sh(container, f"rm -f {NAME} && ln -s {TARGET} {NAME}")
    link = marker.read_outcome(verb(container, "marker-read", user=ACCOUNT))
    removed = marker.changed_outcome(verb(container, "marker-remove"))
    over = marker.changed_outcome(verb(container, "marker-write", MARKER))
    after = sh(container, f"stat -c '%Y %s' {TARGET} && sha256sum {TARGET}")
    kind = sh(container, f"stat -c %F {NAME}")
    held("a link read", link, link == marker.Unreadable("link"))
    held("a link's remove refused", removed, removed == marker.Refused(4, "link"))
    replaced = over == marker.Done(True) and kind == "regular file" and after == before
    held("a link replaced", (over, kind, after), replaced)

    sh(container, f"rm -f {NAME} && mkfifo -m 0644 {NAME}")
    fifo = marker.changed_outcome(verb(container, "marker-write", MARKER))
    held("a FIFO replaced", fifo, fifo == marker.Done(True) and sh(container, f"stat -c %F {NAME}") == "regular file")

    sh(container, f"rm -f {NAME} && mkdir {NAME} && touch {NAME}/kept")
    directory = marker.changed_outcome(verb(container, "marker-write", MARKER))
    gone = marker.changed_outcome(verb(container, "marker-remove"))
    kept = sh(container, f"ls {NAME}")
    refused = directory == gone == marker.Refused(4, "directory") and kept == "kept"
    held("a directory refused", (directory, gone, kept), refused)

    for name, made, reason in (
        ("a character device", "mknod -m 0644 {} c 1 3", "char-device"),
        ("a block device", "mknod -m 0644 {} b 7 200", "block-device"),
        ("root's 0600 marker", "printf 'x\\n' > {0} && chmod 0600 {0}", "permission"),
    ):
        sh(container, f"rm -rf {NAME} && " + made.format(NAME))
        seen = marker.read_outcome(verb(container, "marker-read", user=ACCOUNT))
        held(name, seen, seen == marker.Unreadable(reason))

    compared(container, held)

    sh(container, f"rm -rf {NAME} {TARGET} {COPIED} && mkdir {COPIED}")
    helper = REPO / "lib" / "claude_vm" / "guest" / "helper"
    carried = [helper / f"{name}.py" for name in ("marker_read", "walk", "marker")]
    for file in (*carried, HERE / "race.py", HERE / "swap_race.py"):
        copy = ["docker", "cp", str(file), f"{container}:{COPIED}/"]
        subprocess.run(copy, capture_output=True, timeout=60, check=True)
    raced = json.loads(sh(container, f"/usr/bin/python3 -I {COPIED}/race.py {ACCOUNT} {SECONDS}"))
    writes = [writer.get("writes", 0) > 0 and writer.get("failed") == 0 for writer in raced["writers"]]
    whole = raced.get("reads", 0) > 0 and set(raced.get("seen", ["none"])) <= {"A", "C"} | {"changed"}
    ended = raced.get("half") == 0 and raced["left"] == ["adopted"] and raced["last"] in ("A", "C")
    held("readers racing two writers", raced, all(writes) and whole and ended)
    swapped = json.loads(sh(container, f"/usr/bin/python3 -I {COPIED}/swap_race.py {TRIALS}"))
    for part in ("b2", "b5"):
        held(f"two roots swapping with one token ({part})", swapped[part], swapped[part]["held"] == TRIALS)
    held("a writer killed before its rename, swept", swapped["c1"], swapped["c1"]["held"])
    sh(container, f"rm -rf {COPIED} {FOLDER}")
    return {"found": found, "failed": failed}


def main(mode: str, container: str) -> int:
    if mode == "write":
        outcome = marker.changed_outcome(verb(container, "marker-write", MARKER))
        print(json.dumps({"outcome": repr(outcome), "changed": isinstance(outcome, marker.Done) and outcome.changed}))
        return 0 if isinstance(outcome, marker.Done) else 1
    result = cases(container)
    print(json.dumps(result))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("write", "verify"):
        raise SystemExit("usage: driver.py write|verify <the container's name>")
    sys.exit(main(sys.argv[1], sys.argv[2]))
