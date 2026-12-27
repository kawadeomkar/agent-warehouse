# The repository's own tasks: what is done to the code, not with the product. The product's command is aw (./aw at
# the checkout's top, or aw with a link to it on PATH): aw help lists its verbs. Every task runs its tools from the
# Python environment you made for this project, into which `just install` (aw install) puts exactly the versions
# locked in uv.lock - never a tool that merely happens to be on PATH. `just` lists the tasks, `just help <task>` one's
# options.
#
# How every task runs (docs/architecture/decisions.md §15.3): a bash script with no dependencies. Its first line
# refuses a run started in another checkout (tools/check checkout), then it checks its own arguments, then what it
# needs - the environment (tools/env-run --bin), the collections - and only then does it work, its last command
# exec'd - but in a task drawn in parts (lint, test), whose trap must still run to say the run's end (tools/live).
# Nothing is a dependency, which JUST_NO_DEPS or --no-deps would skip, and no assignment here starts a program, which
# just would do before any line ran.
# A task's words are a * parameter even where it takes one: a parameter with a default lists as NAME='', make's
# spelling, which just refuses after the task, and leaves the word after it to run as a second task. Named in the
# singular, it takes one word, and the script refuses a second.
# just itself is yours to install, as uv is: 1.59.0 or later.

set minimum-version := '1.59.0'
# bash rather than sh. The scripts keep to what macOS's bash 3.2 has: no arrays. -e ends a script at a command that
# fails, but not at one left of && or ||, nor at the if around it: a check or a tool whose failure must fail the task
# is a line of its own, or the last of its list.
set shell := ['bash', '-cu']
set script-interpreter := ['bash', '-eu']

# The version CI runs (.github/actions/setup) and the oldest this takes;
# minimum-version above can only be written as a literal, so the pin is
# written here too, and tests/unit/test_justfile.py holds the three to one.
just_pin := '1.59.0'

# The Python of that environment (tools/env-run decides): a virtualenv of your
# own when you bring one - PYTHON=/path/to/python, exported or before the
# task (just PYTHON=... install), or python3 as this directory's shell finds
# it, when that is a virtualenv (one you activated, or one a version manager
# picks here) - and otherwise this checkout's own, which aw install makes
# with uv in its folder outside the checkout (tools/env-run --data).
PYTHON := env('PYTHON', '')
# uv, which aw install syncs the environment with, and lint checks the lock with. Install it
# yourself (https://docs.astral.sh/uv/getting-started/installation/, e.g.
# `brew install uv`); it never downloads a Python for an environment of yours.
UV := env('UV', 'uv')
# The run logs (tools/run-logged, tools/live): LOG_DIR= turns them off.
LOG_DIR := env('LOG_DIR', justfile_directory() / '.logs')
LOG_RETENTION_DAYS := env('LOG_RETENTION_DAYS', '14')
# Where a run drawn in parts keeps its model between its parts (tools/live), a file named for the run's stamp and its
# top task that its end removes: git-ignored, and refused by tests/check_no_local_files.sh. LIVE_DIR= keeps none, and
# a run in parts is then not drawn: each part is passed through.
LIVE_DIR := env('LIVE_DIR', justfile_directory() / '.cache' / 'live')
# From the command line only (just BIN=<dir> ...): the tools of another
# directory, which the unit tests point at stand-ins. A BIN in the
# environment, a name many shells use for ~/bin, is never read.
BIN := ''
# From the command line only, as BIN: the program install calls, this checkout's launcher, which the unit tests point
# at a stand-in.
AW := justfile_directory() / 'aw'
# From the command line only, as BIN: where just was started, which tools/check started reads as one word - this
# checkout, a folder in no repository, another repository outside this checkout's folder - for the tasks that ask:
# started in another repository, the virtualenv python3 on PATH is that project's, never taken for this one's
# (tools/env-run --started). Absolute, or relative to this checkout; a task run inside another's ({{ self }}) is
# started in this checkout, and is handed its parent's.
STARTED_IN := invocation_directory()

