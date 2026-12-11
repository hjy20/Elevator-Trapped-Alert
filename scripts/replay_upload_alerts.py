"""把上传件的判定结果「重新上报」成告警（用于误删告警 / 换了数据库之后找回）。

背景：上传件处理完时，告警是写进数据库的；上传目录里的 `decisions.json` 只是那次的
逐帧判定快照。一旦告警表被清空（看板「一键删除」、换库、误操作），上传件仍显示
`state=reported` 和当初的 `alert_ids`，但列表里一条也没有——这个脚本就是从
`decisions.json` 重放当时的告警，并按原有规则（上升沿 + 紧急度升级）保证条数一致。

用法（在仓库根目录）：

    python scripts/replay_upload_alerts.py --missing      # 只补「告警已丢失」的上传件
    python scripts/replay_upload_alerts.py --all          # 全部重放（会先跳过已存在的）
    python scripts/replay_upload_alerts.py --upload-id <id> [--dry-run]

安全点：
  · 默认只处理 manifest 里记录的 alert_ids 在库里查不到的上传件，不会重复造告警；
  · --dry-run 只打印将要插入的告警，不落库；
  · 插入后回写 upload.json 的 reported_alert_ids / reported_alert_ts，看板计数一致。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from service import config  # noqa: E402
from service import db_local as db  # noqa: E402
from service import upload as up  # noqa: E402

EVENT_ORDER = {"normal": 0, "estop": 1, "trapped": 2, "pry": 2, "faint": 3}


def edge_rows(rows: List[Dict[str, Any]]) -> List[Tuple[int, Dict[str, Any]]]:
    """与 upload_worker.edge_alerts 同一条规则：上升沿 + 紧急度升级，跌落则重置。

    返回 [(帧序号, 该帧的判定)]，帧序号用于排查是哪一帧报的。
    """
    out: List[Tuple[int, Dict[str, Any]]] = []
    active = False
    last_urgency = 0
    for index, row in enumerate(rows):
        urgency = int(row.get("urgency") or 0)
        if urgency <= 0:
            active = False
            last_urgency = 0
            continue
        if not active or urgency > last_urgency:
            out.append((index, row))
        active = True
        last_urgency = urgency
    return out


def _sqlite_ids() -> set:
    import sqlite3

    conn = sqlite3.connect(db.DB_PATH, timeout=10)
    try:
        return {int(row[0]) for row in conn.execute("SELECT id FROM alerts")}
    finally:
        conn.close()


def _device_seen(device_id: str, ts: int) -> None:
    try:
        db.upsert_device(device_id, ts)
    except Exception:  # noqa: BLE001 - 设备表只是看板展示用，失败不影响告警
        pass


def replay_one(
    upload_id: str, existing: set, dry_run: bool
) -> Tuple[int, List[int]]:
    directory = up.upload_dir(upload_id)
    manifest_path = directory / "upload.json"
    manifest = up.read_manifest(manifest_path)
    if manifest is None:
        print("  [跳过] %s 没有 upload.json" % upload_id[:8])
        return 0, []
    record = up.record_from_manifest(manifest)
    if record is None:
        print("  [跳过] %s manifest 不完整" % upload_id[:8])
        return 0, []

    decisions_path = directory / "decisions.json"
    if not decisions_path.is_file():
        print("  [跳过] %s 没有 decisions.json（还没处理过？）" % upload_id[:8])
        return 0, []
    rows = json.loads(decisions_path.read_text(encoding="utf-8"))
    edges = edge_rows(rows)
    if not edges:
        print("  [无告警] %s %s（判定为正常，不需要补）" % (upload_id[:8], record.original_name))
        return 0, []

    old_ids = [int(v) for v in (manifest.get("reported_alert_ids") or [])]
    if old_ids and all(i in existing for i in old_ids):
        print("  [已存在] %s %s -> %s" % (upload_id[:8], record.original_name, old_ids))
        return 0, old_ids

    ids: List[int] = []
    tss: List[int] = []
    final_event = str(edges[-1][1].get("event_type") or "normal")
    for sequence, row in edges:
        payload = dict(row)
        payload["device_id"] = record.device_id
        payload["location"] = record.location if record.location else payload.get("location")
        payload["ts"] = int(payload.get("ts") or record.start_ts_ms)
        if dry_run:
            print(
                "  [dry-run] %s 帧%d %s u=%s ts=%s"
                % (upload_id[:8], sequence, payload["event_type"], payload["urgency"], payload["ts"])
            )
            ids.append(-1)
            tss.append(payload["ts"])
            continue
        alert_id = int(db.insert_alert(payload))
        ids.append(alert_id)
        tss.append(payload["ts"])
        _device_seen(record.device_id, payload["ts"])
        print(
            "  [+] %s 帧%d %s u=%s -> alert id=%s"
            % (upload_id[:8], sequence, payload["event_type"], payload["urgency"], alert_id)
        )

    if not dry_run:
        up.write_manifest(
            manifest_path,
            record,
            reported_alert_ids=ids,
            reported_alert_ts=tss,
            final_event_type=final_event,
            roi_source=record.roi_source,
        )
    return len(ids), ids


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="从 decisions.json 重放上传件告警")
    parser.add_argument("--upload-id", action="append", default=[], help="只处理指定上传件（可多次）")
    parser.add_argument("--all", action="store_true", help="处理全部上传件")
    parser.add_argument("--missing", action="store_true", help="只补告警已丢失的上传件（默认行为）")
    parser.add_argument("--dry-run", action="store_true", help="只打印，不落库")
    args = parser.parse_args(argv)

    root = up.uploads_root()
    if not root.is_dir():
        print("没有上传目录：%s" % root)
        return 1
    existing = _sqlite_ids()
    targets = list(args.upload_id)
    if not targets:
        targets = sorted(p.name for p in root.iterdir() if p.is_dir())

    print("数据库：%s（现有告警 %d 条）" % (db.DB_PATH, len(existing)))
    total = 0
    for upload_id in targets:
        count, _ = replay_one(upload_id, existing, args.dry_run)
        total += count

    print("完成：补出 %d 条告警%s" % (total, "（dry-run，未落库）" if args.dry_run else ""))
    if total:
        print("提示：看板会自动刷新；首次加载画面源已缓存时，刷新页面即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())