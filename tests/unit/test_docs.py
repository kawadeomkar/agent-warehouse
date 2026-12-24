"""The wiki in docs/ must stay true to the code, whole as a site, and the same on GitHub.

The reference pages are generated from the files they describe (tools/docs.py,
`just docs`), so a role variable, a setting or a recipe cannot change
without its page saying so - as long as somebody runs the generator, which is
what the first test is for, and as long as every setting is in the files the
generator reads, which the completeness tests hold.

The rest hold the reading. The site build fails on a page or anchor that does
not exist. GitHub renders the pages as GitHub Flavored Markdown and the site
with Python-Markdown, which differ: a list straight after a paragraph, a nested
list indented two spaces, a `</dev/tty` in a code span (which once dropped half
a page from the site) or a ```mermaid fence. So every page is rendered as GitHub
does and compared, block by block, with the built site. The checks around it
cover what neither build sees: files outside docs/ that link into it or cite it,
and links from docs/ that work on GitHub and break on the site.
"""

from __future__ import annotations

import ast
import base64
import functools
import hashlib
import html
import ipaddress
import os
import re
import shlex
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from itertools import pairwise
from pathlib import Path

import pytest
import tomllib
import yaml
from harness import GIT_ENV, repo_files, repo_texts
from markdown_it import MarkdownIt

from claude_vm.fleet import passthrough

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs"
ROOT_PAGES = ["README.md", "CONTRIBUTING.md", "SECURITY.md", "CLAUDE.md"]
# Each area's rules beside CLAUDE.md, which Claude Code loads by their paths: globs (CLAUDE.md, "Each area's rules").
RULE_FILES = sorted(str(path.relative_to(REPO)) for path in (REPO / ".claude" / "rules").rglob("*.md"))
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
# A picture a page shows, ![alt](path): LINK leaves it out, and the root pages' are resolved as their links are.
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.S)
# A repository path as the wiki names one in a code span: no space, no placeholder, no glob.
REPO_PATH = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*")
# A section cited by page and number: "docs/architecture/roles.md §5.5" or "docs/architecture/engine/6-ssh.md §16.6",
# the path in backticks or a link, or the § on the next comment line.
CITATION = re.compile(r"docs/architecture/((?:[\w-]+/)?[\w-]+\.md)`?\)?(?:\s|#)*§\s?(\d+(?:\.\d+)*)")


def _files(*paths: str) -> list[Path]:
    """Tracked files, and new ones not ignored: a page written but not yet added still counts,
    and a working document git ignores (one at the top of docs/) never does."""
    return repo_files(*paths, untracked=True)


def _texts(*paths: str) -> list[tuple[Path, str]]:
    return repo_texts(*paths, untracked=True)


def _pages() -> list[Path]:
    return [p for p in _files("docs") if p.suffix == ".md"]


def _built(site: Path, page: Path) -> Path:
    rel = page.relative_to(DOCS)
    return site / (rel.parent if page.name == "README.md" else rel.with_suffix("")) / "index.html"


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading, which zensical.toml has the site give it too."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def _headings(page: Path) -> list[str]:
    out, fence = [], False
    for line in page.read_text().splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^#{1,6} (.+?)\s*#*$", line)
        if m:
            out.append(m.group(1))
    return out


def _anchors(page: Path) -> set[str]:
    anchors, seen = set(), {}
    for heading in _headings(page):
        slug = _slug(heading)
        n = seen.get(slug, 0)
        anchors.add(slug if n == 0 else f"{slug}-{n}")
        seen[slug] = n + 1
    return anchors


def _prose(text: str) -> str:
    """The text with code blocks removed: their brackets and section signs are not links or citations."""
    return re.sub(r"```.*?```", "", text, flags=re.S)


