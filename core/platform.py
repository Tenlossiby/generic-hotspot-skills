#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""URL platform identification and canonical URL generation.

Detects the source platform from a URL and produces a canonical form
for deduplication and tracking.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple
from urllib.parse import urlparse, parse_qs, urlunparse

from .models import Platform

# ---- Platform recognition patterns ----
PLATFORM_PATTERNS = {
    Platform.WECHAT_ARTICLE: [
        r"mp\.weixin\.qq\.com/s",
        r"mp\.weixin\.qq\.com/mp/",
    ],
    Platform.WECHAT_CHANNELS: [
        r"channels\.weixin\.qq\.com",
        r"weixin\.qq\.com/sph",
        r"weixin\.qq\.com/feed",
        r"weixin\.qq\.com/video",
    ],
    Platform.XIAOHONGSHU: [
        r"xiaohongshu\.com",
        r"xhslink\.com",
    ],
    Platform.DOUYIN: [
        r"douyin\.com",
        r"v\.douyin\.com",
    ],
    Platform.BILIBILI: [
        r"bilibili\.com/video",
        r"b23\.tv",
    ],
    Platform.YOUTUBE: [
        r"youtube\.com/watch",
        r"youtu\.be/",
    ],
}

# ---- Dedup key extractors per platform ----
WECHAT_ARTICLE_KEY_PATTERN = re.compile(r"/s/([A-Za-z0-9_\-]+)")
WECHAT_CHANNELS_KEY_PATTERN = re.compile(r"(?:sph|feed|video|webview)/([A-Za-z0-9_\-]+)")
XHS_KEY_PATTERN = re.compile(r"(?:explore|discovery|item)/([A-Za-z0-9]+)")
DOUYIN_KEY_PATTERN = re.compile(r"(?:video|note)/(\d+)")
BILIBILI_KEY_PATTERN = re.compile(r"/(?:video/|)(BV[A-Za-z0-9]+|[Aa]v\d+)")


def identify_platform(url: str) -> Platform:
    """Identify the platform from a URL.

    Returns Platform.OTHER if unrecognized.

    >>> identify_platform("https://mp.weixin.qq.com/s/abc123")
    <Platform.WECHAT_ARTICLE: 'wechat_article'>
    >>> identify_platform("https://channels.weixin.qq.com/sph/abc")
    <Platform.WECHAT_CHANNELS: 'wechat_channels'>
    >>> identify_platform("not-a-url")
    <Platform.OTHER: 'other'>
    """
    if not url or not isinstance(url, str):
        return Platform.OTHER

    url_lower = url.lower().strip()

    for platform, patterns in PLATFORM_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, url_lower):
                return platform

    return Platform.OTHER


def canonicalize_url(url: str) -> str:
    """Generate a canonical form of the URL for deduplication.

    Strips tracking parameters and normalizes the URL.
    """
    if not url:
        return ""

    url = url.strip()
    parsed = urlparse(url)

    # Strip common tracking params
    tracking_params = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "fbclid", "gclid", "ref", "source", "tracking",
        "share_id", "s_uid", "s_eid", "from", "isappinstalled",
        "scene", "clicktime", "enterid", "sessionid",
    }

    query_params = parse_qs(parsed.query, keep_blank_values=False)
    cleaned_params = {
        k: v for k, v in query_params.items()
        if k.lower() not in tracking_params
    }

    # Rebuild without tracking params, preserving essential ones
    cleaned_query = "&".join(
        f"{k}={v[0]}" for k, v in sorted(cleaned_params.items())
    )

    canonical = urlunparse((
        parsed.scheme or "https",
        parsed.netloc,
        parsed.path,
        parsed.params,
        cleaned_query,
        ""  # no fragment
    ))

    return canonical


def extract_content_id(url: str, platform: Platform) -> Optional[str]:
    """Extract the platform-specific content ID from a URL.

    Returns None if no ID can be extracted.
    """
    if not url:
        return None

    patterns = {
        Platform.WECHAT_ARTICLE: WECHAT_ARTICLE_KEY_PATTERN,
        Platform.WECHAT_CHANNELS: WECHAT_CHANNELS_KEY_PATTERN,
        Platform.XIAOHONGSHU: XHS_KEY_PATTERN,
        Platform.DOUYIN: DOUYIN_KEY_PATTERN,
        Platform.BILIBILI: BILIBILI_KEY_PATTERN,
    }

    pattern = patterns.get(platform)
    if pattern:
        m = pattern.search(url)
        if m:
            return m.group(1)

    return None


def is_video_platform(platform: Platform) -> bool:
    """Check if a platform primarily hosts video content."""
    return platform in (
        Platform.WECHAT_CHANNELS,
        Platform.DOUYIN,
        Platform.BILIBILI,
        Platform.YOUTUBE,
    )


def diagnose_url(url: str) -> Tuple[Platform, str, Optional[str]]:
    """Full URL diagnosis: platform, canonical URL, and content ID.

    Returns (platform, canonical_url, content_id).
    """
    platform = identify_platform(url)
    canonical = canonicalize_url(url)
    content_id = extract_content_id(url, platform)
    return platform, canonical, content_id
