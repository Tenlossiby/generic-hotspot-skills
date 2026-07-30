#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Context Profile v2.1.4 — flexible, progressive profile for hotspot content processing.

Key features:
- session_overlay: --context and --learn-from create session-only overlay
  that affects suggest_prompt_context() but does NOT write to persistent profile
- suggest_prompt_context() now reads session_overlay for context_text and learned_proposals
- is_empty() checks session_overlay too
- get_personalization_level() considers session_overlay
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import json
import os
import uuid

from .models import PersonalizationLevel

CONTEXT_PROFILE_VERSION = "2.1.4"


@dataclass
class ContextProfile:
    """Flexible, progressive content profile.

    All fields are optional. The system works with whatever is provided.

    session_overlay: Temporary context for this command only.
    - context_text: from --context
    - learned_proposals: from --learn-from (session-only, not accepted)
    - imported_candidates: candidate IDs used this session
    - field_sources: where each field came from ("session_context", "session_inference")
    NEVER saved to persistent profile file.
    """
    profile_id: str = ""
    profile_version: str = CONTEXT_PROFILE_VERSION
    profile_name: str = ""
    description: str = ""

    business_goal: str = ""
    industry: str = ""

    persona: Dict[str, Any] = field(default_factory=dict)
    audience: Dict[str, Any] = field(default_factory=dict)
    content_strategy: Dict[str, Any] = field(default_factory=dict)
    style: Dict[str, Any] = field(default_factory=dict)
    boundaries: Dict[str, Any] = field(default_factory=dict)

    topics_of_interest: List[str] = field(default_factory=list)
    competitor_accounts: List[str] = field(default_factory=list)
    differentiation: str = ""

    output_preferences: Dict[str, Any] = field(default_factory=dict)

    learned_context: List[Dict[str, Any]] = field(default_factory=list)
    field_sources: Dict[str, str] = field(default_factory=dict)

    # Session-only overlay (NEVER persisted to profile file)
    session_overlay: Dict[str, Any] = field(default_factory=dict)

    # Deprecated: kept for compat, merged into session_overlay
    session_inferences: Dict[str, Any] = field(default_factory=dict)

    custom: Dict[str, Any] = field(default_factory=dict)

    # ---- session overlay helpers ----

    def has_session_context(self) -> bool:
        so = self.session_overlay
        return bool(
            so.get("context_text")
            or so.get("learned_proposals")
            or so.get("imported_candidates")
        )

    def set_session_context(self, context_text: str) -> None:
        so = self.session_overlay
        so["context_text"] = context_text
        so["context_text_source"] = "session_context"
        if "field_sources" not in so:
            so["field_sources"] = {}
        so["field_sources"]["session_context"] = "session_context"

    def set_session_learning(self, candidate: Any) -> None:
        """Record --learn-from result as session-only overlay."""
        from .profile_learner import ProfileCandidate
        so = self.session_overlay
        if "imported_candidates" not in so:
            so["imported_candidates"] = []
        so["imported_candidates"].append({
            "candidate_id": candidate.candidate_id,
            "used_for_this_run": True,
            "persisted": False,
            "status": "session_only",
            "proposal_count": len(candidate.proposals),
        })
        if "learned_proposals" not in so:
            so["learned_proposals"] = []
        for p in candidate.proposals:
            so["learned_proposals"].append({
                "field": p.field,
                "value": p.value,
                "confidence": p.confidence,
                "evidence": p.evidence[:200],
                "source_file": p.source_file,
            })
        if "field_sources" not in so:
            so["field_sources"] = {}
        for p in candidate.proposals:
            so["field_sources"][p.field] = "session_inference"

    def get_effective_audience(self) -> str:
        """Get audience, preferring session_overlay context_text as supplement."""
        base = self.audience.get("primary", "")
        ctx = self.session_overlay.get("context_text", "")
        if ctx and base:
            return f"{base}（补充信息：{ctx[:100]}）"
        return ctx or base

    # ---- core methods ----

    def is_empty(self) -> bool:
        """Check if this profile has any meaningful content, including session overlay."""
        meaningful_fields = [
            self.business_goal, self.industry,
            self.persona, self.audience, self.content_strategy,
            self.style, self.boundaries, self.topics_of_interest,
            self.competitor_accounts, self.differentiation,
            self.learned_context,
        ]
        has_persistent = any(
            v for v in meaningful_fields
            if v and v not in ({}, [], "", None)
        )
        return not has_persistent and not self.has_session_context()

    def get_personalization_level(self) -> PersonalizationLevel:
        """Determine how much context is available."""
        has_session = self.has_session_context()
        if self.is_empty() and not has_session:
            return PersonalizationLevel.NONE

        has_explicit = any([
            self.profile_name,
            self.business_goal,
            self.industry,
            self.persona.get("name"),
            self.audience.get("primary"),
            self.differentiation,
        ])

        if has_session and has_explicit and self.learned_context:
            return PersonalizationLevel.LEARNED
        elif has_session or has_explicit:
            return PersonalizationLevel.EXPLICIT
        else:
            return PersonalizationLevel.PARTIAL

    def get_fields_used(self) -> List[str]:
        fields = []
        mapping = [
            ("profile_name", self.profile_name),
            ("business_goal", self.business_goal),
            ("industry", self.industry),
            ("persona.name", self.persona.get("name", "")),
            ("persona.role", self.persona.get("role", "")),
            ("persona.tone", self.persona.get("tone", "")),
            ("audience.primary", self.get_effective_audience()),
            ("audience.pain_points", self.audience.get("pain_points", [])),
            ("audience.desires", self.audience.get("desires", [])),
            ("style.tone", self.style.get("tone", "")),
            ("style.language", self.style.get("language", "")),
            ("boundaries.no_go_zones", self.boundaries.get("no_go_zones", [])),
            ("topics_of_interest", self.topics_of_interest),
            ("differentiation", self.differentiation),
        ]
        # Also add session_overlay fields
        so = self.session_overlay
        if so.get("context_text"):
            fields.append("session_context")
        for p in so.get("learned_proposals", []):
            fields.append(f"session:{p['field']}")

        for name, val in mapping:
            if val and val not in ("", [], {}):
                fields.append(name)
        return fields

    def get_fields_missing(self) -> List[str]:
        so = self.session_overlay
        has_session_audience = bool(so.get("context_text"))
        has_session_industry = any(
            p.get("field") == "industry"
            for p in so.get("learned_proposals", [])
        )
        return [
            name for name, val in [
                ("business_goal", self.business_goal),
                ("industry", self.industry if not has_session_industry else "session"),
                ("persona.name", self.persona.get("name", "")),
                ("persona.role", self.persona.get("role", "")),
                ("audience.primary", self.audience.get("primary", "") if not has_session_audience else "session"),
                ("differentiation", self.differentiation),
            ] if not val or val in ("", [], {})
        ]

    def get_assumptions(self) -> List[str]:
        assumptions = []
        if not self.industry and not any(
            p.get("field") == "industry"
            for p in self.session_overlay.get("learned_proposals", [])
        ):
            assumptions.append("无行业信息 → 建议为通用方向")
        if not self.audience.get("primary") and not self.session_overlay.get("context_text"):
            assumptions.append("无具体受众 → 建议面向通用受众")
        if not self.differentiation:
            assumptions.append("无差异化定位 → 建议侧重通用适配")
        return assumptions

    def validate(self) -> List[str]:
        issues = []
        if not self.profile_id:
            issues.append("WARNING: profile_id 为空，将自动生成匿名ID")
        return issues

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContextProfile":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        if "persona" in filtered and isinstance(filtered["persona"], dict):
            legacy_name = filtered["persona"].get("name", "")
            if legacy_name and not filtered.get("profile_name"):
                filtered["profile_name"] = legacy_name
        # Ensure session_overlay exists
        if "session_overlay" not in filtered:
            filtered["session_overlay"] = {}
        # Migrate old session_inferences
        if filtered.get("session_inferences"):
            si = filtered["session_inferences"]
            so = filtered["session_overlay"]
            if "context_text" not in so and si.get("context_string"):
                so["context_text"] = si["context_string"]
            if "learned_proposals" not in so and si.get("learned_proposals"):
                so["learned_proposals"] = si["learned_proposals"]
            if "imported_candidates" not in so and si.get("learned_candidate_id"):
                so["imported_candidates"] = [{
                    "candidate_id": si["learned_candidate_id"],
                    "used_for_this_run": True,
                    "persisted": False,
                    "status": "session_only",
                }]
            filtered["session_overlay"] = so
        return cls(**filtered)

    @classmethod
    def from_yaml(cls, path: str) -> "ContextProfile":
        import yaml
        if not os.path.exists(path):
            raise FileNotFoundError(f"Profile file not found: {path}")
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return cls.from_dict(raw)

    @classmethod
    def empty(cls) -> "ContextProfile":
        return cls(profile_id=f"anon-{uuid.uuid4().hex[:12]}")

    @classmethod
    def from_context_string(cls, context_text: str) -> "ContextProfile":
        profile = cls.empty()
        stripped = context_text.strip()
        if stripped.startswith("{"):
            try:
                data = json.loads(stripped)
                return cls.from_dict(data)
            except json.JSONDecodeError:
                pass
        profile.set_session_context(context_text)
        profile.profile_version = CONTEXT_PROFILE_VERSION
        return profile

    def suggest_prompt_context(self) -> str:
        """Generate prompt context for the LLM, including session overlay."""
        lines = []

        level = self.get_personalization_level()
        lines.append(f"## Context Profile")
        lines.append(f"- 画像ID: {self.profile_id}")
        lines.append(f"- 个性化程度: {level.value}")

        # ---- Session overlay (takes priority in display) ----
        so = self.session_overlay
        if so.get("context_text"):
            lines.append(f"- 会话上下文: {so['context_text'][:300]}")
            lines.append(f"  （来源: session_context，本次会话有效）")

        if so.get("learned_proposals"):
            lines.append(f"- 导入临时使用: {len(so['learned_proposals'])} 条")
            for p in so["learned_proposals"]:
                lines.append(f"  - {p['field']}: {str(p['value'])[:100]} (置信度: {p['confidence']})")
            lines.append(f"  （来源: session_inference，未持久化，本次会话有效）")

        if so.get("imported_candidates"):
            for c in so.get("imported_candidates", []):
                lines.append(f"- 临时导入候选: {c['candidate_id']} (状态: {c['status']})")

        if level == PersonalizationLevel.NONE and not self.has_session_context():
            lines.append("")
            lines.append("> 当前无画像信息。请进行通用内容分析。")
            lines.append("> 在建议中列出'若补充这些信息，分析可以更精准'的问题。")
            return "\n".join(lines)

        # ---- Persistent profile fields ----
        if self.industry:
            lines.append(f"- 行业: {self.industry}")
        if self.business_goal:
            lines.append(f"- 业务目标: {self.business_goal}")

        persona_info = []
        if self.persona.get("name"):
            persona_info.append(self.persona["name"])
        if self.persona.get("role"):
            persona_info.append(self.persona["role"])
        if persona_info:
            lines.append(f"- 人设: {', '.join(persona_info)}")

        effective_audience = self.get_effective_audience()
        if effective_audience:
            lines.append(f"- 目标受众: {effective_audience}")
        if self.audience.get("pain_points"):
            lines.append(f"- 受众痛点: {', '.join(self.audience['pain_points'][:5])}")

        if self.style.get("tone"):
            lines.append(f"- 语调: {self.style['tone']}")
        if self.style.get("language"):
            lines.append(f"- 语言: {self.style['language']}")

        if self.boundaries.get("no_go_zones"):
            lines.append(f"- 禁区: {', '.join(self.boundaries['no_go_zones'][:5])}")

        if self.topics_of_interest:
            lines.append(f"- 关注主题: {', '.join(self.topics_of_interest[:10])}")

        if self.differentiation:
            lines.append(f"- 差异化定位: {self.differentiation}")

        missing = self.get_fields_missing()
        if missing:
            lines.append(f"- 仍缺少: {', '.join(missing[:5])}")
        assumptions = self.get_assumptions()
        if assumptions:
            lines.append(f"- 假设: {chr(10).join(assumptions)}")

        return "\n".join(lines)

    def save(self, path: str) -> str:
        """Save profile to YAML. Session overlay is NOT persisted."""
        import yaml
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        data = self.to_dict()
        # Strip session_overlay before saving
        data.pop("session_overlay", None)
        data.pop("session_inferences", None)
        data = {k: v for k, v in data.items()
                if v not in (None, "", [], {}, set()) or k in ("profile_id", "profile_version")}
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        return path


def load_profile(path: Optional[str] = None) -> ContextProfile:
    if not path or not os.path.exists(path):
        return ContextProfile.empty()
    try:
        return ContextProfile.from_yaml(path)
    except Exception as e:
        raise ValueError(f"Failed to load profile from {path}: {e}") from e
