#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified payload builder — single source of truth for Feishu record building.

lander.py delegates to this module. No duplicate build_feishu_records.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .models import DestinationPayload, PIPELINE_VERSION


# Default Feishu field mapping — authoritative
DEFAULT_FIELD_MAPPING = {
    "任务ID": "task_id",
    "来源链接": "source_url",
    "规范化链接": "canonical_url",
    "来源指纹": "source_fingerprint",
    "内容哈希": "content_hash",
    "幂等键": "idempotency_key",
    "画像ID": "profile_id",
    "画像版本": "profile_version",
    "画像快照哈希": "profile_snapshot_hash",
    "Pipeline版本": "pipeline_version",
    "平台": "platform",
    "类型": "content_type",
    "标题": "title",
    "作者": "author",
    "发布时间": "published_at",
    "原始摘要": "raw_summary",
    "逐字稿": "transcript",
    "处理状态": "processing_status",
    "个性化程度": "personalization_level",
    "错误信息": "error_message",
    "生成时间": "generated_at",
}


def build_feishu_records(
    payload: DestinationPayload,
    mapping: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Convert DestinationPayload to Feishu records.

    This is the ONLY function that does this conversion.
    Landers call this, not their own duplicate.
    """
    mapping = mapping or DEFAULT_FIELD_MAPPING
    record = {}
    for feishu_field, attr_name in mapping.items():
        if attr_name == "idempotency_key":
            record[feishu_field] = ""  # filled by lander at write time
        else:
            val = getattr(payload, attr_name, None)
            if val is not None:
                if isinstance(val, (dict, list)):
                    record[feishu_field] = json.dumps(val, ensure_ascii=False)
                elif not isinstance(val, str):
                    record[feishu_field] = str(val)
                else:
                    record[feishu_field] = val
    return [record]


def build_payload(
    content, suggestion
) -> DestinationPayload:
    """Build DestinationPayload from content and suggestion."""
    return DestinationPayload(
        task_id=content.task_id,
        source_url=content.source_url,
        canonical_url=content.canonical_url,
        source_fingerprint=content.source_fingerprint,
        content_hash=content.content_hash,
        profile_id=content.profile_id or getattr(suggestion, 'profile_id', ''),
        profile_version=content.profile_version or getattr(suggestion, 'profile_version', ''),
        pipeline_version=PIPELINE_VERSION,
        profile_snapshot_hash=getattr(suggestion, 'profile_snapshot_hash', ''),
        generated_at=getattr(suggestion, "generated_at", "") or content.generated_at,
        personalization_level=getattr(suggestion, 'personalization_level', 'none'),
        platform=content.platform,
        content_type=content.content_type,
        title=content.title,
        author=content.author,
        published_at=content.published_at,
        raw_summary=content.raw_content[:2000] if content.raw_content else "",
        transcript=content.transcript[:5000] if content.transcript else "",
        key_metrics=content.key_metrics,
        suggestion=suggestion.to_dict() if hasattr(suggestion, 'to_dict') else (suggestion if isinstance(suggestion, dict) else {}),
        processing_status=content.processing_status,
        error_message=content.error_message,
    )
