"""The tracked release_signers holds the owner's key, and no other (card H14; docs/architecture/engine/3-cli.md §16.3).

A release is checked against the release_signers of the release that runs (lib/claude_vm/cli/install.py), so a change
of signer is a change someone must make on purpose: the file holds exactly one key line, its key the one O4 records
by its fingerprint, as this test computes it and as ssh-keygen reads it, and its namespaces allow git's, under which
git signs and checks a tag (O4's line was recorded under agent-warehouse-release, which git never uses).
"""

from __future__ import annotations

import base64
import hashlib
import re
import subprocess
from pathlib import Path

from harness import REPO

FINGERPRINT = "SHA256:kUMLVZoFbUtaqLvbgXIa1Z3GLT0MrdYz/x+6g/stg0s"
PRINCIPAL = "releases@agent-warehouse"
LINE = re.compile(
    r'(?P<principal>\S+) namespaces="(?P<namespaces>[^"]*)" (?P<type>ssh-ed25519) (?P<key>[A-Za-z0-9+/]+=*)\Z'
)


def _key_lines(text: str) -> list[str]:
    return [each for each in text.splitlines() if each.strip() and not each.lstrip().startswith("#")]


def _fingerprint(key: str) -> str:
    """An SSH key's SHA-256 fingerprint as ssh-keygen -l writes it: of the key's bytes, in base64 with no padding."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")


def test_the_file_holds_exactly_one_key_line_the_owner_s_allowing_git() -> None:
    [line] = _key_lines((REPO / "release_signers").read_text())
    found = LINE.match(line)
    assert found, line
    assert found["principal"] == PRINCIPAL
    assert "git" in found["namespaces"].split(",")
    assert _fingerprint(found["key"]) == FINGERPRINT


def test_ssh_keygen_reads_the_line_s_key_as_the_owner_s(tmp_path: Path) -> None:
    [line] = _key_lines((REPO / "release_signers").read_text())
    found = LINE.match(line)
    assert found, line
    public = tmp_path / "owner.pub"
    public.write_text(f"{found['type']} {found['key']}\n")
    said = subprocess.run(["ssh-keygen", "-l", "-f", str(public)], capture_output=True, text=True, timeout=60)
    assert said.returncode == 0, said.stderr
    assert said.stdout.split()[1] == FINGERPRINT, said.stdout