# One run, one moment: every log of the run is named after it.
stamp := datetime('%Y%m%d-%H%M%S')
# The top task of a run drawn in parts, which a task sets on another it runs as a stage of its own run
# ({{ self }} live_run=test lint): that one then draws into the parent's run, under its title. A setting, never the
# environment, so a variable left exported joins no run.
live_run := ''
# The same just on the same justfile, with every setting of this run: what a task that includes another's work (test
# lints) runs it by. A recursive just would otherwise start without the command line's BIN= and the rest;
# tests/unit/test_justfile.py holds this to every setting above.
self := quote(just_executable()) + ' --justfile ' + quote(justfile()) + ' PYTHON=' + quote(PYTHON) + ' UV=' + quote(UV) + ' LOG_DIR=' + quote(LOG_DIR) + ' LOG_RETENTION_DAYS=' + quote(LOG_RETENTION_DAYS) + ' LIVE_DIR=' + quote(LIVE_DIR) + ' BIN=' + quote(BIN) + ' AW=' + quote(AW) + ' STARTED_IN=' + quote(STARTED_IN) + ' stamp=' + quote(stamp) + ' live_run=' + quote(live_run)
# The first line of every task but help.
guard := quote(justfile_directory() / 'tools/check') + ' checkout ' + quote(invocation_directory())
# The environment's bin ($bin) - started (where just was started, tools/check started: this checkout, none, or
# elsewhere), and the scripts directory of the
# environment tools/env-run finds from it, or BIN: refused, with how to make one, for a Python that is no virtualenv's;
# and this checkout's own Galaxy collections, which every Ansible the task runs is pointed at, so no other
# checkout's just install can change them.
find_bin := 'started=$(tools/check started ' + quote(STARTED_IN) + '); bin=' + quote(BIN) + '; [ -n "$bin" ] || bin=$(PYTHON=' + quote(PYTHON) + ' tools/env-run --started="$started" --bin); ANSIBLE_COLLECTIONS_PATH=$(tools/env-run --collections); export ANSIBLE_COLLECTIONS_PATH'
# tools/run-logged with the run's logging settings; its first argument is the
# log's name.
run_logged := 'env LOG_DIR=' + quote(if LOG_DIR == '' { '' } else { absolute_path(LOG_DIR) }) + ' LOG_RETENTION_DAYS=' + quote(LOG_RETENTION_DAYS) + ' AGENT_WAREHOUSE_LOG_STAMP=' + quote(stamp) + ' ' + quote(justfile_directory() / 'tools/run-logged')
# tools/live with the environment's Python and the run's logging settings, each option in its = form so that a
# value starting with - is still its value: `run <stage> [--step <label>] -- <command>` in front
# of each command of a task drawn in parts, `end "$?"` from its trap.
live := '"$bin/python" ' + quote(justfile_directory() / 'tools/live') + ' --log-dir=' + quote(if LOG_DIR == '' { '' } else { absolute_path(LOG_DIR) }) + ' --retention=' + quote(LOG_RETENTION_DAYS) + ' --stamp=' + quote(stamp)
# Where a run in parts keeps its state, but for the top task's name, its shell's PID - two runs started in one
# second keep two - and .json: none without LIVE_DIR.
live_state := if LIVE_DIR == '' { '' } else { absolute_path(LIVE_DIR) / stamp }
# The roles with a Molecule scenario of their own (test --role): the parts the system play, playbooks/system.yml, tags
# (test_justfile.py holds them to it).
scenario_roles := 'common vscode_server dev_tools tailscale'
# Every Molecule scenario, the longest first, as test --jobs starts them, so that the short ones fill in beside it:
# their order of time on CI's runners (2026-11). test_justfile.py holds it to the scenarios.
molecule_order := 'system marker controller on keeper account job tailscale common dev_tools vscode_server'
# Hooks lint already runs itself, so its hooks part skips them, the
# production-profile ansible-lint, ruff and tools/comments never running a second time
# (ruff-format even rewriting files). gitleaks is in it because its hook scans
# only what is staged, and CI scans the tree and the pushed commits separately.
pre_commit_skip := 'yamllint,ansible-lint,ruff-check,ruff-format,comments,gitleaks'

[arg('RECIPE', pattern='[a-z]+', help='The one task whose options to show')]
[default]
[doc('Show the tasks, or the options of one: just help <task>')]
[no-exit-message]
[positional-arguments]
[private]
[script]
help *RECIPE:
    [ "$#" -le 1 ] || { echo "error: just help shows one task's options at a time (got: [$*])" >&2; exit 1; }
    if [ "$#" -eq 1 ]; then exec {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} --usage "$1"; fi
    {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} --list --unsorted
    echo
    echo "These are the repository's own tasks. The product's command is aw: ./aw help lists its verbs."

