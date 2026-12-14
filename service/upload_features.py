"""用户上传真实视频 · 特征后端（C · T-UP-004/005）。

默认档 L2：`HeuristicBackend` —— 只用 cv2 稳定子集做前景统计，
  `person_count / door_approach / crowded` 来自连通域与门区占比；
  `fall_prob` 恒 0.0、`keypoints_ok` 恒 False（三层红线之一，见设计 6.5）。

可选档 L1：`PoseFeatureBackend` —— 复用 `vision.infer.infer_video`
  （侧车关键点或已安装的 yolo/onnx）；不可用时由 worker 降级 L2。

顶层只 import 标准库 + `service.upload` 纯函数 + `service.config`；
cv2/numpy 仅在 `extract()` 内懒加载。
"""
import json
import logging
import os
import time
from collections import deque
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from common.schema import PERSON_COUNT_MAX, VisionOut

from . import door_action as door_action_svc
from . import hand_stuck as hand_stuck_svc
from .upload import (
    UploadTimeout,
    _atomic_write_text,
    frame_step,
    resolve_door_roi,
    ts_of_frame,
)

# -- 真实监控画面的召回补救 -------------------------------------------------
# 电梯里的真实片子（俯视、逆光、人物躺卧）用 nano 姿态模型只按原图跑，
# 逐帧召回常掉到 10~20%，人数一断，状态机的 dwell 就永远攒不满 8 s。
# 这里做三件事，都只在「上传视频」这条离线链路里生效，实时链路不变：
#   1. 翻转 + 局部放大两路 TTA 检测，把漏检压下来（实测 17% -> 90%）；
#   2. 人数短断档填充（<= 1.5 s），避免单帧漏检把 dwell 归零；
#   3. 「持续倒地」姿态证据：2 s 窗口里出现过 >= 3 次躯干近水平/头低于髋，
#      就把该窗口的 fall_prob 抬到 0.85，让上层按晕倒上报。
TTA_SCALES: Tuple[float, ...] = (1.0, 1.6)
TTA_FLIP = True
# 真实电梯画面里人躺在地上属于 COCO 的少见视角，默认 0.25 阈值下召回只有一成多；
# 离线允许放到 0.12，误检由「5 帧中位数 + 1.5s 断档填充 + 8s 滞留」三道闸过滤。
DETECT_CONF = 0.12
DETECT_MIN_RATIO = 0.006
GAP_FILL_MS = 1500
LYING_ANGLE_DEG = 60.0
LYING_WINDOW_MS = 2000
LYING_MIN_HITS = 3
LYING_FALL_PROB = 0.85
# 关键点不可靠时的兜底：人躺在地上时检测框是「横的」。宽高比 >= 1.25 且够大，
# 1.5 s 内出现 >= 4 次，就按「横卧」计入倒地证据（实测该片能拿到 2.8 s 连续横框）。
WIDE_ASPECT = 1.25
WIDE_MIN_AREA_RATIO = 0.02
WIDE_MIN_HEIGHT_RATIO = 0.10
WIDE_WINDOW_MS = 1500
WIDE_MIN_HITS = 4
# 形状塌缩证据（vision.geometry 的 shape_lying）：鱼眼俯视下躯干角判不出来的片子，
# 靠"人压扁在画面里"来认。2 s 窗口里 2 次命中就够（采样 5 Hz，约 0.4 s）。
SHAPE_MIN_HITS = 2
# 紧急按钮：面板跨帧共识的最少命中帧、"够不到"需持续的时长
BUTTON_PANEL_MIN_HITS = 4
BUTTON_PANEL_SCAN_SAMPLES = 40
BUTTON_PERSIST_MS = 1500
# 门区自动识别沿用 `service.door.AUTO_MIN_CONFIDENCE`（0.90）。单帧 >=0.93 直接采纳，
# 否则进跨帧共识。曾经把它放松到 0.62 想让"靠近门"在更多片子上可用，结果每段片子都能
# 识别出一个"门"（其实是人的轮廓），而 door_approach 的抖动会误触发 door_open 旁证，
# 把"困人"整体判成"门开着"。结论：门区要么人工标定，要么高置信自动识别；不许猜。
DOOR_CANDIDATE_CONF = 0.90


def _nms_pairs(pairs: List[Tuple[Any, Any]], iou_thr: float = 0.5) -> List[Tuple[Any, Any]]:
    """按面积从大到小做一次 NMS，`pairs` 是 (box_xywh, keypoints) 列表。

    TTA 的三路（原图 / 1.6 倍中心放大 / 翻转）会把同一个人检出多次，而且不同缩放
    出来的框大小差得多（躺姿尤其明显），IoU 常常落在 0.5 以下 —— 只按 IoU 去重会
    留下"同一个人两条框"，看板就显示成 2 人。所以再加一条"小框基本落在大框里、且
    中心几乎重合"的判据（IoM > 0.7 且中心距 < 0.25×小框对角线），这类必然是同一
    个人的重复检测；两个真正并排的人中心不会这么近。
    """
    ordered = sorted(pairs, key=lambda item: float(item[0][2]) * float(item[0][3]), reverse=True)
    kept: List[Tuple[Any, Any]] = []
    for box, kp in ordered:
        x, y, w, h = (float(v) for v in box[:4])
        cx, cy = x + w / 2.0, y + h / 2.0
        diag = (w * w + h * h) ** 0.5
        drop = False
        for kb, _ in kept:
            kx, ky, kw, kh = (float(v) for v in kb[:4])
            ix = max(0.0, min(x + w, kx + kw) - max(x, kx))
            iy = max(0.0, min(y + h, ky + kh) - max(y, ky))
            inter = ix * iy
            union = w * h + kw * kh - inter
            if union > 0 and inter / union > iou_thr:
                drop = True
                break
            small = min(w * h, kw * kh)
            kdiag = (kw * kw + kh * kh) ** 0.5
            center_dist = ((cx - (kx + kw / 2.0)) ** 2 + (cy - (ky + kh / 2.0)) ** 2) ** 0.5
            if small > 0 and inter / small > 0.85:
                # 小框几乎完全嵌套在大框里 —— TTA 放大路裁出来的半身/局部框，
                # 必然是同一个人（真人并排时框不会互相嵌套）。
                drop = True
                break
            if (
                small > 0
                and inter / small > 0.7
                and center_dist < 0.45 * min(diag, kdiag)
            ):
                # 高嵌套且中心较近：躺姿时 TTA 放大路会把下肢/上半身单独检出，
                # 框比整个人小一号、中心偏 30~40% 对角线，这也必须是同一个人。
                drop = True
                break
        if not drop:
            kept.append((box, kp))
    return kept


