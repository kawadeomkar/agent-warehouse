# Architecture

How `agent-warehouse` is built and why. The rest of this wiki is the user manual, `CONTRIBUTING.md`
the workflow, `SECURITY.md` the threat model; these pages are the technical reference behind all
three, and the source of truth when they disagree. They keep the numbering of the single
`ARCHITECTURE.md` they began as, which code comments cite ("`docs/architecture/roles.md`
[§5.5](roles.md#55-claude_code--install-claude-code)"):
sections 1 to 3 are on this page, and each later section is a page of its own, but for §16, each of whose sections is a
page of `engine/`, listed in [§7](custom-code.md)'s table.

**Contents**

1. [Purpose and scope](#1-purpose-and-scope)
2. [System overview](#2-system-overview)
3. [The identity model](#3-the-identity-model)
4. [Lifecycle and control flow](lifecycle.md)
5. [Roles](roles.md)
6. [Variable architecture](variables.md)
7. [Custom code](custom-code.md)
8. [Convergence and idempotence](convergence.md)
9. [Failure modes](failure-modes.md)
10. [Security model](security-model.md)
11. [Testing architecture](testing.md)
12. [CI](ci.md)
13. [Toolchain](toolchain.md)
14. [File map](file-map.md)
15. [Design decisions](decisions.md)
16. The engine, a page a subpackage: [16.1](engine/1-the-two-engines.md) to [16.12](engine/12-handover.md)

---

## 1. Purpose and scope

Create Ubuntu VMs on a Proxmox VE host and set them up as Claude Code development machines. One program, `aw`, does
it: `aw deploy` builds the base template when it needs one, creates and configures the VMs, signs them in and opens
one in your editor; `aw destroy` saves what of a VM's Claude Code sessions exists only there, releases it from its
sign-ins and deletes it; and `aw status` reports on them without changing anything. Each command runs the engine in
its own process on the person's own computer (macOS or Linux), does its work and ends: nothing of the product is
resident, on the computer or anywhere else.

**In scope:** what `aw init` makes on a Proxmox host to work in (a pool, a role, a user and one token, made with the
administrator's authority on the person's yes); building the base template and cloning VMs from it into the fleet's
pool; cloud-init's user, keys and network; the system layer inside each VM (Ansible, run as a child of the command);
Claude Code and Remote Control; a GitHub account's repositories cloned; the sign-ins to Claude, GitHub and Tailscale;
the SSH aliases and the editor's window on this computer; carrying Claude Code's sessions between this computer and a
VM; releasing and deleting VMs safely; agents in Claude Code driving the same verbs through an MCP server; and a fleet
spread over several Proxmox hosts.

**Deliberately out of scope:** managing the Proxmox host itself beyond what `init` makes there and the base template;
networking (no bridges, no VLANs, no static addresses); storage provisioning; backups; and anything that needs a
process left running between commands, which is the add-on's, a control VM ([§16.11](engine/11-control.md)).

**The governing constraint** is that the repository must be shareable. Nothing environment-specific is ever
committed: a fleet's files live in `.aw/` at the top of a checkout, which git ignores, or in the person's own
configuration folder for an installed program; a Proxmox host's address is the one address anyone supplies, kept in
that host's `host.yml`; the secrets are one file encrypted whole, whose key is kept apart from it. Every VM's address
is assigned by DHCP and read back at run time.

---

## 2. System overview

Four actors, and the vendors' services:

| Actor | What runs there | How it is reached |
|---|---|---|
| **The computer** (the person's own, macOS or Linux) | `aw`: the engine in each command's own process, OpenSSH and `ansible-playbook` as its children, the browser a sign-in's page opens in, the editor's window | local |
| **Proxmox host** | the API the engine drives with its one token; the script `init` runs as root; the base template's build; the hop to the VMs, where they are reached through it | HTTPS to the API, its certificate held to what the fleet keeps; SSH as root for `init`'s script and the template's build; SSH to the hop |
| **VMs** | cloud-init, the QEMU guest agent, `sshd`; the system layer's play, the helper `aw` sends on standard input, Claude Code and Remote Control, `gh`, Tailscale | SSH as the VM's one account, at the address its guest agent reports, straight or through the host |
| **The editor** (VS Code or Zed), on the computer | the window; its server and terminal run on the VM, VS Code's extensions too | SSH, through the alias `aw` keeps in `~/.ssh/agent-warehouse.conf` |

The computer reads the vendors' documents and verifies them, and what a host or a VM fetches is held to what it
verified: Ubuntu's checksum list for the base image is verified here, and the host's own fetch of the image is held to
its digest; Claude Code's release manifest and Anthropic's signature of it are verified here, and each VM downloads the
binary with its own `curl`, its SHA-256 held here to the manifest's. Each VM clones its repositories from GitHub and
joins Tailscale itself; Tailscale's API, for the device a destroy releases, is reached from here. A sign-in's page opens
in the computer's browser.

```mermaid
flowchart TB
    subgraph C["The computer (yours)"]
        AW["aw<br/>one process a command"]
        FILES[".aw/<br/>the fleet's files, its vault, the run records"]
        SSHC["~/.ssh/agent-warehouse.conf<br/>Host alpha"]
        VSC["Editor<br/>VS Code Remote - SSH, or Zed"]
    end
    subgraph P["Proxmox VE host"]
        API["REST API :8006<br/>one token, on the fleet's pool"]
        ROOT["sshd as root<br/>init's script, the template's build"]
        HOP["sshd, the hop<br/>where the route goes through the host"]
        TPL["base template 9000"]
        VM1["VM alpha<br/>pool member, record in its notes"]
        VM2["VM beta<br/>pool member, record in its notes"]
    end
    subgraph V["The vendors"]
        UB["Ubuntu<br/>the image, its checksum list"]
        ANT["Anthropic<br/>Claude Code's release"]
        GH["GitHub"]
        TS["Tailscale"]
    end
    DHCP["Your LAN's DHCP server"]

    FILES -->|"the hosts, the settings, the vault's secrets"| AW
    AW -->|"clone, configure, start, read"| API
    AW -->|"init's script, the build"| ROOT
    ROOT -->|"builds, from the image held to its digest"| TPL
    UB -->|"the image"| ROOT
    AW -->|"the checksum list and its signature, verified"| UB
    AW -->|"the release's manifest and its signature, verified"| ANT
    TPL -.->|"full clone"| VM1
    TPL -.->|"full clone"| VM2
    DHCP -->|"lease"| VM1
    DHCP -->|"lease"| VM2
    VM1 -->|"guest agent reports the address"| API
    AW -->|"SSH: the system layer, the helper, the sign-ins"| VM1
    AW -.->|"SSH, where the route goes through the host"| HOP
    HOP -.->|"forwarded"| VM2
    AW -->|"alias per VM"| SSHC
    SSHC -->|"read by the editor's ssh"| VSC
    VSC -->|"SSH: editor, terminal, claude"| VM1
    VM1 -->|"Claude Code's binary, held to its digest"| ANT
    VM1 -->|"clones"| GH
    VM1 -->|"joins"| TS
    AW -->|"a destroyed VM's device released"| TS
```

**One process a command.** `aw` parses the words against the one table of verbs and options and refuses a wrong one
before any engine is loaded ([§16.3](engine/3-cli.md)); a verb that changes something is a run, with a record and a
text log in the state folder, the kernel's file locks to keep two runs apart, and NEXT STEPS at its end
([§4.16](lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end)). The workflows are plain Python, one
module a verb ([§16.4](engine/4-engine.md)), over a typed Proxmox client ([§16.5](engine/5-pve.md)), OpenSSH as a
child ([§16.6](engine/6-ssh.md)) and one HTTPS transport for the vendors ([§16.7](engine/7-vendors.md)). Ansible
runs only for the system layer inside a VM, as a child process; everything after it on the VM is plain code
([§16.10](engine/10-guest.md)).

**Where the state lives.** Proxmox holds what the fleet is: the pool, and in each VM's notes its record. The computer
holds how to reach it and what it may use:

| What | Where | Holds |
|---|---|---|
| The fleet's folder | `.aw/fleet/` in a checkout | `fleet.json` (the fleet's ID), `settings.yml`, `hosts/<name>/` (each host's `host.yml`, settings and certificate anchor), `vault.age` (the secrets and each VM's SSH host key, encrypted whole) |
| The computer's own | `.aw/client.yml` | this computer's settings, the current host; never copied to another computer |
| The vault's key | `.aw/vault-key`, or a command the person names | the key `vault.age` is sealed to, outside the folder a person copies |
| The state folder | `.aw/state/` | each run's `job.json` and lock, the text logs, the lock files, `status`'s cache of apt's answers, this computer's ID |
| The product's SSH files | `~/.ssh/agent-warehouse.conf`, `~/.ssh/agent-warehouse.known_hosts` | one alias a VM; each VM's host key, under its identity |

An installed program keeps the same files under the person's configuration, state and data folders
([§16.9](engine/9-fleet.md)). No list of the VMs is kept on the computer: each run reads the pool again.

The engine never learns a VM's address from configuration. It learns it from the QEMU guest agent, which is the
only portable way to read a DHCP-assigned address out of a VM that Proxmox itself did not assign, and holds it against
every other running member's, so that a VM is never given its sibling's address.

---

## 3. The identity model

Separate identifiers, each owned by a different party. Understanding who owns what explains most of the design.

| Identifier | Assigned by | Used for | Kept |
|---|---|---|---|
| **Name** (`alpha`) | the person (`aw deploy alpha`) | the key every command takes; the lock of a machine; the alias | in Proxmox, as the VM's name, and in its record |
| **VMID** (`9001`) | Proxmox: the next free one, asked under the host's `nextid` lock | the API's calls | in Proxmox; in the run's record while its clone is in flight |
| **SMBIOS UUID** | Proxmox, at the clone | the VM's identity, `agent-warehouse-<uuid>`: its host key, its run events, its record | in Proxmox, in the record, in the known-hosts file and the vault |
| **Address** (`192.0.2.51`) | the LAN's DHCP server | SSH | nowhere but the alias's `HostName`, read from the guest agent each run |
| **Pool** (`aw-fleet`) and its **mark** | `aw init`, with the administrator's authority | what is the fleet's, with the record; which fleet it is | in Proxmox: the pool, and its comment `agent-warehouse fleet=<id> controller=none` |
| **Record** | the engine | ownership, the VM's stage, what it was made with | in the VM's notes in Proxmox |
| **Fleet ID** | `aw init`: a random UUID | which fleet a pool belongs to | `fleet.json`, and the pool's mark |
| **Host name** (`lab`) | the person, at `aw init` | which Proxmox host a run is against (`--host`) | the fleet's folder, `hosts/<name>/` |
| **Label** (`agent-warehouse`) | the engine, the setting `vm_label` | the tag a person sees in Proxmox's list | on the VM; it decides nothing |

**Ownership is the pool and the record.** A VM is the fleet's to change when it is a member of the fleet's pool and its
notes carry a record of this engine's that names the VM's own SMBIOS UUID, and never because of a tag or a name:
`lib/claude_vm/pve/ownership.py` is the one rule, which every workflow and `status` judge by ([§16.5](engine/5-pve.md)).
It refuses a guest that is no VM, a template, a member that could not be read, one with no record whatever tags it
carries, a record of a template, a golden image or a build on a VM that is no template, a record that names another VM's
UUID (a copy: a clone sent without notes of its own carries its source's), a VM's record that names no stage, a VM with
no SMBIOS UUID, and two members of one UUID, both. There are two exceptions. A clone's first form, which names no UUID
yet, is owned only by the run that cloned it, by its own job and its own clone's task, and, where that run was lost (its
process gone with no end written), by this computer's next deploy of its name; any other run, `aw destroy` with its
override among them, is refused it with the line to delete that VMID in Proxmox. And `destroy_allow_unrecorded`,
destroy's override, lifts the one refusal of a member with no record, for a deletion alone: `aw destroy` then deletes
such a member where it has an SMBIOS UUID no other member shares, while a template, a member unread, one with no UUID
and twins are refused all the same, and a record of any form is judged as ever
([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)). Beside the rule, `lib/claude_vm/pve/ownership.py` has
the golden image's own roads ([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)), each held to a record of
this engine's: a run writes, stops and deletes its own build VM (`built`), held by its own job and its own clone's task
until the build's record is written and to that record naming the VM's own UUID after; it converts that VM to the golden
template (`building`) only from a fresh read of a record naming the VM's own UUID; and any run deletes an image of this
engine's by its age (`aged`), a golden template or a build VM a run left, only where its record names its own UUID. A
write to a VM takes only what the rule or one of those roads returned, and is held to the VM's SMBIOS UUID, read again
just before the write, so no write reaches a VM that took the VMID since. A deletion, a conversion and a write of the
changes a decision was made on are held besides to the configuration's digest of the read that decision was made on; an
edit of the record or the settings, and a resize, send the digest of their own fresh read, so a change made in between
is read again.

**The record is the VM's own, in its notes.** It is one block of `key: value` lines between
`agent-warehouse record (format 1)` and `end of agent-warehouse record` (`lib/claude_vm/pve/record.py`); every other
line of the notes is a person's, kept byte for byte. It says what the VM is (`vm`, `build`, `golden` or `template`),
the UUID it was written for, the name asked for, its stage, whether its first start went well (`provisioned`) and its
host key was filed (`keyed`), its own list of repositories and its size, the digest it last converged to, the VPNs a
login was seen on, whether an agent's run made it, and the run on it now (`job`). Its stages:

```mermaid
stateDiagram-v2
    [*] --> cloning: aw deploy, the clone sent with the record's first form
    cloning --> unfinished: its UUID read and the record written, by the run that cloned it or, where that run was lost, this computer's next deploy of its name
    cloning --> [*]: deleted by hand in Proxmox, since aw destroy refuses it
    unfinished --> unfinished: settings, start, address, host key (provisioned, keyed)
    unfinished --> finished: a configure of every part
    finished --> finished: aw deploy again: what differs converged
    unfinished --> [*]: aw destroy
    finished --> [*]: aw destroy
```

A run cut after the record's write leaves a member whose record says where it got to, and `aw deploy alpha` again
resumes from there. One cut before it leaves the clone in its first form: this computer's next deploy of its name takes
it up where the run that cloned it was lost, and in every other case it is deleted by hand in Proxmox, as the refusal
says ([§4.2](lifecycle.md#42-a-vm-made-the-clone-its-record-its-start-and-its-host-key)).
`lib/claude_vm/engine/record.py` is the record's one writer, under the configuration's digest, so a person's edit in
Proxmox's page between its read and its write is read again and kept.

**The name is the key a person types.** A run looks a VM up by its name among the pool's members and creates one only
where no member carries it, which is what makes running it again a no-op. A name two members carry is refused, and so
is a name that is one of the fleet's hosts' or one `ssh` would take for another host. A deploy asks every other host
of the fleet whether the name is a VM of its pool before it creates one there.

**The UUID is the identity.** What the engine keeps of a VM outside Proxmox is filed under `agent-warehouse-<uuid>`,
never under an address or a name: its SSH host key in the product's known-hosts file and in the fleet's vault, the
alias's `HostKeyAlias`, a run's events. A VM deleted leaves its key filed under an identity no later VM has; a VM made
later at the same address or with the same name is a new identity, whose key is taken at its first use.

**Proxmox is the register.** The computer keeps no list of VMs: a VM deleted in Proxmox's page stops appearing, and
there is nothing to reconcile. What the computer keeps is how to reach the fleet (the hosts, the settings, the
secrets) and what its own runs did.

**The mark names the fleet.** The pool's comment carries `agent-warehouse fleet=<id> controller=none`
(`lib/claude_vm/fleet/mark.py`). A run that changes something reads it first: a pool with no mark, a mark of another
fleet, or one that names a control VM refuses the run. It names the fleet, never a computer, so a second computer
that holds a copy of the fleet's folder is not refused. The mark is no secret: it holds the fleet's ID alone, and is
read by whoever may read the pool, which a token may only with `Pool.Audit` on it from Proxmox VE 9.2.27 (any token
on 9.2.21: [One account, one token](security-model.md#one-account-one-token)).

**One token on the pool.** Each host has one token, `agent-warehouse@pve!aw`, holding the engine's role on the pool, the
storage for VM disks, the bridges a clone uses and the node; under `proxmox_audit_scope: node` (the default), `VM.Audit`
on `/vms`, so that `status` shows the node's other VMs; and, where `proxmox_template_custom` names a template outside
the pool, `VM.Audit` and `VM.Clone` on it (`AgentWarehouseClone`). Under `pool` its writes and its reads of single VMs
stay within the pool and that template; under either scope, `Sys.Audit` on the node, which `status` needs for the node's
capacity, also reads the node's report, which holds every guest's configuration. The label and the record guard the
fleet's own runs against mistakes, not against another administrator of the host: anyone who may write a VM's notes and
put it in the pool can make it look like the fleet's, and on a shared host every member the token reads with a record is
treated as the fleet's.