def _links(page: Path, pattern: re.Pattern[str] = LINK) -> list[str]:
    return [t for t in pattern.findall(_prose(page.read_text())) if not re.match(r"^[a-z][a-z0-9+.-]*:", t)]


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> tuple[Path, subprocess.CompletedProcess]:
    """The site built strictly from a copy: the config and the pages git knows of. The site must land
    under the config's directory, and a developer's own working documents are no part of the wiki."""
    zensical = Path(sys.executable).parent / "zensical"
    if not zensical.exists():
        pytest.fail(f"{zensical} is missing: run just install")
    root = tmp_path_factory.mktemp("wiki")
    shutil.copy(REPO / "zensical.toml", root)
    for page in _files("docs"):
        target = root / page.relative_to(REPO)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(page, target)
    result = subprocess.run(
        [str(zensical), "build", "--strict", "--clean", "-f", str(root / "zensical.toml")],
        cwd=root,  # its .cache/ lands here, not in the repository
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    return root / "site", result


# ---------------------------------------------------------------- generated ----


def test_generated_sections_are_up_to_date():
    result = subprocess.run(
        [sys.executable, str(REPO / "tools" / "docs.py"), "--check"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_every_role_default_is_in_its_argument_specs():
    """The role pages list what argument_specs.yml lists; a default missing there is missing from the page."""
    role_specs = passthrough.specs()
    missing = []
    for role in passthrough.roles():
        defaults = yaml.safe_load((REPO / "roles" / role / "defaults" / "main.yml").read_text()) or {}
        missing += [f"{role}: {var}" for var in sorted(set(defaults) - set(role_specs[role]))]
    assert missing == []


# ---------------------------------------------------------------- the site ----


def test_the_site_builds_strictly(site):
    """Zensical fails a strict build on a link to a page or an anchor that does not exist."""
    built, result = site
    output = ANSI.sub("", result.stdout + result.stderr)
    assert result.returncode == 0, output
    assert (built / "index.html").exists(), output


def test_every_heading_reaches_its_built_page(site):
    built, result = site
    assert result.returncode == 0
    lost = []
    for page in _pages():
        ids = set(re.findall(r'\bid="([^"]+)"', _built(built, page).read_text()))
        lost += [f"{page.relative_to(DOCS)}#{a}" for a in sorted(_anchors(page) - ids)]
    assert lost == [], "headings missing from the built pages: a page lost its content there"


class _Blocks(HTMLParser):
    """(tag, text) per block element, leaving out the site's own chrome: permalinks, the edit
    button, code line anchors."""

    BLOCK = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "th", "td", "blockquote"}
    CHROME = re.compile(r"headerlink|md-content__button|__codelineno")
    KNOWN = set(
        "a abbr article blockquote br code del details div em h1 h2 h3 h4 h5 h6 hr img input kbd li ol p "
        "path pre span strong sub summary sup svg table tbody td th thead tr ul".split()
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self.unknown: set[str] = set()
        self._stack: list[list[str]] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self._skip or self.CHROME.search((a.get("class") or "") + (a.get("id") or "")):
            self._skip += 1
            return
        if tag not in self.KNOWN:
            self.unknown.add(tag)
        if tag in self.BLOCK:
            self._stack.append([tag, ""])

    def handle_endtag(self, tag):
        if self._skip:
            self._skip -= 1
            return
        if tag in self.BLOCK and self._stack and self._stack[-1][0] == tag:
            name, text = self._stack.pop()
            self.blocks.append((name, re.sub(r"\s+", " ", text).strip()))

    def handle_data(self, data):
        if not self._skip and self._stack:
            self._stack[-1][1] += data


def _blocks(markup: str) -> _Blocks:
    parser = _Blocks()
    parser.feed(markup)
    return parser


def test_every_page_renders_the_same_on_github_and_on_the_site(site):
    """Block by block, the page as GitHub renders it (CommonMark and tables, here by markdown-it-py)
    against the built site's article. A list after a paragraph, a two-space nested list, a `</tag`
    in a code span each make the two differ; text read as an HTML tag vanishes from both."""
    built, result = site
    assert result.returncode == 0
    md = MarkdownIt("commonmark").enable("table").enable("strikethrough")
    differ = []
    for page in _pages():
        rel = page.relative_to(DOCS)
        html = _built(built, page).read_text()
        article = html[html.index("<article") : html.index("</article>")]
        github, ours = _blocks(md.render(page.read_text())), _blocks(article)
        if github.blocks != ours.blocks:
            pairs = zip(github.blocks + [None], ours.blocks + [None], strict=False)
            i = next(i for i, (a, b) in enumerate(pairs) if a != b)
            differ.append(f"{rel}: GitHub {github.blocks[i : i + 1]} / site {ours.blocks[i : i + 1]}")
        if github.unknown:
            differ.append(f"{rel}: text read as an HTML tag, hidden on both: {sorted(github.unknown)}")
    assert differ == []


def test_every_mermaid_fence_becomes_a_diagram(site):
    built, result = site
    assert result.returncode == 0
    plain = []
    for page in _pages():
        fences = len(re.findall(r"^```mermaid\s*$", page.read_text(), re.M))
        diagrams = _built(built, page).read_text().count('class="mermaid"')
        if fences != diagrams:
            plain.append(f"{page.relative_to(DOCS)}: {fences} mermaid fences, {diagrams} diagrams")
    assert plain == []


def test_no_code_span_holds_a_closing_tag():
    """`</dev/tty` in a code span is read as a closing tag on the site, which drops what follows it
    without a warning. Write it `< /dev/tty`."""
    found = []
    for page in _pages():  # the site's pages; GitHub alone renders the root files
        for m in CODE_SPAN.finditer(_prose(page.read_text())):
            if re.search(r"</[A-Za-z]", m.group(2)):
                found.append(f"{page.relative_to(REPO)}: {m.group(0)}")
    assert found == []


def test_no_page_shows_a_character_reference_as_text():
    """A reference escaped twice, as `&amp;emsp;`, shows as `&emsp;` on GitHub and on the site alike, so
    the comparison above passes it: the role pages once put one before every task inside a block. Code
    is left out, where a page writes one to show it."""
    md = MarkdownIt("commonmark").enable("table").enable("strikethrough")
    shown = []
    for page in _pages():
        prose = re.sub(r"<code>.*?</code>", "", md.render(page.read_text()), flags=re.S)
        for _, text in _blocks(prose).blocks:
            shown += [f"{page.relative_to(DOCS)}: {ref}" for ref in re.findall(r"&#?\w+;", text)]
    assert shown == []


# The guides that describe 3.0, each cut of the guides adding its own (K16a to K16d), by their names in docs/guides/.
GUIDES_OF_3_0 = (
    "agents.md",
    "base-image.md",
    "destroy.md",
    "github.md",
    "hosts.md",
    "lost-computer.md",
    "machines.md",
    "remote-access.md",
    "remote-control.md",
    "runs.md",
    "second-computer.md",
    "tailscale.md",
    "vms.md",
    "vscode.md",
    "what-the-vm-trusts.md",
    "zed.md",
)


def test_no_guide_of_3_0_shows_ansible_args():
    """aw takes no ANSIBLE_ARGS and nothing translates it, so an example that shows it is one aw refuses: what it
    passed is a word of aw's own (--set, --confirm, -v), which the page says."""
    assert sorted(set(GUIDES_OF_3_0)) == list(GUIDES_OF_3_0)
    shown = [
        f"guides/{name}:{number}"
        for name in GUIDES_OF_3_0
        for number, line in enumerate((DOCS / "guides" / name).read_text().splitlines(), 1)
        if "ANSIBLE_ARGS" in line
    ]
    assert shown == []


def test_no_guide_of_3_0_shows_a_just_line_of_a_verb_aw_took():
    """A guide this list calls 3.0 says aw for every verb aw took, so a just line of one there is a command that is
    gone; test_commands.py holds the rest of the wiki."""
    from test_commands import _aw_verbs_after_just

    shown = [
        f"guides/{name}:{line}: just {verb}"
        for name in GUIDES_OF_3_0
        for _, line, verb in _aw_verbs_after_just((DOCS / "guides" / name).read_text(), name)
    ]
    assert shown == []


# The words of a page or a file written while 2.x and the engine were both in the tree, which 3.0's say as what 3.0
# does.
BETWEEN_VERSIONS = re.compile(r"\btoday(?:'s)?\b|\bcutover\b|\buntil 3\.0\b", re.I)


def test_no_page_says_what_3_0_does_against_today_or_the_cutover():
    """The wiki, the root pages, the rules and the files of lib/, tools/, playbooks/, roles/ and the justfile describe
    3.0 as it is: "today's", "the cutover" or "until 3.0" was 2.x's tree, gone with K24 to K29, so a line that still
    says one compares 3.0 with a product that is no longer there."""
    read = [
        *((path, path.read_text()) for path in [*_pages(), *(REPO / name for name in [*ROOT_PAGES, *RULE_FILES])]),
        *_texts("lib", "tools", "playbooks", "roles", "justfile"),
    ]
    said = [
        f"{path.relative_to(REPO)}:{number}: {found.group(0)}"
        for path, text in read
        for number, line in enumerate(text.splitlines(), 1)
        for found in BETWEEN_VERSIONS.finditer(line)
    ]
    assert said == []
    assert [found.group(0) for found in BETWEEN_VERSIONS.finditer("Today's run; the cutover; until 3.0.0")] == [
        "Today's",
        "cutover",
        "until 3.0",
    ]
    assert BETWEEN_VERSIONS.search("TODAYS_CONTEXTS, a cutoff, until 3.01") is None


FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.M | re.S)
SETTING_SET = re.compile(r"--set ([a-z][a-z0-9_]*)=")
SETTING_NAME = re.compile(r"[a-z][a-z0-9_]*")


def _named(code: str, verb: str = "settings") -> list[str]:
    """The name each `aw <verb>` of the code is given: its first word that is no option nor an option's value."""
    from claude_vm.schema.words import VERBS

    valued = {each.long for each in VERBS[verb].options if each.metavar is not None}
    named = []
    for line in re.findall(rf"\baw {verb} ([^\n`]*)", code):
        words = iter(line.split())
        for word in words:
            if word.startswith("-"):
                if word.removeprefix("--") in valued:
                    next(words, None)
                continue
            if SETTING_NAME.fullmatch(word):
                named.append(word)
            break
    return named


def _code(text: str) -> list[str]:
    """The code of a page: each fenced block, and each code span outside them."""
    return [*FENCE.findall(text), *(span.group(2) for span in CODE_SPAN.finditer(FENCE.sub("", text)))]


def _set_named(code: str, settings: set[str]) -> list[tuple[str, set[str]]]:
    """Each name the code gives --set, with the names --set takes."""
    return [(name, settings) for name in SETTING_SET.findall(code)]


def test_every_setting_a_page_names_to_aw_settings_or_set_is_one():
    """A name a page gives `aw settings` is a setting, a group of the table, a role option, a secret (which it sends
    to aw vault), a field of host.yml (which it sends there) or edit, after any of its options, and one it gives
    `--set` a setting or a role option --set passes through: what aw knows by name, so a misspelt name in a command is
    caught here, not by the person who types it."""
    from claude_vm.fleet import hosts, passthrough, registry, secrets

    options = passthrough.options()
    settings = {each.name for each in registry.rows()} | {each.name for each in options if each.refused is None}
    shown = {*settings, *(each.name for each in options), *registry.GROUPS, *passthrough.described()}
    shown |= {*secrets.names(), *hosts.FIELDS, "edit"}
    pages = [*_texts("docs"), *((REPO / name, (REPO / name).read_text()) for name in [*ROOT_PAGES, *RULE_FILES])]
    unknown = sorted(
        f"{path.relative_to(REPO)}: {said}"
        for path, text in pages
        if path.suffix == ".md"
        for code in _code(text)
        for said, known in [*((name, shown) for name in _named(code)), *_set_named(code, settings)]
        if said not in known
    )
    assert unknown == []


def test_every_secret_a_page_names_to_aw_vault_is_one():
    """A name a page gives `aw vault` is one of the vault's closed list, after any of its options: a misspelt secret in
    a command is caught here, not by the person who types it, whom aw would refuse."""
    from claude_vm.fleet import secrets

    pages = [*_texts("docs"), *((REPO / name, (REPO / name).read_text()) for name in [*ROOT_PAGES, *RULE_FILES])]
    unknown = sorted(
        f"{path.relative_to(REPO)}: {name}"
        for path, text in pages
        if path.suffix == ".md"
        for code in _code(text)
        for name in _named(code, "vault")
        if name not in secrets.names()
    )
    assert unknown == []


YAML_FENCE = re.compile(r"^```ya?ml\n(.*?)^```", re.M | re.S)
GUIDE_FOLDERS = ("getting-started", "guides")


def _yaml_named(example: object) -> tuple[str, list[str]]:
    """What a guide's YAML example is and the names it gives: a machines.yml listing (every top value a mapping with
    an address) and its fields, else settings, each top key and each key of a machine's mapping under machines."""
    if not isinstance(example, dict):
        return "settings", []
    entries = list(example.values())
    if entries and all(isinstance(each, dict) and "address" in each for each in entries):
        return "listing", [field for each in entries for field in each]
    named = []
    for key, value in example.items():
        if key == "machines" and isinstance(value, dict):
            named += [name for each in value.values() if isinstance(each, dict) for name in each]
        else:
            named.append(key)
    return "settings", named


def _refusals(block: str) -> list[str]:
    """Why each settings file aw reads (the fleet's settings.yml, a host's, client.yml) refuses block, as
    fleet/overrides.py reads one; none where one of them takes it whole."""
    from claude_vm.fleet import overrides

    said = []
    for kind in (overrides.FLEET, overrides.HOST, overrides.CLIENT):
        try:
            overrides._file(Path("example.yml"), block.encode(), kind, {})
        except overrides.Refused as error:
            said.append(f"{kind}: {error}")
        else:
            return []
    return said


def test_every_yaml_example_of_a_guide_is_a_file_aw_takes():
    """A YAML example the person copies into a file aw reads: one of machines.yml writes its fields alone, and any
    other is taken whole by the reader of the fleet's settings.yml, a host's or client.yml, which refuses a name that
    is no setting and one where it does not go (a fleet setting under machines/<name>, a name straight under
    machines:). Caught here, not by the person who copies it."""
    from claude_vm.fleet import machines

    fields = {*machines.REQUIRED, *machines.OPTIONAL}
    examples = [
        (path, block, *_yaml_named(yaml.safe_load(block)))
        for path, text in _texts(*(f"docs/{folder}" for folder in GUIDE_FOLDERS))
        if path.suffix == ".md"
        for block in YAML_FENCE.findall(text)
    ]
    assert {"common_harden_ssh", "vm_ssh_options", "address", "repos"} <= {
        name for *_, names in examples for name in names
    }
    refused = [
        f"{path.relative_to(REPO)}: {said}"
        for path, block, kind, names in examples
        for said in ([name for name in names if name not in fields] if kind == "listing" else _refusals(block))
    ]
    assert refused == []


def test_every_guide_in_the_nav_has_a_row_in_the_wiki_s_map():
    """docs/README.md maps the wiki: a guide or a getting-started page in the nav with no row there is a page a
    reader of the map never finds."""
    nav = tomllib.loads((REPO / "zensical.toml").read_text())["project"]["nav"]

    def entries(items):
        for item in items:
            values = [item] if isinstance(item, str) else item.values()
            for value in values:
                yield from entries(value) if isinstance(value, list) else [value]

    readme = (DOCS / "README.md").read_text()
    guides = [entry for entry in entries(nav) if entry.split("/")[0] in GUIDE_FOLDERS]
    assert "guides/machines.md" in guides
    assert [entry for entry in guides if f"]({entry})" not in readme] == []


def test_the_control_vm_guide_says_how_a_phone_puts_the_page_on_its_home_screen():
    """Card L35 (L43's fourth round, finding 14): notifications are offered only in the Home Screen app, so the
    guide's Devices section says how a phone gets there: Safari, the passkey, Share, then Add to Home Screen, a sign-in
    once from the icon; and that a one-time link is never reloaded."""
    text = " ".join((DOCS / "guides" / "control-vm.md").read_text().split())
    devices = text[text.index("## Devices, and revoking one") :]
    wanted = (
        "open the phone's link in Safari and make the passkey there; then, in Safari, Share, then Add to Home Screen.",
        "Open the page from that icon and sign in once with the passkey,",
        "Notifications are offered only there",
        "go to Set up, then Notifications (`/setup#notifications`",
        "so it is never reloaded",
    )
    assert [each for each in wanted if each not in devices] == []


def test_the_agents_guide_shows_the_permission_rules_aw_mcp_prints():
    """agents.md's block is what aw mcp prints (engine/mcp.py's _rules), less its two spaces of indent: a rule added to
    or taken from either side is a page that tells a person other rules than the ones they are given."""
    from claude_vm.engine import mcp

    printed = mcp._rules().split("\n")
    block = [line.removeprefix("  ") for line in printed[printed.index('  "permissions": {') :]]
    assert "```json\n" + "\n".join(block) + "\n```" in (DOCS / "guides" / "agents.md").read_text()


def test_no_page_repeats_a_heading():
    """GitHub suffixes a repeated heading's anchor -1, the site _1: a link to it works in one only."""
    repeated = []
    for page in _pages():
        slugs = [_slug(h) for h in _headings(page)]
        repeated += [f"{page.relative_to(DOCS)}: {s}" for s in sorted({s for s in slugs if slugs.count(s) > 1})]
    assert repeated == []


def test_every_page_is_in_the_nav_and_every_nav_entry_is_a_page():
    def entries(nav):
        for item in nav:
            if isinstance(item, str):
                yield item
            else:
                for value in item.values():
                    yield from entries(value) if isinstance(value, list) else [value]

    nav = list(entries(tomllib.loads((REPO / "zensical.toml").read_text())["project"]["nav"]))
    pages = {str(p.relative_to(DOCS)) for p in _pages()}
    assert sorted(set(nav) - pages) == [], "the nav names pages that do not exist"
    assert sorted(pages - set(nav)) == [], "pages missing from the nav in zensical.toml"
    assert len(nav) == len(set(nav)), "a page is in the nav twice"


def test_the_docs_hook_runs_when_the_settings_table_changes():
    # The settings page is made from fleet/registry.py and secrets.py (tools/docs.py's settings_from_table).
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    hook = next(h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "docs")
    for source in ("lib/claude_vm/fleet/registry.py", "lib/claude_vm/fleet/secrets.py"):
        assert re.search(hook["files"], source), source


def test_no_file_of_docs_is_past_the_large_files_hook_s_limit_or_passed_over():
    """pre-commit's check-added-large-files refuses a file past its limit, 500 KB unless --maxkb says another, and
    reads only what its files and types take and its exclude leaves, the config's own and the hook's: §16 grew to one
    page of 517 KB, exempted until it became a page a section (docs/development/docs.md). Every file of docs/ is
    within the limit, and the hook reads each."""
    from identify.identify import tags_from_path

    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    hook = next(h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "check-added-large-files")
    args = hook.get("args", [])
    given = [a.split("=", 1)[1] for a in args if a.startswith("--maxkb=")]
    given += [args[i + 1] for i, a in enumerate(args[:-1]) if a == "--maxkb"]
    limit = int(given[-1]) if given else 500
    takes = [re.compile(f) for f in (config.get("files"), hook.get("files")) if f]
    excludes = [re.compile(e) for e in (config.get("exclude"), hook.get("exclude")) if e]
    types, types_or, not_types = (set(hook.get(k, [])) for k in ("types", "types_or", "exclude_types"))

    def read(path: str) -> bool:
        tags = tags_from_path(str(REPO / path))
        named = all(f.search(path) for f in takes) and not any(e.search(path) for e in excludes)
        return named and types <= tags and (not types_or or bool(types_or & tags)) and not not_types & tags

    files = [str(path.relative_to(REPO)) for path in _files("docs")]
    assert [f for f in files if not read(f)] == [], "the large-files hook passes over these"
    assert [f for f in files if -(-(REPO / f).stat().st_size // 1024) > limit] == [], f"past {limit} KB: split it"


# ---------------------------------------------------------------- links and citations ----


def test_no_relative_link_leaves_docs():
    """A link out of docs/ works on GitHub and is a dead link on the site."""
    leaving = []
    for page in _pages():
        for target in _links(page):
            path = target.split("#")[0]
            if path and not (page.parent / path).resolve().is_relative_to(DOCS):
                leaving.append(f"{page.relative_to(REPO)}: {target}")
    assert leaving == [], "name the file in backticks, or link to it on GitHub"


@pytest.mark.parametrize("name", [*ROOT_PAGES, *RULE_FILES])
def test_links_from_the_root_files_resolve(name):
    page = REPO / name
    broken = []
    for target in [*_links(page), *_links(page, IMAGE)]:
        path, _, anchor = target.partition("#")
        dest = (page.parent / path).resolve() if path else page
        if not dest.exists():
            broken.append(f"{target}: no such file")
        elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
            broken.append(f"{target}: no such heading")
    assert broken == []


# The README's pictures, drawn from a real fleet with every name in them replaced: what they may show of an address,
# an e-mail, a tailnet or a home folder is one of these placeholders. The addresses RFC 5737 keeps for documentation,
# and the pictures' two made-up tailnet addresses alone, never Tailscale's range (100.64.0.0/10), where every real
# tailnet address is; the domains RFC 2606 reserves, and any name under them; the pictures' tailnet, and any machine's
# name in it; the two home folders they show, a Mac's and a VM's.
PICTURES = ".github/assets"
PICTURE_PLACEHOLDERS = {
    "address": ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "100.64.0.100/32", "100.64.10.100/32"),
    "e-mail": ("example.com", "example.net", "example.org"),
    "tailnet": ("tailnet-x.ts.net",),
    "home": ("/Users/alice/", "/home/dev/"),
}
PICTURE_NAMES = {
    "address": re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?!\.?\d)"),
    "e-mail": re.compile(r"[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    "tailnet": re.compile(r"(?:[A-Za-z0-9-]+\.)+ts\.net\b", re.I),
    "home": re.compile(r"(?<![\w.-])/(?:Users|home)/[^/\s<>\"'&()…]*"),
}


def _placeholder(kind: str, name: str) -> bool:
    allowed = PICTURE_PLACEHOLDERS[kind]
    if kind == "address":
        octets = [int(part) for part in name.split(".")]
        if max(octets) > 255:
            return True  # four numbers no address can be; a leading zero is read as an address still
        address = ipaddress.IPv4Address(bytes(octets))
        return any(address in ipaddress.IPv4Network(net) for net in allowed)
    if kind == "home":
        return f"{name}/" in allowed
    domain = name.rpartition("@")[2].lower()
    return any(domain == ok or domain.endswith(f".{ok}") for ok in allowed)


def _not_placeholders(pictures: list[Path]) -> dict[str, list[str]]:
    """Each picture's addresses, e-mails, tailnet names and home folders that are no placeholder, by its name. A
    picture is read whole, its markup, attributes and title too, a character reference as the character it stands
    for. Its markup stays: a line's coloured spans are set apart by their positions, not by spaces, so text joined
    across them would read one word into the next."""
    shown = {}
    for picture in pictures:
        whole = html.unescape(picture.read_bytes().decode("utf-8", "replace"))
        names = set()
        for kind, pattern in PICTURE_NAMES.items():
            names |= {name for name in pattern.findall(whole) if not _placeholder(kind, name)}
        if names:
            shown[picture.name] = sorted(names)
    return shown


def test_the_readme_s_pictures_show_placeholders_only():
    """No real address, account, tailnet or home folder reaches the README's first screen with a redraw: gitleaks
    looks for secrets, not for these. A file not yet added is read too."""
    pictures = repo_files(PICTURES, untracked=True)
    assert pictures, f"no picture in {PICTURES}"
    assert _not_placeholders(pictures) == {}


@pytest.mark.parametrize(
    ("planted", "found"),
    [
        ("192.0.3.10", "192.0.3.10"),
        ("192.0.3&#46;10", "192.0.3.10"),
        ("010.1.2.3", "010.1.2.3"),
        ("100.101.102.103", "100.101.102.103"),
        ("100.64.0.101", "100.64.0.101"),
        ("someone@example-mail.com", "someone@example-mail.com"),
        ("alpha.tailnet-y.ts.net", "alpha.tailnet-y.ts.net"),
        ("/home/alice/projects", "/home/alice"),
    ],
)
def test_the_pictures_scan_finds_a_name_that_is_no_placeholder(tmp_path, planted, found):
    """One near miss of each placeholder, alone in a copy of a picture: the scan names it, and nothing else."""
    picture = tmp_path / "aw-status.svg"
    text = (REPO / PICTURES / picture.name).read_text()
    picture.write_text(text.replace("</text>", f"<tspan>{planted}</tspan></text>", 1))
    assert _not_placeholders([picture]) == {picture.name: [found]}


def test_every_docs_page_the_repository_names_exists():
    """Comments and messages point readers at the wiki by path (docs/guides/vscode.md)."""
    named = re.compile(r"\bdocs/[\w./-]+\.md\b")
    # Paths the guard must refuse, and test IDs that name them; and the repository sync's, today's and the engine's,
    # which carry the working documents beside the wiki that the guard refuses.
    fixtures = {
        REPO / "tests" / "unit" / "test_tracked_files.py",
        REPO / "tests" / "unit" / "durations.json",
        REPO / "tests" / "unit" / "test_repo_sync.py",
        REPO / "tests" / "unit" / "test_aw_repo_sync.py",
    }
    missing = []
    for path, text in _texts("."):
        if path in fixtures:
            continue
        for match in sorted(set(named.findall(text))):
            if not (REPO / match).exists():
                missing.append(f"{path.relative_to(REPO)}: {match}")
    assert missing == []


def test_every_repository_path_in_a_code_span_is_a_file_or_one_git_ignores():
    """The wiki, CLAUDE.md and its rules files name the repository's files in backticks, never by a link out of
    docs/, so a file moved or renamed would leave its old path behind without a word: each must be a file or folder
    of the checkout, or one git ignores on purpose, the user's own settings (inventory/hosts.yml) among them."""
    present = {str(path.relative_to(REPO)) for path in _files(".")}
    folders = {str(parent) for path in present for parent in Path(path).parents if str(parent) != "."}
    tops = {path.split("/")[0] for path in present if "/" in path}
    pages = [REPO / "CLAUDE.md", *(REPO / name for name in RULE_FILES), DOCS / "README.md"]
    pages += [p for p in _files("docs") if p.parent != DOCS]
    absent = {}
    for page in pages:
        for match in CODE_SPAN.finditer(page.read_text()):
            span = match.group(2).strip()
            if REPO_PATH.fullmatch(span) and "/" in span and span.split("/")[0] in tops:
                if span.rstrip("/") not in present | folders:
                    absent.setdefault(span, page.relative_to(REPO))
    ignored = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],
        cwd=REPO,
        input="\n".join(absent),
        capture_output=True,
        text=True,
    ).stdout.split()
    assert {span: str(page) for span, page in absent.items() if span not in ignored} == {}


# CLAUDE.md's sections of rule groups, in order, which it and its rules files of .claude/rules/ hold between them. Under
# each heading, one paragraph that says what the section holds, then the groups: a bullet at the margin and the lines
# indented under it, blank ones included, to the next bullet or heading. A group is the rule, its section's link and the
# test that holds it, in at most GROUP_LINES lines (the rule book's budget); any other line of the section is a group's
# that the count would miss. A rules file holds no other section, and links from two folders down.
RULE_SECTIONS = (
    "Invariants — do not break these",
    "Architecture, and why it looks like this",
    "Things that have bitten this repo",
    "Inside layer 1",
)
GROUP_LINES = 8
# A span that names a test: a file of tests/unit/, then a class or test in it, a test of the class, and a case's ID.
NAMED_TEST = re.compile(r"(?:tests/unit/)?(test_\w+\.py)((?:::\w+)*)(?:\[[^\]]*\])?")
NAMED_CASE = re.compile(r"test_\w+|Test[A-Z]\w*")
# What holds a rule: a test file, or a Molecule scenario (a role's, or one of molecule/).
HOLDER = re.compile(rf"{NAMED_TEST.pattern}|(?:roles/\w+/)?molecule/\w+(?:/\w+)?")
# The memory page: a file past 200 lines "consume[s] more context and may reduce adherence"; the root, which loads at
# every start and holds the security groups that cross areas, what it measures (card K21j, review 666).
RULES_LINES = 200
ROOT_LINES = 240


# The owner's rules (2026-12-09, narrowed 2026-12-21 at card K21j and ruled on review 666): a security group whose
# rule binds code in more than one area (an address or a secret in git, what is the fleet's and what a deletion takes,
# what an agent may reach, a clause that binds every module) is CLAUDE.md's; one whose code is one area's, or sits in a
# few named modules beyond it (RESTS_ON), is that area's rules file's. Each group by its opening, and the one file that
# holds it.
SECURITY_GROUPS = {
    "No addresses in git.": "CLAUDE.md",
    "No secrets in git.": "CLAUDE.md",
    "A VM is the fleet's by its pool and a valid record": "CLAUDE.md",
    "A golden template holds nothing of one VM's": ".claude/rules/proxmox.md",
    "A template the project did not build is only read and cloned.": ".claude/rules/proxmox.md",
    "What a machine installs that its vendor signs is held to the signature": ".claude/rules/guest.md",
    "An API key and Remote Control are mutually exclusive.": ".claude/rules/guest.md",
    "The GitHub sign-in converges both ways": ".claude/rules/guest.md",
    "Tests never open the developer's browser": ".claude/rules/tests.md",
    "Claude's sign-in comes back over a forward": ".claude/rules/guest.md",
    "Tests never touch a real Proxmox, GitHub, Tailscale or hypervisor.": ".claude/rules/tests.md",
    "Tailscale's auth key joins a VM once": ".claude/rules/guest.md",
    "A host is a folder of the fleet's files": ".claude/rules/fleet.md",
    "The product writes on this computer, outside the checkout, only what one list names.": "CLAUDE.md",
    "Where the route goes through the Proxmox host": ".claude/rules/engine.md",
    "The managed SSH config gets a block only for a name and an address": ".claude/rules/engine.md",
    "`aw code` writes in one directory of its own on the VM": ".claude/rules/engine.md",
    "The repository sync carries the checkout": ".claude/rules/engine.md",
    "`aw destroy` saves what of a VM's Claude Code sessions exists only there": ".claude/rules/proxmox.md",
    "Tests never read or write the developer's `~/.claude`.": ".claude/rules/tests.md",
    "Tests never write into the developer's `~/.ssh`.": ".claude/rules/tests.md",
    "Tests never read or write the developer's fleet folder.": ".claude/rules/tests.md",
    "A process that holds the opened vault dumps no core": "CLAUDE.md",
    "Tests never touch the login keychain": ".claude/rules/tests.md",
    "`aw init` writes only what is still unset": ".claude/rules/proxmox.md",
    "`aw init`'s offer is the one change the product makes on Proxmox": ".claude/rules/proxmox.md",
    "`aw status` is read-only information": ".claude/rules/proxmox.md",
    "`aw settings` reads without changing anything": ".claude/rules/fleet.md",
    "The MCP server runs `aw` and nothing else": "CLAUDE.md",
    "An agent never chooses where a credential goes": "CLAUDE.md",
    "One transport sends every HTTPS request of the engine": ".claude/rules/engine.md",
    "One class sends the Proxmox token": ".claude/rules/engine.md",
    "Every `ssh` the new engine starts carries `BatchMode=yes`": ".claude/rules/engine.md",
    "`aw destroy` deletes only what it read itself": "CLAUDE.md",
    "`gitleaks --staged` scans the index": "CLAUDE.md",
    "Every become, layer 1's, layer 2's and status's probe's, is root": ".claude/rules/guest.md",
    "ansible-core 2.22 masks every secret it registered": ".claude/rules/guest.md",
    "On a controller, the service keeps no secret": ".claude/rules/control.md",
    "A job gets only what its kind allows, on a grant it redeems itself": ".claude/rules/control.md",
    "An approval is verified by one check": ".claude/rules/control.md",
    "A job changes only the machines it names": ".claude/rules/control.md",
    "No job waits on a person": ".claude/rules/control.md",
    "The status read job changes nothing": ".claude/rules/control.md",
    "On a controller, every name is `names.py`'s": ".claude/rules/control.md",
    "With several hosts, every line that names a VM names its host by `host_flag`": "CLAUDE.md",
    "Only `lib/claude_vm/fleet/paths.py` names a fleet's folders and `AGENT_WAREHOUSE_HOME`": "CLAUDE.md",
    "Only `REVEALS`'s modules call `Secret.reveal()`.": "CLAUDE.md",
    "The sign-ins open a page and give GitHub's code to a clipboard only under `login_desktop`": "CLAUDE.md",
}
# Each group of a rules file by its opening, and the modules it binds that it names in no code span (review 666's
# finding 1): each tracked file a glob of them matches is one its file's paths: globs load for.
RESTS_ON = {
    "The repository sync carries the checkout": (
        "lib/claude_vm/repo_sync.py",
        "lib/claude_vm/guest/helper/git_sync_apply.py",
    ),
    "`aw code` writes in one directory of its own on the VM": (
        "lib/claude_vm/editors/**",
        "lib/claude_vm/sessions.py",
        "lib/claude_vm/guest/helper/{claude_config_carry,claude_sessions_copy,git_sync_apply}.py",
        "lib/claude_vm/control/client/code.py",
    ),
    "A golden template holds nothing of one VM's": (
        "lib/claude_vm/golden.py",
        "playbooks/generalize.yml",
        "playbooks/tasks/golden_*.yml",
    ),
    "`aw destroy` saves what of a VM's Claude Code sessions exists only there": (
        "lib/claude_vm/control/client/saves.py",
    ),
    "Where the route goes through the Proxmox host": (
        "lib/claude_vm/control/bootstrap.py",
        "lib/claude_vm/control/job/reach.py",
        "lib/claude_vm/control/client/code.py",
        "lib/claude_vm/control/machines.py",
    ),
    "The managed SSH config gets a block only for a name and an address": (
        "lib/claude_vm/control/client/{jump,code}.py",
    ),
    "Tailscale's auth key joins a VM once": ("lib/claude_vm/engine/{signin_tailscale,configure}.py",),
    "An API key and Remote Control are mutually exclusive.": ("lib/claude_vm/engine/signin_claude.py",),
    "The GitHub sign-in converges both ways": ("lib/claude_vm/engine/signin_github.py",),
    "Claude's sign-in comes back over a forward": (
        "lib/claude_vm/control/client/login.py",
        "lib/claude_vm/control/job/signin.py",
        "lib/claude_vm/control/service/signins.py",
    ),
    "`aw init` writes only what is still unset": ("lib/claude_vm/engine/{certificate,init_api}.py",),
    "`aw init`'s offer is the one change the product makes on Proxmox": ("lib/claude_vm/engine/init_api.py",),
    "`aw status` is read-only information": ("lib/claude_vm/control/client/status.py",),
    "`aw settings` reads without changing anything": ("lib/claude_vm/control/client/settings.py",),
    "One transport sends every HTTPS request of the engine": (
        "lib/claude_vm/vendors/**",
        "lib/claude_vm/control/updater/updater.py",
    ),
    "Every `ssh` the new engine starts carries `BatchMode=yes`": (
        "lib/claude_vm/control/client/transport.py",
        "lib/claude_vm/control/bootstrap.py",
        "lib/claude_vm/guest/layer1.py",
        "lib/claude_vm/status/reach.py",
    ),
}


def _rule_texts() -> dict[str, str]:
    """CLAUDE.md and each rules file, by its path from the checkout's top."""
    return {name: (REPO / name).read_text() for name in ["CLAUDE.md", *RULE_FILES]}


def _group_problems(text: str, name: str = "CLAUDE.md", up: str = "") -> list[str]:
    lines = text.splitlines()
    headings = [number for number, line in enumerate(lines) if line.startswith("## ")]
    problems = [
        f"{name}:{at + 1}: a section that is no rule section"
        for at in headings
        if up and lines[at][3:] not in RULE_SECTIONS
    ]
    for start, end in pairwise([*headings, len(lines)]):
        if lines[start][3:] not in RULE_SECTIONS:
            continue
        number = start + 1
        while number < end and not lines[number].strip():
            number += 1
        while number < end and lines[number].strip() and not lines[number].startswith("- "):
            number += 1
        bullets = [at for at in range(number, end) if lines[at].startswith("- ")]
        for at in range(number, (bullets or [end])[0]):
            if lines[at].strip():
                problems.append(f"{name}:{at + 1}: a line of no group, past the section's opening paragraph")
        for first, after in pairwise([*bullets, end]):
            while not lines[after - 1].strip():
                after -= 1
            group = lines[first:after]
            if len(group) > GROUP_LINES:
                problems.append(f"{name}:{first + 1}: {len(group)} lines, past {GROUP_LINES}")
            problems += [
                f"{name}:{first + at + 1}: a line of no group, not indented under the bullet"
                for at, line in enumerate(group)
                if at and line.strip() and not line.startswith("  ")
            ]
            whole = "\n".join(group)
            if not any(target.startswith(f"{up}docs/") for target in LINK.findall(whole)):
                problems.append(f"{name}:{first + 1}: no link to the section that says why")
            if not any(HOLDER.fullmatch(span.group(2).strip()) for span in CODE_SPAN.finditer(whole)):
                problems.append(f"{name}:{first + 1}: names no test that holds it")
    return problems


def _sections_missing(texts: list[str]) -> list[str]:
    held = {line[3:] for text in texts for line in text.splitlines() if line.startswith("## ")}
    return [f"no section {name}" for name in RULE_SECTIONS if name not in held]


def test_every_rule_group_of_claude_md_is_its_rule_its_section_s_link_and_its_test_in_8_lines():
    texts = _rule_texts()
    up = {name: "" if name == "CLAUDE.md" else "../../" for name in texts}
    assert [problem for name, text in texts.items() for problem in _group_problems(text, name, up[name])] == []
    assert _sections_missing(list(texts.values())) == []
    others = "".join(f"## {name}\n\n" for name in RULE_SECTIONS[1:])
    whole = f"## {RULE_SECTIONS[0]}\n\nWhat.\n\n- **Rule.** Read [§1](docs/README.md) first.\n  `test_a.py`.\n{others}"
    assert _group_problems(whole) == []
    for fault, problem in (
        (("[§1](docs/README.md)", "§1"), "5: no link to the section that says why"),
        (("`test_a.py`", "`tests/unit/aw_kit.py`"), "5: names no test that holds it"),
        (("first.\n", "first.\n" + "  more.\n" * 7), "5: 9 lines, past 8"),
        (("first.\n", "first.\n\n" + "  more.\n" * 6), "5: 9 lines, past 8"),
        (("first.\n", "first.\n* **Rule.** More.\n"), "6: a line of no group, not indented under the bullet"),
        (("What.\n\n", "What.\n\nMore.\n\n"), "5: a line of no group, past the section's opening paragraph"),
    ):
        assert _group_problems(whole.replace(*fault)) == [f"CLAUDE.md:{problem}"], fault
    assert _sections_missing([whole.replace(others, "")]) == [f"no section {name}" for name in RULE_SECTIONS[1:]]
    rules = whole.replace("](docs/", "](../../docs/")
    assert _group_problems(rules, "x.md", "../../") == []
    assert _group_problems(whole, "x.md", "../../") == ["x.md:5: no link to the section that says why"]
    assert _group_problems(f"{rules}## Notes\n", "x.md", "../../") == ["x.md:13: a section that is no rule section"]


def _brace(pattern: str) -> list[str]:
    """A glob's brace groups expanded: lib/{a,b}.py is lib/a.py and lib/b.py."""
    if not (group := re.search(r"\{([^{}]*)\}", pattern)):
        return [pattern]
    return [
        whole
        for each in group.group(1).split(",")
        for whole in _brace(pattern[: group.start()] + each + pattern[group.end() :])
    ]


def _glob(pattern: str) -> re.Pattern[str]:
    """A paths: glob as the memory page reads one, from the checkout's top: ** any folders, * and ? within a name; one
    with a / names its path from the top, a leading one only that, and one with none a name at any depth (*.md)."""
    out = "" if "/" in pattern else "(?:.*/)?"
    for token in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]", pattern.lstrip("/")):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(token) or re.escape(token)
    return re.compile(out)


