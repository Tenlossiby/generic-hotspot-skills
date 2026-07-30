#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content normalizer v2.1 — uses source_fingerprint for task dedup.

Key change from v2.0:
- source_fingerprint: stable identity (platform + canonical_url + source_content_id)
  Different empty URLs get different fingerprints. Same URL = same fingerprint.
- content_hash: only computed when actual content is present
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .models import (
    NormalizedContent, ProcessingStatus, Platform, PIPELINE_VERSION,
    compute_source_fingerprint, compute_content_hash, PersonalizationLevel,
)
from .platform import identify_platform, canonicalize_url, extract_content_id


def _compute_and_set(nc: NormalizedContent) -> NormalizedContent:
    """Compute fingerprints and task ID, then stamp."""
    nc.compute_source_fingerprint()
    nc.compute_content_hash()
    nc.generate_task_id()
    nc.stamp()
    return nc


def normalize_article(
    url: str,
    title: str = "",
    author: str = "",
    published_at: str = "",
    raw_content: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    profile_id: str = "",
    profile_version: str = "",
) -> NormalizedContent:
    """Normalize a WeChat article or text-based content."""
    platform = identify_platform(url)
    canonical = canonicalize_url(url)
    content_id = extract_content_id(url, platform) or ""

    nc = NormalizedContent(
        task_id="",
        source_url=url,
        canonical_url=canonical,
        platform=platform.value,
        source_content_id=content_id,
        title=title,
        author=author,
        published_at=published_at,
        raw_content=raw_content,
        content_type="article",
        processing_status=ProcessingStatus.EXTRACTED.value if raw_content else ProcessingStatus.PENDING.value,
        profile_id=profile_id,
        profile_version=profile_version,
        personalization_level=PersonalizationLevel.NONE.value if not profile_id else PersonalizationLevel.EXPLICIT.value,
    )

    if metadata:
        nc.key_metrics = metadata.get("key_metrics", {})
        nc.tags = metadata.get("tags", [])

    return _compute_and_set(nc)


def normalize_note(
    url: str,
    title: str = "",
    author: str = "",
    published_at: str = "",
    raw_content: str = "",
    content_type: str = "note",
    metadata: Optional[Dict[str, Any]] = None,
    profile_id: str = "",
    profile_version: str = "",
) -> NormalizedContent:
    """Normalize a Xiaohongshu note or similar short-form content."""
    platform = identify_platform(url)
    canonical = canonicalize_url(url)
    content_id = extract_content_id(url, platform) or ""

    nc = NormalizedContent(
        task_id="",
        source_url=url,
        canonical_url=canonical,
        platform=platform.value,
        source_content_id=content_id,
        title=title,
        author=author,
        published_at=published_at,
        raw_content=raw_content,
        content_type=content_type,
        processing_status=ProcessingStatus.EXTRACTED.value if raw_content else ProcessingStatus.PENDING.value,
        profile_id=profile_id,
        profile_version=profile_version,
        personalization_level=PersonalizationLevel.NONE.value if not profile_id else PersonalizationLevel.EXPLICIT.value,
    )

    if metadata:
        nc.key_metrics = metadata.get("key_metrics", {})
        nc.tags = metadata.get("tags", [])

    return _compute_and_set(nc)


