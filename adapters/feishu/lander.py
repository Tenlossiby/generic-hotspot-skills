#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generic Feishu/Lark Base destination adapter v2.1.4.

Features:
- Idempotency keys now include destination_name to avoid cross-Base confusion
- Default field mapping includes source_fingerprint and idempotency_key
- `update` strategy explicitly rejected (lark-cli can't safely query+update)
- Proper written/exported/failed/skipped/updated counting
- Env var expansion with unexpanded-var guard
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.models import DestinationPayload, LandLedgerEntry
from core.payload import build_feishu_records, DEFAULT_FIELD_MAPPING


@dataclass
class FeishuDestination:
    name: str
    enabled: bool = True
    base_token: str = ""
    table_id: str = ""
    duplicate_strategy: str = "skip"
    field_mapping: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_FIELD_MAPPING))


class LandLedger:
    """Persistent ledger for landing idempotency."""

    def __init__(self, ledger_path: str):
        self.path = ledger_path
        self._entries: Dict[str, LandLedgerEntry] = {}
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for k, v in data.get("entries", {}).items():
                    self._entries[k] = LandLedgerEntry.from_dict(v)
            except Exception:
                pass

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"entries": {k: v.to_dict() for k, v in self._entries.items()}},
                      f, ensure_ascii=False, indent=2)

    def has(self, ikey: str, dest_name: str) -> Optional[LandLedgerEntry]:
        return self._entries.get(f"{dest_name}::{ikey}")

    def was_written(self, ikey: str, dest_name: str) -> bool:
        e = self.has(ikey, dest_name)
        return e is not None and e.status == "written"

    def was_exported(self, ikey: str, dest_name: str) -> bool:
        e = self.has(ikey, dest_name)
        return e is not None and e.status == "exported"

    def record(self, ikey: str, dest_name: str, status: str,
               record_ids: List[str] = None, error_message: str = ""):
        composite = f"{dest_name}::{ikey}"
        existing = self._entries.get(composite)
        retry = (existing.retry_count + 1) if existing else 0
        self._entries[composite] = LandLedgerEntry(
            idempotency_key=ikey, destination_name=dest_name,
            status=status,
            written_at=datetime.now(timezone.utc).isoformat(),
            record_ids=record_ids or [],
            error_message=error_message,
            retry_count=retry,
        )
        self._save()

    def get_summary(self) -> Dict[str, Dict[str, int]]:
        s: Dict[str, Dict[str, int]] = {}
        for e in self._entries.values():
            d = e.destination_name
            if d not in s:
                s[d] = {"written": 0, "exported": 0, "failed": 0, "updated": 0}
            if e.status in s[d]:
                s[d][e.status] += 1
        return s