def _groups(text: str) -> list[tuple[int, str]]:
    """Each group of a section of rule groups, by its first line's number: its bullet and the lines under it."""
    groups: list[tuple[int, list[str]] | None] = []
    section = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:] in RULE_SECTIONS
            groups.append(None)
        elif section and line.startswith("- "):
            groups.append((number, [line]))
        elif groups and groups[-1] and (line.startswith("  ") or not line.strip()):
            groups[-1][1].append(line)
        elif line.strip():
            groups.append(None)
    return [(number, "\n".join(lines)) for number, lines in filter(None, groups)]


def _named_files(group: str, tracked: set[str]) -> list[tuple[str, str]]:
    """Each file a group names in a code span, with the span: a test as NAMED_TEST reads one, a file of tests/unit/;
    else a tracked file by its path from the checkout's top, from lib/claude_vm/ or from tests/unit/. A span that names
    no tracked file is a word, and so is aw (the command, never the launcher's file); CLAUDE.md loads at every start."""
    named = []
    for match in CODE_SPAN.finditer(group):
        span = match.group(2).strip()
        if test := NAMED_TEST.fullmatch(span):
            named.append((span, f"tests/unit/{test.group(1)}"))
        elif REPO_PATH.fullmatch(span) and span not in ("aw", "CLAUDE.md"):
            places = (span, f"lib/claude_vm/{span}", f"tests/unit/{span}")
            named += [(span, path) for path in places if path in tracked][:1]
    return named


