#!/usr/bin/env python3
"""generic-hotspot-skills v2.1.4 — Snapshot-driven finalize with full Suggestion fidelity."""

import argparse, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.models import NormalizedContent, Suggestion, ProcessingStatus, Platform, PIPELINE_VERSION
from core.platform import diagnose_url
from core.normalizer import (
    normalize_video_transcript, create_pending_video_task, create_pending_article_task,
    save_normalized, load_normalized, human_confirm_association,
)
from core.profile import ContextProfile, load_profile
from core.suggest import build_suggest_prompt
from core.doc_generator import generate_brief, create_destination_payload
from core.profile_resolution import build_resolution, save_resolution
from core.profile_learner import ProfileLearner, accept_candidate, apply_session_learning
from core.profile_snapshot import (
    build_snapshot, save_snapshot, load_snapshot, profile_from_snapshot, validate_snapshot_integrity,
)
from adapters.feishu.lander import FeishuLander
from adapters.wechat_channels.puller import generate_human_instructions


def _load_cfg(p): return {} if not p or not os.path.exists(p) else (json.load if p.endswith(".json") else __import__("yaml").safe_load)(open(p, encoding="utf-8"))
def _load_state(sd):
    os.makedirs(sd, exist_ok=True); sp = os.path.join(sd, "state.json")
    return json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {"tasks": {}}
