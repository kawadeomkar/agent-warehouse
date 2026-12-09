"""A golden template's image entry points, its toolchain digest and key (docs/architecture/custom-code.md §7.13).

The static guard is the reason a golden can be shared by every VM of one key: everything an image entry point does reads
only that entry point's options, whose values the key holds, and the OS facts, which the base's identity covers. A
name a VM is told apart by, a secret, or a lookup of this machine's files would make one VM's image another's."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from functools import cache, cached_property
from pathlib import Path

import jinja2
import jinja2.lexer
import jinja2.meta
import jinja2.nodes
import pytest
import yaml
from harness import REPO, _executable, _failures, _json_lines, _run

from claude_vm import golden
from claude_vm.fleet import registry

# Each literal is read as Ansible reads it, so none warns of an escape Python does not know.
pytestmark = pytest.mark.filterwarnings("error:.*invalid escape sequence:DeprecationWarning")

# What an expression may name besides the entry point's options and what it makes itself: Ansible's own, Jinja's.
MAGIC = {"omit", "ansible_check_mode", "ansible_facts", "ansible_managed", "item", "lookup", "query", "q"}
MAGIC |= {"true", "false"}
# The facts a base template's identity covers, and those a task of the entry point gathers itself.
FACTS = {
    "architecture",
    "distribution",
    "distribution_release",
    "distribution_major_version",
    "os_family",
    "service_mgr",
    "virtualization_type",
    "getent_passwd",
    "getent_group",
}
# Names a VM is told apart by, or that reach other hosts.
FORBIDDEN = {"inventory_hostname", "inventory_hostname_short", "hostvars", "groups", "group_names", "vars"}
FORBIDDEN |= {"play_hosts"}
TESTED = ("when", "until", "failed_when", "changed_when")
# Jinja as Ansible evaluates a conditional and renders a template file: every string literal decoded.
ENV = jinja2.Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])


class _Escaping(jinja2.lexer.Lexer):
    """Ansible's lexer for a value it templates: a string literal inside {{ }} has its backslashes escaped first, so it
    reads as written (tests/unit/test_anchors.py's _decoded)."""

    def wrap(self, stream, name=None, filename=None):
        def escaped():
            inside = False
            for lineno, token, value in stream:
                inside = token == "variable_begin" or (inside and token != "variable_end")
                yield lineno, token, value.replace("\\", "\\\\") if inside and token == "string" else value

        return super().wrap(escaped(), name, filename)


class _Templated(jinja2.Environment):
    @cached_property
    def lexer(self) -> jinja2.lexer.Lexer:
        return _Escaping(self)


# Jinja as Ansible templates a value of a task or vars file.
TEMPLATED = _Templated(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])


class _Any(dict):
    """Every filter and test name, as Ansible's are: what an expression reads is the question, not what it calls."""

    def __contains__(self, key: object) -> bool:
        return True

    def __getitem__(self, key: object) -> object:
        return lambda *args, **kwargs: None

    def get(self, key: object, default: object = None) -> object:
        return self[key]


for _env in (ENV, TEMPLATED):
    _env.filters = _Any(_env.filters)
    _env.tests = _Any(_env.tests)


def _specs(role: str) -> dict:
    return yaml.safe_load((REPO / "roles" / role / "meta" / "argument_specs.yml").read_text())["argument_specs"]


def _yaml(path: Path) -> object:
    return (yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}


def _expressions(node: object, key: str = "") -> list[tuple[str, jinja2.Environment]]:
    """Every Jinja expression in a task file's data, with the environment that reads it as Ansible does: templated
    strings, and the bare ones of when and its like."""
    out: list[tuple[str, jinja2.Environment]] = []
    if isinstance(node, dict):
        for k, v in node.items():
            out += _expressions(v, str(k))
    elif isinstance(node, list):
        for v in node:
            out += _expressions(v, key)
    elif isinstance(node, str):
        if key in TESTED and "{{" not in node:
            out.append(("{{ " + node + " }}", ENV))
        elif "{{" in node or "{%" in node:
            out.append((node, TEMPLATED))
    return out


