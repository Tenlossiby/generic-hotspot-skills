#!/usr/bin/env python3
"""Test 1: URL platform identification."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.platform import (
    identify_platform,
    canonicalize_url,
    extract_content_id,
    diagnose_url,
    is_video_platform,
)
from core.models import Platform


class TestPlatformIdentification:
    """Test URL platform detection."""

    def test_wechat_article(self):
        assert identify_platform("https://mp.weixin.qq.com/s/abc123def") == Platform.WECHAT_ARTICLE
        assert identify_platform("http://mp.weixin.qq.com/s/test-id") == Platform.WECHAT_ARTICLE

    def test_wechat_channels(self):
        assert identify_platform("https://channels.weixin.qq.com/sph/abc123") == Platform.WECHAT_CHANNELS
        assert identify_platform("https://weixin.qq.com/sph/test") == Platform.WECHAT_CHANNELS
        assert identify_platform("https://channels.weixin.qq.com/feed/test") == Platform.WECHAT_CHANNELS

    def test_xiaohongshu(self):
        assert identify_platform("https://www.xiaohongshu.com/explore/abc123") == Platform.XIAOHONGSHU
        assert identify_platform("https://xhslink.com/test") == Platform.XIAOHONGSHU

    def test_douyin(self):
        assert identify_platform("https://www.douyin.com/video/123456") == Platform.DOUYIN
        assert identify_platform("https://v.douyin.com/test/") == Platform.DOUYIN

    def test_other_platform(self):
        assert identify_platform("https://example.com/article") == Platform.OTHER
        assert identify_platform("not-a-url") == Platform.OTHER
        assert identify_platform("") == Platform.OTHER

    def test_canonicalize_strips_tracking(self):
        url = "https://mp.weixin.qq.com/s/abc?utm_source=test&ref=tracker&key=value"
        canonical = canonicalize_url(url)
        assert "utm_source" not in canonical
        assert "ref" not in canonical
        assert "key=value" in canonical  # Essential param preserved

    def test_extract_content_id_wechat_article(self):
        cid = extract_content_id("https://mp.weixin.qq.com/s/abc123def", Platform.WECHAT_ARTICLE)
        assert cid == "abc123def"

    def test_extract_content_id_channels(self):
        cid = extract_content_id("https://channels.weixin.qq.com/sph/myVideoId", Platform.WECHAT_CHANNELS)
        assert cid == "myVideoId"

    def test_extract_content_id_xhs(self):
        cid = extract_content_id("https://www.xiaohongshu.com/explore/note123", Platform.XIAOHONGSHU)
        assert cid == "note123"

    def test_is_video_platform(self):
        assert is_video_platform(Platform.WECHAT_CHANNELS)
        assert is_video_platform(Platform.DOUYIN)
        assert not is_video_platform(Platform.WECHAT_ARTICLE)
        assert not is_video_platform(Platform.XIAOHONGSHU)

    def test_diagnose_url(self):
        platform, canonical, content_id = diagnose_url("https://mp.weixin.qq.com/s/test-id")
        assert platform == Platform.WECHAT_ARTICLE
        assert "mp.weixin.qq.com/s/test-id" in canonical
        assert content_id == "test-id"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