def _save_state(sd, s):
    os.makedirs(sd, exist_ok=True); json.dump(s, open(os.path.join(sd, "state.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
def _find_fp(state, fp): return next((tid for tid, t in state.get("tasks", {}).items() if t.get("source_fingerprint") == fp), None)


def _build_profile(args):
    profile = None
    if hasattr(args, "profile") and args.profile:
        try: profile = load_profile(args.profile)
        except Exception as e: print(f"WARNING: {e}", file=sys.stderr)
    if profile is None: profile = ContextProfile.empty()
    if hasattr(args, "context") and args.context: profile.set_session_context(args.context)
    for p in (getattr(args, "learn_from", None) or []):
        cand = ProfileLearner().learn_from_paths([p])
        if cand and cand.proposals: apply_session_learning(cand, profile)
    return profile


def _task_summary(nc, url, tp="", snap_hash=""):
    return {"task_id": nc.task_id, "source_url": url, "source_fingerprint": nc.source_fingerprint,
            "content_hash": nc.content_hash, "platform": nc.platform, "processing_status": nc.processing_status,
            "profile_id": nc.profile_id, "profile_version": nc.profile_version,
            "personalization_level": nc.personalization_level, "created_at": nc.generated_at,
            "updated_at": nc.generated_at, "profile_snapshot_hash": snap_hash, "transcript_path": tp}


def _write_task_files(nc, profile, cfg, snap):
    od = cfg.get("output_dir", "outputs"); td = os.path.join(od, nc.task_id)
    save_normalized(nc, os.path.join(td, "normalized_content.json"))
    snap_path = os.path.join(td, "effective_profile.json")
    save_snapshot(snap, snap_path)
    save_resolution(build_resolution(profile, nc.task_id, snap_path="effective_profile.json", snap_hash=snap["profile_snapshot_hash"]),
                    os.path.join(td, "profile_resolution.json"))
    return td


# ---- process ----
def cmd_process(args):
    if not args.url: print("ERROR: --url required", file=sys.stderr); return 1
    profile = _build_profile(args)
    plat, _, _ = diagnose_url(args.url)
    print(f"平台: {plat.value} | 个性化: {profile.get_personalization_level().value}")
    cfg = _load_cfg(args.config) if hasattr(args, "config") else {}
    sd = cfg.get("state_dir", "outputs/state"); state = _load_state(sd)
    if plat == Platform.WECHAT_CHANNELS:
        return _proc_channels(args.url, profile, cfg, state, sd, args)
    return _proc_text(args.url, plat, profile, cfg, state, sd, args)


def _proc_channels(url, profile, cfg, state, sd, args):
    print("\n=== 视频号 ===\n需手动下载。\n")
    nc = create_pending_video_task(url, profile_id=profile.profile_id, profile_version=profile.profile_version)
    nc.personalization_level = profile.get_personalization_level().value
    if _find_fp(state, nc.source_fingerprint): print("任务已存在。"); return 0
    snap = build_snapshot(profile, nc.task_id)
    state["tasks"][nc.task_id] = _task_summary(nc, url, snap_hash=snap["profile_snapshot_hash"])
    _save_state(sd, state)
    td = _write_task_files(nc, profile, cfg, snap)
    print(generate_human_instructions([url], cfg.get("download_dir", "Downloads")))
    print(f"\n任务: {nc.task_id}\n文件: {td}")
    return 0


def _proc_text(url, plat, profile, cfg, state, sd, args):
    print(f"\n=== {plat.value} ===\n")
    nc = create_pending_article_task(url, profile_id=profile.profile_id, profile_version=profile.profile_version)
    nc.personalization_level = profile.get_personalization_level().value
    if ex := _find_fp(state, nc.source_fingerprint):
        et = state["tasks"][ex]; print(f"已存在。状态: {et.get('processing_status')}")
        if nc.content_hash and nc.content_hash != et.get("content_hash"):
            et["content_hash"] = nc.content_hash; et["updated_at"] = nc.generated_at; _save_state(sd, state)
        return 0
    snap = build_snapshot(profile, nc.task_id)
    state["tasks"][nc.task_id] = _task_summary(nc, url, snap_hash=snap["profile_snapshot_hash"])
    _save_state(sd, state)
    td = _write_task_files(nc, profile, cfg, snap)
    with open(os.path.join(td, "suggest_prompt.txt"), "w", encoding="utf-8") as f:
        f.write(build_suggest_prompt(nc, profile))
    print(f"任务: {nc.task_id}\n文件: {td}\n下一步: Agent生成suggestion → finalize")
    return 0


# ---- process-transcript ----
def cmd_process_transcript(args):
    tp = args.transcript; url = args.source_url or ""
    if not os.path.exists(tp): print(f"ERROR: {tp}", file=sys.stderr); return 1
    profile = _build_profile(args)
    cfg = _load_cfg(args.config) if hasattr(args, "config") else {}
    state = _load_state(cfg.get("state_dir", "outputs/state"))
    nc = normalize_video_transcript(source_url=url, transcript_path=tp, profile_id=profile.profile_id, profile_version=profile.profile_version)
    nc.personalization_level = profile.get_personalization_level().value
    if nc.processing_status == "needs_human_association":
        print("\n=== 需确认视频归属 ===")
        if not url: print("ERROR: --source-url 未提供"); return 1
        if not getattr(args, "confirm_association", False):
            print("ERROR: --confirm-association 未提供"); return 1
        nc = human_confirm_association(nc, url)
        nc.personalization_level = profile.get_personalization_level().value
    snap = build_snapshot(profile, nc.task_id)
    state["tasks"][nc.task_id] = _task_summary(nc, url, tp, snap["profile_snapshot_hash"])
    _save_state(cfg.get("state_dir", "outputs/state"), state)
    td = _write_task_files(nc, profile, cfg, snap)
    with open(os.path.join(td, "suggest_prompt.txt"), "w", encoding="utf-8") as f:
        f.write(build_suggest_prompt(nc, profile))
    print(f"\n任务: {nc.task_id} | 状态: {nc.processing_status}")
    return 0


# ---- finalize ----
REQ = ["task_id", "source_fingerprint", "content_hash", "profile_id", "profile_version", "pipeline_version", "profile_snapshot_hash"]
BLK = {"pending", "needs_human_association", "failed"}


def cmd_finalize(args):
    cp = args.content; sp = args.suggestion
    if not os.path.exists(cp): print(f"ERROR: {cp}", file=sys.stderr); return 1
    if not os.path.exists(sp): print(f"ERROR: {sp}", file=sys.stderr); return 1

    nc = load_normalized(cp)
    sg_data = json.load(open(sp, encoding="utf-8"))

    task_dir = os.path.dirname(os.path.abspath(cp))
    snap_path = os.path.join(task_dir, "effective_profile.json")
    if not os.path.exists(snap_path):
        print(f"ERROR: effective_profile.json 不存在: {snap_path}"); return 1

    snap = load_snapshot(snap_path)
    if err := validate_snapshot_integrity(snap): print(f"ERROR: 快照校验失败: {err}"); return 1

    errors = []
    for f in REQ:
        av = sg_data.get(f)
        ev = (nc.task_id if f == "task_id" else
              nc.source_fingerprint if f == "source_fingerprint" else
              nc.content_hash if f == "content_hash" else
              nc.profile_id if f == "profile_id" else
              nc.profile_version if f == "profile_version" else
              PIPELINE_VERSION if f == "pipeline_version" else
              snap.get("profile_snapshot_hash"))
        if not av: errors.append(f"{f} 缺失")
        elif av != ev: errors.append(f"{f} 不一致: {av} vs {ev}")
    if errors:
        print("ERROR: finalize 校验失败:"); [print(f"  - {e}") for e in errors]; return 1

    if nc.processing_status in BLK:
        print(f"ERROR: 状态 '{nc.processing_status}' 不允许 finalize"); return 1

    profile = profile_from_snapshot(snap)

    if hasattr(args, "profile") and args.profile:
        ext = _build_profile(args)
        if ext.profile_id not in ("", snap.get("profile_id","")) or ext.profile_version not in ("", snap.get("profile_version","")):
            print(f"ERROR: --profile ({ext.profile_id}) 与快照不一致"); return 1

    # Use Suggestion.from_dict() to preserve ALL fields
    sg = Suggestion.from_dict(sg_data)
    if sg.is_empty_suggestion(): print("ERROR: 空建议"); return 1

    cfg = _load_cfg(args.config) if hasattr(args, "config") else {}
    od = cfg.get("output_dir", "outputs"); sd = cfg.get("state_dir", "outputs/state")
    state = _load_state(sd)
    result = generate_brief(nc, sg, profile, task_dir)

    if nc.task_id in state.get("tasks", {}):
        t = state["tasks"][nc.task_id]
        t.update(processing_status="finalized", content_hash=nc.content_hash,
                 source_fingerprint=nc.source_fingerprint, profile_id=nc.profile_id,
                 profile_version=nc.profile_version, profile_snapshot_hash=snap["profile_snapshot_hash"],
                 updated_at=datetime.now(timezone.utc).isoformat())
        _save_state(sd, state)

    # Re-save resolution with final snapshot info
    save_resolution(build_resolution(profile, nc.task_id, snap_path="effective_profile.json", snap_hash=snap["profile_snapshot_hash"]),
                    os.path.join(task_dir, "profile_resolution.json"))

    print("\n=== 文档完成 ===")
    for k, v in result.items():
        if k != "payload": print(f"  {k}: {v}")
    print()

    if args.land: _land(nc, sg, cfg, args)
    return 0


def _land(nc, sg, cfg, args):
    dc = cfg.get("destinations_config")
    if not dc: print("WARNING: No destinations_config."); return
    if not getattr(args, "confirm", False): print("提示: --confirm 确认"); return
    try: lander = FeishuLander.from_config(dc)
    except (ValueError, FileNotFoundError) as e: print(f"ERROR: {e}"); return
    pl = create_destination_payload(nc, sg)
    print(lander.preview([pl])); print()
    if not args.dry_run: print(lander.land_and_report([pl]))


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
    return ({"process": cmd_process, "process-transcript": cmd_process_transcript, "finalize": cmd_finalize, "status": cmd_status, "profile": cmd_profile}.get(args.command) or (lambda a: 1))(args)

if __name__ == "__main__": sys.exit(main())