def _made(paths: list[Path]) -> set[str]:
    """The names the reached task files make themselves: registers, facts they set, loop variables, task vars."""
    made: set[str] = set()
    for path in paths:
        if path.parent.name != "tasks":
            continue
        for task in golden.tasks(_yaml(path) or []):
            made.update([task["register"]] if "register" in task else [])
            made.update((task.get("ansible.builtin.set_fact") or {}).keys())
            made.update((task.get("vars") or {}).keys())
            made.update([(task.get("loop_control") or {}).get("loop_var", "item")])
    return made


def _calls(tree: jinja2.nodes.Node) -> list[tuple[str, list]]:
    return [
        (node.node.name, [arg.value if isinstance(arg, jinja2.nodes.Const) else None for arg in node.args])
        for node in tree.find_all(jinja2.nodes.Call)
        if isinstance(node.node, jinja2.nodes.Name)
    ]


def _fact_keys(tree: jinja2.nodes.Node) -> set[str]:
    keys = set()
    for node in tree.find_all((jinja2.nodes.Getitem, jinja2.nodes.Getattr)):
        if isinstance(node.node, jinja2.nodes.Name) and node.node.name == "ansible_facts":
            key = node.arg.value if isinstance(node, jinja2.nodes.Getitem) else node.attr
            keys.add(key if isinstance(key, str) else "?")
    return keys


def _problems(text: str, allowed: set[str], files: Path, where: str, env: jinja2.Environment = TEMPLATED) -> list[str]:
    """What an expression reads that the entry point may not."""
    tree = env.parse(text)
    problems = []
    for name in sorted(jinja2.meta.find_undeclared_variables(tree)):
        if name in FORBIDDEN or name.startswith("vault_"):
            problems.append(f"{where}: reads {name}")
        elif name not in allowed and name not in MAGIC:
            problems.append(f"{where}: reads {name}, which is no option of the entry point")
    for key in sorted(_fact_keys(tree) - FACTS):
        problems.append(f"{where}: reads the fact {key}")
    for name, args in _calls(tree):
        if name in ("lookup", "query", "q"):
            plugin = args[0] if args else None
            target = args[1] if len(args) > 1 else None
            # A file of the role's own, by a plain relative name: joined to files/, an absolute path is itself.
            own = isinstance(target, str) and (files / target).resolve().parent == files.resolve()
            if plugin != "ansible.builtin.file" or not own or not (files / target).is_file():
                problems.append(f"{where}: {name}({plugin!r}, {target!r}) is no file of the role's own files/")
    return problems


@cache
def _guard(role: str) -> list[str]:
    """Every problem the static guard finds in the role's image entry point."""
    specs = _specs(role)
    options = set(specs["image"]["options"])
    paths = golden.reached(role)
    root = REPO / "roles" / role
    internals = dict(_yaml(root / "vars" / "main.yml") or {})
    defaults = dict(_yaml(root / "defaults" / "main.yml") or {})
    made = _made(paths)
    problems = [
        f"{role}: the image option {name} is no_log"
        for name, spec in specs["image"]["options"].items()
        if spec.get("no_log")
    ]
    for name in sorted(options):
        if "vault_" in json.dumps(defaults.get(name, "")):
            problems.append(f"{role}: the default of the image option {name} names a vault variable")

    # A role's internal or another default is allowed when what it reads is, in turn.
    def allowed_internal(name: str, seen: frozenset = frozenset()) -> bool:
        value = internals.get(name, defaults.get(name))
        if name in seen or (name not in internals and name not in defaults):
            return False
        for text, env in _expressions(value):
            tree = env.parse(text)
            for each in jinja2.meta.find_undeclared_variables(tree):
                if each in options or each in MAGIC or each in made:
                    continue
                if each in FORBIDDEN or each.startswith("vault_") or not allowed_internal(each, seen | {name}):
                    return False
            if _fact_keys(tree) - FACTS:
                return False
        return True

    allowed = options | made | {name for name in {*internals, *defaults} if allowed_internal(name)}
    for path in paths:
        if path.suffix == ".j2":
            texts = [(path.read_text(), ENV)]
        elif path.parent.name == "tasks":
            texts = _expressions(_yaml(path))
        else:
            continue
        for text, env in texts:
            problems += _problems(text, allowed, root / "files", str(path.relative_to(REPO)), env)
    return problems


