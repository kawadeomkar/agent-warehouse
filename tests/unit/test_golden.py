"""A golden template's image entry points, its toolchain digest and key (docs/architecture/custom-code.md §7.13).

The static guard is the reason a golden can be shared by every VM of one key: everything an image entry point does reads
only that entry point's options, whose values the key holds, and the OS facts, which the base's identity covers. A
name a VM is told apart by, a secret, or a lookup of this machine's files would make one VM's image another's."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import cache, cached_property
from pathlib import Path

import jinja2
import jinja2.lexer
import jinja2.meta
import jinja2.nodes
import pytest
import yaml
from harness import REPO

from claude_vm import golden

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
# The prefixes of the names Ansible makes itself: facts injected as variables, connection, inventory, play and role
# variables, each a value of the machine or the run, never one the key holds (review 337, Later 1).
MADE_BY_ANSIBLE = ("ansible_", "inventory_", "play_", "role_")
# Each name an image option's default may read that is no option of the entry point, by the option whose default reads
# it, with why. Only an option image_options records (its default reads no fact) is here: the key holds its value as
# resolved, so a VM whose name differs resolves another value, and clones the base.
READ_BY_A_DEFAULT = {
    ("common_extra_packages", "vm_extra_packages"): (
        "today's setting of local.yml.example (inventory/group_vars/all/local.yml.example), a list of packages that"
        " tells no VM apart and is no secret; the new engine hands common_extra_packages itself (guest/wiring.py)"
    ),
}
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
    return problems + _lookups(tree, files, where)


def _lookups(tree: jinja2.nodes.Node, files: Path, where: str) -> list[str]:
    """Each lookup an expression makes of anything but a file of the role's own files/."""
    problems = []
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
def _no_log() -> frozenset[str]:
    """Every option of every role's entry points that is no_log."""
    return frozenset(
        name
        for path in (REPO / "roles").glob("*/meta/argument_specs.yml")
        for entry in (yaml.safe_load(path.read_text()).get("argument_specs") or {}).values()
        for name, spec in (entry.get("options") or {}).items()
        if spec.get("no_log")
    )


def _unlettable(name: str) -> str:
    """Why name may never be let past the options by READ_BY_A_DEFAULT, '' where it may: one Ansible makes, a fact's
    key, or a secret."""
    if name.startswith(MADE_BY_ANSIBLE) or name in FORBIDDEN or name in MAGIC:
        return "a name Ansible makes"
    if name in FACTS:
        return "a fact's key"
    if name.startswith("vault_") or name in _no_log():
        return "a secret"
    return ""


@cache
def _guard(role: str) -> list[str]:
    """Every problem the static guard finds in the role's image entry point."""
    root = REPO / "roles" / role
    defaults = dict(_yaml(root / "defaults" / "main.yml") or {})
    return _found(role, defaults, dict(_yaml(root / "vars" / "main.yml") or {}))


def _found(role: str, defaults: dict, internals: dict, let: dict = READ_BY_A_DEFAULT) -> list[str]:
    """Every problem the static guard finds in the role's image entry point, its defaults and vars-file entries those
    given, each name let reads past the options let through for the option it names."""
    specs = _specs(role)
    options = set(specs["image"]["options"])
    paths = golden.reached(role)
    root = REPO / "roles" / role
    made = _made(paths)
    problems = [
        f"{role}: the image option {name} is no_log"
        for name, spec in specs["image"]["options"].items()
        if spec.get("no_log")
    ]
    for name in sorted(options):
        if "vault_" in json.dumps(defaults.get(name, "")):
            problems.append(f"{role}: the default of the image option {name} names a vault variable")

    # A role's internal is allowed when what it reads is, in turn; a default only as an option of the entry point, so
    # a switch the image reads through vars/main.yml is an image option, which image_options records.
    def allowed_internal(name: str, seen: frozenset = frozenset()) -> bool:
        value = internals.get(name)
        if name in seen or name not in internals:
            return False
        for text, env in _expressions(value):
            tree = env.parse(text)
            for each in jinja2.meta.find_undeclared_variables(tree):
                if each in options or each in MAGIC or each in made:
                    continue
                if each in FORBIDDEN or each.startswith("vault_") or not allowed_internal(each, seen | {name}):
                    return False
            if _fact_keys(tree) - FACTS or _lookups(tree, root / "files", name):
                return False
        return True

    allowed = options | made | {name for name in internals if allowed_internal(name)}
    # An option's default is read where the entry point reads the option, so it is held as the entry point is.
    for name in sorted(options):
        past = {each for option, each in let if option == name}
        where = f"{role}: the default of the image option {name}"
        refused = {each: why for each in sorted(past) if (why := _unlettable(each))}
        problems += [f"{where}: {each} may not be let past the options, being {why}" for each, why in refused.items()]
        past -= set(refused)
        for text, env in _expressions(defaults.get(name)):
            problems += _problems(text, allowed | past, root / "files", where, env)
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