def _detect_tta(detector: Any, image: Any) -> Tuple[List[Any], List[Any]]:
    """原图 + 翻转 + 1.6 倍中心放大，三路检测合并。没装 cv2 时退回单路。"""
    try:
        import cv2
    except Exception:  # noqa: BLE001 - 调用方已保证 cv2 可用
        return detector.detect(image)
    h, w = image.shape[:2]
    pairs: List[Tuple[Any, Any]] = []
    for scale in TTA_SCALES:
        if scale == 1.0:
            view = image
            x0 = y0 = 0
        else:
            cw, ch = int(w / scale), int(h / scale)
            if cw <= 8 or ch <= 8:
                continue
            x0, y0 = (w - cw) // 2, (h - ch) // 2
            view = cv2.resize(image[y0:y0 + ch, x0:x0 + cw], (w, h))
        boxes, kpts = detector.detect(view)
        if scale != 1.0:
            # 放大路必须把坐标回映射回原图，否则同一个人被当成不同位置的多个人，
            # 关键点也会整体偏移到画面外。view 是原图 [y0:y0+ch, x0:x0+cw] 放大 scale 倍。
            mapped_boxes = []
            for box in boxes:
                bx, by, bw_, bh_ = (float(v) for v in box[:4])
                mapped_boxes.append([bx / scale + x0, by / scale + y0, bw_ / scale, bh_ / scale])
            mapped_kpts = []
            for kp in kpts:
                mapped_kpts.append([
                    [float(p[0]) / scale + x0, float(p[1]) / scale + y0, float(p[2])]
                    for p in kp
                ])
            boxes, kpts = mapped_boxes, mapped_kpts
        pairs.extend(zip(boxes, kpts))
    if TTA_FLIP:
        boxes, kpts = detector.detect(cv2.flip(image, 1))
        for box, kp in zip(boxes, kpts):
            x, y, bw, bh = (float(v) for v in box[:4])
            flipped = [w - x - bw, y, bw, bh]
            mirrored = [[w - float(p[0]), float(p[1]), float(p[2])] for p in kp]
            pairs.append((flipped, mirrored))
    kept = _nms_pairs(pairs)
    return [item[0] for item in kept], [item[1] for item in kept]


def _fill_short_gaps(rows: List[VisionOut], hold_ms: int = GAP_FILL_MS) -> List[VisionOut]:
    """人数瞬时掉到 0 时，用上一段的有效人数补上（只看 <= hold_ms 的短断档）。"""
    out: List[VisionOut] = []
    last_ts: Optional[int] = None
    last_count = 0
    for row in rows:
        count = int(row.person_count)
        if (
            count <= 0
            and last_count > 0
            and last_ts is not None
            and int(row.ts) - last_ts <= hold_ms
        ):
            count = last_count
        out.append(replace(row, person_count=count))
        if int(row.person_count) > 0:
            last_ts = int(row.ts)
            last_count = int(row.person_count)
    return out


def _apply_lying_evidence(
    rows: List[VisionOut],
    lying_ts: List[int],
    wide_ts: Optional[List[int]] = None,
    shape_ts: Optional[List[int]] = None,
    window_ms: int = LYING_WINDOW_MS,
    min_hits: int = LYING_MIN_HITS,
    prob: float = LYING_FALL_PROB,
) -> List[VisionOut]:
    """持续倒地：窗口内出现足够多次「躯干近水平 / 头低于髋 / 横卧框」就抬 fall_prob。

    横卧框（人躺着时框是横的）不依赖关键点，命中时同时把 keypoints_ok 置真，
    否则上层「关键点可用」这道闸会把证据整个丢掉。

    ``shape_ts`` 是「身体在画面里被压扁」的形状证据（``vision.geometry`` 的
    shape_lying）：鱼眼俯视机位下躯干角永远是 0~20°，膝/踝又常被画面裁掉，
    这条证据是这类片子唯一能判出倒地的来源。命中时同样把 keypoints_ok 置真。
    """
    shape_ts = shape_ts or []
    if not lying_ts and not wide_ts and not shape_ts:
        return rows
    wide_ts = wide_ts or []
    out: List[VisionOut] = []
    for row in rows:
        ts = int(row.ts)
        # 只回看、不前瞻：用 |item-ts| 会让倒地证据"提前"出现（倒地前 2 s 就报），
        # 和时序层"必须持续"的口径相反。
        hits = sum(1 for item in lying_ts if 0 <= ts - item <= window_ms)
        wide_hits = sum(1 for item in wide_ts if 0 <= ts - item <= WIDE_WINDOW_MS)
        shape_hits = sum(1 for item in shape_ts if 0 <= ts - item <= window_ms)
        fall = float(row.fall_prob)
        kpts_ok = bool(row.keypoints_ok)
        if hits >= min_hits or shape_hits >= SHAPE_MIN_HITS:
            fall = max(fall, prob)
        if shape_hits >= SHAPE_MIN_HITS:
            kpts_ok = True
        if wide_hits >= WIDE_MIN_HITS:
            fall = max(fall, prob)
            kpts_ok = True
        if fall != float(row.fall_prob) or kpts_ok != bool(row.keypoints_ok):
            out.append(replace(row, fall_prob=fall, keypoints_ok=kpts_ok))
        else:
            out.append(row)
    return out

