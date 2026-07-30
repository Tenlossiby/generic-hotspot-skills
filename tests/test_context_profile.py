#!/usr/bin/env python3
"""Test ContextProfile: flexible profiles, import, learning."""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tempfile, json

from core.models import PersonalizationLevel, NormalizedContent
from core.profile import ContextProfile, load_profile
from core.profile_learner import ProfileLearner, ProfileCandidate, accept_candidate
from core.suggest import build_suggest_prompt
from core.normalizer import normalize_article


class TestEmptyProfile:
    """Profile is fully optional — works with no profile at all."""

    def test_empty_profile_works(self):
        profile = ContextProfile.empty()
        assert profile.is_empty()
        assert profile.get_personalization_level() == PersonalizationLevel.NONE

    def test_anonymous_profile_has_id(self):
        profile = ContextProfile.empty()
        assert profile.profile_id.startswith("anon-")

    def test_suggest_with_empty_profile(self):
        profile = ContextProfile.empty()
        nc = normalize_article(
            "https://mp.weixin.qq.com/s/test",
            raw_content="Test content",
        )
        prompt = build_suggest_prompt(nc, profile)
        assert "NONE" in prompt or "none" in prompt
        assert "若补充" in prompt or "profile_questions" in prompt


class TestPartialProfile:
    """Profile with some fields — doesn't block execution."""

    def test_partial_profile_runs(self):
        profile = ContextProfile(industry="教育")
        assert not profile.is_empty()
        assert profile.get_personalization_level() in (
            PersonalizationLevel.EXPLICIT, PersonalizationLevel.PARTIAL
        )

    def test_validate_only_warnings(self):
        profile = ContextProfile(industry="教育")
        issues = profile.validate()
        # Should not have ERROR, only WARNING
        assert not any("ERROR" in i for i in issues)

    def test_fields_used_and_missing(self):
        profile = ContextProfile(
            industry="教育",
            business_goal="品牌建设",
            persona={"name": "李老师"},
        )
        used = profile.get_fields_used()
        missing = profile.get_fields_missing()

        assert "industry" in used or "persona.name" in used
        # Missing some fields
        assert len(missing) > 0


class TestProfileImport:
    """ProfileLearner: read-only, auditable, no script execution."""

    def test_reads_markdown(self):
        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "strategy.md")
            with open(md_path, "w", encoding="utf-8") as f:
                f.write("# Marketing Strategy\n\n")
                f.write("目标受众：25-35岁职场女性\n")
                f.write("行业：美妆护肤\n")
                f.write("语调：轻松亲切，避免说教\n")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([md_path])

            assert candidate.candidate_id
            # Should find at least audience or industry
            all_text = str(candidate.to_dict())
            assert len(candidate.proposals) > 0 or "美妆" in all_text

    def test_skips_python_files(self):
        with tempfile.TemporaryDirectory() as td:
            py_path = os.path.join(td, "script.py")
            with open(py_path, "w", encoding="utf-8") as f:
                f.write("print('hello')")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([py_path])

            # Should skip the .py file
            assert len(candidate.proposals) == 0
            assert len(learner._skipped_files) > 0

    def test_skips_env_files(self):
        with tempfile.TemporaryDirectory() as td:
            env_path = os.path.join(td, ".env")
            with open(env_path, "w", encoding="utf-8") as f:
                f.write("TOKEN=secret123\nAUDIENCE=test")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([td])

            assert len(learner._skipped_files) > 0
            # .env should be skipped

    def test_skips_sensitive_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            # Place a .env file at root level — should be skipped
            env_path = os.path.join(td, ".env")
            with open(env_path, "w", encoding="utf-8") as f:
                f.write("TOKEN=secret\n")

            learner = ProfileLearner()
            learner.learn_from_paths([td])

            assert len(learner._skipped_files) > 0
            # .env should have been skipped
            skipped_names = [f for f, _ in learner._skipped_files]
            assert any(".env" in s for s in skipped_names)

    def test_candidate_not_auto_accepted(self):
        """Candidate must be explicitly accepted — not auto-merged."""
        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "workflow.md")
            with open(md_path, "w", encoding="utf-8") as f:
                f.write("# Workflow\n")
                f.write("行业：教育SaaS\n")
                f.write("目标受众：独立创业者\n")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([md_path])

            # Create a separate profile — it should NOT be auto-affected
            profile = ContextProfile.empty()
            assert profile.is_empty()

            # Only changes after explicit accept
            profile2 = accept_candidate(candidate, profile)
            # Check that learned_context was recorded
            assert len(profile2.learned_context) > 0

    def test_accept_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "strategy.md")
            with open(md_path, "w", encoding="utf-8") as f:
                f.write("# Strategy\n")
                f.write("行业：金融科技\n")
                f.write("目标受众：年轻白领\n")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([md_path])
            profile = ContextProfile.empty()
            profile = accept_candidate(candidate, profile)

            assert len(profile.learned_context) > 0
            assert profile.learned_context[0]["candidate_id"] == candidate.candidate_id

    def test_candidate_to_yaml_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "test.md")
            with open(md_path, "w", encoding="utf-8") as f:
                f.write("行业：金融科技\n目标受众：职场新人\n")

            learner = ProfileLearner()
            candidate = learner.learn_from_paths([md_path])

            import yaml
            cand_path = os.path.join(td, "candidate.yaml")
            with open(cand_path, "w", encoding="utf-8") as f:
                yaml.dump(candidate.to_dict(), f, allow_unicode=True)

            with open(cand_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            loaded = ProfileCandidate.from_dict(data)

            assert loaded.candidate_id == candidate.candidate_id
            assert len(loaded.proposals) == len(candidate.proposals)


class TestProfileResolution:
    """Profile resolution transparency."""

    def test_resolution_records_level(self):
        from core.profile_resolution import build_resolution
        profile = ContextProfile(industry="教育", persona={"name": "李老师"})
        res = build_resolution(profile, "task-1")

        assert res["personalization_level"] in ("explicit", "partial")
        assert "industry" in res["fields_used"] or "persona.name" in res["fields_used"]
        assert len(res["fields_missing"]) > 0


class TestDifferentProfilesDifferentSuggestions:
    """Same content, different profiles → different prompts."""

    def test_different_profiles_different_prompts(self):
        nc = normalize_article(
            "https://mp.weixin.qq.com/s/test",
            title="市场趋势",
            raw_content="关于市场变化的分析",
        )

        profile_a = ContextProfile(industry="教育", persona={"name": "李老师"})
        profile_b = ContextProfile(industry="金融", persona={"name": "王总"})
        profile_none = ContextProfile.empty()

        prompt_a = build_suggest_prompt(nc, profile_a)
        prompt_b = build_suggest_prompt(nc, profile_b)
        prompt_none = build_suggest_prompt(nc, profile_none)

        # All three should differ
        assert prompt_a != prompt_none
        assert prompt_b != prompt_none
        assert "教育" in prompt_a
        assert "金融" in prompt_b
        assert "NONE" in prompt_none or "none" in prompt_none


class TestLoadProfileBackwardsCompat:
    """load_profile supports both old and new formats."""

    def test_no_file_returns_empty(self):
        profile = load_profile(None)
        assert profile.is_empty()

    def test_nonexistent_returns_empty(self):
        profile = load_profile("nonexistent_file.yaml")
        assert profile.is_empty()

    def test_loads_new_format(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("profile_id: 'test'\nindustry: 'Tech'\n")
            temp_path = f.name

        profile = load_profile(temp_path)
        assert profile.profile_id == "test"
        assert profile.industry == "Tech"
        os.unlink(temp_path)
