#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified data models for generic-hotspot-skills v2.1.

Key v2.1 changes:
- source_fingerprint: stable task dedup (platform + canonical_url + source_content_id)
- content_hash: content version tracking (raw_content + transcript)
- Tasks dedup by source_fingerprint, NOT content_hash (fixes empty URL collision)
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import hashlib
import json
import uuid

PIPELINE_VERSION = "2.1.4"


class Platform(str, Enum):
    WECHAT_ARTICLE = "wechat_article"
    XIAOHONGSHU = "xiaohongshu"
    WECHAT_CHANNELS = "wechat_channels"
    DOUYIN = "douyin"
    BILIBILI = "bilibili"
    YOUTUBE = "youtube"
    OTHER = "other"


class ProcessingStatus(str, Enum):
    PENDING = "pending"
    EXTRACTING = "extracting"
    EXTRACTED = "extracted"
    NEEDS_HUMAN_ASSOCIATION = "needs_human_association"
    ASSOCIATED = "associated"
    TRANSCRIBING = "transcribing"
    TRANSCRIBED = "transcribed"
    ANALYZING = "analyzing"
    FINALIZED = "finalized"
    LANDED = "landed"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class PersonalizationLevel(str, Enum):
    NONE = "none"
    PARTIAL = "partial"
    LEARNED = "learned"
    EXPLICIT = "explicit"


def compute_source_fingerprint(platform: str, canonical_url: str, source_content_id: str = "") -> str:
    """Compute stable source fingerprint for task deduplication.

    Based on platform + canonical_url + source_content_id.
    Different empty URLs will get different fingerprints (no collision).
    Same URL will always get same fingerprint.
    """
    parts = [platform, canonical_url or "", source_content_id or ""]
    base = "|".join(p for p in parts if p)
    if not base.strip("|"):
        base = f"no-source-{uuid.uuid4().hex[:12]}"
    return f"sfp-{hashlib.sha256(base.encode()).hexdigest()[:16]}"


def compute_content_hash(raw_content: str = "", transcript: str = "") -> str:
    """Compute content hash for version tracking.

    Based on actual extracted content (raw_content + transcript).
    Returns empty hash for placeholder tasks (no content yet).
    Different from source_fingerprint — two tasks for the same URL
    with different content versions will have same fingerprint but different hash.
    """
    payload = (raw_content or "") + (transcript or "")
    if not payload.strip():
        return ""  # Empty for placeholder tasks with no content yet
    return f"ch-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


@dataclass
class Evidence:
    """A piece of evidence from the source content."""
    type: str
    content: str
    source_location: str = ""
    needs_verification: bool = False


@dataclass
class NormalizedContent:
    """The universal intermediate format for all content sources.

    v2.1: Two separate identifiers:
    - source_fingerprint: stable task identity (platform + canonical_url + source_content_id)
    - content_hash: content version (raw_content + transcript)
    """
    task_id: str
    source_url: str
    canonical_url: str
    platform: str
    source_fingerprint: str = ""
    source_content_id: str = ""
    title: str = ""
    author: str = ""
    published_at: str = ""
    captured_at: str = ""
    raw_content: str = ""
    transcript: str = ""
    media_path: str = ""
    content_hash: str = ""
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    processing_status: str = ProcessingStatus.PENDING.value
    profile_id: str = ""
    profile_version: str = ""
    pipeline_version: str = PIPELINE_VERSION
    generated_at: str = ""

    key_metrics: Dict[str, Any] = field(default_factory=dict)
    content_type: str = ""
    duration_seconds: float = 0.0
    tags: List[str] = field(default_factory=list)
    error_message: str = ""

    # v2.1: personalization level
    personalization_level: str = PersonalizationLevel.NONE.value

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NormalizedContent":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        # Ensure source_fingerprint for backwards compat
        if not filtered.get("source_fingerprint"):
            filtered["source_fingerprint"] = compute_source_fingerprint(
                filtered.get("platform", ""),
                filtered.get("canonical_url", ""),
                filtered.get("source_content_id", ""),
            )
        return cls(**filtered)

    @classmethod
    def from_json(cls, path: str) -> "NormalizedContent":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    def compute_content_hash(self) -> str:
        """Compute content hash from actual extracted content."""
        self.content_hash = compute_content_hash(self.raw_content, self.transcript)
        return self.content_hash

    def compute_source_fingerprint(self) -> str:
        """Compute source fingerprint for task dedup."""
        self.source_fingerprint = compute_source_fingerprint(
            self.platform, self.canonical_url, self.source_content_id
        )
        return self.source_fingerprint

    def generate_task_id(self) -> str:
        """Generate stable task ID from source_fingerprint."""
        if not self.source_fingerprint:
            self.compute_source_fingerprint()
        self.task_id = f"ghs-{self.source_fingerprint[4:]}"
        return self.task_id

    def stamp(self) -> None:
        """Set generated_at and compute fingerprints."""
        self.generated_at = datetime.now(timezone.utc).isoformat()
        if not self.source_fingerprint:
            self.compute_source_fingerprint()
        self.compute_content_hash()
        if not self.task_id:
            self.generate_task_id()
        if not self.captured_at:
            self.captured_at = self.generated_at


