#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Profile-driven suggestion generation v2.1.

Supports all personalization levels:
- NONE: generic analysis with "what info would help" questions
- PARTIAL: uses available fields only
- LEARNED/EXPLICIT: full profile-driven analysis
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Any, Optional

from .models import NormalizedContent, Suggestion, PIPELINE_VERSION, PersonalizationLevel
from .profile import ContextProfile


def build_suggest_prompt(
    content: NormalizedContent,
    profile: ContextProfile,
) -> str:
    """Build the prompt for the Agent to generate profile-driven suggestions.

    Adapts the prompt based on personalization level.
    """
    profile_context = profile.suggest_prompt_context()
    level = profile.get_personalization_level()

    content_text = content.raw_content or content.transcript or ""
    if len(content_text) > 8000:
        content_text = content_text[:8000] + "\n\n[...内容过长，已截断...]"

    # ---- Output structure by level ----
    if level == PersonalizationLevel.NONE:
        output_schema = _no_profile_schema()
        instructions = _no_profile_instructions()
    elif level == PersonalizationLevel.PARTIAL:
        output_schema = _partial_profile_schema()
        instructions = _partial_profile_instructions(profile)
    else:
        output_schema = _full_profile_schema()
        instructions = _full_profile_instructions(profile)

    prompt = f"""# 热点内容建议生成

{profile_context}

## 任务
{instructions}

## 原始内容
- 标题: {content.title or '（无标题）'}
- 平台: {content.platform}
- 作者: {content.author or '（未知）'}
- 发布日期: {content.published_at or '（未知）'}
- 内容类型: {content.content_type or '（未知）'}

### 内容正文/逐字稿
```
{content_text}
```

## 输出要求
请严格按照以下结构输出 JSON 格式建议。不要添加额外解释。仅输出下列业务字段，任务标识、来源、哈希、版本和时间由本地程序填写。

{output_schema}

## 重要约束
1. 只能基于原文内容分析，不得编造不存在的事实、数据或观点
2. 明确标注哪些判断来自假设（因画像信息不足）
3. 如有不确定的信息，在 facts_to_verify 中标明
4. 不要把缺失的画像字段当成事实

## 元数据
- 画像ID: {profile.profile_id}
- 画像版本: {profile.profile_version}
- 个性化程度: {level.value}
- Pipeline版本: {PIPELINE_VERSION}
"""

    return prompt


def _no_profile_schema() -> str:
    return '''```json
{
  "why_relevant": "为什么这条内容具有普遍关注价值",
  "structure": "原内容的结构分析：开头钩子、论点展开方式、互动触发机制",
  "key_points": ["实际讲了哪些要点1", "要点2"],
  "engagement_mechanisms": ["驱动互动的机制1", "机制2"],
  "borrowable": ["可以借鉴的选题方向或表达方式"],
  "avoid": ["不应照搬的内容或表达"],
  "risks": ["如果借鉴可能的风险"],
  "audience_relevance": "这条内容适合什么样的目标受众",
  "differentiation_angle": "从不同角度切入这个话题的可能性",
  "actionable_ideas": [
    {"type": "topic|title|short_video|series", "description": "具体建议描述"}
  ],
  "profile_questions": ["若补充XX信息分析可更精准1", "问题2"],
  "facts_to_verify": ["需要人工核验的事实"],
  "sensitive_content_flags": ["敏感表述"]
}
```'''

def _no_profile_instructions() -> str:
    return """进行通用热点分析。
明确标注"个性化程度：低"。
在 profile_questions 中列出几条"若补充这些信息，可以让建议更贴合你"的方向性问题。"""


def _partial_profile_schema() -> str:
    return '''```json
{
  "why_relevant": "为什么这条内容值得关注（结合已有画像信息）",
  "structure": "内容结构分析",
  "key_points": ["要点1", "要点2"],
  "engagement_mechanisms": ["互动机制"],
  "borrowable": ["可借鉴方向"],
  "avoid": ["不应照搬"],
  "risks": ["风险"],
  "audience_relevance": "与已有受众信息的匹配度",
  "differentiation_angle": "基于已有定位的切入建议",
  "actionable_ideas": [
    {"type": "topic|title|short_video|series", "description": "建议"}
  ],
  "assumptions": ["因缺少XX信息所做的假设"],
  "profile_questions": ["若补充XX信息分析可更精准"],
  "facts_to_verify": ["待核验事实"],
  "sensitive_content_flags": ["敏感表述"]
}
```'''

