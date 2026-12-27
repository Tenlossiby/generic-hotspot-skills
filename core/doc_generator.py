#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Document generator: produces Markdown and DOCX briefs from NormalizedContent + Suggestion.

Profile-driven: output structure, language, and depth are controlled by the profile.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import NormalizedContent, Suggestion, DestinationPayload, PIPELINE_VERSION, PersonalizationLevel
from .profile import ContextProfile
from .payload import build_payload as create_destination_payload


def _sanitize_filename(name: str, max_len: int = 80) -> str:
    """Clean a string for use as a filename."""
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', '', name).strip().rstrip(".")
    if not name:
        name = "untitled"
    return name[:max_len]


def _trace_lines(content, suggestion):
    return [
        f"任务ID：{content.task_id}",
        f"来源指纹：{content.source_fingerprint}",
        f"内容哈希：{content.content_hash}",
        f"画像快照哈希：{suggestion.profile_snapshot_hash}",
    ]


def generate_markdown(
    content: NormalizedContent,
    suggestion: Suggestion,
    profile: ContextProfile,
    output_path: Optional[str] = None,
) -> str:
    """Generate a Markdown brief.

    Returns the Markdown string (and saves to output_path if provided).
    """
    lines = []
    level = profile.get_personalization_level()

    # ---- Header ----
    lines.append(f"# 热点内容分析")
    lines.append("")
    lines.append(f"> 使用 Context Profile：{profile.profile_id}")
    lines.append(f"> 画像版本：{profile.profile_version}")
    lines.append(f"> 个性化程度：{level.value}")
    lines.extend(f"> {line}" for line in _trace_lines(content, suggestion))
    lines.append(f"> 建议生成时间：{suggestion.generated_at or datetime.now(timezone.utc).isoformat()}")
    lines.append(f"> Pipeline版本：{PIPELINE_VERSION}")

    # Show what info was used
    if suggestion.fields_used:
        lines.append(f"> 本次采用的关键信息：{', '.join(suggestion.fields_used)}")
    if suggestion.fields_missing:
        lines.append(f"> 仍缺少的信息：{', '.join(suggestion.fields_missing[:5])}")
    lines.append("")

    # ---- Content Info ----
    lines.append("## 原始内容")
    lines.append("")
    lines.append(f"- **标题**：{content.title or '（无标题）'}")
    lines.append(f"- **平台**：{content.platform}")
    lines.append(f"- **作者**：{content.author or '（未知）'}")
    if content.published_at:
        lines.append(f"- **发布时间**：{content.published_at}")
    lines.append(f"- **链接**：{content.source_url}")
    if content.key_metrics:
        metrics_str = ", ".join(f"{k}: {v}" for k, v in content.key_metrics.items())
        lines.append(f"- **关键数据**：{metrics_str}")
    lines.append("")

    # ---- Why Relevant ----
    if suggestion.why_relevant:
        lines.append("## 为何值得关注")
        lines.append("")
        lines.append(suggestion.why_relevant)
        lines.append("")

    # ---- Content Analysis ----
    lines.append("## 内容分析")
    lines.append("")

    if suggestion.structure:
        lines.append("### 结构与钩子")
        lines.append("")
        lines.append(suggestion.structure)
        lines.append("")

    if suggestion.key_points:
        lines.append("### 核心要点")
        lines.append("")
        for i, pt in enumerate(suggestion.key_points, 1):
            lines.append(f"{i}. {pt}")
        lines.append("")

    if suggestion.engagement_mechanisms:
        lines.append("### 互动触发机制")
        lines.append("")
        for mech in suggestion.engagement_mechanisms:
            lines.append(f"- {mech}")
        lines.append("")

    # ---- What to Borrow ----
    lines.append("## 可借鉴之处")
    lines.append("")

    if suggestion.borrowable:
        lines.append("### 可借鉴的选题/表达")
        lines.append("")
        for item in suggestion.borrowable:
            lines.append(f"- {item}")
        lines.append("")

    if suggestion.avoid:
        lines.append("### 不应照搬的部分")
        lines.append("")
        for item in suggestion.avoid:
            lines.append(f"- {item}")
        lines.append("")

    if suggestion.risks:
        lines.append("### 潜在风险")
        lines.append("")
        for risk in suggestion.risks:
            lines.append(f"- {risk}")
        lines.append("")

    # ---- Profile Adaptation ----
    lines.append("## 画像适配")
    lines.append("")

    if suggestion.audience_relevance:
        lines.append(f"**受众相关性**：{suggestion.audience_relevance}")
        lines.append("")

    if suggestion.differentiation_angle:
        lines.append(f"**差异化切入**：{suggestion.differentiation_angle}")
        lines.append("")

    if suggestion.actionable_ideas:
        lines.append("### 可执行的行动建议")
        lines.append("")
        for idea in suggestion.actionable_ideas:
            idea_type = idea.get("type", "topic")
            desc = idea.get("description", "")
            type_label = {
                "topic": "选题方向",
                "title": "标题建议",
                "short_video": "短视频切口",
                "series": "系列内容",
            }.get(idea_type, idea_type)
            lines.append(f"- **{type_label}**：{desc}")
        lines.append("")

    # ---- Verification ----
    if suggestion.facts_to_verify:
        lines.append("## 需人工核验")
        lines.append("")
        for fact in suggestion.facts_to_verify:
            lines.append(f"- {fact}")
        lines.append("")

    if suggestion.sensitive_content_flags:
        lines.append("## 敏感内容提醒")
        lines.append("")
        for flag in suggestion.sensitive_content_flags:
            lines.append(f"- {flag}")
        lines.append("")

    # ---- Raw Content (optional) ----
    if profile.output_preferences.get("include_raw_content", True) and content.raw_content:
        lines.append("## 原始正文")
        lines.append("")
        lines.append(content.raw_content[:5000])
        lines.append("")

    if profile.output_preferences.get("include_transcript", True) and content.transcript:
        lines.append("## 逐字稿")
        lines.append("")
        lines.append(content.transcript[:5000])
        lines.append("")

    md_text = "\n".join(lines)

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(md_text)

    return md_text


