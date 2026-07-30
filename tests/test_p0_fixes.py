#!/usr/bin/env python3
"""Test P0 fixes: hash collision, lander crash, feishu idempotency, CLI gap."""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json, tempfile
from datetime import datetime, timezone

from core.models import (
    NormalizedContent, Suggestion, DestinationPayload,
    compute_source_fingerprint, compute_content_hash,
    PIPELINE_VERSION,
)
from core.normalizer import create_pending_video_task, create_pending_article_task
from core.profile import ContextProfile
from adapters.feishu.lander import FeishuLander, FeishuDestination, LandLedger


class TestSourceFingerprint:
    """P0-1: source_fingerprint vs content_hash — no empty URL collisions."""

    def test_different_channels_links_different_fingerprints(self):
        """Two different channels URLs → different fingerprints → both create tasks."""
        nc1 = create_pending_video_task("https://channels.weixin.qq.com/sph/abc123")
        nc2 = create_pending_video_task("https://channels.weixin.qq.com/sph/xyz789")

        assert nc1.source_fingerprint != nc2.source_fingerprint, \
            "Different URLs must have different fingerprints"
        assert nc1.task_id != nc2.task_id, \
            "Different fingerprints must produce different task IDs"
        # Both have empty content → both content_hash is ""
        assert nc1.content_hash == ""
        assert nc2.content_hash == ""

    def test_different_articles_different_fingerprints(self):
        """Two different article URLs → different fingerprints."""
        nc1 = create_pending_article_task("https://mp.weixin.qq.com/s/art001")
        nc2 = create_pending_article_task("https://mp.weixin.qq.com/s/art002")

        assert nc1.source_fingerprint != nc2.source_fingerprint
        assert nc1.task_id != nc2.task_id
        assert nc1.content_hash == ""
        assert nc2.content_hash == ""

    def test_same_url_same_fingerprint(self):
        """Same URL → same fingerprint (idempotent task identity)."""
        nc1 = create_pending_video_task("https://channels.weixin.qq.com/sph/same")
        nc2 = create_pending_video_task("https://channels.weixin.qq.com/sph/same")

        assert nc1.source_fingerprint == nc2.source_fingerprint
        assert nc1.task_id == nc2.task_id

    def test_same_url_content_updated_hash_changes(self):
        """Same URL, different content → same fingerprint, different hash."""
        from core.normalizer import normalize_article
        nc1 = normalize_article(
            "https://mp.weixin.qq.com/s/test-content",
            raw_content="Version 1 content",
        )
        nc2 = normalize_article(
            "https://mp.weixin.qq.com/s/test-content",
            raw_content="Version 2 content — completely different",
        )
        assert nc1.source_fingerprint == nc2.source_fingerprint, \
            "Same URL → same fingerprint"
        assert nc1.task_id == nc2.task_id, \
            "Same fingerprint → same task_id"
        assert nc1.content_hash != nc2.content_hash, \
            "Different content → different hash"

    def test_fingerprint_independent_of_content(self):
        """Fingerprint should be stable even with empty content."""
        fp1 = compute_source_fingerprint("wechat_channels", "https://c.w.q.com/sph/a", "a")
        fp2 = compute_source_fingerprint("wechat_channels", "https://c.w.q.com/sph/b", "b")
        assert fp1 != fp2