@pytest.mark.parametrize("role", golden.BAKED)
def test_an_image_entry_point_reads_only_its_options_and_the_os_facts(role):
    assert _guard(role) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("{{ inventory_hostname }}", "reads inventory_hostname"),
        ("{{ hostvars['pve'].ansible_host }}", "reads hostvars"),
        ("{{ vault_vm_password }}", "reads vault_vm_password"),
        ("{{ common_hostname }}", "reads common_hostname, which is no option"),
        ("{{ ansible_facts['default_ipv4'] }}", "reads the fact default_ipv4"),
        ("{{ lookup('ansible.builtin.env', 'HOME') }}", "is no file of the role's own files/"),
        ("{{ lookup('ansible.builtin.file', '/etc/passwd') }}", "is no file of the role's own files/"),
        ("{{ lookup('ansible.builtin.pipe', 'id') }}", "is no file of the role's own files/"),
    ],
)
def test_the_guard_finds_each_kind_of_read_an_image_may_not_make(text, said):
    problems = _problems(text, {"common_user"}, REPO / "roles" / "dev_tools" / "files", "x.yml")
    assert len(problems) == 1 and said in problems[0], problems


@pytest.mark.parametrize(
    "text",
    [
        "{{ common_user }}",
        "{{ ansible_facts['architecture'] }}",
        "{{ lookup('ansible.builtin.file', 'docker.asc') }}",
        "{% for x in common_user %}{{ x | upper }}{% endfor %}",
        "{{ omit if ansible_check_mode else item }}",
    ],
)
def test_the_guard_lets_an_option_an_os_fact_and_a_file_of_the_role_s_own_through(text):
    assert _problems(text, {"common_user"}, REPO / "roles" / "dev_tools" / "files", "x.yml") == []


@pytest.mark.parametrize("role", golden.BAKED)
def test_image_options_records_exactly_the_image_entry_points_options_but_those_reading_facts(role):
    specs = _specs(role)
    (task,) = _yaml(REPO / "roles" / role / "tasks" / "image_options.yml")
    recorded = task["ansible.builtin.set_fact"][f"{role}_image_options"]
    assert recorded == {name: "{{ " + name + " }}" for name in recorded}
    defaults = _yaml(REPO / "roles" / role / "defaults" / "main.yml")
    facts = {name for name in specs["image"]["options"] if "ansible_facts" in str(defaults.get(name, ""))}
    assert set(recorded) == set(specs["image"]["options"]) - facts
    # Its spec too: Ansible validates it on a host with no facts gathered, where such a default cannot be resolved.
    assert set(specs["image_options"]["options"]) == set(recorded)


def test_the_vpn_and_editor_roles_are_never_baked():
    # The golden is independent of them: neither has an image entry point, and the digest reads none of their files.
    assert set(golden.BAKED) == {"common", "dev_tools", "claude_code"}
    for role in ("tailscale", "vscode_server", "github_projects"):
        assert not (REPO / "roles" / role / "tasks" / "image.yml").exists()
        assert "image" not in _specs(role)
    assert not [path for path in golden.files() if path.parts[-3] in ("tailscale", "vscode_server")]


def test_common_s_image_leaves_out_what_a_vm_is_told_apart_by_and_the_masked_units():
    names = {path.name for path in golden.reached("common") if path.parent.name == "tasks"}
    assert {"apt.yml", "user.yml", "sshd.yml", "profile.yml", "tmux.yml", "services.yml"} <= names
    assert not names & {"sudo.yml", "ssh_path.yml", "masked_units.yml", "main.yml"}


def test_claude_code_s_image_installs_and_does_nothing_else():
    names = {path.name for path in golden.reached("claude_code") if path.parent.name == "tasks"}
    assert names == {"image.yml", "install.yml", "install_native.yml", "install_npm.yml"}


# --------------------------------------------------------------------------------------- the digest and key ---

OPTIONS = {role: {"a": 1} for role in golden.BAKED}


def _copy(tmp_path: Path) -> Path:
    """A copy of what the digest reads, to change one file of."""
    for path in golden.files():
        target = tmp_path / path.relative_to(REPO)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, target)
    return tmp_path


