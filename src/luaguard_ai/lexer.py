"""Comment- and string-aware Lua lexer preserving 1-indexed source positions."""

from __future__ import annotations

import re
from dataclasses import dataclass

LUA_KEYWORDS = frozenset(
    {
        "and",
        "break",
        "do",
        "else",
        "elseif",
        "end",
        "false",
        "for",
        "function",
        "goto",
        "if",
        "in",
        "local",
        "nil",
        "not",
        "or",
        "repeat",
        "return",
        "then",
        "true",
        "until",
        "while",
    }
)

_DISABLE_RE = re.compile(r"luaguard:\s*disable=([A-Za-z0-9,\s]+)")


@dataclass(frozen=True, slots=True)
class Token:
    """Single lexical token emitted by the Lua tokenizer."""

    kind: str  # "keyword" | "ident" | "string" | "number" | "symbol"
    value: str
    line: int
    col: int


@dataclass(slots=True)
class LexResult:
    """Tokenized Lua source alongside extracted inline rule suppressions."""

    tokens: list[Token]
    suppressions: dict[int, set[str]]  # 1-indexed line -> disabled rule IDs


def _match_long_bracket(src: str, pos: int) -> int | None:
    """If `src[pos:]` starts with `[=*[`, return the number of `=` characters."""
    if pos >= len(src) or src[pos] != "[":
        return None
    i = pos + 1
    while i < len(src) and src[i] == "=":
        i += 1
    if i < len(src) and src[i] == "[":
        return i - (pos + 1)
    return None


def _record_suppression(comment: str, line: int, suppressions: dict[int, set[str]]) -> None:
    match = _DISABLE_RE.search(comment)
    if not match:
        return
    rules = {part.strip().upper() for part in match.group(1).split(",") if part.strip()}
    if rules:
        suppressions.setdefault(line, set()).update(rules)


def tokenize_lua(source: str) -> LexResult:
    """Tokenize Lua source while accurately skipping comments and preserving string literals."""
    tokens: list[Token] = []
    suppressions: dict[int, set[str]] = {}
    n = len(source)
    i = 0
    line = 1
    col = 1

    def advance(count: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(count):
            if i >= n:
                return
            ch = source[i]
            i += 1
            if ch == "\n":
                line += 1
                col = 1
            else:
                col += 1

    while i < n:
        ch = source[i]

        # Whitespace
        if ch in " \t\r\n\f\v":
            advance()
            continue

        # Comments: -- line comment or --[=[ block comment ]=]
        if ch == "-" and i + 1 < n and source[i + 1] == "-":
            comment_line = line
            start = i
            advance(2)
            level = _match_long_bracket(source, i)
            if level is not None:
                close_seq = "]" + ("=" * level) + "]"
                advance(level + 2)
                end_idx = source.find(close_seq, i)
                if end_idx == -1:
                    comment_text = source[start:]
                    while i < n:
                        advance()
                else:
                    comment_text = source[start : end_idx + len(close_seq)]
                    advance(end_idx + len(close_seq) - i)
                _record_suppression(comment_text, comment_line, suppressions)
            else:
                while i < n and source[i] != "\n":
                    advance()
                comment_text = source[start:i]
                _record_suppression(comment_text, comment_line, suppressions)
            continue

        # Long bracket string: [=[ ... ]=]
        long_level = _match_long_bracket(source, i)
        if long_level is not None:
            start_line, start_col = line, col
            close_seq = "]" + ("=" * long_level) + "]"
            advance(long_level + 2)
            content_start = i
            end_idx = source.find(close_seq, i)
            if end_idx == -1:
                value = source[content_start:]
                while i < n:
                    advance()
            else:
                value = source[content_start:end_idx]
                advance(end_idx + len(close_seq) - i)
            tokens.append(Token("string", value, start_line, start_col))
            continue

        # Quoted string literal
        if ch in ('"', "'"):
            quote = ch
            start_line, start_col = line, col
            advance()
            buf: list[str] = []
            while i < n:
                c = source[i]
                if c == "\\" and i + 1 < n:
                    buf.append(source[i + 1])
                    advance(2)
                    continue
                if c == quote:
                    advance()
                    break
                buf.append(c)
                advance()
            tokens.append(Token("string", "".join(buf), start_line, start_col))
            continue

        # Numbers
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            start_line, start_col = line, col
            start = i
            while i < n and (source[i].isalnum() or source[i] in "._"):
                advance()
            tokens.append(Token("number", source[start:i], start_line, start_col))
            continue

        # Identifiers / keywords
        if ch.isalpha() or ch == "_":
            start_line, start_col = line, col
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                advance()
            word = source[start:i]
            kind = "keyword" if word in LUA_KEYWORDS else "ident"
            tokens.append(Token(kind, word, start_line, start_col))
            continue

        # Multi-character symbols (ordered longest first)
        start_line, start_col = line, col
        matched_sym: str | None = None
        for sym in ("...", "//", "<<", ">>", "::", "==", "~=", "<=", ">=", ".."):
            if source.startswith(sym, i):
                matched_sym = sym
                break
        if matched_sym is not None:
            advance(len(matched_sym))
            tokens.append(Token("symbol", matched_sym, start_line, start_col))
            continue

        advance()
        tokens.append(Token("symbol", ch, start_line, start_col))

    return LexResult(tokens=tokens, suppressions=suppressions)
