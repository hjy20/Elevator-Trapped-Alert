"""把一段视频逐帧跑视觉链路，画上检测框 / 骨架 / 倒地置信度，输出标注视频。

用法：
    python scripts/annotate_video.py <video> [--out out.mp4] [--onnx models/yolo26n-pose.onnx]

用于演示和排查：能直观看到"识别到了哪个人、关键点质量如何、倒地概率何时抬升"。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2  # noqa: E402

from service.overlay import draw_detections  # noqa: E402
from vision.config import load_config  # noqa: E402
from vision.rules import VisionEngine  # noqa: E402
from vision.sources import iter_frames, make_backend  # noqa: E402

# COCO-17 骨架连线
SKELETON = [
    (15, 13), (13, 11), (16, 14), (14, 12), (11, 12),
    (5, 11), (6, 12), (5, 6), (5, 7), (6, 8), (7, 9), (8, 10),
    (1, 2), (0, 1), (0, 2), (1, 3), (2, 4),
]
KPT_CONF = 0.30
FALL_ALARM = 0.70


def annotate(video: str, out: str, onnx: str) -> int:
    cfg = load_config(overrides={"model.onnx": onnx} if onnx else None)
    backend = make_backend(cfg, video)
    engine = VisionEngine(cfg)

    writer = None
    t0 = None
    n = 0
    for fr in iter_frames(video, cfg):
        persons = backend.infer(fr.image)
        result = engine.process(fr)
        t0 = fr.ts if t0 is None else t0
        sec = (fr.ts - t0) / 1000.0

        alarm = result.fall_prob > FALL_ALARM
        # 与看板同一套绘制（service/overlay.py），保证视频和看板长得一样
        img = draw_detections(
            fr.image,
            [list(p.bbox) for p in persons],
            [list(p.keypoints) for p in persons],
            fall_prob=result.fall_prob,
            alert=alarm,
            count=result.person_count,
        )
        h, w = img.shape[:2]
        label = "FALL DETECTED" if alarm else "normal"
        cv2.putText(
            img,
            "%s  t=%.2fs  kpts_ok=%s" % (label, sec, result.keypoints_ok),
            (8, max(64, h // 14)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (40, 40, 220) if alarm else (60, 190, 60),
            2,
            cv2.LINE_AA,
        )

        if writer is None:
            fps = 24.0
            writer = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        writer.write(img)
        n += 1

    if writer is not None:
        writer.release()
    print(f"[annotate] {n} frames -> {out}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="给视频画检测框/骨架/倒地置信度")
    parser.add_argument("video", help="输入视频路径")
    parser.add_argument("--out", default=None, help="输出 mp4（默认 <video>_annotated.mp4）")
    parser.add_argument("--onnx", default="models/yolo26n-pose.onnx", help="姿态 onnx 权重")
    args = parser.parse_args(argv)
    out = args.out or str(Path(args.video).with_name(Path(args.video).stem + "_annotated.mp4"))
    return annotate(args.video, out, args.onnx)


if __name__ == "__main__":
    raise SystemExit(main())