def _rules_problems(name: str, text: str, tracked: list[str], mapped: str, root: str) -> list[str]:
    """What keeps a rules file from loading and holding as CLAUDE.md says: its frontmatter's paths: globs, each brace
    of each matching a tracked file, and every file and test a group names matched by one, since a group is in a rules
    file only where what can break it loads it; its groups (_group_problems); the file map's entry and CLAUDE.md's
    naming it."""
    front = re.match(r"---\n(.*?)\n---\n", text, re.S)
    meta = yaml.safe_load(front.group(1)) if front else None
    globs = meta.get("paths") if isinstance(meta, dict) and set(meta) == {"paths"} else None
    problems = []
    if not (isinstance(globs, list) and globs and all(isinstance(each, str) for each in globs)):
        problems.append(f"{name}: no paths: list of globs in its frontmatter, and nothing else there")
        globs = []
    for pattern in globs:
        for each in _brace(pattern):
            if not any(_glob(each).fullmatch(path) for path in tracked):
                problems.append(f"{name}: {pattern} ({each}) matches no tracked file")
    loads = [_glob(each) for pattern in globs for each in _brace(pattern)]
    for number, group in _groups(text):
        problems += [
            f"{name}:{number}: names {span}, which its globs miss"
            for span, path in _named_files(group, set(tracked))
            if not any(each.fullmatch(path) for each in loads)
        ]
    problems += _group_problems(text, name, "../../")
    if len(text.splitlines()) > RULES_LINES:
        problems.append(f"{name}: {len(text.splitlines())} lines, past {RULES_LINES}")
    if not re.search(rf"(?<![\w.-]){re.escape(Path(name).name)}(?![\w-])", mapped):
        problems.append(f"{name}: the file map leaves it out")
    if f"`{name}`" not in root:
        problems.append(f"{name}: CLAUDE.md does not name it")
    return problems


