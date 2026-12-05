"""X21a: a release as a signed git tag, checked offline by git verify-tag and an allowed-signers file.

    python3 -I cases.py <work folder> <git> <ssh-keygen> [<python 3.13+> <aw tree>]

Every key, repository and signers file is made in <work folder>, which must not exist; git reads no configuration but
the repository's own. Each case: what the design says (passes or refused), what `git verify-tag` did with the settings
the built check gives it, and, where a tree of the product is given, what its own lib/claude_vm/cli/release.py said
(built.py). One line of JSON a case on standard output; the last line is `END` and how many cases were not as the
design says. Standard library, Linux and macOS.
"""

import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys

work, git_path, keygen = pathlib.Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
built = sys.argv[4:6]
here = pathlib.Path(__file__).resolve().parent
work.mkdir(parents=True)
(work / "home").mkdir()
WHO = {"NAME": "x21a", "EMAIL": "x21a@example.invalid"}
ENV = {
    "PATH": os.environ["PATH"],
    "HOME": str(work / "home"),
    "LC_ALL": "C",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
    **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in WHO.items()},
}
wrong = 0
O4, GIT = "agent-warehouse-release", "git"


def run(*argv, cwd=None, env=None, text=None):
    done = subprocess.run(
        [str(a) for a in argv],
        cwd=cwd,
        env={**ENV, **(env or {})},
        input=text,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return done.returncode, done.stdout, done.stderr


def must(*argv, **more):
    status, out, err = run(*argv, **more)
    assert status == 0, (argv, err)
    return out.strip()


def git(*words, cwd=None, **more):
    return must(git_path, *words, cwd=cwd or tree, **more)


def plain(said):
    said = re.sub(r"SHA256:\S+", "SHA256:<key>", said.replace(str(work), "<work>"))
    said = re.sub(r"\.git_vtag_tmp\w+|/\S*vtag_tmp\w+", "<temporary>", said)
    return " | ".join(each.strip() for each in said.splitlines() if each.strip())[:300]


def key(name):
    must(keygen, "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", work / name)
    return work / name


def line(of, options='namespaces="git"', principal="releases@agent-warehouse"):
    public = " ".join(pathlib.Path(f"{of}.pub").read_text().split()[:2])
    return " ".join(each for each in (principal, options, public) if each) + "\n"


def signers(name, *lines):
    path = work / f"signers-{name}"
    path.write_text("# the trial's own\n" + "".join(lines))
    return path


def sign(tag, by, when=None, where=None):
    env = {"GIT_COMMITTER_DATE": when} if when else {}
    git(
        "-c",
        "gpg.format=ssh",
        "-c",
        f"gpg.ssh.program={keygen}",
        "-c",
        f"user.signingkey={by}",
        "tag",
        "-s",
        "-m",
        f"release {tag}",
        tag,
        env=env,
        cwd=where,
    )


def verify(tag, allowed, where=None, more=()):
    settings = ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.program={keygen}"]
    if allowed is not None:
        settings += ["-c", f"gpg.ssh.allowedSignersFile={allowed}"]
    return run(git_path, *settings, *more, "verify-tag", f"refs/tags/{tag}", cwd=where or tree)


def case(name, design, tag, allowed, where=None, more=(), ask_built=True, built_design=None):
    """One case: git verify-tag, and the built check beside it. built_design where the built check is meant to say
    otherwise than git alone."""
    global wrong
    status, _, err = verify(tag, allowed, where, more)
    row = {
        "case": name,
        "design": design,
        "git": "passes" if status == 0 else "refused",
        "exit": status,
        "said": plain(err),
    }
    good = row["git"] == design
    if built and ask_built and allowed is not None:
        status, out, err = run(
            built[0],
            here / "built.py",
            built[1],
            where or tree,
            tag,
            allowed,
            env={"AGENT_WAREHOUSE_HOME": str(work / "aw-home"), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert status == 0, err
        row["built"] = "passes" if out.strip() == "None" else "refused"
        row["built said"] = plain(out)[:300]
        good = good and row["built"] == (built_design or design)
    row["as the design says"] = good
    wrong += not good
    print(json.dumps(row), flush=True)


def note(name, **what):
    print(json.dumps({"note": name, **what}), flush=True)


# Offline: the first try must fail at once, with no route, where this runs with no network.
probe = socket.socket()
probe.settimeout(3)
try:
    probe.connect(("192.0.2.1", 443))
    reach = "connected"
except OSError as error:
    reach = type(error).__name__ + ": " + (error.strerror or str(error))
note("network", connecting_out=reach)
note("versions", git=must(git_path, "--version"), ssh=run("ssh", "-V")[2].strip(), keygen=keygen)

tree = work / "tree"
tree.mkdir()
git("init", "-q", "-b", "main")
(tree / "program").write_text("one\n")
git("add", "program")
git("commit", "-q", "-m", "one")
owner, other = key("owner"), key("other")
right = signers("right", line(owner))
sign("v1.0.0", owner)
sign("v1.0.1", other)
git("tag", "v1.0.2")
git("tag", "-a", "-m", "unsigned", "v1.0.3")

# 1. The signatures.
case("a tag signed by the allowed key", "passes", "v1.0.0", right)
case("a tag signed by another key", "refused", "v1.0.1", right)
case("a lightweight tag", "refused", "v1.0.2", right)
case("an unsigned annotated tag", "refused", "v1.0.3", right)
case("no signers file named", "refused", "v1.0.0", None)
case("a signers file that does not exist", "refused", "v1.0.0", work / "none")

# 2. The namespaces.
for name, design, options in (
    ('namespaces="git"', "passes", 'namespaces="git"'),
    ("a line with no namespaces=", "passes", ""),
    ('namespaces="agent-warehouse-release" (the line O4 recorded)', "refused", f'namespaces="{O4}"'),
    ('namespaces="agent-warehouse-release,git"', "passes", f'namespaces="{O4},git"'),
    ('namespaces="file"', "refused", 'namespaces="file"'),
    ('namespaces="gi"', "refused", 'namespaces="gi"'),
    ('namespaces="Git"', "refused", 'namespaces="Git"'),
):
    case(name, design, "v1.0.0", signers("namespace", line(owner, options)))
case(
    "O4's line, then the same key's line for git",
    "passes",
    "v1.0.0",
    signers("both", line(owner, f'namespaces="{O4}"'), line(owner)),
)
case(
    "a git line of another key beside the owner's O4 line",
    "refused",
    "v1.0.0",
    signers("mixed", line(owner, f'namespaces="{O4}"'), line(other)),
)

# What git asks ssh-keygen, through a program that writes its words and runs the real one.
asked = work / "asked"
recorder = work / "recorder"
recorder.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{asked}"\nexec "{keygen}" "$@"\n')
recorder.chmod(0o755)
verify("v1.0.0", right, more=("-c", f"gpg.ssh.program={recorder}"))
note("what git asks ssh-keygen", words=[plain(each) for each in asked.read_text().splitlines()])

# 3. Dates: the tag's own date is what the line's dates are held to.
sign("v1.1.0", owner, when="2020-06-01T00:00:00Z")
sign("v1.1.1", owner, when="2099-06-01T00:00:00Z")
for name, design, options, tag in (
    ("valid-before passed, a tag of today", "refused", 'namespaces="git",valid-before="20210101"', "v1.0.0"),
    ("valid-before to come, a tag of today", "passes", 'namespaces="git",valid-before="20980101"', "v1.0.0"),
    ("valid-after to come, a tag of today", "refused", 'namespaces="git",valid-after="20980101"', "v1.0.0"),
    (
        "valid-before passed, a tag its signer dated before it",
        "refused",
        'namespaces="git",valid-before="20210101"',
        "v1.1.0",
    ),
    (
        "valid-after to come, a tag its signer dated after it",
        "refused",
        'namespaces="git",valid-after="20980101"',
        "v1.1.1",
    ),
):
    case(name, design, tag, signers("dates", line(owner, options)))

# 4. A key revoked: a file of revoked keys beside the signers.
revoked = work / "revoked"
revoked.write_text(pathlib.Path(f"{owner}.pub").read_text())
case(
    "the key is in gpg.ssh.revocationFile, its signers line still there",
    "refused",
    "v1.1.0",
    right,
    more=("-c", f"gpg.ssh.revocationFile={revoked}"),
    ask_built=False,
)

# 5. A tag's object changed after it was signed, and a signed tag under another's name.
raw = run(git_path, "cat-file", "tag", "v1.0.0", cwd=tree)[1]
git(
    "update-ref",
    "refs/tags/v1.2.0",
    git("hash-object", "-t", "tag", "-w", "--stdin", text=raw.replace("release v", "Release v")),
)
case("a signed tag whose message was changed", "refused", "v1.2.0", right)
(tree / "program").write_text("another\n")
git("commit", "-q", "-am", "two")
moved = raw.replace(git("rev-parse", "v1.0.0^{commit}"), git("rev-parse", "HEAD"))
git("update-ref", "refs/tags/v1.2.1", git("hash-object", "-t", "tag", "-w", "--stdin", text=moved))
case("a signed tag moved to another commit", "refused", "v1.2.1", right)
git("update-ref", "refs/tags/v9.9.9", git("rev-parse", "v1.0.0"))
case("an older signed tag offered under a newer name", "refused", "v9.9.9", right)

# 6. A key only an agent holds, named by its public half, as a key with a passphrase is used.
said = must("ssh-agent", "-s")
agent = {k: v for k, v in re.findall(r"(SSH_\w+)=([^;]+);", said)}
try:
    must("ssh-add", "-q", other, env=agent)
    public = " ".join(pathlib.Path(f"{other}.pub").read_text().split()[:2])
    git(
        "-c",
        "gpg.format=ssh",
        "-c",
        f"gpg.ssh.program={keygen}",
        "-c",
        f"user.signingkey=key::{public}",
        "tag",
        "-s",
        "-m",
        "by the agent",
        "v1.3.0",
        env=agent,
    )
finally:
    os.kill(int(agent["SSH_AGENT_PID"]), signal.SIGTERM)
case("a tag signed through ssh-agent", "passes", "v1.3.0", signers("agent", line(other)))

# 7. The clone an install makes, and what the check that follows it says of a changed tree.
sign("v2.0.0", owner)
clone = work / "clone"
must(git_path, "clone", "-q", "--no-local", "--depth", "1", "--branch", "v2.0.0", "--", tree, clone, cwd=work)
case("a clone at the tag, one commit deep", "passes", "v2.0.0", right, where=clone)


def after(name, changed):
    """What verify-tag says, and the two checks an install makes after it (install.py): HEAD is the tag's commit, and
    git status shows no tracked file changed."""
    global wrong
    status = verify("v2.0.0", right, where=clone)[0]
    head = git("rev-parse", "HEAD", cwd=clone) == git("rev-parse", "refs/tags/v2.0.0^{commit}", cwd=clone)
    files = git("status", "--porcelain", "--untracked-files=no", cwd=clone)
    everything = git("status", "--porcelain", "--ignored", cwd=clone)
    said = not head or bool(files)
    wrong += said != changed or status != 0
    print(
        json.dumps(
            {
                "after the clone": name,
                "verify-tag": "passes" if status == 0 else "refused",
                "HEAD is the tag's commit": head,
                "git status (tracked)": files,
                "git status --ignored": everything,
                "said by the check that follows": said,
                "as the design says": said == changed and status == 0,
            }
        ),
        flush=True,
    )


after("nothing changed", False)
(clone / "program").write_text("changed\n")
after("a tracked file changed", True)
git("add", "program", cwd=clone)
after("the change staged", True)
git("commit", "-q", "-m", "changed", cwd=clone)
after("the change committed", True)
git("checkout", "-q", "--force", "--detach", "refs/tags/v2.0.0", cwd=clone)
after("the tag checked out again", False)
(clone / "added").write_text("new\n")
after("an untracked file added", True)
(clone / "added").unlink()
git("update-index", "--skip-worktree", "program", cwd=clone)
(clone / "program").write_text("hidden\n")
after("a tracked file changed under skip-worktree", True)
print("END", wrong)