def generate_docx(
    content: NormalizedContent,
    suggestion: Suggestion,
    profile: ContextProfile,
    output_path: str,
) -> str:
    """Generate a DOCX brief. Returns the output path."""
    try:
        from docx import Document
        from docx.shared import Pt, Inches
        from docx.enum.text import WD_ALIGN_PARAGRAPH
    except ImportError:
        raise ImportError(
            "python-docx is required for DOCX generation. "
            "Install with: pip install python-docx"
        )

    doc = Document()

    # Style
    style = doc.styles["Normal"]
    font = style.font
    font.name = "Arial"
    font.size = Pt(10.5)

    # Title
    title_p = doc.add_heading("热点内容分析", level=0)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Metadata
    meta = doc.add_paragraph()
    meta.add_run(f"使用画像：{profile.profile_id}").italic = True
    doc.add_paragraph(f"画像版本：{profile.profile_version}")
    doc.add_paragraph(f"个性化程度：{suggestion.personalization_level}")
    for line in _trace_lines(content, suggestion):
        doc.add_paragraph(line)
    doc.add_paragraph(f"建议生成时间：{suggestion.generated_at or ''}")
    doc.add_paragraph(f"Pipeline版本：{PIPELINE_VERSION}")
    doc.add_paragraph()

    # Content info
    doc.add_heading("原始内容", level=1)
    info = doc.add_paragraph()
    info.add_run(f"标题：{content.title or '（无）'}\n")
    info.add_run(f"平台：{content.platform}\n")
    info.add_run(f"作者：{content.author or '（未知）'}\n")
    info.add_run(f"链接：{content.source_url}")

    # Sections
    sections = [
        ("为何值得关注", suggestion.why_relevant),
        ("内容结构与钩子", suggestion.structure),
    ]
    for heading, text in sections:
        if text:
            doc.add_heading(heading, level=1)
            doc.add_paragraph(text)

    # Key points as bullet list
    if suggestion.key_points:
        doc.add_heading("核心要点", level=1)
        for pt in suggestion.key_points:
            doc.add_paragraph(pt, style="List Bullet")

    # Borrowable
    if suggestion.borrowable:
        doc.add_heading("可借鉴之处", level=1)
        for item in suggestion.borrowable:
            doc.add_paragraph(item, style="List Bullet")

    if suggestion.avoid:
        doc.add_heading("不应照搬的部分", level=1)
        for item in suggestion.avoid:
            doc.add_paragraph(item, style="List Bullet")

    if suggestion.risks:
        doc.add_heading("潜在风险", level=1)
        for risk in suggestion.risks:
            doc.add_paragraph(risk, style="List Bullet")

    # Profile adaptation
    doc.add_heading("画像适配", level=1)
    if suggestion.audience_relevance:
        p = doc.add_paragraph()
        p.add_run("受众相关性：").bold = True
        p.add_run(suggestion.audience_relevance)

    if suggestion.differentiation_angle:
        p = doc.add_paragraph()
        p.add_run("差异化切入：").bold = True
        p.add_run(suggestion.differentiation_angle)

    if suggestion.actionable_ideas:
        doc.add_heading("可执行的行动建议", level=2)
        for idea in suggestion.actionable_ideas:
            doc.add_paragraph(
                f"[{idea.get('type', '?')}] {idea.get('description', '')}",
                style="List Bullet"
            )

    # Verification
    if suggestion.facts_to_verify:
        doc.add_heading("需人工核验", level=1)
        for fact in suggestion.facts_to_verify:
            doc.add_paragraph(fact, style="List Bullet")

    if suggestion.sensitive_content_flags:
        doc.add_heading("敏感内容提醒", level=1)
        for flag in suggestion.sensitive_content_flags:
            doc.add_paragraph(flag, style="List Bullet")

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    doc.save(output_path)
    return output_path


