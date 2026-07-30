"""Profile snapshot v2.1.4 — complete round-trip fidelity."""

import hashlib, json, os
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from .profile import ContextProfile

SNAPSHOT_VERSION = "2.1.4"

# All ContextProfile fields that affect suggestions — must be saved AND restored
PERSISTENT_KEYS = [
    "profile_id", "profile_version", "profile_name", "description",
    "business_goal", "industry",
    "persona", "audience", "content_strategy", "style", "boundaries",
    "topics_of_interest", "competitor_accounts", "differentiation",
    "output_preferences", "learned_context", "field_sources", "custom",
]

SESSION_KEYS = [
    "context_text", "learned_proposals", "imported_candidates", "field_sources",
]

HASH_KEYS = ["profile_id", "profile_version"] + PERSISTENT_KEYS + [
    "session_overlay", "personalization_level", "assumptions"
]


def _safe_dict(d: Any) -> dict:
    if isinstance(d, dict): return d
    if hasattr(d, "to_dict"): return d.to_dict()
    return {}


def build_snapshot(profile: ContextProfile, task_id: str = "") -> Dict[str, Any]:
    """Build a complete, reconstructable effective profile snapshot."""
    so = profile.session_overlay

    # Save persistent fields exactly
    persistent = {}
    for k in PERSISTENT_KEYS:
        v = getattr(profile, k, None)
        if isinstance(v, (dict, list)):
            persistent[k] = v
        else:
            persistent[k] = v

    # Save session overlay (strip long raw file text, keep field values + evidence summaries)
    learned_proposals = []
    for p in so.get("learned_proposals", []):
        learned_proposals.append({
            "field": p.get("field", ""),
            "value": p.get("value", ""),
            "confidence": p.get("confidence", 0),
            "source_file": os.path.basename(p.get("source_file", "")),
        })

    session = {
        "context_text": so.get("context_text", ""),
        "learned_proposals": learned_proposals,
        "imported_candidates": so.get("imported_candidates", []),
        "field_sources": so.get("field_sources", {}),
    }

    snapshot = {
        "schema_version": SNAPSHOT_VERSION,
        "task_id": task_id,
        "profile_id": profile.profile_id,
        "profile_version": profile.profile_version,
        "profile_snapshot_hash": "",
        "effective_profile": {
            "persistent_fields": persistent,
            "session_overlay": session,
            "personalization_level": profile.get_personalization_level().value,
            "assumptions": profile.get_assumptions(),
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # Hash over all fields that affect suggestions
    stable = {}
    for k in HASH_KEYS:
        stable[k] = snapshot.get(k) or snapshot.get("effective_profile", {}).get(k, "")
    stable["profile_id"] = snapshot["profile_id"]
    stable["profile_version"] = snapshot["profile_version"]
    stable["session_overlay"] = snapshot["effective_profile"]["session_overlay"]
    stable["personalization_level"] = snapshot["effective_profile"]["personalization_level"]
    stable["assumptions"] = snapshot["effective_profile"]["assumptions"]
    for k in PERSISTENT_KEYS:
        stable[k] = snapshot["effective_profile"]["persistent_fields"].get(k)

    snapshot["profile_snapshot_hash"] = f"psh-{hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]}"
    return snapshot


def profile_from_snapshot(snapshot: Dict[str, Any]) -> ContextProfile:
    """Reconstruct a ContextProfile from a snapshot with complete fidelity."""
    ep = snapshot.get("effective_profile", {})
    pf = ep.get("persistent_fields", {})
    so = ep.get("session_overlay", {})

    profile = ContextProfile(
        profile_id=snapshot.get("profile_id", pf.get("profile_id", "")),
        profile_version=snapshot.get("profile_version", pf.get("profile_version", "")),
        profile_name=pf.get("profile_name", ""),
        description=pf.get("description", ""),
        business_goal=pf.get("business_goal", ""),
        industry=pf.get("industry", ""),
        persona=dict(pf.get("persona", {})),
        audience=dict(pf.get("audience", {})),
        content_strategy=dict(pf.get("content_strategy", {})),
        style=dict(pf.get("style", {})),
        boundaries=dict(pf.get("boundaries", {})),
        topics_of_interest=list(pf.get("topics_of_interest", [])),
        competitor_accounts=list(pf.get("competitor_accounts", [])),
        differentiation=pf.get("differentiation", ""),
        output_preferences=dict(pf.get("output_preferences", {})),
        learned_context=list(pf.get("learned_context", [])),
        field_sources=dict(pf.get("field_sources", {})),
        custom=dict(pf.get("custom", {})),
    )

    profile.session_overlay = {
        "context_text": so.get("context_text", ""),
        "learned_proposals": list(so.get("learned_proposals", [])),
        "imported_candidates": list(so.get("imported_candidates", [])),
        "field_sources": dict(so.get("field_sources", {})),
    }

    return profile


def save_snapshot(snapshot: Dict, path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    json.dump(snapshot, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return path


def load_snapshot(path: str) -> Dict[str, Any]:
    return json.load(open(path, encoding="utf-8"))


def validate_snapshot_integrity(snapshot: Dict[str, Any]) -> Optional[str]:
    stored = snapshot.get("profile_snapshot_hash", "")
    if not stored: return "missing profile_snapshot_hash"
    stable = {}
    for k in HASH_KEYS:
        stable[k] = snapshot.get(k) or snapshot.get("effective_profile", {}).get(k, "")
    stable["profile_id"] = snapshot["profile_id"]
    stable["profile_version"] = snapshot["profile_version"]
    stable["session_overlay"] = snapshot["effective_profile"]["session_overlay"]
    stable["personalization_level"] = snapshot["effective_profile"]["personalization_level"]
    stable["assumptions"] = snapshot["effective_profile"]["assumptions"]
    for k in PERSISTENT_KEYS:
        stable[k] = snapshot["effective_profile"]["persistent_fields"].get(k)
    recomputed = f"psh-{hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]}"
    if stored != recomputed:
        return f"hash mismatch: stored={stored[:16]} vs computed={recomputed[:16]}"
    return None