log = logging.getLogger("elevator.upload.features")

MIN_FG_RATIO = float(os.getenv("UPLOAD_MIN_FG_RATIO", "0.005"))
MIN_BLOB_AREA_RATIO = float(os.getenv("UPLOAD_MIN_BLOB_AREA_RATIO", "0.002"))
DOOR_FG_FULL = float(os.getenv("UPLOAD_DOOR_FG_FULL", "0.35"))
CROWDED_FG_FULL = float(os.getenv("UPLOAD_CROWDED_FG_FULL", "0.45"))
PART_FLUSH_FRAMES = 256
PROGRESS_EVERY = 32

VISION_FIELDS: Tuple[str, ...] = (
    "ts",
    "person_count",
    "fall_prob",
    "door_approach",
    "crowded",
    "keypoints_ok",
)


class FeatureDecodeError(Exception):
    """视频无法解码（上层转 422 UP_NOT_DECODABLE）。"""


class PoseUnavailable(Exception):
    """L1 依赖/权重/侧车不可用（worker 降级 L2）。"""


@dataclass(frozen=True)
class FeatureResult:
    rows: List[VisionOut]
    roi_source: str
    low_conf_count: int
    mode: str
    # 逐帧人体关键点（与 vision.json 同帧序），写 source_kpts.jsonl 供回放显示"每个人在哪"
    kpts_rows: List[dict] = field(default_factory=list)
    # 紧急按钮面板（归一化 x1,y1,x2,y2）与"够不到按钮"的帧时间戳
    button_box: Optional[List[float]] = None
    button_source: str = ""
    button_unreach_ts: List[int] = field(default_factory=list)
    # 「手/腕卡在门缝里」命中的帧时间戳（门区可信时才算）
    hand_stuck_ts: List[int] = field(default_factory=list)
    # 「持续贴门 + 同一人手从门缝向外拉开」同时成立的帧时间戳
    door_forced_ts: List[int] = field(default_factory=list)
    # 其中属于「双手反向撑开」的帧（更强的手势证据）
    door_forced_both_ts: List[int] = field(default_factory=list)
    # 整段里各姿态出现的次数（upright / crouch / lying / unknown），用于给告警补判据
    posture_counts: Dict[str, int] = field(default_factory=dict)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return float(low if value < low else high if value > high else value)


def _default_roi(width: int, height: int) -> List[int]:
    return [0, int(round(height * 2.0 / 3.0)), int(width), int(height)]


def write_vision_json(path: Path, rows: List[VisionOut]) -> None:
    """原子写逐帧六字段数组（`vision.json`），UTF-8 无 BOM。"""
    payload = [asdict(row) for row in rows]
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False))


def append_vision_part(path: Path, rows: List[VisionOut]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path), "a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(asdict(row), ensure_ascii=False))
            handle.write("\n")


def validate_vision_shape(rows: List[VisionOut], frames: int, start_ts_ms: int) -> None:
    """条数 = frames、首帧 ts = 录制起始时间、ts 严格递增。"""
    if len(rows) != int(frames):
        raise ValueError("vision rows %d != frames %d" % (len(rows), int(frames)))
    if not rows:
        raise ValueError("empty vision sequence")
    if int(rows[0].ts) != int(start_ts_ms):
        raise ValueError("vision first ts %s != start_ts_ms %s" % (rows[0].ts, start_ts_ms))
    for previous, current in zip(rows, rows[1:]):
        if int(current.ts) <= int(previous.ts):
            raise ValueError("vision ts not strictly increasing: %s -> %s" % (previous.ts, current.ts))


def validate_heuristic_vision(rows: List[VisionOut]) -> None:
    """L2 红线：fall_prob 全 0，keypoints_ok 全 False。"""
    for row in rows:
        if float(row.fall_prob) != 0.0:
            raise ValueError("heuristic fall_prob must be 0.0")
        if bool(row.keypoints_ok):
            raise ValueError("heuristic keypoints_ok must be False")


def detect_feature_mode(base_dir: Optional[Path] = None) -> Tuple[str, bool]:
    """运行时探测：只有依赖 + 非空权重同时成立才判 `pose`，否则 `heuristic`。"""
    from importlib.util import find_spec

    base = Path(base_dir) if base_dir is not None else Path(__file__).resolve().parent.parent
    weights = base / "models" / "yolov8n-pose.pt"
    onnx = base / "models" / "yolov8n-pose.onnx"
    if find_spec("ultralytics") is not None and weights.is_file() and weights.stat().st_size > 0:
        return "pose", True
    if find_spec("onnxruntime") is not None and onnx.is_file() and onnx.stat().st_size > 0:
        return "pose", True
    # cv2.dnn 可直接读 yolo26s / yolo11n-pose.onnx（与实时链路同一权重），不需要 ultralytics/onnxruntime
    if find_spec("cv2") is not None and any(
        (base / "models" / name).is_file() and (base / "models" / name).stat().st_size > 0
        for name in ("yolo26s-pose.onnx", "yolo11n-pose.onnx")
    ):
        return "pose", True
    return "heuristic", False


