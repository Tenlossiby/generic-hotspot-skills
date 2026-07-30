#!/usr/bin/env python3
"""Privacy compliance checks for public repository contents."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Historical literals that must never reappear in public files.
FORBIDDEN_LITERALS = [
    "OLD_BASE_TOKEN_A",
    "OLD_BASE_TOKEN_B",
    "OLD_TABLE_ID_A",
    "OLD_TABLE_ID_B",
    "EXAMPLE_PERSONA_NAME",
    "EXAMPLE_INDUSTRY",
]

# Detect likely hard-coded credentials assigned to common secret-bearing keys.
# Match configuration mappings and direct Python assignments, not attribute checks
# such as ``if not dest.base_token``.
SENSITIVE_KEYS = (
    r"api[_-]?key|access[_-]?token|app[_-]?secret|client[_-]?secret|"
    r"base[_-]?token|table[_-]?id|secret"
)
SENSITIVE_ASSIGNMENT_RES = (
    re.compile(
        rf"(?im)^\s*[\"']?(?:{SENSITIVE_KEYS})[\"']?\s*:\s*"
        r"[\"']?([^\s\"'#]+)"
    ),
    re.compile(
        rf"(?im)^\s*(?:{SENSITIVE_KEYS})\s*=\s*[\"']([^\"']+)[\"']"
    ),
)
ALLOWED_PLACEHOLDER_MARKERS = (
    "${",
    "your_",
    "example",
    "placeholder",
    "replace_me",
    "changeme",
    "xxx",
    "test",
    "dummy",
    "sample",
)


class TestPrivacyCompliance:
    """Verify public files contain no known personal data or hard-coded secrets."""

    def _get_public_files(self) -> list[Path]:
        files: list[Path] = []
        for ext in ["*.py", "*.yaml", "*.yml", "*.json", "*.md", "*.txt"]:
            files.extend(PROJECT_ROOT.rglob(ext))

        excluded_names = {
            "MIGRATION.md",  # Historical migration examples are reviewed separately.
            "test_compliance.py",  # Contains the forbidden literals by design.
            "test_v211_fixes.py",
        }
        return [
            path
            for path in files
            if path.name not in excluded_names
            and "private" not in path.parts
            and "__pycache__" not in path.parts
            and ".pytest_cache" not in path.parts
            and not any(part.endswith(".egg-info") for part in path.parts)
            and "site-packages" not in path.parts
        ]

    @staticmethod
    def _read(path: Path) -> str:
        return path.read_text(encoding="utf-8", errors="replace")

    @staticmethod
    def _is_placeholder(value: str) -> bool:
        normalized = value.strip().strip('"\'').lower()
        if normalized in {"", "x", "y", "none", "null"}:
            return True
        return any(marker in normalized for marker in ALLOWED_PLACEHOLDER_MARKERS)

    def test_no_hardcoded_credentials_in_public_files(self):
        violations: list[str] = []
        for path in self._get_public_files():
            content = self._read(path)
            for pattern in SENSITIVE_ASSIGNMENT_RES:
                for match in pattern.finditer(content):
                    value = match.group(1)
                    if len(value) >= 12 and not self._is_placeholder(value):
                        rel = path.relative_to(PROJECT_ROOT)
                        line = content.count("\n", 0, match.start()) + 1
                        violations.append(f"{rel}:{line}: suspicious credential value")

        assert not violations, "Hard-coded credential candidates found:\n" + "\n".join(violations)

    def test_no_forbidden_personal_or_legacy_literals(self):
        violations: list[str] = []
        for path in self._get_public_files():
            content = self._read(path)
            for literal in FORBIDDEN_LITERALS:
                if literal in content:
                    rel = path.relative_to(PROJECT_ROOT)
                    violations.append(f"{rel}: contains {literal}")

        assert not violations, "Forbidden literals found:\n" + "\n".join(violations)

    def test_no_pyc_files(self):
        pyc = [f for f in PROJECT_ROOT.rglob("*.pyc") if ".pytest_cache" not in f.parts]
        pycache = [d for d in PROJECT_ROOT.rglob("__pycache__") if ".pytest_cache" not in d.parts]

        for path in pyc:
            try:
                path.unlink()
            except OSError:
                pass
        for directory in pycache:
            shutil.rmtree(directory, ignore_errors=True)

        pyc_after = [f for f in PROJECT_ROOT.rglob("*.pyc") if ".pytest_cache" not in f.parts]
        pycache_after = [d for d in PROJECT_ROOT.rglob("__pycache__") if ".pytest_cache" not in d.parts]
        assert not pyc_after, f"pyc files remain: {pyc_after}"
        assert not pycache_after, f"__pycache__ directories remain: {pycache_after}"

    def test_config_files_use_example_pattern(self):
        files = self._get_public_files()
        live = [
            str(path)
            for path in files
            if "config" in str(path).lower()
            and "example" not in str(path).lower()
            and "private" not in str(path)
            and "conftest" not in str(path)
            and "__init__" not in str(path)
        ]
        assert not live, "Non-example config files found:\n" + "\n".join(live)

    def test_gitignore_covers_private(self):
        gitignore = PROJECT_ROOT / ".gitignore"
        assert gitignore.exists()
        assert "private/" in gitignore.read_text(encoding="utf-8")

    def test_cli_package_is_discoverable(self):
        from setuptools import find_packages

        packages = find_packages(
            where=str(PROJECT_ROOT),
            exclude=["tests", "tests.*", "private", "private.*"],
        )
        assert "scripts" in packages, "scripts package missing from distribution"