# ------------------------------------------------------------------ develop ----
# install's one home is aw install, the launcher's install_env (§16.3): this checkout's
# Python environment from uv.lock, or yours, and git's pre-commit hook. It is started from the folder just was started
# in, as a person starts it, so that it tells another repository's python3 from this one's. Then what a developer
# alone needs: the Galaxy collections requirements.yml pins, which Molecule's scenarios and lint's Ansible parts load,
# into this checkout's own folder for them, with --no-cache: its response cache writes an empty entry before each
# request, and the retry after one that failed (a 502, a timeout) reads that entry and stops with "Missing expected
# 'results' in ansible-galaxy cache" (ansible-core 2.22), never asking Galaxy again. Both change nothing when they are
# current, so this is also the command to run after a pull, and what CI runs. --lock is aw install --lock alone.
[arg('LOCK', long='lock', value='lock', help='Update uv.lock after editing a pin in pyproject.toml, installing nothing: aw install --lock')]
[doc("aw install - the locked Python packages into your virtualenv, or this checkout's own, and the git hook - then the Galaxy collections Molecule needs")]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
install LOCK='':
    {{ guard }}
    # aw install is started where just was; STARTED_IN is empty where a test names nowhere, and bash 5.3 refuses
    # `cd ''` ("null directory"), which 5.2 took as staying put.
    [ -z {{ quote(STARTED_IN) }} ] || cd {{ quote(STARTED_IN) }}
    if [ -n "$1" ]; then exec env PYTHON={{ quote(PYTHON) }} UV={{ quote(UV) }} {{ quote(AW) }} install --lock; fi
    env PYTHON={{ quote(PYTHON) }} UV={{ quote(UV) }} {{ quote(AW) }} install
    cd {{ quote(justfile_directory()) }}
    {{ find_bin }}
    # Collections already at their pins are said here: ansible-galaxy's own "Nothing to do" for them advises --force,
    # an option of its own that just install does not take. tools/check collections asks it offline, as every task
    # that runs Ansible does, and it installs only when one is not.
    if tools/check collections "$bin" 2>/dev/null; then
      echo "The Galaxy collections are already the ones requirements.yml pins: nothing to install."
      exit 0
    fi
    exec "$bin/ansible-galaxy" collection install -r requirements.yml -p "$ANSIBLE_COLLECTIONS_PATH" --no-cache

