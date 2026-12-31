# Testing

What the suite runs, and how to run it. How it is built - the harness, each scenario, the fakes - is
[Architecture § 11](../architecture/testing.md); the workflow around a change is in
[CONTRIBUTING.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/CONTRIBUTING.md).

```bash
just lint                     # every linter: the lock, yamllint, ansible-lint (production), ruff, pyrefly, tools/comments, just --fmt --check, --syntax-check, the other pre-commit hooks
just lint syntax              # one of them: lock, yaml, ansible, python, types, comments, just, syntax or hooks
just test                     # just lint, then everything below but the last two: the local quality gate
just test unit                # pytest over tests/unit/, a worker per CPU (plain pytest: one test at a time), no network
just test unit --shard 2/6    # one of six shards of those, as CI splits them: the tests that share a run together
just test engine              # only the engine's tests, tests/unit/test_aw_*.py and test_control_*.py, which unit runs too: a quarter of an hour
just test engine --shard 1/2  # one half of those, as CI splits them
just test --short             # lint, the engine's tests and the others that read the tree: for a change to no file of main's but CLAUDE.md, .claude/rules/, docs/ and zensical.toml
just test molecule            # every Molecule (Docker) scenario: the seven below
just test molecule --jobs 4   # the same, four at a time: each in a log of its own (needs the disk and memory for four)
just test role                # each role's scenario, incl. idempotence; --role common,dev_tools for some of them
just test system              # the engine's system play, playbooks/system.yml, converged in a container by its layer-1 child
just test marker              # the engine's adoption marker: the helper's marker verbs run as root in a container
just test keeper              # the add-on's keeper of Claude's sign-in: the helper's signin verbs run as root in a container that boots systemd
just test account             # the add-on's automation account: the helper's account verbs run as root against a real sshd in a container that boots systemd
just test job                 # the add-on's job unit: two jobs started by the service's starter, each in its unit, in a container that boots systemd
just test controller          # the add-on's controller role: converged in a container that boots systemd, its units, sshd and updater checked live
aw deploy --check             # what a deploy would change on your real fleet, read alone
just vagrant                  # a real VirtualBox VM converged by the system play (just vagrant destroy removes it)
just clean                    # the fleet's ended jobs and status cache, the logs, the caches, the site: never a key file, client.yml or the fleet's folder, and refused while a run holds the fleet's lock
```

