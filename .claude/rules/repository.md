---
paths:
  - "/justfile"
  - "tools/**"
  - ".github/**"
  - "/.pre-commit-config.yaml"
  - "/.gitleaks.toml"
  - "/pyproject.toml"
  - "/requirements.yml"
  - "/aw"
  - "lib/claude_vm/cli/install.py"
  - "tests/unit/test_{justfile,ci,galaxy_install}.py"
  - "tests/unit/test_aw_install*.py"
---

The repository's own tasks, the toolchain and CI. `CLAUDE.md`'s head (the tooling, the tasks) holds here too.

**How every task runs.** Read the justfile's header and
[§15.3](../../docs/architecture/decisions.md#153-the-command-line-is-just-not-make) before editing a task. No
task runs a verb of `aw`'s but `install`, whose one home is `aw install` (the launcher's `install_env`): `just install`
runs it, then the Galaxy collections. `just` with no word lists the tasks alone and names `aw`.

- A task is a bash script with no dependencies (`JUST_NO_DEPS` or `--no-deps` would skip one). Its first line
  is the checkout guard (`tools/check checkout`: just looks for a justfile upward, so started in a worktree under
  `.claude/worktrees/` it would run the main checkout's; refused by folder identity, `-ef`, never by name, and only
  inside this checkout's folder); then its own rules with their messages; then what it needs (`tools/env-run --bin`,
  and `tools/check collections` before Ansible); then the work, its last command `exec`'d, but in a task drawn in
  parts.
- No assignment starts a program: just evaluates what a task uses before any line runs, so it would start
  before a refusal.
- Bash, not sh, and only what macOS's bash 3.2 has: no arrays, since `"${a[@]}"` of an empty one is fatal there
  under `-u`, which every script has; a variable that may be unset is read as `${VAR:-}`.
- A task that includes another's work runs it as `{{ self }} <task>`, which passes on every setting (a recursive
  just begins without the command line's `BIN=`), and as `{{ self }} live_run=<its name> <task>` to make it a stage
  of its own run, as `test` runs `lint`. `BIN`, `AW` and `STARTED_IN` are read from the command line alone: a variable
  of the same name some other tool exports changes nothing.
- A task drawn in parts (`lint`, `test`) exports its title and its state's path (`live_state`), sets
  `trap 'rc=$?; live_end "$rc"; exit "$rc"' EXIT` only when `live_run` is empty - an end that fails changes no
  exit status - and runs each command as `{{ live }} run <stage> --step <label> -- …`.
- `test_justfile.py` runs every task against stand-ins, under `/bin/bash` on macOS.

## Things that have bitten this repo

- **uv writes the environment's path, as it was given, into every command it installs**, and a sync that finds every
  package current rewrites none: synced through a `.venv` link, 31 commands started their Python by that link.
  `aw install` runs `tools/stale_scripts.py` first and reinstalls each locked package whose command names a Python outside
  the environment's `bin`, compared as spelled, never resolved, then `--check`s that none is left
  ([Toolchain](../../docs/architecture/toolchain.md)). `test_aw_install_checkout.py` holds it.
- **`gitleaks --staged` scans the index**, which equals HEAD in a CI checkout: nothing. CI scans the tree and the
  commits a push or pull request brings, both scoped by `.gitleaks.toml`: the tree alone misses a secret committed and
  then deleted, which stays in the published history. gitleaks exits 0 when git cannot read a range, so the workflow
  checks the range with `git` first, and its `git` mode reads no commit message, so the messages go to its `stdin` under
  the session rules ([Secret scanning](../../docs/architecture/security-model.md#secret-scanning)). `test_ci.py`'s
  `test_the_commit_scan_fails_when_git_cannot_read_the_messages` and the commit scan's tests beside it.
- **ansible-galaxy's response cache turns one failed request into a failed install.** It writes an empty entry
  before each request, and the retry after a 502 or a timeout reads it and stops with `Missing expected 'results' in
  ansible-galaxy cache`, never asking Galaxy again. `just install` runs it with `--no-cache`
  ([Toolchain](../../docs/architecture/toolchain.md)); `tests/unit/test_galaxy_install.py` runs it against a stand-in Galaxy
  that fails once.
