"""Pydantic v2 models for static analysis findings, patch proposals, SARIF, and evaluation."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Severity(StrEnum):
    """Diagnostic severity levels mapped directly to SARIF levels."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Finding(BaseModel):
    """A single static analysis finding with 1-indexed source coordinates."""

    rule_id: str
    severity: Severity
    file_path: str
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    message: str
    snippet: str = ""
    suggestion: str = ""


class PatchProposal(BaseModel):
    """Suggested fix and unified diff for a finding."""

    rule_id: str
    file_path: str
    line: int = Field(ge=1)
    rationale: str
    replacement_line: str
    unified_diff: str
    provider: str


class ScanReport(BaseModel):
    """Aggregated scan output for a directory or single Lua file."""

    target: str
    files_scanned: int
    lua_files: int
    mod_info_files: int
    translation_keys_loaded: int
    findings: list[Finding]
    suppressed_count: int = 0
    duration_ms: float = 0.0


class EvalCase(BaseModel):
    """Labeled fixture case for measuring precision, recall, and F1."""

    case_id: str
    path: str
    expected_rules: list[str] = Field(default_factory=list)
    description: str = ""


class RuleMetrics(BaseModel):
    """Per-rule binary classification metrics across an eval suite."""

    rule_id: str
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float


class EvalSummary(BaseModel):
    """Aggregate evaluation metrics across all labeled cases."""

    total_cases: int
    total_tp: int
    total_fp: int
    total_fn: int
    micro_precision: float
    micro_recall: float
    micro_f1: float
    duration_ms: float
    per_rule: list[RuleMetrics]
