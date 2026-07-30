#!/usr/bin/env python3
"""Test 4 & 5: Profile-driven suggestions + missing fields validation."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json

from core.models import NormalizedContent
from core.profile import ContextProfile, load_profile
from core.suggest import (
    build_suggest_prompt,
    parse_llm_output,
    create_empty_suggestion,
)
from core.normalizer import normalize_article


FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "profiles")


class TestProfileDrivenSuggestions:
    """Test that different profiles produce different suggestions."""

    def test_different_profiles_generate_different_prompts(self):
        profile_a = load_profile(os.path.join(FIXTURE_DIR, "test_profile_a.yaml"))
        profile_b = load_profile(os.path.join(FIXTURE_DIR, "test_profile_b.yaml"))

        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test-content",
            title="市场趋势分析：如何在不确定性中找到确定性",
            raw_content="这是一篇关于市场趋势的测试文章。讨论了当前环境下的应对策略。",
        )

        prompt_a = build_suggest_prompt(nc, profile_a)
        prompt_b = build_suggest_prompt(nc, profile_b)

        # Profile-specific content should appear in prompts
        assert "教育顾问" in prompt_a
        assert "投资顾问" in prompt_b
        assert "test-profile-a" in prompt_a
        assert "test-profile-b" in prompt_b

        # Industry-specific context should differ
        assert "教育" in prompt_a.lower() or "家长" in prompt_a
        assert "金融" in prompt_b.lower() or "投资" in prompt_b or "理财" in prompt_b

    def test_suggestion_structure_from_llm_output(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "test_profile_a.yaml"))
        nc = normalize_article(
            url="https://mp.weixin.qq.com/s/test",
            title="Test",
            raw_content="Test content",
        )

        # Simulate LLM output
        llm_output = json.dumps({
            "why_relevant": "这条内容讨论了教育行业的核心问题",
            "structure": "开头用提问引起共鸣，中间展开三点分析",
            "key_points": ["要点1", "要点2"],
            "engagement_mechanisms": ["提问互动"],
            "borrowable": ["可以借鉴选题方向1"],
            "avoid": ["不要照搬原文数据"],
            "risks": ["可能涉及敏感话题"],
            "audience_relevance": "与家长群体的痛点高度相关",
            "differentiation_angle": "可从择校角度切入",
            "actionable_ideas": [
                {"type": "topic", "description": "选校攻略系列"},
            ],
            "facts_to_verify": ["文中数据来源需核实"],
            "sensitive_content_flags": ["对某学校的评价需谨慎"],
        }, ensure_ascii=False)

        suggestion = parse_llm_output(llm_output, nc, profile)

        assert suggestion.task_id == nc.task_id
        assert suggestion.profile_id == "test-profile-a"
        assert suggestion.why_relevant
        assert len(suggestion.key_points) == 2
        assert len(suggestion.actionable_ideas) == 1

    def test_empty_suggestion_has_placeholders(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "test_profile_a.yaml"))
        nc = normalize_article(url="https://mp.weixin.qq.com/s/test", raw_content="test")

        sg = create_empty_suggestion(nc, profile)
        assert "待" in sg.why_relevant  # Has Chinese placeholder
        assert sg.task_id == nc.task_id
        assert sg.profile_id == "test-profile-a"


class TestProfileValidation:
    """Test profile validation with missing fields."""

    def test_valid_profile_loads(self):
        profile = load_profile(os.path.join(FIXTURE_DIR, "test_profile_a.yaml"))
        assert profile.profile_id == "test-profile-a"
        assert profile.persona.get("name") == "李老师"

    def test_missing_required_fields(self):
        # Create minimal profile missing required fields
        import yaml
        import tempfile

        minimal = {
            "persona": {"name": "Test"},
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.dump(minimal, f)
            temp_path = f.name

        profile = load_profile(temp_path)
        issues = profile.validate()
        assert len(issues) > 0
        assert any("profile_id" in i for i in issues)
        os.unlink(temp_path)

    def test_profile_not_found_returns_empty(self):
        # In v2.1, missing profile returns an empty profile
        profile = load_profile("nonexistent_profile.yaml")
        assert profile.is_empty()


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