# Every linter, in the order of their speed; the hooks last, since they can
# fix what they find - whitespace, the wiki's generated pages - and then fail.
# The first run of the hooks fetches the repositories .pre-commit-config.yaml
# names. The justfile's own formatting is checked only by the just CI pins,
# since another version may format it otherwise; lint says so when it skips.
[arg('ALL_HOOKS', long='all-hooks', value='yes', help="hooks: run every pre-commit hook, the ones lint's other parts cover too")]
[arg('PARTS', pattern='lock|yaml|ansible|python|types|comments|just|syntax|hooks', help='lock (uv.lock against pyproject.toml), yaml (yamllint --strict), ansible (ansible-lint, production profile), python (ruff check and format --check, and the import contracts over lib/claude_vm, lint-imports), types (pyrefly check: its strict preset over the new engine and the reused modules that pass, but for the files that [tool.pyrefly] in pyproject.toml exempts), comments (tools/comments: each comment of a kind a check reads, the new engine held to tests/unit/comments.json), just (just --fmt --check), syntax (--syntax-check on the plays of layer 1, playbooks/system.yml and playbooks/generalize.yml), hooks (the pre-commit hooks the others do not cover)')]
[doc('Every linter: the lock, YAML, Ansible, Python, types, comments, the justfile, playbook syntax, pre-commit hooks')]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
lint ALL_HOOKS='' *PARTS:
    {{ guard }}
    all_hooks=$1
    shift
    parts=" $* "
    runs() { [ "$parts" = "  " ] || case "$parts" in *" $1 "*) ;; *) return 1 ;; esac; }
    {{ find_bin }}
    # The parts that load the playbooks, ansible-lint among the hooks under --all-hooks: without the collections the
    # pins name they fail on a module they cannot resolve, rather than naming just install.
    if runs ansible || runs syntax || { runs hooks && [ -n "$all_hooks" ]; }; then tools/check collections "$bin"; fi
    # Drawn live, as a run in parts (tools/live), unless it is a stage of another recipe's run (live_run): its title,
    # the state its checks share, and a trap that says the run's end however it ends, so no check is exec'd. Each
    # check is a command through tools/live, which passes it through unchanged where nothing is drawn.
    if [ -z {{ quote(live_run) }} ]; then
      AGENT_WAREHOUSE_LIVE="lint${all_hooks:+ --all-hooks}${*:+ $*}"
      state={{ quote(live_state) }}
      AGENT_WAREHOUSE_LIVE_STATE=${state:+$state-lint-$$.json}
      export AGENT_WAREHOUSE_LIVE AGENT_WAREHOUSE_LIVE_STATE
      live_end() { {{ live }} end "$1" || :; }
      trap 'rc=$?; live_end "$rc"; exit "$rc"' EXIT
    fi
    plan=
    # The checks in the order they run, the line broken after "just" so that no line reads as a just command; the
    # justfile's format only where it is checked, by the just CI pins - a step listed and never run reads as a stop.
    for part in lock yaml ansible python types comments just \
      syntax hooks; do
      if [ "$part" = just ] && [ {{ quote(just_version()) }} != {{ quote(just_pin) }} ]; then continue; fi
      if runs "$part"; then plan="$plan $part"; fi
    done
    check() {
      step=$1
      shift
      {{ live }} run lint --step "$step" --plan "$plan" -- "$@"
    }
    if runs lock; then check lock env UV_PYTHON_DOWNLOADS=never {{ quote(UV) }} lock --check; fi
    if runs yaml; then check yaml "$bin/yamllint" --strict .; fi
    if runs ansible; then check ansible "$bin/ansible-lint"; fi
    if runs python; then
      check python "$bin/ruff" check .
      check python "$bin/ruff" format --check .
      check python env PYTHONPATH=lib "$bin/lint-imports" --no-cache
    fi
    if runs types; then check types "$bin/pyrefly" check --config pyproject.toml --python-interpreter-path "$bin/python"; fi
    if runs comments; then check comments "$bin/python" -I tools/comments; fi
    if runs just; then
      if [ {{ quote(just_version()) }} = {{ quote(just_pin) }} ]; then
        check just {{ quote(just_executable()) }} --justfile {{ quote(justfile()) }} --fmt --check
      else
        echo "just: not checked: the justfile's format is checked only by just {{ just_pin }}, the one CI runs, and this is {{ just_version() }}"
      fi
    fi
    if runs syntax; then
      # One check over layer 1's plays, the system play and the generalise play, each said as it starts: the first that
      # fails ends it.
      check syntax bash -c 'for pb in playbooks/*.yml; do echo "== $pb"; "$1/ansible-playbook" --syntax-check "$pb" || exit; done' syntax "$bin"
    fi
    if runs hooks; then
      absbin=$(cd "$bin" && pwd -P)
      SKIP={{ quote(pre_commit_skip) }}
      [ -z "$all_hooks" ] || SKIP=
      check hooks env SKIP="$SKIP" PATH="$absbin:$PATH" "$bin/pre-commit" run --all-files
    fi