def test_the_digest_is_the_same_for_the_same_files_and_options():
    assert golden.toolchain_digest(OPTIONS) == golden.toolchain_digest(json.loads(json.dumps(OPTIONS)))
    assert re.fullmatch(r"[0-9a-f]{64}", golden.toolchain_digest(OPTIONS))


def test_the_digest_changes_with_an_option():
    changed = {**OPTIONS, "dev_tools": {"a": 2}}
    assert golden.toolchain_digest(changed) != golden.toolchain_digest(OPTIONS)


def test_the_digest_changes_with_a_file_the_image_reaches_and_not_with_one_it_does_not(tmp_path):
    repo = _copy(tmp_path)
    before = golden.toolchain_digest(OPTIONS, repo=repo)
    (repo / "roles" / "claude_code" / "tasks" / "login.yml").write_text("---\n[]\n")
    assert golden.toolchain_digest(OPTIONS, repo=repo) == before
    (repo / "roles" / "claude_code" / "tasks" / "install.yml").write_text("---\n[]\n")
    assert golden.toolchain_digest(OPTIONS, repo=repo) != before


def test_the_digest_needs_each_baked_role_s_options_and_no_others():
    with pytest.raises(ValueError, match="each, and no others"):
        golden.toolchain_digest({"common": {}})
    with pytest.raises(ValueError, match="each, and no others"):
        golden.toolchain_digest({**OPTIONS, "tailscale": {}})


def test_the_key_changes_with_the_build_the_base_and_the_digest():
    digest = golden.toolchain_digest(OPTIONS)
    key = golden.golden_key(1, "base-a", digest)
    assert len({key, golden.golden_key(2, "base-a", digest), golden.golden_key(1, "base-b", digest)}) == 3
    with pytest.raises(ValueError):
        golden.golden_key(1, "", digest)
    with pytest.raises(ValueError):
        golden.golden_key(1, "base-a", "not-a-digest")


def test_the_walk_refuses_an_include_it_cannot_follow(tmp_path):
    root = tmp_path / "roles" / "r" / "tasks"
    root.mkdir(parents=True)
    (root / "image.yml").write_text("- ansible.builtin.include_tasks: '{{ which }}.yml'\n")
    with pytest.raises(ValueError, match="templated file name"):
        golden.reached("r", repo=tmp_path)


def test_an_option_holding_a_secret_is_named_and_a_value_too_short_to_be_one_is_not():
    options = {**OPTIONS, "common": {"common_extra_packages": ["vim", "pkg-s3cret-vault-value"]}}
    assert golden.secret_options(options, ["s3cret-vault-value", ""]) == ["common.common_extra_packages"]
    # The example vault leaves its values empty, and a 3-character value would match half of any option's text.
    assert golden.secret_options(options, ["", "vim"]) == []


def test_golden_templates_stay_off_wherever_a_test_or_the_vagrantfile_runs_a_deploy():
    # Off by default, and nothing but the tests that are about them turns them on: with one on, a scenario's deploy
    # would build a golden against whatever Proxmox it is pointed at.
    allowed = {"tests/unit/test_golden.py", "docs", "CLAUDE.md"}
    assert registry.row("proxmox_template_golden").default is False
    places = [REPO / "Vagrantfile", *REPO.glob("molecule/**/*.yml"), *REPO.glob("roles/*/molecule/**/*.yml")]
    places += [*(REPO / "tests" / "unit").glob("*.py"), *(REPO / "tests" / "molecule").glob("*")]
    on = [
        str(path.relative_to(REPO))
        for path in places
        if path.is_file()
        and str(path.relative_to(REPO)) not in allowed
        and re.search(r"proxmox_template_golden\b[\"']?\s*[:=]\s*[Tt]rue", path.read_text(errors="replace"))
    ]
    assert on == []


def _scrub_command(name: str) -> str:
    """The shell command of the scrub's step of that name, as Ansible renders it."""
    steps = yaml.safe_load((REPO / "playbooks" / "tasks" / "golden_generalize.yml").read_text())
    (step,) = [each for each in steps if each["name"].endswith(name)]
    return step["ansible.builtin.shell"]["cmd"].replace(
        "{{ golden_generalize_held }}", step["vars"]["golden_generalize_held"]
    )


