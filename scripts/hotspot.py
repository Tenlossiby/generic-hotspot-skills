#!/usr/bin/env python3
"""generic-hotspot-skills v2.1.4 — Snapshot-driven finalize with full Suggestion fidelity."""

import argparse, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from core.models import Platform, PIPELINE_VERSION
from core.platform import diagnose_url
from core.normalizer import (
    normalize_video_transcript, create_pending_video_task, create_pending_article_task,
    human_confirm_association,
)
from core.profile import ContextProfile, load_profile
from core.doc_generator import create_destination_payload
from core.profile_learner import ProfileLearner, accept_candidate, apply_session_learning
from core.profile_snapshot import build_snapshot, profile_from_snapshot
from core.provenance import bind_suggestion
from core.task_files import digest, input_digest, prepare_task, publish_brief, read_json, task_lock, write_file
from adapters.feishu.lander import FeishuLander
from adapters.wechat_channels.puller import generate_human_instructions


def _load_cfg(path):
    if not path:
        return {}
    with open(path, encoding="utf-8") as stream:
        config = json.load(stream) if path.endswith(".json") else yaml.safe_load(stream)
    if not isinstance(config, dict):
        raise ValueError("配置必须是对象")
    return config


def _load_state(directory):
    path = Path(directory) / "state.json"
    return read_json(path) if path.exists() else {"tasks": {}}


def _build_profile(args):
    if args.profile is not None:
        path = Path(args.profile)
        if not path.is_file():
            raise ValueError(f"画像文件不存在: {path}")
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not raw.keys() & ContextProfile.__dataclass_fields__.keys():
            raise ValueError("画像必须包含有效的画像字段")
        for key in ("profile_id", "profile_version"):
            if key in raw and (not isinstance(raw[key], str) or not raw[key].strip()):
                raise ValueError(f"画像 {key} 必须为非空字符串")
        defaults = ContextProfile()
        for key, value in raw.items():
            if key in defaults.__dataclass_fields__ and not isinstance(value, type(getattr(defaults, key))):
                raise ValueError(f"画像字段类型不正确: {key}")
        profile = ContextProfile.from_dict(raw)
    else:
        profile = ContextProfile()
    if not profile.profile_id:
        profile.profile_id = "anonymous"
    if getattr(args, "context", None):
        profile.set_session_context(args.context)
    for path in getattr(args, "learn_from", []) or []:
        candidate = ProfileLearner().learn_from_paths([path])
        if candidate and candidate.proposals:
            # The learner assigns random IDs, but the same session inputs must replay.
            candidate.candidate_id = "candidate-" + digest(candidate.to_dict()["proposals"])[:12]
            apply_session_learning(candidate, profile)
    return profile


def _save_task(args, content, profile, prompt=True):
    config = _load_cfg(args.config)
    sd = Path(config.get("state_dir", "outputs/state"))
    root = Path(config.get("output_dir", "outputs"))
    content.personalization_level = profile.get_personalization_level().value
    snapshot = build_snapshot(profile, content.task_id)
    with task_lock(sd):
        state = _load_state(sd)
        tasks = state["tasks"]
        content, folder = prepare_task(root, tasks, content, profile, snapshot, prompt)
        task = tasks.get(content.task_id, {})
        if task.get("processing_status") not in {"finalized", "done", "landed"}:
            if content.content_hash:
                task["input_digest"] = input_digest(content)
            task.update({field: getattr(content, field) for field in (
                "task_id", "source_url", "source_fingerprint", "content_hash", "platform",
                "processing_status", "profile_id", "profile_version", "pipeline_version",
                "personalization_level")})
            task.setdefault("created_at", content.generated_at)
            task.update(updated_at=content.generated_at,
                        profile_snapshot_hash=snapshot["profile_snapshot_hash"])
            if getattr(args, "transcript", None):
                task["transcript_path"] = args.transcript
            tasks[content.task_id] = task
            write_file(sd / "state.json", state)
    print(f"任务: {content.task_id} | 状态: {task['processing_status']}")
    print(f"文件: {folder}")
    return 0


