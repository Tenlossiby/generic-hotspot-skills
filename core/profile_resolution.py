"""Profile resolution tracking v2.1.4."""

from datetime import datetime, timezone
from typing import Any, Dict, List
import json, os
from .profile import ContextProfile


def build_resolution(profile: ContextProfile, task_id: str = "", snap_path: str = "", snap_hash: str = "") -> Dict[str, Any]:
    so = profile.session_overlay
    field_sources = dict(profile.field_sources) if profile.field_sources else {}
    if so.get("field_sources"):
        for k, v in so["field_sources"].items(): field_sources[k] = v
    if so.get("context_text"): field_sources["session_context"] = "session_context"

    imported = []
    for c in so.get("imported_candidates", []):
        imported.append({"candidate_id": c.get("candidate_id", ""), "used_for_this_run": c.get("used_for_this_run", True),
                         "persisted": c.get("persisted", False), "status": c.get("status", "session_only")})

    return {
        "resolved_at": datetime.now(timezone.utc).isoformat(), "task_id": task_id,
        "effective_profile_id": profile.profile_id, "effective_profile_version": profile.profile_version,
        "profile_name": profile.profile_name,
        "profile_snapshot_path": snap_path,
        "profile_snapshot_hash": snap_hash,
        "personalization_level": profile.get_personalization_level().value,
        "fields_used": profile.get_fields_used(), "fields_missing": profile.get_fields_missing(),
        "field_sources": field_sources,
        "session_context": {"present": bool(so.get("context_text")), "used": bool(so.get("context_text")),
                            "source": so.get("context_text_source", "none")},
        "imported_candidates": imported,
        "assumptions": profile.get_assumptions(),
        "candidate_updates_pending": len(imported),
    }


def save_resolution(resolution: Dict[str, Any], path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    json.dump(resolution, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return path