THIS = "0b5f5bbc-4a1f-4c1e-9d6b-6f1c2d3e4f50"


# The journal's command holds itself too, but names no path to put under the root: the play's test runs it held
# (test_the_generalise_play_holds_the_machine_to_the_uuid_it_is_given, below).
@pytest.mark.parametrize(
    "name",
    [
        "Delete each identity and trace",
        "Empty the logs",
        "Make cloud-init run afresh on each clone",
        "Delete the host keys",
    ],
)
@pytest.mark.parametrize(
    ("shown", "expected", "inside", "runs"),
    [
        (THIS, THIS.upper(), "a VM", True),
        (THIS.upper(), THIS, "a VM", True),
        (THIS, THIS.replace("0b", "0c"), "a VM", False),
        (THIS, "", "a VM", False),
        (None, "", "a VM", False),
        (None, "", "", False),
        (None, "", "container", True),
    ],
)
def test_what_the_scrub_cannot_undo_runs_on_the_build_vm_alone(tmp_path, name, shown, expected, inside, runs):
    # The real command, every path of it under a made-up root: one left outside would be this machine's own.
    root = tmp_path / "root"
    command = re.sub(r"""(?<![\w"}./*])/(?=[a-z])""", f"{root}/", _scrub_command(name))
    paths = re.findall(r"""(?:^|[\s(<"'=;])(/[^\s;)"']*)""", command)
    assert paths and all(path.startswith(f"{root}/") for path in paths), command
    files = [
        *("home/dev/.claude.json", "home/dev/.claude/settings.json", "home/dev/.ssh/authorized_keys", "tmp/trace"),
        *("root/.ssh/authorized_keys", "var/lib/tailscale/state", "var/lib/dbus/machine-id", "var/tmp/trace"),
        "etc/ssh/ssh_host_ed25519_key",
    ]
    for each in files:
        (root / each).parent.mkdir(parents=True, exist_ok=True)
        (root / each).write_text("x")
    log = root / "var/log/syslog.log"
    log.parent.mkdir(parents=True)
    log.write_text("x")
    if shown is not None:
        (root / "sys/class/dmi/id").mkdir(parents=True)
        (root / "sys/class/dmi/id/product_uuid").write_text(f"{shown}\n")
    stand_in = tmp_path / "cloud-init"
    stand_in.write_text(f'#!/bin/sh\n[ "$2" = --help ] || rm -f {root}/var/lib/dbus/machine-id\n')
    stand_in.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME_DIR": str(root / "home/dev")}
    ran = subprocess.run(
        ["/bin/sh", "-c", command], env=env | {"GOLDEN_UUID": expected, "GOLDEN_IN": inside}, capture_output=True
    )
    left = [each for each in files if (root / each).exists()]
    if not runs:
        assert (ran.returncode, left, log.read_text()) == (75, files, "x")
        return
    assert log.read_text() == ("" if name == "Empty the logs" else "x")
    assert ran.returncode == 0, ran.stderr
    gone = {
        "Delete each identity and trace": files[:-1],
        "Empty the logs": [],
        "Make cloud-init run afresh on each clone": ["var/lib/dbus/machine-id"],
        "Delete the host keys": files[-1:],
    }
    assert left == [each for each in files if each not in gone[name]]


def test_the_scrub_reads_its_container_switch_as_a_boolean_everywhere():
    # A switch given as false is a VM's scrub, every check of it held, in each place it is read.
    text = (REPO / "playbooks" / "tasks" / "golden_generalize.yml").read_text()
    assert text.count("claude_vm_golden_container") == text.count("claude_vm_golden_container | default(false) | bool")
    assert text.count("claude_vm_golden_container") == 7


def test_the_scrub_puts_back_a_machine_id_cloud_init_deleted_and_never_replaces_one():
    # A cloud-init older than 23.x deletes the file, and systemd will not boot a read-only root without it.
    steps = yaml.safe_load((REPO / "playbooks" / "tasks" / "golden_generalize.yml").read_text())
    names = [step["name"].split(" | ")[1] for step in steps]
    (step,) = [each for each in steps if each["name"].endswith("Put back the machine-id an older cloud-init deleted")]
    assert step["ansible.builtin.copy"]["dest"] == "/etc/machine-id" and step["ansible.builtin.copy"]["force"] is False
    assert names.index("Make cloud-init run afresh on each clone") < names.index(step["name"].split(" | ")[1])
    assert names[-1] == "Delete the host keys"