def cmd_process(args):
    if not args.url.strip():
        raise ValueError("--url 不能为空")
    profile = _build_profile(args)
    platform, _, _ = diagnose_url(args.url)
    channels = platform == Platform.WECHAT_CHANNELS
    factory = create_pending_video_task if channels else create_pending_article_task
    content = factory(args.url, profile_id=profile.profile_id, profile_version=profile.profile_version)
    if channels:
        config = _load_cfg(args.config)
        print(generate_human_instructions([args.url], config.get("download_dir", "Downloads")))
    return _save_task(args, content, profile, prompt=not channels)


def cmd_process_transcript(args):
    if not args.source_url.strip():
        raise ValueError("--source-url 不能为空")
    if not Path(args.transcript).is_file():
        raise ValueError(f"转录文件不存在: {args.transcript}")
    profile = _build_profile(args)
    content = normalize_video_transcript(
        source_url=args.source_url, transcript_path=args.transcript,
        profile_id=profile.profile_id, profile_version=profile.profile_version)
    if not isinstance(content.transcript, str) or not content.transcript.strip():
        raise ValueError("转录正文为空")
    if content.processing_status == "needs_human_association":
        if not args.confirm_association:
            raise ValueError("需提供 --confirm-association 确认视频归属")
        content = human_confirm_association(content, args.source_url)
    return _save_task(args, content, profile)


def cmd_finalize(args):
    cfg = _load_cfg(args.config)
    sd = Path(cfg.get("state_dir", "outputs/state"))
    folder = Path(args.content).resolve().parent
    with task_lock(sd):
        state = _load_state(sd)
        raw = read_json(args.content)
        expected = Path(cfg.get("output_dir", "outputs")).resolve() / raw["task_id"]
        if folder != expected:
            raise ValueError("任务目录不匹配，请核对 --content 和 --config")
        snapshot = read_json(folder / "effective_profile.json")
        task = state["tasks"].get(raw["task_id"])
        content, suggestion = bind_suggestion(raw, snapshot, task, read_json(args.suggestion))
        profile = profile_from_snapshot(snapshot)
        if args.profile is not None:
            supplied = _build_profile(args)
            original = snapshot["effective_profile"]["persistent_fields"]
            if build_snapshot(supplied)["effective_profile"]["persistent_fields"] != original:
                raise ValueError("--profile 与任务快照不一致")
        result = publish_brief(folder, content, suggestion, profile, snapshot, task)
        if task.get("processing_status") not in {"finalized", "landed", "done"}:
            task.update(processing_status="finalized", content_hash=content.content_hash,
                        pipeline_version=content.pipeline_version,
                        input_digest=input_digest(content),
                        updated_at=datetime.now(timezone.utc).isoformat())
        write_file(sd / "state.json", state)
    print("=== 文档完成 ===")
    for kind, path in result.items():
        print(f"  {kind}: {path}")
    if args.land:
        _land(content, suggestion, cfg, args)
    return 0


def _land(nc, sg, cfg, args):
    dc = cfg.get("destinations_config")
    if not dc:
        raise ValueError("缺少 destinations_config")
    if not args.confirm:
        raise ValueError("需提供 --confirm 确认落库")
    lander = FeishuLander.from_config(dc)
    payload = create_destination_payload(nc, sg)
    if args.dry_run:
        print(lander.preview([payload]))
        return
    results = lander.land([payload])
    for name, result in results.items():
        print(name, result["status"], "written", result["written"], "errors", result["errors"])
    if any(r["errors"] or r["status"] in {"error", "skipped"} for r in results.values()):
        raise ValueError("落库失败，请检查目标配置和写入权限")