def _partial_profile_instructions(profile: ContextProfile) -> str:
    missing = profile.get_fields_missing()
    missing_str = "、".join(missing[:5]) if missing else "无"
    return f"""只依据已有画像信息定制建议。
在 assumptions 中明确列出哪些判断来自假设。
当前缺少信息：{missing_str}"""


def _full_profile_schema() -> str:
    return '''```json
{
  "why_relevant": "为什么值得关注（结合画像精准分析）",
  "structure": "内容结构、钩子、论点、互动机制",
  "key_points": ["要点1", "要点2"],
  "engagement_mechanisms": ["互动机制"],
  "borrowable": ["可借鉴的表达或选题"],
  "avoid": ["不应照搬的内容"],
  "risks": ["潜在风险"],
  "audience_relevance": "对画像目标受众的相关性",
  "differentiation_angle": "与该IP差异化定位的结合方式",
  "actionable_ideas": [
    {"type": "topic|title|short_video|series", "description": "可执行的建议"}
  ],
  "facts_to_verify": ["待核验事实"],
  "sensitive_content_flags": ["敏感表述"]
}
```'''

def _full_profile_instructions(profile: ContextProfile) -> str:
    return """基于完整画像进行深度分析。
考虑画像中的受众、风格、差异化定位和内容禁区。
生成可执行、具体的内容行动建议。"""


def parse_llm_output(
    llm_response: str,
    content: NormalizedContent,
    profile: ContextProfile,
) -> Suggestion:
    """Parse LLM output into a structured Suggestion object."""
    import json
    import re

    json_str = llm_response.strip()
    m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', json_str, re.DOTALL)
    if m:
        json_str = m.group(1).strip()

    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        data = {
            "why_relevant": llm_response[:500],
            "structure": "",
            "key_points": [],
            "engagement_mechanisms": [],
            "borrowable": [],
            "avoid": [],
            "risks": [],
            "audience_relevance": "",
            "differentiation_angle": "",
            "actionable_ideas": [],
            "assumptions": [],
            "profile_questions": [],
            "facts_to_verify": [],
            "sensitive_content_flags": [],
        }
    import json

    level = profile.get_personalization_level()

    suggestion = Suggestion(
        task_id=content.task_id,
        source_url=content.source_url,
        source_fingerprint=content.source_fingerprint,
        content_hash=content.content_hash,
        profile_id=profile.profile_id,
        profile_version=profile.profile_version,
        pipeline_version=PIPELINE_VERSION,
        generated_at=datetime.now(timezone.utc).isoformat(),
        personalization_level=level.value,
        why_relevant=data.get("why_relevant", ""),
        structure=data.get("structure", ""),
        key_points=data.get("key_points", []),
        engagement_mechanisms=data.get("engagement_mechanisms", []),
        borrowable=data.get("borrowable", []),
        avoid=data.get("avoid", []),
        risks=data.get("risks", []),
        audience_relevance=data.get("audience_relevance", ""),
        differentiation_angle=data.get("differentiation_angle", ""),
        actionable_ideas=data.get("actionable_ideas", []),
        facts_to_verify=data.get("facts_to_verify", []),
        sensitive_content_flags=data.get("sensitive_content_flags", []),
        fields_used=profile.get_fields_used(),
        fields_missing=profile.get_fields_missing(),
        assumptions=data.get("assumptions", profile.get_assumptions()),
    )

    return suggestion


def create_empty_suggestion(
    content: NormalizedContent,
    profile: ContextProfile,
) -> Suggestion:
    """Create an empty suggestion placeholder."""
    level = profile.get_personalization_level()
    return Suggestion(
        task_id=content.task_id,
        source_url=content.source_url,
        source_fingerprint=content.source_fingerprint,
        content_hash=content.content_hash,
        profile_id=profile.profile_id,
        profile_version=profile.profile_version,
        generated_at=datetime.now(timezone.utc).isoformat(),
        personalization_level=level.value,
        why_relevant="（待Agent基于画像生成）",
        structure="（待分析）",
        fields_used=profile.get_fields_used(),
        fields_missing=profile.get_fields_missing(),
        assumptions=profile.get_assumptions(),
    )