def _dev_tools(option: str, default: object) -> list[str]:
    """What the guard finds in dev_tools with one image option's default changed, and a vars-file entry the image never
    reads that reads a vault name."""
    root = REPO / "roles" / "dev_tools"
    defaults = {**_yaml(root / "defaults" / "main.yml"), option: default}
    internals = {**_yaml(root / "vars" / "main.yml"), "dev_tools_probe": "{{ vault_vm_password }}"}
    return _found("dev_tools", defaults, internals)


# Review 322's G2 (inventory_hostname, then a lookup) and G3 (a vars-file entry reading a vault name) put back in an
# option's default, and each other kind of read the entry point may not make.
@pytest.mark.parametrize(
    ("option", "default", "said"),
    [
        ("dev_tools_uv_install_dir", "/opt/{{ inventory_hostname }}", "reads inventory_hostname"),
        ("dev_tools_uv_install_dir", "{{ lookup('ansible.builtin.env', 'HOME') }}", "is no file of the role's own"),
        ("dev_tools_rust_toolchain", "{{ dev_tools_probe }}", "reads dev_tools_probe, which is no option"),
        ("dev_tools_rust_toolchain", "{{ vault_vm_password | default('stable') }}", "reads vault_vm_password"),
        ("dev_tools_rust_toolchain", "{{ common_user_password }}", "reads common_user_password, which is no option"),
        ("dev_tools_rust_toolchain", "{{ vm_extra_packages }}", "reads vm_extra_packages, which is no option"),
        ("dev_tools_rust_components", ["clippy", "{{ hostvars['pve'].x }}"], "reads hostvars"),
        ("dev_tools_docker_manage_service", "{{ ansible_facts['default_ipv4'] }}", "reads the fact default_ipv4"),
    ],
)
def test_the_guard_holds_an_image_option_s_default_as_it_holds_the_entry_point(option, default, said):
    problems = _dev_tools(option, default)
    assert problems and all(f"the default of the image option {option}" in each for each in problems), problems
    assert [each for each in problems if said in each], problems


# Review 337, Later 1: a name the table lets through is a fleet's setting, never one of these kinds.
@pytest.mark.parametrize(
    "name",
    [
        "ansible_hostname",
        "ansible_host",
        "inventory_dir",
        "play_hosts",
        "role_path",
        "groups",
        "hostvars",
        "architecture",
        "common_user_password",
        "vault_vm_password",
    ],
)
def test_the_table_lets_no_name_ansible_makes_no_fact_and_no_secret_through(name):
    root = REPO / "roles" / "dev_tools"
    defaults = {**_yaml(root / "defaults" / "main.yml"), "dev_tools_rust_toolchain": "{{ " + name + " }}"}
    let = {("dev_tools_rust_toolchain", name): "a name let for the test"}
    problems = _found("dev_tools", defaults, _yaml(root / "vars" / "main.yml"), let=let)
    assert [each for each in problems if f": {name} may not be let past the options, being " in each], problems


def test_the_defaults_that_read_past_an_option_pass_by_the_rule_chosen_for_each():
    # dev_tools_docker_manage_service reads an image option and a fact the base's identity covers: the rule as it is.
    default = _yaml(REPO / "roles" / "dev_tools" / "defaults" / "main.yml")["dev_tools_docker_manage_service"]
    tree = TEMPLATED.parse(default)
    assert jinja2.meta.find_undeclared_variables(tree) == {"ansible_facts", "dev_tools_container_virt_types"}
    assert "dev_tools_container_virt_types" in _specs("dev_tools")["image"]["options"]
    assert _fact_keys(tree) <= FACTS
    # common_extra_packages reads vm_extra_packages, let through by name: with no name let, the one problem.
    root = REPO / "roles" / "common"
    defaults, internals = _yaml(root / "defaults" / "main.yml"), _yaml(root / "vars" / "main.yml")
    assert _found("common", defaults, internals) == []
    assert _found("common", defaults, internals, let={}) == [
        "common: the default of the image option common_extra_packages: reads vm_extra_packages, which is no option"
        " of the entry point"
    ]
    # Each name let is read by its option's default, an option image_options records, which the key holds.
    for option, name in READ_BY_A_DEFAULT:
        (role,) = [role for role in golden.BAKED if option in _specs(role)["image"]["options"]]
        text = _yaml(REPO / "roles" / role / "defaults" / "main.yml")[option]
        assert name in jinja2.meta.find_undeclared_variables(TEMPLATED.parse(text)), (option, name)
        assert "ansible_facts" not in text, option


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
    allowed = {"tests/unit/test_golden_play.py", "tests/unit/test_golden.py", "docs", "CLAUDE.md"}
    assert (
        yaml.safe_load((REPO / "roles" / "proxmox_template" / "defaults" / "main.yml").read_text())[
            "proxmox_template_golden"
        ]
        is False
    )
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
# (test_golden_play.py::test_the_generalise_play_holds_the_machine_to_the_uuid_it_is_given).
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
