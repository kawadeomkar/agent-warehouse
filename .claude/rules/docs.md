---
paths:
  - "docs/**"
  - "/zensical.toml"
  - "/{README,CONTRIBUTING,SECURITY}.md"
  - "tools/docs.py"
  - "tests/unit/test_docs*.py"
---

The wiki's pages, and the top-level pages beside them. `CLAUDE.md`'s paragraph on the wiki holds here too: a
change to behaviour changes its page in the same commit.

- Name repository files in backticks in the wiki, never by a relative link out of `docs/`, which breaks on the site.
- The site's Markdown drops the rest of a page at a `</` in a code span, so write `</dev/tty` as `< /dev/tty`.
- Leave a blank line before a list and four spaces before a nested one.
- Only `docs/README.md` and `docs/`'s folders are the wiki: anything else at the top of `docs/` is a local
  working document, ignored and refused by the tracked-file guard.
