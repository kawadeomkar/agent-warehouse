"""The command line's patterns have one home, and one function holds a value to one (lib/claude_vm/schema/patterns.py;
docs/architecture/engine/2-schema.md §16.2).

Each pattern takes each value today's tests give it and its own examples, written here by hand, and refuses any value
its text holds whole with a newline after it: `full` holds a value whole, never up to a newline. A near miss of a value
it takes, of each kind the pattern refuses (a control character, a look-alike letter, a leading -, a letter's case, one
character too many, a shell's or a path's character), is refused, and so is each near miss and each value today's tests
refuse, written here by hand.
Each has its form in words and its examples; no words hold a pattern's own characters; and `form` says the words and
the first example, or the words alone where the pattern shows none, never the pattern itself (the owner's ruling of
2026-11-22, review/code/OWNER-9.md 2, in the plan's folder), and an option's own words and example in their place where
it gives them. Which patterns show no example is a set written here. The words are never wider than the text: each
value a reviewer read the words as taking and the text refuses (review/code/H29.md 1) is refused, and its words say
why, in a clause written here. A size's unit is taken capital or small (the owner's answer, review/code/OWNER-11.md 1).
The module imports the standard library and Hypothesis alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm.schema import patterns
from claude_vm.schema.patterns import PATTERNS, form, full

# The example patterns.py gives a fleet's ID.
FLEET_ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
AGE_RECIPIENT = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p"
SESSION_ID = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
FINGERPRINT = ":".join(["AB"] * 32)
# An SSH key's SHA256 fingerprint as ssh-keygen -l prints it: SHA256: and 43 characters of base64, with no padding.
SSH_FINGERPRINT = "SHA256:" + "uNiVztksCsDhcc0u9e8BujQXVUpKZIDTMczCvj3tD2s"
# test_justfile.py's test_a_given_value_outside_its_characters_is_refused_before_anything_runs, for each of init's
# options with a pattern of characters: --address, --host, --token-user, --token-id, --token-secret-file,
# --github-user, --storage and --bridge.
OUTSIDE_INIT_S = ["a'b", 'a"b', "a b", "$(x)", "a`b", "a;b", "a\nb", "ålpha"]


@pytest.mark.parametrize("name", sorted(PATTERNS))
def test_a_pattern_is_its_inner_text_with_no_anchor(name: str) -> None:
    text = PATTERNS[name].text
    assert not text.startswith(("^", r"\A")) and not text.endswith(("$", r"\Z")), text
    re.compile(text)


def _rows(values: Mapping[str, Sequence[str]]) -> list[dict[str, str]]:
    """values, several by each pattern's name, as dicts of one value of each pattern: the n-th of each, or its last
    where it has fewer, so that every value is in one of them."""
    most = max(len(each) for each in values.values())
    return [{name: each[min(n, len(each) - 1)] for name, each in values.items()} for n in range(most)]


def _examples(rows: list[dict[str, str]]) -> Callable[[Callable[..., None]], Callable[..., None]]:
    """Each of rows as an explicit example of a property given one value of each pattern, as values."""

    def examples(test: Callable[..., None]) -> Callable[..., None]:
        for row in reversed(rows):
            test = example(values=row)(test)
        return test

    return examples


# What each pattern takes, each value from today's test that gives it to the same pattern (test_justfile.py,
# test_vm_size.py, test_vm_repos.py or tools/check's own check behind the pattern) or this file's own: written here by
# hand, never drawn from the pattern's text, so that a pattern narrowed to refuse one fails. A value taken here that a
# run then refuses is refused by a rule, not by the pattern (the stage words as names, the roles' rule, the repos cap of
# 2000, project's . and ..). An option's pattern takes the empty value, since an empty value is no value given; X24 F5's
# secret file takes a space and a quote, as path does.
TAKEN: dict[str, list[str]] = {
    "vm_name": [
        "alpha",
        "beta",
        "gamma",
        "alpha,beta",
        "a.b-c-d",
        "lab_1",
        "my_vm",
        "be_ta",
        "configure",
        "check",
        "provision",
        "ssh-config",
        "alpha,configure",
        "alpha,check",
        "alpha,ssh-config",
        "b-2.c-d,e",
    ],
    "vm_names": ["", "alpha", "gamma", "beta,my_vm", "alpha,beta"],
    "host_name": ["", "nuc", "pve-2", "a" * 31],
    "current_host": ["nuc", "pve-2", "0", "a" * 31],
    "cores": ["8", "2", "4", "999", ""],
    "memory": ["16G", "3072", "512M", "8G", "", "16g", "2048m", "512m"],
    "disk": ["64G", "1T", "", "128g", "1t"],
    "repos": [
        "one",
        "one,two.2,three-3",
        "_x,A9",
        "a",
        "",
        "one,two.2,_three-3",
        "a" * 100,
        ",".join(["a" * 100] * 20),
    ],
    "roles": [
        "claude_code",
        "claude_code,tailscale",
        "github_projects",
        "common",
        "claude",
        "common,always",
        "common,,tailscale",
        ",",
    ],
    "stage": ["template", "provision", "configure", "ssh-config", ""],
    "sign_in": ["claude", "github", "tailscale", ""],
    "sections": ["vms", "vms,storage", ""],
    "project": ["music-bot", "ParkApp", "djangoApp", "app_kv", "site.github.io", "x", "a" * 100, "repo", ".", ".."],
    "session": [SESSION_ID, ""],
    "setting_name": ["tailscale", "vm_cores", "vm_default_name", "tailscale_auth_key"],
    "job_id": ["0123456789abcdef", "9f3c2a1b7d4e6f80"],
    "approval_id": ["0123456789abcdef0123456789abcdef"],
    "device_name": ["computer3f9a0c1e", "editor", "a", "a" * 40],
    "editor": ["vscode", "zed", ""],
    "control_word": ["unlock", "sync", "reviewed", "app", "take", "rekey", ""],
    "device_kind": ["passkey", "phone", "computer", "agent", "editor", ""],
    "agent_approve": ["every_change", "destructive_only", ""],
    "verb": ["help", "init", "install", "vault", "deploy", "code", "login", "status", "settings", "destroy", "host"]
    + ["logs", "mcp", "lint", "test", "docs", "vagrant", "clean"],
    "text": ["$(touch ran) `touch ran` 'single' \"double\" ; | & spaces", "x", "8", "4", ""],
    "path": ["", "/", "/home/someone/.vault_pass", "~/projects/app"],
    "attended": ["", "0", "1"],
    "address": ["pve.lan", "pve.example", "nuc", ""],
    "ip_prefix": ["192.0.2.20/24", "2001:db8::20/64", "192.0.2.20", ""],
    "proxmox_id": ["local-zfs", "vmbr1", "claude", ""],
    "token_user": ["deploy@pam", ""],
    "github_user": ["octo-cat", ""],
    "secret_file": ["~/.config/pve-token", "pve-token", "", "~/my secrets/token", "a'b", "-lead"],
    "age_recipient": [AGE_RECIPIENT, ""],
    "on_off": ["on", "off", ""],
    "fingerprint": [FINGERPRINT, ":".join(["0f"] * 32), ""],
    "assignment": [
        "vm_cores=4",
        "editor=zed",
        "github_projects=a,b",
        "vm_default_name=",
        "tailscale_hostname=$(x) `y`",
    ],
    "switch_off": ["deploy_code=false", "claude_plugins_sync=false", "repo_sync_ignored=false"],
    "secret_name": ["token", "vm_password", "anthropic_api_key", "tailscale_oauth_client_secret"],
    "ssh_fingerprint": [SSH_FINGERPRINT, ""],
    "release": ["3.0.0", "v3.0.0", "v3.0.0-rc.1", "2.7.0", "v10.20.30", ""],
    "dependency_group": ["mcp", ""],
    "release_tree": [".", "", "/srv/aw", "~/agent-warehouse", "~", "/a folder/v3.0.0"],
    "fleet_id": [FLEET_ID, "00000000-0000-0000-0000-000000000000", "ffffffff-ffff-1fff-bfff-ffffffffffff", SESSION_ID],
    "date": ["2026-12-06", "0000-00-00", "9999-99-99"],
    "account": ["pi", "_x", "Pi.X-1", "a" * 64],
    "machine_address": [
        "build.example.net",
        "NAS",
        "my_box.example.",
        "b" * 63,
        ".".join(["c" * 63] * 4)[:253],
        ".".join(["c" * 63] * 4)[:253] + ".",
    ],
}


def test_a_pattern_takes_a_value_today_s_takes_and_its_own_examples() -> None:
    assert set(TAKEN) == set(PATTERNS)
    taken = [(name, value) for name, values in TAKEN.items() for value in (*values, *PATTERNS[name].examples)]
    assert [(name, value) for name, value in taken if not full(name, value)] == []
    assert [(name, value) for name, value in taken if full(name, value + "\n")] == []


@given(values=st.fixed_dictionaries({name: st.from_regex(PATTERNS[name].text, fullmatch=True) for name in PATTERNS}))
def test_a_value_a_pattern_holds_whole_is_never_taken_with_a_newline_after_it(values: dict[str, str]) -> None:
    # Any value the text holds whole, refused with a newline after it, which $ would let through.
    assert {name: value for name, value in values.items() if full(name, value + "\n")} == {}


# What each pattern refuses, each value from today's test that gives it to the same pattern (test_justfile.py,
# test_vm_size.py, test_vm_repos.py or tools/check's own check behind the pattern) or this file's own: written here by
# hand, never drawn from the pattern's text, so that a pattern widened to take one fails. An option's pattern takes the
# empty value, since an empty value is no value given; a pattern of a positional value refuses it.
REFUSED: dict[str, list[str]] = {
    "vm_name": [
        "a b",
        "a'b",
        'a"b',
        "a;b",
        "$(x)",
        "{{x}}",
        "a`b",
        "a\tb",
        "alpha\nbeta",
        "ålpha",
        "a%",
        "a:b",
        "-x",
        ".hidden",
        "$(touch ran)",
        "`touch ran`",
        "TAGS=claude_code",
        "a\\b",
        "",
        ",a",
    ],
    "vm_names": ["a b", "-x", ",a", "$(x)"],
    "host_name": ["a" * 32, "Nuc", "-nuc", "nuc.lan", "nuc_2", "$(x)"],
    "current_host": ["", "a" * 32, "-nuc", "Nuc", "nuc.lan"],
    "cores": ["0", "-4", "1000", '8, "x": 1', "08"],
    "memory": ["8T", "12345678", "16GB", "16gb", "1.5g", "16k", "0g", "16 g", "08G", "0", "16GiB", "16Mg"],
    "disk": ["64", "064G", "1234567G", "16GB", "16gb", "1.5g", "16k", "0g", "16 g", "128", "1tb", "16m"],
    "repos": ["owner/name", ".claude", "-x", "a,,b", ",a", "a,", "a b", "a" * 101, 'a", "b', "a\nb"],
    "roles": ["claude_code;rm -rf x", "$(touch x)", "--skip-tags=common", "Common"],
    "stage": ["bogus", "check"],
    "sign_in": ["configure"],
    "sections": ["x", "vms,,storage", "vms storage", "VMS", "access;id", ",vms"],
    "project": [
        "../etc",
        "org/repo",
        "/etc",
        "a b",
        'a"b',
        "a,b",
        "repo\nother",
        "répo",
        "a" * 101,
        "$(touch ran)",
        "`touch ran`",
    ],
    "session": [
        SESSION_ID.upper(),
        SESSION_ID + "0",
        SESSION_ID[:-1],
        SESSION_ID.replace("-", ""),
        "../" + SESSION_ID,
        SESSION_ID + "' -e 'x=1",
        SESSION_ID + '"}',
        "$(x)",
        SESSION_ID + "\nother",
        "-" * 36,
        "$(touch ran)",
        "`touch ran`",
    ],
    "setting_name": ["", "Vm_cores", "1x", "vm-cores", "-x"],
    "job_id": ["0123456789ABCDEF", "0123456789abcde", "0123456789abcdef0", "../0123456789abc", ""],
    "approval_id": ["0123456789ABCDEF0123456789ABCDEF", "0123456789abcdef", "0123456789abcdef0123456789abcdef0", ""],
    "device_name": ["Computer3f9a0c1e", "computer-3f9a0c1e", "a" * 41, "../a", "a b", ""],
    "editor": ["emacs", "VSCode", "vscode,zed", '"}', "$(x)", "-e"],
    "control_word": [
        "Unlock",
        "lock",
        "unlock,unlock",
        "unlock ",
        "-u",
        "Sync",
        "rsync",
        "sync ",
        "review",
        "Reviewed",
        "App",
        "apps",
    ],
    "device_kind": ["tablet", "Agent", "agent,editor", "laptop", "-a"],
    "agent_approve": ["Every_change", "every-change", "every_change,destructive_only", "always", "-e"],
    "verb": ["", "Deploy", "ssh-config", "d1", "-x"],
    "text": ["8\n9", "a\tb", "a\rb", "\x7f", "\x00"],
    "path": ["relative/path", ".vault_pass", "/a\nb", "~/a\tb"],
    "attended": ["2", "yes", "01"],
    "address": OUTSIDE_INIT_S,
    "ip_prefix": ["pve.lan/24", "192.0.2.20/", "192.0.2.20 /24"],
    "proxmox_id": OUTSIDE_INIT_S,
    "token_user": OUTSIDE_INIT_S,
    "github_user": OUTSIDE_INIT_S,
    "secret_file": ["a\nb", "a\tb", "a\rb", "\x7f", "\x00"],
    "age_recipient": [
        AGE_RECIPIENT.upper(),
        "age1" + "b" * 58,
        AGE_RECIPIENT + "x",
        "AGE-SECRET-KEY-1" + "Q" * 58,
        AGE_RECIPIENT + " ",
    ],
    "on_off": ["yes"],
    "fingerprint": [
        ":".join(["AB"] * 31),
        "AB" * 32,
        FINGERPRINT + ":AB",
        "sha256 Fingerprint=" + FINGERPRINT,
        ":".join(["AG"] * 32),
    ],
    "assignment": ["", "=4", "vm_cores", "Vm_cores=4", "vm-cores=4", "1x=4", "vm_cores=4\n5", "vm_cores=a\tb", "-e=1"],
    "switch_off": ["", "deploy_code=true", "deploy_code=False", "vm_cores=false", "claude_sync=false", "deploy_code="],
    "secret_name": ["", "Token", "1x", "vault-token", "-x", "a b", "token.x"],
    "ssh_fingerprint": [
        SSH_FINGERPRINT[:-1],
        SSH_FINGERPRINT + "A",
        SSH_FINGERPRINT + "=",
        SSH_FINGERPRINT.replace("SHA256", "sha256"),
        "MD5:" + SSH_FINGERPRINT[7:],
        SSH_FINGERPRINT[7:],
        SSH_FINGERPRINT[:-1] + "-",
    ],
    "release": [
        "3.0",
        "v3",
        "latest",
        "3.0.0-",
        "v3.0.0-RC.1",
        "V3.0.0",
        "../3.0.0",
        "3.0.0;x",
        "-3.0.0",
        "3.0.0.1",
        "1234567890.0.0",
        "v3.0.1234567890",
    ],
    "dependency_group": ["dev", "docs", "MCP", "mcp,dev", "-x"],
    "release_tree": ["..", "./", "./aw", "relative", "a/b", "-x", "/a\nb", "~/a\x7fb", ". "],
    "fleet_id": [
        "",
        FLEET_ID.upper(),
        FLEET_ID[:8].upper() + FLEET_ID[8:],
        FLEET_ID[:-12] + FLEET_ID[-12:].upper(),
        FLEET_ID.replace("-", ""),
        "{" + FLEET_ID + "}",
        "urn:uuid:" + FLEET_ID,
        FLEET_ID[:-1],
        FLEET_ID + "0",
        FLEET_ID.replace("6f1c", "6g1c"),
        " " + FLEET_ID,
        FLEET_ID + " ",
        "6f1c2a3b4-d5e-4f60-8a7b-9c0d1e2f3a4b",
        "none",
    ],
    "date": [
        "",
        "2026-12-6",
        "26-12-06",
        "2026/12/06",
        "2026-12-06\n",
        " 2026-12-06",
        "2026-12-06T00:00",
        "\uff12\uff10\uff12\uff16-12-06",
    ],
    "account": ["", "-pi", ".pi", "pi x", "pi{{ x }}", "pi\x85x", "a" * 65, "pi\n", "pi/x", "pi@x"],
    "machine_address": [
        "",
        "-oProxyCommand=x",
        ".lan",
        "a..b",
        "box:22",
        "me@box",
        "box lan",
        "box*",
        "box\n",
        "b" * 64,
        ".".join(["c" * 63] * 4)[:254],
        "[::1]",
    ],
}


def test_a_pattern_refuses_a_value_today_s_refuses() -> None:
    assert set(REFUSED) == set(PATTERNS)
    assert [(name, value) for name, values in REFUSED.items() for value in values if full(name, value)] == []


def test_full_holds_the_value_whole_as_experiment_31_asks() -> None:
    # Its clause on patterns, here a unit test: web against a pattern of letters, with nothing, a newline or a
    # carriage return after it.
    assert full("verb", "web") and not full("verb", "web\n") and not full("verb", "web\r")
    assert not full("verb", "\nweb") and not full("verb", "web\nweb")


def test_full_with_a_name_it_does_not_have_raises() -> None:
    with pytest.raises(KeyError, match="no pattern of the command line is named 'vm_nmae'"):
        full("vm_nmae", "alpha")


def test_full_compiles_a_pattern_once_on_its_first_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patterns, "_COMPILED", {})
    assert full("cores", "8") and list(patterns._COMPILED) == ["cores"]
    first = patterns._COMPILED["cores"]
    assert not full("cores", "0") and patterns._COMPILED["cores"] is first and list(patterns._COMPILED) == ["cores"]


# ---------------------------------------------------------------- what a value may be, in words ----

# The examples patterns.py gives the two fingerprints, which no form shows: written here as there.
EXAMPLE_FINGERPRINT = ":".join(["AB", "CD", "EF", "01", "23", "45", "67", "89"] * 4)
EXAMPLE_SSH_FINGERPRINT = "SHA256:" + "Ab0+" * 10 + "xyz"
# A near miss of each example of each pattern, by the example: one character or one part away, and refused. Written
# here by hand, so that an example the pattern does not hold, or a pattern loosened past its words, fails.
NEAR_MISSES: dict[str, dict[str, str]] = {
    "vm_name": {"alpha": "-alpha", "dev-2.lab": "dev 2.lab"},
    "vm_names": {"alpha,beta": "alpha;beta", "alpha": "_alpha"},
    "host_name": {"lab2": "Lab2"},
    "current_host": {"lab2": "lab_2"},
    "cores": {"8": "08"},
    "memory": {"16G": "16GB", "2048": "2048.5"},
    "disk": {"128G": "128", "1T": "1TB"},
    "repos": {"my-app,my-lib": "my-app,-my-lib"},
    "roles": {"claude_code,dev_tools": "claude_code,dev-tools"},
    "stage": {"configure": "config", "ssh-config": "ssh_config"},
    "sign_in": {"github": "gh"},
    "sections": {"vms,work": "vms, work", "sign-ins": "signins"},
    "project": {"my-app": "my/app"},
    "session": {"0a608ad8-1b2c-4d3e-8f90-123456789abc": "0A608AD8-1B2C-4D3E-8F90-123456789ABC"},
    "setting_name": {"vm_cores": "vm-cores"},
    "job_id": {"3f9a0c1e7b2d4a58": "3f9a0c1e7b2d4a5"},
    "approval_id": {"3f9a0c1e7b2d4a583f9a0c1e7b2d4a58": "3f9a0c1e7b2d4a583f9a0c1e7b2d4a5"},
    "device_name": {"computer3f9a0c1e": "computer-3f9a0c1e"},
    "editor": {"zed": "Zed"},
    "verb": {"deploy": "Deploy"},
    "text": {"two words": "two\nlines"},
    "path": {"~/projects/app": "projects/app", "/srv/aw": "srv/aw"},
    "attended": {"1": "yes"},
    "address": {"pve.example": "https://pve.example", "192.0.2.10": "192.0.2.10/24"},
    "ip_prefix": {"192.0.2.20/24": "192.0.2.20/2400"},
    "proxmox_id": {"local-lvm": "local lvm"},
    "token_user": {"ansible@pve": "ansible@pve!ansible"},
    "github_user": {"octocat": "octo_cat"},
    "secret_file": {"~/secrets/token": "~/secrets\ttoken"},
    "age_recipient": {AGE_RECIPIENT: AGE_RECIPIENT[:-1]},
    "on_off": {"on": "yes"},
    "fingerprint": {EXAMPLE_FINGERPRINT: EXAMPLE_FINGERPRINT[:-3]},
    "assignment": {"vm_cores=8": "vm-cores=8"},
    "switch_off": {"deploy_code=false": "deploy-code=false"},
    "secret_name": {"github_token": "github-token"},
    "ssh_fingerprint": {EXAMPLE_SSH_FINGERPRINT: EXAMPLE_SSH_FINGERPRINT[:-1]},
    "release": {"v3.0.0": "v3.0", "3.0.0-rc.1": "3.0.0-RC.1"},
    "control_word": {
        "unlock": "Unlock",
        "sync": "Sync",
        "reviewed": "Reviewed",
        "app": "App",
        "take": "Take",
        "rekey": "Rekey",
    },
    "device_kind": {"agent": "Agent"},
    "agent_approve": {"every_change": "every-change"},
    "dependency_group": {"mcp": "dev"},
    "release_tree": {".": "..", "~/agent-warehouse": "agent-warehouse"},
    "fleet_id": {FLEET_ID: FLEET_ID.replace("-", "_")},
    "date": {"2026-12-06": "2026-12-6"},
    "account": {"pi": "-pi"},
    "machine_address": {"build.example.net": "build.example..net"},
}
# The kinds of near miss of a value a pattern takes, each written here by hand as the patterns that refuse it: a control
# character anywhere, which every pattern refuses; a look-alike of a letter anywhere, refused by a pattern of ASCII
# alone; a - before it, refused by one whose value never starts with -; one letter's case flipped, refused by one of
# lower case alone (an assignment's name, never its value); one character more than its longest; and a shell's or a
# path's character put anywhere, the empty value too, refused by every pattern but those it holds of them, by name.
CONTROLS = "\x00\x01\t\n\r\x0b\x0c\x1b\x1f\x7f"
METACHARACTERS = ";$'\"` /\\:@*="
TAKES_METACHARACTERS = {
    "text": METACHARACTERS,
    "path": METACHARACTERS,
    "secret_file": METACHARACTERS,
    "release_tree": METACHARACTERS,
    "assignment": METACHARACTERS,
    "address": ":",
    "ip_prefix": ":/",
    "token_user": "@",
}
LOOK_ALIKES = "åаοı０ｅ\u00a0К"
NOT_ASCII = {"text", "path", "secret_file", "release_tree", "assignment"}
TAKES_A_DASH = {"text", "secret_file", "project", "address", "proxmox_id", "token_user", "github_user"}
LOWER_CASE = {
    "host_name",
    "current_host",
    "roles",
    "stage",
    "sign_in",
    "sections",
    "session",
    "setting_name",
    "job_id",
    "approval_id",
    "device_name",
    "editor",
    "verb",
    "on_off",
    "assignment",
    "switch_off",
    "secret_name",
    "release",
    "control_word",
    "device_kind",
    "agent_approve",
    "dependency_group",
    "age_recipient",
    "fleet_id",
}
LONGEST = {
    "host_name": 31,
    "current_host": 31,
    "cores": 3,
    "device_name": 40,
    "project": 100,
    "account": 64,
    "job_id": 16,
    "approval_id": 32,
    "session": 36,
    "fleet_id": 36,
    "age_recipient": 62,
    "fingerprint": 95,
    "ssh_fingerprint": 50,
    "date": 10,
}


def _near(name: str, value: str, kind: str, at: int, control: str, metacharacter: str) -> str:
    """value, which pattern name takes, made a near miss of kind; where kind cannot change this value (a case with no
    letter, a longest of nothing), a control character put in at a place of at's."""
    if kind == "dash":
        return "-" + value
    if kind == "case":
        letters = [n for n, ch in enumerate(value.partition("=")[0] if name == "assignment" else value) if ch.isalpha()]
        if letters:
            n = letters[at % len(letters)]
            return value[:n] + value[n].swapcase() + value[n + 1 :]
    if kind == "longer" and value:
        return value + value[-1] * (LONGEST[name] + 1 - len(value))
    n = at % (len(value) + 1)
    put = {"look-alike": LOOK_ALIKES[at % len(LOOK_ALIKES)], "metacharacter": metacharacter}.get(kind, control)
    return value[:n] + put + value[n:]


