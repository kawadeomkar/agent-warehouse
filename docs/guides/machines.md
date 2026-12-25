# Machines of your own

A computer you already run - a server, a Raspberry Pi, a box under a desk - can be a machine of the fleet beside its
VMs, or the whole fleet, with no Proxmox host at all. You list it by hand, and the fleet adopts it on your yes. It is
adopted, never owned: nothing here creates, starts, stops, resizes or deletes it, its configure changes as little as
its profile says, and `aw release` lets it go and uninstalls nothing.

```bash
aw deploy pi                    # at a terminal: shows what adopting it changes and its host key's fingerprint, and asks
aw deploy pi --check            # the same question said, nothing asked, filed or written
aw deploy pi --adopt            # adopts it unasked, once its host key is filed here
aw code pi                      # open it in your editor over its alias
aw release pi                   # end the logins this project made there, remove its alias and the fleet's marker
```

## What a machine needs

- **Ubuntu or Debian**, on x86_64 or aarch64, with a 64-bit userland. Raspberry Pi OS 64-bit is Debian. A deploy reads
  this before it asks anything, and refuses a machine its configure could never run on, saying why and changing
  nothing.
- **`python3` 3.10 or later.** Each run sends its helper program on the machine's standard input and installs none.
- **An account this computer's SSH key logs in to**, which you set up yourself (`ssh-copy-id`, say), **with sudo**:
  passwordless, or by a password. The vault holds one password for the fleet, `vm_password` (`aw vault vm_password`),
  which is also the VMs' console password: a run gives it to every machine whose sudo asks one, so each such machine
  takes that same password. Nothing here sets or changes a machine's password.

**A wrong sudo password costs one failure a run.** Where the vault's `vm_password` is not the machine's, sudo says
`Sorry, try again.` at the run's first send, the run ends sudo there, before it reads a second attempt, and sends the
password to that machine no more in the run: what needs root there fails, saying sudo did not take it, and layer 1 is
not started. A machine whose sudoers sets `insults` or its own `badpass_message` says another line there, and a wrong
password costs it two failures a run. Where the machine counts failed logins with pam_faillock, each such run counts
one, on every machine it reached: `aw init --check` reads the sudo of every machine listed. `aw status` never sends the
password to a machine listed here, whose sudo it asks with `-n` alone, and sends it to a Proxmox VM the same way: one
failure a status (two where its sudoers sets `insults` or `badpass_message`, or where the kill does not land), status
ending its own refused sudo by its process's number, as the VM user. Ubuntu 24.04 keeps that count across logins, so
under `deny=3` a third wrong run before `unlock_time` passes locks the account, and then sudo refuses even the right
password until the lock times out or root resets the count, at the machine's console or from another account with sudo:

```bash
faillock --reset --user me
```

with the machine's account in place of `me`. Put the right password in the vault (`aw vault vm_password`) before the
next run.

## Listing a machine

The machines are listed in `.aw/fleet/machines.yml` (for an installed program,
`~/.config/agent-warehouse/fleet/machines.yml`), which you write and the product never does:

```yaml
pi:
  address: 192.0.2.40
  user: me
build-box:
  address: build.example.net
  user: dev
  port: 2222
  repos: [my-app, my-lib]
```

Each name is the machine's SSH alias: letters, digits and hyphens, with no dot and no underscore, and never a VM's
name, a host's or `localhost`. `address` is one IPv4 address or one host name, `user` the account alone, `port` 22 where
it is left out, `repos` the repositories cloned there in place of `github_projects` (a machine takes no `--repos`),
and `automation: true` works on it through an account of the product's ([below](#the-automation-account)).
A key file is this computer's own and never goes in this file. A run refuses a file it cannot hold to this shape, by
its line and why.

**A fleet with no Proxmox host** is set up by `aw init --machines`, or by answering init's first question at a terminal
with "machines you list". It writes the fleet's ID, the vault's key, the vault and the fleet's settings, sends
nothing to any Proxmox host, and prints the form above. In a fleet that has a Proxmox host, list the machines in the
same file. Such a fleet exports as one with a host does (`aw init --export`), and a controller imports it; `aw init
--import` at a computer reads a fleet with a Proxmox host alone yet, so keep the export and the fleet's folder both.

