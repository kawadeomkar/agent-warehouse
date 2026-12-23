# Your own base image

By default every VM starts from Ubuntu's minimal cloud image. You can start from your own instead, one that already
holds your toolchain, however you built it: Packer, `virt-customize`, an image made with Nix, or by hand.

There are two ways, each a setting (`aw settings <name> --value <value>`):

| You have | Set | What the project does |
|---|---|---|
| An image at a URL | `proxmox_template_image_url` and `proxmox_template_image_checksum` | Downloads it, adds the guest agent, and builds its template from it, rebuilding when the URL changes (a new image at the same URL needs the template removed first) |
| A Proxmox template you built | `proxmox_template_custom: <its name>`, a setting of each host | Checks it and clones it. It never changes, rebuilds or deletes it, and builds no template of its own |

A custom image URL needs its checksum: `sha256:<digest>`, or `sha256:<URL of a checksum list>`. An Ubuntu cloud
image's list on `cloud-images.ubuntu.com` is held to Ubuntu's signature beside it (`SHA256SUMS.gpg`) before the image
is held to the list, as the default image's is; any other image is held to its checksum alone, which is yours to vouch
for. `proxmox_template_image_signature: ""` turns the signature check off.

Do not point `proxmox_template_vmid` and `proxmox_template_name` at a template of your own: those name the template this
project builds. A template there with no record of this project's build is refused and left as it is.

## How the template is built

The template every VM is cloned from is built over root SSH to the Proxmox host, the one way it is built: by
`aw deploy --only template`, or by the first `aw deploy` that finds it missing or different from what its settings
would build. This machine reads the image's checksum list and checks its signature; the host's own `curl` fetches the
image into a folder of the build's own, and the host's `sha256sum` holds it to that digest before anything is built on
it; `virt-customize` adds the guest agent to a copy of it; and Proxmox's own `qm` makes the template, a member of the
fleet's pool. Where root SSH does not answer without asking, the run builds nothing and says what gives it: this
computer's public key for root on the host (`ssh-copy-id`), or the key loaded into `ssh-agent` where it has a
passphrase. `aw init` asks for the same root SSH where the template is still to be built.

## A template of your own

A template you built lies outside the fleet's pool, so the fleet's token may not clone it until it is granted that
on the template alone: `aw init`, run after `proxmox_template_custom` is set, grants it at a terminal with root SSH (a
role of `VM.Audit` and `VM.Clone`, on that template's path only, and `SDN.Use` on each bridge its network cards are
on), or prints the commands for root to run with `aw init --print-commands`. Until then, `aw init --check` names what
the token lacks on it, and a clone of it is refused. Nothing of the template is changed by the grant.

## What a base must have

**Ubuntu or Debian.** Configuring a VM installs with apt and runs modules with `/usr/bin/python3`, so a base of another
family is refused by name, before it is built on or configured. Ubuntu 24.04 is what every test runs on; configure and
a golden template have also been run on Debian 12. `dev_tools_install_rust` needs a `rustup` package, which Debian 12
and Ubuntu 22.04 do not have, so leave it off on those.

Inside it:

- cloud-init, which Proxmox's cloud-init drive feeds: it creates the VM's user with your keys, and sets its hostname and
  network.
- `qemu-guest-agent`, enabled. For an image the build adds it; a template of yours must have it, since a VM's address
  comes from it.
- An OpenSSH server, systemd and apt.
- `/usr/bin/python3`, and `sudo` at `/usr/bin/sudo`.

Everything else, from git to Claude Code, is installed for you.

A template of yours also needs, on Proxmox:

- A cloud-init drive, the guest agent enabled, and `net0` (or set `proxmox_nic`).
- Its boot disk on `scsi0`, or `proxmox_vm_disk` set to the one it has, such as `virtio0`.
- A CPU type with AVX2, such as `host`: without it, Claude Code hangs, and Proxmox's defaults lack it.
- No cloud-init user set on the template: a deploy refuses one that has it, naming the `qm set` line that removes it.

## Each thing is checked first

- **A template of yours** is read through the API before anything is created. Each thing it lacks is said, with what
  fixes it.
- **An image** has its `os-release` read before it is built on.
- **Every VM**, whatever it was made from, is checked first in configure, before anything there needs Python: Python,
  sudo, apt, systemd, cloud-init and the OS family, each said where it is missing; and, said apart since nothing given
  to the VM changes them, a machine other than x86_64 or aarch64, a 32-bit userland, an x86_64 CPU without AVX, musl's
  C library, and a system whose packages are an image's (ostree, NixOS). Only that VM stops, with nothing on it
  changed.

## Your toolchain in the image

Configure still runs every task on a VM made from your base, so a package your image already has reports `ok` and
costs nothing. For a tool your image provides some other way, turn the project's off, so that it does not install a
second one, in the fleet's settings:

```bash
aw settings dev_tools_install_node --value false     # Node from nvm or fnm: the role's would go into /usr/bin beside it
aw settings dev_tools_install_docker --value false   # Ubuntu's docker.io conflicts with the docker-ce the role installs
aw settings dev_tools_install_gh --value false
aw settings dev_tools_install_uv --value false
```

Claude Code stays the project's: `aw code` and Remote Control look for it only where its installers put it.

## An example: an image with `virt-customize`

On any Linux machine with `libguestfs-tools`:

```bash
curl -LO https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img
virt-customize -a ubuntu-24.04-minimal-cloudimg-amd64.img --install ripgrep,tmux,postgresql-client
sha256sum ubuntu-24.04-minimal-cloudimg-amd64.img
```

Serve the file from somewhere your Proxmox host can reach, and set:

```bash
aw settings proxmox_template_image_url --value https://files.example.com/my-image.img
aw settings proxmox_template_image_checksum --value sha256:<digest>   # the digest sha256sum printed
```

The next `aw deploy` rebuilds the template from it.

## With golden templates

With `proxmox_template_golden` on, a golden template is built on top of your base. Changing your base makes a new one
on the next deploy of a new VM.

With a control VM, the golden template is to ride on no deploy: the controller is to build it in the background each
day, and to remove the goldens past their age, and the build VMs a run left, each hour, never holding root on the
Proxmox host. Both come with the control service's wiring, not yet: until then the golden template is built by a deploy
as above. Before a build it compares your base template by reading it: where the template is missing or differs, and
the fleet's token was given the seed route's storage grant (`proxmox_template_route: api`), it rebuilds the template
itself through the API; otherwise the repair waits on the controller's attention list for a computer: `aw deploy` at
a computer of the fleet's, at a terminal, offers it first and builds it there over its root SSH with the Proxmox
administrator's login you type (leave it empty to deploy as it is), by the settings the controller's own jobs read,
the fleet's and the host's, then asks the deploy; once one computer has made it, no deploy asks the login again until the next day's build
lists it. An agent's deploy, or one from your phone, says the repair and who makes it. Where the token lacks the seed
route's grant, a computer that is the controller's client cannot give it (`aw init` is refused there): the host's
administrator makes the repair at a computer that holds the host's root SSH. A template of your own that differs is
never rebuilt, by the controller or anyone.

## See also

- Settings: [the template](../reference/settings.md#proxmox_template)
- How it works: the template's build and comparison in
  [§16.4](../architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb), the token's grants in
  [§16.5](../architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges), and
  the controller's builds in
  [§16.11](../architecture/engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)