def test_each_rules_file_loads_by_globs_that_match_tracked_files_names_each_group_s_test_and_is_in_the_file_map():
    """CLAUDE.md keeps the security groups that cross areas, at most ROOT_LINES lines, and each area's groups are in a
    rules file of .claude/rules/, which Claude Code loads when a file its globs name is read or edited: a glob that
    names no file loads its rules for nothing a builder touches, a group without its test is held by nothing, and a
    file the map leaves out is not on the page a reader is sent to."""
    tracked = [str(path.relative_to(REPO)) for path in _files()]
    mapped = _file_map_entries((DOCS / "architecture" / "file-map.md").read_text()).get(".claude/rules", "")
    root = (REPO / "CLAUDE.md").read_text()
    assert RULE_FILES and len(root.splitlines()) <= ROOT_LINES
    problems = [
        problem
        for name in RULE_FILES
        for problem in _rules_problems(name, (REPO / name).read_text(), tracked, mapped, root)
    ]
    assert problems == []
    name = ".claude/rules/x.md"
    files = ["aw", "justfile", "lib/a.py", "lib/b.py", "lib/z.py", "c/d/e.md", "tests/unit/test_a.py"]
    made = '---\npaths:\n  - "lib/{a,b}.py"\n  - "*.md"\n  - "tests/unit/test_a.py"\n---\n\nWhat.\n\n'
    made += "## Invariants — do not break these\n\n"
    made += "- **Rule.** Read [§1](../../docs/README.md) first.\n  `aw` runs it, `test_a.py`.\n"
    assert _rules_problems(name, made, files, "x.md  what\n", f"`{name}`") == []
    for text, entry, problem in (
        (made.replace("{a,b}", "{a,c}"), "x.md  what\n", f"{name}: lib/{{a,c}}.py (lib/c.py) matches no tracked file"),
        (
            made.replace("`test_a.py`", "`tests/unit/aw_kit.py`"),
            "x.md  what\n",
            f"{name}:12: names no test that holds it",
        ),
        (made, "y.md  what\n", f"{name}: the file map leaves it out"),
        (
            made.replace("`test_a.py`", "`lib/z.py` and `test_a.py`"),
            "x.md  what\n",
            f"{name}:12: names lib/z.py, which its globs miss",
        ),
        (
            made.replace("`test_a.py`", "`test_b.py::test_c`"),
            "x.md  what\n",
            f"{name}:12: names test_b.py::test_c, which its globs miss",
        ),
        (made.replace("`aw`", "`justfile`"), "x.md  what\n", f"{name}:12: names justfile, which its globs miss"),
    ):
        assert _rules_problems(name, text, files, entry, f"`{name}`") == [problem]
    expected = {"*.md": True, "/*.md": False, "c/*.md": False, "c/**/*.md": True}
    assert {each: _glob(each).fullmatch("c/d/e.md") is not None for each in expected} == expected


