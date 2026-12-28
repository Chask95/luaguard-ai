"""Static analysis rules (LG001-LG010) for Kahlua2 / Project Zomboid Build 42 Lua mods."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from luaguard_ai.lexer import LexResult, Token, tokenize_lua
from luaguard_ai.models import Finding, Severity

RULE_DESCRIPTIONS: dict[str, tuple[str, Severity]] = {
    "LG001": ("Unbalanced Lua block keywords or delimiter pairs", Severity.ERROR),
    "LG002": ("Implicit global variable assignment inside function scope", Severity.WARNING),
    "LG003": ("Lua 5.2+/5.4 syntax unsupported in Kahlua2 / Lua 5.1", Severity.ERROR),
    "LG004": ("Heavy or I/O call inside high-frequency tick/update callback", Severity.WARNING),
    "LG005": ("Unprotected require() or hardcoded absolute OS path", Severity.WARNING),
    "LG006": ("Build 41->42 API hazard or unguarded player lookup", Severity.WARNING),
    "LG007": ("Invalid mod.info metadata or missing poster/icon asset", Severity.ERROR),
    "LG008": ("Translation key passed to getText() missing from Translate/EN", Severity.WARNING),
    "LG009": ("Client/server Lua execution boundary mismatch", Severity.WARNING),
    "LG010": ("Duplicate Events.*.Add() registration or print() inside loop", Severity.INFO),
}

_VANILLA_REQUIRE_PREFIXES = (
    "ISUI/",
    "TimedActions/",
    "OptionScreens/",
    "ContextMenu/",
    "Vehicles/",
    "Farming/",
    "Fishing/",
    "RadioCom/",
)

_ABS_OS_PATH_RE = re.compile(r"(?:^[A-Za-z]:\\|^/(?:Users|home|opt)/)")
_HEAVY_CALL_TAILS = frozenset({"getGridSquare", "require", "getOrCreate"})


@dataclass(slots=True)
class _ScopeFrame:
    kind: str  # "function" | "if" | "for" | "while" | "repeat" | "do"
    line: int
    col: int
    locals: set[str]
    callback_event: str | None = None
    in_loop: bool = False
    needs_do: bool = False


def _line_text(lines: list[str], line_no: int) -> str:
    if 1 <= line_no <= len(lines):
        return lines[line_no - 1].rstrip()
    return ""


def _make_finding(
    rule_id: str,
    file_path: str,
    line: int,
    col: int,
    message: str,
    lines: list[str],
    suggestion: str = "",
) -> Finding:
    _, severity = RULE_DESCRIPTIONS[rule_id]
    return Finding(
        rule_id=rule_id,
        severity=severity,
        file_path=file_path,
        line=max(1, line),
        column=max(1, col),
        message=message,
        snippet=_line_text(lines, line),
        suggestion=suggestion,
    )


def _extract_func_params(tokens: list[Token], start_idx: int) -> set[str]:
    """Read parameter identifiers from `(` at `start_idx` up to matching `)`."""
    params: set[str] = set()
    i = start_idx
    if i >= len(tokens) or tokens[i].value != "(":
        return params
    i += 1
    while i < len(tokens) and tokens[i].value != ")":
        if tokens[i].kind == "ident":
            params.add(tokens[i].value)
        i += 1
    return params


def _find_prev_call_event(tokens: list[Token], func_idx: int) -> str | None:
    """Detect `Events.OnTick.Add(function(...)` or `Events.OnPlayerUpdate.Add(function(...)`."""
    if func_idx < 4:
        return None
    if (
        tokens[func_idx - 1].value == "("
        and tokens[func_idx - 2].value == "Add"
        and tokens[func_idx - 3].value == "."
        and tokens[func_idx - 4].kind == "ident"
        and func_idx >= 6
        and tokens[func_idx - 5].value == "."
        and tokens[func_idx - 6].value == "Events"
    ):
        return tokens[func_idx - 4].value
    return None


def analyze_lua_source(
    source: str,
    file_path: str,
    *,
    translation_keys: set[str] | None = None,
    has_translate_dir: bool = False,
) -> tuple[list[Finding], int]:
    """Run rules LG001-LG006 and LG008-LG010 against a single Lua source file.

    Returns `(findings, suppressed_count)`.
    """
    lines = source.splitlines()
    lex: LexResult = tokenize_lua(source)
    tokens = lex.tokens
    n = len(tokens)
    raw_findings: list[Finding] = []

    posix_path = file_path.replace("\\", "/")
    is_server_lua = "/media/lua/server/" in posix_path or posix_path.startswith("media/lua/server/")
    is_client_lua = "/media/lua/client/" in posix_path or posix_path.startswith("media/lua/client/")

    # Track blocks, scopes, and delimiters for LG001, LG002, LG004, LG010.
    block_stack: list[_ScopeFrame] = []
    delim_stack: list[Token] = []
    matching_open = {")": "(", "}": "{", "]": "["}
    seen_event_handlers: set[tuple[str, str]] = set()
    tick_function_names: set[str] = set()
    func_depths = 0

    def visible_locals() -> set[str]:
        names: set[str] = set()
        for frame in block_stack:
            names.update(frame.locals)
        return names

    def inside_tick_callback() -> bool:
        return any(frame.callback_event in ("OnTick", "OnPlayerUpdate") for frame in block_stack)

    def inside_loop() -> bool:
        return any(frame.in_loop for frame in block_stack)

    # First pass over tokens for event handler name associations (e.g. `Events.OnTick.Add(myFn)`).
    for idx in range(n - 6):
        if (
            tokens[idx].value == "Events"
            and tokens[idx + 1].value == "."
            and tokens[idx + 2].kind == "ident"
            and tokens[idx + 3].value == "."
            and tokens[idx + 4].value == "Add"
            and tokens[idx + 5].value == "("
            and tokens[idx + 6].kind == "ident"
        ):
            ev_name = tokens[idx + 2].value
            fn_name = tokens[idx + 6].value
            if ev_name in ("OnTick", "OnPlayerUpdate"):
                tick_function_names.add(fn_name)
            key = (ev_name, fn_name)
            if key in seen_event_handlers:
                raw_findings.append(
                    _make_finding(
                        "LG010",
                        file_path,
                        tokens[idx].line,
                        tokens[idx].col,
                        f"Duplicate Events.{ev_name}.Add({fn_name}) registration in same file.",
                        lines,
                        suggestion="Ensure each event handler is registered only once per module.",
                    )
                )
            else:
                seen_event_handlers.add(key)

    # Main token scan
    for i, tok in enumerate(tokens):
        prev_tok = tokens[i - 1] if i > 0 else None
        next_tok = tokens[i + 1] if i + 1 < n else None

        # LG001: delimiter balance
        if tok.kind == "symbol" and tok.value in ("(", "{", "["):
            delim_stack.append(tok)
        elif tok.kind == "symbol" and tok.value in matching_open:
            if not delim_stack or delim_stack[-1].value != matching_open[tok.value]:
                raw_findings.append(
                    _make_finding(
                        "LG001",
                        file_path,
                        tok.line,
                        tok.col,
                        f"Unmatched closing delimiter '{tok.value}'.",
                        lines,
                    )
                )
            else:
                delim_stack.pop()

        # Track Lua block keywords (ignore method/field names after '.' or ':').
        is_field = prev_tok is not None and prev_tok.value in (".", ":")
        if tok.kind == "keyword" and not is_field:
            if tok.value == "function":
                func_depths += 1
                params: set[str] = set()
                callback_ev = _find_prev_call_event(tokens, i)
                # `function name(params)` vs `function(params)`
                j = i + 1
                declared_name = ""
                if j < n and tokens[j].kind == "ident":
                    declared_name = tokens[j].value
                    if declared_name in tick_function_names:
                        callback_ev = "OnTick"
                    j += 1
                    while j < n and tokens[j].value in (".", ":") and j + 1 < n:
                        declared_name = tokens[j + 1].value
                        if tokens[j].value == ":":
                            params.add("self")
                        j += 2
                if j < n and tokens[j].value == "(":
                    params.update(_extract_func_params(tokens, j))
                # Record local function name in enclosing scope if preceded by `local`
                if (
                    prev_tok is not None
                    and prev_tok.value == "local"
                    and declared_name
                    and block_stack
                ):
                    block_stack[-1].locals.add(declared_name)
                block_stack.append(
                    _ScopeFrame(
                        kind="function",
                        line=tok.line,
                        col=tok.col,
                        locals=params,
                        callback_event=callback_ev,
                    )
                )
            elif tok.value in ("if", "for", "while", "repeat"):
                frame = _ScopeFrame(
                    kind=tok.value,
                    line=tok.line,
                    col=tok.col,
                    locals=set(),
                    in_loop=(tok.value in ("for", "while", "repeat")),
                    needs_do=(tok.value in ("for", "while")),
                )
                if tok.value == "for":
                    k = i + 1
                    while k < n and tokens[k].kind == "ident":
                        frame.locals.add(tokens[k].value)
                        k += 1
                        if k < n and tokens[k].value == ",":
                            k += 1
                        else:
                            break
                block_stack.append(frame)
            elif tok.value == "do":
                # Consume the mandatory `do` belonging to an enclosing `for`/`while` header.
                if block_stack and block_stack[-1].needs_do:
                    block_stack[-1].needs_do = False
                else:
                    block_stack.append(
                        _ScopeFrame(kind="do", line=tok.line, col=tok.col, locals=set())
                    )
            elif tok.value == "end":
                if not block_stack or block_stack[-1].kind == "repeat":
                    raw_findings.append(
                        _make_finding(
                            "LG001",
                            file_path,
                            tok.line,
                            tok.col,
                            "Unexpected 'end' with no matching block opener.",
                            lines,
                        )
                    )
                else:
                    popped = block_stack.pop()
                    if popped.kind == "function":
                        func_depths = max(0, func_depths - 1)
            elif tok.value == "until":
                if not block_stack or block_stack[-1].kind != "repeat":
                    raw_findings.append(
                        _make_finding(
                            "LG001",
                            file_path,
                            tok.line,
                            tok.col,
                            "Unexpected 'until' with no matching 'repeat'.",
                            lines,
                        )
                    )
                else:
                    block_stack.pop()
            elif tok.value == "goto":
                raw_findings.append(
                    _make_finding(
                        "LG003",
                        file_path,
                        tok.line,
                        tok.col,
                        "Lua 5.2+ 'goto' keyword is unsupported in Kahlua2 / Lua 5.1.",
                        lines,
                        suggestion="Replace goto control flow with structured loops or early returns.",
                    )
                )

        # Register `local x, y = ...` declarations into current scope (skip `local function`).
        if (
            tok.kind == "keyword"
            and tok.value == "local"
            and next_tok is not None
            and next_tok.kind == "ident"
            and block_stack
        ):
            k = i + 1
            while k < n and tokens[k].kind == "ident":
                block_stack[-1].locals.add(tokens[k].value)
                k += 1
                if k < n and tokens[k].value == ",":
                    k += 1
                else:
                    break

        # LG002: implicit global assignment inside function scope.
        if (
            func_depths > 0
            and tok.kind == "ident"
            and next_tok is not None
            and next_tok.kind == "symbol"
            and next_tok.value == "="
            and (prev_tok is None or prev_tok.value not in ("local", ".", ":", ","))
            and (
                prev_tok is None
                or prev_tok.value in (";", "then", "do", "else", "repeat", "end")
                or prev_tok.line < tok.line
            )
        ):
            # Ignore table constructor fields (`{ foo = 1 }`).
            in_table_brace = bool(delim_stack and delim_stack[-1].value == "{")
            # Ignore module-level namespace guards? Only fires inside function scope.
            if not in_table_brace and tok.value not in visible_locals():
                raw_findings.append(
                    _make_finding(
                        "LG002",
                        file_path,
                        tok.line,
                        tok.col,
                        f"Implicit global assignment to '{tok.value}' inside function scope.",
                        lines,
                        suggestion=f"Prefix with `local {tok.value} = ...` or declare it in an enclosing scope.",
                    )
                )

        # LG003: Lua 5.2+/5.4 operators and stdlib helpers unsupported in Kahlua2.
        if tok.kind == "symbol" and tok.value in ("//", "<<", ">>", "::"):
            raw_findings.append(
                _make_finding(
                    "LG003",
                    file_path,
                    tok.line,
                    tok.col,
                    f"Operator '{tok.value}' is not supported in Kahlua2 / Lua 5.1.",
                    lines,
                    suggestion="Use math.floor(a / b) for integer division or Lua 5.1-compatible logic.",
                )
            )
        if (
            tok.kind == "ident"
            and tok.value == "table"
            and i + 2 < n
            and tokens[i + 1].value == "."
            and tokens[i + 2].value == "move"
        ):
            raw_findings.append(
                _make_finding(
                    "LG003",
                    file_path,
                    tok.line,
                    tok.col,
                    "'table.move' is Lua 5.3+ and unavailable in Kahlua2.",
                    lines,
                    suggestion="Copy array elements with a numeric for-loop.",
                )
            )
        if tok.kind == "ident" and tok.value == "utf8" and i + 1 < n and tokens[i + 1].value == ".":
            raw_findings.append(
                _make_finding(
                    "LG003",
                    file_path,
                    tok.line,
                    tok.col,
                    "'utf8.*' stdlib is Lua 5.3+ and unavailable in Kahlua2.",
                    lines,
                )
            )

        # LG004: heavy calls inside OnTick / OnPlayerUpdate callbacks.
        if inside_tick_callback() and tok.kind == "ident":
            is_heavy_method = (
                tok.value in _HEAVY_CALL_TAILS and next_tok is not None and next_tok.value == "("
            )
            is_io_call = tok.value == "io" and i + 1 < n and tokens[i + 1].value == "."
            if is_heavy_method or is_io_call:
                raw_findings.append(
                    _make_finding(
                        "LG004",
                        file_path,
                        tok.line,
                        tok.col,
                        f"Expensive call '{tok.value}' inside OnTick/OnPlayerUpdate handler.",
                        lines,
                        suggestion="Cache references outside the tick handler or throttle execution with a tick counter.",
                    )
                )

        # LG005: unprotected require("...") or hardcoded absolute OS paths.
        if tok.kind == "ident" and tok.value == "require":
            # Direct `require("mod")` or `require "mod"` not wrapped in `pcall(require, ...)`
            is_pcall_arg = (
                i >= 2 and tokens[i - 1].value == "," and tokens[i - 2].value == "pcall"
            ) or (
                i >= 3
                and tokens[i - 1].value == ","
                and tokens[i - 2].value == "("
                and tokens[i - 3].value == "pcall"
            )
            mod_arg: str | None = None
            if (
                next_tok is not None
                and next_tok.value == "("
                and i + 2 < n
                and tokens[i + 2].kind == "string"
            ):
                mod_arg = tokens[i + 2].value
            elif next_tok is not None and next_tok.kind == "string":
                mod_arg = next_tok.value
            if mod_arg and not is_pcall_arg and not mod_arg.startswith(_VANILLA_REQUIRE_PREFIXES):
                raw_findings.append(
                    _make_finding(
                        "LG005",
                        file_path,
                        tok.line,
                        tok.col,
                        f"Unprotected require('{mod_arg}') may crash if optional dependency is absent.",
                        lines,
                        suggestion=f'Wrap cross-mod loads as `pcall(require, "{mod_arg}")`.',
                    )
                )
        if tok.kind == "string" and _ABS_OS_PATH_RE.search(tok.value):
            raw_findings.append(
                _make_finding(
                    "LG005",
                    file_path,
                    tok.line,
                    tok.col,
                    f"Hardcoded absolute OS path in string literal: '{tok.value[:60]}'.",
                    lines,
                    suggestion="Use mod-relative paths or game API helpers instead of machine-specific paths.",
                )
            )

        # LG006: Build 41->42 migration hazards.
        if (
            tok.kind == "ident"
            and tok.value == "InventoryItemFactory"
            and i + 2 < n
            and tokens[i + 1].value == "."
            and tokens[i + 2].value == "CreateItem"
        ):
            raw_findings.append(
                _make_finding(
                    "LG006",
                    file_path,
                    tok.line,
                    tok.col,
                    "InventoryItemFactory.CreateItem is deprecated in Build 42.",
                    lines,
                    suggestion="Replace with instanceItem(itemType).",
                )
            )
        if (
            tok.kind == "ident"
            and tok.value == "getSpecificPlayer"
            and i + 4 < n
            and tokens[i + 1].value == "("
            and tokens[i + 3].value == ")"
            and tokens[i + 4].value == ":"
        ):
            raw_findings.append(
                _make_finding(
                    "LG006",
                    file_path,
                    tok.line,
                    tok.col,
                    "Chaining directly onto getSpecificPlayer(...) risks nil dereference.",
                    lines,
                    suggestion="Assign `local player = getSpecificPlayer(0)` and guard with `if not player then return end`.",
                )
            )

        # LG008: undefined translation keys.
        if (
            has_translate_dir
            and translation_keys is not None
            and tok.kind == "ident"
            and tok.value in ("getText", "getTextOrNull")
            and i + 2 < n
            and tokens[i + 1].value == "("
            and tokens[i + 2].kind == "string"
        ):
            tkey = tokens[i + 2].value
            if tkey not in translation_keys:
                raw_findings.append(
                    _make_finding(
                        "LG008",
                        file_path,
                        tok.line,
                        tok.col,
                        f"Translation key '{tkey}' not found in Translate/EN files.",
                        lines,
                        suggestion=f"Add `{tkey}` to media/lua/shared/Translate/EN/.",
                    )
                )

        # LG009: client/server boundary mismatch.
        if (
            is_server_lua
            and tok.kind == "ident"
            and tok.value in ("ISPanel", "ISUIElement", "getScreenWidth")
        ):
            raw_findings.append(
                _make_finding(
                    "LG009",
                    file_path,
                    tok.line,
                    tok.col,
                    f"UI symbol '{tok.value}' referenced inside server-side script.",
                    lines,
                    suggestion="Move UI rendering code under media/lua/client/.",
                )
            )
        if (
            is_client_lua
            and tok.kind == "ident"
            and tok.value == "Events"
            and i + 2 < n
            and tokens[i + 1].value == "."
            and tokens[i + 2].value == "OnClientCommand"
        ):
            raw_findings.append(
                _make_finding(
                    "LG009",
                    file_path,
                    tok.line,
                    tok.col,
                    "Events.OnClientCommand is a server event used inside client-side script.",
                    lines,
                    suggestion="Handle OnClientCommand under media/lua/server/ and use OnServerCommand on clients.",
                )
            )

        # LG010: print(...) inside loops.
        if (
            inside_loop()
            and tok.kind == "ident"
            and tok.value == "print"
            and next_tok is not None
            and next_tok.value == "("
            and (prev_tok is None or prev_tok.value not in (".", ":"))
        ):
            raw_findings.append(
                _make_finding(
                    "LG010",
                    file_path,
                    tok.line,
                    tok.col,
                    "print() inside a loop can spam console.txt and degrade frame pacing.",
                    lines,
                    suggestion="Aggregate values and log once outside the loop or gate behind a debug flag.",
                )
            )

    # Flush unclosed blocks / delimiters for LG001.
    for frame in block_stack:
        raw_findings.append(
            _make_finding(
                "LG001",
                file_path,
                frame.line,
                frame.col,
                f"Unclosed '{frame.kind}' block (missing matching terminator).",
                lines,
            )
        )
    for open_tok in delim_stack:
        raw_findings.append(
            _make_finding(
                "LG001",
                file_path,
                open_tok.line,
                open_tok.col,
                f"Unclosed delimiter '{open_tok.value}'.",
                lines,
            )
        )

    # Apply inline `-- luaguard: disable=LG00X` suppressions.
    final_findings: list[Finding] = []
    suppressed = 0
    for finding in raw_findings:
        disabled = lex.suppressions.get(finding.line, set()) | lex.suppressions.get(
            finding.line - 1, set()
        )
        if finding.rule_id in disabled or "ALL" in disabled:
            suppressed += 1
            continue
        final_findings.append(finding)

    return final_findings, suppressed


def analyze_mod_info(mod_info_path: Path, display_path: str) -> list[Finding]:
    """Validate Project Zomboid `mod.info` metadata and referenced poster/icon assets (LG007)."""
    content = mod_info_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    entries: dict[str, tuple[str, int]] = {}
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        entries[key.strip()] = (value.strip(), line_no)

    findings: list[Finding] = []
    for required in ("name", "id"):
        if required not in entries or not entries[required][0]:
            findings.append(
                _make_finding(
                    "LG007",
                    display_path,
                    1,
                    1,
                    f"mod.info is missing required field '{required}'.",
                    lines,
                    suggestion=f"Add `{required}=YourModValue` to mod.info.",
                )
            )

    parts = [p.lower() for p in mod_info_path.parts]
    if "42" in parts and "versionMin" not in entries:
        findings.append(
            _make_finding(
                "LG007",
                display_path,
                1,
                1,
                "Build 42 mod.info (under 42/) should declare 'versionMin=42.0.0'.",
                lines,
                suggestion="Add `versionMin=42.0.0` to mod.info.",
            )
        )

    for asset_key in ("poster", "icon"):
        if asset_key in entries and entries[asset_key][0]:
            asset_rel, line_no = entries[asset_key]
            asset_path = mod_info_path.parent / asset_rel
            if not asset_path.exists():
                findings.append(
                    _make_finding(
                        "LG007",
                        display_path,
                        line_no,
                        1,
                        f"mod.info references missing {asset_key} file '{asset_rel}'.",
                        lines,
                        suggestion=f"Add '{asset_rel}' next to mod.info or fix the `{asset_key}=` path.",
                    )
                )

    return findings