def normalize_video_transcript(
    source_url: str,
    transcript_path: str,
    title: str = "",
    author: str = "",
    published_at: str = "",
    media_path: str = "",
    duration_seconds: float = 0.0,
    metadata: Optional[Dict[str, Any]] = None,
    profile_id: str = "",
    profile_version: str = "",
) -> NormalizedContent:
    """Normalize a video transcript."""
    platform = identify_platform(source_url) if source_url else Platform.OTHER
    canonical = canonicalize_url(source_url) if source_url else ""
    content_id = extract_content_id(source_url, platform) if source_url else ""

    transcript_text = ""
    tp = Path(transcript_path)
    if tp.exists():
        try:
            with open(tp, "r", encoding="utf-8") as f:
                data = json.load(f)

            if isinstance(data, dict):
                mf = data.get("metadata", {})
                if not title:
                    title = mf.get("title", "")
                if not author:
                    author = mf.get("author", "")
                if not duration_seconds:
                    duration_seconds = data.get("duration_seconds", 0.0)

                segments = data.get("segments", [])
                transcript_text = "\n".join(
                    s.get("text", "") for s in segments
                ) if segments else data.get("full_text", "")
            elif isinstance(data, str):
                transcript_text = data
        except (json.JSONDecodeError, UnicodeDecodeError):
            try:
                with open(tp, "r", encoding="utf-8") as f:
                    transcript_text = f.read()
            except Exception:
                transcript_text = ""

    # Status determination
    if not source_url:
        status = ProcessingStatus.NEEDS_HUMAN_ASSOCIATION.value
    elif platform == Platform.WECHAT_CHANNELS and not transcript_text:
        status = ProcessingStatus.PENDING.value
    elif platform == Platform.WECHAT_CHANNELS:
        status = ProcessingStatus.NEEDS_HUMAN_ASSOCIATION.value
    elif transcript_text:
        status = ProcessingStatus.TRANSCRIBED.value
    else:
        status = ProcessingStatus.FAILED.value

    nc = NormalizedContent(
        task_id="",
        source_url=source_url,
        canonical_url=canonical,
        platform=platform.value,
        source_content_id=content_id or "",
        title=title,
        author=author,
        published_at=published_at,
        transcript=transcript_text,
        media_path=media_path,
        content_type="video",
        duration_seconds=duration_seconds,
        processing_status=status,
        profile_id=profile_id,
        profile_version=profile_version,
        personalization_level=PersonalizationLevel.NONE.value if not profile_id else PersonalizationLevel.EXPLICIT.value,
    )

    if metadata:
        nc.key_metrics = metadata.get("key_metrics", {})
        nc.tags = metadata.get("tags", [])

    return _compute_and_set(nc)


def create_pending_video_task(
    source_url: str,
    profile_id: str = "",
    profile_version: str = "",
) -> NormalizedContent:
    """Create a pending task for a WeChat Channels URL."""
    platform = identify_platform(source_url)
    canonical = canonicalize_url(source_url)
    content_id = extract_content_id(source_url, platform) or ""

    nc = NormalizedContent(
        task_id="",
        source_url=source_url,
        canonical_url=canonical,
        platform=platform.value,
        source_content_id=content_id or "",
        content_type="video",
        processing_status=ProcessingStatus.PENDING.value,
        profile_id=profile_id,
        profile_version=profile_version,
        personalization_level=PersonalizationLevel.NONE.value if not profile_id else PersonalizationLevel.EXPLICIT.value,
    )

    return _compute_and_set(nc)


def create_pending_article_task(
    source_url: str,
    profile_id: str = "",
    profile_version: str = "",
) -> NormalizedContent:
    """Create a pending task for any article/note URL."""
    platform = identify_platform(source_url)
    canonical = canonicalize_url(source_url)
    content_id = extract_content_id(source_url, platform) or ""

    nc = NormalizedContent(
        task_id="",
        source_url=source_url,
        canonical_url=canonical,
        platform=platform.value,
        source_content_id=content_id or "",
        content_type="article",
        processing_status=ProcessingStatus.PENDING.value,
        profile_id=profile_id,
        profile_version=profile_version,
        personalization_level=PersonalizationLevel.NONE.value if not profile_id else PersonalizationLevel.EXPLICIT.value,
    )

    return _compute_and_set(nc)


def load_normalized(path: str) -> NormalizedContent:
    return NormalizedContent.from_json(path)


def save_normalized(nc: NormalizedContent, path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(nc.to_json())
    return path


def human_confirm_association(
    nc: NormalizedContent,
    source_url: str,
) -> NormalizedContent:
    """After human confirms which source URL a downloaded video belongs to."""
    nc.source_url = source_url
    nc.canonical_url = canonicalize_url(source_url)
    nc.platform = identify_platform(source_url).value
    nc.source_content_id = extract_content_id(source_url, identify_platform(source_url)) or ""
    nc.processing_status = ProcessingStatus.ASSOCIATED.value
    # Recompute fingerprint with new URL
    nc.compute_source_fingerprint()
    nc.generate_task_id()
    nc.stamp()
    return nc