@dataclass
class Suggestion:
    """Profile-driven suggestion for a piece of hotspot content."""
    task_id: str
    source_url: str
    source_fingerprint: str = ""
    content_hash: str = ""
    profile_id: str = ""
    profile_version: str = ""
    pipeline_version: str = PIPELINE_VERSION
    generated_at: str = ""
    personalization_level: str = PersonalizationLevel.NONE.value
    profile_snapshot_hash: str = ""

    why_relevant: str = ""
    structure: str = ""
    key_points: List[str] = field(default_factory=list)
    engagement_mechanisms: List[str] = field(default_factory=list)
    borrowable: List[str] = field(default_factory=list)
    avoid: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)

    audience_relevance: str = ""
    differentiation_angle: str = ""
    actionable_ideas: List[Dict[str, str]] = field(default_factory=list)

    facts_to_verify: List[str] = field(default_factory=list)
    sensitive_content_flags: List[str] = field(default_factory=list)

    # v2.1: what fields drove this suggestion, what's missing
    profile_questions: List[str] = field(default_factory=list)
    fields_used: List[str] = field(default_factory=list)
    fields_missing: List[str] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Suggestion":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def stamp(self) -> None:
        if not self.generated_at:
            self.generated_at = datetime.now(timezone.utc).isoformat()

    def is_empty_suggestion(self) -> bool:
        """Check if this is a placeholder/empty suggestion."""
        text = self.why_relevant.strip()
        return not text or text.startswith(("（待", "待生成", "待分析"))


@dataclass
class DestinationPayload:
    """Unified payload for writing to any destination."""
    task_id: str
    source_url: str
    canonical_url: str = ""
    source_fingerprint: str = ""
    content_hash: str = ""
    profile_id: str = ""
    profile_version: str = ""
    pipeline_version: str = PIPELINE_VERSION
    generated_at: str = ""
    personalization_level: str = PersonalizationLevel.NONE.value

    platform: str = ""
    content_type: str = ""
    title: str = ""
    author: str = ""
    published_at: str = ""
    raw_summary: str = ""
    transcript: str = ""
    key_metrics: Dict[str, Any] = field(default_factory=dict)
    suggestion: Dict[str, Any] = field(default_factory=dict)
    processing_status: str = ""
    error_message: str = ""
    profile_snapshot_hash: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if d.get("suggestion"):
            d["suggestion_text"] = json.dumps(d["suggestion"], ensure_ascii=False)
        if d.get("key_metrics"):
            d["key_metrics_text"] = json.dumps(d["key_metrics"], ensure_ascii=False)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def idempotency_key(self) -> str:
        """Return idempotency key: source_fingerprint + content_hash."""
        parts = [self.source_fingerprint or "", self.content_hash or ""]
        base = "|".join(p for p in parts if p)
        if not base:
            base = f"no-key-{uuid.uuid4().hex[:8]}"
        return f"ik-{hashlib.sha256(base.encode()).hexdigest()[:16]}"

    def stamp(self) -> None:
        if not self.generated_at:
            self.generated_at = datetime.now(timezone.utc).isoformat()


@dataclass
class LandLedgerEntry:
    """Persistent record of a Feishu landing operation."""
    idempotency_key: str
    destination_name: str
    status: str  # "written", "exported", "failed"
    written_at: str = ""
    record_ids: List[str] = field(default_factory=list)
    error_message: str = ""
    retry_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LandLedgerEntry":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})