def _signed_in_left(home: Path, root: Path) -> tuple[list[str], bool]:
    """What the scrub's search finds under a stand-in machine, and whether its assert lets the image through.

    The find's paths, the assert's list and its expressions are the task file's own, rendered as Ansible's Jinja reads
    them, with its `search` test; a path outside the user's home is put under the stand-in root."""
    from ansible.plugins.test.core import TestModule
    from jinja2.nativetypes import NativeEnvironment

    steps = yaml.safe_load((REPO / "playbooks" / "tasks" / "golden_generalize.yml").read_text())
    (find,) = [each for each in steps if each["name"].endswith("Look for anything signed in")]
    (check,) = [each for each in steps if each["name"].endswith("Fail when anything signed in is left")]
    env = NativeEnvironment()
    env.tests["search"] = TestModule().tests()["search"]
    facts = {"vm_user": "dev", "ansible_facts": {"getent_passwd": {"dev": ["x", "1000", "1000", "", str(home)]}}}
    found = []
    for each in find["ansible.builtin.find"]["paths"]:
        path = Path(str(env.from_string(each).render(facts)))
        folder = path if path.is_relative_to(home) else root / path.relative_to("/")
        found += [{"path": str(entry)} for entry in sorted(folder.iterdir())] if folder.is_dir() else []
    names = {"golden_generalize_found": {"files": found}, **check["vars"]}
    names["golden_generalize_left"] = env.from_string(check["vars"]["golden_generalize_left"]).render(names)
    passes = env.compile_expression(check["ansible.builtin.assert"]["that"])(names)
    return names["golden_generalize_left"], passes


def test_the_scrub_refuses_an_image_that_holds_a_gh_login_and_lets_gh_s_other_files_through(tmp_path):
    # The scrub deletes no gh login, it refuses one: a golden holding hosts.yml would sign every clone in to GitHub.
    home, root = tmp_path / "home" / "dev", tmp_path / "root"
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "config.yml").write_text("git_protocol: https\n")
    (home / ".profile").write_text("x")
    assert _signed_in_left(home, root) == ([], True)
    (home / ".config" / "gh" / "hosts.yml").write_text("github.com:\n    oauth_token: a login\n")
    assert _signed_in_left(home, root) == ([str(home / ".config" / "gh" / "hosts.yml")], False)


@pytest.mark.parametrize(
    ("help_text", "extra"),
    [
        ("usage: cloud-init clean [-h] [-l] [--machine-id] [-r] [-s]", []),
        ("options:\n  -c {all,ssh_config,network}, --configs {all,ssh_config,network}", ["--configs", "network"]),
    ],
)
def test_the_scrub_asks_of_cloud_init_only_what_its_version_takes(tmp_path, help_text, extra):
    recorded = tmp_path / "args"
    stand_in = tmp_path / "cloud-init"
    stand_in.write_text(f"""#!/bin/sh
if [ "$2" = --help ]; then printf '%s\\n' '{help_text}'; exit 0; fi
echo "$@" > {recorded}
""")
    stand_in.chmod(0o755)
    subprocess.run(
        ["/bin/sh", "-c", _scrub_command("Make cloud-init run afresh on each clone")],
        check=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GOLDEN_IN": "container"},
    )
    assert recorded.read_text().split() == ["clean", "--logs", "--seed", "--machine-id", *extra]


# ------------------------------------------------------------------ the generalise play and its check, run ----

