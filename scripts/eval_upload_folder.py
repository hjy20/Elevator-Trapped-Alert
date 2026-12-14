"""扫一个目录里的视频，跑「上传件」同一条链路，输出倒地 / 困人 / 按钮证据摘要。

用途：换一批实拍素材后想快速知道"哪些片子判出了倒地、哪些没判"，不用一段段上传。
链路与线上上传件一致：`service.upload_features.extract_rows`（姿态档 TTA 推理 + 倒地时序）
→ `model.fuse.FusionRunner`（上传件判决预设，含 `UPLOAD_FALL_PERSIST_SEC`）。

用法：
    python scripts/eval_upload_folder.py E:\\电梯困人视频
    python scripts/eval_upload_folder.py E:\\电梯困人视频 --limit 3
    python scripts/eval_upload_folder.py <目录> --json results/folder_eval.json

列含义：
    fall_peak   整段 fall_prob 峰值（≥0.70 才可能判倒地）
    faint       判为「有人倒地」的帧数
    trapped     判为「困人」的帧数
    first_faint 首次出现倒地的时刻（秒）
    unreach     「倒地后够不到按钮」命中的采样数
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model.fuse import FusionRunner  # noqa: E402
from service.upload_features import extract_rows  # noqa: E402
from service.upload_worker import build_runtime_config  # noqa: E402


def _probe(path: pathlib.Path) -> tuple[float, int]:
    import cv2

    capture = cv2.VideoCapture(str(path))
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
        frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        capture.release()
    return fps, frames


def evaluate(path: pathlib.Path, timeout_sec: float = 600.0) -> dict:
    fps, frames = _probe(path)
    started = time.monotonic()
    result = extract_rows(
        mode="pose",
        video_path=path,
        start_ts_ms=0,
        door_roi=None,
        fps=fps,
        frames_total=frames,
        deadline=time.monotonic() + timeout_sec,
        progress=lambda done, total: None,
    )
    record = types.SimpleNamespace(device_id="UPLOAD-AUTO", location="_")
    decisions = FusionRunner(
        build_runtime_config(record),  # type: ignore[arg-type]
        allow_vision_faint=True,
        door_trap_threshold=None,
        min_persons=1,
    ).run(result.rows, [])
    faint = [item for item in decisions if item.event_type == "faint"]
    return {
        "file": path.name,
        "frames": frames,
        "fps": round(fps, 2),
        "mode": result.mode,
        "door_roi_source": result.roi_source,
        "fall_peak": round(max((float(row.fall_prob) for row in result.rows), default=0.0), 3),
        "faint_frames": len(faint),
        "trapped_frames": sum(1 for item in decisions if item.trapped),
        "first_faint_sec": None if not faint else round(faint[0].ts / 1000.0, 2),
        "button_unreach_samples": len(result.button_unreach_ts),
        "hand_stuck_samples": len(result.hand_stuck_ts),
        "door_forced_samples": len(result.door_forced_ts),
        "button_panel": result.button_box,
        "elapsed_sec": round(time.monotonic() - started, 1),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="目录级上传链路评测")
    parser.add_argument("folder", help="视频目录")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 段（0=全部）")
    parser.add_argument("--json", default="", help="把结果写到 JSON 文件")
    parser.add_argument("--timeout", type=float, default=600.0, help="单段超时（秒）")
    args = parser.parse_args(argv)

    folder = pathlib.Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"目录不存在：{folder}")
        return 2
    videos = sorted(
        item
        for item in folder.glob("*.mp4")
        if item.is_file() and "_识别标注" not in item.stem and item.stat().st_size > 0
    )
    if args.limit > 0:
        videos = videos[: int(args.limit)]
    if not videos:
        print(f"目录里没有 mp4：{folder}")
        return 2

    print(f"folder={folder} videos={len(videos)}")
    print(
        f"{'file':24s} {'frames':>6s} {'door':>9s} {'fall_peak':>9s} {'faint':>6s} "
        f"{'trapped':>7s} {'1st_faint':>9s} {'unreach':>7s} {'took':>6s}"
        f" {'hand':>5s} {'forced':>6s}"
    )
    rows = []
    for video in videos:
        try:
            row = evaluate(video, timeout_sec=args.timeout)
        except Exception as exc:  # noqa: BLE001 - 单段失败不影响整批
            print(f"{video.name:24s} ERROR {type(exc).__name__}: {exc}")
            rows.append({"file": video.name, "error": type(exc).__name__})
            continue
        rows.append(row)
        first = row["first_faint_sec"]
        print(
            f"{row['file']:24s} {row['frames']:6d} {row['door_roi_source'][:9]:>9s} {row['fall_peak']:9.2f} "
            f"{row['faint_frames']:6d} {row['trapped_frames']:7d} "
            f"{'--' if first is None else '%.1fs' % first:>9s} "
            f"{row['button_unreach_samples']:7d} {row['elapsed_sec']:5.1f}s"
            f" {row['hand_stuck_samples']:5d} {row['door_forced_samples']:6d}"
        )
    if args.json:
        target = pathlib.Path(args.json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[ok] 结果 -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
