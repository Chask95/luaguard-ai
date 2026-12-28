"""Labeled precision/recall/F1 evaluation harness for luaguard-ai rules."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

from luaguard_ai.models import EvalCase, EvalSummary, RuleMetrics
from luaguard_ai.scanner import ModScanner


def load_eval_cases(path: str | Path) -> list[EvalCase]:
    """Load labeled evaluation cases from JSONL."""
    cases: list[EvalCase] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        cases.append(EvalCase.model_validate(json.loads(stripped)))
    return cases


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


def run_evaluation(cases: list[EvalCase], base_dir: Path | None = None) -> EvalSummary:
    """Evaluate ModScanner rules against labeled cases."""
    t0 = time.perf_counter()
    scanner = ModScanner()
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # [tp, fp, fn]

    for case in cases:
        case_path = Path(case.path)
        if not case_path.is_absolute() and base_dir is not None:
            candidate = base_dir / case_path
            if candidate.exists():
                case_path = candidate
        report = scanner.scan(case_path)
        predicted = {f.rule_id for f in report.findings}
        expected = set(case.expected_rules)

        for rule_id in predicted & expected:
            counts[rule_id][0] += 1
        for rule_id in predicted - expected:
            counts[rule_id][1] += 1
        for rule_id in expected - predicted:
            counts[rule_id][2] += 1

    per_rule: list[RuleMetrics] = []
    total_tp = total_fp = total_fn = 0
    for rule_id in sorted(counts):
        tp, fp, fn = counts[rule_id]
        total_tp += tp
        total_fp += fp
        total_fn += fn
        prec, rec, f1 = _prf(tp, fp, fn)
        per_rule.append(
            RuleMetrics(
                rule_id=rule_id,
                tp=tp,
                fp=fp,
                fn=fn,
                precision=prec,
                recall=rec,
                f1=f1,
            )
        )

    m_prec, m_rec, m_f1 = _prf(total_tp, total_fp, total_fn)
    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return EvalSummary(
        total_cases=len(cases),
        total_tp=total_tp,
        total_fp=total_fp,
        total_fn=total_fn,
        micro_precision=m_prec,
        micro_recall=m_rec,
        micro_f1=m_f1,
        duration_ms=duration_ms,
        per_rule=per_rule,
    )


def format_eval_markdown(summary: EvalSummary) -> str:
    """Render an EvalSummary as a Markdown table."""
    lines = [
        f"Cases: {summary.total_cases} | Micro Precision: {summary.micro_precision:.3f} | "
        f"Micro Recall: {summary.micro_recall:.3f} | Micro F1: {summary.micro_f1:.3f} | "
        f"Duration: {summary.duration_ms:.2f} ms",
        "",
        "| Rule | TP | FP | FN | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in summary.per_rule:
        lines.append(
            f"| `{r.rule_id}` | {r.tp} | {r.fp} | {r.fn} | {r.precision:.3f} | {r.recall:.3f} | {r.f1:.3f} |"
        )
    return "\n".join(lines)
