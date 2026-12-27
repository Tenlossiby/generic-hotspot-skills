"""Exercise the installed workflow through its script without network or model calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from docx import Document
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/hotspot.py"
URL = "https://channels.weixin.qq.com/sph/SYNTHETICrain12"
BODY = {"why_relevant": "反光的变化值得等待。", "key_points": ["固定机位"]}
FIELDS = "task_id source_url source_fingerprint content_hash profile_id profile_version pipeline_version".split()


def load(path):
    return json.loads(path.read_text())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False))


@pytest.fixture
def cli(tmp_path):
    def run(*args, ok=True):
        result = subprocess.run([sys.executable, SCRIPT, *args], text=True, capture_output=True,
                                timeout=20, cwd=tmp_path)
        print(args, result.returncode, result.stdout, result.stderr)
        assert (result.returncode == 0) == ok, result.stderr + result.stdout
        return result.stdout + result.stderr

    save(tmp_path / "a.yaml", {"profile_id": "photo", "industry": "摄影出版"})
    save(tmp_path / "b.yaml", {"profile_id": "lab", "industry": "科研教育"})
    save(tmp_path / "rain.json", {"full_text": "两块石板上的反光出现变化"})
    save(tmp_path / "reply.json", BODY)
    return run


def process(cli, profile="a.yaml", ok=True):
    return cli("process-transcript", "--source-url", URL, "--transcript", "rain.json",
               "--confirm-association", "--profile", profile, ok=ok)


def finalize(cli, folder, ok=True):
    return cli("finalize", "--content", folder / "normalized_content.json",
               "--suggestion", "reply.json", ok=ok)


def first(root):
    return next((root / "outputs").glob("ghs-*"))


def status(root, folder):
    return load(root / "outputs/state/state.json")["tasks"][folder.name]["processing_status"]


def legacy_reply(root, folder):
    content = load(folder / "normalized_content.json")
    snapshot = load(folder / "effective_profile.json")
    data = {key: content[key] for key in FIELDS}
    data.update(profile_snapshot_hash=snapshot["profile_snapshot_hash"], why_relevant="观察光照")
    save(root / "reply.json", data)
    return data


def test_native_response_and_trace(cli, tmp_path):
    process(cli)
    folder = first(tmp_path)
    finalize(cli, folder)
    payload = load(next(folder.glob("*_payload.json")))
    md = next(folder.glob("*.md")).read_text()
    doc = Document(next(folder.glob("*.docx")))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert BODY["why_relevant"] in text and BODY["why_relevant"] in md
    for key in FIELDS + ["profile_snapshot_hash", "generated_at", "personalization_level"]:
        value = payload[key]
        assert value and value == payload["suggestion"][key]
        assert value in md and value in text


@pytest.mark.parametrize("file,field,value", [
    ("reply.json", "source_url", "wrong"),
    ("normalized_content.json", "transcript", "陈旧内容"),
    ("normalized_content.json", "pipeline_version", None),
    ("effective_profile.json", "task_id", "other"),
    ("state.json", "profile_snapshot_hash", "stale"),
])
def test_reject_conflicts(cli, tmp_path, file, field, value):
    process(cli)
    folder = first(tmp_path)
    legacy_reply(tmp_path, folder)
    if file == "state.json":
        path = tmp_path / "outputs/state/state.json"
    else:
        path = (tmp_path if file == "reply.json" else folder) / file
    data = load(path)
    target = data["tasks"][folder.name] if file == "state.json" else data
    if value is None:
        del target[field]
    else:
        target[field] = value
    save(path, data)
    finalize(cli, folder, ok=False)
    assert not list(folder.glob("*.md"))


def test_isolated_versions(cli, tmp_path):
    process(cli)
    original = first(tmp_path)
    snapshot = (original / "effective_profile.json").read_bytes()
    process(cli, "b.yaml")
    save(tmp_path / "a.yaml", {"profile_id": "photo", "profile_version": "3.0"})
    process(cli)
    save(tmp_path / "rain.json", {"full_text": "另一版观察"})
    process(cli)
    process(cli)
    assert len(list((tmp_path / "outputs").glob("ghs-*"))) == 4
    assert snapshot == (original / "effective_profile.json").read_bytes()


def test_replay_and_repair(cli, tmp_path):
    process(cli)
    folder = first(tmp_path)
    reply = legacy_reply(tmp_path, folder)
    legacy = folder / "hotspot_legacy.md"
    legacy.write_text("保留")
    finalize(cli, folder)
    doc = next(folder.glob("*.docx"))
    before = doc.stat().st_mtime_ns
    time.sleep(1.05)
    finalize(cli, folder)
    assert list(folder.glob("*.docx")) == [doc] and doc.stat().st_mtime_ns == before
    doc.unlink()
    finalize(cli, folder)
    Document(doc)
    save(tmp_path / "reply.json", dict(reply, why_relevant="修改建议"))
    finalize(cli, folder)
    assert len(list(folder.glob("*.docx"))) == 2
    process(cli)
    assert status(tmp_path, folder) == "finalized" and legacy.read_text() == "保留"


def test_creation_failure_and_retry(cli, tmp_path):
    args = ("process", "--url", "https://mp.weixin.qq.com/s/synthetic", "--profile", "a.yaml")
    out = tmp_path / "outputs"
    save(tmp_path / "cfg.json", {"output_dir": str(out), "state_dir": str(tmp_path / "state")})
    out.touch()
    cli(*args, "--config", "cfg.json", ok=False)
    out.unlink()
    cli(*args, "--config", "cfg.json")
    prompt = first(tmp_path) / "suggest_prompt.txt"
    prompt.unlink()
    cli(*args, "--config", "cfg.json")
    assert prompt.is_file()


def test_resolution_failure(cli, tmp_path):
    process(cli)
    folder = first(tmp_path)
    legacy_reply(tmp_path, folder)
    info = folder / "profile_resolution.json"
    info.unlink()
    info.mkdir()
    finalize(cli, folder, ok=False)
    assert status(tmp_path, folder) == "associated"
    info.rmdir()
    finalize(cli, folder)
    assert info.is_file() and status(tmp_path, folder) == "finalized"


@pytest.mark.skipif(os.name != "posix" or getattr(os, "geteuid", lambda: 0)() == 0,
                    reason="requires unprivileged POSIX permissions")
def test_state_write_denied(cli, tmp_path):
    process(cli)
    folder = first(tmp_path)
    legacy_reply(tmp_path, folder)
    state = tmp_path / "outputs/state"
    state.chmod(0o500)
    try:
        finalize(cli, folder, ok=False)
        assert status(tmp_path, folder) == "associated"
    finally:
        state.chmod(0o700)
    finalize(cli, folder)
    assert status(tmp_path, folder) == "finalized"
    assert len(list(folder.glob("*.docx"))) == 1


@pytest.mark.parametrize("file,value", [
    ("a.yaml", None), ("a.yaml", "unknown: 1"), ("a.yaml", "industry: []"),
    ("rain.json", '{"segments":['), ("rain.json", "{}"), ("rain.json", '{"full_text":"  "}'),
])
def test_bad_input(cli, tmp_path, file, value):
    if value is None:
        (tmp_path / file).unlink()
    else:
        (tmp_path / file).write_text(value)
    assert "ERROR" in process(cli, ok=False)
    assert not (tmp_path / "outputs/state/state.json").exists()


def test_missing_args(cli):
    assert "--transcript" in cli("process-transcript", ok=False)
    assert "--source-url" in cli("process-transcript", "--transcript", "rain.json", ok=False)
    assert "--confirm-association" in cli("process-transcript", "--transcript", "rain.json",
                                          "--source-url", URL, ok=False)


def test_interrupted_publish(cli, tmp_path):
    """Stop the child immediately after publishing a document, before committing state."""
    process(cli)
    folder = first(tmp_path)
    legacy_reply(tmp_path, folder)
    hook = tmp_path / "sitecustomize.py"
    hook.write_text("""
import os
from pathlib import Path
replace = Path.replace

def interrupt(path, target):
    result = replace(path, target)
    if Path(target).suffix == '.md':
        os._exit(73)
    return result

Path.replace = interrupt
""")
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    result = subprocess.run([sys.executable, SCRIPT, "finalize", "--content",
                             folder / "normalized_content.json", "--suggestion", "reply.json"],
                            cwd=tmp_path, env=env, timeout=20)
    assert result.returncode == 73
    assert status(tmp_path, folder) == "associated"
    finalize(cli, folder)
    assert status(tmp_path, folder) == "finalized"
    assert len(list(folder.glob("*.md"))) == len(list(folder.glob("*.docx"))) == 1


def test_anonymous_repeat(cli, tmp_path):
    args = ("process-transcript", "--source-url", URL, "--transcript", "rain.json",
            "--confirm-association")
    cli(*args)
    folder = first(tmp_path)
    snapshot = (folder / "effective_profile.json").read_bytes()
    cli(*args)
    assert snapshot == (folder / "effective_profile.json").read_bytes()
    assert len(list((tmp_path / "outputs").glob("ghs-*"))) == 1
