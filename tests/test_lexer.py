"""Unit tests for the comment- and string-aware Lua tokenizer."""

from luaguard_ai.lexer import tokenize_lua


def test_lexer_skips_line_and_long_bracket_comments() -> None:
    src = "-- goto foo // bar\n--[=[\nfunction fake() end\nlocal x = 1 // 2\n]=]\nlocal ok = 1\n"
    lex = tokenize_lua(src)
    values = [t.value for t in lex.tokens]
    assert "goto" not in values
    assert "//" not in values
    assert values == ["local", "ok", "=", "1"]
    assert lex.tokens[0].line == 6
    assert lex.tokens[0].col == 1


def test_lexer_preserves_escaped_and_long_strings() -> None:
    src = 'local a = "he said \\"goto\\""\nlocal b = [[\nline1\nline2\n]]\n'
    lex = tokenize_lua(src)
    strings = [t for t in lex.tokens if t.kind == "string"]
    assert len(strings) == 2
    assert "goto" in strings[0].value
    assert "line2" in strings[1].value


def test_lexer_extracts_inline_suppressions() -> None:
    src = "-- luaguard: disable=LG002, lg005\nfoo = 1\n"
    lex = tokenize_lua(src)
    assert lex.suppressions[1] == {"LG002", "LG005"}


def test_lexer_emits_multi_char_operators() -> None:
    src = "a // b << 2 >> 1 ::lbl:: ... .. == ~= <= >="
    syms = [t.value for t in tokenize_lua(src).tokens if t.kind == "symbol"]
    assert syms == ["//", "<<", ">>", "::", "::", "...", "..", "==", "~=", "<=", ">="]
