# luaguard-ai

Comment- and string-aware Lua static analyzer, **SARIF 2.1.0** reporter, and LLM-assisted patch advisor tailored for **Kahlua2 (Lua 5.1)** and **Project Zomboid Build 42** mod repositories. Includes a labeled precision/recall/F1 evaluation harness with clean false-positive trap fixtures.

Runs **offline with zero API keys** via `RuleBasedPatchAdvisor`, and supports **Gemini** (`gemini-helium` via the Interactions API with strict JSON schema output) or any **OpenAI-compatible** endpoint (OpenAI, Ollama, vLLM).

## Architecture

```mermaid
flowchart LR
    Mod["Mod Directory<br/>(.lua + mod.info + Translate/EN)"] --> Scan["ModScanner"]
    Scan --> Lex["tokenize_lua<br/>(strips comments/strings, reads suppressions)"]
    Lex --> Rules["Rules LG001–LG010<br/>(blocks, scope, Kahlua2, B42, boundaries)"]
    Scan --> Meta["mod.info & Asset Validator<br/>(LG007)"]
    Rules --> Rep["ScanReport<br/>(text / JSON / SARIF 2.1.0)"]
    Meta --> Rep
    Rep --> Adv["PatchAdvisor<br/>(rule-based / Gemini / OpenAI-compat)"]
    Adv --> Diff["Unified Diff Proposals"]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for lexer mechanics and suppression semantics.

## Rule Catalog

| Rule | Severity | Description |
| --- | --- | --- |
| `LG001` | `error` | Unbalanced Lua block keywords (`function`/`if`/`for`/`while`/`repeat`/`do`) or delimiters |
| `LG002` | `warning` | Implicit global assignment inside function scope (ignores locals, params, table fields) |
| `LG003` | `error` | Lua 5.2+/5.4 constructs unsupported in Kahlua2 (`//`, `<<`, `>>`, `goto`, `::label::`, `table.move`, `utf8.*`) |
| `LG004` | `warning` | Heavy/I/O calls (`getGridSquare`, `require`, `ModData.getOrCreate`, `io.*`) inside `OnTick`/`OnPlayerUpdate` |
| `LG005` | `warning` | Unprotected cross-mod `require()` (suggests `pcall(require, ...)`) or hardcoded absolute OS paths |
| `LG006` | `warning` | Build 41→42 API hazards (`InventoryItemFactory.CreateItem` → `instanceItem`, unguarded `getSpecificPlayer(0):`) |
| `LG007` | `error` | Missing `mod.info` fields (`name`, `id`, `versionMin` under `42/`) or missing `poster`/`icon` assets |
| `LG008` | `warning` | Undefined `getText()` / `getTextOrNull()` keys missing from `Translate/EN/{*.txt,*.json}` |
| `LG009` | `warning` | Client/server execution boundary mismatch (`ISPanel` in server scripts, `OnClientCommand` in client scripts) |
| `LG010` | `info` | Duplicate `Events.*.Add()` registrations or `print()` calls inside loops |

Suppress a specific line (or next line) with `-- luaguard: disable=LG002` (comma-separated IDs or `ALL`).

## Quickstart

### Local (Zero API Keys)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Scan the bundled Build 42 sample mod
luaguard scan fixtures/sample_b42_mod

# Export SARIF 2.1.0 for GitHub Code Scanning
luaguard scan fixtures/sample_b42_mod --format sarif -o results.sarif

# Emit deterministic unified-diff patch proposals
luaguard advise fixtures/sample_b42_mod

# Run the labeled precision/recall/F1 evaluation harness
luaguard eval evals/labeled_cases.jsonl --markdown
```

### With Gemini or OpenAI-Compatible Advisors

```bash
pip install -e ".[gemini]"
export GEMINI_API_KEY=your-api-key-here
luaguard advise fixtures/sample_b42_mod --provider gemini
```

For Ollama / vLLM / OpenAI, set `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `--provider openai-compat`.

### Docker

```bash
docker build -t luaguard-ai .
docker run --rm luaguard-ai luaguard eval evals/labeled_cases.jsonl --markdown
```

## Measured Evaluation & Sample Output

Executed against `evals/labeled_cases.jsonl` (16 labeled fixtures: 11 buggy cases spanning `LG001`–`LG010` plus 5 clean false-positive trap fixtures for comments, strings, scoped locals, `pcall(require, ...)`, valid `mod.info`, and inline suppressions):

```text
Cases: 16 | Micro Precision: 1.000 | Micro Recall: 1.000 | Micro F1: 1.000 | Duration: 5.34 ms

| Rule | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `LG001` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG002` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG003` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG004` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG005` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG006` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG007` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG008` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG009` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `LG010` | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
```

Sample deterministic patch proposals (`luaguard advise fixtures/sample_b42_mod`):

```diff
== LG005 (42/media/lua/client/HudTracker.lua:1) ==
Rationale: Guard optional cross-mod require() with pcall() to prevent hard crashes.
--- a/42/media/lua/client/HudTracker.lua:1
+++ b/42/media/lua/client/HudTracker.lua:1
@@ -1 +1 @@
-require("OptionalCompanionMod/Helper")
+pcall(require, "OptionalCompanionMod/Helper")

== LG006 (42/media/lua/client/HudTracker.lua:7) ==
Rationale: Migrate Build 41 InventoryItemFactory.CreateItem to Build 42 instanceItem().
--- a/42/media/lua/client/HudTracker.lua:7
+++ b/42/media/lua/client/HudTracker.lua:7
@@ -1 +1 @@
-    local item = InventoryItemFactory.CreateItem("Base.GolfBall")
+    local item = instanceItem("Base.GolfBall")
```

## Development

```bash
ruff check .
ruff format --check .
pytest -v
```

## Limitations & Tradeoffs

- **Token-level analyzer, not a full Lua AST**: Using a comment/string-aware lexer keeps the package zero-dependency and very fast (~5 ms across 16 fixtures), but complex expressions (e.g., dynamically constructed translation keys, aliased `require` functions, or multi-file global tracking) are outside static scope.
- **Small bundled eval suite**: `1.000` precision/recall verifies correctness across targeted rule checks and common false-positive traps; evaluating real-world multi-mod repos will naturally surface new edge cases to add to `evals/labeled_cases.jsonl`.
- **Single-line rule-based patches**: `RuleBasedPatchAdvisor` handles common one-line fixes deterministically; multi-line refactors (such as hoisting `getGridSquare` out of `OnTick`) require an LLM advisor backend.
- **No automatic file rewriting**: `advise` proposes unified diffs for review rather than mutating source files in place.

## License

MIT — see [LICENSE](LICENSE).
