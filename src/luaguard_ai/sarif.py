"""SARIF 2.1.0 serializer for GitHub Code Scanning and CI integration."""

from __future__ import annotations

from luaguard_ai.models import ScanReport, Severity
from luaguard_ai.rules import RULE_DESCRIPTIONS

_SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_LEVEL_MAP = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "note",
}


def to_sarif(report: ScanReport, tool_version: str = "0.1.0") -> dict[str, object]:
    """Convert a ScanReport into a SARIF 2.1.0 JSON-serializable dict."""
    rules = [
        {
            "id": rule_id,
            "shortDescription": {"text": desc},
            "defaultConfiguration": {"level": _LEVEL_MAP[sev]},
        }
        for rule_id, (desc, sev) in sorted(RULE_DESCRIPTIONS.items())
    ]

    results = [
        {
            "ruleId": finding.rule_id,
            "level": _LEVEL_MAP[finding.severity],
            "message": {
                "text": (
                    f"{finding.message} {finding.suggestion}".strip()
                    if finding.suggestion
                    else finding.message
                )
            },
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": finding.file_path},
                        "region": {
                            "startLine": finding.line,
                            "startColumn": finding.column,
                        },
                    }
                }
            ],
        }
        for finding in report.findings
    ]

    return {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "luaguard-ai",
                        "version": tool_version,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
