"""Integration tests for the labeled eval harness, scanner, and Click CLI."""

import json
from pathlib import Path

from click.testing import CliRunner

from luaguard_ai.cli import main
from luaguard_ai.evaluator import format_eval_markdown, load_eval_cases, run_evaluation
from luaguard_ai.scanner import ModScanner


def test_eval_suite_achieves_high_precision_and_recall() -> None:
    cases = load_eval_cases(Path("evals/labeled_cases.jsonl"))
    summary = run_evaluation(cases, base_dir=Path.cwd())
    assert summary.total_cases == 16
    assert summary.micro_precision == 1.0
    assert summary.micro_recall == 1.0
    assert summary.micro_f1 == 1.0
    md = format_eval_markdown(summary)
    assert "| `LG001` |" in md
    assert "| `LG010` |" in md


def test_cli_scan_text_json_and_sarif() -> None:
    runner = CliRunner()
    txt = runner.invoke(main, ["scan", "fixtures/sample_b42_mod"])
    assert txt.exit_code == 0
    assert "LG007" in txt.output
    assert "LG008" in txt.output

    js = runner.invoke(main, ["scan", "fixtures/sample_b42_mod", "--format", "json"])
    assert js.exit_code == 0
    data = json.loads(js.output)
    assert data["lua_files"] == 2
    assert data["mod_info_files"] == 1

    sarif = runner.invoke(main, ["scan", "fixtures/sample_b42_mod", "--format", "sarif"])
    assert sarif.exit_code == 0
    assert json.loads(sarif.output)["version"] == "2.1.0"


def test_cli_advise_and_eval_commands() -> None:
    runner = CliRunner()
    adv = runner.invoke(main, ["advise", "fixtures/sample_b42_mod", "--provider", "rule-based"])
    assert adv.exit_code == 0
    assert "unified" not in adv.output.lower() or "--- a/" in adv.output
    assert "instanceItem" in adv.output

    ev = runner.invoke(main, ["eval", "evals/labeled_cases.jsonl", "--markdown"])
    assert ev.exit_code == 0
    assert "Micro F1: 1.000" in ev.output


def test_scanner_handles_single_file_and_missing_target(tmp_path: Path) -> None:
    single = ModScanner().scan("fixtures/eval_suite/bug_lg003_lua53.lua")
    assert single.files_scanned == 1
    assert single.findings[0].rule_id == "LG003"

    try:
        ModScanner().scan(tmp_path / "nope")
        raise AssertionError("Expected FileNotFoundError")
    except FileNotFoundError:
        pass


def test_scanner_ignores_escaping_symlinks(tmp_path: Path) -> None:
    mod_dir = tmp_path / "mod"
    outside = tmp_path / "outside"
    mod_dir.mkdir()
    outside.mkdir()
    secret_lua = outside / "outside.lua"
    secret_lua.write_text("local x = 1 // 2\n", encoding="utf-8")
    (mod_dir / "escape.lua").symlink_to(secret_lua)
    (mod_dir / "safe.lua").write_text("local ok = 1\n", encoding="utf-8")

    report = ModScanner().scan(mod_dir)
    assert report.lua_files == 1
    assert report.findings == []