# Molecule resolves ansible-playbook from PATH (and only appends the
# environment), so the environment's bin must come first or a system-wide
# Ansible would be used instead of the pinned one. One entry point for every
# test, so CI runs exactly what a developer runs.
#
# Without parts this is the local quality gate: lint first, which includes
# pre-commit's hooks, so a local pass covers the hooks CI runs too. Not a full
# superset of CI: CI also runs a gitleaks scan over the working tree and the
# commits a push brings in, which a local `just test` cannot reproduce from the
# index alone. The Molecule scenarios each run a Docker container and build
# images into one small disk, so they run one after another - but with --jobs,
# for a machine with the room, which runs them that many at a time
# (tools/molecule-lanes): every scenario took 28 minutes one after another and
# 7.5 four at a time on an 8-core runner.
[arg('SHORT', long='short', value='yes', help="The short set, for a change that touches no file of main's but CLAUDE.md, .claude/rules/, docs/ and zensical.toml, and adds none to a folder Ansible reads whole, any other refused naming the file (tools/check short): lint, the engine's tests and the other tests that read the tree (tests/unit/conftest.py's TREE), in minutes where unit takes half an hour; a set of its own, with no part or other option")]
[arg('JOBS', long='jobs', pattern='[1-9]?', help="Run the Molecule scenarios this many at a time, the longest first, each one's whole output in a log of its own and a line as each ends; one at a time without it, as their images share one disk (just test molecule --jobs 4)")]
[arg('ROLES', long='role', pattern='[a-z_,]*', help="Only these roles' scenarios, comma-separated: on its own it means the role part (just test --role common,tailscale)")]
[arg('SHARD', long='shard', pattern='([1-9][0-9]*/[1-9][0-9]*)?', help='Only the I-th of N shards of the unit tests, or of the engine part alone, each group of tests whole, as CI splits them: on its own it means the unit part (just test unit --shard 2/3, just test engine --shard 1/2)')]
[arg('PARTS', pattern='unit|engine|molecule|role|system|marker|keeper|account|job|controller|on', help="unit (pytest over tests/unit/, a worker per CPU, no network), engine (only the new engine's tests, tests/unit/test_aw_*.py and the add-on's test_control_*.py, which unit runs too: a quarter of an hour, no Docker), molecule (every Molecule scenario: role, system, marker, keeper, account, job, controller, on), role (the roles' own scenarios), system (the new engine's system play, playbooks/system.yml, converged in a Docker container by its layer-1 child), marker (the new engine's adoption marker, its helper's verbs run as root in a Docker container), keeper (the add-on's keeper of Claude's sign-in in a transient unit, its helper's verbs run as root in a Docker container that boots systemd), job (the add-on's job unit, two jobs started by the service's starter in a Docker container that boots systemd), controller (the add-on's controller role, converged in a Docker container that boots systemd, its units, sshd and updater checked live), on (aw control --on run whole at a pseudo-terminal from a Docker container standing in for the computer, the controller installed on another and three adopted machines handed over to it, one of them off and one refusing the controller's login, both finished by the run again)")]
[doc('Lint, then every test: unit and Molecule (the local quality gate)')]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
test ROLES='' SHARD='' JOBS='' SHORT='' *PARTS:
    {{ guard }}
    roles=$1 shard=$2 jobs=$3 short=$4
    shift 4
    # The words as typed, for the run's title: --role, --shard and --short below stand for the parts they choose.
    asked=$*
    if [ -n "$short" ]; then
      [ "$#" -eq 0 ] && [ -z "$roles$shard$jobs" ] || { echo "error: --short is a set of its own, with no part or other option: just test --short" >&2; exit 1; }
      set -- short
    fi
    if [ -n "$shard" ]; then
      [ "${shard%/*}" -le "${shard#*/}" ] || { echo "error: --shard takes I/N with I no more than N (got: [$shard])" >&2; exit 1; }
      [ -z "$roles" ] || { echo "error: --shard splits the unit tests and --role narrows the role scenarios: one at a time" >&2; exit 1; }
      for part in "$@"; do
        case "$part" in
        unit | engine) ;;
        *) echo "error: --shard splits the unit tests, which $part is not: just test unit --shard $shard" >&2; exit 1 ;;
        esac
      done
      [ "$#" -gt 0 ] || set -- unit
    fi
    if [ -n "$roles" ]; then
      case ",$roles," in *,,*) echo "error: --role names roles separated by single commas (got: [$roles])" >&2; exit 1 ;; esac
      for role in $(printf %s "$roles" | tr , ' '); do
        case " {{ scenario_roles }} " in
        *" $role "*) ;;
        *) echo "error: --role may name only {{ replace(scenario_roles, ' ', ', ') }} (got: [$roles])" >&2; exit 1 ;;
        esac
      done
      for part in "$@"; do
        [ "$part" = role ] || { echo "error: --role narrows the role scenarios, which $part does not run: just test --role $roles" >&2; exit 1; }
      done
      set -- role
    fi
    if [ "$#" -eq 0 ]; then name=test lint=yes; set -- unit role system marker keeper account job controller on; else name="test-$(IFS=-; printf %s "$*")" lint=; fi
    # The short set lints first, as the gate does.
    [ -z "$short" ] || lint=yes
    parts=" $* "
    case "$parts" in *" molecule "*) parts="$parts role system marker keeper account job controller on " ;; esac
    runs() { case "$parts" in *" $1 "*) ;; *) return 1 ;; esac; }
    if [ -n "$jobs" ] && ! runs role && ! runs system && ! runs marker && ! runs keeper && ! runs account && ! runs job && ! runs controller && ! runs on; then
      echo "error: --jobs runs Molecule scenarios side by side, and unit has none: just test molecule --jobs $jobs" >&2
      exit 1
    fi
    # The short set holds only a change that touches no file of main's but CLAUDE.md, .claude/rules/, docs/ and
    # zensical.toml, and adds none to a folder Ansible reads whole: base-first, the integration branch the new
    # engine is built on, against main (docs/architecture/testing.md §11.1).
    if runs short; then tools/check short base-first main; fi
    # The scenarios --jobs runs side by side, the longest first: the parts' own, where that is more than one.
    lanes=
    if [ "${jobs:-1}" -gt 1 ]; then
      chosen={{ quote(scenario_roles) }}
      [ -z "$roles" ] || chosen=$(printf %s "$roles" | tr , ' ')
      for scenario in {{ molecule_order }}; do
        case "$scenario" in
        system) part=system ;;
        marker) part=marker ;;
        keeper) part=keeper ;;
        account) part=account ;;
        job) part=job ;;
        controller) part=controller ;;
        on) part=on ;;
        *) part=role; case " $chosen " in *" $scenario "*) ;; *) continue ;; esac ;;
        esac
        if runs "$part"; then lanes="$lanes $scenario"; fi
      done
      # shellcheck disable=SC2086 # the scenarios' names, one word each
      set -- $lanes
      [ "$#" -gt 1 ] || lanes=
    fi
    {{ find_bin }}
    tools/check collections "$bin"
    absbin=$(cd "$bin" && pwd -P)
    # The roles' parts run in their directories: every tool, and tools/live's Python, by its absolute path.
    bin=$absbin
    # Drawn live, as a run in parts (tools/live), unless it is a stage of another recipe's run (live_run): its title,
    # the state its parts share, the stages it will run, and a trap that says the run's end however it ends, so no
    # part is exec'd. Each part is a command through tools/live, which passes it through as it ran before - logged
    # under the run's name - where nothing is drawn; lint draws into the run as its first stage.
    if [ -z {{ quote(live_run) }} ]; then
      stages=
      [ -z "$lint" ] || stages=lint
      for part in unit engine short role system marker keeper account job controller on; do
        if runs "$part" && { [ -z "$lanes" ] || [ "$part" = unit ] || [ "$part" = engine ]; }; then stages="$stages $part"; fi
      done
      [ -z "$lanes" ] || stages="$stages molecule"
      AGENT_WAREHOUSE_LIVE="test${roles:+ --role $roles}${shard:+ --shard $shard}${short:+ --short}${asked:+ $asked}"
      state={{ quote(live_state) }}
      AGENT_WAREHOUSE_LIVE_STATE=${state:+$state-test-$$.json}
      AGENT_WAREHOUSE_LIVE_STAGES=$stages
      export AGENT_WAREHOUSE_LIVE AGENT_WAREHOUSE_LIVE_STATE AGENT_WAREHOUSE_LIVE_STAGES
      live_end() { {{ live }} --log="$name" end "$1" || :; }
      trap 'rc=$?; live_end "$rc"; exit "$rc"' EXIT
    fi
    part() { {{ live }} --log="$name" run "$@"; }
    [ -z "$lint" ] || {{ self }} live_run=test lint
    # A worker per CPU, the tests that share a fixture's run kept on one (tests/unit/conftest.py); tests/unit
    # named, so that conftest.py, which adds --shard, is read before the options are.
    if runs unit; then
      part unit --read pytest -- "$bin/pytest" -p live_pytest tests/unit -n auto --dist loadgroup ${shard:+--shard "$shard"}
    fi
    # The new engine's tests alone, those conftest.py marks engine: tests/unit/test_aw_*.py and test_control_*.py.
    if runs engine; then
      part engine --read pytest -- "$bin/pytest" -p live_pytest tests/unit -m engine -n auto --dist loadgroup ${shard:+--shard "$shard"}
    fi
    # The short set, after lint: the engine's tests and the others that read the tree (conftest.py's TREE), one run.
    if runs short; then
      part short --read pytest -- "$bin/pytest" -p live_pytest tests/unit -m 'engine or tree' -n auto --dist loadgroup
    fi
    if [ -n "$lanes" ]; then
      # shellcheck disable=SC2086 # the scenarios' names, one word each
      part molecule --read plain -- {{ quote(justfile_directory() / 'tools/molecule-lanes') }} "$jobs" "$absbin" \
        {{ quote(if LOG_DIR == '' { '' } else { absolute_path(LOG_DIR) }) }} {{ quote(stamp) }} $lanes
      exit
    fi
    if runs role; then
      list={{ quote(scenario_roles) }}
      [ -z "$roles" ] || list=$(printf %s "$roles" | tr , ' ')
      # Each role's scenario says which it is first, as a line of its own output: on the screen as it runs where it is
      # passed through, in the log beside the row that names it where it is drawn.
      for role in $list; do
        (cd "roles/$role" && part role --step "$role" --read molecule -- bash -c 'echo "===== molecule: $1" && shift && exec "$@"' \
          molecule "$role" env PATH="$absbin:$PATH" "$absbin/molecule" test)
      done
    fi
    if runs system; then
      part system --step system --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s system
    fi
    if runs marker; then
      part marker --step marker --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s marker
    fi
    if runs keeper; then
      part keeper --step keeper --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s keeper
    fi
    if runs account; then
      part account --step account --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s account
    fi
    if runs job; then
      part job --step job --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s job
    fi
    if runs controller; then
      part controller --step controller --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s controller
    fi
    if runs on; then
      part on --step on --read molecule -- env PATH="$absbin:$PATH" "$absbin/molecule" test -s on
    fi