def _near_misses(name: str) -> st.SearchStrategy[str]:
    """Near misses of the values pattern name takes, of each kind it refuses."""
    kinds = ["control"]
    kinds += [] if name in NOT_ASCII else ["look-alike"]
    kinds += [] if name in TAKES_A_DASH else ["dash"]
    kinds += ["case"] if name in LOWER_CASE else []
    kinds += ["longer"] if name in LONGEST else []
    refused = [ch for ch in METACHARACTERS if ch not in TAKES_METACHARACTERS.get(name, "")]
    kinds += ["metacharacter"] if refused else []
    return st.builds(
        _near,
        st.just(name),
        st.from_regex(PATTERNS[name].text, fullmatch=True),
        st.sampled_from(kinds),
        st.integers(0, 1000),
        st.sampled_from(CONTROLS),
        st.sampled_from(refused or METACHARACTERS),
    )


# What a pattern is written with, which no words may hold: a person reads the words, never a regular expression.
PATTERN_CHARACTERS = "[]{}\\|?*^$"
# What help and a refusal say for the owner's five rows of "Before and after" (OWNER-9.md 2), as worded here: cores',
# memory's, the certificate's and --set's as H30 reworded them, so that the words say no more than the text takes,
# memory's unit capital or small (OWNER-11.md 1).
BEFORE_AND_AFTER = {
    "cores": "[a whole number from 1 to 999 with no leading 0, e.g. 8]",
    "memory": "[a whole number of MiB, or a whole number with M or G after it, capital or small, the number from 1 to "
    "9999999 with no leading 0, e.g. 16G]",
    "fingerprint": "[a SHA-256 fingerprint, the part after Fingerprint= as openssl prints it: 32 pairs of hex digits "
    "joined by colons]",
    "stage": "[one of template, provision, configure, ssh-config]",
    "assignment": "[a setting's name, then = and its value for this run, with no control character, e.g. vm_cores=8]",
}
# The patterns whose form shows no example, written here by hand, so that the hand-set shown of patterns.py is held:
# the words list the values, an example would be too long to print, or it says nothing (review/code/H29.md 5).
SHOWS_NONE = {
    "stage",
    "sign_in",
    "sections",
    "session",
    "fleet_id",
    "editor",
    "text",
    "attended",
    "on_off",
    "fingerprint",
    "ssh_fingerprint",
    "dependency_group",
    "control_word",
    "device_kind",
    "agent_approve",
    "switch_off",
}
# The values a reviewer read the words as taking and the text refuses (review/code/H29.md 1, and its probe), with
# others of the same kind, each by its pattern, and the clause of the words that says why it is refused: the words
# never say more than the text takes. A value a later change to the words lets through, or a clause it drops, fails.
NOT_IN_THE_WORDS: dict[str, dict[str, str]] = {
    "cores": {"08": "from 1 to 999 with no leading 0", "0": "from 1 to 999 with", "1000": "from 1 to 999 with"},
    "memory": {
        "0": "from 1 to 9999999 with",
        "08G": "from 1 to 9999999 with no leading 0",
        "10000000": "from 1 to 9999999 with",
        "99999999": "from 1 to 9999999 with",
        "1.5G": "a whole number",
        "0g": "from 1 to 9999999 with",
    },
    "disk": {
        "0G": "from 1 to 999999 with",
        "064G": "from 1 to 999999 with no leading 0",
        "1000000G": "from 1 to 999999 with",
        "128": "with G or T after it",
        "1.5T": "a whole number",
    },
    "address": {
        "pve_1.lan": "letters, digits, dots, colons and hyphens",
        "[2001:db8::1]": "letters, digits, dots, colons and hyphens",
        "fe80::1%eth0": "letters, digits, dots, colons and hyphens",
        "https://pve.example": "letters, digits, dots, colons and hyphens",
    },
    "token_user": {
        "first+last@pve": "letters, digits, dots, underscores and hyphens",
        "ansible@pve!tok": "letters, digits, dots, underscores and hyphens",
    },
    # The whole line each program prints, of which the words say which part is the value.
    "fingerprint": {"sha256 Fingerprint=" + EXAMPLE_FINGERPRINT: "the part after Fingerprint="},
    "ssh_fingerprint": {f"256 {EXAMPLE_SSH_FINGERPRINT} someone (ED25519)": "the second word"},
    "path": {"/a\nb": "with no control character", "~/a\tb": "with no control character"},
    "assignment": {"vm_cores=a\x01b": "with no control character", "vm_cores=a\nb": "with no control character"},
}