def generate_brief(
    content: NormalizedContent,
    suggestion: Suggestion,
    profile: ContextProfile,
    output_dir: str,
    filename_base: Optional[str] = None,
) -> Dict[str, str]:
    """Generate both MD and DOCX briefs. Returns dict of paths.

    Returns:
        {"md": path, "docx": path, "payload": payload_dict}
    """
    if filename_base is None:
        title_slug = _sanitize_filename(content.title or content.task_id)
        filename_base = f"hotspot_{title_slug}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    os.makedirs(output_dir, exist_ok=True)

    result = {}

    # Generate MD
    if profile.output_preferences.get("generate_markdown", True):
        md_path = os.path.join(output_dir, f"{filename_base}.md")
        generate_markdown(content, suggestion, profile, output_path=md_path)
        result["md"] = md_path

    # Generate DOCX
    if profile.output_preferences.get("generate_docx", True):
        docx_path = os.path.join(output_dir, f"{filename_base}.docx")
        generate_docx(content, suggestion, profile, output_path=docx_path)
        result["docx"] = docx_path

    # Generate payload
    payload = create_destination_payload(content, suggestion)
    payload_path = os.path.join(output_dir, f"{filename_base}_payload.json")
    with open(payload_path, "w", encoding="utf-8") as f:
        f.write(payload.to_json())
    result["payload"] = payload_path

    return result


def generate_batch_brief(
    items: List[Tuple[NormalizedContent, Suggestion]],
    profile: ContextProfile,
    output_dir: str,
    batch_id: Optional[str] = None,
) -> Dict[str, str]:
    """Generate a batch brief covering multiple content items."""
    if batch_id is None:
        batch_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    os.makedirs(output_dir, exist_ok=True)
    result = {}

    lines = []
    lines.append(f"# 热点内容批量分析")
    lines.append("")
    lines.append(f"> 使用画像：{profile.profile_id}")
    lines.append(f"> 画像版本：{profile.profile_version}")
    lines.append(f"> 生成时间：{datetime.now(timezone.utc).isoformat()}")
    lines.append(f"> 本批 {len(items)} 条内容")
    lines.append("")

    # Overview
    lines.append("## 概览")
    lines.append("")
    titles = "、".join(f"《{nc.title or '?'}》" for nc, _ in items)
    lines.append(f"本批共 {len(items)} 条内容：{titles}")
    lines.append("")

    # Per-item
    lines.append("## 逐条分析")
    lines.append("")
    for i, (nc, sg) in enumerate(items, 1):
        lines.append(f"### {i}. {nc.title or '无标题'}")
        lines.append(f"- 平台：{nc.platform} | 作者：{nc.author or '未知'}")
        lines.append(f"- 链接：{nc.source_url}")
        lines.append("")
        if sg.why_relevant:
            lines.append(f"**为何关注**：{sg.why_relevant}")
        if sg.key_points:
            lines.append("**核心要点**：")
            for pt in sg.key_points:
                lines.append(f"- {pt}")
        if sg.borrowable:
            lines.append("**可借鉴**：")
            for b in sg.borrowable:
                lines.append(f"- {b}")
        lines.append("")

    # Integration
    lines.append("## 整合创作方向")
    lines.append("")
    lines.append("（由Agent综合以上内容提炼1-2个可串起来的创作主题）")
    lines.append("")

    md_path = os.path.join(output_dir, f"hotspot_batch_{batch_id}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    result["md"] = md_path

    # Also generate DOCX for batch
    try:
        from docx import Document
        doc = Document()
        doc.add_heading(f"热点内容批量分析", level=0)
        doc.add_paragraph(f"使用画像：{profile.profile_id}")
        doc.add_paragraph(f"批次：{batch_id}")
        doc.add_paragraph(f"本批 {len(items)} 条内容")

        doc.add_heading("概览", level=1)
        doc.add_paragraph(f"本批共 {len(items)} 条内容。")

        doc.add_heading("逐条分析", level=1)
        for i, (nc, sg) in enumerate(items, 1):
            doc.add_heading(f"{i}. {nc.title or '无标题'}", level=2)
            doc.add_paragraph(f"平台：{nc.platform} | 链接：{nc.source_url}")

        docx_path = os.path.join(output_dir, f"hotspot_batch_{batch_id}.docx")
        doc.save(docx_path)
        result["docx"] = docx_path
    except ImportError:
        pass

    return result