# The controller's protocols, model-checked whole with TLC (tools/formal.py):
# the control VM's update against the jobs it runs (tests/formal/ControlUpdate.tla,
# the invariants together over two jobs and each property over time alone over
# one, with systemd's late start and without; the verify skill is
# .claude/skills/verify-control-update/SKILL.md), and who may change the fleet's
# machines through the hand-over, the take, the export, the retire, the
# take-over and the re-key (tests/formal/FleetOwnership.tla, two VMs and an
# adopted machine; .claude/skills/verify-fleet-ownership/SKILL.md). Java and
# TLC are fetched at their pins, each held to its SHA256, into this checkout's
# folder outside it (tools/env-run --data); Linux alone, so it runs on a lane
# or in a container.
[arg('NAMES', pattern='[A-Za-z0-9-]+', help='Only these properties, of either model (just formal NoStartAcrossSwitch OneParty), or with --breaks only these breaks (just formal --breaks o2-reverted finding-32-reverted)')]
[arg('BREAKS', long='breaks', value='yes', help='Run the planted breaks instead, each a copy of a model changed as a change to the code would change it: each must fail its property')]
[doc("Model-check the control VM's update and the fleet's ownership with TLC, each counterexample told in the code's words")]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
formal BREAKS='' *NAMES:
    {{ guard }}
    breaks=$1
    shift
    {{ find_bin }}
    exec "$bin/python" tools/formal.py ${breaks:+--breaks} "$@"

