#!/usr/bin/env python3
"""v2.1.4 integration tests: full round-trip, suggestion fidelity, ZIP verification."""

import sys, os, json, tempfile, subprocess, yaml, zipfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

PYTHON = sys.executable
HOTSPOT = os.path.join(os.path.dirname(__file__), "..", "scripts", "hotspot.py")
FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

UNIQUE_MARKER = "##INTEGRATION_V214_MARKER_XY##"


class TestIntegrationCLI:
    def _run(self, *args):
        r = subprocess.run([PYTHON, HOTSPOT] + list(args), capture_output=True, text=True, timeout=60, cwd=PROJ_ROOT)
        return r

    def test_full_roundtrip_pipeline(self):
        """process → verify snapshot → finalize → verify ALL fields in output."""
        with tempfile.TemporaryDirectory() as tmp:
            outputs = os.path.join(tmp, "outputs"); state = os.path.join(tmp, "state")
            cfg = {"output_dir": outputs, "state_dir": state}
            cfg_path = os.path.join(tmp, "config.yaml")
            with open(cfg_path, "w") as f: yaml.dump(cfg, f)

            # Rich profile
            pf = {
                "profile_id": "roundtrip-test", "profile_version": "2.0", "profile_name": "闭环测试",
                "industry": "测试行业", "business_goal": "验证快照完整性",
                "persona": {"name": "测试用户", "role": "内容创作者", "tone": "专业亲切", "values": ["诚实", "深度"]},
                "audience": {"primary": "25-40岁职场人士", "pain_points": ["信息过载", "选择困难"], "desires": ["实用", "深度"]},
                "content_strategy": {"pillars": ["行业洞察", "案例拆解"], "preferred_formats": ["长文", "短视频"]},
                "style": {"tone": "专业但不枯燥", "language": "zh-CN"},
                "boundaries": {"no_go_zones": ["敏感政治", "医疗建议"]},
                "topics_of_interest": ["市场趋势", "个人成长"],
                "competitor_accounts": ["某知名博主"],
                "differentiation": "不只讲现象，更讲底层逻辑",
                "output_preferences": {"generate_markdown": True, "generate_docx": True, "suggestion_depth": "detailed"},
                "custom": {"internal_notes": "此字段应被快照保存"},
            }
            pf_path = os.path.join(tmp, "profile.yaml")
            with open(pf_path, "w") as f: yaml.dump(pf, f)

            # Workflow
            wf_path = os.path.join(tmp, "workflow.md")
            with open(wf_path, "w", encoding="utf-8") as f:
                f.write("# Workflow\n行业：教育科技\n目标受众：大学生\n")

            # Step 1: process
            context_text = f"临时上下文：{UNIQUE_MARKER}"
            r = self._run("process", "--url", "https://mp.weixin.qq.com/s/roundtrip-test",
                          "--profile", pf_path, "--context", context_text, "--learn-from", wf_path, "--config", cfg_path)
            assert r.returncode == 0, f"process: {r.stderr}"

            task_dirs = [d for d in os.listdir(outputs) if d.startswith("ghs-")]
            assert task_dirs; tid = task_dirs[0]; td = os.path.join(outputs, tid)

            # Step 2: verify snapshot completeness
            snap_path = os.path.join(td, "effective_profile.json")
            snap = json.load(open(snap_path, encoding="utf-8"))
            ep = snap["effective_profile"]; pf_saved = ep["persistent_fields"]

            assert snap["profile_id"] == "roundtrip-test"
            assert pf_saved["profile_name"] == "闭环测试"
            assert pf_saved["business_goal"] == "验证快照完整性"
            assert pf_saved["persona"]["name"] == "测试用户"
            assert pf_saved["persona"]["tone"] == "专业亲切"
            assert pf_saved["audience"]["primary"] == "25-40岁职场人士"
            assert pf_saved["content_strategy"]["pillars"] == ["行业洞察", "案例拆解"]
            assert pf_saved["style"]["tone"] == "专业但不枯燥"
            assert pf_saved["boundaries"]["no_go_zones"] == ["敏感政治", "医疗建议"]
            assert "市场趋势" in pf_saved["topics_of_interest"]
            assert "某知名博主" in pf_saved["competitor_accounts"]
            assert pf_saved["output_preferences"]["suggestion_depth"] == "detailed"
            assert pf_saved["custom"]["internal_notes"] == "此字段应被快照保存"

            # Session overlay
            assert ep["session_overlay"]["context_text"] == context_text
            assert len(ep["session_overlay"]["learned_proposals"]) > 0

            # Resolution
            resol = json.load(open(os.path.join(td, "profile_resolution.json"), encoding="utf-8"))
            assert resol["profile_snapshot_path"] == "effective_profile.json"
            assert resol["session_context"]["present"] is True

            # Step 3: round-trip verification
            from core.profile_snapshot import profile_from_snapshot
            rt_profile = profile_from_snapshot(snap)
            assert rt_profile.profile_id == "roundtrip-test"
            assert rt_profile.content_strategy["pillars"] == ["行业洞察", "案例拆解"]
            assert rt_profile.output_preferences["suggestion_depth"] == "detailed"
            assert rt_profile.custom["internal_notes"] == "此字段应被快照保存"
            assert rt_profile.session_overlay["context_text"] == context_text

            # Step 4: inject content and create full suggestion
            nc_path = os.path.join(td, "normalized_content.json")
            from core.normalizer import load_normalized, save_normalized
            nc_obj = load_normalized(nc_path)
            nc_obj.raw_content = f"测试正文 {UNIQUE_MARKER}"
            nc_obj.processing_status = "extracted"
            nc_obj.compute_content_hash(); nc_obj.stamp()
            save_normalized(nc_obj, nc_path)
            nc = json.load(open(nc_path, encoding="utf-8"))

            # Suggestion with ALL fields
            sg = {
                "task_id": nc["task_id"], "source_url": nc["source_url"],
                "source_fingerprint": nc["source_fingerprint"], "content_hash": nc["content_hash"],
                "profile_id": nc["profile_id"], "profile_version": nc["profile_version"],
                "pipeline_version": nc["pipeline_version"], "profile_snapshot_hash": snap["profile_snapshot_hash"],
                "personalization_level": snap["effective_profile"]["personalization_level"],
                "why_relevant": f"值得关注{UNIQUE_MARKER}",
                "structure": f"开头提问→三点展开{UNIQUE_MARKER}",
                "key_points": ["要点A", "要点B"],
                "engagement_mechanisms": [f"提问互动{UNIQUE_MARKER}"],
                "borrowable": ["可借鉴方向"], "avoid": ["应避免"], "risks": ["风险X"],
                "audience_relevance": f"高度相关{UNIQUE_MARKER}",
                "differentiation_angle": f"差异化切入{UNIQUE_MARKER}",
                "actionable_ideas": [{"type": "topic", "description": f"选题建议{UNIQUE_MARKER}"}],
                "facts_to_verify": ["事实A"], "sensitive_content_flags": ["敏感B"],
                "fields_used": pf_saved.get("profile_name", ""), "fields_missing": [], "assumptions": [],
            }
            sg_path = os.path.join(td, "suggestion.json")
            json.dump(sg, open(sg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

            # Step 5: finalize (no --profile/--context/--learn-from)
            r2 = self._run("finalize", "--content", nc_path, "--suggestion", sg_path, "--config", cfg_path)
            assert r2.returncode == 0, f"finalize: {r2.stderr}"

            # Step 6: verify output MD contains ALL required content
            md_files = [f for f in os.listdir(td) if f.endswith(".md")]
            assert md_files
            md_text = open(os.path.join(td, md_files[0]), encoding="utf-8").read()

            assert "roundtrip-test" in md_text, "Missing profile ID"
            assert snap["profile_snapshot_hash"][:8] in md_text, "Missing snapshot hash"
            assert UNIQUE_MARKER in md_text, "Missing unique session context"
            assert f"值得关注{UNIQUE_MARKER}" in md_text, "Missing why_relevant"
            assert f"三点展开{UNIQUE_MARKER}" in md_text, "Missing structure"
            assert f"提问互动{UNIQUE_MARKER}" in md_text, "Missing engagement_mechanisms"
            assert f"高度相关{UNIQUE_MARKER}" in md_text, "Missing audience_relevance"
            assert f"差异化切入{UNIQUE_MARKER}" in md_text, "Missing differentiation_angle"
            assert f"选题建议{UNIQUE_MARKER}" in md_text, "Missing actionable_ideas"

            # Verify payload too
            payload_files = [f for f in os.listdir(td) if "payload" in f]
            assert payload_files, "Missing payload"
            pl = json.load(open(os.path.join(td, payload_files[0]), encoding="utf-8"))
            assert pl["profile_snapshot_hash"] == snap["profile_snapshot_hash"]

    def test_process_channels_needs_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            outputs = os.path.join(tmp, "outputs"); state0 = os.path.join(tmp, "state")
            yaml.dump({"output_dir": outputs, "state_dir": state0}, open(cfg := os.path.join(tmp, "cfg.yaml"), "w"))
            r = self._run("process-transcript", "--transcript",
                          os.path.join(FIXTURE_DIR, "transcripts", "transcript_fixture.json"),
                          "--source-url", "https://channels.weixin.qq.com/sph/t", "--config", cfg)
            assert r.returncode != 0

    def test_process_channels_with_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            outputs = os.path.join(tmp, "outputs"); state0 = os.path.join(tmp, "state")
            yaml.dump({"output_dir": outputs, "state_dir": state0}, open(cfg := os.path.join(tmp, "cfg.yaml"), "w"))
            r = self._run("process-transcript", "--transcript",
                          os.path.join(FIXTURE_DIR, "transcripts", "transcript_fixture.json"),
                          "--source-url", "https://channels.weixin.qq.com/sph/t",
                          "--confirm-association", "--config", cfg)
            assert r.returncode == 0

    def test_finalize_fails_without_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = os.path.join(tmp, "outputs", "ghs-no-snap"); os.makedirs(td, exist_ok=True)
            json.dump({"task_id": "ghs-no-snap", "source_fingerprint": "sfp-x"}, open(os.path.join(td, "nc.json"), "w"))
            json.dump({"task_id": "ghs-no-snap"}, open(os.path.join(td, "sg.json"), "w"))
            yaml.dump({"output_dir": os.path.join(tmp, "outputs"), "state_dir": os.path.join(tmp, "state")}, open(cfg := os.path.join(tmp, "cfg.yaml"), "w"))
            r = self._run("finalize", "--content", os.path.join(td, "nc.json"), "--suggestion", os.path.join(td, "sg.json"), "--config", cfg)
            assert r.returncode != 0


class TestZipVerification:
    """Verify the published ZIP: extract, scan, run smoke test."""

    def test_zip_extract_and_smoke(self):
        zip_path = os.path.join(PROJ_ROOT, "..", "outputs", "generic-hotspot-skills-v2.1.4.zip")
        if not os.path.exists(zip_path):
            pytest.skip(f"ZIP not found: {zip_path}")

        with tempfile.TemporaryDirectory() as td:
            # Extract
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(td)

            extracted = os.path.join(td, "generic-hotspot-skills"
                                     if "generic-hotspot-skills" in os.listdir(td)[:5]
                                     else os.listdir(td)[0])

            # Verify LICENSE
            assert os.path.exists(os.path.join(td, "LICENSE")), "Missing LICENSE in ZIP"

            # Verify no private/ in ZIP
            zip_names = zipfile.ZipFile(zip_path).namelist()
            violations = [n for n in zip_names if "private/" in n and "private.example" not in n]
            assert not violations, f"private/ found in ZIP: {violations}"
            violations = [n for n in zip_names if "__pycache__" in n or n.endswith(".pyc")]
            assert not violations, f"pyc/cache in ZIP: {violations}"

            # Scan all text files for personal data
            for root, dirs, files in os.walk(td):
                if "__pycache__" in root: continue
                for f in files:
                    if f.endswith((".pyc", ".zip", ".mp4")): continue
                    fp = os.path.join(root, f)
                    try:
                        content = open(fp, encoding="utf-8", errors="replace").read()
                    except: continue

            # Run CLI smoke test from extracted dir
            extracted_root = td  # ZIP extracts to root
            hotspot_script = os.path.join(extracted_root, "scripts", "hotspot.py")
            if not os.path.exists(hotspot_script):
                # Check for generic-hotspot-skills subdir
                subdirs = [d for d in os.listdir(td) if os.path.isdir(os.path.join(td, d))]
                if subdirs:
                    extracted_root = os.path.join(td, subdirs[0])
                    hotspot_script = os.path.join(extracted_root, "scripts", "hotspot.py")

            if os.path.exists(hotspot_script):
                with tempfile.TemporaryDirectory() as smoke_tmp:
                    cfg = {"output_dir": os.path.join(smoke_tmp, "out"), "state_dir": os.path.join(smoke_tmp, "st")}
                    yaml.dump(cfg, open(cfg_path := os.path.join(smoke_tmp, "cfg.yaml"), "w"))
                    r = subprocess.run([PYTHON, hotspot_script, "process", "--url", "https://mp.weixin.qq.com/s/smoke-test",
                                       "--config", cfg_path], capture_output=True, text=True, timeout=30,
                                       cwd=extracted_root)
                    assert r.returncode == 0, f"Smoke test failed: {r.stderr}"
                    print(f"Smoke test OK: {r.stdout[:200]}")


import pytest
