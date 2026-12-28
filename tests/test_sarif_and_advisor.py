"""Tests for SARIF 2.1.0 output and rule-based/Gemini/OpenAI-compat patch advisors."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from luaguard_ai.advisor import (
    GeminiPatchAdvisor,
    OpenAICompatPatchAdvisor,
    RuleBasedPatchAdvisor,
    build_advisor,
)
from luaguard_ai.config import Settings
from luaguard_ai.models import Finding, Severity
from luaguard_ai.sarif import to_sarif
from luaguard_ai.scanner import ModScanner


def test_sarif_schema_structure() -> None:
    report = ModScanner().scan("fixtures/sample_b42_mod")
    sarif = to_sarif(report)
    assert sarif["version"] == "2.1.0"
    runs = sarif["runs"]
    assert isinstance(runs, list) and len(runs) == 1
    results = runs[0]["results"]
    assert len(results) == len(report.findings)
    assert all("ruleId" in r and "locations" in r for r in results)


def test_rule_based_advisor_generates_unified_diffs() -> None:
    report = ModScanner().scan("fixtures/sample_b42_mod")
    proposals = RuleBasedPatchAdvisor().propose(report.findings)
    by_rule = {p.rule_id for p in proposals}
    assert {"LG002", "LG003", "LG005", "LG006", "LG007", "LG008"}.issubset(by_rule)
    for prop in proposals:
        assert "--- a/" in prop.unified_diff
        assert "+++ b/" in prop.unified_diff


def test_gemini_advisor_calls_interactions_api() -> None:
    fake_genai = MagicMock()
    fake_client = MagicMock()
    fake_client.interactions.create.return_value = SimpleNamespace(
        output_text='{"rationale": "Use local scope", "replacement_line": "    local count = 1"}'
    )
    fake_genai.Client.return_value = fake_client

    finding = Finding(
        rule_id="LG002",
        severity=Severity.WARNING,
        file_path="mod.lua",
        line=4,
        column=5,
        message="Implicit global",
        snippet="    count = 1",
    )
    advisor = GeminiPatchAdvisor(api_key="placeholder", model="gemini-helium")
    with patch.dict(
        "sys.modules", {"google": MagicMock(genai=fake_genai), "google.genai": fake_genai}
    ):
        proposals = advisor.propose([finding])

    assert len(proposals) == 1
    assert "local count = 1" in proposals[0].unified_diff
    kwargs = fake_client.interactions.create.call_args.kwargs
    assert kwargs["model"] == "gemini-helium"
    assert kwargs["store"] is False
    assert kwargs["response_format"]["mime_type"] == "application/json"


def test_openai_compat_advisor_and_factory() -> None:
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": '{"rationale": "Use math.floor", "replacement_line": "local c = math.floor(a / b)"}'
                }
            }
        ]
    }
    finding = Finding(
        rule_id="LG003",
        severity=Severity.ERROR,
        file_path="math.lua",
        line=2,
        column=1,
        message="Unsupported // operator",
        snippet="local c = a // b",
    )
    advisor = OpenAICompatPatchAdvisor(base_url="http://example.local/v1", model="local")
    with patch("luaguard_ai.advisor.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value.post.return_value = fake_resp
        props = advisor.propose([finding])
    assert props[0].replacement_line == "local c = math.floor(a / b)"
    assert isinstance(build_advisor(Settings(advisor_provider="rule-based")), RuleBasedPatchAdvisor)


def test_scanner_loads_json_translation_keys(tmp_path) -> None:
    tdir = tmp_path / "42" / "media" / "lua" / "shared" / "Translate" / "EN"
    tdir.mkdir(parents=True)
    (tdir / "UI.json").write_text('{"UI_JsonOk": "Ready"}', encoding="utf-8")
    cdir = tmp_path / "42" / "media" / "lua" / "client"
    cdir.mkdir(parents=True)
    (cdir / "Test.lua").write_text(
        'local a = getText("UI_JsonOk")\nlocal b = getText("UI_JsonMissing")\n',
        encoding="utf-8",
    )
    report = ModScanner().scan(tmp_path)
    assert report.translation_keys_loaded == 1
    assert [f.rule_id for f in report.findings] == ["LG008"]


def test_advisor_handles_lg003_and_clean_diff_output() -> None:
    finding = Finding(
        rule_id="LG003",
        severity=Severity.ERROR,
        file_path="server.lua",
        line=5,
        column=20,
        message="Operator '//' unsupported",
        snippet="    local chunks = 10 // 3",
    )
    props = RuleBasedPatchAdvisor().propose([finding])
    assert len(props) == 1
    assert "math.floor(10 / 3)" in props[0].replacement_line
    assert "\n\n+" not in props[0].unified_diff
