"""Unit tests for VS Code's settings reader, lib/claude_vm/editors/vscode.py's vscode_setting, which its plan calls."""

from __future__ import annotations

import json

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm.editors import vscode as vscode_filters

jsonc_loads = vscode_filters.jsonc_loads
vscode_setting = vscode_filters.vscode_setting

KEY = "task.allowAutomaticTasks"


# A JSON value of a settings file: what json.dumps writes and json.loads gives back the same.
VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(alphabet=st.sampled_from('ab/*,"\\}] \u00e9'), max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(alphabet="ab/*,", max_size=4), inner, max_size=4)
    ),
    max_leaves=12,
)
# What may stand between two tokens: blanks, a line comment and a block comment, each holding a quote, a comma, a
# bracket and the other comment's markers.
FILLERS = st.sampled_from(["", " ", "\n", "\t", '// a "quote", a ] and /* \n', '/* "x": 1, } // */', "/**/", "// }\n"])


@st.composite
def jsonc_documents(draw) -> tuple[str, object]:
    """A JSON value, and the text of it as VS Code may write it: comments and blanks between its tokens, never inside a
    string, a trailing comma after the last member of an object or an array, and a byte order mark."""
    value = draw(VALUES)

    def gap() -> str:
        return draw(FILLERS)

    def written(node: object) -> str:
        if isinstance(node, list | dict):
            opening, closing = "[]" if isinstance(node, list) else "{}"
            members = [
                written(item)
                if isinstance(node, list)
                else f"{json.dumps(item, ensure_ascii=draw(st.booleans()))}{gap()}:{gap()}{written(node[item])}"
                for item in node
            ]
            trailing = "," if members and draw(st.booleans()) else ""
            return opening + gap() + f"{gap()},{gap()}".join(members) + gap() + trailing + gap() + closing
        return json.dumps(node, ensure_ascii=draw(st.booleans()))

    return draw(st.sampled_from(["", "\ufeff"])) + gap() + written(value) + gap(), value


@given(jsonc_documents())
@example(('{"a": 1, "b": [1, 2]}', {"a": 1, "b": [1, 2]}))
@example(('{\n  // a line comment\n  "a": 1, /* a block\n  comment */ "b": 2 // trailing\n}', {"a": 1, "b": 2}))
@example(('{"a": [1, 2,], "b": {"c": 3,},}', {"a": [1, 2], "b": {"c": 3}}))
@example(('{"a": 1, // last\n}', {"a": 1}))
@example(('{"a": 1, /* last */ }', {"a": 1}))
@example(
    (
        '{"url": "https://example.com/a//b", "glob": "/*.js", "odd": ",}"}',
        {"url": "https://example.com/a//b", "glob": "/*.js", "odd": ",}"},
    )
)
@example(('{\n  // set "x" to "y", or leave it\n  "a": 1 /* "b": 2 */\n}', {"a": 1}))
@example(('\ufeff{"a": 1}', {"a": 1}))
@example((r'{"a": "say \"hi // not a comment\""}', {"a": 'say "hi // not a comment"'}))
@example((r'{"a": "x\"", "url": "http://x//y"}', {"a": 'x"', "url": "http://x//y"}))
@example((r'{"a": "x\\", "url": "http://x//y"}', {"a": "x\\", "url": "http://x//y"}))
@example(
    (
        r'{"a": "x\"", "b": "y\\", "c": ["p", "q"], "url": "http://x//y",}',
        {"a": 'x"', "b": "y\\", "c": ["p", "q"], "url": "http://x//y"},
    )
)
def test_jsonc_reads_what_json_writes_with_comments_trailing_commas_and_a_byte_order_mark(document):
    text, value = document
    assert jsonc_loads(text) == value


class TestVscodeSetting:
    @pytest.mark.parametrize("value", ["on", "off"])
    def test_reads_the_flat_key(self, value):
        assert vscode_setting(f'{{"{KEY}": "{value}"}}', KEY) == value

    def test_absent_key_gives_the_default(self):
        assert vscode_setting('{"editor.fontSize": 14}', KEY) == ""
        assert vscode_setting('{"editor.fontSize": 14}', KEY, "unset") == "unset"

    def test_a_commented_out_key_does_not_count(self):
        text = f'{{\n  // "{KEY}": "on",\n  "editor.fontSize": 14,\n}}'
        assert vscode_setting(text, KEY, "") == ""

    def test_a_block_commented_key_does_not_count(self):
        assert vscode_setting(f'{{ /* "{KEY}": "off" */ }}', KEY, "") == ""

    def test_odd_spacing_and_a_trailing_comma(self):
        text = f'{{\n\t"{KEY}"\n  :\t"on"  ,\n}}'
        assert vscode_setting(text, KEY) == "on"

    def test_the_last_of_duplicate_keys_wins(self):
        assert vscode_setting(f'{{"{KEY}": "on", "{KEY}": "off"}}', KEY) == "off"

    def test_the_nested_spelling(self):
        assert vscode_setting('{"task": {"allowAutomaticTasks": "on"}}', KEY) == "on"
        assert vscode_setting('{"task": {"quickOpen.skip": true}}', KEY, "") == ""
        assert vscode_setting('{"task": "on"}', KEY, "") == ""

    def test_the_later_spelling_wins_as_vs_code_reads_it(self):
        # Keys apply in file order: a nested object replaces what the flat
        # key built, and a flat key reaches into a nested object.
        assert vscode_setting(f'{{"task": {{"allowAutomaticTasks": "on"}}, "{KEY}": "off"}}', KEY) == "off"
        assert vscode_setting(f'{{"{KEY}": "on", "task": {{"allowAutomaticTasks": "off"}}}}', KEY) == "off"
        assert vscode_setting(f'{{"task": {{"quickOpen.skip": true}}, "{KEY}": "on"}}', KEY) == "on"

    def test_a_key_through_a_value_that_is_not_an_object_is_dropped(self):
        # VS Code logs a conflict and drops the key.
        assert vscode_setting(f'{{"task": null, "{KEY}": "off"}}', KEY, "") == ""
        assert vscode_setting(f'{{"task": "x", "{KEY}": "off"}}', KEY, "") == ""

    @pytest.mark.parametrize("text", ["", None, "   "])
    def test_empty_text_gives_the_default(self, text):
        assert vscode_setting(text, KEY) == ""
        assert vscode_setting(text, KEY, "unset") == "unset"

    @pytest.mark.parametrize("text", ["not json", '{"a": ', "[1, 2]", '"on"', '{"a": 1\n "b": 2}'])
    def test_text_that_does_not_parse_or_is_not_an_object_is_told_apart(self, text):
        assert vscode_setting(text, KEY) == "unparsable"
        assert vscode_setting(text, KEY, "", unparsable="broken") == "broken"

    def test_a_real_looking_settings_file(self):
        text = """// Place your settings in this file to overwrite the default settings
{
    "workbench.colorTheme": "Default Dark Modern",
    "files.exclude": {
        "**/.git": true, // keep "these" out
    },
    /* Ask once, then remember: */
    "task.allowAutomaticTasks": "on",
    "remote.SSH.defaultExtensions": ["anthropic.claude-code",],
}
"""
        assert vscode_setting(text, KEY) == "on"
        assert vscode_setting(text, "remote.SSH.defaultExtensions") == ["anthropic.claude-code"]