def test_every_pattern_has_its_words_and_its_examples() -> None:
    lacking = [
        name
        for name, pattern in PATTERNS.items()
        if not isinstance(pattern.words, str)
        or not pattern.words.strip()
        or not isinstance(pattern.examples, tuple)
        or not pattern.examples
        or not all(isinstance(example, str) and example for example in pattern.examples)
        or type(pattern.shown) is not bool
    ]
    assert lacking == []


@_examples(_rows({name: tuple(NEAR_MISSES[name].values()) for name in sorted(PATTERNS)}))
@given(values=st.fixed_dictionaries({name: _near_misses(name) for name in PATTERNS}))
def test_a_near_miss_of_a_value_a_pattern_takes_is_refused(values: dict[str, str]) -> None:
    # A value each pattern takes, one character, a case or a dash away from it by a kind of near miss the pattern
    # refuses, and the near misses written above by hand: a pattern loosened past its words fails.
    assert {name: value for name, value in values.items() if full(name, value)} == {}


@pytest.mark.parametrize("name", sorted(PATTERNS))
def test_no_words_hold_a_pattern_s_own_characters(name: str) -> None:
    words = PATTERNS[name].words
    assert [character for character in PATTERN_CHARACTERS if character in words] == [], words
    # The words are a clause the form ends with its example: no full stop, and no example of their own.
    assert not words.endswith(".") and "e.g." not in words and words == words.strip(), words


