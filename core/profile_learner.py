#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Profile Learner v2.1.4 — read-only, auditable profile import.

Features:
- Case-insensitive deny-list on path components, not just file names
- Checks all ancestor directories for sensitive dirs
- Matches keyword patterns in filenames (secret, token, credential, etc.)
- Skips .env.*, *.pem, *.key, *.db, config.live.*
- source_file is correctly set per-proposal (actual file that matched)
- Multi-file import produces separate audit entries
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import os
import re
import uuid

READABLE_EXTENSIONS = {".md", ".txt", ".yaml", ".yml", ".json", ".csv"}

# Exact name matches (case-insensitive)
SKIP_EXACT_NAMES = {
    ".env",
}

# Prefix matches (case-insensitive), e.g., ".env." matches ".env.backup"
SKIP_NAME_PREFIXES = [
    ".env.",
    "config.live.",
]

# Extension matches (case-insensitive)
SKIP_EXTENSIONS = {
    ".py", ".pyc", ".pyo", ".sh", ".bash", ".bat", ".ps1",
    ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".java", ".swift",
    ".so", ".dll", ".exe", ".bin", ".wasm",
    ".zip", ".tar", ".gz", ".rar", ".7z",
    ".mp4", ".mp3", ".avi", ".mov", ".wav", ".mkv",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp",
    ".pdf", ".docx", ".xlsx", ".pptx",
    ".db", ".sqlite", ".sqlite3",
    ".pem", ".key", ".pfx", ".p12", ".crt", ".cer",
}

# Directory name keywords to skip (case-insensitive, partial match on path component)
SKIP_DIR_PATTERNS = [
    "private", "node_modules", "__pycache__", ".git",
    ".venv", "venv", "env", ".envs", "cache", "dist", "build",
    "secrets", "secret", "token", "tokens",
    "credential", "credentials", "cookie", "cookies",
    "auth", "session",
]

# Filename keyword patterns to skip (case-insensitive)
SKIP_NAME_KEYWORDS = [
    "secret", "token", "credential", "password", "cookie",
    "auth", "session", "apikey", "api_key", "private_key",
    "access_key", "ssh_key",
]

# Combined list for filename prefix checks
SKIP_NAME_PREFIX_PATTERNS = [
    ".env.",
    "config.live.",
]


class PrivacyGuard:
    """Determines if a file or directory should be skipped for privacy reasons."""

    @staticmethod
    def should_skip_path(path: Path) -> tuple:
        """Check if this path should be skipped. Returns (should_skip, reason)."""
        name = path.name.lower()
        ext = path.suffix.lower()

        # Exact name match
        if name in SKIP_EXACT_NAMES:
            return True, "sensitive_exact_name"

        # Prefix match (e.g., .env.backup)
        for prefix in SKIP_NAME_PREFIX_PATTERNS:
            if name.startswith(prefix):
                return True, f"sensitive_prefix:{prefix}"

        # Extension match
        if ext in SKIP_EXTENSIONS:
            return True, f"non_text_extension:{ext}"

        # Keyword match in filename
        for kw in SKIP_NAME_KEYWORDS:
            if kw in name:
                return True, f"sensitive_keyword:{kw}"

        # Check ALL ancestor directories (not just parent)
        # Split the resolved path and check each component
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path
        for part in resolved.parts:
            part_lower = part.lower()
            for pattern in SKIP_DIR_PATTERNS:
                if pattern in part_lower:
                    return True, f"sensitive_directory_component:{pattern}"

        return False, ""

    @staticmethod
    def should_skip_dir(dir_path: Path) -> tuple:
        """Check if an entire directory should be skipped."""
        name = dir_path.name.lower()
        for pattern in SKIP_DIR_PATTERNS:
            if pattern in name:
                return True, f"sensitive_directory:{pattern}"
        return False, ""


