# 12. CI

`.github/workflows/ci.yml`, on push to `main`/`master`, on every pull request, and weekly
(`17 6 * * 1`).

A pull request from a branch whose name starts with `stack/` onto another such branch - the area stack's above its
lowest, each a draft on the one below it, its tree a part of the tree the pull request from `base-first` carries
whole - runs no job, `CI result` included: that pull request's run is a batch's whole run, and ten of the stack's
opened at once held the account's runners for over half an hour. Every job's `if:` is the gate
`!(startsWith(github.head_ref, 'stack/') && startsWith(github.base_ref, 'stack/') && github.event.pull_request.head.repo.full_name == github.repository)`,
joined after its own condition where it has one (`tests/unit/test_ci.py` holds each job to it, and reads each job's
condition for a pull request from `stack/` onto `stack/`, one from `base-first`, one from a `stack/` branch onto `main`, one from another branch onto a
`stack/` one, a fork's from `stack/` onto `stack/`, a push, the weekly run and a manual run). It reads both branches: a pull request to `main` from a
branch named `stack/...`, a fork's too, runs every job, since `CI result` is `main`'s required check and GitHub
counts a skipped one as passed; so does the stack's lowest, on `main`, were it ever pushed again. And it reads where the head
is: a fork's pull request is never skipped, since a fork's `stack/` onto a `stack/` branch, its base changed to `main`
afterwards, starts no run (a change of base is `edited`, which `pull_request` does not take by default), and its
skipped `CI result` would stand as passed. `types:` is not widened for it: only the owner can push a `stack/` branch
of the repository's own, and the owner may merge past the check anyway. It cannot be a
filter under `on:`: `pull_request`'s `branches` and `branches-ignore` name the base branch alone.
`github.head_ref` and `github.base_ref` are a pull request's branches and empty for every other event, so a push,
the weekly run and a manual run run every job as before. The
labelling workflow runs on a pull request's opening, editing and reopening alone, never on a push to it, the docs
and release workflows on no pull request, and the engine's tries only after a run that failed, so a push to the stack takes no runner
for any of them.

| Job | Contents |
|---|---|
| `lint` | tracked-file guard → `just lint` (the linters, `--syntax-check`, then the pre-commit hooks they do not cover: private-key detection, the large-file check and the whitespace hooks) → gitleaks in `dir` mode → gitleaks in `git` mode over the commits the push or pull request brings in (full clone, `fetch-depth: 0`), and over their messages on its `stdin` under the session rules |
| `unit` | `Unit tests (1/6)` … `(6/6)`: `just test unit --shard <n>/6`, its 6 the matrix's size (`strategy.job-total`), four workers each (`PYTEST_XDIST_AUTO_NUM_WORKERS`, so it never depends on psutil). The tests that share a fixture's run stay together in one shard; the shards are balanced by `tests/unit/durations.json` (`tools/unit_durations.py` writes it from each shard's JUnit report, recorded as CI runs them), a test it lacks counting as the mean. 7.3–9 minutes for the slowest of four shards on hosted runners while a module's tests that shared a fixture ran on one worker (2026-11), against 44 for the whole suite one test at a time; grouped by run and in six, the slowest shard took 188 s on a homelab runner pinned to four CPUs, where the slowest of the old four took 330 s |
| `unit-oldest` | `Unit tests on Python 3.13 (1/6)`: the first shard again, on the oldest Python the project takes (`pyproject.toml`'s `requires-python`; the setup action's `python-version`), where every other job but the engine's runs on the action's default, 3.14, the checkout's own environment's: what only a newer Python has fails here (`tests/unit/test_ci.py` holds the version to the floor and the shard to the `unit` job's count) |
| `engine` | `Engine tests (<system>, Python <version>, <half>/2)`: `just test engine --shard <half>/2`, the engine's tests (`tests/unit/test_aw_*.py` and the add-on's `test_control_*.py`, marked `engine`), on a hosted macOS runner, `macos-26` (arm64), on Python 3.13 and 3.14 - the floor and the setup action's default - and on `ubuntu-latest` on 3.13, each in two halves: six jobs, none stopping another. Ubuntu on 3.14 is not among them: the `unit` shards run the same tests on that system and Python. Whole, a row was the run's longest job, 33 to 38 minutes on macOS. The one place macOS runs the suite: a throwaway machine, never a developer's Mac. Its runner is named by its version, never `macos-latest`, which GitHub moves under a workflow, so a new macOS is a change made here; and it installs nothing but what the setup action and `just install` do. A test that cannot run on one system is skipped there by a mark that says why. On Linux it pulls `python:3.10-slim` first, the guest helper's floor, so that `tests/unit/test_aw_guest_helper.py`'s run of the helper on it runs there and is not skipped (the test runs the image with no network and never pulls it); macOS's runner has no docker, and the test skips there and says so. On macOS the first half also runs `tests/unit/test_processes.py` (`tools/env-run pytest`), the tests of `proc.py`, which ends every run of `aw`'s and is no engine file's: the `unit` shards run it on Ubuntu alone (`tests/unit/test_ci.py` holds the three rows, their halves, the one left out to what the `unit` shards run, the pinned runner, the pull and the processes' step). A half GitHub finds no runner for is run again, at most twice, by `.github/workflows/tries.yml` below. Since 2026-12-21 GitHub's hosted macOS arm64 runners have been short (its annotation: "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times"): a half asked for one at its job's start, again about five and ten minutes later, and was cancelled with no step run about 15 minutes after the run began ("The job was not acquired by Runner of type hosted even after multiple attempts"), in 78 of 132 macOS halves over 33 runs of the pull request from `base-next`, 2026-12-21 to 2026-12-24, which left 3 of those runs with every half run. That is GitHub's capacity, as its annotation says, not this workflow's: GitHub documents no queue limit for its hosted runners, the run asks for 4 macOS jobs where the account may run 5 at once, and in all but one of those runs no other run of the repository's asked for one. |
| `dependency-review` | PRs only, fails on moderate severity |
| `molecule` | matrix over the four roles with a scenario of their own, the justfile's `scenario_roles` (`common`, `vscode_server`, `dev_tools`, `tailscale`), `just test --role <role>`, from the start of the run: behind `lint` a run took the unit suite's time plus the slowest scenario's |
| `system` | matrix over the system layer's scenario, `system`, `just test system`, and the adoption marker's, `marker`, `just test marker` ([§11.3](testing.md#113-the-playbook-scenario--just-test-system)), from the start of the run too; the `configure` and `provision` scenarios' jobs went with K24 |
| `debian` | the `tailscale` and `vscode_server` scenarios again, each with `MOLECULE_IMAGE` set to Debian 12's image, pinned by digest: the VPN's and the editors' roles stand on their own on Debian as well as Ubuntu (`tests/unit/test_ci.py` holds the job) |
| `browser` | `Browser (the page at every width)`: the controller's page in a real Chromium, `tests/browser/`: after the setup action, the `browser` dependency group synced into the job's environment beside the `control` group (`uv sync --locked --inexact`), Playwright's own Chromium with the system libraries it needs (`playwright install --with-deps --only-shell chromium`), then `pytest tests/browser --shots "$RUNNER_TEMP/shots"`: the passkey ceremonies with Chromium's virtual authenticator, the phone rules at 360, 384, 402 and 767 px, the tablet's rail at 768 and 1023 px and the computer's sidebar at 1024, 1280 and 1440 px, More's sheet by the keyboard and its Sign out, Show commands kept over a reload, a run's stream after a sleep, the installed page and its offline page, and axe-core's checks at 360, 768 and 1280 px. Every screen's full-page shots, at 390×844, 820×1180, 1280×800 and 1440×900, light and dark, are uploaded as the artifact `shots` (`actions/upload-artifact` at the trials job's pin), kept 7 days, whatever the tests did: for people's eyes, never asserted ([Testing § the browser job](../development/testing.md#the-browser-job)) |
| `formal` | `Formal (the controller's protocols)`: `just formal`, then `just formal --breaks`, on `ubuntu-latest`: TLC over `tests/formal/ControlUpdate.tla`, every property with systemd's late start and without, and over `tests/formal/FleetOwnership.tla`, every property under its setting of the control VM's stop, then each planted break must fail its property ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)). Its step after the setup action, which it always runs, decides: a push, the weekly run and a manual run always run the check; a pull request runs it only where it changes, from its merge base with the base (a full clone, `fetch-depth: 0`), what TLC and its runner read - the models, `tools/formal.py` - or the quote tests and their kit (`tests/unit/formal_kit.py`), the justfile or `ci.yml`, or a file a model quotes, and where the base or the head is not in the clone. The quoted files are the models' own `code:` and `block:` comments, read by the function the quote tests read them through and printed by `tools/formal.py --covers` through `tools/env-run`, from the checkout (the pull request's head merged onto its base, so a file the base came to quote after the branch point counts too): `tests/unit/test_control_update_model.py` and `tests/unit/test_fleet_ownership_model.py`, in every unit run, see a quoted line gone, and this job a change in what the code around it does. Otherwise the TLA+ tools' cache and both commands are skipped and the job passes, its cost the setup's, so `CI result` takes it as any other job, under the one gate alone, never a job-level filter. The files `tools/formal.py` fetches, TLC and its Java, are cached (`actions/cache`) under a key made of its SHA256 pins, and held to them again wherever they are used (`tests/unit/test_ci.py` holds the steps, the paths and the key, and runs the first step on a scratch repository's pull requests) |
| `canary` | schedule/dispatch only: checks that the cloud image URL, `proxmox_template_image_url`'s default in `lib/claude_vm/fleet/registry.py`, still answers and that Ubuntu's `SHA256SUMS` still lists it, then runs `system` against the **unpinned** Ubuntu container image (`MOLECULE_IMAGE=...:latest`); allowed to fail — that failure is the notification |
| `trials` | `Trials of the runs layer (<system>)`: by hand alone, a manual run with its input `trials` set (`gh workflow run ci.yml --ref <branch> -f trials=true`; a manual run without it, the schedule, a push and a pull request skip it). `tests/unit/test_aw_trials.py` with `--trials`, on `ubuntu-latest` and on the engine job's macOS runner, `macos-26`, neither stopping the other: the runs layer as built, with real children - an `ansible-playbook` mid-task with its events on a pipe, an `sshd` of the test's own on loopback with a real `ssh`, a held child and a forward against it, the kernel's locks taken by several processes - each trial writing what it found as JSON into `$RUNNER_TEMP/trials`, kept as the artifact `trials-<system>` whatever the trials did. Its findings are experiments 37, 39 and 40's ([Testing](../development/testing.md#the-trials-of-the-runs-layer)); outside the gate, so a trial that fails fails nothing else (`tests/unit/test_ci.py` holds when it runs, the two systems and the artifact) |
| `result` | `CI result`: `needs` every job but the canary and the trials, `if: always()` joined with the gate, and fails unless each one succeeded or was skipped, but for the `engine` job, a cancel of whose halves may be GitHub's want of a runner: its first step reads the run's jobs through GitHub's API (`gh api`, the run's token given `actions: read` alone, which reads every run of the repository's and writes nothing), the run's latest attempt's, in which a re-run's job has taken the place of the one before it, and holds each of the engine's halves, every one the matrix makes (`HALVES`, its count, which `tests/unit/test_ci.py` holds to the matrix's size), to have run and passed. A half cancelled with no step run got no runner. A macOS half with no runner passes it, named in the run's summary and as a warning with the run's attempt, since none of its tests ran (the owner's word of 2026-12-24, "Name it, don't fail"); an Ubuntu half with no runner fails it, named as an error. So do a half that ran and failed or was cancelled at its limit, one that ended with no step but not cancelled (it did not start, named as an error with its end), a reading short of a half, and, in a cancelled run (`cancelled()`), a half no runner took, named as cancelled with the run, never as GitHub's want of a runner. The one check branch protection requires: a job added to the gate, or a matrix entry, is held to it without a settings change, and jobs can be split or renamed under it. Required alone it would fail open for a job left out of its `needs` or allowed to fail, so `tests/unit/test_ci.py` holds `needs` to every job but the canary and the trials, `if: always()` with the gate, no `continue-on-error`, and runs its script on what GitHub hands it |

`.github/actions/setup` is a composite action installing Python - its `python-version` input, by default 3.14, the
launcher `aw`'s `managed_python` (`tests/unit/test_justfile.py`'s `test_the_managed_python_is_one_version` holds the
two to one) - and uv (at the version `uv.lock` pins), making a virtualenv first on `PATH` (`activate-environment`), installing
`just` from upstream's archive for the runner's system - x86_64 Linux's or arm64 macOS's, each checked against its own
SHA256 beside the one version (`JUST_SHA256`, `JUST_SHA256_MACOS`), and refusing a runner of any other system before
it downloads anything - restoring the uv and Galaxy caches, and running `just install` - `aw install`, then the collections - which installs into
that virtualenv as into any of a user's. The step compares the archive's digest with its pin itself, as a string, the
digest `shasum -a 256`'s (Perl's, on both runners): no checker's reading of a line decides, and no runner's
`sha256sum` is asked, since Apple's, on macOS 26, passes a line it cannot read (an empty pin, or one a digit short)
with exit 0. The Galaxy cache holds the
checkout's own collections folder (`tools/env-run --collections`), and its key hashes
`requirements.yml`, which is only correct because those versions are exact. With `install: "false"` it stops
after Python and uv: the docs workflow takes them from it, so their pins are written once. Every checkout, in every
workflow, is `persist-credentials: false`: `actions/checkout` otherwise leaves the job's token where git finds it for
the rest of the job - a config file under the runner's temp that the checkout's `.git/config` includes - and every
later step, and whatever a test, a hook or a dependency runs, could read it there. No step pushes, and the one that
fetches, `release.yml`'s of the tag pushed, needs no token for a public repository (`tests/unit/test_ci.py` holds
every checkout to it). Third-party actions are
pinned to commit SHAs, and Dependabot updates them along with the uv lock every week, the workflows' and the
setup action's in one entry grouped by action, so an action used in both moves in both in one pull request. Each of its pull
requests asks the repository's owner for a review through `.github/CODEOWNERS`, which names the files
those updates change; `dependabot.yml` has no `reviewers` option any more. Locally, `pre-commit` runs the same linters from the
virtualenv.

The weekly run is a canary. Most of what this project installs lives outside the repository - the
Ubuntu cloud image, the Docker, NodeSource and GitHub CLI apt repositories, the Claude Code installer,
the uv release and, where it is turned on, the Rust toolchain - and any of it can break without a commit here. (The Galaxy
collections are pinned to exact versions, so they cannot.) The Molecule scenarios never fetch the real
cloud image, which is why the canary checks its URL and checksum list. The unpinned-image job never runs
on a push or a pull request: its failure is how you learn the current Ubuntu image no longer works before
you bump the digest.

Bump it after a green canary, so the gate tests the image the canary last passed rather than one that ages
until something breaks: an old image makes every scenario that runs `common` upgrade what it ships, 23
seconds of `configure`'s converge against 2 on a current one. The digest is the image index's, as
`docker buildx imagetools inspect geerlingguy/docker-ubuntu2404-ansible:latest` prints it, and it goes in
every scenario's `molecule.yml`, since each names its own platforms (Molecule replaces a list rather than
merging it, so `.config/molecule/config.yml` names none, and its comment keeps the date of the digest);
`tests/unit/test_ci.py` fails while any of them differs.

The gitleaks scans, and what they cannot see, are in [Secret scanning](security-model.md#secret-scanning).
A secret they find has already been pushed and is public: revoke it rather than only rewriting history.

**No job uses a secret**, so the full suite runs on pull requests from forks. Keep it that way.
`just test` runs everything the CI gate runs locally, the pre-commit hooks included, but it is not a strict
superset: CI also scans the working tree and the commits a push brings in with gitleaks, which a
local run cannot reproduce from the git index alone.

Pushing a `v*` tag runs `.github/workflows/release.yml`. It refuses a tag that is not an annotated
`vMAJOR.MINOR.PATCH` (Semantic Versioning, a hyphen making a prerelease) on a commit of `main`, signed by a key
`release_signers` names at that commit (its last armoured block an SSH signature, `git verify-tag`, its verifier
pinned to `ssh-keygen` as `aw install` pins it, [§16.3](engine/3-cli.md)) and at the release before it, the newest
older `v*` tag on `main` with a published GitHub release by Semantic Versioning's precedence, as an upgrade from that
release checks it, and every tag, a candidate too, at the newest older final release, which plain `aw install`
upgrades from and `aw install --version` takes a candidate from (the checkout's full fetch brings every tag; one
read-only `gh release list`, drafts left out, says which have a release, and its failure stops the step; the step
works the order out in bash, since `sort -V` puts a prerelease above its release), and named by its own object as
`aw install` reads it (an older release's signed tag pushed under a new version's name is refused), then publishes a
GitHub release: the tag's message, then the notes GitHub generates - the pull requests merged since the previous
release, in the sections `.github/release.yml` makes of their labels. Each pull request has that label from
`.github/workflows/labels.yml`, which gives it the one its title's tag names (`[feat]` is `enhancement`, `[fix]` is
`bug`) and runs again when the title changes. It runs on `pull_request`, never `pull_request_target`, which GitHub no
longer starts on a public repository unless an Actions policy allows it (none is loosened for labels). A pull request
of the repository's own branches gets a token that can write; a fork's gets one that cannot, so the script asks
nothing of `gh` for it, prints one notice naming the label its title's tag gives, and ends 0, and the maintainer
labels it by hand. It tells a fork's by `github.event.pull_request.head.repo.full_name` against `github.repository`:
GitHub writes the head repository into the event from where the pull request's branch lives, and only someone who can
push to the repository can put a branch there, so the pull request cannot make itself look like the repository's own
(an empty one, a deleted fork's, is a fork's too). Under `pull_request` the file runs as the pull request's merge
commit has it, which gives a branch of the repository's own nothing its author could not push anyway; it checks
nothing out, and the title reaches its script only as an environment variable. GitHub starts no `pull_request` run for
a pull request with a merge conflict, so one opened with a conflict is labelled at its next edit or reopening after
the conflict is resolved, and one retitled while it has a conflict keeps its old label until that next run.
`tests/unit/test_ci.py` runs both scripts against a stand-in `gh`, the release's on a scratch repository's tags.

**The engine's tries.** A half of the `engine` job that GitHub found no runner for - cancelled with no step run,
about 15 minutes after it asked ("The job was not acquired by Runner of type hosted even after multiple attempts") -
is run again by `.github/workflows/tries.yml`, which runs on `workflow_run` when a run of CI ends: a run that failed,
at its first or second attempt (`run_attempt < 3`), is re-run (`rerun-failed-jobs`, the token given `actions: write`
alone) when every one of its jobs that neither passed nor was skipped is such a half or `CI result`, and it is the
newest run of `ci.yml`'s concurrency group, which is the ref's: a pull request's own runs, or a branch's pushes,
weekly and manual runs together. A re-run's job takes the place of the job before it among the commit's checks, a
pull request's among them, as `CI result`'s re-run takes its own: a half that runs at the second or third attempt
leaves no cancelled check behind. Tries as jobs of other keys in one run, each named as the engine's, did not: every
job keeps its own check run, whatever its name, and each cancelled try left the pull request unstable while
`CI result` passed (pull request #420's run of 2026-12-26, four cancelled tries). A re-run needs the run ended, so the
tries are a workflow of their own. A half that ran is never run again, whatever it did, nor a run with any other
failure, which is the person's to re-run. A run a later one superseded is not: its re-run would join `ci.yml`'s
concurrency group and cancel the later run (a push in the second between that reading and the re-run's start can
still be cancelled so). A re-run GitHub refuses (one the owner already started by hand, an API error) is a warning,
never a failure, which would show on the default branch's commit. So a `CI result` that passed with a half's "got no
runner" warning at attempt 1 or 2 is not final: it goes pending again when the re-run starts, and may end failed. Under `workflow_run` the file runs as the default branch has it, with a
token that may write, so it checks nothing out, runs nothing of the run's, reads the run's branch, which a fork's
pull request names, from its environment alone, and prints each job's name after a dash, never at a line's start,
where a name could make a workflow command (`tests/unit/test_ci.py` holds it, and runs its script against a
stand-in `gh`). Its run is the default branch's: it shows among `main`'s checks, never a pull request's.
`CONTRIBUTING.md` says how to cut a release.

A push to `main` that changes the wiki runs `.github/workflows/docs.yml`, which builds the site
strictly and deploys it to GitHub Pages; [This wiki](../development/docs.md#publishing) says how.
