"""plain_text: what a VM printed, safe to quote in a message on this machine. visible_text: that, with no
Unicode format character to reorder a line. one_line, uncut: how a message quotes it. full_stop and
and_list: the words messages are built with. banner: the block that sets a moment the run waits for the person
apart."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm import text as _module

REPO = Path(__file__).resolve().parents[2]
plain_text = _module.plain_text
visible_text = _module.visible_text
one_line = _module.one_line
full_stop = _module.full_stop
and_list = _module.and_list
banner = _module.banner
systemd_arg = _module.systemd_arg


# What a VM or a tool may print: plain text and tabs, with the C0 and C1 controls, the escapes' introducers and their
# ends, and Unicode's format and separator characters among it.
PRINTED = st.text(
    alphabet=st.one_of(
        st.sampled_from("ab \t\n\x1b\x07\x9b\x9c\x9d\x90[]\\;0P^_~\u202e\u200b\u2028\ufeff\u00ad"),
        st.characters(max_codepoint=0x2070),
    ),
    max_size=60,
)
# Text that holds nothing a terminal acts on and no escape's start: what is left beside a sequence.
BESIDE = st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x7E), max_size=10)
PAYLOAD = BESIDE
# A sequence with its payload: a string (OSC, DCS, PM, APC, SOS, in their 7-bit and 8-bit forms) and the three ends it
# may have, or a control sequence (CSI) with its parameters, intermediates and final byte.
SEQUENCE = st.one_of(
    st.tuples(
        st.sampled_from(["\x1b]", "\x1bP", "\x1bX", "\x1b^", "\x1b_", "\x9d", "\x90", "\x98", "\x9e", "\x9f"]),
        PAYLOAD,
        st.sampled_from(["\x07", "\x1b\\", "\x9c"]),
    ).map("".join),
    st.tuples(
        st.sampled_from(["\x1b[", "\x9b"]),
        st.text(alphabet=st.characters(min_codepoint=0x30, max_codepoint=0x3F), max_size=6),
        st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x2F), max_size=2),
        st.characters(min_codepoint=0x40, max_codepoint=0x7E),
    ).map("".join),
)


@given(PRINTED, st.integers(min_value=1, max_value=40))
@example("\x1b]52;c;b3duZWQ=\x07\x1b]0;retitled\x07\x1b[31mError\x1b[0m", 120)
@example("\x9b31mred\x9b0m", 120)
@example("\x1b]0;no end\nLogin failed", 120)
def test_what_is_cleaned_holds_nothing_a_terminal_acts_on_and_is_clean_again_as_it_is(raw, limit):
    """plain_text leaves no C0 or C1 control but tab and newline; visible_text and one_line no format, line or
    paragraph separator either, and one_line no newline or tab and no more than its bound; each is its own fixed
    point."""
    plain, visible, line = plain_text(raw), visible_text(raw), one_line(raw, limit)
    assert not [ch for ch in plain if ch not in "\t\n" and (ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F)], repr(plain)
    assert not [ch for ch in visible if unicodedata.category(ch) in ("Cf", "Zl", "Zp")], repr(visible)
    assert "\n" not in line and "\t" not in line and len(line) <= limit, repr(line)
    assert (plain_text(plain), visible_text(visible), one_line(line, limit)) == (plain, visible, line)


@given(BESIDE, SEQUENCE, BESIDE)
@example("", "\x1b]52;c;b3duZWQ=\x07", "Error")
@example("", "\x9b31m", "red")
def test_a_sequence_goes_whole_its_payload_with_it(before, sequence, after):
    """A clipboard write, a title, a colour: the sequence is gone with its payload, and the text beside it stays."""
    assert plain_text(before + sequence + after) == before + after


@given(BESIDE, st.sampled_from(["\x1b]", "\x9d", "\x1bP"]), PAYLOAD, BESIDE)
@example("", "\x1b]", "0;no end", "Login failed")
def test_a_string_sequence_left_open_ends_at_its_line_never_taking_the_text_after_it(before, start, payload, after):
    assert plain_text(f"{before}{start}{payload}\n{after}") == f"{before}\n{after}"


@pytest.mark.parametrize(
    ("raw", "plain"),
    [
        ("Login failed: invalid code", "Login failed: invalid code"),
        ("Opening browser to sign in…\nLogin successful.\n", "Opening browser to sign in…\nLogin successful.\n"),
        ("a\tb", "a\tb"),
        # A clipboard write, a title and a colour: gone whole, payload included.
        ("\x1b]52;c;b3duZWQ=\x07\x1b]0;retitled\x07\x1b[31mError\x1b[0m", "Error"),
        ("\x1b]0;title\x1b\\text", "text"),
        ("\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\", "link"),
        ("\x1bPq#0;2;0;0;0\x1b\\after", "after"),
        ("\x1b[2J\x1b[1;1Htop", "top"),
        ("\x1b7saved\x1b8\x1bc", "saved"),
        # The 8-bit forms.
        ("\x9b31mred\x9b0m", "red"),
        ("\x9d0;title\x9cbody", "body"),
        # An unterminated string sequence ends at its line, not the text.
        ("\x1b]0;no end\nLogin failed", "\nLogin failed"),
        # Any other control character.
        ("bell\x07 nul\x00 del\x7f back\x08", "bell nul del back"),
        (None, ""),
        (42, "42"),
    ],
)
def test_each_text_the_properties_are_drawn_from_is_cleaned_as_it_was(raw, plain):
    assert plain_text(raw) == plain


def test_nothing_a_terminal_acts_on_is_left():
    every = "".join(chr(c) for c in range(0x00, 0xA0)) + "x"
    left = plain_text(every)
    assert all(ch in "\t\n" or 0x20 <= ord(ch) < 0x7F for ch in left), repr(left)


def test_visible_text_keeps_lines_and_indents_and_leaves_no_format_character():
    # A bidi override that would read "login.exe" backwards, zero-width characters, a line separator.
    raw = "  account \u202eexe.nigol\u202c ok\n\tnext\u200b line\u2028end\x1b[31m"
    assert visible_text(raw) == "  account  exe.nigol  ok\n\tnext  line end"
    every = "".join(chr(c) for c in range(0x2000, 0x2070)) + "\ufeff\u061c\u00ad"
    assert all(_module.unicodedata.category(ch) not in ("Cf", "Zl", "Zp") for ch in visible_text(every))
    # one_line is the same text on one line.
    assert one_line(raw) == "account exe.nigol ok next line end"


def test_one_line_without_a_limit_cleans_as_it_does_with_one_and_never_cuts():
    # How a playbook or a role quotes what a VM or a tool printed in a message of its own.
    said = "fatal: \x1b[31mrepository\x1b[0m\n\tnot   found " + "x" * 500
    assert one_line(said, None) == "fatal: repository not found " + "x" * 500
    assert one_line(said) == one_line(said, None)[:119] + "…"
    assert one_line(None, None) == ""


@pytest.mark.parametrize(
    ("reason", "sentence"),
    [
        # A module's message often has no stop of its own; one that has gets no second.
        ("One or more items failed", "One or more items failed."),
        ("Connection refused.", "Connection refused."),
        ("Is it running?", "Is it running?"),
        ("Login failed!", "Login failed!"),
        ("exit code 1", "exit code 1."),
        ("", "."),
        (None, "."),
    ],
)
def test_full_stop_ends_the_sentence_once(reason, sentence):
    assert full_stop(reason) == sentence


@pytest.mark.parametrize(
    ("items", "said"),
    [
        ([], ""),
        (None, ""),
        (["alpha"], "alpha"),
        (["alpha", "beta"], "alpha and beta"),
        (["Claude", "GitHub", "Tailscale"], "Claude, GitHub and Tailscale"),
        (("a", "b", "c", "d"), "a, b, c and d"),
        ([1, 2], "1 and 2"),
    ],
)
def test_and_list_says_a_list_as_words_do(items, said):
    assert and_list(items) == said


def test_a_banner_is_a_titled_block_that_ends_in_a_newline():
    block = banner(
        "Paste the code the sign-in page shows.", "USER INPUT REQUIRED", host="alpha", topic="Claude Code sign-in"
    )
    assert block == (
        "#" * 80 + "\n"
        "##  USER INPUT REQUIRED  -  alpha  -  Claude Code sign-in\n" + "#" * 80 + "\n"
        "Paste the code the sign-in page shows.\n"
    )


def test_a_banner_without_a_host_or_topic_names_the_title_alone():
    assert banner("x", "NEXT STEPS", width=30).splitlines()[1] == "##  NEXT STEPS"


@pytest.mark.parametrize("missing", [None, "", "  ", "\x1b[0m", "\x07 \x1b]0;t\x07"])
def test_a_host_or_topic_that_is_missing_or_cleans_to_nothing_is_left_out(missing):
    # No "  -  " with nothing after it.
    assert banner("x", "T", host=missing, topic="sign-in", width=30).splitlines()[1] == "##  T  -  sign-in"
    assert banner("x", "T", host="alpha", topic=missing, width=30).splitlines()[1] == "##  T  -  alpha"


def test_a_banner_never_wraps_its_body():
    # A URL or a command stays whole to copy; the terminal soft-wraps it.
    url = "https://claude.com/cai/oauth/authorize?" + "a" * 200
    block = banner(f"sign in at {url}", "ACTION REQUIRED IN YOUR BROWSER", width=40)
    assert f"sign in at {url}" in block.splitlines()


def test_a_list_is_a_line_per_item_and_nothing_is_an_empty_body():
    assert banner(["one", "two"], "NEXT STEPS", width=20).splitlines()[3:] == ["one", "two"]
    assert banner("", "X", width=20) == "#" * 20 + "\n##  X\n" + "#" * 20 + "\n"
    assert banner(None, "X", width=20) == banner("", "X", width=20)


@pytest.mark.parametrize(("width", "rule"), [(40, 40), (120, 120), (5, 20)])
def test_a_banner_is_as_wide_as_asked_but_never_narrower_than_twenty(width, rule):
    assert banner("x", "T", width=width).splitlines()[0] == "#" * rule


@pytest.mark.parametrize(("columns", "rule"), [("200", 80), ("60", 60)])
def test_a_banner_is_eighty_columns_or_the_terminal_when_it_is_narrower(monkeypatch, columns, rule):
    monkeypatch.setenv("COLUMNS", columns)
    assert banner("x", "T").splitlines()[0] == "#" * rule


def test_a_banner_lets_no_control_character_through():
    block = banner("\x1b]52;c;b3duZWQ=\x07body\x1b[31m", "TITLE\x07", host="al\x1b[2Jpha", width=20)
    assert block == "#" * 20 + "\n##  TITLE  -  alpha\n" + "#" * 20 + "\nbody\n"


def test_a_banners_frame_is_ascii():
    lines = banner("…é", "USER INPUT REQUIRED", host="alpha", topic="GitHub sign-in").splitlines()
    assert all(line.isascii() for line in lines[:3])


@pytest.mark.parametrize(
    ("value", "argument"),
    [
        # Every unit a VM has today is made of plain words, and renders as it did.
        ("alpha", "alpha"),
        ("acceptEdits", "acceptEdits"),
        ("same-dir", "same-dir"),
        ("dev@alpha.example:2", "dev@alpha.example:2"),
        ("my box", '"my box"'),
        ("it's", '"it\'s"'),
        ('say "hi"', '"say \\"hi\\""'),
        ("100%", '"100%%"'),
        ("%n", '"%%n"'),
        ("$HOME", '"$$HOME"'),
        ("${HOME}", '"$${HOME}"'),
        ("a\\b", '"a\\\\b"'),
        ("", '""'),
    ],
)
def test_a_value_reaches_systemd_as_one_argument_unexpanded(value, argument):
    assert systemd_arg(value) == argument


@pytest.mark.parametrize("value", ["alpha\n", "a\nExecStartPre=/bin/sh", "a\tb", "a\x00", "a\x7f"])
def test_a_control_character_never_reaches_a_unit(value):
    with pytest.raises(ValueError, match="holds a control character"):
        systemd_arg(value)