# The ssh to the machine at the build VM's address. It runs nothing: each module sent to it is recorded and answered as
# done, so the scrub itself may arrive. Which machine answers, each time its UUID is read or a command of the scrub is
# held to one, is the next word of "answers", the last one staying: the UUID given, or "unreadable", a machine that
# shows none.
MACHINE = f"""#!{sys.executable}
import json, re, sys
from pathlib import Path

here = Path(__file__).parent
words = sys.argv[-1]
if "python3" not in words:
    # A module's temporary directory, which copy asks for ahead of time: named, and never made.
    print("".join(f"{{name}}=/nowhere/{{name}}" for name in re.findall(r"(ansible-tmp-[\\d.-]+)=", words)[:1]))
    sys.exit(0)
# Become's word first: Ansible sends the module only once it has seen it.
print("".join(re.findall("BECOME-SUCCESS-[a-z]+", words)[:1]), flush=True)
sent = sys.stdin.read()
module = re.search(r"module_fqn='ansible\\.modules\\.(\\w+)'", sent).group(1)
read = "cat /sys/class/dmi/id/product_uuid" in sent
held = re.search("GOLDEN_UUID=([0-9A-Fa-f-]*)", words) if "exit 75" in sent else None
with (here / "ran").open("a") as ran:
    ran.write(json.dumps("the UUID read" if read else f"held to {{held.group(1)}}" if held else module) + "\\n")
answer = {{"changed": True, "rc": 0, "stdout": "", "stderr": "", "files": [], "ping": "pong"}}
answer["stat"] = {{"exists": True, "isdir": False}}
if module == "getent":
    answer["ansible_facts"] = {{"getent_passwd": {{"dev": ["x", "1000", "1000", "", "/home/dev", "/bin/bash"]}}}}
if module == "setup":
    answer["ansible_facts"] = {{"architecture": "x86_64", "virtualization_type": "kvm"}}
if read or held:
    answers = (here / "answers").read_text().split()
    (here / "answers").write_text(" ".join(answers[1:] or answers))
    who = answers[0]
    if held and who != held.group(1):
        answer.update(rc=75, failed=True, msg="non-zero return code")
    answer.update({{"rc": 1, "stderr": "No such file"}} if who == "unreadable" else {{"stdout": who}})
print(json.dumps(answer))
"""
ANOTHER = "0b5f5bbc-4a1f-4c1e-9d6b-6f1c2d3e4f50"


@pytest.fixture
def machine(tmp_path):
    """What reaches the build VM reaches the stand-in (MACHINE) instead: a function of what it answers, which returns
    the variables and the environment of a run."""
    folder = tmp_path / "machine"
    folder.mkdir()
    _executable(folder / "ssh", MACHINE)

    def answering(*answers: str) -> dict:
        (folder / "answers").write_text(" ".join(answers))
        return {
            "ansible_ssh_executable": str(folder / "ssh"),
            "ansible_control_path_dir": str(folder / "cp"),
            "env": {"ANSIBLE_PIPELINING": "1"},
        }

    return answering


@pytest.mark.parametrize(
    ("recorded", "answer", "held"),
    [
        (ANOTHER, ANOTHER.upper(), True),
        (ANOTHER.upper(), ANOTHER, True),
        ("", "unreadable", False),
        ("", ANOTHER, False),
    ],
)
def test_the_uuids_are_compared_without_case_and_none_is_never_equal(tmp_path, machine, recorded, answer, held):
    given = machine(answer)
    root = tmp_path / "run"
    root.mkdir()
    vm = {"ansible_host": "192.0.2.10", "ansible_python_interpreter": "/usr/bin/python3"}
    vm |= {name: given[name] for name in ("ansible_ssh_executable", "ansible_control_path_dir")}
    record = {"ansible.builtin.set_fact": {"proxmox_template_build_vm": {"uuid": recorded}}}
    check = {
        "ansible.builtin.import_tasks": str(REPO / "playbooks" / "tasks" / "golden_identity.yml"),
        "vars": {"claude_vm_golden_held_to": "{{ hostvars['localhost'].proxmox_template_build_vm.uuid }}"},
    }
    playbook = root / "identity.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {"hosts": "localhost", "gather_facts": False, "tasks": [record]},
                {"hosts": "vm", "gather_facts": False, "become": True, "tasks": [check]},
            ]
        )
    )
    report = _run(root, playbook, {"vm": vm}, timeout=60, env=given["env"])
    assert (report["rc"] == 0) is held, _failures(report)
    assert held or "is not the build VM" in str(_failures(report)), _failures(report)


