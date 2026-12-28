"""Filesystem scanner loading translation tables, Lua sources, and mod.info files."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from luaguard_ai.models import Finding, ScanReport, Severity
from luaguard_ai.rules import analyze_lua_source, analyze_mod_info

_TXT_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*=\s*\".*\"")
_SEVERITY_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


def _is_within(path: Path, root_real: Path) -> bool:
    return path.resolve().is_relative_to(root_real)


def load_translation_keys(root: Path) -> tuple[set[str], bool]:
    """Load English translation keys from `Translate/EN/*.txt` and `*.json`."""
    if root.is_file():
        return set(), False
    root_real = root.resolve()
    translate_dirs = [
        p
        for p in root.rglob("EN")
        if p.is_dir() and "Translate" in p.parts and _is_within(p, root_real)
    ]
    if not translate_dirs:
        return set(), False

    keys: set[str] = set()
    for tdir in translate_dirs:
        for txt in tdir.glob("*.txt"):
            if not _is_within(txt, root_real):
                continue
            for line in txt.read_text(encoding="utf-8", errors="replace").splitlines():
                match = _TXT_KEY_RE.match(line)
                if match:
                    keys.add(match.group(1))
        for jfile in tdir.glob("*.json"):
            if not _is_within(jfile, root_real):
                continue
            try:
                data = json.loads(jfile.read_text(encoding="utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                keys.update(str(k) for k in data)
    return keys, True


class ModScanner:
    """Scans a Lua mod directory or single file and produces deterministic ScanReports."""

    def scan(self, target: str | Path) -> ScanReport:
        t0 = time.perf_counter()
        target_path = Path(target)
        if not target_path.exists():
            raise FileNotFoundError(f"Scan target not found: {target_path}")

        translation_keys, has_translate_dir = load_translation_keys(target_path)
        lua_files: list[Path] = []
        mod_info_files: list[Path] = []

        if target_path.is_file():
            if target_path.name == "mod.info":
                mod_info_files.append(target_path)
            else:
                lua_files.append(target_path)
        else:
            root_real = target_path.resolve()
            lua_files = sorted(p for p in target_path.rglob("*.lua") if _is_within(p, root_real))
            mod_info_files = sorted(
                p for p in target_path.rglob("mod.info") if _is_within(p, root_real)
            )

        findings: list[Finding] = []
        suppressed_total = 0

        def rel_display(p: Path) -> str:
            if target_path.is_file():
                return p.name
            return p.relative_to(target_path).as_posix()

        for mod_info in mod_info_files:
            findings.extend(analyze_mod_info(mod_info, rel_display(mod_info)))

        for lua_file in lua_files:
            source = lua_file.read_text(encoding="utf-8", errors="replace")
            file_findings, suppressed = analyze_lua_source(
                source,
                rel_display(lua_file),
                translation_keys=translation_keys,
                has_translate_dir=has_translate_dir,
            )
            findings.extend(file_findings)
            suppressed_total += suppressed

        findings.sort(
            key=lambda f: (
                f.file_path,
                f.line,
                f.column,
                _SEVERITY_ORDER[f.severity],
                f.rule_id,
            )
        )
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ScanReport(
            target=str(target_path.as_posix()),
            files_scanned=len(lua_files) + len(mod_info_files),
            lua_files=len(lua_files),
            mod_info_files=len(mod_info_files),
            translation_keys_loaded=len(translation_keys),
            findings=findings,
            suppressed_count=suppressed_total,
            duration_ms=duration_ms,
        )
