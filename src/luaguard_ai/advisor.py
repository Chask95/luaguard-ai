"""Patch advisors generating unified diffs: deterministic rule-based, Gemini, and OpenAI-compat."""

from __future__ import annotations

import difflib
import json
import re
from typing import Protocol

import httpx
from pydantic import BaseModel

from luaguard_ai.config import Settings
from luaguard_ai.models import Finding, PatchProposal

_SYSTEM_PROMPT = (
    "You are a Lua 5.1 / Kahlua2 and Project Zomboid Build 42 patch advisor. "
    "Given a static analysis finding and its source line, return JSON with "
    "`rationale` and `replacement_line` preserving original indentation."
)


class _LLMPatchPayload(BaseModel):
    rationale: str
    replacement_line: str


def build_unified_diff(file_path: str, line_no: int, original: str, replacement: str) -> str:
    """Render a minimal unified diff comparing `original` against `replacement`."""
    diff_lines = difflib.unified_diff(
        original.splitlines(),
        replacement.splitlines(),
        fromfile=f"a/{file_path}:{line_no}",
        tofile=f"b/{file_path}:{line_no}",
        lineterm="",
    )
    return "\n".join(diff_lines)


class PatchAdvisor(Protocol):
    """Protocol implemented by all patch advisory backends."""

    provider_name: str

    def propose(self, findings: list[Finding]) -> list[PatchProposal]:
        """Generate patch proposals with unified diffs for supported findings."""
        ...


class RuleBasedPatchAdvisor:
    """Zero-API-key deterministic patch generator for common Lua/B42 findings."""

    provider_name = "rule-based"

    def _suggest_line(self, finding: Finding) -> tuple[str, str] | None:
        raw = finding.snippet
        indent = raw[: len(raw) - len(raw.lstrip())]
        stripped = raw.strip()

        if finding.rule_id == "LG002":
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=", stripped)
            if match:
                return (
                    f"Declare '{match.group(1)}' as local to avoid polluting the global namespace.",
                    f"{indent}local {stripped}",
                )

        if finding.rule_id == "LG003" and "//" in stripped:
            fixed = re.sub(
                r"(\b[\w.()]+\b)\s*//\s*(\b[\w.()]+\b)",
                r"math.floor(\1 / \2)",
                stripped,
            )
            if fixed != stripped:
                return (
                    "Replace Lua 5.3 integer division '//' with Lua 5.1-compatible math.floor().",
                    f"{indent}{fixed}",
                )

        if finding.rule_id == "LG005" and "require" in stripped and "pcall" not in stripped:
            match = re.search(r'require\s*\(?\s*(["\'][^"\']+["\'])\s*\)?', stripped)
            if match:
                return (
                    "Guard optional cross-mod require() with pcall() to prevent hard crashes.",
                    f"{indent}pcall(require, {match.group(1)})",
                )

        if finding.rule_id == "LG006":
            if "InventoryItemFactory.CreateItem" in stripped:
                return (
                    "Migrate Build 41 InventoryItemFactory.CreateItem to Build 42 instanceItem().",
                    raw.replace("InventoryItemFactory.CreateItem", "instanceItem"),
                )
            if "getSpecificPlayer(" in stripped and "):" in stripped:
                return (
                    "Check getSpecificPlayer(0) for nil before calling methods on it.",
                    f"{indent}local player = getSpecificPlayer(0)\n{indent}if player then {stripped} end",
                )

        if finding.rule_id == "LG007" and "versionMin" in finding.message:
            return (
                "Declare Build 42 minimum version in mod.info.",
                "versionMin=42.0.0",
            )

        if finding.rule_id == "LG008":
            match = re.search(r"Translation key '([^']+)'", finding.message)
            if match:
                key = match.group(1)
                return (
                    f"Add stub translation entry for '{key}' under Translate/EN.",
                    f'{key} = "TODO: {key}",',
                )

        return None

    def propose(self, findings: list[Finding]) -> list[PatchProposal]:
        proposals: list[PatchProposal] = []
        for finding in findings:
            result = self._suggest_line(finding)
            if result is None:
                continue
            rationale, replacement = result
            proposals.append(
                PatchProposal(
                    rule_id=finding.rule_id,
                    file_path=finding.file_path,
                    line=finding.line,
                    rationale=rationale,
                    replacement_line=replacement,
                    unified_diff=build_unified_diff(
                        finding.file_path, finding.line, finding.snippet, replacement
                    ),
                    provider=self.provider_name,
                )
            )
        return proposals