@dataclass
class CandidateProposal:
    field: str
    value: Any
    confidence: float
    evidence: str
    source_file: str
    rationale: str = ""


@dataclass
class ProfileCandidate:
    candidate_id: str
    status: str = "pending_review"
    created_at: str = ""
    sources: List[Dict[str, str]] = field(default_factory=list)
    proposals: List[CandidateProposal] = field(default_factory=list)
    profile_data: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["proposals"] = [asdict(p) for p in self.proposals]
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProfileCandidate":
        proposals = [CandidateProposal(**p) for p in data.get("proposals", [])]
        return cls(
            candidate_id=data.get("candidate_id", ""),
            status=data.get("status", "pending_review"),
            created_at=data.get("created_at", ""),
            sources=data.get("sources", []),
            proposals=proposals,
            profile_data=data.get("profile_data", {}),
        )


class ProfileLearner:
    """Read-only profile import from files with privacy guard."""

    def __init__(self):
        self._read_files: List[str] = []
        self._skipped_files: List[tuple] = []

    def learn_from_paths(self, paths: List[str]) -> ProfileCandidate:
        candidate = ProfileCandidate(
            candidate_id=f"candidate-{uuid.uuid4().hex[:12]}",
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        # Track per-file text for accurate source_file attribution
        file_texts: List[tuple] = []  # (path_str, text_content)

        for path_str in paths:
            p = Path(path_str)
            if not p.exists():
                continue

            kind = "directory" if p.is_dir() else self._detect_kind(p)
            candidate.sources.append({"path": str(p), "kind": kind})

            if p.is_dir():
                should_skip_dir, reason = PrivacyGuard.should_skip_dir(p)
                if should_skip_dir:
                    self._skipped_files.append((str(p), reason))
                    continue
                dir_texts = self._read_directory(p)
                file_texts.extend(dir_texts)
            elif p.is_file():
                text = self._read_file(p, record_skipped=True)
                if text:
                    file_texts.append((str(p), text))

        if not file_texts:
            return candidate

        # Extract proposals with per-file attribution
        candidate.proposals = self._extract_proposals(file_texts)
        candidate.profile_data = self._build_profile_data(candidate.proposals)

        return candidate

    def _detect_kind(self, path: Path) -> str:
        name = path.name.lower()
        if "skill" in name:
            return "skill_definition"
        if "strategy" in name or "workflow" in name:
            return "workflow_document"
        if "profile" in name or "persona" in name:
            return "profile_document"
        if "content" in name:
            return "content_strategy"
        if "style" in name:
            return "style_guide"
        return "unknown"

    def _read_file(self, path: Path, record_skipped: bool = True) -> str:
        """Read a single file. Returns content or empty string."""
        should_skip, reason = PrivacyGuard.should_skip_path(path)
        if should_skip:
            if record_skipped:
                self._skipped_files.append((str(path), reason))
            return ""

        ext = path.suffix.lower()
        if ext not in READABLE_EXTENSIONS:
            if record_skipped:
                self._skipped_files.append((str(path), f"non_readable:{ext}"))
            return ""

        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            self._read_files.append(str(path))
            return content
        except Exception:
            if record_skipped:
                self._skipped_files.append((str(path), "read_error"))
            return ""

    def _read_directory(self, dir_path: Path) -> List[tuple]:
        """Read all readable files in a directory. Returns [(path, text), ...]."""
        results = []

        # For Skill directories, only read SKILL.md (not execute scripts)
        skill_md = dir_path / "SKILL.md"
        if skill_md.exists() and skill_md.is_file():
            text = self._read_file(skill_md)
            if text:
                results.append((str(skill_md), text))

        # Read references/ text files
        refs_dir = dir_path / "references"
        if refs_dir.exists() and refs_dir.is_dir():
            should_skip, _ = PrivacyGuard.should_skip_dir(refs_dir)
            if not should_skip:
                for f in sorted(refs_dir.iterdir()):
                    if f.is_file():
                        text = self._read_file(f)
                        if text:
                            results.append((str(f), text))

        # Read root text files (not SKILL.md which was already read)
        for f in sorted(dir_path.iterdir()):
            if f.is_file() and f.name != "SKILL.md":
                text = self._read_file(f)
                if text:
                    results.append((str(f), text))

        return results

    def _extract_proposals(
        self, file_texts: List[tuple]
    ) -> List[CandidateProposal]:
        """Extract profile proposals with correct source_file per match."""
        proposals = []

        for path_str, text in file_texts:
            proposals.extend(self._extract_from_single_file(text, path_str))

        # Deduplicate by field
        seen_fields = set()
        unique = []
        for p in proposals:
            if p.field not in seen_fields:
                seen_fields.add(p.field)
                unique.append(p)
        return unique

    def _extract_from_single_file(
        self, text: str, source_file: str
    ) -> List[CandidateProposal]:
        """Extract proposals from a single file's text."""
        proposals = []

        # Audience patterns
        audience_patterns = [
            (r'(?:目标|核心)(?:受众|用户|读者|客户)[：:是为]\s*(.+?)(?:\n|$)', 0.75),
            (r'(?:写给|面向|针对)\s*(.+?)(?:的|，|。|\n)', 0.70),
            (r'audience[：:=]\s*(.+?)(?:\n|$)', 0.80),
        ]
        for pattern, conf in audience_patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                proposals.append(CandidateProposal(
                    field="audience.primary",
                    value=m.group(1).strip()[:200],
                    confidence=conf,
                    evidence=m.group(0)[:300],
                    source_file=source_file,
                    rationale="从文本中提取的受众描述",
                ))
                break

        # Industry
        industry_patterns = [
            (r'(?:行业|领域|赛道)[：:是为]\s*(.+?)(?:\n|$)', 0.75),
            (r'industry[：:=]\s*(.+?)(?:\n|$)', 0.80),
        ]
        for pattern, conf in industry_patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                proposals.append(CandidateProposal(
                    field="industry",
                    value=m.group(1).strip()[:100],
                    confidence=conf,
                    evidence=m.group(0)[:300],
                    source_file=source_file,
                    rationale="从文本中提取的行业信息",
                ))
                break

        # Tone/Style
        tone_patterns = [
            (r'(?:语调|语气|风格)[：:是为]\s*(.+?)(?:\n|$)', 0.70),
            (r'(?:tone|style)[：:=]\s*(.+?)(?:\n|$)', 0.75),
        ]
        tones_found = []
        for pattern, conf in tone_patterns:
            for m in re.finditer(pattern, text, re.IGNORECASE):
                tones_found.append(m.group(1).strip())
        if tones_found:
            proposals.append(CandidateProposal(
                field="style.tone",
                value=", ".join(tones_found[:3])[:200],
                confidence=0.70,
                evidence=tones_found[0][:200],
                source_file=source_file,
                rationale="从文本中提取的语调/风格",
            ))

        # Boundaries
        boundary_patterns = [
            (r'(?:禁区|禁止|不允许|不要|避免|不能)[：:是为]?\s*(.+?)(?:\n|。|$)', 0.65),
        ]
        bounds_found = []
        for pattern, conf in boundary_patterns:
            for m in re.finditer(pattern, text, re.IGNORECASE):
                bounds_found.append(m.group(1).strip()[:100])
        if bounds_found:
            proposals.append(CandidateProposal(
                field="boundaries.no_go_zones",
                value=bounds_found[:5],
                confidence=0.65,
                evidence="\n".join(bounds_found[:3])[:300],
                source_file=source_file,
                rationale="从文本中提取的内容边界",
            ))

        # Topics
        topic_patterns = [
            (r'(?:选题|主题|话题|内容方向)[：:是为]?\s*(.+?)(?:\n|$)', 0.70),
        ]
        for pattern, conf in topic_patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                raw = m.group(1).replace("、", ",").replace("；", ",")
                topics = [t.strip() for t in raw.split(",") if t.strip()][:10]
                if topics:
                    proposals.append(CandidateProposal(
                        field="topics_of_interest",
                        value=topics,
                        confidence=conf,
                        evidence=m.group(0)[:300],
                        source_file=source_file,
                        rationale="从文本中提取的关注主题",
                    ))
                break

        # Persona
        persona_patterns = [
            (r'(?:我是|我的角色是|我是一名|我作为)\s*(.+?)(?:，|。|\n|$)', 0.60),
        ]
        for pattern, conf in persona_patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                proposals.append(CandidateProposal(
                    field="persona.role",
                    value=m.group(1).strip()[:100],
                    confidence=conf,
                    evidence=m.group(0)[:300],
                    source_file=source_file,
                    rationale="从文本中提取的个人角色",
                ))
                break

        return proposals

    def _build_profile_data(self, proposals: List[CandidateProposal]) -> Dict[str, Any]:
        data: Dict[str, Any] = {}
        for prop in proposals:
            parts = prop.field.split(".")
            current = data
            for part in parts[:-1]:
                if part not in current:
                    current[part] = {}
                current = current[part]
            current[parts[-1]] = prop.value
        return data

    def get_audit_log(self) -> str:
        lines = []
        lines.append("=== 导入审计日志 ===")
        lines.append(f"时间：{datetime.now(timezone.utc).isoformat()}")
        lines.append("")
        lines.append(f"已读取文件：{len(self._read_files)}")
        for f in self._read_files:
            lines.append(f"  + {f}")
        lines.append("")
        lines.append(f"已跳过文件：{len(self._skipped_files)}")
        for f, reason in self._skipped_files:
            lines.append(f"  - {f} ({reason})")
        return "\n".join(lines)


def accept_candidate(
    candidate: ProfileCandidate,
    target_profile: "ContextProfile",
    confirmed_fields: Optional[List[str]] = None,
) -> "ContextProfile":
    """Accept a profile candidate into a persistent profile.

    ONLY call this from `profile accept` — not from `process --learn-from`.
    This is the ONLY path that sets accepted_learning.
    """
    from .profile import ContextProfile

    for prop in candidate.proposals:
        if confirmed_fields and prop.field not in confirmed_fields:
            continue

        parts = prop.field.split(".")
        if parts[0] == "persona":
            target_profile.persona = target_profile.persona or {}
            target_profile.persona[parts[1]] = prop.value
        elif parts[0] == "audience":
            target_profile.audience = target_profile.audience or {}
            target_profile.audience[parts[1]] = prop.value
        elif parts[0] == "style":
            target_profile.style = target_profile.style or {}
            target_profile.style[parts[1]] = prop.value
        elif parts[0] == "boundaries":
            target_profile.boundaries = target_profile.boundaries or {}
            target_profile.boundaries[parts[1]] = prop.value
        elif parts[0] == "topics_of_interest":
            target_profile.topics_of_interest = prop.value if isinstance(prop.value, list) else [prop.value]
        elif parts[0] == "industry":
            target_profile.industry = prop.value
        else:
            target_profile.custom[prop.field] = prop.value

        target_profile.field_sources[prop.field] = "accepted_learning"

    target_profile.learned_context.append({
        "candidate_id": candidate.candidate_id,
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "accepted_fields": confirmed_fields or [p.field for p in candidate.proposals],
        "source_paths": [s.get("path", "") for s in candidate.sources],
    })

    return target_profile


def apply_session_learning(candidate: ProfileCandidate, profile: "ContextProfile") -> "ContextProfile":
    """Apply candidate data as SESSION-ONLY overlay. Does NOT mark accepted_learning.

    Use this from `process --learn-from` — not accept_candidate.
    """
    profile.set_session_learning(candidate)
    return profile