def load_kpts_sidecar(path: Path, frames: int) -> int:
    """校验 `source_kpts.jsonl`：17 点、ts 单调、帧号合法；返回行数。"""
    if not path.is_file():
        raise PoseUnavailable("缺少关键点侧车")
    count = 0
    previous_ts = -1
    with open(str(path), "r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            payload = json.loads(text)
            if not isinstance(payload, dict):
                raise ValueError("kpts row must be object")
            frame = int(payload.get("frame"))
            ts = int(payload.get("ts"))
            if frame < 0 or frame >= int(frames):
                raise ValueError("kpts frame out of range")
            if ts <= previous_ts:
                raise ValueError("kpts ts not strictly increasing")
            previous_ts = ts
            persons = payload.get("persons") or []
            for points in persons:
                if not isinstance(points, list) or len(points) != 17:
                    raise ValueError("kpts person must be 17 points")
                for point in points:
                    if not isinstance(point, (list, tuple)) or len(point) < 3:
                        raise ValueError("kpts point must be [x,y,conf]")
            count += 1
    if count == 0:
        raise ValueError("empty kpts sidecar")
    return count


class HeuristicBackend:
    """L2：前景减除 + 连通域 + 门区占比（`fall_prob` 唯一赋值点恒 0）。"""

    mode = "heuristic"

    def extract(
        self,
        video_path: Path,
        start_ts_ms: int,
        door_roi: Optional[List[int]],
        step: int,
        progress: Callable[[int, int], None],
        deadline: float,
        fps: Optional[float] = None,
        frames_total: int = 0,
        part_path: Optional[Path] = None,
    ) -> FeatureResult:
        try:
            import cv2
        except Exception as exc:  # noqa: BLE001
            raise FeatureDecodeError("cv2 不可用：%s" % type(exc).__name__)

        capture = cv2.VideoCapture(str(video_path))
        if not capture.isOpened():
            raise FeatureDecodeError("视频无法解码")
        rows: List[VisionOut] = []
        low_conf_count = 0
        index = 0
        step_value = max(1, int(step))
        try:
            width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps_value = float(fps if fps else (capture.get(cv2.CAP_PROP_FPS) or 0.0))
            if fps_value <= 0:
                fps_value = 25.0
            total = int(frames_total or capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if width <= 0 or height <= 0:
                raise FeatureDecodeError("视频尺寸无法读取")

            roi, roi_source = resolve_door_roi(door_roi, width, height)
            x1, y1, x2, y2 = roi
            door_area = max(1, (x2 - x1) * (y2 - y1))
            min_area = max(1.0, MIN_BLOB_AREA_RATIO * width * height)
            background = None
            try:
                background = cv2.createBackgroundSubtractorMOG2(
                    history=300, varThreshold=16, detectShadows=False
                )
            except Exception:  # noqa: BLE001 - 5.x 差异 → absdiff 回退
                background = None
            previous_gray = None
            last_count = 0
            empty_run = 0
            last_door = 0.0
            last_crowded = 0.0

            while True:
                if time.monotonic() > float(deadline):
                    raise UploadTimeout(rows, index)
                ok, image = capture.read()
                if not ok or image is None:
                    break
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                if index % step_value == 0:
                    mask = background.apply(gray) if background is not None else None
                    if previous_gray is None:
                        # 首帧只用于初始化背景模型，不产生前景（否则全黑视频也报“有人”）
                        mask = gray * 0
                    else:
                        diff = cv2.absdiff(previous_gray, gray)
                        _code, diff_mask = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
                        mask = diff_mask if mask is None else cv2.bitwise_or(mask, diff_mask)
                    previous_gray = gray
                    try:
                        mask = cv2.medianBlur(mask, 5)
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        _code, binary = cv2.threshold(mask, 200, 255, cv2.THRESH_BINARY)
                    except Exception:  # noqa: BLE001
                        binary = mask
                    fg_pixels = int(cv2.countNonZero(binary))
                    fg_ratio = fg_pixels / float(width * height)
                    contours = cv2.findContours(
                        binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                    )[0]
                    valid = [item for item in contours if cv2.contourArea(item) >= min_area]
                    if fg_ratio < MIN_FG_RATIO or not valid:
                        raw_count = 0
                        low_conf_count += 1
                    else:
                        raw_count = min(PERSON_COUNT_MAX, len(valid))
                    # 人数只增不减：残影造成的 1↔2 抖动会让 B 的状态机误判“有人走动”，
                    # 这里保持峰值，只有连续 25 个计算帧为空才视为空梯（约 2 s）。
                    if raw_count > last_count:
                        last_count = int(raw_count)
                        empty_run = 0
                    elif raw_count == 0:
                        empty_run += 1
                        if empty_run >= 25:
                            last_count = 0
                            empty_run = 0
                    else:
                        empty_run = 0
                    door_fg = int(cv2.countNonZero(binary[y1:y2, x1:x2]))
                    door_ratio = door_fg / float(door_area)
                    in_door = 0
                    for item in valid:
                        bx, by, bw, bh = cv2.boundingRect(item)
                        if by + bh >= y1 and by <= y2 and bx < x2 and bx + bw > x1:
                            in_door += 1
                    person_in_door = (in_door / float(last_count)) if last_count else 0.0
                    last_door = _clamp(
                        0.6 * (door_ratio / DOOR_FG_FULL) + 0.4 * person_in_door
                    )
                    last_crowded = _clamp(fg_ratio / CROWDED_FG_FULL)

                ts = ts_of_frame(start_ts_ms, fps_value, index)
                rows.append(
                    VisionOut(
                        ts=ts,
                        person_count=int(last_count),
                        fall_prob=0.0,
                        door_approach=float(last_door),
                        crowded=float(last_crowded),
                        keypoints_ok=False,
                    )
                )
                index += 1
                if part_path is not None and len(rows) % PART_FLUSH_FRAMES == 0:
                    append_vision_part(part_path, rows[-PART_FLUSH_FRAMES:])
                if index % PROGRESS_EVERY == 0:
                    progress(index, total or index)
            if part_path is not None:
                remainder = len(rows) % PART_FLUSH_FRAMES
                if remainder:
                    append_vision_part(part_path, rows[-remainder:])
        finally:
            capture.release()

        if index == 0:
            raise FeatureDecodeError("视频无法解码")
        return FeatureResult(
            rows=rows,
            roi_source=roi_source,
            low_conf_count=int(low_conf_count),
            mode=self.mode,
        )


class PoseFeatureBackend:
    """L1：复用 A 侧 `vision.infer.infer_video`（侧车关键点 / yolo / onnx）。"""

    mode = "pose"

    def extract(
        self,
        video_path: Path,
        start_ts_ms: int,
        door_roi: Optional[List[int]],
        step: int,
        progress: Callable[[int, int], None],
        deadline: float,
        fps: Optional[float] = None,
        frames_total: int = 0,
        part_path: Optional[Path] = None,
    ) -> FeatureResult:
        try:
            from vision.config import load_config
            from vision.infer import infer_video
        except Exception as exc:  # noqa: BLE001
            raise PoseUnavailable("视觉依赖不可用：%s" % type(exc).__name__)
        cfg = load_config()
        cfg.runtime.base_ts = int(start_ts_ms)
        cfg.runtime.frame_skip = max(1, int(step))
        try:
            rows = infer_video(str(video_path), cfg, backend="synthetic")
        except Exception as exc:  # noqa: BLE001
            raise PoseUnavailable("L1 推理失败：%s" % type(exc).__name__)
        if not rows:
            raise PoseUnavailable("L1 无输出")
        progress(len(rows), frames_total or len(rows))
        if time.monotonic() > float(deadline):
            raise UploadTimeout(rows, len(rows))
        return FeatureResult(
            rows=rows,
            roi_source="client" if door_roi else "default",
            low_conf_count=0,
            mode=self.mode,
        )


class Cv2PoseBackend:
    """L1（无侧车）：cv2.dnn + `models/yolo11n-pose.onnx` 实推理。

    与实时链路复用同一套检测/几何（`service.realtime._PoseDetector` +
    `vision.geometry` + `vision.temporal.FallFilter`），零新增依赖。
    真实上传视频因此能产出真实的 `fall_prob` / `keypoints_ok`。
    """

    mode = "pose"

    def extract(
        self,
        video_path: Path,
        start_ts_ms: int,
        door_roi: Optional[List[int]],
        step: int,
        progress: Callable[[int, int], None],
        deadline: float,
        fps: Optional[float] = None,
        frames_total: int = 0,
        part_path: Optional[Path] = None,
    ) -> FeatureResult:
        try:
            import cv2

            from vision.config import load_config as load_vision_config
            from vision.geometry import FallFeatures, Person, fall_features
            from vision.temporal import FallFilter

            from . import button as button_svc
            from . import door as door_svc
            from . import realtime as rt
        except Exception as exc:  # noqa: BLE001
            raise PoseUnavailable("姿态依赖不可用：%s" % type(exc).__name__)

        model_path = rt._pose_model_path()
        if model_path is None:
            raise PoseUnavailable("缺少姿态权重 models/yolo11n-pose.onnx")
        try:
            detector = rt._PoseDetector(model_path)
            try:
                detector.conf = float(DETECT_CONF)
                detector.min_ratio = float(DETECT_MIN_RATIO)
            except (AttributeError, TypeError, ValueError):
                pass
        except Exception as exc:  # noqa: BLE001
            raise PoseUnavailable("姿态权重加载失败：%s" % type(exc).__name__)

        capture = cv2.VideoCapture(str(video_path))
        if not capture.isOpened():
            raise FeatureDecodeError("视频无法解码")
        vcfg = load_vision_config()
        fall_filter = FallFilter(vcfg.fall)
        rows: List[VisionOut] = []
        index = 0
        step_value = max(1, int(step))
        last_count = 0
        last_fall = 0.0
        last_door = 0.0
        last_crowded = 0.0
        last_kpts_ok = False
        count_window: deque = deque(maxlen=5)
        kpts_rows: List[dict] = []
        last_persons: List[list] = []
        last_scores: List[float] = []
        last_fall_persons: List[float] = []
        last_door_persons: List[float] = []
        lying_ts: List[int] = []
        wide_ts: List[int] = []
        shape_ts: List[int] = []
        button_unreach_ts: List[int] = []
        hand_stuck_ts: List[int] = []
        door_forced_ts: List[int] = []
        door_forced_both_ts: List[int] = []
        posture_counts: Dict[str, int] = {}
        button_panel: Optional[Any] = None
        button_scan_samples = 0
        button_unreach_since = 0
        try:
            width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps_value = float(fps if fps else (capture.get(cv2.CAP_PROP_FPS) or 0.0))
            if fps_value <= 0:
                fps_value = 25.0
            total = int(frames_total or capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if width <= 0 or height <= 0:
                raise FeatureDecodeError("视频尺寸无法读取")
            # 姿态推理按 ~5 Hz 采样：600 s 长视频也能落在 600 s 任务预算内，
            # 倒地 3 s 窗口仍有约 15 个样本，足够 FallFilter 投票。
            sample_step = max(int(step_value), int(round(fps_value / 5.0)) or 1)
            # 门区：客户端表单坐标优先；否则多帧自动共识；都没有就标「未识别」。
            # 过小 / 过长条的门区直接视为无效，避免一次误标让「靠近门」恒为 1.0。
            if door_roi:
                _x1, _y1, _x2, _y2 = resolve_door_roi(door_roi, width, height)[0]
                door = door_svc.parse_roi(
                    "%.4f,%.4f,%.4f,%.4f"
                    % (_x1 / width, _y1 / height, _x2 / width, _y2 / height)
                )
                if door is not None and not door_svc.plausible(door):
                    log.info("upload_door_roi_implausible: 已忽略过小的门区标定")
                    door = None
            else:
                door = None
            if door is None:
                door = door_svc.UNIDENTIFIED
            roi_source = "client" if door.source == door_svc.SOURCE_CONFIGURED else door.source
            door_consensus = door_svc.DoorConsensus(window=20, min_hits=3)
            panel_consensus = button_svc.PanelConsensus(
                window=BUTTON_PANEL_SCAN_SAMPLES, min_hits=BUTTON_PANEL_MIN_HITS
            )
            hand_tracker = hand_stuck_svc.HandStuckTracker(
                hand_stuck_svc.HAND_STUCK_PERSIST_SEC
            )
            door_action_tracker = door_action_svc.DoorActionTracker()
            while True:
                if time.monotonic() > float(deadline):
                    raise UploadTimeout(rows, index)
                ok, image = capture.read()
                if not ok or image is None:
                    break
                ts = ts_of_frame(start_ts_ms, fps_value, index)
                if index % sample_step == 0:
                    boxes, kpts = _detect_tta(detector, image)
                    # 人数去噪：丢掉过小的残框，再取最近 5 个采样帧的中位数（压住单帧漏检）
                    # 另外过滤手机录屏里的 UI 元素（头像/按钮/水印）：这类框贴着画面边缘、
                    # 面积偏小、关键点可见数又少。真实电梯里的人几乎不会正正好好贴边站。
                    min_area = 0.002 * float(width * height)
                    valid_pairs = []
                    for box, kp in zip(boxes, kpts):
                        bx, by, bw_, bh_ = (float(v) for v in box[:4])
                        if bw_ * bh_ < min_area:
                            continue
                        visible = sum(1 for p in kp if float(p[2]) > vcfg.fall.kpt_conf)
                        near_edge = (bx <= 0.02 * width or by <= 0.02 * height
                                     or bx + bw_ >= 0.98 * width or by + bh_ >= 0.98 * height)
                        # 贴边且面积小于画面 3% 的，判为手机录屏的 UI 元素（头像/按钮/水印），
                        # 正常乘梯的人即便贴边也不会这么小。真人倒地时躯干横向也远超 3%。
                        if near_edge and bw_ * bh_ < 0.03 * float(width * height):
                            continue
                        valid_pairs.append((box, kp))
                    # 弱检测：可见关键点少、面积又小 —— 这类基本都是 TTA 裁出来的碎片或
                    # 背景误检（实测：躺姿那段 1.6× 放大路会切出"半个人"；画面顶部的
                    # 显示屏会被检成一个 6 点的小人）。只在还留得下强检测时才丢，避免把
                    # 远处的小人整帧清空。
                    if len(valid_pairs) > 1:
                        strong = [
                            (box, kp)
                            for box, kp in valid_pairs
                            if sum(1 for p in kp if float(p[2]) > vcfg.fall.kpt_conf) >= 10
                            or float(box[2]) * float(box[3]) >= 0.015 * float(width * height)
                        ]
                        if strong:
                            valid_pairs = strong
                    # 门区自动识别：单帧要极高置信（>=0.93）才直接采纳，否则只进跨帧共识；
                    # 候选被人体框盖住一半以上直接丢（那种"门"其实是站着的人）。
                    # 注意：不要把门槛放松到 0.9 以下 —— 实测放松后每段片子都能"识别"出门区，
                    # 但那是人的轮廓；而 door_approach 一动，`door_open` 旁证（人数/贴门下降）
                    # 就会误触发，把"困人"判成"门开着"，困人结论整体丢失。
                    if not door.identified and index <= 150:
                        candidate = door_svc.detect_candidate(
                            image, min_confidence=DOOR_CANDIDATE_CONF
                        )
                        if candidate is not None and not door_svc.covered_by_people(
                            candidate, [box for box, _kp in valid_pairs], width, height
                        ):
                            accepted = (
                                candidate
                                if candidate.confidence >= 0.93
                                else door_consensus.add(candidate)
                            )
                            if accepted is not None:
                                door = accepted
                                roi_source = door.source
                                log.info(
                                    "upload_door_auto source=%s conf=%.2f",
                                    door.source,
                                    door.confidence,
                                )
                    count_window.append(min(PERSON_COUNT_MAX, len(valid_pairs)))
                    ordered_counts = sorted(count_window)
                    merged = FallFeatures()
                    visible_best = 0
                    door_best = 0.0
                    area = 0.0
                    frame_persons: List[list] = []
                    frame_scores: List[float] = []
                    frame_fall: List[float] = []
                    frame_door: List[float] = []
                    frame_fallen: List[bool] = []
                    for box, kp in valid_pairs:
                        person = Person(
                            keypoints=kp,
                            bbox=[box[0], box[1], box[0] + box[2], box[1] + box[3]],
                        )
                        feat = fall_features(person, vcfg.fall, (width, height))
                        merged.evaluable = merged.evaluable or feat.evaluable
                        merged.suspect = merged.suspect or feat.suspect
                        merged.crouch_like = merged.crouch_like or feat.crouch_like
                        merged.shape_lying = merged.shape_lying or feat.shape_lying
                        if feat.evaluable:
                            posture_counts[feat.posture] = posture_counts.get(feat.posture, 0) + 1
                        frame_fallen.append(bool(feat.suspect and feat.evaluable))
                        visible = int(sum(1 for point in kp if float(point[2]) > vcfg.fall.kpt_conf))
                        visible_best = max(visible, visible_best)
                        approach = door_svc.approach(box, door, width, height)
                        door_best = max(door_best, approach)
                        area += float(box[2]) * float(box[3])
                        frame_persons.append(
                            [
                                [round(float(point[0]), 1), round(float(point[1]), 1), round(float(point[2]), 3)]
                                for point in kp
                            ]
                        )
                        confs = [float(point[2]) for point in kp if float(point[2]) > 0.3]
                        frame_scores.append(round(sum(confs) / len(confs), 3) if confs else 0.0)
                        frame_fall.append(round(float(rt._fall_metrics(box, kp, width, height)[0]), 3))
                        frame_door.append(round(float(approach), 3) if door.identified else -1.0)
                    last_persons = frame_persons
                    last_scores = frame_scores
                    last_fall_persons = frame_fall
                    last_door_persons = frame_door
                    last_count = int(ordered_counts[len(ordered_counts) // 2])
                    last_fall = float(fall_filter.update(ts, merged))
                    last_door = _clamp(door_best)
                    last_crowded = _clamp((area / float(max(1, width * height))) / CROWDED_FG_FULL)
                    last_kpts_ok = visible_best >= int(vcfg.fall.min_visible_kpts)
                    # 倒地姿态证据：与「站->倒」的过渡无关，人已经躺着了也要认
                    if merged.evaluable and (
                        (merged.angle_deg is not None and float(merged.angle_deg) >= LYING_ANGLE_DEG)
                        or bool(merged.head_below_hip)
                        or bool(merged.shape_lying)
                    ):
                        lying_ts.append(int(ts))
                    if merged.shape_lying:
                        shape_ts.append(int(ts))
                    for box, _kp in valid_pairs:
                        bw, bh = float(box[2]), float(box[3])
                        if bh <= 0:
                            continue
                        area_ratio = (bw * bh) / float(max(1, width * height))
                        if (
                            bw / bh >= WIDE_ASPECT
                            and area_ratio >= WIDE_MIN_AREA_RATIO
                            and bh >= WIDE_MIN_HEIGHT_RATIO * float(height)
                        ):
                            wide_ts.append(int(ts))
                            break
                    # ---- 紧急按钮：先跨帧共识出面板块，再判"够不够得到" ----
                    if button_panel is None and button_scan_samples < BUTTON_PANEL_SCAN_SAMPLES:
                        button_scan_samples += 1
                        candidates = button_svc.detect_panels(
                            image, door if door.identified else None, limit=3
                        )
                        stable = panel_consensus.add(candidates)
                        if stable is not None:
                            button_panel = stable
                            log.info(
                                "upload_button_panel conf=%.2f box=%s",
                                button_panel.confidence,
                                button_panel.as_public(),
                            )
                    unreach_now = False
                    if valid_pairs:
                        # 只用「倒地 + 手没举过肩线」推断：自动识别出来的按钮面板在
                        # 真实片子里经常落在人身上/地面上，拿它判"够得到"反而会把
                        # 真结论压掉。人工标定过的面板走实时链路（标定值才有意义）。
                        unreach_now = any(
                            rt._fallen_without_reach(
                                kp,
                                box,
                                frame_fallen[index_person] if index_person < len(frame_fallen) else False,
                            )
                            for index_person, (box, kp) in enumerate(valid_pairs)
                        )
                    if unreach_now:
                        if not button_unreach_since:
                            button_unreach_since = int(ts)
                        elif int(ts) - button_unreach_since >= BUTTON_PERSIST_MS:
                            button_unreach_ts.append(int(ts))
                    else:
                        button_unreach_since = 0
                    # ---- 手卡门：手腕持续卡在门缝带里（门区必须可信）----
                    hand_hit = None
                    if hand_stuck_svc.door_trusted_for_hand_stuck(door):
                        for _box, kp in valid_pairs:
                            candidate = hand_stuck_svc.hand_in_seam(kp, door, width, height)
                            if candidate is not None and (
                                hand_hit is None or candidate.dx_ratio < hand_hit.dx_ratio
                            ):
                                hand_hit = candidate
                    if hand_tracker.push(int(ts), hand_hit):
                        hand_stuck_ts.append(int(ts))

                    # 贴门 + 扒门动作：逐人计算，避免 A 贴门、B 抬手被拼成一条告警。
                    action_people = []
                    for person_index, (box, kp) in enumerate(valid_pairs):
                        approach = door_svc.approach(box, door, width, height)
                        wrist_samples = []
                        for wrist in (9, 10):
                            try:
                                if float(kp[wrist][2]) >= 0.30:
                                    wrist_samples.append(
                                        (wrist, float(kp[wrist][0]), float(kp[wrist][1]))
                                    )
                            except (TypeError, ValueError, IndexError):
                                continue
                        action_people.append((person_index, approach, wrist_samples, box))
                    action = door_action_tracker.push(
                        int(ts), action_people, door, width, height
                    )
                    if action.forced:
                        door_forced_ts.append(int(ts))
                        if action.event_both is not None:
                            door_forced_both_ts.append(int(ts))
                # 每帧都写一条关键点（未采样的帧沿用上一帧），供回放逐帧显示每个人
                kpts_rows.append(
                    {
                        "frame": int(index),
                        "ts": int(ts),
                        "persons": last_persons,
                        "scores": last_scores,
                        "fall": last_fall_persons,
                        "door": last_door_persons,
                    }
                )
                rows.append(
                    VisionOut(
                        ts=ts,
                        person_count=int(last_count),
                        fall_prob=float(last_fall),
                        door_approach=float(last_door),
                        crowded=float(last_crowded),
                        keypoints_ok=bool(last_kpts_ok),
                    )
                )
                index += 1
                if index % PROGRESS_EVERY == 0:
                    progress(index, total or index)
        finally:
            capture.release()

        if index == 0:
            raise FeatureDecodeError("视频无法解码")
        # 召回补救：断档填充 + 持续倒地，只在写盘前做一次，判决仍走原来的规则
        rows = _fill_short_gaps(rows)
        rows = _apply_lying_evidence(rows, lying_ts, wide_ts, shape_ts)
        progress(index, total or index)
        return FeatureResult(
            rows=rows,
            roi_source=str(roi_source),
            low_conf_count=0,
            mode=self.mode,
            kpts_rows=kpts_rows,
            button_box=None if button_panel is None else button_panel.as_public(),
            button_source="" if button_panel is None else str(button_panel.source),
            button_unreach_ts=button_unreach_ts,
            hand_stuck_ts=hand_stuck_ts,
            door_forced_ts=door_forced_ts,
            door_forced_both_ts=door_forced_both_ts,
            posture_counts=posture_counts,
        )


def stabilize_vision_counts(rows: List[VisionOut], hold_ms: int = 5000) -> List[VisionOut]:
    """视频人数锁存：上升立即生效，下降需连续 hold_ms 低于当前值（与实时同口径）。"""
    from .counting import CountStabilizer

    stab = CountStabilizer(hold_ms=hold_ms)
    stable: List[VisionOut] = []
    for row in rows:
        count = stab.update(row.person_count, row.ts)
        if count == int(row.person_count):
            stable.append(row)
        else:
            stable.append(
                VisionOut(
                    ts=int(row.ts),
                    person_count=int(count),
                    fall_prob=float(row.fall_prob),
                    door_approach=float(row.door_approach),
                    crowded=float(row.crowded),
                    keypoints_ok=bool(row.keypoints_ok),
                )
            )
    return stable


def make_backend(mode: str, video_path: Optional[Path] = None) -> Any:
    """`pose` 优先用侧车（合成/已导出关键点）；没有侧车就走 cv2.dnn 实推理。"""
    if str(mode).lower() != "pose":
        return HeuristicBackend()
    if video_path is not None:
        video = Path(video_path)
        if video.with_name(video.stem + "_kpts.jsonl").is_file():
            return PoseFeatureBackend()
    return Cv2PoseBackend()


def extract_rows(
    mode: str,
    video_path: Path,
    start_ts_ms: int,
    door_roi: Optional[List[int]],
    fps: float,
    frames_total: int,
    deadline: float,
    progress: Callable[[int, int], None],
    part_path: Optional[Path] = None,
) -> FeatureResult:
    """统一入口：L1 不可用自动降级 L2（只影响本件）。"""
    backend = make_backend(mode, video_path)
    try:
        result = backend.extract(
            video_path=video_path,
            start_ts_ms=start_ts_ms,
            door_roi=door_roi,
            step=frame_step(),
            progress=progress,
            deadline=deadline,
            fps=fps,
            frames_total=frames_total,
            part_path=part_path,
        )
        if result.mode == "pose":
            # 视频里的人数同样锁存：确定后不因单帧漏检跳变（与实时同口径）
            result = FeatureResult(
                rows=stabilize_vision_counts(result.rows),
                roi_source=result.roi_source,
                low_conf_count=result.low_conf_count,
                mode=result.mode,
                kpts_rows=result.kpts_rows,
                button_box=result.button_box,
                button_source=result.button_source,
                button_unreach_ts=result.button_unreach_ts,
                hand_stuck_ts=result.hand_stuck_ts,
                door_forced_ts=result.door_forced_ts,
                door_forced_both_ts=result.door_forced_both_ts,
                posture_counts=result.posture_counts,
            )
        return result
    except (PoseUnavailable, ValueError) as exc:
        if backend.mode != "pose":
            raise
        log.warning("upload_pose_degraded reason=%s", type(exc).__name__)
        return HeuristicBackend().extract(
            video_path=video_path,
            start_ts_ms=start_ts_ms,
            door_roi=door_roi,
            step=frame_step(),
            progress=progress,
            deadline=deadline,
            fps=fps,
            frames_total=frames_total,
            part_path=part_path,
        )