class FeishuLander:
    """Generic Feishu Base landing adapter."""

    def __init__(self, destinations: List[FeishuDestination],
                 ledger_path: str = "outputs/state/land_ledger.json"):
        self.destinations = destinations
        self.ledger = LandLedger(ledger_path)

    @classmethod
    def from_config(cls, config_path: str,
                    ledger_path: str = "outputs/state/land_ledger.json") -> "FeishuLander":
        import yaml
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Destinations config not found: {config_path}")

        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        destinations = []
        for name, cfg in raw.get("destinations", {}).items():
            bt = os.path.expandvars(cfg.get("base_token", "")) if cfg.get("base_token") else ""
            ti = os.path.expandvars(cfg.get("table_id", "")) if cfg.get("table_id") else ""

            if bt.startswith("${") or ti.startswith("${"):
                print(f"WARNING: {name}: unexpanded env var — will skip")
                bt = ti = ""

            dup = cfg.get("duplicate_strategy", "skip")
            if dup == "update":
                raise ValueError(
                    f"destination '{name}': duplicate_strategy 'update' is NOT supported. "
                    f"lark-cli cannot safely query+update records via idempotency key. "
                    f"Use 'skip' or 'allow_duplicates' instead."
                )

            fm = dict(DEFAULT_FIELD_MAPPING)
            fm.update(cfg.get("field_mapping", {}))

            destinations.append(FeishuDestination(
                name=name,
                enabled=cfg.get("enabled", True),
                base_token=bt,
                table_id=ti,
                duplicate_strategy=dup,
                field_mapping=fm,
            ))

        return cls(destinations, ledger_path)

    def preview(self, payloads: List[DestinationPayload]) -> str:
        lines = ["=== 落库预览 ===", f"时间：{datetime.now(timezone.utc).isoformat()}", ""]
        for dest in self.destinations:
            if not dest.enabled:
                lines.append(f"目标：{dest.name} [已禁用]")
                continue
            td = dest.base_token[:8] + "..." if len(dest.base_token) > 8 else dest.base_token
            lines.append(f"目标：{dest.name} | Token: {td} | Table: {dest.table_id} | 策略: {dest.duplicate_strategy}")
        lines.append("")
        lines.append(f"记录数：{len(payloads)}")
        lines.append("幂等键：")
        for p in payloads:
            ikey = p.idempotency_key()
            already = " [已写入]" if any(self.ledger.was_written(ikey, d.name) for d in self.destinations) else ""
            title = p.title[:50] if p.title else "无标题"
            url = p.source_url[:60]
            sfp = p.source_fingerprint[:20] if p.source_fingerprint else ""
            lines.append(f"  - {ikey}{already} | sfp={sfp} | {title} | {url}")
        return "\n".join(lines)

    def land(self, payloads: List[DestinationPayload], dry_run: bool = False) -> Dict[str, Any]:
        if dry_run:
            return {"preview": self.preview(payloads), "dry_run": True}

        results = {}
        for dest in self.destinations:
            if not dest.enabled:
                results[dest.name] = {"status": "disabled", "written": 0, "exported": 0, "skipped": 0, "errors": 0}
                continue
            if not dest.base_token or not dest.table_id:
                results[dest.name] = {"status": "skipped", "reason": "missing_token", "written": 0, "exported": 0, "skipped": 0, "errors": 0}
                continue

            try:
                results[dest.name] = self._land_to_destination(dest, payloads)
            except Exception as e:
                results[dest.name] = {"status": "error", "error": str(e), "written": 0, "exported": 0, "skipped": 0, "errors": 0}

        return results

    def _land_to_destination(self, dest: FeishuDestination, payloads: List[DestinationPayload]) -> Dict[str, Any]:
        written = exported = skipped = errors = 0
        lark = self._find_lark_cli()

        for payload in payloads:
            ikey = self._make_ikey(payload, dest.name)

            if dest.duplicate_strategy in ("skip", "update"):
                if self.ledger.was_written(ikey, dest.name):
                    skipped += 1
                    continue

            records = build_feishu_records(payload, dest.field_mapping)
            if not records:
                continue

            # Inject idempotency key into record
            if "幂等键" in (records[0] if records else {}):
                records[0]["幂等键"] = ikey
            # Inject source_fingerprint
            if "来源指纹" in (records[0] if records else {}):
                records[0]["来源指纹"] = payload.source_fingerprint or ""

            ok, method = self._write(dest, records, lark)

            if ok:
                if method == "lark_cli":
                    self.ledger.record(ikey, dest.name, "written")
                    written += 1
                elif method == "exported":
                    self.ledger.record(ikey, dest.name, "exported")
                    exported += 1
                elif method == "mock":
                    self.ledger.record(ikey, dest.name, "written")
                    written += 1
            else:
                self.ledger.record(ikey, dest.name, "failed", error_message=f"write_failed_attempt_{method}")
                errors += 1

        return {"status": "done", "written": written, "exported": exported, "skipped": skipped, "errors": errors, "total": len(payloads)}

    def _make_ikey(self, payload: DestinationPayload, dest_name: str) -> str:
        """Make idempotency key that includes destination_name to avoid cross-Base confusion."""
        import hashlib
        parts = [payload.source_fingerprint or "", payload.content_hash or "", dest_name]
        base = "|".join(p for p in parts if p)
        if not base.strip("|"):
            import uuid
            base = f"no-key-{uuid.uuid4().hex[:8]}"
        return f"ik-{hashlib.sha256(base.encode()).hexdigest()[:16]}"

    def _find_lark_cli(self) -> Optional[str]:
        p = shutil.which("lark-cli")
        if p:
            return p
        wb = os.path.expanduser("~/.workbuddy/binaries/node/cli-connector-packages/lark-cli")
        return wb if os.path.exists(wb) else None

    def _write(self, dest: FeishuDestination, records: List[Dict], lark: Optional[str]) -> Tuple[bool, str]:
        if not lark:
            self._save_import_file(dest, records)
            return True, "exported"
        return self._lark_write(lark, dest, records)

    def _lark_write(self, lark: str, dest: FeishuDestination, records: List[Dict]) -> Tuple[bool, str]:
        fields = list(records[0].keys()) if records else []
        rows = [[rec.get(f, "") for f in fields] for rec in records]
        payload = {"fields": fields, "rows": rows}
        import tempfile
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
            tp = f.name
        try:
            r = subprocess.run([lark, "base", "+record-batch-create",
                               "--base-token", dest.base_token, "--table-id", dest.table_id,
                               "--json", f"@{tp}", "--as", "user"],
                              capture_output=True, text=True, timeout=30)
            return (r.returncode == 0, "lark_cli")
        except Exception:
            return (False, "lark_cli")
        finally:
            try:
                os.unlink(tp)
            except OSError:
                pass

    def _save_import_file(self, dest: FeishuDestination, records: List[Dict]) -> str:
        d = os.path.join("outputs", "feishu_import")
        os.makedirs(d, exist_ok=True)
        fn = f"{dest.name}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
        p = os.path.join(d, fn)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        print(f"[feishu] 已导出手动导入文件: {p}")
        return p

    def land_and_report(self, payloads: List[DestinationPayload], dry_run: bool = False) -> str:
        results = self.land(payloads, dry_run=dry_run)
        lines = ["=== 落库报告 ===", f"时间：{datetime.now(timezone.utc).isoformat()}", ""]

        if dry_run:
            lines.append("模式：DRY RUN（未实际写入）")
            lines.append("")
            pv = results.get("preview", "")
            if isinstance(pv, str):
                lines.append(pv)
            return "\n".join(lines)

        report = {k: v for k, v in results.items() if k != "preview"}
        tw = te = ts = ter = 0
        for dn, r in report.items():
            if isinstance(r, dict):
                w = r.get("written", 0)
                e = r.get("exported", 0)
                s = r.get("skipped", 0)
                err = r.get("errors", 0)
                st = r.get("status", "?")
                reason = r.get("reason", "")
                tw += w; te += e; ts += s; ter += err
                parts = []
                if w: parts.append(f"飞书写入{w}")
                if e: parts.append(f"导出待导入{e}")
                if s: parts.append(f"跳过{s}")
                if err: parts.append(f"失败{err}")
                if st in ("skipped", "disabled"):
                    parts.append(st)
                    if reason: parts.append(reason)
                lines.append(f"  {dn}: {' | '.join(parts) if parts else st}")

        lines.append("")
        sp = []
        if tw: sp.append(f"飞书写入{tw}")
        if te: sp.append(f"导出{te}")
        if ts: sp.append(f"跳过{ts}")
        if ter: sp.append(f"失败{ter}")
        lines.append(f"合计：{', '.join(sp) if sp else '无操作'}")
        return "\n".join(lines)
