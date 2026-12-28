# The verify-aw feature map

What a person does with agent-warehouse, feature by feature, and how the verify-aw skill
(`.claude/skills/verify-aw/SKILL.md`) drives each against the repository's fakes and keeps the evidence. Git admits
under `.claude/` only a skill's `SKILL.md` (`tests/check_no_local_files.sh`), so the map and the command line's
helpers live here, in `tests/verify/`, and the page's helper beside the browser job, `tests/browser/verify_page.py`.

Every entry runs on a lane, never on a person's own computer: `drive.py` and `verify_page.py` refuse macOS. The
helpers are no tests of the suite: pytest collects none of them, and `.claude/rules/tests.md`'s rules of what earns a
test its place (at most three cases for a test that starts something, no product constant waited at its real value,
no `sleep` past 0.1 s) do not bind them, because a journey drives the product whole at its real timings, as a person
meets them: `deploy --check`'s claim taken after its real 10 s was found only so.

Each file has the same four parts: the sub-features, how a person reaches the feature, how the helper drives it
(the journey's steps, each an entry point with its folder of evidence), and the gotchas, among them what the stand-ins
leave unproved for a live run, which is the owner's.

| Feature | Surface | Journey | Proved on a lane |
| --- | --- | --- | --- |
| [aw init](init.md) | the `aw` command line, against the fake Proxmox | `drive.py journey init` | yes, 2026-12-27 (a VM lane, in its namespaces; the Docker lane) |
| [aw deploy](deploy.md) | the `aw` command line, against the fake Proxmox | `drive.py journey deploy` | yes, 2026-12-27 (a VM lane, in its namespaces; the Docker lane): every step holds since #427 |
| [aw status](status.md) | the `aw` command line, against the fake Proxmox | `drive.py journey status` | yes, 2026-12-27 (a VM lane, in its namespaces; the Docker lane) |
| [aw destroy](destroy.md) | the `aw` command line, against the fake Proxmox | `drive.py journey destroy` | yes, 2026-12-27 (a VM lane, in its namespaces; the Docker lane) |
| [The controller's page](page.md) | the page, in Playwright's Chromium, through the browser job's service | `verify_page.py journey page` | yes, 2026-12-27 (a VM lane, in its namespaces; the Docker lane) |

A third surface, what runs inside a VM, is layer 1's system play in Molecule's container: `just test system` on a VM
lane (Molecule needs one; the Docker lane refuses it), whose scenario is its own proof. `just vagrant` needs VirtualBox
and cannot run on a lane.

"Proved on a lane" is a journey run whole by the skill's own steps, its evidence brought back and its world cleaned
up. Mark a row once its journey has been so run, and keep the map honest as the product changes
(`/pstack:maintain-verification-skill`).
