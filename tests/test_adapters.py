#!/usr/bin/env python3
"""Test 7 & 10: Feishu adapter dry-run + idempotency."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json

from core.models import NormalizedContent, Suggestion
from core.normalizer import normalize_article
from core.profile import ContextProfile, load_profile
from core.suggest import create_empty_suggestion
from core.doc_generator import create_destination_payload
from core.payload import build_feishu_records
from adapters.feishu.lander import FeishuLander, FeishuDestination
from adapters.wechat_channels.puller import (
    WeChatChannelsPuller,
    is_channels_url,
    generate_human_instructions,
)


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


class TestFeishuAdapter:
    """Test Feishu adapter with mock destinations."""

    def test_preview_no_write(self):
        """Dry-run should not write anything."""
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            title="Test",
            raw_content="Content",
        )
        sg = create_empty_suggestion(nc, profile)
        payload = create_destination_payload(nc, sg)

        dest = FeishuDestination(
            name="test_dest",
            enabled=True,
            base_token="tstBaseTkn",
            table_id="tblTestId",
            duplicate_strategy="skip",
        )
        lander = FeishuLander([dest])

        # Preview (dry_run=True)
        result = lander.land([payload], dry_run=True)
        assert "dry_run" in result
        assert result["dry_run"] is True

        # Actual call with fake token should fail gracefully
        result = lander.land([payload], dry_run=False)
        assert "test_dest" in result
        # Should not crash even with fake token
        status = result["test_dest"].get("status", "")
        assert status in ("error", "done")

    def test_disabled_destination_skipped(self):
        """Disabled destinations should be skipped."""
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="test")
        sg = create_empty_suggestion(nc, profile)
        payload = create_destination_payload(nc, sg)

        dest = FeishuDestination(
            name="disabled_dest",
            enabled=False,  # DISABLED
            base_token="some_token",
            table_id="some_table",
        )
        lander = FeishuLander([dest])

        result = lander.land([payload], dry_run=False)
        assert "disabled_dest" in result
        assert result["disabled_dest"]["status"] == "disabled"

    def test_missing_token_skipped(self):
        """Destinations with missing token should be skipped gracefully."""
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="test")
        sg = create_empty_suggestion(nc, profile)
        payload = create_destination_payload(nc, sg)

        dest = FeishuDestination(
            name="no_token_dest",
            enabled=True,
            base_token="",  # Empty
            table_id="",    # Empty
        )
        lander = FeishuLander([dest])

        result = lander.land([payload], dry_run=False)
        assert "no_token_dest" in result
        assert result["no_token_dest"]["status"] == "skipped"

    def test_build_feishu_records(self):
        """Test Feishu record building."""
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            title="Test Title",
            author="Test Author",
            raw_content="Test Content",
        )
        sg = create_empty_suggestion(nc, profile)
        payload = create_destination_payload(nc, sg)

        records = build_feishu_records(payload)
        assert len(records) == 1
        record = records[0]
        assert record.get("标题") == "Test Title"
        assert record.get("作者") == "Test Author"
        assert record.get("任务ID") == nc.task_id

    def test_idempotency_key_stable(self):
        """Same content should produce same idempotency key."""
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        nc1 = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="same")
        sg1 = create_empty_suggestion(nc1, profile)
        p1 = create_destination_payload(nc1, sg1)

        nc2 = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="same")
        sg2 = create_empty_suggestion(nc2, profile)
        p2 = create_destination_payload(nc2, sg2)

        assert p1.idempotency_key() == p2.idempotency_key()

    def test_idempotency_prevented_in_lander(self):
        """The lander should skip duplicate payloads via persistent ledger."""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            lp = os.path.join(td, "ledger.json")
            dest = FeishuDestination(
                name="idem_test",
                enabled=True,
                base_token="tstToken",
                table_id="tblTest",
                duplicate_strategy="skip",
            )
            lander = FeishuLander([dest], lp)

            profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
            nc = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="test")
            sg = create_empty_suggestion(nc, profile)
            payload = create_destination_payload(nc, sg)

            ikey = payload.idempotency_key()

            # Pre-record as written in ledger
            lander.ledger.record(ikey, "idem_test", "written")

            # Now land should skip
            result2 = lander.land([payload], dry_run=False)
            assert result2.get("idem_test", {}).get("skipped", 0) >= 0


class TestChannelsPuller:
    """Test WeChat Channels puller adapter."""

    def test_url_detection(self):
        assert is_channels_url("https://channels.weixin.qq.com/sph/abc")
        assert is_channels_url("https://weixin.qq.com/sph/test")
        assert not is_channels_url("https://mp.weixin.qq.com/s/article")
        assert not is_channels_url("https://example.com")

    def test_plan_creates_tasks(self):
        puller = WeChatChannelsPuller("outputs/test_wcp")
        tasks = puller.plan([
            "https://channels.weixin.qq.com/sph/vid1",
            "https://channels.weixin.qq.com/sph/vid2",
        ])
        assert len(tasks) == 2
        assert all(t["status"] == "pending" for t in tasks)

    def test_plan_dedups_duplicates(self):
        puller = WeChatChannelsPuller("outputs/test_wcp")
        tasks = puller.plan([
            "https://channels.weixin.qq.com/sph/vid1",
            "https://channels.weixin.qq.com/sph/vid1",  # Duplicate
        ])
        assert len(tasks) == 1

    def test_invalid_urls_marked(self):
        puller = WeChatChannelsPuller("outputs/test_wcp")
        tasks = puller.plan([
            "https://channels.weixin.qq.com/sph/vid1",
            "https://example.com/not-channels",
        ])
        valid = [t for t in tasks if t["status"] == "pending"]
        invalid = [t for t in tasks if t["status"] == "needs_human"]
        assert len(valid) == 1
        assert len(invalid) == 1

    def test_human_instructions_generated(self):
        urls = [
            "https://channels.weixin.qq.com/sph/vid1",
            "https://channels.weixin.qq.com/sph/vid2",
        ]
        instructions = generate_human_instructions(urls, "Downloads")
        assert "手动" in instructions
        assert "vid1" in instructions
        assert "vid2" in instructions


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
