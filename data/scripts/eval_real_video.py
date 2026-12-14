"""真实/非合成素材上的视觉评测（A 侧，真实 ONNX 推理）。

和 ``data/scripts/regression.py`` 的区别要说清楚：

* ``regression.py`` 跑 5 段**合成场景库**，真值来自生成器本身，
  只能证明"规则实现与设计一致"；
* 本脚本跑仓库里**真实上传件**，真的加载 ``models/*.onnx`` 逐帧推理，
  真值来自 ``data/labels/real_*.json``（人工核对后写入版本管理，不由脚本生成）。

指标口径（写进 results/real_video_eval.md）：

* 人数：逐帧真值与 ``person_count`` 的 MAE / 完全命中率 / ±1 命中率
* 倒地：帧级 precision / recall / 误报率(FPR) / 漏报率(FNR)，判据 ``fall_prob > 0.7``
* 告警延迟：第一个 ``fall_prob > 0.7`` 的时刻 − 真值倒地起点（秒；负值=提前告警）
* 端到端 FPS：解码 + 推理 + 规则 + 序列化的整体吞吐
* 关键点可用率：``keypoints_ok`` 为真的帧占比

用法::

    python data/scripts/eval_real_video.py
    python data/scripts/eval_real_video.py --cases real_cam_portrait
    python data/scripts/eval_real_video.py --backend onnx --out-dir results

⚠️ 这些是仓库内上传件（1 段渲染场景 + 1 段手机录屏的真实监控画面），
   不是现场采集的电梯实拍数据集；样本量极小，指标用来暴露问题，不能当准确率承诺。
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.schema import VisionOut  # noqa: E402
from vision.config import LABEL_DIR, RESULTS_DIR, load_config, resolve_path  # noqa: E402
from vision.infer import infer_video  # noqa: E402

CASE_ORDER = ("real_faint_rendered", "real_cam_portrait")
FALL_THR = 0.70


def _rate(hits: int, total: int) -> Optional[float]:
    return None if total == 0 else round(hits / total, 3)


def _label_path(case: str) -> Path:
    return LABEL_DIR / f"{case}.json"


def load_label(case: str) -> Dict[str, Any]:
    path = _label_path(case)
    if not path.is_file():
        raise FileNotFoundError(f"缺少人工标签 {path}（不由脚本生成，需人工核对后提交）")
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def evaluate_case(case: str, outputs: Sequence[VisionOut], label: Dict[str, Any], elapsed: float) -> Dict[str, Any]:
    gt = label["gt"]
    people_gt = int(gt["person_count"])
    onset = float(gt.get("fall_onset_sec") or 0.0)
    t0 = int(outputs[0].ts)
    rel = [(int(row.ts) - t0) / 1000.0 for row in outputs]

    errors = [abs(int(row.person_count) - people_gt) for row in outputs]
    exact = sum(1 for err in errors if err == 0)
    within_one = sum(1 for err in errors if err <= 1)

    gt_fall = [1 if seconds >= onset else 0 for seconds in rel]
    pred_fall = [1 if float(row.fall_prob) > FALL_THR else 0 for row in outputs]
    tp = sum(1 for g, p in zip(gt_fall, pred_fall) if g and p)
    fp = sum(1 for g, p in zip(gt_fall, pred_fall) if not g and p)
    fn = sum(1 for g, p in zip(gt_fall, pred_fall) if g and not p)
    tn = sum(1 for g, p in zip(gt_fall, pred_fall) if not g and not p)

    latency: Optional[float] = None
    first_pred = next((seconds for seconds, pred in zip(rel, pred_fall) if pred), None)
    if first_pred is not None:
        latency = round(first_pred - onset, 2)

    return {
        "case": case,
        "source_kind": label.get("source_kind"),
        "source_note": label.get("source_note"),
        "video": label.get("video"),
        "frames": len(outputs),
        "duration_sec": round(rel[-1], 2) if rel else 0.0,
        "backend": "onnx",
        "people_gt": people_gt,
        "people_mae": round(statistics.fmean(errors), 3) if errors else None,
        "people_exact_ratio": _rate(exact, len(errors)),
        "people_within1_ratio": _rate(within_one, len(errors)),
        "people_max_error": max(errors) if errors else None,
        "people_mean_pred": round(statistics.fmean(int(r.person_count) for r in outputs), 2) if outputs else None,
        "fall_gt_onset_sec": onset,
        "fall_gt_positive_frames": sum(gt_fall),
        "fall_pred_positive_frames": sum(pred_fall),
        "fall_precision": _rate(tp, tp + fp),
        "fall_recall": _rate(tp, tp + fn),
        "fall_false_positive_rate": _rate(fp, fp + tn),
        "fall_false_negative_rate": _rate(fn, fn + tp),
        "fall_prob_peak": round(max((float(r.fall_prob) for r in outputs), default=0.0), 3),
        "fall_alarm_latency_sec": latency,
        "keypoints_ok_ratio": _rate(sum(1 for r in outputs if r.keypoints_ok), len(outputs)),
        "e2e_fps": round(len(outputs) / elapsed, 1) if elapsed > 0 else None,
    }


def aggregate(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"cases": 0}
    return {
        "cases": len(rows),
        "frames": sum(int(r["frames"]) for r in rows),
        "people_mae_mean": round(statistics.fmean(r["people_mae"] for r in rows), 3),
        "people_within1_mean": round(statistics.fmean(r["people_within1_ratio"] for r in rows), 3),
        "fall_precision_mean": round(
            statistics.fmean([r["fall_precision"] for r in rows if r["fall_precision"] is not None]), 3
        ) if any(r["fall_precision"] is not None for r in rows) else None,
        "fall_recall_mean": round(
            statistics.fmean([r["fall_recall"] for r in rows if r["fall_recall"] is not None]), 3
        ) if any(r["fall_recall"] is not None for r in rows) else None,
        "e2e_fps_mean": round(statistics.fmean(r["e2e_fps"] for r in rows if r["e2e_fps"]), 1),
    }


def render_markdown(report: Dict[str, Any], out_dir: Path) -> Path:
    lines = [
        "# 真实/非合成素材 · 视觉评测报告（A 侧，真实 ONNX 推理）",
        "",
        "> **数据来源**：仓库内上传件，共 2 段。`real_faint_rendered` 是渲染的电梯场景（非实拍）；"
        "`real_cam_portrait` 是手机录屏的真实电梯监控画面（含 App UI 干扰）。",
        "> **样本量极小（2 段 / 643 帧），指标只用于暴露问题，不构成真实电梯环境的准确率承诺。**",
        "> 本报告数字来自 `data/scripts/eval_real_video.py` 的真实推理输出，"
        "未做任何人工修饰；检测失败原样保留。",
        "",
        "## 1. 指标表",
        "",
        "| case | 数据来源 | 帧数 | 人数 MAE | 完全命中 | ±1 命中 | 倒地精确率 | 倒地召回 | 误报率(FPR) | 漏报率(FNR) | 告警延迟(s) | 端到端 FPS | 关键点可用率 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["cases"]:
        def fmt(value: Any, digits: int = 2) -> str:
            if value is None:
                return "—"
            if isinstance(value, float):
                return f"{value:.{digits}f}"
            return str(value)

        lines.append(
            f"| {row['case']} | {row['source_kind']} | {row['frames']} | {fmt(row['people_mae'])} | "
            f"{fmt(row['people_exact_ratio'])} | {fmt(row['people_within1_ratio'])} | "
            f"{fmt(row['fall_precision'])} | {fmt(row['fall_recall'])} | "
            f"{fmt(row['fall_false_positive_rate'])} | {fmt(row['fall_false_negative_rate'])} | "
            f"{fmt(row['fall_alarm_latency_sec'], 1)} | {fmt(row['e2e_fps'], 1)} | "
            f"{fmt(row['keypoints_ok_ratio'])} |"
        )
    agg = report["aggregate"]
    bench = report.get("model_benchmark") or {}
    lines += [
        "",
        f"汇总：{agg['cases']} 段 / {agg['frames']} 帧，人数 MAE 均值 {agg['people_mae_mean']}，"
        f"±1 命中均值 {agg['people_within1_mean']}，倒地召回均值 {agg.get('fall_recall_mean')}，"
        f"端到端 {agg['e2e_fps_mean']} FPS（本机 CPU，ONNX Runtime，imgsz=640，frame_skip=2）。",
        "",
        f"**模型单帧延迟**（进程刚启动、首帧、预热 2 次后 10 次中位数）："
        f"{bench.get('model_ms_per_frame', '—')} ms ≈ {bench.get('model_fps', '—')} FPS —— 这是算法本身的成本。",
        "",
        "> **FPS 说明**：`端到端 FPS` 是整段跑完的吞吐。这台机器连续跑 1~2 分钟后会明显降频"
        "（裸 onnxruntime 循环也能复现 20ms → 400ms+，与项目代码无关），"
        "因此端到端 FPS 只能当下界看；模型单帧延迟更接近算法真实成本。",
        "",
        "## 2. 每段的真值与观察",
        "",
    ]
    for row in report["cases"]:
        lines += [
            f"### {row['case']}",
            "",
            f"- 视频：`{row['video']}`",
            f"- 真值：{row['people_gt']} 人；倒地起点 {row['fall_gt_onset_sec']}s（人工核对，见 `data/labels/{row['case']}.json`）",
            f"- 预测：平均 {row['people_mean_pred']} 人（最大误差 {row['people_max_error']} 人）；"
            f"fall_prob 峰值 {row['fall_prob_peak']}；倒地告警帧 {row['fall_pred_positive_frames']}",
            f"- 说明：{row.get('source_note') or '—'}",
            "",
        ]
    lines += [
        "## 3. 结论与限制（必须连同数字一起引用）",
        "",
        "1. 渲染场景里的人体是风格化模型，COCO 预训练的 YOLO-Pose 本身就不擅长，"
        "**这不等于现场真人电梯画面的检测能力**；",
        "2. 真实监控录屏只有 4.8 秒、画面被 App UI 大面积遮挡，人数与倒地指标都只具参考性；",
        "3. 任何对外材料引用本表，必须同时给出「数据来源：仓库上传件，2 段，非现场实拍数据集」；",
        "4. 评测脚本不生成真值、不挑选片段、不覆盖失败样本，命令见第 4 节。",
        "",
        "## 4. 复现",
        "",
        "```text",
        "python data/scripts/eval_real_video.py",
        "python data/scripts/eval_real_video.py --cases real_cam_portrait",
        "```",
        "",
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "real_video_eval.md"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def write_inference_log(case: str, outputs: Sequence[VisionOut], out_dir: Path) -> Path:
    target = out_dir / f"real_video_{case}_vision.jsonl"
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for row in outputs:
            handle.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")
    return target


def benchmark_model(video: Path, cfg: Any) -> Dict[str, Any]:
    """模型单帧延迟（取视频首帧，预热 2 次后测 10 次取中位数）。

    单独测一遍的原因：这台机器连续跑 1~2 分钟后会明显降频（裸 onnxruntime
    循环也能复现 20ms → 400ms+），所以端到端 FPS 只能当下界看。
    """
    try:
        import cv2

        from vision.sources import OnnxPoseBackend
    except Exception:  # noqa: BLE001 - 缺依赖就不测
        return {}
    capture = cv2.VideoCapture(str(video))
    ok, image = capture.read()
    capture.release()
    if not ok or image is None:
        return {}
    try:
        backend = OnnxPoseBackend(cfg)
    except Exception:  # noqa: BLE001 - 没有 ONNX 权重
        return {}
    try:
        for _ in range(2):
            backend.infer(image)
        samples = []
        for _ in range(10):
            stamp = time.perf_counter()
            backend.infer(image)
            samples.append((time.perf_counter() - stamp) * 1000.0)
    finally:
        backend.close()
    median_ms = statistics.median(samples)
    return {"model_ms_per_frame": round(median_ms, 1), "model_fps": round(1000.0 / median_ms, 1)}


def run(
    cases: Sequence[str],
    backend: str,
    out_dir: Path,
    onnx: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = load_config(overrides={"model.onnx": onnx} if onnx else None)
    bench: Dict[str, Any] = {}
    if backend == "onnx" and cases:
        first_video = resolve_path(str(load_label(cases[0])["video"]))
        if first_video.exists():
            bench = benchmark_model(first_video, cfg)
            print(f"[bench] 模型单帧 {bench.get('model_ms_per_frame')}ms ≈ {bench.get('model_fps')} FPS（进程刚启动）")
    rows: List[Dict[str, Any]] = []
    for case in cases:
        label = load_label(case)
        video = resolve_path(str(label["video"]))
        if not video.exists():
            print(f"[skip] {case}: 找不到 {label['video']}")
            continue
        print(f"[infer] {case} <- {label['video']}（{label.get('source_kind')}，backend={backend}）")
        started = time.perf_counter()
        outputs = infer_video(video, cfg, backend=backend, progress=True)
        elapsed = time.perf_counter() - started
        if not outputs:
            print(f"[skip] {case}: 没有输出")
            continue
        result = evaluate_case(case, outputs, label, elapsed)
        result["backend"] = backend
        rows.append(result)
        write_inference_log(case, outputs, out_dir)
        print(
            f"  -> 人数 MAE {result['people_mae']}，倒地召回 {result['fall_recall']}，"
            f"告警延迟 {result['fall_alarm_latency_sec']}s，{result['e2e_fps']} FPS"
        )

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "backend": backend,
        "data_source": "仓库内上传件（渲染场景 + 真实监控录屏），非现场实拍数据集",
        "disclaimer": "样本量极小（2 段），指标只用于暴露问题，不构成准确率承诺。",
        "model_benchmark": bench,
        "cases": rows,
        "aggregate": aggregate(rows),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "real_video_eval.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = render_markdown(report, out_dir)
    print(f"\n[ok] {json_path.name} / {md_path.name}")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="真实/非合成素材上的视觉评测")
    parser.add_argument("--cases", nargs="*", default=list(CASE_ORDER), choices=list(CASE_ORDER))
    parser.add_argument("--backend", default="onnx", choices=["onnx", "yolo", "synthetic"])
    parser.add_argument("--out-dir", default=None, help="默认 results/")
    parser.add_argument(
        "--onnx",
        default=None,
        help="显式指定 ONNX 权重（A/B 对比不同模型时用，如 models/yolo26n-pose.onnx）",
    )
    args = parser.parse_args(argv)

    out_dir = resolve_path(args.out_dir) if args.out_dir else RESULTS_DIR
    report = run(args.cases, args.backend, out_dir, onnx=args.onnx)
    print(json.dumps(report["aggregate"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
