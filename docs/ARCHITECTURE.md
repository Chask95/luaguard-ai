# Architecture Overview

## Why a Lexer Instead of Regexes

Naive regex linters routinely trigger false positives on Lua code because keywords (`goto`, `end`, `require`), translation calls (`getText("...")`), and operators (`//`) appear inside comments (`-- ...`, `--[=[ ... ]=]`) and string literals. `luaguard_ai.lexer.tokenize_lua` walks the source character-by-character, strips comments (while harvesting `-- luaguard: disable=LG00X` inline suppressions), decodes escaped and long-bracket strings, and preserves exact 1-indexed `(line, col)` coordinates.

## Pipeline

1. **Discovery (`scanner.py`)**: Recursively collects `.lua` files, `mod.info` metadata, and `Translate/EN/{*.txt,*.json}` keys across a mod directory.
2. **Analysis (`rules.py`)**:
   - `LG001`–`LG006`, `LG008`–`LG010` execute over tokenized Lua streams with a block/scope stack tracking parameters, `local` declarations, enclosing loops, and `OnTick`/`OnPlayerUpdate` callback contexts.
   - `LG007` validates `mod.info` keys (`name`, `id`, `versionMin` under `42/`) and checks `poster`/`icon` file existence.
3. **Suppression & Sorting**: Applies line-level and previous-line `-- luaguard: disable=` directives and sorts diagnostics deterministically.
4. **Reporting (`sarif.py`, `cli.py`)**: Outputs human text, structured JSON, or SARIF 2.1.0 for GitHub Code Scanning.
5. **Patch Advisory (`advisor.py`)**: Zero-key `RuleBasedPatchAdvisor` emits unified diffs for deterministic fixes (`local`, `math.floor`, `pcall(require, ...)`, `instanceItem`, nil guards, `versionMin`, translation stubs). Optional `GeminiPatchAdvisor` (`gemini-helium` Interactions API) and `OpenAICompatPatchAdvisor` generate context-aware diffs through the same `PatchAdvisor` protocol.
6. **Evaluation (`evaluator.py`)**: Benchmarks rule accuracy against `evals/labeled_cases.jsonl` including clean false-positive trap fixtures, reporting per-rule and micro precision/recall/F1.
