"""Click CLI providing `scan`, `advise`, and `eval` commands."""

from __future__ import annotations

import json
from pathlib import Path

import click

from luaguard_ai.advisor import build_advisor
from luaguard_ai.config import Settings
from luaguard_ai.evaluator import format_eval_markdown, load_eval_cases, run_evaluation
from luaguard_ai.sarif import to_sarif
from luaguard_ai.scanner import ModScanner


@click.group()
def main() -> None:
    """Lua static analyzer, SARIF 2.1.0 reporter, and patch advisor for Build 42 mods."""


@main.command()
@click.argument("target", type=click.Path(exists=True))
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["text", "json", "sarif"]),
    default="text",
    show_default=True,
)
@click.option("--output", "-o", type=click.Path(), default=None, help="Write report to a file.")
def scan(target: str, output_format: str, output: str | None) -> None:
    """Scan a Lua file or mod directory for static issues and Build 42 hazards."""
    report = ModScanner().scan(target)
    if output_format == "json":
        rendered = report.model_dump_json(indent=2)
    elif output_format == "sarif":
        rendered = json.dumps(to_sarif(report), indent=2)
    else:
        lines = [
            f"Scanned {report.files_scanned} file(s) ({report.lua_files} Lua, "
            f"{report.mod_info_files} mod.info, {report.translation_keys_loaded} translation keys) "
            f"in {report.duration_ms:.2f} ms — {len(report.findings)} finding(s)"
            + (f" ({report.suppressed_count} suppressed)" if report.suppressed_count else "")
        ]
        for f in report.findings:
            lines.append(
                f"  [{f.severity.value.upper()}] {f.rule_id} {f.file_path}:{f.line}:{f.column} — {f.message}"
            )
            if f.suggestion:
                lines.append(f"      hint: {f.suggestion}")
        rendered = "\n".join(lines)

    if output:
        Path(output).write_text(rendered + "\n", encoding="utf-8")
        click.echo(f"Wrote {output_format} report to {output}")
    else:
        click.echo(rendered)


@main.command()
@click.argument("target", type=click.Path(exists=True))
@click.option(
    "--provider", type=click.Choice(["rule-based", "gemini", "openai-compat"]), default=None
)
@click.option("--json-output", "as_json", is_flag=True)
def advise(target: str, provider: str | None, as_json: bool) -> None:
    """Scan TARGET and emit unified-diff patch proposals for findings."""
    settings = Settings(advisor_provider=provider) if provider else Settings()  # type: ignore[arg-type]
    report = ModScanner().scan(target)
    advisor = build_advisor(settings)
    proposals = advisor.propose(report.findings)

    if as_json:
        click.echo(json.dumps([p.model_dump() for p in proposals], indent=2))
        return

    click.echo(
        f"Advisor `{advisor.provider_name}` proposed {len(proposals)} patch(es) "
        f"for {len(report.findings)} finding(s):"
    )
    for prop in proposals:
        click.echo(f"\n== {prop.rule_id} ({prop.file_path}:{prop.line}) ==")
        click.echo(f"Rationale: {prop.rationale}")
        click.echo(prop.unified_diff)


@main.command("eval")
@click.argument("eval_jsonl", type=click.Path(exists=True, dir_okay=False))
@click.option("--markdown", is_flag=True, help="Render results as a Markdown table.")
def eval_cmd(eval_jsonl: str, markdown: bool) -> None:
    """Evaluate precision, recall, and F1 on labeled Lua fixture cases."""
    cases = load_eval_cases(eval_jsonl)
    summary = run_evaluation(cases, base_dir=Path.cwd())
    if markdown:
        click.echo(format_eval_markdown(summary))
    else:
        click.echo(summary.model_dump_json(indent=2))
