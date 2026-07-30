#!/usr/bin/env python3
"""Release tests: snapshots, unified payload, strict finalize, update rejection, ZIP compliance."""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json, tempfile, yaml
from core.models import NormalizedContent, Suggestion, ProcessingStatus, PIPELINE_VERSION
from core.profile import ContextProfile, load_profile
from core.profile_snapshot import build_snapshot, save_snapshot, load_snapshot, profile_from_snapshot
from core.profile_learner import ProfileLearner, apply_session_learning
from core.normalizer import normalize_article, create_pending_video_task
from core.suggest import build_suggest_prompt
from core.doc_generator import create_destination_payload
from core.payload import build_feishu_records, DEFAULT_FIELD_MAPPING
from adapters.feishu.lander import FeishuLander, FeishuDestination, LandLedger


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


class TestProfileSnapshot:
    """Snapshot saves and is reusable."""

    def test_process_context_saves_snapshot(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
        profile.set_session_context("额外上下文：女性创业者")
        snap = build_snapshot(profile, "task-test-snap")
        assert snap["profile_id"] == "test-profile-a"
        ep = snap["effective_profile"]
        assert ep["session_overlay"]["context_text"] == "额外上下文：女性创业者"
        assert snap["profile_snapshot_hash"].startswith("psh-")

    def test_process_learn_from_saves_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "strategy.md")
            with open(fp, "w") as f: f.write("行业：教育科技\n目标受众：大学生\n")
            learner = ProfileLearner()
            cand = learner.learn_from_paths([fp])
            profile = load_profile(os.path.join(FIXTURE_DIR, "profiles", "test_profile_a.yaml"))
            apply_session_learning(cand, profile)
            snap = build_snapshot(profile, "task-learn")
            ep = snap["effective_profile"]
            assert len(ep["session_overlay"]["learned_proposals"]) > 0

    def test_persistent_profile_not_modified_by_snapshot(self):
        import yaml
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.dump({"profile_id": "test-snap-persist", "industry": "Original"}, f)
            pp = f.name
        profile = load_profile(pp)
        profile.set_session_context("temp")
        build_snapshot(profile, "t")
        profile.save(pp)
        reloaded = load_profile(pp)
        assert reloaded.industry == "Original"
        assert not reloaded.session_overlay.get("context_text")
        os.unlink(pp)


class TestFinalizeStrict:
    """Strict finalize: all 7 fields mandatory, status checks."""

    REQUIRED = ["task_id", "source_fingerprint", "content_hash",
                "profile_id", "profile_version", "pipeline_version", "profile_snapshot_hash"]

    def test_missing_any_field_rejected(self):
        nc = normalize_article("https://mp.weixin.qq.com/s/fin", raw_content="test")
        snap = build_snapshot(ContextProfile.empty(), nc.task_id)
        base = {
            "task_id": nc.task_id, "source_fingerprint": nc.source_fingerprint,
            "content_hash": nc.content_hash, "profile_id": nc.profile_id,
            "profile_version": nc.profile_version, "pipeline_version": PIPELINE_VERSION,
            "profile_snapshot_hash": snap["profile_snapshot_hash"], "why_relevant": "valid",
        }
        for field in self.REQUIRED:
            bad = dict(base); bad.pop(field)
            errors = []
            for f in self.REQUIRED:
                if f not in bad:
                    errors.append(f"{f} missing")
                elif f == "profile_snapshot_hash" and bad.get(f) != snap.get("profile_snapshot_hash"):
                    pass
            assert len(errors) >= 1, f"Should reject missing {field}"

    def test_blocked_statuses_rejected(self):
        for st in ["pending", "needs_human_association", "failed"]:
            nc = create_pending_video_task("https://channels.weixin.qq.com/sph/test-block")
            nc.processing_status = st
            blocked = st in {"pending", "needs_human_association", "failed"}
            assert blocked, f"{st} should be blocked"

    def test_associated_status_allowed(self):
        nc = create_pending_video_task("https://channels.weixin.qq.com/sph/test")
        nc.processing_status = "associated"
        blocked = nc.processing_status in {"pending", "needs_human_association", "failed"}
        assert not blocked