# ---- status / profile ----
def cmd_status(args):
    cfg = _load_cfg(args.config) if hasattr(args, "config") else {}
    state = _load_state(cfg.get("state_dir", "outputs/state"))
    if args.task_id:
        t = state.get("tasks", {}).get(args.task_id)
        if not t: print("未找到。"); return 1
        for k, v in t.items(): print(f"  {k}: {v}")
    else:
        tasks = state.get("tasks", {})
        print(f"=== {len(tasks)} 条 ===" if tasks else "无任务。")
        for tid, t in sorted(tasks.items()): print(f"  [{t.get('processing_status','?')}] {tid} | {t.get('source_url','')[:60]}")
    return 0

def cmd_profile(args):
    s = args.profile_sub
    if s == "propose":
        ps = args.__dict__.get("from_paths", []); l = ProfileLearner(); c = l.learn_from_paths(ps)
        od = args.output or "private/profiles/candidates"; os.makedirs(od, exist_ok=True)
        import yaml; yaml.dump(c.to_dict(), open(fp := os.path.join(od, f"{c.candidate_id}.yaml"), "w", encoding="utf-8"), allow_unicode=True, default_flow_style=False)
        print(f"候选: {fp}\nID: {c.candidate_id}\n提议: {len(c.proposals)}"); return 0
    elif s == "inspect":
        import yaml; from core.profile_learner import ProfileCandidate
        c = ProfileCandidate.from_dict(yaml.safe_load(open(args.candidate, encoding="utf-8")))
        print(f"候选: {c.candidate_id} | 状态: {c.status} | 提议: {len(c.proposals)}")
        for i, p in enumerate(c.proposals, 1): print(f"  [{i}] {p.field}: {p.value} (置信度:{p.confidence})"); return 0
    elif s == "accept":
        import yaml; from core.profile_learner import ProfileCandidate
        c = ProfileCandidate.from_dict(yaml.safe_load(open(args.candidate, encoding="utf-8")))
        profile = load_profile(args.profile) if os.path.exists(args.profile) else ContextProfile.empty()
        cf = args.fields.split(",") if hasattr(args, "fields") and args.fields else None
        accept_candidate(c, profile, cf).save(args.profile)
        print(f"已接受 → {args.profile}"); return 0
    return 1


def build_parser():
    p = argparse.ArgumentParser(prog="hotspot", description=f"generic-hotspot-skills v{PIPELINE_VERSION}")
    s = p.add_subparsers(dest="command")
    pr = s.add_parser("process"); pr.add_argument("--url", required=True)
    pr.add_argument("--profile"); pr.add_argument("--config"); pr.add_argument("--context")
    pr.add_argument("--learn-from", action="append", default=None, dest="learn_from")
    pt = s.add_parser("process-transcript"); pt.add_argument("--transcript", required=True); pt.add_argument("--source-url", default="")
    pt.add_argument("--confirm-association", action="store_true", default=False)
    pt.add_argument("--profile"); pt.add_argument("--config"); pt.add_argument("--context")
    pt.add_argument("--learn-from", action="append", default=None, dest="learn_from")
    fz = s.add_parser("finalize"); fz.add_argument("--content", required=True); fz.add_argument("--suggestion", required=True)
    fz.add_argument("--config"); fz.add_argument("--profile")
    fz.add_argument("--land", action="store_true"); fz.add_argument("--confirm", action="store_true"); fz.add_argument("--dry-run", action="store_true")
    st = s.add_parser("status"); st.add_argument("--task-id"); st.add_argument("--config")
    pf = s.add_parser("profile"); pfs = pf.add_subparsers(dest="profile_sub")
    pp = pfs.add_parser("propose"); pp.add_argument("--from", action="append", dest="from_paths", required=True); pp.add_argument("--output", default="private/profiles/candidates")
    pfs.add_parser("inspect").add_argument("--candidate", required=True)
    pa = pfs.add_parser("accept"); pa.add_argument("--candidate", required=True); pa.add_argument("--profile", required=True); pa.add_argument("--fields")
    return p

def main():
    args = build_parser().parse_args()
    commands = {"process": cmd_process, "process-transcript": cmd_process_transcript,
                "finalize": cmd_finalize, "status": cmd_status, "profile": cmd_profile}
    if not args.command:
        build_parser().print_help()
        return 2
    try:
        return commands[args.command](args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
