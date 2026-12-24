# Installing aw

`aw` runs two ways: from a checkout of the repository, as `./aw` at its top ([Your first deploy](first-deploy.md)),
or installed, as a program of its own. An installed `aw` is a release, a git tag the project's owner signs, checked
before it runs and kept in a folder of its own, with `aw` on your `PATH` in every folder; `aw install` later brings the
next release, checked the same way. This page is the first install, on macOS or Linux, step by step: run each step's
commands in one terminal, in order, and read what they print before going on.

## What you need

- **git**, 2.34 or later (the first that checks an SSH signature), and `ssh-keygen`, which comes with OpenSSH. On a
  Mac, git comes with Apple's Command Line Tools: where `git --version` offers to install them instead of printing a
  version, accept, or run `xcode-select --install`. On Ubuntu, `sudo apt install git` where it is missing;
  `ssh-keygen` is there already.
- **uv** 0.13.4 or later, on your `PATH` ([Requirements](requirements.md) says how to get it).
- **The network.** The first install downloads the Python the program runs on (3.14, a build uv downloads) and every
  package `uv.lock` pins, from PyPI, each held to the lock's hash; nothing is compiled. A first install cannot be made
  offline. Later, an install takes from the network only what uv's cache does not hold already: see
  [Later installs](#later-installs).

You need no Python of your own and no `just`. The install itself needs no administrator's rights: everything it
writes is under your home. Apple's Command Line Tools and `apt` need an administrator, where you install them.

## 1. Choose the release

```bash
tag=v3.0.0
dir="$HOME/aw-$tag"
```

The commands below read the release's tag from `$tag`, and the folder they clone it into from `$dir`, a new folder
named for the release, so run them in this terminal. A release is a tag whose name is a version; a hyphen makes a
release candidate. The tags up to `v2.7.0` are not signed, and step 4 refuses them.

## 2. Write the signers line

```bash
printf '%s\n' 'releases@agent-warehouse namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG6LAbYjjqMwEW+fYr8Rk2ocms5Kk/hWYIRSOQKbwwuO' > ~/aw-release-signers
```

This writes the one key the project's releases are signed with into a file of git's allowed-signers form, and prints
nothing. The key's fingerprint is `SHA256:kUMLVZoFbUtaqLvbgXIa1Z3GLT0MrdYz/x+6g/stg0s`. Take the line from this page,
never from the clone you are about to check: the same line is in the release's `release_signers`, but a tag checked
against the file it carries proves only that it agrees with itself.

## 3. Clone the release

```bash
git clone --branch "$tag" https://github.com/kawadeomkar/agent-warehouse.git "$dir"
```

git prints `Cloning into '…/aw-v3.0.0'...`, then `Note: switching to '<commit>'.` and a paragraph on the
detached `HEAD`: the clone is the release's commit, on no branch, as it should be. A newer git also prints
`warning: refs/tags/v3.0.0 <object> is not a commit!`, which says only that the tag is an annotated tag, as every
release is. Where `$dir` exists already, from an earlier try, git refuses (`fatal: destination path '…' already exists
and is not an empty directory.`): remove the folder that try made, `rm -rf "$dir"`, and clone again.

## 4. Check the tag

```bash
if printf '%s:' "$PATH" | tr : '\n' | grep -qv '^/'; then echo "refused: your PATH has an empty or relative entry, through which git could run a program of the clone: take out each entry that does not start with / (a leading, trailing or doubled :, or a . among them), then run this step again"; false; fi &&
git -C "$dir" -c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c gpg.program=/usr/bin/false -c gpg.openpgp.program=/usr/bin/false -c gpg.x509.program=/usr/bin/false -c gpg.ssh.allowedSignersFile="$HOME/aw-release-signers" verify-tag "refs/tags/$tag" &&
{ test "$(git -C "$dir" cat-file tag "refs/tags/$tag" | sed -n 3p)" = "tag $tag" || { echo "refused: the tag $tag was signed as another release: remove $dir, and run nothing of it"; false; }; } &&
{ test "$(git -C "$dir" rev-parse HEAD)" = "$(git -C "$dir" rev-parse "refs/tags/$tag^{commit}")" || { echo "refused: $dir holds another commit than the tag $tag: remove $dir, and run nothing of it"; false; }; } &&
cd "$dir" &&
echo "checked: $dir holds the release $tag, signed by its key"
```

This makes the checks `aw install` makes of every later release, from the folder you are in. First, your `PATH` may
hold only absolute folders: `aw install` runs git with no other, since an empty or relative entry would find a
program of the clone, its own `ssh-keygen` among them, in place of the system's. git then checks the SSH signature of the tag
`refs/tags/$tag` against the file of step 2 alone: the other three signature programs are set to `/usr/bin/false`, so
that neither an OpenPGP or X.509 signature nor a verifier your own git settings name can pass it; these are the
settings `aw install` checks with. Then the tag must have been signed under its own name, so that a signed tag of
another release cannot stand in for this one; and the clone must hold the tag's own commit, which `git clone
--branch` does not promise, since it takes a branch of the same name before a tag. Only once every check has passed
does the chain go into `$dir`, where step 5 runs: after a refusal your shell is still where it was, so a step 5 pasted
with this one finds no `./aw` to run. A release the owner signed prints
these two lines, with your home's path where the second shows `~`, and the command ends with status 0:

```text
Good "git" signature for releases@agent-warehouse with ED25519 key SHA256:kUMLVZoF…stg0s
checked: ~/aw-v3.0.0 holds the release v3.0.0, signed by its key
```

The fingerprint is shortened here; git prints it whole, and it must be the one step 2 gives,
`SHA256:kUMLVZoFbUtaqLvbgXIa1Z3GLT0MrdYz/x+6g/stg0s`. Go on only after the `checked:` line, with that principal and
that fingerprint. Anything else is a refusal, which ends with status 1 and prints no `checked:` line:

| The tag | What it says |
|---|---|
| Signed by a key the signers line does not name | `Good "git" signature with ED25519 key SHA256:…` with another fingerprint and no principal, then `No principal matched.`: the signature is good, but the key is not the project's |
| Annotated, with no signature (every tag up to `v2.7.0`) | `error: no signature found` |
| Lightweight, a name for a commit and nothing more | `error: refs/tags/v3.0.0: cannot verify a non-tag object of type commit.` |
| Signed by the release key as another release | git's good line, then `refused: the tag v3.0.0 was signed as another release: …` |
| Good, but the clone took a branch of the same name | git's good line, then `refused: … holds another commit than the tag v3.0.0: …` |
| Any tag, with an empty or relative entry in your `PATH` | `refused: your PATH has an empty or relative entry, …`, before git runs |

After a refusal, run nothing of the clone: remove it, `rm -rf "$dir"`, the folder step 3 made, and where the tag
was one the project published, report it as `SECURITY.md` says.

## 5. Install it

In the clone, where step 4 left you once its `checked:` line was printed:

```bash
./aw install --from .
```

With `PYTHON` unset, the clone's launcher runs the install on uv's own Python 3.14, which uv downloads first where it
has none (it says `Installed Python 3.14.…`), never on a virtualenv of yours, even an activated one, and makes no
environment for the clone and no git hook in it: the release's environment is the one the install makes.

The install works in its own folder, `~/.local/share/agent-warehouse/releases/v3.0.0/`: it clones the
tag the clone is at from the clone, checks its signature again against the clone's `release_signers` (the file step 4
showed you can trust), makes the release's own environment with the packages the program runs on (about 40), writes
the launcher `~/.local/bin/aw`, and records the clone's `origin`, this repository, as where later installs fetch from.
It ends, with your home's path where these lines show `~`:

```text
Wrote ~/.local/bin/aw, which runs the installed program: have ~/.local/bin on your PATH.
aw is now v3.0.0, in ~/.local/share/agent-warehouse/releases/v3.0.0.
Nothing removes a release's folder yet: remove one you no longer need from ~/.local/share/agent-warehouse/releases yourself, never the one ~/.local/share/agent-warehouse/current names, nor one a Claude Code session started before still runs until that session is restarted.
Python 3.14 is on the newest patch this uv knows.
```

On macOS, where `~/.local/bin` is not on your `PATH`, the first line says so and gives the line of step 6 for your
login shell, zsh or bash, in place of the last words: `… is not on your PATH, and nothing on macOS puts it there; for
zsh, your login shell, run echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zprofile and open a new terminal.`

The installed program needs nothing of the clone after this: keep it to read the release's files, or remove it. Where a newer release is installed already,
`--from` refuses; where `~/.local/bin/aw` is the installed program's launcher, it names it and its `aw install
--version v3.0.0`, which goes back to this one. An installed `aw` is updated with `aw install`
([Later installs](#later-installs)).

## 6. Put ~/.local/bin on your PATH

Open a new terminal and run `aw --version`. Where it prints the release, as below, this step is done. Where the shell
says it has no command `aw`, `~/.local/bin` is not on your `PATH`.

**On Ubuntu**, `~/.profile` adds `~/.local/bin` when you log in, once the folder exists: log out and in again, or run
`. ~/.profile` in the terminal.

**On macOS** nothing adds it, unless uv's own installer did: it adds the folder to your shell's files, where
`brew install uv` does not. Step 5 said the line for your login shell where the folder was missing; for zsh, the shell
a Mac starts:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zprofile
```

For bash:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bash_profile
```

Then open a new terminal, and check:

```bash
aw --version
```

It prints the release, where it is installed and the Python it runs on, with your home's path where this line shows
`~`:

```text
aw v3.0.0, installed in ~/.local/share/agent-warehouse/releases/v3.0.0, on Python 3.14.10
```

## 7. Set up the fleet

The installed program runs `aw init` from any folder, and keeps the fleet in `~/.config/agent-warehouse/` where a
checkout keeps it in `.aw/`: its state in `~/.local/state/agent-warehouse/`, and the vault's key in
`~/.local/share/agent-warehouse/vault-key` ([Your first deploy](first-deploy.md#the-fleets-files-and-where-they-are) says what each file
holds). Go on with [Proxmox access](proxmox-access.md) and then [Your first deploy](first-deploy.md), writing `aw`
where they write `./aw`.

## Later installs

- `aw install --newer` says whether the repository has a newer release, and changes nothing.
- `aw install` installs the newest: it fetches the tag from the repository the clone's `origin` named, checks it
  against the `release_signers` of the release that runs (so a new key reaches you only in a release the key before
  it signed), installs it beside the one that runs and switches to it. A release candidate is never offered as the
  newest; `aw install --version <tag>` installs one by its tag. Where the project changed its key, which takes two
  releases, a program older than both refuses the second: install the first by its tag, which the second's release
  notes name, with `aw install --version`, then `aw install`.
- `aw install --rollback` goes back to the release before, which is kept.
- The agents' server, where you registered it with `aw mcp`, follows: Claude Code sessions started after the switch run
  the release it switched to, and one already running keeps its own ([Agents](../guides/agents.md#register-it)).

An update needs the repository for its tag. Its packages come from uv's cache where it holds them: a release whose
`uv.lock` pins nothing new installs with no download from PyPI, and one that pins a new version needs PyPI for it.