What each unit test file holds is in [§11.1](../architecture/testing.md#111-unit--just-test-unit), and how
CI splits them into shards beside it.

No test reads or writes your own fleet folder. `aw` keeps a fleet where
`lib/claude_vm/fleet/paths.py` says ([§16.9](../architecture/engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)):
`.aw/` in a checkout, or `~/.config/agent-warehouse/` with its state in `~/.local/state/agent-warehouse/` and its
key file in `~/.local/share/agent-warehouse/` for an installed program, and `AGENT_WAREHOUSE_HOME` moves all of it.
Every unit test runs with `AGENT_WAREHOUSE_HOME` in a directory of its own (the `aw_home` fixture in
`tests/unit/conftest.py`), every run the harness starts is given it, and a run of the suite fails, naming each path,
if a test made, changed or removed one of the names `paths.py` owns in a fleet folder of yours: the installed
program's three, this checkout's `.aw/`, the main worktree's `.aw/` when the suite runs from another worktree, and the
folder your own `AGENT_WAREHOUSE_HOME` names, if you exported one. In a checkout's `.aw/` it watches `client.yml`,
`fleet/` and the key, not `state/`, so your own `aw` runs there while a suite runs. It reads their names alone and
opens no file there.

The engine's tests are the files `tests/unit/test_aw_*.py` and the add-on's `test_control_*.py`, every test of which is marked `engine`, and
`just test engine` runs them alone, in about a quarter of an hour. For a change that touches no file of `main`'s but
`CLAUDE.md`, `.claude/rules/`, `docs/` and `zensical.toml`, and adds none to a folder Ansible reads whole, `just test --short` lints and runs
them with the other tests that read the tree, in minutes, and refuses any other change, naming its files ([§11.1](../architecture/testing.md#111-unit--just-test-unit)). Write one with `tests/unit/aw_kit.py`: the `home` fixture for the
test's own home, and `run_aw` (or `aw_at_a_terminal`) to run `tools/aw`, never a `subprocess` call of your own, which
`tests/unit/test_aw_guards.py` refuses. A run inherits only the variables it names and fails its test if it calls a
browser opener, a clipboard, or this machine's `tailscale`, `gh`, `claude`, `ssh` or `ansible-playbook`; no test
touches your login keychain, whose programs, `security` and `secret-tool`, are failing stand-ins there too. A secret
the engine holds is a `Secret` (`lib/claude_vm/secret.py`), never shown, and `searched_for` looks for a canned one in
what a run left ([§11.1](../architecture/testing.md#111-unit--just-test-unit)).

The test's own process is guarded the same way, by changes of the guard's own that your test's `monkeypatch.undo()`
leaves in place: `HOME` is the test's own without asking, and a test never sets `PATH`. A stand-in of its own, an `ssh`
say, goes first with `engine_guard.first_on_path(dir)` in the test's own process, or `first_on_path=(dir, ...)` for a
run, a folder of the test's own directory either way; a test whose `PATH` finds this machine's own programs ahead of
the stand-ins fails. A fixture wider than one test is made before that guard holds, so `tests/unit/test_aw_guards.py`
refuses one its `WIDER_THAN_A_TEST` does not name with why. And an `aw` command a test file names, in a NEXT STEPS line
say, is held to the one table of verbs and options (`tests/unit/test_commands.py`): a made-up option fails the suite.
A test that starts a pytest of its own takes its command line from `harness.pytest_command(tmp_path, ...)`, or
`tests/unit/test_aw_guards.py` refuses it: that gives the child no cache and `--basetemp`, a new folder made in the
test's own, and refuses a folder in the checkout and words of your own for either. Left to the temporary folder every
pytest of your account shares, a child cleans it as it ends, beside every other test's child, and a race lost there
changes what it prints; and pytest deletes the folder `--basetemp` names as it starts, so one another test or the
checkout holds would be deleted.

At a terminal, `just lint` is drawn live, a row for each check, the running one's last line beside it and the
ones to come listed; a check that fails prints its last lines above, and the summary names the checks it left
unrun. Every line the checks print goes to `.logs/<stamp>-lint.log`. `just test` is drawn the same way, as one run:
lint as its first stage, then the unit tests - a count once pytest has collected them, the tests running now, each
failure's words above the moment it fails - then each Molecule scenario a row, its actions beneath, a failed
action's task and Ansible's words above as Molecule goes on through its cleanup, and why it failed once Molecule
says so at the end; the summary lists what failed by name, and the stages a failure left unrun. Piped or in CI, or with a `-v` in `ANSIBLE_ARGS`, each part runs as before
([During a run](../guides/runs.md)).

Run Molecule through `just test`. Molecule picks `ansible-playbook` from `PATH` and only appends the project's
environment, so a system-wide Ansible would silently be used instead of the pinned one. By hand, put the
environment's `bin` first: `PATH="$(tools/env-run --bin):$PATH" tools/env-run molecule test`
([§13](../architecture/toolchain.md)).

Molecule scenarios use `geerlingguy/docker-ubuntu2404-ansible` (pinned by digest) with systemd, and share
`.config/molecule/config.yml`. Everything that would need a hypervisor or a third-party account is faked
so the tests are deterministic: what each scenario proves is in
[§11.2](../architecture/testing.md#112-role-scenarios--just-test-role) and [§11.3](../architecture/testing.md#113-the-playbook-scenario--just-test-system), and every
fake and stand-in in [§11.4](../architecture/testing.md#114-the-fakes--testsmolecule). The scenarios that
install packages download them, so they need internet access
([§11.6](../architecture/testing.md#116-which-scenarios-need-the-network)). They also run what they
download as root - the real installers and apt repositories the roles use - inside containers that are
`privileged: true` with the host's cgroups, which systemd in them needs. A privileged container is no
boundary, so an upstream that served something malicious would reach the machine running Docker - on
macOS, Docker Desktop's VM, which mounts your home folder. Run `just test` in full on a throwaway VM rather
than on the machine that holds your vault and keys.

Not covered by Molecule: the npm install method for Claude Code, reinstalling on an exact-version bump,
and `common_user_passwordless_sudo: false`. `just vagrant` exercises the system play, `playbooks/system.yml`, on a real VM
including the Docker service; qemu-guest-agent stays stopped there, since VirtualBox gives the VM no
port for it.

## The trials of the runs layer

`tests/unit/test_aw_trials.py` tries the engine's runs layer as it is built, with real children, and writes what
it saw: it is how experiments 37, 39 and 40 are run on the code, not a check of it. Each test is marked `trial`, and
`tests/unit/conftest.py` leaves every one out of a run unless `--trials` names a folder for their findings, so
`just test unit`, `just test engine` and CI's gate never run one. Run them on a test machine, never on your own:

    tools/env-run pytest tests/unit/test_aw_trials.py --trials <folder> -n auto --dist loadgroup

Each trial starts a run as a verb does (`runs.run`), in a child process, with real children under it: an
`ansible-playbook` started by layer 1 in a session of its own, its events on a pipe, its play a task that sleeps over
the test-only local connection; and, against an `sshd` the test starts as your account on a free loopback port, with
keys and a configuration in the test's own folder, a real `ssh` command, a held child and a forward. The trials of how
a run ends (T-1) stop it with Ctrl-C once and twice, a closed pseudo-terminal, SIGTERM and SIGKILL, and read the
process table 1, 30 and 36 seconds after; the trials of an Ansible child whose run is gone (T-3) kill the run under
its play and watch what the play and its task's worker do; the trials of the locks (T-8) take C6's kernel locks from
several processes at once. Each writes one JSON file into the folder, named after the test, before it asserts
anything, so that a trial that fails still says what it found. The sshd's sessions run your login shell, but with the
sshd's folder for their home (`SetEnv HOME`), so that the rc files the shell reads are that folder's, never yours,
and each command starts with a `cd` there; the ssh that reaches it is given the options the product gives a
machine's (`tests/unit/test_aw_ssh_runner.py` holds that in the gate). A remote command whose `ssh` has ended goes on,
handed to init and out of the sshd's tree: the trials find each such far end by its session's environment, whose
`SSH_CONNECTION` names the sshd's port and whose `HOME` is its folder, write what they found, and end it after the
test, then fail where anything is still working in that folder. They need `ssh`, `ssh-keygen` and `sshd` in the system's folders, and skip where those are missing;
they take a few minutes. CI runs them on Ubuntu and on macOS by hand alone, the job `trials`
([§12](../architecture/ci.md)), and keeps the folder as an artifact.

## The browser job

`tests/browser/` drives the controller's page in a real Chromium, with Playwright for Python, at a phone's, a tablet's
and a computer's widths. It
starts the page's service in-process on a stand-in store and fleet, its own certificate for a stand-in tailnet name,
and a proxy that plays Tailscale Serve, so the browser reaches `https://<name>` as a phone would, in a secure context,
and nothing leaves the machine. The key holder and the updater are stand-ins too, and a test fails where anything of
the page tries a socket of the machine's own, the real key holder's or updater's above all. It is a job of its own, never the unit suite's: Playwright is the `browser` dependency
group, which no install syncs, and its Chromium is Playwright's own download. On Linux (it needs Chromium's system
libraries and installs them with `sudo apt`, so a disposable machine or a container, never your own; on a test lane
whose libraries are installed already, as the page journey's are, leave `--with-deps` out, as
`tests/verify/features/page.md` says):

```bash
UV_PROJECT_ENVIRONMENT="$(tools/env-run python -c 'import sys; print(sys.prefix)')" tools/env-run uv sync --locked --inexact --group control --group browser
tools/env-run playwright install --with-deps --only-shell chromium
tools/env-run pytest tests/browser
tools/env-run pytest tests/browser --shots "$(mktemp -d)"   # and every screen's full-page shots, into that folder
```

What it holds, in `tests/browser/test_page_on_a_phone.py` (the push's worker in `test_push_on_a_phone.py`, below):

- the passkey ceremonies, with Chromium's virtual authenticator, which sets the user-verification flag: a first passkey
  made from its link, the code compared and the fragment dropped from the address, a sign-in by it, one the browser
  refuses where the user is not verified, the unlock, and an approval of a delete signed by it;
- every form the browser posts by itself (the delete's, an approval's Refuse through its dialog, a new VM's,
  `/setup`'s, and a form of the controller's screen that names no method, which the page's script leaves alone), and
  the new VM name's check its script posts, past the guard with the page's own `Origin`, which the referrer policy,
  `same-origin`, keeps; on the way, New VM's repositories are the list `github.repos` answered, each a checkbox in the
  phone's sheet, a name typed before the list came drawn as a ticked box of its own, and the boxes ticked the check's
  `--repos`;
- Trusted Types: no policy but the worker's, made once, no default, no markup or worker by a string, and the worker's
  policy refusing any other script's URL;
- every screen at 360, 384, 402 and 767 px (the widest below 768 px), its folded sections open: the fleet, the inbox,
  each machine, a new VM, the runs and a run, the delete and its approval's page, the settings, hosts, credentials, every
  operation `/operations` lists, search with and without a query, the controller with an editor's machines,
  `/setup` with its later tasks open, the sign-in, unlock and first-passkey screens, a one-time link's page and
  the offline page: nothing scrolls sideways
  past the viewport (`clientWidth`), one column, every control at least 44 px each way, text fields at 16 px, a name
  field the keyboard never changes, each control and link focused in turn, forwards and then backwards, never whole
  under the top bar or the tabs (WCAG 2.2's 2.4.11), the policy headers on each document, and no console error or violation of the policy, by
  `tests/browser/rules.js`, with More's sheet open as well, and the tabs, never the rail or the sidebar, by
  `tests/browser/shape.js`;
- the same screens at a tablet's widths, 768 and 1023 px, and a computer's, 1024, 1280 and 1440 px, by
  `tests/browser/shape.js`: nothing scrolls sideways, every control is at least 24 px each way (WCAG 2.2's 2.5.8),
  the rail of icons, 64 px wide, from 768 px, each link named with its label hidden, and the sidebar with its labels,
  232 px wide, from 1024 px, never beside the tabs and never over the screen, which is held to 1200 px wide from
  1280 px (1440 px is the width that sees the cap), a table drawn as a table, and no console error or violation of the
  policy; the narrowest rail in forced colours, where its current item still draws apart from the others, and the
  sidebar's current Runs there, its running count at 4.5:1 at least in either theme;
- the footer at each shape, reached by the control a person sees: More's tab at 360 px opens its sheet by the keyboard
  with the focus put inside it and Escape gives the focus back, the rail's More at 768 px with no script, the
  sidebar's own at 1280 px; its controls shown and at least 24 px each way; Dark pressed on a light system draws the
  dark tokens at once, by the script or by its form, and again after a reload and on the sign-in and approval pages;
  a press the controller does not keep flips back and says so above any sheet; and its Sign out ends the session: the
  page goes to `/signin`, and the old cookie given back opens nothing;
- the dialogs and the menu, each opened by the keyboard: a VM's ⋯ menu is a sheet along the foot at a phone's width
  and a popover beside its button at a computer's, its last item inside the window with nothing drawn over it, in a
  short window too; a VM's Delete opens its dialog the screen's height with the names field focused, Continue going
  once the names are typed, and with no script goes to `/delete`; an approval's Refuse opens its dialog in place of
  its post, and on a short phone its names field, focused, stays above the sticky bar, and
  Approve with passkey keeps its 44 px; Escape closes each with the focus back on what opened it, and nothing refused;
- the inbox's badge: a shown page asks `inbox.read` at each poll, its clock run short, and a sign-in that came to wait
  raises the badge with no reload; a read refused leaves it as it was, one capped says "N+" and one past 99 "99+", the
  setup tasks never counted; hidden, nothing is asked, and shown again it is asked at once;
- the palette: ⌘K (Ctrl-K) opens it with the focus in its field, a VM's name typed draws its row chosen, held to
  `tests/browser/shape.js` open, and Enter goes to that machine's page; `/` outside a field opens it, Escape closes it
  with the focus back where it was, and at a phone's width it holds `tests/browser/rules.js`;
- the footer's Show commands, switched on: the screen's command lines show at once, and the controller's view cookie
  keeps them on over a reload, and keeps the last of two presses made before the controller answered the first;
- the screens' scripts: Copy, a machine's card, a folded section, the delete's Continue, markup in a value shown
  as text, the settings' filter hiding a row the typed text doesn't name with no navigation, and one setting's
  editor open at a time; a run's steps the script draws are the server's, a sign-in whose job closed says so in its
  own words, and a run chosen on a computer's Runs opens beside the list;
- a run's stream: one left open but silent while the page sleeps reopens by the 35 s stale rule, one cut reopens by
  its error within seconds, a fresh load while behind draws from the start, and a page hidden holds no stream, shown
  again reopening it from its cursor: every event once; a skipped step is drawn in its place;
- notifications: `/setup`'s Turn on refused by the system says so and keeps nothing; allowed, the page's push manager
  (stubbed) subscribes with the controller's key, and the subscription and the answer are kept; Not now then takes the
  browser's subscription out and the device's kept one (`push.unsubscribe`). In `tests/browser/test_push_on_a_phone.py`,
  the worker shows a push DevTools delivers as its notification, and its click opens the page it names on the control
  VM's origin alone, any other origin opening `/`;
- the installed page: a manifest Chromium finds installable, the worker that keeps the offline page and the
  stylesheet alone in a cache named for them, that page in place of every screen while the control VM is out of
  reach, never a fleet document, its Try again the screen asked for, and no worker under a one-time link;
- axe-core's WCAG 2.2 A and AA rules on the same screens, at a phone's width, 360 px, a tablet's, 768, and a
  computer's, 1280, light and dark, More's sheet open below 1024 px, where it holds the footer, and at 1280 px the
  palette open with its rows. axe-core is one vendored file, `tests/browser/axe.min.js`, whose SHA-256
  `tests/unit/test_control_phone.py` holds: a new release is its file and its hash in one change.

With `--shots <folder>` (`tests/browser/conftest.py`) one more test writes a full-page shot of each screen of the
test's `SCREENS` at 390×844, 820×1180, 1280×800 and 1440×900, light and dark, named
`<width>x<height>-<scheme>-<screen>.png`; without it, that test is skipped. The shots are for people's eyes and never
asserted. CI's `browser` job takes them and keeps the folder as the artifact `shots` for 7 days, a failed run's too
([§12](../architecture/ci.md)). They show the stand-in's world alone: no address, host or secret.

What only a real phone and a real browser settle stays a list checked by hand for each release, on an iPhone on the
tailnet, and on an Android phone where one is at hand (optional, never a release's gate):

1. The page added to the home screen opens standalone, with its icon and name, and its status bar keeps to the
   page's colours, light and dark.
2. A first passkey made from a link on the phone, saved to the phone's own keychain or password manager, then a
   sign-in and an unlock by it, with the phone's own face or fingerprint check.
3. The tabs at the foot reach Fleet, Inbox, New VM and Runs, More's sheet the rest and the footer, and the Inbox's
   badge and the running count are drawn on their tabs.
4. Each sheet opens from the foot and closes, the focus back where it was: More, a VM's ⋯ menu, a VM's Delete and
   New VM's Change.
5. Each screen at the phone's own width with the keyboard up: nothing hidden behind the keyboard or the notch, the
   sticky bars (a VM's, New VM's Create, an approval's Refuse and Approve with passkey) above the keyboard and clear of
   the field typed in, and a name field never capitalised or corrected.
6. Copy on a command puts it on the phone's clipboard, and the Claude app link opens the app.
7. Notifications turned on in the home-screen app: a run the phone started that ends, and an approval another device
   asked, each arrive as a push that opens the page it names; Not now on the phone leaves another device's answer as
   it was.
8. The page left in the background through a run, then brought back: the run's lines go on with none lost.
9. With Tailscale off, the page added to the home screen shows the offline page, then the screen asked for once it
   is back on.

On a computer, by hand for each release too:

1. Safari and Chrome at 1024 px and wider: the sidebar's shape, its labels and footer, every screen whole.
2. A window narrowed below 1024 px: the sidebar gives way to the rail of icons, each naming its screen when pointed
   at, and every screen stays whole.
3. ⌘K (Ctrl-K) and `/` open the palette, and Enter goes to the row chosen.
4. A dialog (a VM's Delete, an approval's Refuse) opens, holds the focus and gives it back on Escape.
5. Show commands switched on shows the command lines, and stays on after a reload and in a new window.

## Continuous integration

`.github/workflows/ci.yml` runs lint and the unit tests, every Molecule scenario, the browser job, a dependency review
and, weekly, a canary against what the project installs from outside the repository. The engine's
tests (`just test engine`) run there in two halves on a hosted macOS runner, on Python 3.13 and 3.14, and on
Ubuntu on 3.13 (on 3.14 the unit tests run them), with `tests/unit/test_processes.py` beside them on macOS (`proc.py`, which ends every run of `aw`'s), so a change is tried on macOS on a throwaway machine, never on your own. What each job does is
in [§12](../architecture/ci.md). No job needs a secret, so the full suite runs on pull requests
from forks; keep it that way.

## A throwaway host

A change to how `aw` talks to Proxmox is tried against a real Proxmox VE 9 host before it is released. That host
is a throwaway one: it holds nothing of your fleet, and it is never the host your own VMs live on. Every step below
makes only the engine's own objects under its default names, and the last ones remove them again by the IDs their
records hold.

**Where the program runs.** From a checkout on a throwaway Linux VM that reaches the host's API (port 8006), its root
SSH and its VMs' network directly, never from the computer that holds your keys. Run `just install` there once. The
checkout's own `.aw/` is the trial's fleet folder, or set `AGENT_WAREHOUSE_HOME` to a scratch folder of its own. Run
the program as `tools/env-run python -I tools/aw <words>`. Root on the host is reached through your own SSH agent,
forwarded to that VM for these calls alone, with keepalives:

```bash
ssh -o ForwardAgent=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=12 <vm> 'cd <checkout> && <the step>'
```

A step can print nothing for minutes. A session left silent that long may be dropped on the way, and the forwarded
agent goes with it, so that the run's own root SSH reaches nothing. The keepalives keep the session open. No key is
made on the VM, and no line is added to root's `authorized_keys`.

Every root call on the VM uses the same options. The step has no terminal, so ssh must not ask (`BatchMode=yes`). The
host's key is filed on first use in a known-hosts file of the trial's own, so the VM's `~/.ssh/known_hosts` is left
as it is:

```bash
root() { ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 -o UserKnownHostsFile="$HOME/root.known_hosts" -o StrictHostKeyChecking=accept-new root@<host> "$@"; }
root true
ssh-keygen -lf "$HOME/root.known_hosts"
```

OpenSSH reads the account's own `~/.ssh`, found from the password database, never `$HOME`'s: a `HOME` of the
trial's own leaves the VM's `~/.ssh/config` and `~/.ssh/known_hosts` read, and filed into, as before. A trial that
must leave them alone needs an `ssh` that names a config of its own (`-F`, with `UserKnownHostsFile` in it), or an
account of its own.

The first `root true` files the key. Before any other call, compare the fingerprint `ssh-keygen -lf` prints with the
host's own, read at its console (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`), and stop if they differ.

**The look first, read only.** Before anything is made, read the host as root and stop if any name or ID the run uses
is already taken. Keep what the look prints: step 8 runs the same look again and compares the two. The engine's
default names are:

| What | Default |
|---|---|
| The API token's user and token | `agent-warehouse@pve`, `agent-warehouse@pve!aw` |
| The roles | `AgentWarehouse` (on the pool, the storage, the bridge and the node) and `AgentWarehouseAudit` (`VM.Audit` alone, on `/vms`) |
| The pool | `aw-fleet` |
| The base template | VMID 9000, named `ubuntu-24.04-cloudinit` |
| The image directory | `/var/lib/vz/aw-images` |
| The label on each VM | `agent-warehouse` |

Pick a VM name of the trial's own, `m2-trial` say, and look for it too. The look is a script, `look.sh`, run as
`root sh -s < look.sh > look-before.txt`. It changes nothing, and it prints each listing sorted:

```sh
f() { perl -MJSON::PP -e 'my @k = @ARGV; print join(" ", map { $_ // "-" } @{$_}{@k}), "\n" for @{decode_json(join "", <STDIN>)}' "$@" | sort; }
node=$(hostname -s)
echo "== guests"; pvesh get /cluster/resources --type vm --output-format json | f vmid type name pool template
echo "== pools"; pvesh get /pools --output-format json | f poolid
echo "== users and tokens"
for u in $(pvesh get /access/users --output-format json | f userid); do
  echo "$u"; pvesh get "/access/users/$u/token" --output-format json | f tokenid | sed "s|^|$u!|"
done
echo "== roles not built in"; pveum role list --output-format json | f roleid special | awk '$2 != 1 {print $1}'
echo "== acl"; pvesh get /access/acl --output-format json | f path type ugid roleid
echo "== storages"; pvesh get /storage --output-format json | f storage type
echo "== bridges"; pvesh get "/nodes/$node/network" --type any_local_bridge --output-format json | f iface
volumes=$(for s in $(pvesh get /storage --output-format json | f storage); do
  pvesh get "/nodes/$node/storage/$s/content" --output-format json | f volid; done | sort)
echo "== volumes"; echo "$volumes"
echo "== the image directory"; ls -A /var/lib/vz/aw-images 2>&1 | sort
echo "== the image tool"; dpkg-query -W -f '${Package} ${Status}\n' libguestfs-tools dhcpcd-base 2>&1
echo "== storage.cfg"; stat -c %y /etc/pve/storage.cfg
echo "== the run's names"
taken() { echo "TAKEN $*"; }
pvesh get /access/users --output-format json | f userid | grep -qx 'agent-warehouse@pve' && taken user
pveum role list --output-format json | f roleid | grep -qx -e AgentWarehouse -e AgentWarehouseAudit && taken a role
pvesh get /pools --output-format json | f poolid | grep -qx aw-fleet && taken pool
pvesh get /access/acl --output-format json | f ugid roleid | grep -q -e agent-warehouse@pve -e ' AgentWarehouse' && taken a grant
pvesh get /cluster/resources --type vm --output-format json | f vmid name | grep -q -E '^9000 |ubuntu-24.04-cloudinit$|m2-trial$' && taken a guest
echo "$volumes" | grep -q -E '[-/](vm|base)-9000-' && taken a volume of 9000
[ ! -e /etc/pve/qemu-server/9000.conf ] || taken 9000.conf
[ ! -e /var/lib/vz/aw-images ] || taken the image directory
echo "== end of the look"
```

A `TAKEN` line stops the run. The listings leave out what changes from one read to the next: the order of a storage's
content types, and the node's task history, which keeps the trial's tasks as history.

**The run**, each line one step on the VM. `<node>` is the host's node name, `<host>` its address, and the key is the
one your agent holds that reaches root:

```bash
tools/env-run python -I tools/aw settings destroy_save_sessions --value false
tools/env-run python -I tools/aw settings destroy_release --value false
tools/env-run python -I tools/aw settings vm_ssh_public_keys --value "<the public line of that key, from ssh-add -L>"
tools/env-run python -I tools/aw init --print-commands --storage local-lvm --bridge vmbr0 --set proxmox_node=<node> > access.sh
root sh -s -- --storage local-lvm --bridge vmbr0 --dry-run < access.sh
(umask 077; root sh -s -- --storage local-lvm --bridge vmbr0 < access.sh > .aw/token.secret 2> access.err)
tools/env-run python -I tools/aw init --no-prompt --address <host> --token-secret-file .aw/token.secret --storage local-lvm --bridge vmbr0
rm .aw/token.secret
tools/env-run python -I tools/aw settings vm_ssh_route --value direct --host pve
tools/env-run python -I tools/aw init --check
tools/env-run python -I tools/aw deploy --only template
tools/env-run python -I tools/aw deploy m2-trial --only provision
tools/env-run python -I tools/aw deploy m2-trial --only configure --tags common
tools/env-run python -I tools/aw status
tools/env-run python -I tools/aw destroy m2-trial --confirm=m2-trial
```

- The two destroy settings are off because the trial VM has no sessions to save and no sign-ins to release.
- The VM's key is set before `init`, or `init`'s checks end with a `!!` line. The route is set once `init` has made
  the host `pve`, since a setting kept for each host is refused before that host exists.
- `init` with nobody asked makes nothing on Proxmox. The objects come from the script `--print-commands` prints, run
  as root: first with `--dry-run`, which lists its commands, then for real. The real run prints the token's secret
  alone on standard output, straight into a file of mode 0600 that `init` reads and you then remove. Its standard error
  holds a `+` line for each command it ran: keep it, it is the record of the roles and grants.
- `init --check` then prints only `ok` lines.
- A second `deploy --only template` or `--only provision` changes nothing.
- A whole `deploy m2-trial --only configure` also runs layer 2's parts; with `github_username` empty its checkouts
  are passed over, said under NEXT STEPS, and the rest runs.

**The removal, by the records.** Remove only what the trial's records say it made, each by the name or ID they hold,
never by a default name:

- The access script's `+` lines name the pool, the two roles, the user, the token and the ten grants.
- The host's `host.yml` (`made`) names the pool, the user and the token, and then the image file and the template
  the build made, by ID.

Remove them as root, `root sh -s` with these lines on its standard input, in this order:

```bash
pveum acl delete <path> --users agent-warehouse@pve --roles <role>        # each of the ten grants, then for the token:
pveum acl delete <path> --tokens 'agent-warehouse@pve!aw' --roles <role>
pveum user token remove agent-warehouse@pve aw
pveum user delete agent-warehouse@pve                                     # only once it holds no other token
pveum role delete AgentWarehouse
pveum role delete AgentWarehouseAudit
qm destroy 9000 --purge 1                                                 # once its record and template: 1 are checked
pveum pool delete aw-fleet                                                # once it has no members, and its mark is checked
rm /var/lib/vz/aw-images/ubuntu-24.04-minimal-cloudimg-amd64.img
rmdir /var/lib/vz/aw-images                                               # only once it is empty
```

Two deletions read the object's own mark first. `qm config 9000` shows the template's notes as its `description`:
go on only where they hold the engine's record (`agent-warehouse record (format 1)`, then `kind: template`, then the
`uuid` its `smbios1` line names) and the configuration says `template: 1`. `--destroy-unreferenced-disks` is never
given: the template's own disks go with it, and that option would also take any disk of the same VMID on another
storage that the template does not name. `pvesh get /pools --poolid aw-fleet` must show no members and the comment
the access script wrote, `agent-warehouse fleet=<the ID in .aw/fleet/fleet.json> controller=none`.

Remove the image tool only where the build's record says that run installed it. Then look again, with
`root sh -s < look.sh > look-after.txt`, and `diff look-before.txt look-after.txt` prints nothing: the host holds
what the first look found and nothing of the trial's. A build that fails part way can leave its download in the image
directory as a `.part` file that no record names, and the look again is what finds it. Last, drop the checkout and
take the VM down, since it held your forwarded agent.