@pytest.mark.parametrize("name", sorted(PATTERNS))
def test_the_form_is_the_words_and_the_first_example_or_the_words_alone(name: str) -> None:
    pattern = PATTERNS[name]
    said = form(name)
    assert said == (f"[{pattern.words}, e.g. {pattern.examples[0]}]" if pattern.shown else f"[{pattern.words}]")
    assert pattern.text not in said and "pattern" not in said, said
    assert "\n" not in said


def test_the_owner_s_before_and_after_reads_as_written() -> None:
    assert {name: form(name) for name in BEFORE_AND_AFTER} == BEFORE_AND_AFTER


def test_the_patterns_that_show_no_example_are_those_this_file_names() -> None:
    # The hand-set shown, each flip of it failing here (review/code/H29.md 5): sign_in shown, session shown, job_id not.
    assert {name for name, pattern in PATTERNS.items() if not pattern.shown} == SHOWS_NONE
    assert [name for name in SHOWS_NONE if "e.g." in form(name)] == []
    shown = set(PATTERNS) - SHOWS_NONE
    assert [name for name in shown if not form(name).endswith(f", e.g. {PATTERNS[name].examples[0]}]")] == []


@pytest.mark.parametrize(
    ("name", "value", "clause"),
    [
        pytest.param(name, value, clause, id=f"{name}-{n}")
        for name, refused in NOT_IN_THE_WORDS.items()
        for n, (value, clause) in enumerate(refused.items())
    ],
)
def test_a_value_the_text_refuses_is_one_the_words_say_is_refused(name: str, value: str, clause: str) -> None:
    # The words may be narrower than the text, never wider (patterns.py): the value is refused, and its words hold the
    # clause that says so.
    assert not full(name, value), (name, value)
    assert clause in PATTERNS[name].words, (name, clause)


