# Reaching your VMs from away

The VMs are on the LAN your Proxmox host is on, at the addresses its DHCP gives them, and every `aw` command reaches
Proxmox's API and the VMs there. Away from that LAN you need a way back to it: a VPN of yours that routes the LAN,
which needs nothing from this project; the Proxmox host on your tailnet alone, which the project then goes through to
reach the VMs; or Tailscale on each VM.

## A VPN that routes your LAN

If a VPN you already run routes your LAN to your devices - WireGuard on your router, a Tailscale subnet router, any
other - set `vpn: none`, the default, and that is all. Your laptop reaches the VMs at their LAN addresses wherever the
VPN reaches it, so the SSH aliases this project writes, `aw code` and your editor work the same at home and away.

What this project reaches, so what your VPN's rules must let through:

| From your machine to | Port | For |
|---|---|---|
| the Proxmox host | 8006 (`api_port` in its `host.yml`) | Proxmox's API: every `aw` command |
| the Proxmox host | 22 (`ssh_port` in its `host.yml`) | root SSH: `aw init`'s checks, and building the template; with the route through the host, every connection to a VM ([below](#your-proxmox-host-on-your-tailnet-and-no-subnet-router)) |
| each VM | 22 | SSH: configuration, the sign-ins, `aw code`, your editor |

And whatever else you work on there, such as a dev server's port.

### Giving someone else access

The same route: a peer on your WireGuard server, or an invitation to your tailnet behind its subnet router - not a
shared machine, which carries no subnet routes - with rules that let them reach only the ports above.

- The VMs' addresses come from your DHCP pool, among your own devices', so no rule can name the VMs alone; a bridge
  or VLAN of their own (`proxmox_bridge`) puts them on one subnet to route and to firewall.
- A LAN of theirs on the same subnet as yours cannot reach it: their machine routes those addresses at home.

## Your Proxmox host on your tailnet, and no subnet router

Where your machine reaches the Proxmox host - over Tailscale, say - but not the network its VMs are on, every SSH
connection to a VM goes through the host's own sshd, as a forward: configuration, the sign-ins, `aw code`,
`aw destroy`'s save, `aw status`, and the alias your editor and `ssh` use. `vm_ssh_route` decides. It is this
computer's own, for each host (`aw settings vm_ssh_route --value host` writes the current host's, `--host <name>`
another's), since another computer with a copy of the fleet may reach the VMs its own way:

| `vm_ssh_route` | Reaches each VM |
|---|---|
| `auto` (the default) | through the Proxmox host where every address `ssh` dials for the host is a tailnet one (`100.64.0.0/10`, `fd7a:115c:a1e0::/48`, as a MagicDNS name or your own name for one resolves), straight to its address otherwise; worked out at each run |
| `host` | always through the Proxmox host |
| `direct` | always straight to its address |

There is no fallback either way: a host the route goes through that cannot be used - no SSH to it, forwarding off -
stops the run, saying what the host said, before any VM is reached. A VM's address is never dialled from wherever your
laptop is. Where a VPN of yours routes the VMs' network, or you reach them by a jump of your own, set
`vm_ssh_route: direct`. A VPN that reaches only the host, such as WireGuard to it alone, is not recognised: set `host`.

- **The API's certificate.** Every `aw` command reaches Proxmox's API at the `address` in the host's `host.yml`, and
  the certificate it presents there is always checked: by that name, where this computer's certificates or the CA the
  host keeps verify it, or by its fingerprint, where `aw init` kept the node's own certificate, whose name is then not
  checked. The certificate Proxmox makes names the node's own name and its LAN address, never a tailnet address or a
  `.ts.net` name. Given such an address, `aw init` reads the host's certificate files over root SSH - or, without it,
  shows the fingerprint and keeps it on your yes - and keeps the node's own certificate, held to its fingerprint, so
  the API and `ssh` both reach the host at that address from then on. Two things follow. A certificate renewed on the
  host is refused, nothing sent, until `aw init` reads the new one and asks before it keeps it in the old one's place.
  And an address changed by hand in `host.yml`, where the name is checked and the certificate does not name it, is
  refused until `aw init` has run for it. The other ways: keep the node's own name in `address`, `pve` say, which
  MagicDNS resolves to its tailnet address where the host's Tailscale machine name is the node's; and a `Host pve`
  block's `HostName` in your own `~/.ssh/config`, which steers `ssh` alone - root SSH and the hop, never the API.
  `auto` reads where `ssh` dials, so a `HostName` there that is the LAN address makes it reach the VMs straight, away
  from home too.
