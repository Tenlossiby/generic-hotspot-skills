#!/usr/bin/env python3
"""Test 2 & 3: Normalized content schema + WeChat Channels no-auto-association."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json
import tempfile

from core.models import NormalizedContent, ProcessingStatus
from core.normalizer import (
    normalize_article,
    normalize_video_transcript,
    create_pending_video_task,
    human_confirm_association,
    save_normalized,
    load_normalized,
)
from core.platform import identify_platform


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "transcripts")


class TestNormalizedContentSchema:
    """Test that all three platforms produce valid NormalizedContent."""

    def test_article_normalization(self):
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-article-123",
            title="测试文章标题",
            author="测试作者",
            raw_content="这是测试正文内容。包含一些要点。",
            profile_id="test-profile",
            profile_version="1.0.0",
        )

        assert nc.task_id.startswith("ghs-")
        assert nc.platform == "wechat_article"
        assert nc.content_hash
        assert nc.pipeline_version
        assert nc.generated_at
        assert nc.title == "测试文章标题"
        assert nc.author == "测试作者"
        assert nc.raw_content == "这是测试正文内容。包含一些要点。"

    def test_note_normalization(self):
        nc = normalize_article(
            url="https://www.xiaohongshu.com/explore/note456",
            title="小红书笔记",
            author="笔记作者",
            raw_content="笔记正文内容",
            profile_id="test-profile",
            profile_version="1.0.0",
        )

        assert nc.platform == "xiaohongshu"
        assert nc.task_id

    def test_video_transcript_normalization(self):
        fixture = os.path.join(FIXTURE_DIR, "transcript_fixture.json")
        nc = normalize_video_transcript(
            source_url="https://channels.weixin.qq.com/sph/abc123test",
            transcript_path=fixture,
            profile_id="test-profile",
            profile_version="1.0.0",
        )

        assert nc.platform == "wechat_channels"
        assert nc.content_type == "video"
        assert nc.duration_seconds == 330.0
        assert "大家好" in nc.transcript
        assert len(nc.transcript) > 0


class TestNoAutoAssociation:
    """Test that WeChat Channels videos are NOT auto-associated."""

    def test_pending_video_has_correct_status(self):
        nc = create_pending_video_task(
            "https://channels.weixin.qq.com/sph/vid123",
            profile_id="test",
        )
        assert nc.processing_status == ProcessingStatus.PENDING.value

    def test_no_source_url_marks_needs_human(self):
        fixture = os.path.join(FIXTURE_DIR, "transcript_fixture.json")
        nc = normalize_video_transcript(
            source_url="",  # No source URL
            transcript_path=fixture,
        )
        assert nc.processing_status == ProcessingStatus.NEEDS_HUMAN_ASSOCIATION.value

    def test_channels_with_source_url_still_needs_human(self):
        fixture = os.path.join(FIXTURE_DIR, "transcript_fixture.json")
        nc = normalize_video_transcript(
            source_url="https://channels.weixin.qq.com/sph/test",
            transcript_path=fixture,
        )
        # Even with URL, channels videos need human confirmation
        assert nc.processing_status == ProcessingStatus.NEEDS_HUMAN_ASSOCIATION.value

    def test_human_confirmation_updates_status(self):
        nc = create_pending_video_task(
            "https://channels.weixin.qq.com/sph/vid123",
        )
        nc = human_confirm_association(nc, "https://channels.weixin.qq.com/sph/vid123")
        assert nc.processing_status == ProcessingStatus.ASSOCIATED.value


class TestIdempotency:
    """Test that same content produces consistent task_id and hash."""

    def test_same_content_same_hash(self):
        nc1 = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            raw_content="相同的内容",
        )
        nc2 = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            raw_content="相同的内容",
        )
        assert nc1.content_hash == nc2.content_hash
        assert nc1.task_id == nc2.task_id

    def test_different_content_different_hash(self):
        nc1 = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            raw_content="内容A",
        )
        nc2 = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            raw_content="内容B",
        )
        assert nc1.content_hash != nc2.content_hash

    def test_roundtrip_json(self):
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-roundtrip",
            title="Roundtrip Test",
            raw_content="测试序列化反序列化",
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
            save_normalized(nc, f.name)
            temp_path = f.name

        loaded = load_normalized(temp_path)
        assert loaded.task_id == nc.task_id
        assert loaded.content_hash == nc.content_hash
        assert loaded.title == nc.title

        os.unlink(temp_path)


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