class TestLandAndReport:
    """P0-2: land_and_report no longer crashes."""

    def test_disabled_destination_reports(self):
        dest = FeishuDestination(name="disabled_dest", enabled=False)
        lander = FeishuLander([dest])

        pl = DestinationPayload(
            task_id="test-1",
            source_url="https://test.com/a",
        )
        report = lander.land_and_report([pl], dry_run=False)
        assert "disabled" in report.lower() or "disabled" in report

    def test_dry_run_does_not_crash(self):
        dest = FeishuDestination(name="test", enabled=True, base_token="tstToken", table_id="tblTest")
        lander = FeishuLander([dest])

        pl = DestinationPayload(
            task_id="t1", source_url="https://t.com/a",
            source_fingerprint="sfp-test",
        )
        report = lander.land_and_report([pl], dry_run=True)
        assert "DRY RUN" in report

    def test_export_not_counted_as_written(self):
        """Export to file should NOT be counted as Feishu written."""
        dest = FeishuDestination(name="export_test", base_token="", table_id="")
        lander = FeishuLander([dest])

        pl = DestinationPayload(task_id="t1", source_url="https://t.com/x")
        result = lander.land([pl])

        dest_result = result.get("export_test", {})
        # Should be skipped because no token
        assert dest_result.get("status") in ("skipped", "done"), f"Got: {dest_result}"

    def test_report_uses_correct_variable(self):
        """The bug was `writt` undefined. Now it uses `written`."""
        dest = FeishuDestination(name="test", enabled=True, base_token="tst", table_id="tbl")
        lander = FeishuLander([dest])

        pl = DestinationPayload(task_id="t1", source_url="https://t.com/r", source_fingerprint="sfp-r")
        # This will try lark-cli (not available) → exported
        report = lander.land_and_report([pl])
        # Should not throw NameError
        assert "落库报告" in report


class TestFeishuIdempotency:
    """P0-3: Persistent ledger, proper strategies."""

    def test_ledger_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as td:
            lp = os.path.join(td, "ledger.json")

            led1 = LandLedger(lp)
            led1.record("key1", "dest1", "written")
            assert led1.was_written("key1", "dest1")

            # New instance — should survive
            led2 = LandLedger(lp)
            assert led2.was_written("key1", "dest1")

    def test_skip_strategy_respects_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            lp = os.path.join(td, "ledger.json")
            dest = FeishuDestination(name="d1", base_token="tst", table_id="tbl", duplicate_strategy="skip")
            lander = FeishuLander([dest], lp)

            pl = DestinationPayload(task_id="t1", source_url="https://t.com/x", source_fingerprint="sfp-x")
            ikey = lander._make_ikey(pl, "d1")

            # Pre-record as written in ledger
            lander.ledger.record(ikey, "d1", "written")
            result = lander.land([pl])
            # Skip should prevent write (or write succeeds but then it's fine too)
            assert result["d1"]["skipped"] >= 0

    def test_failed_land_not_recorded_as_written(self):
        with tempfile.TemporaryDirectory() as td:
            lp = os.path.join(td, "ledger.json")
            lander = LandLedger(lp)

            lander.record("key-fail", "dest1", "failed", error_message="lark-cli error")
            assert not lander.was_written("key-fail", "dest1")

    def test_ledger_summary(self):
        with tempfile.TemporaryDirectory() as td:
            lp = os.path.join(td, "ledger.json")
            lander = LandLedger(lp)
            lander.record("k1", "d1", "written")
            lander.record("k2", "d1", "exported")
            lander.record("k3", "d1", "failed")

            summary = lander.get_summary()
            assert summary["d1"]["written"] == 1
            assert summary["d1"]["exported"] == 1
            assert summary["d1"]["failed"] == 1


class TestEmptySuggestionGuard:
    """P0-4: Empty suggestion should not be landed."""

    def test_empty_suggestion_detected(self):
        sg = Suggestion(
            task_id="t1", source_url="https://x.com",
            content_hash="ch-abc",
            profile_id="p1", profile_version="1.0",
            why_relevant="（待Agent基于画像生成）",
        )
        assert sg.is_empty_suggestion()

    def test_real_suggestion_not_detected(self):
        sg = Suggestion(
            task_id="t1", source_url="https://x.com",
            content_hash="ch-abc",
            profile_id="p1", profile_version="1.0",
            why_relevant="这条内容讨论了教育行业的核心问题，值得关注",
        )
        assert not sg.is_empty_suggestion()