@pytest.mark.parametrize("name", ["memory", "disk"])
def test_a_size_s_unit_is_taken_capital_or_small_and_its_example_is_capital(name: str) -> None:
    # The owner's answer of 2026-11-22 (OWNER-11.md 1): 16g as 16G, 2048m as 2048M; nothing else of the form changes.
    units = {"memory": "MG", "disk": "GT"}[name]
    for unit in units:
        assert full(name, f"16{unit}") and full(name, f"16{unit.lower()}"), unit
    assert "capital or small" in PATTERNS[name].words
    assert [example for example in PATTERNS[name].examples if example != example.upper()] == []


def test_form_says_an_option_s_own_words_and_example_in_place_of_its_pattern_s() -> None:
    assert form("proxmox_id", example="vmbr1") == f"[{PATTERNS['proxmox_id'].words}, e.g. vmbr1]"
    assert form("vm_names", "one name", "alpha") == "[one name, e.g. alpha]"
    assert form("vm_names", "one name") == f"[one name, e.g. {PATTERNS['vm_names'].examples[0]}]"
    # An example only where the pattern shows one.
    assert form("text", "a browser's command", "firefox") == "[a browser's command]"


def test_form_with_a_name_it_does_not_have_raises() -> None:
    with pytest.raises(KeyError):
        form("vm_nmae")