class GeminiPatchAdvisor:
    """Patch advisor calling the Gemini Interactions API (`gemini-helium`) with strict JSON schema."""

    def __init__(self, api_key: str | None = None, model: str = "gemini-helium") -> None:
        self._api_key = api_key
        self.model = model
        self.provider_name = f"gemini:{model}"
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:
                raise ImportError(
                    "google-genai is required for GeminiPatchAdvisor. "
                    "Install it with: pip install 'luaguard-ai[gemini]'"
                ) from exc
            self._client = genai.Client(api_key=self._api_key) if self._api_key else genai.Client()
        return self._client

    def propose(self, findings: list[Finding]) -> list[PatchProposal]:
        client = self._get_client()
        proposals: list[PatchProposal] = []
        schema = _LLMPatchPayload.model_json_schema()
        for finding in findings:
            prompt = (
                f"Rule: {finding.rule_id}\n"
                f"File: {finding.file_path}:{finding.line}\n"
                f"Issue: {finding.message}\n"
                f"Source line:\n{finding.snippet}"
            )
            interaction = client.interactions.create(
                model=self.model,
                system_instruction=_SYSTEM_PROMPT,
                input=prompt,
                store=False,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema,
                },
            )
            payload = _LLMPatchPayload.model_validate_json(interaction.output_text or "{}")
            proposals.append(
                PatchProposal(
                    rule_id=finding.rule_id,
                    file_path=finding.file_path,
                    line=finding.line,
                    rationale=payload.rationale,
                    replacement_line=payload.replacement_line,
                    unified_diff=build_unified_diff(
                        finding.file_path,
                        finding.line,
                        finding.snippet,
                        payload.replacement_line,
                    ),
                    provider=self.provider_name,
                )
            )
        return proposals


class OpenAICompatPatchAdvisor:
    """Patch advisor calling an OpenAI-compatible `/chat/completions` JSON schema endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_s: float = 45.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.provider_name = f"openai-compat:{model}"
        self._timeout_s = timeout_s
        self._headers = {"Content-Type": "application/json"}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    def propose(self, findings: list[Finding]) -> list[PatchProposal]:
        proposals: list[PatchProposal] = []
        schema = _LLMPatchPayload.model_json_schema()
        with httpx.Client(timeout=self._timeout_s) as client:
            for finding in findings:
                body = {
                    "model": self.model,
                    "temperature": 0.0,
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": "patch_proposal", "schema": schema},
                    },
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                f"Rule: {finding.rule_id}\n"
                                f"File: {finding.file_path}:{finding.line}\n"
                                f"Issue: {finding.message}\n"
                                f"Source line:\n{finding.snippet}"
                            ),
                        },
                    ],
                }
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers,
                    json=body,
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                payload = _LLMPatchPayload.model_validate(json.loads(content))
                proposals.append(
                    PatchProposal(
                        rule_id=finding.rule_id,
                        file_path=finding.file_path,
                        line=finding.line,
                        rationale=payload.rationale,
                        replacement_line=payload.replacement_line,
                        unified_diff=build_unified_diff(
                            finding.file_path,
                            finding.line,
                            finding.snippet,
                            payload.replacement_line,
                        ),
                        provider=self.provider_name,
                    )
                )
        return proposals


def build_advisor(settings: Settings) -> PatchAdvisor:
    """Instantiate the configured PatchAdvisor from Settings."""
    if settings.advisor_provider == "rule-based":
        return RuleBasedPatchAdvisor()
    if settings.advisor_provider == "gemini":
        return GeminiPatchAdvisor(api_key=settings.gemini_api_key, model=settings.gemini_model)
    if settings.advisor_provider == "openai-compat":
        return OpenAICompatPatchAdvisor(
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            api_key=settings.openai_api_key,
        )
    raise ValueError(f"Unsupported advisor provider: {settings.advisor_provider}")