def _security_problems(texts: dict[str, str]) -> list[str]:
    """Each security group that is not a group of its one file: held by no file, or by two."""
    placed = {
        opening: [name for name, text in texts.items() if f"\n- **{opening}" in text] for opening in SECURITY_GROUPS
    }
    return [
        f"{opening}: held by {names or 'no file'}, not by {SECURITY_GROUPS[opening]} alone"
        for opening, names in placed.items()
        if names != [SECURITY_GROUPS[opening]]
    ]


def _rests_on_problems(texts: dict[str, str], tracked: list[str]) -> list[str]:
    """Each module RESTS_ON names for a group that the rules file holding it does not load for, and each of its globs
    that names no tracked file; a group of CLAUDE.md loads at every start."""
    problems = []
    for opening, modules in RESTS_ON.items():
        held = [name for name, text in texts.items() if f"\n- **{opening}" in text]
        front = re.match(r"---\n(.*?)\n---\n", texts[held[0]], re.S) if held else None
        globs = yaml.safe_load(front.group(1)).get("paths", []) if front else []
        loads = [_glob(each) for pattern in globs for each in _brace(pattern)]
        for module in modules:
            found = [path for each in _brace(module) for path in tracked if _glob(each).fullmatch(path)]
            if not found:
                problems.append(f"{opening}: {module} is no tracked file")
            if held != ["CLAUDE.md"]:
                missed = [path for path in found if not any(load.fullmatch(path) for load in loads)]
                problems += [f"{opening}: {path} loads no copy of it" for path in missed]
    return problems


def test_every_group_loads_with_each_module_it_rests_on_that_it_names_in_no_code_span():
    """A group behind globs loads where a module that can break it is read or edited, the modules its words govern
    without naming them in a code span among them (review 666's finding 1): a glob that leaves one out loads the rule
    for none of its edits."""
    tracked = [str(path.relative_to(REPO)) for path in _files()]
    texts = _rule_texts()
    assert _rests_on_problems(texts, tracked) == []
    name = ".claude/rules/engine.md"
    cut = {**texts, name: texts[name].replace('  - "lib/claude_vm/{repo_sync,sessions}.py"\n', "")}
    assert _rests_on_problems(cut, tracked) == [
        "The repository sync carries the checkout: lib/claude_vm/repo_sync.py loads no copy of it",
        "`aw code` writes in one directory of its own on the VM: lib/claude_vm/sessions.py loads no copy of it",
    ]


def test_every_security_group_is_in_its_one_file_and_in_no_other():
    """A security group that crosses areas loads at every start, in CLAUDE.md; one of one area's files loads with
    them, in that area's rules file: a group dropped from its file is held by nothing, and one left in two is two rules
    that drift apart."""
    texts = _rule_texts()
    assert _security_problems(texts) == []
    opening, name = "No job waits on a person", ".claude/rules/control.md"
    dropped = {**texts, name: texts[name].replace(f"\n- **{opening}", "\n- **No job")}
    assert _security_problems(dropped) == [f"{opening}: held by no file, not by {name} alone"]
    twice = {**texts, "CLAUDE.md": f"{texts['CLAUDE.md']}\n- **{opening}**\n"}
    assert _security_problems(twice) == [f"{opening}: held by ['CLAUDE.md', '{name}'], not by {name} alone"]


@functools.cache
def _cases(source: str) -> frozenset[tuple[str, ...]]:
    """The tests and test classes a test file defines, by their path (test_x, TestA, TestA::test_b): a function or a
    class at the top, or a method of a test class; a helper, a nested function or a fixture is none (review 612, L4)."""
    found: set[tuple[str, ...]] = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and NAMED_CASE.fullmatch(node.name):
            found.add((node.name,))
            if isinstance(node, ast.ClassDef):
                found |= {
                    (node.name, each.name)
                    for each in node.body
                    if isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef)) and NAMED_CASE.fullmatch(each.name)
                }
    return frozenset(found)


def _tests_missing(text: str, defined: dict[str, str]) -> list[str]:
    cases = {name for source in defined.values() for path in _cases(source) for name in path}
    missing = []
    for match in CODE_SPAN.finditer(text):
        span = match.group(2).strip()
        if named := NAMED_TEST.fullmatch(span):
            file, parts = named.groups()
            source = defined.get(file)
            if source is None or (parts and tuple(parts.split("::")[1:]) not in _cases(source)):
                missing.append(span)
        elif NAMED_CASE.fullmatch(span) and span not in cases:
            missing.append(span)
    return missing


def test_every_test_claude_md_names_exists():
    """A rule whose test was deleted or renamed is held by nothing: each test file CLAUDE.md or a rules file names in a
    code span is one of tests/unit/, and each class or test it names (file::test, file::Class::test, or alone) is
    defined there, or in one of them: a test or test class at the top, by def, async def or class (the control's
    tests are async), or a test class's test; never a helper, a nested function or a fixture (review 612's L4)."""
    defined = {path.name: path.read_text() for path in (REPO / "tests" / "unit").glob("*.py")}
    missing = {name: _tests_missing(text, defined) for name, text in _rule_texts().items()}
    assert {name: spans for name, spans in missing.items() if spans} == {}
    made_up = {
        "test_a.py": "class TestA:\n    def test_b(self):\n        pass\n\n    def _c(self):\n        pass\n\n\n"
        "async def test_d():\n    async def test_e():\n        pass\n\n\ndef _helper():\n    pass\n"
    }
    gone = [
        "test_a.py::TestA::test_c",
        "test_a.py::test_c[y]",
        "test_z.py",
        "test_a.py::_helper",
        "test_a.py::TestA::_c",
        "test_a.py::test_e",
        "test_a.py::test_d::test_e",
        "test_e",
    ]
    spans = "`test_a.py::TestA::test_b[x]` `TestA` `test_b` `test_a.py::test_d` `test_d` " + " ".join(
        f"`{span}`" for span in gone
    )
    assert _tests_missing(spans, made_up) == gone


# A test file's name as a page gives it, in prose, a code span or a link, with its folders or without.
TEST_FILE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*test_\w+\.py)(?!\w)")


def _test_files_missing(text: str, kept: set[str]) -> list[str]:
    """Each test file text names that is not in kept, the repository's files by their paths from its top: one named
    with its folders (a link's leading ../ taken off) at that path, one named alone by a file's name."""
    names = {path.rsplit("/", 1)[-1] for path in kept}
    found = []
    for named in TEST_FILE.findall(text):
        path = re.sub(r"^(\.\.?/)+", "", named)
        if path not in (kept if "/" in path else names):
            found.append(named)
    return found