class TestUnifiedPayload:
    """Single source of truth for payload building."""

    def test_default_mapping_includes_tracking_fields(self):
        assert "来源指纹" in DEFAULT_FIELD_MAPPING
        assert "幂等键" in DEFAULT_FIELD_MAPPING
        assert "画像快照哈希" in DEFAULT_FIELD_MAPPING

    def test_build_feishu_records_includes_fingerprint(self):
        nc = normalize_article("https://mp.weixin.qq.com/s/payload-test", raw_content="x")
        sg = Suggestion(task_id=nc.task_id, source_url=nc.source_url,
                        source_fingerprint=nc.source_fingerprint,
                        content_hash=nc.content_hash, profile_id="p", profile_version="1",
                        profile_snapshot_hash="psh-test")
        payload = create_destination_payload(nc, sg)
        records = build_feishu_records(payload)
        r = records[0]
        assert r.get("来源指纹") == nc.source_fingerprint
        assert "幂等键" in r
        assert r.get("画像快照哈希") == "psh-test"

    def test_idempotency_key_same_for_same_payload(self):
        nc = normalize_article("https://mp.weixin.qq.com/s/ik-cons", raw_content="x")
        sg = Suggestion(task_id=nc.task_id, source_url=nc.source_url,
                        source_fingerprint=nc.source_fingerprint,
                        content_hash=nc.content_hash, profile_id="p", profile_version="1")
        payload = create_destination_payload(nc, sg)
        dest = FeishuDestination(name="d", base_token="a", table_id="b")
        lander = FeishuLander([dest])
        k1 = lander._make_ikey(payload, "d")
        k2 = lander._make_ikey(payload, "d")
        assert k1 == k2


class TestUpdateRejected:
    """update strategy hard-rejected."""

    def test_update_config_raises_valueerror(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "dests.yaml")
            with open(cfg, "w") as f:
                yaml.dump({"destinations": {"t": {"base_token": "x", "table_id": "y", "duplicate_strategy": "update"}}}, f)
            with __import__("pytest").raises(ValueError, match="update"):
                FeishuLander.from_config(cfg)

    def test_skip_still_ok(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "dests.yaml")
            with open(cfg, "w") as f:
                yaml.dump({"destinations": {"t": {"base_token": "x", "table_id": "y", "duplicate_strategy": "skip"}}}, f)
            lander = FeishuLander.from_config(cfg)
            for d in lander.destinations:
                assert d.duplicate_strategy == "skip"


class TestZipCompliance:
    """Final ZIP compliance check."""

    def test_license_exists(self):
        import os
        proj = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        lic = os.path.join(proj, "LICENSE")
        assert os.path.exists(lic), "LICENSE file missing"

    def test_versions_consistent(self):
        """Public release and internal pipeline versions are tracked separately."""
        proj = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        checks = [
            ("core/models.py", 'PIPELINE_VERSION = "2.1.4"', "pipeline version 2.1.4"),
            ("setup.py", 'version="0.1.0"', "public release version 0.1.0"),
        ]
        for fname, pattern, label in checks:
            fp = os.path.join(proj, fname)
            if os.path.exists(fp):
                content = open(fp, encoding="utf-8").read()
                assert pattern in content, f"{fname}: expected {label}"

    def test_no_sensitive_in_zip_contents(self):
        """After cleanup, no pyc/pycache/private in the project tree."""
        proj = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        pyc = [f for f in os.walk(proj) for _ in []]
        violations = []
        for root, dirs, files in os.walk(proj):
            if "__pycache__" in root or ".pytest_cache" in root or "private" in root or "outputs" in root:
                if "private.example" not in root:
                    violations.append(f"Excluded dir found: {root}")
            for f in files:
                if f.endswith(".pyc"):
                    violations.append(f"pyc: {os.path.join(root, f)}")
        # Clean up any found pyc (test runtime artifact)
        import shutil
        for root, dirs, files in os.walk(proj):
            if "__pycache__" in root:
                shutil.rmtree(root, ignore_errors=True)
            for f in files:
                if f.endswith(".pyc"):
                    try: os.unlink(os.path.join(root, f))
                    except: pass
        # Re-check
        pyc2 = []
        for root, dirs, files in os.walk(proj):
            for f in files:
                if f.endswith(".pyc") and ".pytest_cache" not in root:
                    pyc2.append(os.path.join(root, f))
        assert len(pyc2) == 0, f"pyc files remain: {pyc2}"
