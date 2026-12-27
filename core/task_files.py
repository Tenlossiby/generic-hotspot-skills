"""Local task persistence. All writers for one state directory share a lock."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .doc_generator import generate_brief
from .models import NormalizedContent, compute_content_hash
from .profile_snapshot import validate_snapshot_integrity
from .profile_resolution import build_resolution
from .suggest import build_suggest_prompt


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def input_digest(content):
    # Include display metadata and field boundaries omitted from the legacy content hash.
    return digest([content.title, content.author, content.published_at, content.duration_seconds,
                   content.raw_content, content.transcript, content.key_metrics, content.content_type])


@contextmanager
def task_lock(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".tasks.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # Closing the file releases the lock even on exceptions.


def write_file(path, data):
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False, indent=2)
    if path.is_file() and path.read_text(encoding="utf-8") == data:
        return
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(data, encoding="utf-8")
        staged.replace(path)


def resolution(profile, snapshot):
    return build_resolution(profile, snapshot["task_id"], snap_path="effective_profile.json",
                            snap_hash=snapshot["profile_snapshot_hash"])


def _select_folder(root, tasks, content, profile_hash):
    """Reuse pending video tasks, including those belonging to a second profile."""
    base = content.task_id
    version = [profile_hash, content.pipeline_version, content.source_url, content.content_hash,
               content.title, content.author, content.duration_seconds]
    sibling = f"{base}-{digest(version)[:20]}"
    candidates = [base] + [key for key in tasks if key.startswith(base + "-")]
    if sibling not in candidates:
        candidates.append(sibling)
    for name in candidates:
        folder = root / name
        previous = tasks.get(name, {})
        snap_path = folder / "effective_profile.json"
        nc_path = folder / "normalized_content.json"
        if previous.get("profile_snapshot_hash", profile_hash) != profile_hash:
            continue
        if previous.get("source_url", content.source_url) != content.source_url:
            continue
        if previous.get("pipeline_version", content.pipeline_version) != content.pipeline_version:
            continue
        if content.content_hash and previous.get("content_hash") not in (None, "", content.content_hash):
            continue
        stored = read_json(snap_path) if snap_path.exists() else None
        if stored and stored["profile_snapshot_hash"] != profile_hash:
            continue
        existing = read_json(nc_path) if nc_path.exists() else None
        if existing:
            if existing["source_url"] != content.source_url:
                continue
            if existing["content_hash"] and content.content_hash:
                if any(existing.get(k) != getattr(content, k) for k in
                       ("content_hash", "title", "author", "duration_seconds")):
                    continue
        if not previous and not stored and folder.exists() and any(folder.iterdir()):
            # An unindexed directory without a snapshot may belong to an older run.
            continue
        return folder, stored, existing
    raise ValueError("任务目录冲突，请检查已有快照与状态")


def prepare_task(root, tasks, content, profile, snapshot, prompt):
    folder, stored, existing = _select_folder(root, tasks, content, snapshot["profile_snapshot_hash"])
    name = folder.name
    content.task_id = snapshot["task_id"] = name
    previous = tasks.get(name, {})
    folder.mkdir(parents=True, exist_ok=True)
    if stored:
        if stored["task_id"] != name or validate_snapshot_integrity(stored):
            raise ValueError("已存画像快照不一致，请从备份恢复")
    else:
        write_file(folder / "effective_profile.json", snapshot)
    if existing and (existing["content_hash"] or not content.content_hash):
        # Preserve extracted article text and the original capture timestamp.
        content = NormalizedContent.from_dict(existing)
        if content.task_id != name or content.profile_id != profile.profile_id:
            raise ValueError("标准化资料与任务不一致")
        if content.content_hash != compute_content_hash(content.raw_content, content.transcript):
            raise ValueError("标准化正文与哈希不一致")
        if previous.get("input_digest") and previous["input_digest"] != input_digest(content):
            raise ValueError("任务状态与标准化资料不一致")
        if previous.get("content_hash") and previous["content_hash"] != content.content_hash:
            raise ValueError("任务状态与内容哈希不一致")
    elif previous.get("content_hash") and not content.content_hash:
        raise ValueError("缺少已提取的正文，请恢复 normalized_content.json")
    else:
        write_file(folder / "normalized_content.json", content.to_dict())
    info = folder / "profile_resolution.json"
    if not info.is_file():
        write_file(info, resolution(profile, snapshot))
    if prompt or content.transcript:
        write_file(folder / "suggest_prompt.txt", build_suggest_prompt(content, profile))
    return content, folder


def publish_brief(folder, content, suggestion, profile, snapshot, task):
    """Use a stable name per response and publish each complete file by rename."""
    data = suggestion.to_dict()
    data.pop("generated_at")
    key = digest(data)[:24]
    stem = f"hotspot_{key}"
    record = folder / f"{stem}_suggestion.json"
    revisions = task.setdefault("revisions", {})
    revision = revisions.get(key)
    if revision:
        if suggestion.generated_at and suggestion.generated_at != revision["generated_at"]:
            raise ValueError("建议时间冲突")
        suggestion.generated_at = revision["generated_at"]
    if record.exists():
        saved = read_json(record)
        stamp = saved.pop("generated_at")
        if saved != data or (suggestion.generated_at and stamp != suggestion.generated_at):
            raise ValueError("已保存建议或生成时间冲突")
        suggestion.generated_at = stamp
    else:
        suggestion.stamp()
        write_file(record, suggestion.to_dict())

    paths = {"payload": folder / f"{stem}_payload.json"}
    for kind, option in (("md", "generate_markdown"), ("docx", "generate_docx")):
        if profile.output_preferences.get(option, True):
            paths[kind] = folder / f"{stem}.{kind}"
    info = folder / "profile_resolution.json"
    if not info.is_file():
        write_file(info, resolution(profile, snapshot))
    if revision:
        for kind, path in paths.items():
            if path.is_file() and sha256(path.read_bytes()).hexdigest() != revision[kind]:
                raise ValueError(f"产物已改动，请先备份并移开: {path}")
    if not all(path.is_file() for path in paths.values()):
        with TemporaryDirectory(dir=folder) as tmp:
            rendered = generate_brief(content, suggestion, profile, tmp, filename_base=stem)
            for kind, path in paths.items():
                if not path.is_file():
                    Path(rendered[kind]).replace(path)
    revisions[key] = {kind: sha256(path.read_bytes()).hexdigest() for kind, path in paths.items()}
    revisions[key]["generated_at"] = suggestion.generated_at
    return paths