# The wiki in docs/ (docs/development/docs.md). Its reference pages are
# generated from the files they describe - aw's verbs from its one table, and
# this justfile's tasks through `just --json` - and tests/unit/test_docs.py, part
# of `just test unit`, fails when one is out of date or a link is broken.
[arg('PART', pattern='serve|build', help='serve (the wiki as a site at http://127.0.0.1:8000, rebuilt as you save) or build (the site in site/, failing on a broken link or anchor)')]
[doc("Regenerate the wiki's reference pages from the files they describe")]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
docs *PART:
    {{ guard }}
    [ "$#" -le 1 ] || { echo "error: just docs takes one part, serve or build (got: [$*])" >&2; exit 1; }
    {{ find_bin }}
    case "${1:-}" in
    serve) exec "$bin/zensical" serve -a 127.0.0.1:8000 ;;
    build) exec "$bin/zensical" build --strict --clean ;;
    *)
      export JUST={{ quote(just_executable()) }}
      exec "$bin/python" tools/docs.py ;;
    esac

# The Vagrantfile's Ansible provisioner runs the ansible-playbook it is given
# here, the environment's, rather than the first one on PATH.
[arg('PART', pattern='destroy', help='destroy: destroy the Vagrant test VM')]
[doc('End-to-end test of the system play (playbooks/system.yml) on a VirtualBox VM')]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
vagrant *PART:
    {{ guard }}
    [ "$#" -le 1 ] || { echo "error: just vagrant takes one part, destroy (got: [$*])" >&2; exit 1; }
    if [ "${1:-}" = destroy ]; then exec vagrant destroy -f; fi
    {{ find_bin }}
    tools/check collections "$bin"
    export ANSIBLE_PLAYBOOK="$bin/ansible-playbook"
    exec {{ run_logged }} vagrant vagrant up --provision

