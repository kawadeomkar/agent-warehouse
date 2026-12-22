# This wiki

The documentation lives in `docs/`, as Markdown, beside the code it describes, and changes in the
same pull request as that code. It reads the same on GitHub, where every page is a file, and as a
site that Zensical builds from the same files, with navigation and search, published at
<https://kawadeomkar.github.io/agent-warehouse/> from `main` (see [Publishing](#publishing)).

## How it is organised

| Directory | What goes there |
|---|---|
| `getting-started/` | What a new user needs, in the order they need it |
| `guides/` | One page per feature: what it does, how to use it, what to do when it goes wrong |
| `reference/` | Lists to look things up in, generated from the files they describe |
| `architecture/` | How it is built and why, in numbered sections: [§5.5](../architecture/roles.md#55-claude_code--install-claude-code) is section 5.5, on `architecture/roles.md` |
| `development/` | Working on the project |

The root `README.md` stays a short getting-started page that links here. `CONTRIBUTING.md` and
`SECURITY.md` stay at the root, where GitHub looks for them.

`CLAUDE.md`, also at the root, is for the agents that work on the repository: the tooling, the
security lines whose rule binds code in more than one area and the conventions, in at most 240 lines.
Each area's rules are a file of `.claude/rules/`, which Claude Code loads when a file its `paths:` globs
name is read or edited, and every group whose code is one area's, or sits in a few named modules beyond
it (`RESTS_ON`), a security line among them, is there, behind globs that name every file it names and
every module it rests on. A rule
group in either, under one of its sections of rule groups, is the rule, a link to the section of this
wiki that says why and the test that holds it, in at most 8 lines: the mechanism is written here. The
rest of either, its head and a section's opening words, says how the repository is worked on, held by
the tests below that read it.

The wiki is `docs/README.md` and those folders, and `docs/stylesheets/`. Anything else at the top of
`docs/` is a working document - a plan, a review, a smoke runbook that names your hosts - and stays on
your machine whatever it is called: `.gitignore` ignores it, `tests/check_no_local_files.sh` refuses it
even with `git add -f`, and `zensical.toml`'s `exclude_docs` leaves it out of the site. A new wiki folder
is added to all three.

## Generated sections

Four sections are generated from the files they describe, so they cannot drift from them.
Each generated section sits between two marker lines; everything outside the markers is written by
hand and kept on every run, which is where context goes.

| Page | Generated from | Markers |
|---|---|---|
| `reference/commands.md` | the one table of verbs and options, `lib/claude_vm/schema/words.py`, as `lib/claude_vm/cli/reference.py` writes it: each verb's words, options and their help; then the repository's own tasks, the `justfile`'s `install`, `lint`, `test`, `docs`, `vagrant` and `clean` as `just --json` gives them, each one's `[doc]` and the `help` of each of its options and words | `BEGIN_GENERATED: commands` |
| `reference/settings.md` | the settings table, `lib/claude_vm/fleet/registry.py`, a table for each of its groups: each setting's type, default, where it is kept, whether it may hold a secret, and its description; then the vault's named secrets, `lib/claude_vm/fleet/secrets.py` | `BEGIN_GENERATED: settings` |
| `reference/roles/<role>.md` | `roles/<role>/`: the variables of each entry point from `meta/argument_specs.yml` (a default it leaves out comes from `defaults/main.yml`, and the setting of the example files that reaches a variable through the wiring ends its description), the internal values in `vars/main.yml`, each with the first sentence of the comment above it, and every task in `tasks/` with a flowchart of each task file, rendered by [docsible](https://github.com/docsible/docsible) with `tools/templates/role.md.j2` | `BEGIN_GENERATED: role` |
| `architecture/security-model.md` | the engine's one list of what it writes on this computer outside the checkout, `lib/claude_vm/engine/controller_writes.py` | `BEGIN_GENERATED: controller-writes` |

`tools/docs.py` does all four; `just docs` runs it, and so does a pre-commit hook whenever a commit
touches one of the sources. To change what a generated section says, change its source - a verb's or an option's
words in `schema/words.py`, a setting's row in `fleet/registry.py` or a secret's in `fleet/secrets.py`, a row of
`engine/controller_writes.py`, a role variable's `description:` in `argument_specs.yml`, the comment above an internal
value in a role's `vars/main.yml`, a task file, a repository task's `[doc()]` or `[arg(help=...)]` - and run
`just docs`. A new role gets its page, with the markers and a title, the first time `just docs` runs; add it to the
`nav` in `zensical.toml`. Text taken from a source is escaped outside code spans, so a placeholder such as `<name>`
reads as text rather than vanishing as an HTML tag.

The three readers of the package's tables, `commands_from_table`, `settings_from_table` and
`controller_writes_from`, import it inside themselves, the one naming of it `tools/docs.py` may hold
([§16.1](../architecture/engine/1-the-two-engines.md#161-the-rule-between-the-two-engines));
`tests/unit/test_docs_table.py` holds each section to its table, and the list of what the engine writes to every row
the 2.x list had, which K26 deleted. The role pages' wiring of a setting to a role variable is
read from the package as well (`tools/docs.py`'s `set_through`): each role variable a row reaches
(`passthrough.reached`), and each the vault's secrets set (`passthrough.THE_VAULT_S`).

`argument_specs.yml` is the role's interface as Ansible itself reads it: Ansible checks the type and the
choices of every variable it lists when the role runs. It does not check that the list is complete, so a
test holds every variable in a role's `defaults/main.yml` to an entry there, and every setting that ends
up in a role to an entry in one of the example files.

docsible renders the role pages because it reads the task files as well as `argument_specs.yml`: each
page lists every task and draws a flowchart of each task file, so a task added, renamed or removed changes
its page, and the drift test fails until `just docs` runs. The pages use this project's template rather
than docsible's own, which turns every `|` into `¦`, leaves the descriptions out on entry points other
than `main`, drops the tasks under `rescue` and `always`, and shows a multi-line value as a placeholder -
for that last reason `tools/docs.py` writes the internal-values table itself. The flowcharts are
docsible's, with their labels lowercased and their punctuation removed. Task comments stay off: in
docsible 0.8.0, the release pinned, they break its tables. docsible is pre-1.0 and that release is from
November 2025; should it stop being maintained, `ansible-doc -t role -j`, which ships with ansible-core,
gives the variables as JSON. The role pages come to about 3,000 lines, most of them tasks and internal
values; should they grow too large to read, the internal values are the part to leave out.

## Building the site

```bash
just docs              # regenerate the generated sections
just docs serve        # the site at http://127.0.0.1:8000, rebuilt as you save
just docs build        # the site in site/ (git-ignored), failing on any warning
```

The site is configured in `zensical.toml`: the navigation, the theme, Mermaid diagrams, and heading
anchors made the way GitHub makes them, so that `page.md#a-heading` works in both places. Zensical is the
successor to Material for MkDocs, from the team that made it; Material for MkDocs is maintained until
May 5, 2027. Zensical is pre-1.0 - its 0.1.0, on 2026-11-05, starts a release line its authors call
dependable - and 0.0.70 is the first with `exclude_docs`, which the configuration uses. The docs tools
are the `docs` group in `pyproject.toml`, and Dependabot proposes them as one pull request of their own.
Nothing here depends on a site-generator plugin - the generation is `tools/docs.py`, run before the
build - so the pages would build with another generator unchanged.

## Publishing

`.github/workflows/docs.yml` builds the site strictly and deploys it to GitHub Pages whenever a push
to `main` changes `docs/`, `zensical.toml`, `pyproject.toml`, `uv.lock` or the setup action, and on demand from
the Actions tab. It takes Python and uv from `.github/actions/setup`, as every CI job does, without the rest of the
toolchain (`install: "false"`), and installs only the `docs` group, at the versions `uv.lock` locks, so the
published site is the one the tests build. Pull requests need no job of their own: `just test unit` builds the site and compares it
with GitHub's rendering already. The repository's Pages source must be set to GitHub Actions (Settings →
Pages) for the deploy to run.

## What the tests hold

`tests/unit/test_docs.py`, part of `just test unit` and so of CI, fails when:

- a generated section is out of date with its source (run `just docs` and commit the result);
- a setting that ends up in a role is missing from both example files, or a role default from its
  `argument_specs.yml`;
- a page names to `aw settings` or `--set` a name that is no setting `aw` knows, or to `aw vault` one that is no
  secret of the vault's list, `lib/claude_vm/fleet/secrets.py`;
- the site does not build strictly - a link to a page or an anchor that does not exist;
- a heading does not reach its built page, a page renders differently on the site from how GitHub
  renders it (compared block by block: a list straight after a paragraph, a nested list indented two
  spaces, text read as an HTML tag), or a ```` ```mermaid ```` fence does not become a diagram;
- a code span holds a closing tag such as `< /dev/tty` written without its space, which drops the rest
  of a page from the site;
- a page shows a character reference as text (`&amp;emsp;`, escaped twice, shows as `&emsp;` on both);
- a page repeats a heading, whose anchor GitHub and the site would number differently;
- a page in `docs/` is not in the `nav`, or the `nav` names a page that does not exist;
- a link in `docs/` leaves `docs/` by a relative path, which works on GitHub and breaks on the site
  (name a source file in backticks instead, or link to it on GitHub);
- a relative link in `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CLAUDE.md` or a rules file of
  `.claude/rules/` points at a file or heading that does not exist, or a picture one of them shows
  (`![alt](path)`) at a file that does not exist;
- a picture of `.github/assets/`, read whole, shows an IPv4 address outside the blocks kept for
  documentation (RFC 5737) other than the pictures' two made-up tailnet addresses, 100.64.0.100 and
  100.64.10.100 (never Tailscale's whole range, 100.64.0.0/10, where every real tailnet address is),
  an e-mail at a domain RFC 2606 does not reserve, a `*.ts.net` name outside the pictures'
  placeholder tailnet, or a `/Users/` or `/home/` folder but the placeholders' (`/Users/alice/`,
  `/home/dev/`): the placeholders it allows are one list in the test;
- a file in the repository names a `docs/` page that does not exist, as the comments that point a
  reader to the wiki do, or cites an architecture section (`docs/architecture/roles.md §5.5`) that is
  not on that page;
- a page refers to an architecture section on another page by its § without linking it;
- a page, `CLAUDE.md` or a rules file names a repository path in backticks that is neither a file or folder of
  the checkout nor one git ignores on purpose, as a file moved or renamed leaves its old path behind;
- a page, a root page or a rules file names a test file (`test_*.py`), in prose, a code span or a link, that is no
  file of the repository, or not one at the path its folders give where it names them;
- a rule group of `CLAUDE.md` or a rules file is past 8 lines, links no section of `docs/`, or names no test
  that holds it or one that does not exist; a rules file's `paths:` glob names no file of the checkout, a
  file or test one of its groups names is one its globs miss, the file is past 200 lines, or `CLAUDE.md`
  or the file map leaves it out; a module a group rests on (`RESTS_ON`) loads no copy of it; `CLAUDE.md`
  is past 240 lines; a security group (`SECURITY_GROUPS`) is in no file, in two, or not in its own;
- a file in a folder that [the file map](../architecture/file-map.md) lists file by file is not named there;
- a numbered architecture section is on two pages, a section of §16 is not the one heading of its page of
  `architecture/engine/`, or [§7](../architecture/custom-code.md)'s table does not link the pages, in order;
- a file of `docs/` is past pre-commit's `check-added-large-files` limit (500 KB), or the hook passes over one:
  split the page, as §16 is split into a page a section;
- the README's set-up commands, files table or Proxmox token commands differ from the copies in
  [Your first deploy](../getting-started/first-deploy.md) and [Proxmox access](../getting-started/proxmox-access.md);
- the signers line [Installing aw](../getting-started/install.md) gives is not `release_signers`' one line, its
  fingerprint is not that key's, its check of the tag leaves out a setting `aw install` checks a release with, a
  release it names is not its `tag=` line's, or its steps 1 to 4, run against a repository of the test's own, pass a
  `PATH` with a relative entry, a clone of a branch named as the tag, a tag signed as another release or one signed
  by a key the line does not name, or leave the shell in a clone they refused;
- a page, a root page, a rules file, a file of `lib/`, `tools/`, `playbooks/` or `roles/`, or the justfile describes
  3.0 against the product before it, by the day the two stood side by side or by the switch from one to the other,
  instead of saying what 3.0 does.

## Writing a page

- Write for the reader of that section: a guide says what to do and why, the architecture says how
  and why it is built that way.
- Link to other pages relatively (`../guides/vscode.md#session-notes`); name files of the repository
  in backticks.
- Never an address, a hostname or a token: examples use `alpha`, `192.0.2.0/24` and `you@example.com`.
- Keep the architecture's section numbers: code comments cite them
  (`docs/architecture/roles.md §5.5`), and link a § that is on another page.
- §16, the engine's design, is a page a section, as it grows with nearly every change: each `16.x` is
  `architecture/engine/<n>-<slug>.md` (`16.6` is `engine/6-ssh.md`), titled by its heading, the one heading it has, and
  [§7](../architecture/custom-code.md)'s table links each, in order, from its subpackage's row.
  A change to a section is written on its page. Code cites one as `docs/architecture/engine/6-ssh.md §16.6` or by its
  page, and the engine's code points at one with `# §16.6`: both are found through one map of every numbered
  section to its page, `sections` in `tools/comments`, which the wiki's tests read too.
- Leave a blank line before a list, indent a nested list by four spaces, and never start a wrapped line
  with a dash and a space: the site's Markdown needs the first two, and GitHub reads the third as a
  list.
