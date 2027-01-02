# Tailscale

You can reach a VM over [Tailscale](https://tailscale.com): it puts each VM on your tailnet - the private
network your other devices are on - so `ssh`, your editor (VS Code's Remote - SSH, or Zed) and a dev
server on any port reach the VM from anywhere, not only from the LAN Proxmox sits on. A VPN you already
run that routes your LAN does that too, with nothing here ([Reaching your VMs from away](remote-access.md)).
Tailscale is optional: `aw init` asks which VPN the VMs join, `none` or `tailscale`, and writes your answer into
the fleet's settings as `vpn: tailscale` or `vpn: none`, which every VM deployed from then on follows, and which you
can change any time (`aw settings vpn --value tailscale`). After `tailscale` it asks for an auth key for the vault
(below), hidden, where the vault holds none and `tailscale_auth_method` is not `web`; Enter goes without one. Until
it is answered, no VM gets Tailscale: `none` is the default. `aw init --tailscale on` or `off` answers it without a
terminal. Off, no VM gets anything of Tailscale's, and a VM it is already on keeps it, unmanaged
([Turning it off](#turning-it-off)).

## Joining a VM to your tailnet

There are two ways in. `tailscale_auth_method` picks: `auto` (the default) is the key when the vault holds
one and the web login otherwise, `key` is the key only (an empty one fails by name, and no VM is ever sent
to a browser), and `web` is the web login only, with a key in the vault left unused.

- **An auth key** (`tailscale_auth_key` in the vault, which `aw init` asks for after `tailscale`, and
  `aw vault tailscale_auth_key` sets). Configuration - `aw deploy`, or `aw deploy alpha --only configure` - joins
  each new VM by itself, with nothing to click. Make the key in Tailscale's admin console (Settings, Keys):
  **reusable** for a fleet, or one-off for one VM; **pre-approved** if your tailnet has device approval
  on; and **tagged** (`tag:claude-vm`, below). Never ephemeral: Tailscale removes an ephemeral node within
  the hour of it going offline, and a VM left stopped would be. The key is only used for a VM's first
  join - a VM that has joined keeps working after the key expires - and it reaches the VM on standard
  input, never on a command line or in a file. The key is sent only to a VM that has never joined:
  [Where a join is recorded](#where-a-join-is-recorded). An OAuth client secret (`tskey-client-...`) works too, with
  `tailscale_advertise_tags` set and `?ephemeral=false` on the secret.
- **The web login**, with no secret at all. `aw login alpha --only tailscale` - and `aw deploy`'s
  step, which starts by itself (`tailscale_login_auto_start`; `false` asks first, and a run with no
  terminal then leaves the VM, saying so) - opens Tailscale's
  sign-in page here (under `login_desktop`, its default; the page is said above the run's live view all the same, on
  a line of its own) and waits up to five minutes
  (`tailscale_login_timeout`) for you to sign in and approve the VM. A VM you approve later joins by itself: the page
  stays valid for 7 days, and the next configure records the login. `aw deploy` leaves out a VM whose Claude sign-in
  you skipped, and says so, with `aw login alpha --only tailscale` to sign it in later. With a
  [control VM](control-vm.md), its page starts the web login too; the sign-in page is shown whole only on your
  computer's own page that started it, never on your phone's, another device's or an agent's, since whoever holds it
  can join the VM to their own tailnet.

Each run says each VM's name and address on the tailnet, and the tailnet itself - so a VM that someone
else's approval put in their tailnet shows:

```
alpha: on Tailscale in the tailnet you@example.com as alpha.tail1234.ts.net (100.101.102.103).
```

An agent that reads the line through the agents' server is handed `<account>` in the tailnet's place
([What the agent reads](agents.md#what-the-agent-reads)).

## Where a join is recorded

Once a VM's Tailscale has had a login - by the key, the web login or by hand - or a sign-in of the project's has
started on it, the VM's record in Proxmox keeps it, as the line `joined: tailscale`, written by the first
`aw deploy` or `aw login alpha` to see it. The record is a block in the VM's notes, where the VM cannot change it
([Which VMs are the fleet's](vms.md#which-vms-are-the-fleets)), and whether the VM joined before is read from it
alone, never from the VM, whose root can make `tailscale` say anything to be handed the fleet's key. Among the
record's other lines, it reads:

```text
agent-warehouse record (format 1)
kind: vm
...
joined: tailscale
...
end of agent-warehouse record
```

The key is never sent to a VM whose record says it joined, even if it is logged out: only something on the VM logs
it out, and the key would then let it join devices of its own. Sign such a VM in by the web login, or, where the
logout was yours, delete the `joined: tailscale` line from the record in the VM's Notes in Proxmox to let the key
join it once more, leaving the rest of the record as it is: a record the engine cannot read is refused, and never
rewritten. A login no run has seen - made by hand on the VM and logged out before the next run - leaves no record.
`aw login` with no name only reads, and records nothing.

## Connecting

From any device on the tailnet: `ssh dev@alpha.tail1234.ts.net` (or its `100.x` address),
your editor to the same host, `http://alpha.tail1234.ts.net:3000` for a dev server. It is the
same sshd and the same keys as on the LAN (`vm_ssh_public_keys`). With `claude_ssh_host_domain:
tail1234.ts.net`, a setting of the host's, the aliases this project writes and `aw code` use
`<VM name>.tail1234.ts.net` in place of the LAN address; the computer you run `aw` on must be on the tailnet then,
and `aw` itself keeps reaching each VM at its LAN address. Not where the VMs are reached through the Proxmox host
([Reaching your VMs from away](remote-access.md)), whose sshd would resolve the name: there the aliases name each
VM's address. That is the VM's tailnet name only when the VM joined under its own name: a VM name that is
not one DNS label joins under a cleaned-up one (`alpha.lab` as `alpha-lab`), and a name already taken gets
a suffix (`alpha-1`). The report shows the name each VM has; `tailscale_hostname`
([Other settings](#other-settings)) asks for another.

## Keeping an agent VM off your other devices

A new tailnet's policy lets every device reach every other - its one rule has `"src": ["*"]`, and `*`
matches tagged devices too - and these VMs run an AI agent with passwordless sudo. With a tagged key, one
edit to the policy (Access controls in the admin console) keeps your devices reaching the VMs while a VM
can open no connection at all. **Merge** it into your policy; never paste it over the whole file, and
never as `"acls": []`, which cuts off every other device you have:

```jsonc
{
  // The VMs' tag. An admin owns it, and so can also apply it at a web login.
  "tagOwners": { "tag:claude-vm": ["autogroup:admin"] },
  // The default rule, its source narrowed from "*" to your own devices: they still reach
  // everything, the VMs and every port on them included; a tagged VM is no source, so it reaches nothing.
  "acls": [ { "action": "accept", "src": ["autogroup:member"], "dst": ["*:*"] } ],
  // Run on every save: an edit that lets a VM reach your devices, or another VM, is refused.
  "tests": [ { "src": "tag:claude-vm", "deny": ["you@example.com:22", "tag:claude-vm:22"] } ]
}
```

Put your own address in the test. Any other rule whose source is `*`, or names the tag, undoes the edit,
and the test makes the console refuse such a change when you save it. A policy that already narrowed the
default rule needs only the tag owner and the test. A VM joined by the web login is your own device and
reaches what your other devices reach; to isolate one, set `tailscale_advertise_tags: [tag:claude-vm]`
before signing it in - as an admin, you can apply the tag at the login. On the VM itself, sudo can always
log it out or read its node keys: only the tag and the policy bound what it can reach.

**Tailscale SSH** (`tailscale_ssh: true`) answers port 22 on the tailnet address instead of sshd,
authorised by your policy, which then needs an `ssh` rule:
`{"action": "accept", "src": ["autogroup:member"], "dst": ["tag:claude-vm"], "users": ["dev"]}`. Every
configure holds each VM to the value you set, both ways.

## DNS

The VM keeps the resolver DHCP gave it (`tailscale_accept_dns: false`), and your devices still
reach it by its tailnet name. With `true` it takes your tailnet's DNS settings - and a tailnet that
overrides local DNS then answers every lookup on the VM, from nameservers that, if they are on the tailnet,
a VM the policy above isolates cannot reach.

## Other settings

`tailscale_login_server` points the VMs at another control server, such as Headscale; empty, the
default, is Tailscale's own. The web login then opens a page only when it is under that server.
`tailscale_accept_routes: true` has the VMs use the subnet routes other devices on the tailnet
advertise; it is off by default. `tailscale_hostname` is the machine name each VM asks for, by default
the VM's name made one DNS label (`alpha.lab` and `my_vm` become `alpha-lab` and `my-vm`). It is one VM's
own, kept in the fleet's `settings.yml` under `machines`, by `<host>/<vm>`, or given with `--set` for one run:

```yaml
machines:
  pve/alpha:
    tailscale_hostname: dev-alpha
```

Every Tailscale setting, with its default, is in [Settings](../reference/settings.md#tailscale).

## What a configure touches

Only the Tailscale it installed. A Tailscale you installed on a VM yourself -
the package, the snap or Tailscale's static binaries - is left exactly as it is,
and reported while Tailscale is on; off, `aw deploy` says nothing of
it. To hand one to this project, run `sudo tailscale logout` on the VM
and remove it the way you installed it; for the package that is `sudo apt purge tailscale` - purge, so the
next install does not start under the old login.

A login you made by hand on a Tailscale this project installed keeps its own settings, and when its key
expires `aw login alpha --only tailscale` and `aw deploy` leave it for you to sign in again the way you made it,
rather than put this project's settings over it. A sign-in this project started is its own, however late
it ends - a page you approve after the run, or a join with the key that ran out of time - and so is a
login made by hand while that page still waits, which cannot be told from it; a join with the key that
Tailscale refused is over, and leaves nothing waiting. How a configure tells its own login from yours - two
markers under `/var/lib/agent-warehouse/` on the VM, one for the install and one for the login it made - is in
[§16.10](../architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2).

Log upload to Tailscale is on, as Tailscale ships it; `tailscale_upload_logs: false` turns it off from
the daemon's first start, which also ends Tailscale's technical support for the VMs.

If installing Tailscale fails - its package site out of reach, say - the VM is configured otherwise and
keeps its alias, `aw deploy` still signs it in and opens it, and the run fails at its end with
`aw deploy alpha --tags tailscale`; Tailscale's repository is taken back out, so `apt` on the VM
works as before.

## Turning it off

`vpn: none` (`aw settings vpn --value none`) puts Tailscale on no VM deployed from then on, and takes it off
none: choosing a VPN never removes one. On each VM this project installed Tailscale on,
`aw deploy alpha --only configure` says it is left as it is, unmanaged - still running and joined, with nothing of
this project's keeping its settings - and `aw status` shows it unmanaged. `vpn: tailscale` manages it again. A
Tailscale you installed yourself is left alone, as ever.

One VM stays off the tailnet where the deploy that creates it has `--set vpn=none`, which its record keeps: an agent may
ask it for a VM it makes, and for no other
([A VM with nothing of yours on it](agents.md#a-vm-with-nothing-of-yours-on-it)). You may too with no control VM, whose
deploys take no `vpn` from you, and there `--set vpn=tailscale` joins such a VM later; on a VM that exists, `--set
vpn=none` is for that run alone.

To take it off a VM, by hand, on the VM:

```
sudo tailscale logout
sudo apt-get remove -y tailscale
sudo rm -f /etc/apt/sources.list.d/tailscale.sources \
  /etc/systemd/system/tailscaled.service.d/10-agent-warehouse.conf \
  /var/lib/agent-warehouse/tailscale-installed /var/lib/agent-warehouse/tailscale-joined
sudo systemctl daemon-reload
```

Then delete its device in the admin console (Machines): a logged-out device stays there, and holds its name.
`aw destroy` does all of it for a VM it deletes ([Removing devices for you](#removing-devices-for-you)).

The VM's record keeps `joined: tailscale`: the project never takes it off, since only you can say the logout was
yours. Turned back on, the VM is signed in by the web login under `auto`, and under `key` the run stops and names
the record. For one more join with the key, delete that line from the record
([Where a join is recorded](#where-a-join-is-recorded)).

## Removing devices for you

A logged-out device stays in the admin console until it is deleted, and
holds its name: a VM built again as `alpha` joins as `alpha-1`, for good. With an API credential the
project deletes the device itself when `aw destroy` deletes the VM. Put either credential below in the vault
(`aw vault tailscale_api_token`, say), and that is all: it is used as soon as it is there, and every call is made
from this computer, so it never reaches a VM.

| Credential | Where | Made in the admin console |
|---|---|---|
| An API access token | `tailscale_api_token` | Settings, Keys, *Generate access token*: a `tskey-api-` token, which lasts at most 90 days and can delete any device you can |
| An OAuth client | `tailscale_oauth_client_id` and `tailscale_oauth_client_secret`, both in the vault | Settings, OAuth clients, with the `devices:core` scope: it never expires, but Tailscale scopes it to the tags you give it, which may keep it from deleting a device without them, such as one joined by the web login |

With neither, the device is only logged out, and the run names it to delete by hand. With both, the API
access token is used, since it can delete every device this project makes. `tailscale_api_auth_method`, a
setting of the fleet's, overrides that choice: `token` or `oauth` uses that credential only, and `none` leaves the
credentials in the vault unused. Its default, `auto`, is what this section describes.

A deletion Tailscale refuses is said, with the device to delete by hand, and the rest of the run goes on.

Which device is deleted is decided here, not by the VM: the VM reports its node's ID, and the device under
it is deleted only when it is named as this project asked the VM to join - `alpha`, or `alpha-1` where
Tailscale renamed a name taken - and never when that name is the one another VM joins as, of this host or
of another host of the fleet, or a listed machine: `web` deleted is never `web-2`'s device, whatever ID `web`
reports. A VM with a `tailscale_hostname` of its own goes by that name, or by its plain one where it joined
before it was given another, and a name another machine has of its own is never matched. Where it holds the
VM's name, the other VMs' names are made as it makes this VM's too (`dev-web-2` beside `dev-web`); a name given
to two VMs alike, or two VMs whose names make one machine name (`alpha.lab` and `alpha-lab`), leaves the
device to delete by hand. So does a name still kept for a VM that is gone: take its lines out of
`settings.yml` with it. Do not give a VM another VM's name with a number after it (`web-1` beside `web`),
which reads as the name Tailscale gives the other when its own is taken. Anything else is said, with where to
find the VM's own device.

A `tailscale_hostname` of a VM's own given, or changed, after the VM joined is applied by its next configure,
which renames it in the tailnet: a bookmark or an `ssh` line of yours by the old name stops working. That holds
for a VM whose own name an older release, which ignored it at a computer, left unused.

## Rebuilding a VM

Delete the old device first - `aw destroy` does with a credential above, and says
so otherwise - or the new VM joins as `alpha-1`; a configure that finds the name taken says so.

## See also

- Settings: [Tailscale](../reference/settings.md#tailscale) and
  [Secrets: Tailscale](../reference/settings.md#secrets-in-the-vault)
- Role: [`tailscale`](../reference/roles/tailscale.md), which installs the package
- How it works: the join and the web login in
  [§16.10](../architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), the record
  and a destroy's release in [§16.4](../architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb),
  and Tailscale's API calls in
  [§16.7](../architecture/engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)