# What can be made again, and nothing else (docs/architecture/engine/8-runs.md §16.8): never the vault's key file,
# client.yml or the fleet's folder, each path named, never a pattern that could reach them. With no part, the fleet's
# state folder first (tools/clean_state.py: its ended jobs and its status cache, under the fleet's lock, so that a run
# that lives refuses the whole of it, and its locks kept), then the run logs and the caches. The run logs are only
# files named the way tools/run-logged names its logs, and only in LOG_DIR.
[arg('PART', pattern='logs|env', help="logs: delete only the run logs in LOG_DIR; env: delete only this checkout's own environment, collections and the TLA+ tools just formal fetched, which just install and just formal make again")]
[doc("Remove what can be made again: the fleet's ended jobs and status cache, the run logs, the caches and the built site (never the vault's key, client.yml, the fleet's folder or your Python environment)")]
[group('develop')]
[no-exit-message]
[positional-arguments]
[script]
clean *PART:
    {{ guard }}
    [ "$#" -le 1 ] || { echo "error: just clean takes one part, logs or env (got: [$*])" >&2; exit 1; }
    part=${1:-}
    if [ "$part" = env ]; then
      # Only this checkout's own folder outside it, as tools/env-run names it, and its name through 1.x if one is
      # left: never a virtualenv of yours.
      data=$(tools/env-run --data)
      legacy=$(tools/env-run --legacy-data)
      case "$data" in */agent-warehouse/checkouts/?*) ;; *) echo "error: not this checkout's own folder: [$data]" >&2; exit 1 ;; esac
      case "$legacy" in */claude-on-proxmox/checkouts/?*) ;; *) echo "error: not this checkout's own folder: [$legacy]" >&2; exit 1 ;; esac
      if [ -d "$legacy" ]; then
        rm -rf "$legacy"
        echo "Deleted this checkout's own folder by its name through 1.x, $legacy."
      fi
      if [ -d "$data" ]; then
        rm -rf "$data"
        echo "Deleted this checkout's own environment, collections and TLA+ tools, $data. just install and just formal make them again."
      else
        echo "This checkout has no environment of its own, in $data."
      fi
      exit 0
    fi
    if [ -z "$part" ]; then
      # The environment's Python cleans the state folder; with none yet, the rest is cleaned all the same.
      started=$(tools/check started {{ quote(STARTED_IN) }})
      bin={{ quote(BIN) }}
      [ -n "$bin" ] || bin=$(PYTHON={{ quote(PYTHON) }} tools/env-run --started="$started" --bin) || bin=
      if [ -n "$bin" ]; then
        "$bin/python" -I tools/clean_state.py
      else
        echo "warning: no Python environment yet, so the fleet's state folder is left as it is: just install, then just clean" >&2
      fi
    fi
    dir={{ quote(LOG_DIR) }}
    if [ -n "$dir" ]; then
      set -- "$dir"/[0-9]*-*.log
      if [ -e "$1" ]; then
        rm -f "$@"
        echo "Deleted $# run log(s) from $dir."
      else
        echo "No run logs in $dir."
      fi
      rmdir "$dir" 2>/dev/null || true
    fi
    if [ "$part" != logs ]; then
      rm -rf .cache .pytest_cache .ruff_cache .ansible .molecule site
      # Never inside a fleet's home, a checkout's .aw, at any depth: another worktree's among them.
      find . -name .aw -prune -o -name __pycache__ -type d -prune -exec rm -rf {} +
    fi