- **Who the hop is.** The Proxmox host as `ssh` reaches it: its `address`, `ssh_user` (`root`) and `ssh_port` (22)
  from its `host.yml`, with this computer's `ssh_identity_file` for it, or another account on it, `jump` in its
  `host.yml`: `jump: forwarder`. An account only - `user@host` is refused by name - since the hop is always the
  hypervisor.
- **A forwarding-only account is recommended**, to an owner too: through the host, a connection kept for two minutes
  after a run runs commands as that account for any process of yours while it lives. One that may only forward is
  worth nothing else; the lines for the host's sshd are below. The project never makes the account.
- **The aliases** gain one line, `ProxyJump root@pve` (the hop's account and address, its port where it is not 22),
  so `ssh alpha` and your editor go the same way. A `ProxyJump` carries no key: where `ssh_identity_file` names one
  for the host, a run says the lines to add to `~/.ssh/config` if your `ssh` would not offer it there.
- **A jump of your own** for a VM - a `ProxyJump` or a `ProxyCommand` in `vm_ssh_options`, or in a block of your own
  `~/.ssh/config` for the VM's address - is that VM's route, and the run says so; the project adds no hop to it
  ([Your own SSH settings](#your-own-ssh-settings)).
- **Names.** Through the host a VM is reached at its address: `claude_ssh_host_domain` is not used, since the host's
  sshd would resolve the name.
- **What it needs on the host.** Forwarding allowed to the VMs (`AllowTcpForwarding`, `PermitOpen`), and the host able
  to reach them: a VM on a bridge the host has no address on, or behind a firewall rule that admits your laptop and not
  the host, needs `direct`. A host running Tailscale's own SSH server answers port 22 itself, and its policy decides
  forwarding.
- **A VM that does not answer** through the host shows as a closed connection or a time-out; `aw status <vm>` says
  what the host reports for it. `aw destroy` asks the host about such a VM before it deletes it: one the host says
  refuses the connection or is silent is deleted unsaved, and one the host will not forward to, or whose connection
  fails or stalls there, is kept, neither released nor deleted, and its line says so
  ([Reaching a VM](destroy.md#reaching-a-vm)).
- **`tailscale_accept_routes`** on, where the host advertises the VMs' own network to the tailnet: each VM then routes
  that network through Tailscale, its replies to the host's address on it among them, so a connection through the
  host breaks. Leave it off for such VMs.

The forwarding-only account, `forwarder` here, made on the host with no shell and your key in its `authorized_keys`,
and these lines at the end of the host's `/etc/ssh/sshd_config` (`PermitOpen` may list the VMs' network instead):

```
Match User forwarder
    AllowTcpForwarding local
    PermitOpen *:22
    PermitTTY no
    X11Forwarding no
    ForceCommand /bin/false
```

## Your own SSH settings

Where a jump, a port, an account or a key of your own is set, for the Proxmox host and for the VMs:

| What | For the Proxmox host | For the VMs |
|---|---|---|
| The account | `ssh_user` in its `host.yml` (`root`), and `jump` for the hop where it is another | `vm_user`, the fleet's setting (`dev`) |
| The port | `ssh_port` in its `host.yml` (22), for root SSH and the hop | 22, always |
| The key | `ssh_identity_file`, this computer's for each host | `claude_ssh_identity_file`, this computer's: the key the aliases name and every connection offers |
| A jump | a block of your own `~/.ssh/config` for its address | `vm_ssh_options`, for every VM or one, and `claude_ssh_options` for the aliases |
| Other options of `ssh`'s | a block of your own `~/.ssh/config` for its address | `vm_ssh_options`, and `claude_ssh_options` for the aliases |

Empty, a key setting lets `ssh` pick, from your agent, `~/.ssh/config` or its own defaults. `ssh_executable` names
the `ssh` program every connection runs, where it is not the one on your `PATH`.

**`vm_ssh_options`** is a mapping of `ssh`'s option names to values, given to every connection this project makes to
a VM after its own options, so an option of yours changes what the product leaves and never what it pins:

```console
$ aw settings vm_ssh_options --value ProxyJump=me@bastion.example
```

writes it for every VM, at the top of this computer's `.aw/client.yml`. For one VM, write it there by hand, under
`machines` by the VM's host and name, which outranks the one for every VM:

```yaml
machines:
  pve/alpha:
    vm_ssh_options:
      ProxyJump: me@bastion.example
```

and for one run, `aw deploy alpha --set vm_ssh_options=ProxyJump=me@bastion.example`. A VM given a jump - a
`ProxyJump` or a `ProxyCommand` - takes no hop through the Proxmox host, whatever `vm_ssh_route` says, and, where the
route goes through the host, the run says it was reached by a jump of its own; so does a VM whose address a block of your own `~/.ssh/config` gives one, which
the run asks `ssh -G` for. A run refuses, by name and before it connects, an option the product writes itself
(`HostName`, `User`, `Port`, `IdentityFile`, `ForwardAgent`, `HostKeyAlias`, `UserKnownHostsFile`, `CheckHostIP`,
`UpdateHostKeys`, `BatchMode`, `ControlPath`, `ControlMaster`), one that would hand the host key's check a key of
another file (`GlobalKnownHostsFile`, `KnownHostsCommand`), `StrictHostKeyChecking` as anything but `yes`, and one that
would undo what every connection holds (`RemoteCommand`, `LocalCommand`, `ForwardX11` and the like).

**The aliases** do not read `vm_ssh_options`: `claude_ssh_options` is the lines written into every alias, as they are,
`ServerAliveInterval 30` by default. Give a jump of yours there too, for `ssh alpha` and your editor:
`aw settings claude_ssh_options --value ProxyJump=me@bastion.example,ServerAliveInterval=30`. A `ProxyJump` or a
`ProxyCommand` there takes the hop's place in every alias.

## With a controller: through its jump

Once a [control VM](control-vm.md) runs your fleet, this computer is its client, and `aw code <vm>` asks the controller
for the VM's road before it opens anything. It sends the public half of this computer's editor device key, never the
private half. The controller answers only for a VM that this editor device holds: one it does not hold, one the
controller does not know, and one it has not read yet get the same answer, and nothing is opened. The page gives an
editor device its VMs.

- **The alias** in the managed SSH config goes through the controller's jump account, `aw-jump-<controller's ID>`,
  and offers the editor device's key. The VM's host key is the one the controller holds, filed under the VM's identity
  in the project's known-hosts file. `aw code` itself reaches the VM the same way, for the session copy and the carry.
- **A tailnet road** that skips the jump is not built yet: every VM goes through the jump.
- **GitHub's device flow** from the Claude terminal is not started at a client, since only the controller can count
  the fleet's logins. The window says so, with the `aw login` line that signs gh in through the controller.
- **Departed VMs.** Each `aw code` at a client takes out the aliases this computer wrote through this controller's
  jump for a VM the editor device no longer holds. It never removes a block you wrote, nor one written for another
  controller, which another fleet on this computer may use. An editor device that holds nothing, or was revoked, opens
  nothing, so its aliases and the jump's block stay until the verb that leaves or retires the controller removes them.
  A fleet without a controller leaves all of these alone when it prunes, and says they are recorded elsewhere.
- **`--take-over`** is refused at a client, as is `aw code` for an agents' server.

## Tailscale on each VM

`vpn: tailscale` joins each VM to your tailnet itself ([Tailscale](tailscale.md)), which adds what a route to the LAN
does not:

- a name for each VM (`alpha.tail1234.ts.net`), reached from any of your devices with no route, port or VPN server of
  yours - also where nothing routes the Proxmox host's network;
- each VM a device of its own, so your tailnet's policy can keep the VMs off your other devices, and you can share one
  VM with someone;
- with an auth key in the vault, the join with nothing to click, and with an API credential, the VM's device deleted
  when `aw destroy` deletes the VM.

The `aw` commands still reach Proxmox and the VMs at their LAN addresses: away from the LAN, Tailscale on the VMs lets
you `ssh` to them and open your editor, while `aw deploy` and `aw code` need a route to the LAN as well - or the
Proxmox host on your tailnet, which they then go through ([above](#your-proxmox-host-on-your-tailnet-and-no-subnet-router)).

## See also

- [Tailscale](tailscale.md), and [Settings](../reference/settings.md#common) for `vpn`, `vm_ssh_route` and the
  aliases' settings, and [Settings](../reference/settings.md#connection) for `vm_ssh_options`, `ssh_identity_file`
  and `ssh_executable`.
- [More than one Proxmox host](hosts.md), for what each host's `host.yml` holds.
- How it works: [§4.15](../architecture/lifecycle.md#415-through-the-proxmox-host-the-route).
