"""Validate the local task before binding a model's business-only response."""
from datetime import datetime

from .models import PIPELINE_VERSION, NormalizedContent, Suggestion, compute_content_hash
from .normalizer import create_pending_article_task
from .profile_snapshot import validate_snapshot_integrity
from .task_files import input_digest


def require_match(data, expected, label):
    for key, value in expected.items():
        if not str(value or "").strip() or data.get(key) != value:
            raise ValueError(f"{label}.{key} 缺失或不一致")


def bind_suggestion(raw, snapshot, task, response):
    if not task:
        raise ValueError("找不到任务状态，请核对 --config 或重新执行原处理命令")
    error = validate_snapshot_integrity(snapshot)
    if error:
        raise ValueError(f"画像快照校验失败: {error}")
    if task.get("processing_status") not in {
        "pending", "associated", "transcribed", "extracted", "finalized", "done", "landed"
    }:
        raise ValueError("任务状态不允许 finalize")
    datetime.fromisoformat(raw["generated_at"].replace("Z", "+00:00"))
    content = NormalizedContent.from_dict(raw)
    if content.processing_status not in {"associated", "transcribed", "extracted", "finalized", "done", "landed"}:
        raise ValueError(f"状态 {content.processing_status} 不允许 finalize")
    source = create_pending_article_task(content.source_url)
    require_match(raw, dict(platform=source.platform, canonical_url=source.canonical_url,
                            source_fingerprint=source.source_fingerprint), "content")
    if source.source_content_id != content.source_content_id:
        raise ValueError("source_content_id 不一致")
    persistent = snapshot["effective_profile"]["persistent_fields"]
    identity = dict(profile_id=persistent["profile_id"], profile_version=persistent["profile_version"])
    require_match(snapshot, dict(identity, task_id=content.task_id), "snapshot")
    trace = dict(identity, task_id=content.task_id, source_url=content.source_url,
                 source_fingerprint=source.source_fingerprint, pipeline_version=PIPELINE_VERSION,
                 content_hash=compute_content_hash(content.raw_content, content.transcript),
                 personalization_level=snapshot["effective_profile"]["personalization_level"])
    require_match(raw, trace, "content")
    trace["profile_snapshot_hash"] = snapshot["profile_snapshot_hash"]
    # Legacy state lacks pipeline_version. Article extraction fills a pending task's first hash.
    expected = trace.copy()
    if "pipeline_version" not in task and "input_digest" not in task:
        expected.pop("pipeline_version")
    if (task["processing_status"] == "pending" and task.get("content_hash") == ""
            and content.processing_status == "extracted" and content.raw_content.strip()):
        expected.pop("content_hash")
    if "input_digest" in task:
        expected["input_digest"] = input_digest(content)
    require_match(task, expected, "state")
    if task.get("platform") != content.platform:
        raise ValueError("state.platform 不一致")
    if not isinstance(response, dict):
        raise ValueError("建议必须为 JSON 对象")
    for key, value in trace.items():
        if key in response and response[key] != value:
            raise ValueError(f"suggestion.{key} 冲突")
    suggestion = Suggestion.from_dict({**response, **trace})
    if not isinstance(suggestion.why_relevant, str) or suggestion.is_empty_suggestion():
        raise ValueError("空建议或占位建议")
    if "generated_at" in response:
        datetime.fromisoformat(response["generated_at"].replace("Z", "+00:00"))
    return content, suggestion
