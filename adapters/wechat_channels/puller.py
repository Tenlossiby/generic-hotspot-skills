#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WeChat Channels adapter: human-assisted video download workflow.

CRITICAL: This adapter does NOT automate downloading. It provides:
1. Task planning for WeChat Channels share links
2. Human hand-off instructions for manual download
3. File archival, deduplication, and stability checking
4. Local ASR transcription (when faster-whisper is installed)

The user MUST manually play videos in a logged-in WeChat PC client.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# ---- Constants ----
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".m4v", ".ts"}
MAX_FILENAME_LENGTH = 200
ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')

CHANNELS_SHARE_PATTERN = re.compile(
    r"https?://(?:channels\.weixin\.qq\.com|weixin\.qq\.com)/"
    r"(?:sph|feed|video|webview)/\S+"
)

STATUS_PENDING = "pending"
STATUS_DOWNLOADING = "downloading"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_NEEDS_HUMAN = "needs_human"


def _safe_filename(name: str) -> str:
    cleaned = ILLEGAL_FILENAME_CHARS.sub("_", name).strip().rstrip(". ")
    return cleaned[:MAX_FILENAME_LENGTH] or "unnamed"


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while chunk := f.read(8192):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def _normalize_link(link: str) -> str:
    link = link.strip().rstrip(".,;:!?，。；：！?")
    return link


def _link_dedup_key(link: str) -> str:
    normalized = _normalize_link(link)
    m = re.search(r"(sph|feed|video|webview)/([A-Za-z0-9_\-]+)", normalized)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def is_channels_url(url: str) -> bool:
    """Check if URL is a valid WeChat Channels share link."""
    return bool(CHANNELS_SHARE_PATTERN.search(url)) if url else False


def generate_human_instructions(urls: List[str], download_dir: str) -> str:
    """Generate step-by-step instructions for manual video download."""
    lines = [
        "=== 视频号手动下载指引 ===",
        "",
        "系统无法自动下载视频号视频。请按以下步骤手动操作：",
        "",
        "前提条件：",
        "1. 确保微信PC版已登录",
        "2. 确保下载器已启动并配置正确",
        "",
        "操作步骤：",
    ]

    for i, url in enumerate(urls, 1):
        lines.append(f"  {i}. 在微信中打开链接：{url}")
        lines.append(f"     播放视频完整播放一次")
        lines.append(f"     下载器应自动捕获视频到 {download_dir}")

    lines.append("")
    lines.append(f"完成后运行：python scripts/hotspot.py process-transcript \\")
    lines.append(f"  --transcript <transcript_path> \\")
    lines.append(f"  --source-url <对应链接> \\")
    lines.append(f"  --profile <profile_path>")
    lines.append("")
    lines.append("注意：如果下载了多个视频，请逐一确认每个文件对应哪个链接，")
    lines.append("不要假设下载顺序等于链接顺序。")

    return "\n".join(lines)


class WeChatChannelsPuller:
    """Manages the WeChat Channels video download workflow.

    Responsibilities:
    - Task planning from share links
    - Directory monitoring for file stability
    - File archival and deduplication
    - Manifest generation

    Does NOT:
    - Automate downloading
    - Bypass WeChat access controls
    - Auto-associate files with links
    """

    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._known_file_hashes: Set[str] = set()

    def plan(self, urls: List[str]) -> List[Dict[str, Any]]:
        """Create task queue from share links."""
        valid_urls = [u for u in urls if is_channels_url(u)]
        invalid_urls = [u for u in urls if not is_channels_url(u)]

        tasks = []
        seen_keys = set()

        for url in valid_urls:
            dk = _link_dedup_key(url)
            if dk in seen_keys:
                continue
            seen_keys.add(dk)

            tasks.append({
                "task_id": f"wcp-{dk}",
                "source_link": url,
                "normalized_link": _normalize_link(url),
                "dedup_key": dk,
                "status": STATUS_PENDING,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "local_path": "",
                "title": "",
                "error": "",
            })

        # Mark invalid URLs
        for url in invalid_urls:
            tasks.append({
                "task_id": f"wcp-invalid-{uuid.uuid4().hex[:8]}",
                "source_link": url,
                "status": STATUS_NEEDS_HUMAN,
                "error": "Not a recognised WeChat Channels URL",
            })

        return tasks

    def ingest_directory(
        self,
        download_dir: str,
        copy_mode: bool = True,
    ) -> List[Dict[str, Any]]:
        """Scan a download directory and archive video files.

        Files are archived to output_dir/media/unknown/YYYY-MM-DD/.
        They are NOT auto-associated with any plan task.

        Returns list of ingested file records.
        """
        dd = Path(download_dir)
        if not dd.exists():
            return []

        video_files = sorted(
            [f for f in dd.iterdir()
             if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS and not f.name.startswith(".")],
            key=lambda f: f.stat().st_mtime, reverse=True
        )

        results = []
        for vf in video_files:
            # Check stability
            if not self._file_stable(vf):
                continue

            # Dedup by hash
            fh = _file_hash(vf)
            if fh in self._known_file_hashes:
                continue

            # Archive
            dest_dir = self.output_dir / "media" / "unknown" / datetime.now().strftime("%Y-%m-%d")
            dest_dir.mkdir(parents=True, exist_ok=True)

            safe_name = _safe_filename(vf.name)
            dest = dest_dir / safe_name

            # Handle name collision
            counter = 1
            stem, ext = os.path.splitext(safe_name)
            while dest.exists():
                dest = dest_dir / f"{stem}_{counter}{ext}"
                counter += 1

            try:
                if copy_mode:
                    shutil.copy2(vf, dest)
                else:
                    shutil.move(str(vf), str(dest))
            except OSError as e:
                results.append({
                    "status": "error",
                    "file": vf.name,
                    "error": str(e),
                })
                continue

            self._known_file_hashes.add(fh)

            try:
                st = dest.stat()
                size = st.st_size
            except OSError:
                size = 0

            results.append({
                "task_id": f"wcp-file-{uuid.uuid4().hex[:12]}",
                "status": STATUS_DONE,
                "original_filename": vf.name,
                "local_path": str(dest),
                "file_size_bytes": size,
                "file_hash": fh,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })

        return results

    def _file_stable(self, path: Path, interval: float = 2.0, checks: int = 2) -> bool:
        """Check if file size has stabilized."""
        if not path.exists():
            return False
        prev_size = -1
        for _ in range(checks):
            if not path.exists():
                return False
            try:
                cur = path.stat().st_size
            except OSError:
                return False
            if cur == 0:
                time.sleep(interval)
                continue
            if cur == prev_size:
                return True
            prev_size = cur
            time.sleep(interval)
        return False

    def write_manifest(self, tasks: List[Dict[str, Any]]) -> str:
        """Write a manifest CSV+JSON. Returns manifest directory path."""
        manifest_dir = self.output_dir / "manifests"
        manifest_dir.mkdir(parents=True, exist_ok=True)

        ts = datetime.now().strftime("%Y%m%d-%H%M%S")

        # JSON manifest
        json_path = manifest_dir / f"manifest_{ts}.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"tasks": tasks, "generated_at": datetime.now(timezone.utc).isoformat()},
                      f, ensure_ascii=False, indent=2)

        # Also copy as latest
        shutil.copy2(json_path, manifest_dir / "manifest.json")

        return str(manifest_dir)
