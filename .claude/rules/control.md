---
paths:
  - "lib/claude_vm/control/**"
  - "tests/unit/test_control_*.py"
---

The controller: its names, its service and keys, its jobs, their grants and approvals. `CLAUDE.md`'s groups
hold here too.

## Invariants — do not break these

- **On a controller, every name is `names.py`'s, the API admits a method by its peer's role, the key holder takes a peer
  as a job by the `aw-job` account and its unit alone, and no administrator's credential reaches the control VM.** Read
  [§16.11](../../docs/architecture/engine/11-control.md) first (`test_control_names.py`, `test_control_admission.py`,
  `test_control_grants.py`, `test_control_keys.py`, `test_control_install.py`,
  `test_control_bootstrap.py::test_no_credential_reaches_the_vm`).
- **On a controller, the service keeps no secret but its push signing key, is handed no value by the key holder and
  runs no job's step.** Read [§16.11](../../docs/architecture/engine/11-control.md) first (`test_control_keys.py`,
  `test_control_page.py`, `test_control_push.py`, `test_control_service_runs_no_step.py`).
- **A job gets only what its kind allows, on a grant it redeems itself** (narrowed to one machine: card L46a). Read
  [§16.11](../../docs/architecture/engine/11-control.md) first (`test_control_wiring.py`, `test_control_keys.py`,
  `test_control_opening.py`, `test_control_grants.py`).
- **An approval is verified by one check, on the assertion as it arrived and the approval's stored row**, or under
  `approvals_cli typed:<device>` by that computer's terminal, for its own listed requests but `ALWAYS` and that
  setting. Read [§16.11](../../docs/architecture/engine/11-control.md) first (`test_control_approvals.py`,
  `test_control_approvals_life.py`).
- **A job changes only the machines it names, each under its own exclusive lock row** (one VM's sign-in and deploy
  under one name: card L46a), freed only once its unit is gone. Read [§16.11](../../docs/architecture/engine/11-control.md)
  first (`test_control_jobs.py`, `test_control_jobs_lifecycle.py`).
- **No job waits on a person** (but the controller's sign-in to GitHub). Read [§16.11](../../docs/architecture/engine/11-control.md)
  first (`test_control_signins.py`, `test_control_approvals.py`, `test_control_github_app.py`).
- **The status read job changes nothing and holds its credentials only for its run; the service never reads the vault.** Read
  [§16.11](../../docs/architecture/engine/11-control.md) first (`test_control_status_read.py`, `test_control_bootstrap.py`, `test_control_opened.py`).
- **A fleet is taken back from its controller (`init --import --take-over`) only at a person's terminal, on the control
  VM's ID typed, never from an agent's device or with `--confirm`, and never while the controller answers** (X76). Read
  [§16.12](../../docs/architecture/engine/12-handover.md) first (`test_control_take_over.py`).