def test_every_test_file_a_page_names_exists():
    """A page that names a test file deleted or renamed points its reader at nothing: every test_*.py the wiki, a root
    page or a rules file names, in prose, a code span or a link, is a file in the repository, at the path its folders
    give where it names them (review 431's M4: testing.md named 21 gone files, which the checks of a code span's path
    and of CLAUDE.md's tests did not read; review 432's L1)."""
    kept = {path.relative_to(REPO).as_posix() for path in _files()}
    pages = [*_pages(), *(REPO / name for name in [*ROOT_PAGES, *RULE_FILES])]
    missing = {
        str(page.relative_to(REPO)): found for page in pages if (found := _test_files_missing(page.read_text(), kept))
    }
    assert missing == {}
    said = (
        "`test_a.py`, tests/unit/test_b.py::test_c, [x](test_d.py), test_aw_*.py, my_test_e.py,"
        " [y](../../tests/unit/test_a.py), tests/molecule/test_a.py and unit/test_a.py"
    )
    assert _test_files_missing(said, {"tests/unit/test_a.py"}) == [
        "tests/unit/test_b.py",
        "test_d.py",
        "tests/molecule/test_a.py",
        "unit/test_a.py",
    ]


# The folders docs/architecture/file-map.md names file by file, the checkout's own top among them. Each role's page
# lists its task files, generated, and §11.1 the unit tests, so the map gives roles/ and tests/unit/ as a whole. §16's
# pages are the new engine's sections, one a page, named with it. The helper's folder holds the files that were
# playbooks/library/'s and module_utils/'s until K28a, named file by file as they were.
FILE_MAP_FOLDERS = {
    ".",
    ".claude",
    ".claude/rules",
    ".config/molecule",
    ".github",
    "docs/architecture/engine",
    "lib/claude_vm",
    "lib/claude_vm/editors",
    "lib/claude_vm/guest/helper",
    "lib/claude_vm/hosts",
    "lib/claude_vm/mcp",
    "lib/claude_vm/run",
    "lib/claude_vm/status",
    "lib/claude_vm/tui",
    "lib/claude_vm/vpn",
    "playbooks",
    "playbooks/files",
    "playbooks/tasks",
    "tests",
    "tests/molecule",
    "tools",
    "tools/templates",
}


def _file_map_entries(text: str) -> dict[str, str]:
    """The text of the file map's entries, by the folder each describes: an entry is a line of a fence that starts in
    its first 20 columns, with the lines indented past them that follow it; one indented by two is the child of the
    folder on the last line at the margin, and an entry of a folder (a path ending in /) describes that folder."""
    folders: dict[str, str] = {}
    group, folder = "", "."
    for fence in re.findall(r"(?ms)^```\n(.*?)^```", text):
        for line in fence.splitlines():
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip())
            if indent < 20:
                key = line.split()[0].rstrip(",")
                if indent == 0:
                    group = key if key.endswith("/") else ""
                path = key if indent == 0 else group + key
                folder = path.rstrip("/") if path.endswith("/") else (path.rpartition("/")[0] or ".")
            folders[folder] = folders.get(folder, "") + line + "\n"
    return folders


def test_the_file_map_names_every_file_of_the_folders_it_lists():
    """The file map is a tree in a fence, written by hand, which no other check reads: a file added beside the ones it
    names went unsaid there (a task file of playbooks/tasks/, until a review found it). Every file directly in a folder
    it lists file by file is named in that folder's entries - by its name, or a Python module by its module's name, as
    the map names the helper's modules - and never only somewhere else on the page (review 411: model.py
    dropped from vpn/'s entry passed, named under editors/)."""
    entries = _file_map_entries((DOCS / "architecture" / "file-map.md").read_text())
    unnamed = []
    for path in _files():
        rel = path.relative_to(REPO)
        if str(rel.parent) not in FILE_MAP_FOLDERS or rel.name == "__init__.py":
            continue
        names = [rel.name] + ([rel.stem] if rel.suffix == ".py" else [])
        text = entries.get(str(rel.parent), "")
        if not any(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) for name in names):
            unnamed.append(str(rel))
    assert unnamed == [], "name each in its folder's entries in docs/architecture/file-map.md"


def _sections() -> dict[str, Path]:
    """Every numbered architecture section, by number, and the page that holds it: §16's on their pages of
    docs/architecture/engine/. tools/comments' map, the one place that says it, which its § pointers read too."""
    loader = SourceFileLoader("comments_tool", str(REPO / "tools" / "comments"))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module.sections(REPO)


def _holds(cited: Path, section: str, sections: dict[str, Path]) -> bool:
    """Whether a page cited holds a section as its own."""
    return sections.get(section) == cited


def test_each_section_of_16_is_the_one_heading_of_its_page_and_custom_code_lists_the_pages():
    """§16 is a page a section (docs/development/docs.md). A rebase that kept a section's old copy on another page or
    left a page out of §7's table would show a section twice or off its page: every numbered heading is on one page,
    each 16.x the one heading of engine/<x>-*.md, and custom-code.md's table links the pages, in order."""
    architecture = DOCS / "architecture"
    where: dict[str, list[str]] = {}
    for page in sorted([*architecture.glob("*.md"), *architecture.glob("*/*.md")]):
        for heading in _headings(page):
            m = re.match(r"(\d+(?:\.\d+)*)\.?\s", heading)
            if m:
                where.setdefault(m.group(1), []).append(str(page.relative_to(DOCS)))
    assert {n: pages for n, pages in where.items() if len(pages) > 1} == {}, "a section on two pages"
    pages = sorted((architecture / "engine").glob("*.md"), key=lambda page: int(page.name.split("-")[0]))
    for page in pages:
        first = page.read_text().split("\n", 1)[0]
        assert re.fullmatch(rf"# 16\.{page.name.split('-')[0]} .+", first) and len(_headings(page)) == 1, page.name
    assert sorted(n for n in where if n.startswith("16.")) == sorted(
        f"16.{page.name.split('-')[0]}" for page in pages
    ), "a section with no page"
    table = (architecture / "custom-code.md").read_text()
    rows = re.findall(r"(?m)^\| .* \| \[(16\.\d+)\]\((engine/[\w-]+\.md)\) \|$", table)
    assert rows == [(f"16.{page.name.split('-')[0]}", f"engine/{page.name}") for page in pages], "§7's table"


def test_every_architecture_section_cited_exists():
    """Code cites the design by page and section: docs/architecture/roles.md §5.5."""
    sections = _sections()
    missing = []
    for path, text in _texts("."):
        for page, section in CITATION.findall(text):
            if not _holds(DOCS / "architecture" / page, section, sections):
                missing.append(f"{path.relative_to(REPO)}: {page} §{section}")
    assert missing == []


# A section cited by its number alone, "§16.6", which CITATION does not read: the code cites most of §16 so, where the
# page's path would pass the line's limit. test_aw_comments.py's fixtures cite sections no page has, on purpose.
SECTION_BY_NUMBER = re.compile(r"§\s?(\d+\.\d+(?:\.\d+)*)")
CITES_NO_SECTION_ON_PURPOSE = {"tests/unit/test_aw_comments.py"}


def test_every_section_cited_by_its_number_exists():
    """Every §N.M of a file of the checkout - code, tests and pages - is a numbered heading of docs/architecture/
    (review 411: a docstring's citation of a section no page has passed every test), so a section renumbered or
    removed leaves no citation of it behind."""
    sections = _sections()
    missing = []
    for path, text in _texts("."):
        if str(path.relative_to(REPO)) in CITES_NO_SECTION_ON_PURPOSE:
            continue
        missing += [f"{path.relative_to(REPO)}: §{n}" for n in SECTION_BY_NUMBER.findall(text) if n not in sections]
    assert missing == []


def _imports_of_the_package(source: str) -> set[str]:
    """Each file of lib/claude_vm/ a from-import of source names: the module itself, or each name of its package."""
    found = set()
    for package, names in re.findall(r"^\s*from (claude_vm(?:\.\w+)+) import ([\w, ]+)$", source, flags=re.M):
        folder = "lib/" + package.replace(".", "/")
        if (REPO / f"{folder}.py").is_file():
            found.add(f"{folder}.py")
        else:
            found |= {f"{folder}/{name.split()[0]}.py" for name in names.split(",")}
    return found


def test_the_docs_hook_runs_for_every_file_the_generated_sections_are_read_from():
    # The commit hook rewrites the reference pages where a source changed; a source it does not match leaves a page
    # stale until CI's test of it, and a path of a file deleted is one it waits on for nothing.
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    (hook,) = [hook for repo in config["repos"] for hook in repo["hooks"] if hook["id"] == "docs"]
    files = re.compile(hook["files"])
    # tools/docs.py's own, and those of cli/reference.py, which makes the Commands page for it.
    sources = _imports_of_the_package((REPO / "tools" / "docs.py").read_text())
    assert "lib/claude_vm/cli/reference.py" in sources, sources
    sources |= _imports_of_the_package((REPO / "lib" / "claude_vm" / "cli" / "reference.py").read_text())
    assert {"lib/claude_vm/schema/words.py", "lib/claude_vm/cli/help.py"} <= sources and len(sources) >= 10, sources
    assert sorted(source for source in sources if not files.search(source)) == []
    tracked = [str(path.relative_to(REPO)) for path in repo_files()]
    alternatives = re.findall(r"^\s+(\S+)\|$", hook["files"], flags=re.M)
    assert len(alternatives) >= 5, alternatives
    assert [one for one in alternatives if not any(re.fullmatch(one, path) for path in tracked)] == []
    assert _imports_of_the_package("    from claude_vm.fleet import passthrough, registry as kept\n") == {
        "lib/claude_vm/fleet/passthrough.py",
        "lib/claude_vm/fleet/registry.py",
    }


