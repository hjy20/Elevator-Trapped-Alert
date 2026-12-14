"""清理"空设备"：没有任何告警记录、且当前离线的设备行。

背景：report/upload 每来一个新设备号都会 upsert 一行 devices，自检脚本早期用
时间戳当设备号（ELEV-PASS-1795xxxxxx），跑几十次就在设备页堆出一堆空壳。
现在自检已改用固定设备号 + 临时库，本脚本用于清理历史遗留。

默认 **只看不删**（dry-run），确认无误后加 --apply 才真正删除。

用法：
  python scripts/clean_devices.py              # 列出将被清理的空设备
  python scripts/clean_devices.py --apply      # 执行删除
  python scripts/clean_devices.py --keep ELEV-DEMO-001 --apply   # 保留指定设备
"""
import argparse
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from service import config  # noqa: E402

KEEP_DEFAULT = ("ELEV-DEMO-001",)


def _rows(db: Path):
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """SELECT d.device_id,
                      d.last_seen,
                      (SELECT COUNT(*) FROM alerts a WHERE a.device_id = d.device_id) AS n
               FROM devices d
               ORDER BY d.last_seen DESC"""
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description="清理空设备（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真正执行删除")
    parser.add_argument("--keep", nargs="*", default=list(KEEP_DEFAULT), help="需要保留的设备号")
    args = parser.parse_args()

    db = Path(config.DB_SQLITE_PATH)
    if not db.is_file():
        print(f"未找到数据库：{db}")
        return 1

    rows = _rows(db)
    now = int(__import__("time").time() * 1000)
    keep = set(args.keep or ())
    doomed, kept = [], []
    for r in rows:
        online = (now - int(r["last_seen"] or 0)) < config.DEVICE_OFFLINE_MS
        if r["n"] == 0 and not online and r["device_id"] not in keep:
            doomed.append(r)
        else:
            kept.append(r)

    print(f"数据库：{db}")
    print(f"设备共 {len(rows)} 台；保留 {len(kept)} 台，空设备 {len(doomed)} 台")
    for r in kept:
        print(f"  保留  {r['device_id']:<24} 告警 {r['n']} 条")
    for r in doomed:
        print(f"  清理  {r['device_id']:<24} 告警 0 条")

    if not args.apply:
        print("\n（dry-run，未删除；确认后加 --apply 执行）")
        return 0
    if not doomed:
        print("\n没有需要清理的设备")
        return 0

    conn = sqlite3.connect(str(db))
    try:
        conn.executemany(
            "DELETE FROM devices WHERE device_id = ?", [(r["device_id"],) for r in doomed]
        )
        conn.commit()
    finally:
        conn.close()
    print(f"\n已删除 {len(doomed)} 台空设备；剩余 {len(kept)} 台")
    return 0


if __name__ == "__main__":
    sys.exit(main())