In a fleet with no Proxmox host, `aw init --check` reads each machine listed, changing nothing: whether its host key
is filed here, whether it answers, how its sudo answers (asking nothing, or taking the vault's password), and what its
marker says. In a fleet that has one, it checks the host and no machine: there `aw deploy pi --check` says what a
deploy would refuse and change on it, changing nothing.

## Adopting it

A machine with no marker of this fleet is adopted by its first deploy that names it, at a terminal:

```bash
aw deploy pi
```

Before anything changes, the run connects to it once, reads its marker and checks its system, and asks. The question
lists what its configure changes, under its profile, by the settings in force: the packages the roles install with
their apt sources, two sshd drop-ins that are not hardening (the PATH of SSH sessions, and forwarding with
keepalives), a sysctl, files in `/etc/profile.d` and a block in `/etc/tmux.conf`, the sign-in page's script in
`/usr/local/bin`, Claude Code and its settings, a global git identity where none is set, the keys
`vm_ssh_public_keys` lists added to the account's `~/.ssh/authorized_keys`, the projects folder, and what each switch
that is on adds: Docker, Node.js, gh, uv, Remote Control's units, gh's login. Nothing else of it is changed, and
nothing is removed. Under it is the machine's SSH host key, its type and SHA256 fingerprint as it answered this run,
with what your own `~/.ssh/known_hosts` holds for its address. Compare it with what the machine itself says, on its
console, for the key of that type:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

`y` files that key under the machine's identity, `agent-warehouse-machine-pi`, in `~/.ssh/agent-warehouse.known_hosts`
and keeps it in the vault, writes the marker and configures it whole, then signs it in as a VM is; its Tailscale
sign-in is the web login, since the vault's auth key is never handed to a machine. Enter, or anything but `y`, files
nothing and writes nothing on it. Every later connection is checked against that key, and none is ever
taken again unasked: a machine installed again answers with another key, and only a `y` at a terminal that shows the
key kept and the new one puts the new one in its place.

**With nobody there to answer**, `--adopt` adopts each machine named that this fleet has not adopted:

```bash
aw deploy pi --adopt
```

A key nobody saw is never filed, so a machine whose host key is not filed here is refused with no terminal, and
nothing is sent to it: run `aw deploy pi` at a terminal once, or `--adopt` at one, which asks for the key alone. An
agent's tool never adopts.

**What the profile leaves alone.** A machine keeps what its owner set: no account is made (the run logs in as
`machines.yml`'s `user`), and its hostname, time zone, sudo rules, sshd hardening, wholesale upgrades, apt's download
policy, masked units, guest agent and cloud-init are left as they are. Docker or Node.js already there without the
role's repository is left too, and the account is not added to the docker group. A fleet-wide setting meant for the
VMs never overrides this; a value given for the run (`--set`) does, and so does a role's option set for that one
machine, in the fleet's `.aw/fleet/settings.yml` under its name:

```yaml
machines:
  machines/pi:
    common_harden_ssh: true
```

**With a control VM**, `aw deploy pi` at your computer still asks its `y` there, with the host key the control VM
sees beside yours; a machine whose key differs, or that the control VM does not reach, is left as it is. After the `y`
your computer hands the machine over: it adds the control VM's key to the account, the control VM proves it can log in
and run `sudo -n true`, puts its status read's line on `user`'s account, and the marker is written naming the control
VM. That line, in `user`'s `~/.ssh/authorized_keys` under a comment naming the fleet and the control VM, lets the
control VM's `aw status` run the product's pinned probe as `user` and nothing else: no shell, no command, no
forwarding, never as `aw-auto`. Each deploy at the control VM writes it again, and `aw release pi` takes it out with
the control VM's key. Comment it out (`#` in front) to keep the control VM from reading the machine: it is left so, and
said. A machine listed with `user: root`, or with an account or projects folder that is not plain words, gets no such
line and is handed over unread, said; the controller's status then says it is not read for that reason, never as
a refused key. The control VM's deploy job then configures
it, as every later `aw deploy pi` does, from any computer of the fleet. The job reaches a machine you name alone: `aw
deploy --only configure` with no name is refused while `machines.yml` lists one, and says the line that names them. A
machine that takes `aw-auto` (below) the job reaches as that account alone, and sets up `user`'s tools through
`aw-auto`'s sudo. A machine never handed over, or whose host key the control VM does not hold, is left as it is, and
the job says the line that hands it over at your computer. A machine whose sudo asks for a password is never handed
over, and the control VM never sends one the fleet's sudo password: one whose sudo starts asking later fails its
deploy, which names it, and with `common_user_passwordless_sudo` false its configure is not started. Give the account
sudo with no password, or keep the machine in a fleet with no control VM. In a fleet with no Proxmox host the control
VM deploys the machines you name the same way; a deploy there that names anything else is refused, since a VM needs a
host.

Your computer keeps `machines.yml`, and sends it to the control VM before a command that names a VM or a machine
(`aw deploy pi`, `aw login pi`, and the rest, but not `aw status` or a `--check`) where it changed since the control
VM last took it, so a machine taken out or renamed is taken out there too. A file that cannot be read or sent stops
the command, which says why. A change that adds a machine, or gives one another `user`, turns `automation` on or
reaches more `repos`, waits for a person's approval on the control VM's page; the command says which machines, the
approval's ID and its page, and once it is approved, the same command run again sends it. A change that only takes a
machine out or narrows one goes through at once.

A hand-over whose proof fails leaves the machine as it was: its key line taken out and no marker. It stays on the
control VM's copy of `machines.yml`, unproved, and the control VM's jobs refuse it until a hand-over succeeds; your
other commands go on as before. A machine whose sudo asks for a password fails there. Where the control VM files another
host key for the machine (it was installed again), the run says so: `aw release pi` gives it up, then `aw deploy pi` at
your computer adopts it again and hands it over. A machine handed over already needs only `aw deploy pi`.

`aw deploy pi --detach` at your computer runs the adoption detached, as a VM's run is, and asks the control VM's job in
the same run, whose log and exit status say how it went: `aw logs` lists the control VM's jobs, then your computer's own
runs, and `aw logs <job>` or `aw cancel <job>` of one of yours reads or stops it there. `aw release pi` of a machine
handed over takes its name typed, or `--confirm=pi` with no terminal; a bare `--confirm` is refused.

## The automation account

`automation: true` under a machine in `machines.yml` opts it in to an account of the product's on it, `aw-auto`:

```yaml
pi:
  address: 192.0.2.40
  user: me
  automation: true
```

Its next deploy that adopts or changes it makes the account through your account's `sudo`, asking your password where
sudo asks for one: `aw-auto`, whose password field is `*`, so that no password opens it; root with no password by its
own rule, `/etc/sudoers.d/90-aw-auto`, which `visudo` checks first; and opened by the keys `vm_ssh_public_keys` lists
alone, made exact in every file sshd reads for it, so a key put there by hand is taken out again. A file of keys sshd
reads for it outside its home is left as it is, and the deploy says how many there are. The plan says so
before the `y`. From then on a deploy works there as `aw-auto`, asking no password: the system layer, the marker, the
key lines and whatever the rest does as root; what it does in your home (Claude Code's settings, the clones) and the
alias stay your account's, and `aw login`'s sign-ins still go through your account. A deploy makes it whole
again each time, so a missing rule or an added key is put right. A machine on which it cannot be made whole is said,
and nothing else is changed on it.

An account named `aw-auto` the product did not make is refused by name, and left as it is.

It spares this computer your password, never you. Where a controller that holds its keys is lost, the account is taken
over through your own account `user` and its sudo, your password asked where sudo asks for one; where `user` has no
sudo, only the machine's console is left. Keep `user` an account with sudo. The way back from a dead controller is to
take the fleet over from the last export `aw control sync` collected, with `aw init --import <export> --take-over`,
then to retire it with `aw control --retire`, which takes its key out of each machine
([Leaving a control VM](control-vm.md#leaving-a-control-vm)).

## The marker

Adoption writes one file on the machine, as root, `/var/lib/agent-warehouse/adopted`:

```text
adopted as pi on 2026-12-16
fleet=<the fleet's ID>
controller=none
configured=2026-12-16
```

The last line is written once its first whole configure in this fleet has succeeded. Until then `--tags`, which
configures only part of it, is refused, and `aw deploy pi` configures it whole. The marker names the fleet, not a
computer, so every computer of the fleet runs the machine with no adoption question.

A machine is in one fleet at a time. One whose marker names another fleet is not adopted by a `y`: the question asks
you to type its name to take it, which takes it from that fleet; `--adopt` takes it too. A marker that cannot be read,
or names a control VM, is taken only by its name typed. Remove the file by hand and the machine is not adopted any
more: the next deploy asks again.

Once adopted, a machine is run as a VM is, by name: `aw deploy pi`, `aw deploy pi --tags claude_code`,
`aw login pi`, each asking nothing of the marker.

## Its run lock

Two runs never change one machine at once. A deploy, a login or a release takes the machine's run lock before its
first change there and holds it until the run ends: a lock in `/run/agent-warehouse/run.lock`, held by a session of
the run's own and given up when the run ends, or by the machine itself once half a minute passes with no word from
the run. Where another run holds it, a run at your terminal waits, and says so:

```text
pi: waiting for its run lock, which fleet <the fleet's ID>'s run <its ID> (since 14:02:11 UTC) holds.
```

A run with no terminal, an agent's or a control VM's job, does not wait: it changes nothing on that machine, says which
run holds the lock and the command to run again once that run ends. A run that names several machines takes their locks
in one order, whatever order you typed them in: by each machine's own host key, the same in every fleet that reaches it,
so two runs never wait on each other, of one fleet or of two. A machine whose key is not filed yet comes last, by its
name, an order within one fleet alone; should two runs still wait on each other, each says whose run it waits for, and
Ctrl-C ends the wait. Once it holds the lock a run reads the marker again, and where it changed meanwhile, or cannot be
read, it leaves the machine and asks you to run the command again. Should the lock be lost while the run holds it (its
connection to the machine dropped, say), the run says `the run lock on pi was lost` with why, stops as a first Ctrl-C
stops it and fails; a step already under way on the machine may still finish there, and a release begins no further step
and leaves the marker where it is. A release removes the marker only where it is still the one the release read. At its
end a run reads each machine's marker once more, and says so where another fleet's now names it. `aw code` takes no
lock: it writes only your own work there, never what a lock guards.

## Its alias, and `aw code`

A machine's configure ends by writing its SSH alias in the managed SSH config, as a VM's is: its address and port,
the product's known-hosts file under its identity, and its own SSH options, never the VMs' route or jump. `ssh pi` then reaches it, held to the
filed key, and

```bash
aw code pi
aw deploy pi --only ssh-config
```

opens it in your editor, or writes the alias again. A fleet-wide `aw deploy --only ssh-config` writes every machine's
alias beside the VMs', and removes the alias of a machine `machines.yml` no longer lists. SSH options for one machine
are `vm_ssh_options` under `machines/pi` in `.aw/client.yml`'s map `machines`; the ones for every VM never reach a
machine.

## Releasing it

```bash
aw release pi
aw release pi --confirm pi      # with no terminal to ask at
```

At a terminal it asks you to type the machine's name. Then it reads the marker, takes off Remote Control's units, ends
each login this project made there (Claude's, gh's and Tailscale's, each only where the product's marker of it records
the login it made), takes the vault's API key out of `~/.claude/settings.json` where the product wrote it, and removes
the alias and the marker. Before the marker, the automation account is removed through your account's sudo again, where
the machine is opted in or the account is the one the product made: its sudo rule and its keys first, then its
processes, every file of it in `/tmp`, `/var/tmp` and `/dev/shm`, and the account with its home, so that an account made
later with its number finds nothing of it. Where that stops, the marker stays and a release run again goes on; an
`aw-auto` the product did not make is left: said where the machine is opted in, and without a word where it is not. Over
the tailnet the product joined it to, Tailscale's sign-out comes last, after the marker, so that the connection it cuts
ends nothing undone. A login of your own is left, and said. What it installed stays, and the run lists it: the packages,
Docker and containerd running among them, the apt sources with their keys, the sshd drop-ins, the sysctl, the files
under `/etc` and `/usr/local/bin`, Claude Code, `~/.gitconfig`, the checkouts, and `/var/lib/agent-warehouse/`. Remove
any of them by hand.

A machine that does not answer is said, and only its alias is removed. Another fleet's marker, or one that cannot be
read, is released only by its name typed at a terminal. After a release `aw deploy pi` asks the first adoption's `y`
again; take the machine out of `machines.yml` to leave it out of the fleet.

With a control VM, your computer releases the machine itself, with your own sudo, as above; then it tells the control
VM, which records the release and stops trusting the machine's host key. Where the control VM was not told, the run says
so and ends 2: the machine stays released, and `aw release pi --tell` tells it, reaching no machine and reading no
`machines.yml`, so it works too once the machine no longer answers or you took it out of `machines.yml`. It is refused
while the fleet's record still lists pi as handed over or retiring (the list was not written: the run said so, and
`aw release pi` again takes it off).

## A mixed fleet

A fleet with a Proxmox host and machines takes each by name:

- `aw deploy` and `aw deploy --only configure` with no names reach the VMs alone, and `aw login` with none reports
  the VMs': name each machine (`aw deploy pi build-box --only configure`), or a VM and a machine in one run.
- `aw status` reads every machine `machines.yml` lists beside the VMs, as its own account, and says on each machine
  what its marker says wherever a run would refuse it, with the deploy that takes it: not adopted, a thing to do
  (`aw deploy pi` at a terminal, or `aw deploy pi --adopt`); another fleet's, one that names a control VM, one that
  cannot be read, with why, or something standing in its way, each a problem, so the report ends 1; and an adoption
  whose first whole configure has not succeeded yet.
- A machine takes no `--host`, `--cores`, `--memory`, `--disk`, `--start` or `--repos`, and `aw destroy` refuses it.
- A machine is reached at its own address, never through the Proxmox host, and runs with no Proxmox call.

A second computer of the fleet takes each machine's host key from the vault, asking nothing
([A second computer](second-computer.md#adopted-machines)). A computer that is lost is taken out of the machines by
[A lost computer](lost-computer.md#adopted-machines).
