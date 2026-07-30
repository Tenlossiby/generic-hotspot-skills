#!/usr/bin/env python3
"""Test 8 & 9: Document generation + E2E simulation."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json
import tempfile
from datetime import datetime

from core.models import NormalizedContent, Suggestion, ProcessingStatus, PIPELINE_VERSION
from core.normalizer import normalize_article, normalize_video_transcript
from core.profile import ContextProfile, load_profile
from core.suggest import create_empty_suggestion
from core.doc_generator import (
    generate_markdown,
    generate_brief,
    generate_docx,
    create_destination_payload,
    generate_batch_brief,
)


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


class TestDocumentGeneration:
    """Test Markdown and DOCX generation."""

    def test_markdown_generation(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-doc",
            title="测试文档标题",
            raw_content="这是测试正文",
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )
        sg = create_empty_suggestion(nc, profile)

        md = generate_markdown(nc, sg, profile)
        assert "测试文档标题" in md
        assert "test-profile-a" in md
        assert PIPELINE_VERSION in md

    def test_markdown_saved_to_file(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-file",
            title="文件测试",
            raw_content="正文",
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )
        sg = create_empty_suggestion(nc, profile)

        with tempfile.TemporaryDirectory() as tmpdir:
            md_path = os.path.join(tmpdir, "test.md")
            generate_markdown(nc, sg, profile, output_path=md_path)
            assert os.path.exists(md_path)
            with open(md_path, "r", encoding="utf-8") as f:
                content = f.read()
            assert "文件测试" in content

    def test_docx_generation(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-docx",
            title="DOCX测试",
            raw_content="正文内容",
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )
        sg = create_empty_suggestion(nc, profile)

        with tempfile.TemporaryDirectory() as tmpdir:
            docx_path = os.path.join(tmpdir, "test.docx")
            generate_docx(nc, sg, profile, output_path=docx_path)
            assert os.path.exists(docx_path)
            assert os.path.getsize(docx_path) > 0

    def test_generate_brief_produces_all_outputs(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-brief",
            title="简报测试",
            raw_content="正文",
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )
        sg = create_empty_suggestion(nc, profile)

        with tempfile.TemporaryDirectory() as tmpdir:
            result = generate_brief(nc, sg, profile, tmpdir, "test_brief_output")
            assert "md" in result
            assert "docx" in result
            assert "payload" in result
            assert os.path.exists(result["md"])
            assert os.path.exists(result["docx"])
            assert os.path.exists(result["payload"])

    def test_payload_contains_tracking_fields(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-payload",
            title="Payload测试",
            raw_content="正文",
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )
        sg = create_empty_suggestion(nc, profile)

        payload = create_destination_payload(nc, sg)
        d = payload.to_dict()

        assert d["task_id"] == nc.task_id
        assert d["content_hash"] == nc.content_hash
        assert d["profile_id"] == profile.profile_id
        assert d["profile_version"] == "1.0.0"
        assert d["pipeline_version"] == PIPELINE_VERSION
        assert d["generated_at"]
        assert d["source_url"]

    def test_batch_brief(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))

        items = []
        for i in range(3):
            nc = normalize_article(
                url=f"https://mp.weixin.qq.com/s/item{i}",
                title=f"测试条目{i}",
                raw_content=f"内容{i}",
                profile_id=profile.profile_id,
                profile_version=profile.profile_version,
            )
            sg = create_empty_suggestion(nc, profile)
            items.append((nc, sg))

        with tempfile.TemporaryDirectory() as tmpdir:
            result = generate_batch_brief(items, profile, tmpdir, "batch01")
            assert "md" in result
            assert os.path.exists(result["md"])


class TestE2ESimulation:
    """End-to-end simulation: transcript → normalize → suggest → docs → payload."""

    def test_full_pipeline_with_fixture(self):
        """Simulate full pipeline with transcript fixture."""
        fixture = os.path.join(FIXTURE_DIR, "transcripts", "transcript_fixture.json")
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))

        # Step 1: Normalize transcript
        nc = normalize_video_transcript(
            source_url="https://channels.weixin.qq.com/sph/abc123test",
            transcript_path=fixture,
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
        )

        assert nc.task_id
        assert nc.platform == "wechat_channels"
        assert len(nc.transcript) > 0

        # Step 2: Generate suggestion
        sg = create_empty_suggestion(nc, profile)
        assert sg.task_id == nc.task_id
        assert sg.profile_id == profile.profile_id

        # Step 3: Generate documents
        with tempfile.TemporaryDirectory() as tmpdir:
            result = generate_brief(nc, sg, profile, tmpdir)
            assert "md" in result
            assert "docx" in result
            assert "payload" in result

            # Verify MD content
            with open(result["md"], "r", encoding="utf-8") as f:
                md = f.read()
            assert "测试视频" in md
            assert profile.profile_id in md

            # Verify payload
            with open(result["payload"], "r", encoding="utf-8") as f:
                payload_data = json.load(f)
            assert payload_data["task_id"] == nc.task_id
            assert payload_data["content_hash"] == nc.content_hash


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