def test_every_cross_page_section_reference_is_a_link():
    """In one file a § was a search away; across pages it is a link, or the reader has to find it."""
    sections = _sections()
    unlinked = []
    for page in _pages():
        for line in _prose(page.read_text()).splitlines():
            if line.startswith("#"):
                continue
            plain = CODE_SPAN.sub("", re.sub(r"\[[^\]]*\]\([^)]*\)", "", line))  # links and code out
            for section in re.findall(r"§\s?(\d+(?:\.\d+)*)", plain):
                if sections.get(section) not in (None, page):
                    unlinked.append(f"{page.relative_to(DOCS)}: §{section}")
    assert unlinked == []


def test_the_quick_start_matches_the_wiki():
    """The README repeats what a first deploy needs so it needs no second page: the root SSH command
    from Proxmox access, and the set-up commands and the files table from Your first deploy."""

    def fragment(path: Path, marker: str) -> str:
        text = path.read_text()
        blocks = re.findall(r"```bash\n.*?```", text, flags=re.S)
        blocks += re.findall(r"^\| File \| Contents \|\n(?:\|.*\|\n)+", text, flags=re.M)
        found = [b for b in blocks if marker in b]
        assert len(found) == 1, f"{path.relative_to(REPO)}: expected one block holding {marker!r}"
        return found[0]

    readme = REPO / "README.md"
    started = DOCS / "getting-started"
    assert fragment(readme, "ssh-copy-id") == fragment(started / "proxmox-access.md", "ssh-copy-id")
    for marker in ("git clone", "aw deploy alpha\n```", "| File | Contents |"):
        assert fragment(readme, marker) == fragment(started / "first-deploy.md", marker), marker


SIGNERS_LINE = re.compile(r'[\w.@+-]+ namespaces="[^"]*" ssh-[a-z0-9-]+ [A-Za-z0-9+/]+=*')
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
RELEASE_NAME = re.compile(r"\bv\d+\.\d+\.\d+(?:-[0-9A-Za-z.]*[0-9A-Za-z])?")
INSTALL_PAGE = DOCS / "getting-started" / "install.md"


def test_the_first_install_checks_the_tag_with_release_signers_line_as_aw_install_does():
    """Installing aw gives the line a first install checks its tag with, so that a person takes it from the page and
    never from the tag it checks: the page's one signers line is release_signers' one line, each fingerprint it shows
    that key's, and its git verify-tag sets what release.git sets, reading the file the page writes. A new key changes
    release_signers and the page in one commit."""
    from claude_vm.cli import release

    page = INSTALL_PAGE.read_text()
    signers = [each for each in (REPO / "release_signers").read_text().splitlines() if each and each[0] != "#"]
    assert len(signers) == 1 and SIGNERS_LINE.findall(page) == signers
    principal, key = signers[0].split()[0], signers[0].split()[-1]
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")
    assert set(FINGERPRINT.findall(page)) == {fingerprint}
    assert f'Good "git" signature for {principal} with ED25519 key {fingerprint[:15]}…{fingerprint[-5:]}' in page
    [written] = re.findall(r"^printf .* > (\S+)$", page, flags=re.M)
    [check] = [line for line in page.splitlines() if line.startswith("git ") and " verify-tag " in line]
    words = shlex.split(check)
    given = dict(words[i + 1].split("=", 1) for i, word in enumerate(words) if word == "-c")
    pinned = release.git(written)
    wanted = dict(pinned[i + 1].split("=", 1) for i, word in enumerate(pinned) if word == "-c")
    assert given["gpg.ssh.allowedSignersFile"].replace("$HOME/", "~/", 1) == written
    assert {**given, "gpg.ssh.allowedSignersFile": written} == wanted
    assert words[words.index("verify-tag") + 1] == "refs/tags/$tag"
    [tag] = re.findall(r"^tag=(\S+)$", page, flags=re.M)
    assert set(RELEASE_NAME.findall(page)) - {"v2.7.0"} == {tag}


FENCE_BASH = re.compile(r"^```bash\n(.*?)^```", re.M | re.S)


def _steps(page: str) -> dict[str, str]:
    """The bash blocks of Installing aw's steps 1 to 4, by the step's number."""
    return {
        section[0]: "\n".join(FENCE_BASH.findall(section))
        for section in re.split(r"^## ", page, flags=re.M)
        if section[:2] in {"1.", "2.", "3.", "4."}
    }


@pytest.mark.parametrize(
    "planted",
    [
        "nothing",
        "a branch named as the tag",
        "the tag signed as another release",
        # the && after verify-tag: the one case whose tag git's own check refuses (review 437)
        "a key the line does not name",
    ],
)
def test_the_first_install_s_steps_refuse_a_clone_its_signed_tag_does_not_hold(tmp_path, planted):
    """Steps 1 to 4 of Installing aw, run by bash as they stand but for the repository and the key, the test's own: a
    signed release passes, and leaves the shell in the clone; a PATH with a relative entry, a branch named as the tag,
    a tag the key signed as another release and a stranger's key are each refused, the shell left where it was."""
    page = INSTALL_PAGE.read_text()
    [tag] = re.findall(r"^tag=(\S+)$", page, flags=re.M)
    [shown] = SIGNERS_LINE.findall(page)
    home, work, origin, key, stranger = (tmp_path / name for name in ("home", "work", "origin.git", "key", "other"))
    home.mkdir()
    for each in (key, stranger):
        made = ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", each.name, "-f", str(each)]
        subprocess.run(made, check=True, timeout=60)
    public = Path(f"{key}.pub").read_text().split()
    line = " ".join([*shown.split()[:2], *public[:2]])
    env = {**os.environ, **GIT_ENV}
    signer = stranger if planted == "a key the line does not name" else key
    signing = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={signer}"]

    def git(*words: str) -> None:
        subprocess.run(["git", "-C", str(work), *words], env=env, check=True, capture_output=True, timeout=60)

    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], env=env, check=True, timeout=60)
    git("commit", "-q", "--allow-empty", "-m", "the release")
    if planted == "the tag signed as another release":
        git(*signing, "tag", "-s", "-m", "another", "v0.0.1")
        git("update-ref", f"refs/tags/{tag}", "refs/tags/v0.0.1")
    else:
        git(*signing, "tag", "-s", "-m", "the release", tag)
    if planted == "a branch named as the tag":
        git("commit", "-q", "--allow-empty", "-m", "not the release")
        git("branch", tag)
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(origin)], env=env, check=True, timeout=60)
    steps = _steps(page)
    assert steps["2"].count(shown) == 1 and steps["3"].count("https://github.com/kawadeomkar/agent-warehouse.git") == 1
    script = "\n".join(
        [
            steps["1"],
            steps["2"].replace(shown, line),
            steps["3"].replace("https://github.com/kawadeomkar/agent-warehouse.git", str(origin)),
            *([f'(PATH=":$PATH"\n{steps["4"]}\n)\necho "with a relative entry: $?"'] if planted == "nothing" else []),
            steps["4"],
            'echo "step 4: $?"',
            'echo "in: $PWD"',
        ]
    )
    done = subprocess.run(
        ["bash", "-c", script],
        cwd=home,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C", "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    said = done.stdout.splitlines()
    good = f'Good "git" signature for {shown.split()[0]} with ED25519 key'
    if planted == "nothing":
        assert said[0].startswith("refused: your PATH has an empty or relative entry") and said[1:2] == [
            "with a relative entry: 1"
        ], said
        assert said[2:] == [
            f"checked: {home}/aw-{tag} holds the release {tag}, signed by its key",
            "step 4: 0",
            f"in: {home}/aw-{tag}",
        ], said
        assert good in done.stderr, done.stderr
        return
    refused = {
        "a branch named as the tag": ["holds another commit than the tag"],
        "the tag signed as another release": ["was signed as another release"],
        "a key the line does not name": [],
    }[planted]
    assert said[-2:] == ["step 4: 1", f"in: {home}"] and not any("checked:" in each for each in said), said
    assert all(each in said[0] for each in refused) and (said[0].startswith("refused: ") == bool(refused)), said
    assert ("No principal matched." in done.stderr) == (not refused) and (good in done.stderr) == bool(refused)


def test_the_security_models_permission_rules_are_the_ones_aw_mcp_prints():
    """The security model names the permission rules aw mcp prints (engine/mcp.py's _rules): the tools allowed, the
    tools asked and the Bash commands asked, each as _rules() gives it, so a rule changed on either side fails here."""
    import json

    from claude_vm.engine import mcp

    printed = mcp._rules()
    rules = json.loads("{" + printed[printed.index('"permissions"') :] + "}")["permissions"]
    tool = "mcp__agent-warehouse__"
    allowed = [name.removeprefix(tool) for name in rules["allow"]]
    asked = [name.removeprefix(tool) for name in rules["ask"]]

    page = (DOCS / "architecture" / "security-model.md").read_text()
    section = page.split("\n## Agents through MCP\n", 1)[1].split("\n## ", 1)[0]
    bullet = " ".join(section.split("- **What an agent may start", 1)[1].split("\n- **", 1)[0].split())
    allow_said = bullet.split("the eight tools the rules allow (", 1)[1].split(")", 1)[0]
    ask_said = bullet.split("`ask` before ", 1)[1].split(" (`lib/claude_vm/engine/mcp.py`)", 1)[0]
    assert re.findall(r"`([^`]+)`", allow_said) == allowed
    assert re.findall(r"`([^`]+)`", ask_said) == asked
    assert len(allowed) == 8