# The new engine's generalise play, run as layer 1 runs it, against the stand-in (review 325's M2): what it is given
# must reach its shared tasks' check.
GENERALIZE = REPO / "playbooks" / "generalize.yml"
BUILT = "5c0ffee0-1234-4abc-8def-0123456789ab"


def _generalize(tmp_path, machine, uuid, *answers, inventory=None, extra=None) -> tuple[dict, list[str]]:
    """playbooks/generalize.yml with its variables as layer 1 gives them, -e @file, the UUID uuid, against the stand-in
    answering answers; the report, and each module the machine was sent. inventory: the host's own vars beside; extra:
    another -e."""
    given = machine(*answers)
    root = tmp_path / "run"
    root.mkdir()
    vm = {"ansible_host": "192.0.2.10", "ansible_python_interpreter": "/usr/bin/python3", **(inventory or {})}
    vm |= {name: given[name] for name in ("ansible_ssh_executable", "ansible_control_path_dir")}
    variables = root / "generalize.json"
    variables.write_text(json.dumps({"vm_user": "dev", "claude_vm_golden_build_uuid": uuid}))
    more = ("-e", json.dumps(extra)) if extra else ()
    report = _run(root, GENERALIZE, {"vm": vm}, "-e", f"@{variables}", *more, timeout=120, env=given["env"])
    return report, _json_lines(tmp_path / "machine" / "ran")


def _held(ran: list[str]) -> list[str]:
    return [each for each in ran if each.startswith("held to ")]


def test_the_generalise_play_holds_the_machine_to_the_uuid_it_is_given(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT)
    assert report["rc"] == 0, _failures(report)
    # Read once, straight before the first deletion; then each command that cannot be undone holds itself to it.
    assert ran.count("the UUID read") == 1 and ran[ran.index("the UUID read") + 1] == f"held to {BUILT}", ran
    assert _held(ran) == [f"held to {BUILT}"] * 5 and ran[-1] == f"held to {BUILT}", ran


@pytest.mark.parametrize(
    ("uuid", "answer"),
    [("", BUILT), ("", "unreadable"), (ANOTHER, BUILT), (BUILT, ANOTHER), (BUILT, "unreadable")],
    ids=["no uuid", "no uuid and none shown", "another uuid given", "another machine", "unreadable"],
)
def test_the_generalise_play_deletes_nothing_on_a_machine_not_shown_to_be_the_one(tmp_path, machine, uuid, answer):
    report, ran = _generalize(tmp_path, machine, uuid, answer)
    assert report["rc"] != 0 and "is not the build VM" in str(_failures(report)), _failures(report)
    assert "the UUID read" in ran and _held(ran) == [], ran


def test_the_generalise_play_s_first_deletion_refuses_a_machine_swapped_in_after_the_check(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT, ANOTHER)
    assert report["rc"] != 0, _failures(report)
    assert ran.count("the UUID read") == 1 and _held(ran) == [f"held to {BUILT}"] and ran[-1] == _held(ran)[0], ran


def test_a_container_switch_given_as_false_is_a_vm_s_scrub(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT, extra={"claude_vm_golden_container": False})
    assert report["rc"] == 0, _failures(report)
    assert ran.count("the UUID read") == 1 and _held(ran) == [f"held to {BUILT}"] * 5, ran


@pytest.mark.parametrize(
    ("inventory", "extra", "answer", "done"),
    [
        ({"claude_vm_golden_build_uuid": ANOTHER}, None, BUILT, True),
        ({"claude_vm_golden_build_uuid": ANOTHER}, None, ANOTHER, False),
        ({"claude_vm_golden_held_to": ANOTHER}, None, ANOTHER, False),
        (None, {"claude_vm_golden_held_to": ANOTHER}, ANOTHER, False),
    ],
    ids=["a host var beside the build", "a host var naming the machine", "the shared name as a host var", "as -e"],
)
def test_no_variable_but_the_play_s_own_says_which_machine_is_scrubbed(
    tmp_path, machine, inventory, extra, answer, done
):
    report, ran = _generalize(tmp_path, machine, BUILT, answer, inventory=inventory, extra=extra)
    assert (report["rc"] == 0) is done, _failures(report)
    assert _held(ran) == ([f"held to {BUILT}"] * 5 if done else []), ran
