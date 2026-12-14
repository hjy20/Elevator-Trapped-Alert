"""门区定位与「靠近门」度量（实时摄像头 + 上传视频共用）。

设计要点
--------
1. **门区不再写死「画面下部 1/3」**。解析优先级：
   `人工标定`（RT_DOOR_ROI / 看板点选 / 上传表单）→ `自动候选`（竖直线对）→ `未识别`。
2. **靠近门（door_approach）按距离算，不再用「框和底部条带重叠比例」**：
   取人体框底边中点相对门区 x 范围的水平距离，门区内=1.0，越远越低，0.35 画幅外=0.0。
3. 未识别门区时 `approach=0.0`，**不伪造**「靠近门 74%」这类数值。

本模块只依赖 cv2（函数内懒加载），顶层可被无 cv2 环境 import。
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Tuple

# 门区来源
SOURCE_CONFIGURED = "configured"
SOURCE_AUTO = "auto"
SOURCE_UNIDENTIFIED = "unidentified"

# 自动候选的接受阈值：低于它宁可「未识别」，也不给错的门区。
# 实测：宿舍/普通房间的竖直线（床梯、柜门）会拿到 0.7 左右，所以门槛必须高，
# 自动识别只作为「高置信兜底」；日常使用请点「标定门区」两下（一次即可）。
AUTO_MIN_CONFIDENCE = 0.90

# 门区合理性下限：电梯门在画面里不可能只占几个百分点。
# 手工/自动标定都套用这组阈值，避免一次误点把「贴门」判成 100% 并触发假告警。
MIN_ROI_WIDTH = 0.10
MIN_ROI_HEIGHT = 0.16
MIN_ROI_AREA = 0.02
MAX_ROI_AREA = 0.95
MIN_ROI_ASPECT = 0.20
MAX_ROI_ASPECT = 3.0


@dataclass(frozen=True)
class DoorRoi:
    """归一化门区：x1,y1,x2,y2 ∈ [0,1]，seam_x 为门缝中线（单开门取门框线）。"""

    x1: float
    y1: float
    x2: float
    y2: float
    seam_x: float = 0.5
    source: str = SOURCE_UNIDENTIFIED
    confidence: float = 0.0

    @property
    def identified(self) -> bool:
        return self.source in (SOURCE_CONFIGURED, SOURCE_AUTO)

    def as_tuple(self) -> Tuple[float, float, float, float, float]:
        return (self.x1, self.y1, self.x2, self.y2, self.seam_x)

    def as_public(self) -> Optional[list]:
        if not self.identified:
            return None
        return [round(self.x1, 4), round(self.y1, 4), round(self.x2, 4), round(self.y2, 4)]


UNIDENTIFIED = DoorRoi(0.0, 0.0, 0.0, 0.0, 0.5, SOURCE_UNIDENTIFIED, 0.0)


def parse_roi(raw: Any) -> Optional[DoorRoi]:
    """解析 `x1,y1,x2,y2[,seam_x]`（归一化）；非法返回 None。"""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parts = [float(item) for item in text.split(",")]
    except (TypeError, ValueError):
        return None
    if len(parts) not in (4, 5):
        return None
    if not all(0.0 <= item <= 1.0 for item in parts):
        return None
    x1, y1, x2, y2 = parts[:4]
    seam = parts[4] if len(parts) == 5 else (x1 + x2) / 2.0
    if not (x1 < x2 and y1 < y2 and x1 <= seam <= x2):
        return None
    return DoorRoi(x1, y1, x2, y2, seam, SOURCE_CONFIGURED, 1.0)


def approach(box: Sequence[float], door: DoorRoi, width: int, height: int) -> float:
    """人体框到门区的「靠近程度」0~1。

    - 框底边中点落在门区 x 范围内 → 1.0（已经站在门口）；
    - 越往两侧远离，线性衰减；水平距离 ≥ 0.35 画幅 → 0.0；
    - 门区未识别 → 0.0（未知就是不接近，避免伪造）。
    """
    if not door.identified or width <= 0:
        return 0.0
    x, _y, bw, _bh = [float(v) for v in box[:4]]
    feet_x = x + bw / 2.0
    left, right = door.x1 * width, door.x2 * width
    if left <= feet_x <= right:
        horiz = 0.0
    else:
        horiz = min(abs(feet_x - left), abs(feet_x - right))
    return max(0.0, min(1.0, 1.0 - horiz / (0.35 * float(width))))


def inside(box: Sequence[float], door: DoorRoi, width: int, height: int) -> bool:
    """框底边中点是否落在门区矩形内。"""
    if not door.identified:
        return False
    x, _y, bw, _bh = [float(v) for v in box[:4]]
    feet_x = x + bw / 2.0
    return door.x1 * width <= feet_x <= door.x2 * width


def plausible(roi: Optional[DoorRoi]) -> bool:
    """门区尺寸 / 长宽比是否像一扇门（拒绝误点造成的小方块）。"""
    if roi is None or not roi.identified:
        return False
    width = float(roi.x2 - roi.x1)
    height = float(roi.y2 - roi.y1)
    if width < MIN_ROI_WIDTH or height < MIN_ROI_HEIGHT:
        return False
    area = width * height
    if area < MIN_ROI_AREA or area > MAX_ROI_AREA:
        return False
    aspect = width / max(height, 1e-6)
    return MIN_ROI_ASPECT <= aspect <= MAX_ROI_ASPECT


def covered_by_people(
    roi: Optional[DoorRoi],
    boxes: Sequence[Sequence[float]],
    width: int,
    height: int,
    limit: float = 0.55,
) -> bool:
    """门区候选是否被人体框盖住太多（人不是门）。

    真实画面里最容易被误当成门的不是墙，而是**站着的人自己**：人的轮廓在
    整列亮度上就是两条竖直边界，自检时甚至能跟着人走动（实测某段鱼眼片子里
    "门"的 x1 从 0.31 一路跟着人滑到 0.20）。这类候选放进来会让「靠近门」
    恒为 1.0，进而把普通画面判成困人 —— 宁可不识别，也不能给假门区。
    """
    if roi is None or width <= 0 or height <= 0:
        return False
    rx1, ry1 = float(roi.x1) * width, float(roi.y1) * height
    rx2, ry2 = float(roi.x2) * width, float(roi.y2) * height
    area = max(1.0, (rx2 - rx1) * (ry2 - ry1))
    covered = 0.0
    for box in boxes or []:
        try:
            x, y, bw, bh = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        except (TypeError, ValueError, IndexError):
            continue
        ix = max(0.0, min(x + bw, rx2) - max(x, rx1))
        iy = max(0.0, min(y + bh, ry2) - max(y, ry1))
        covered += ix * iy
    return covered / area >= float(limit)


def _v_support(
    gray: Any, x: float, y1: float, y2: float, search_frac: float = 0.02,
    band: int = 4, thresh: int = 10,
) -> float:
    """竖直边界支持度；允许边界在 ±search_frac 画幅内弯曲（鱼眼 / 透视）。"""
    import numpy as np

    sh, sw = gray.shape[:2]
    x = int(round(x))
    span = max(2, int(search_frac * sw))
    ys = np.arange(max(0, int(y1)), min(sh, int(y2)), 2)
    if len(ys) < 4:
        return 0.0
    best = np.zeros(len(ys), dtype=np.int16)
    for offset in range(-span, span + 1, 2):
        xx = min(sw - band - 1, max(band, x + offset))
        diff = np.abs(
            gray[ys, xx + band].astype(np.int16) - gray[ys, xx - band].astype(np.int16)
        )
        best = np.maximum(best, diff)
    return float((best > thresh).mean())


def _h_support(
    gray: Any, y: float, x1: float, x2: float, band: int = 4, thresh: int = 10
) -> float:
    import numpy as np

    sh, sw = gray.shape[:2]
    y = int(round(y))
    if y - band < 0 or y + band >= sh:
        return 0.0
    xs = np.arange(max(0, int(x1)), min(sw, int(x2)), 2)
    if len(xs) < 4:
        return 0.0
    diff = np.abs(
        gray[y + band, xs].astype(np.int16) - gray[y - band, xs].astype(np.int16)
    )
    return float((diff > thresh).mean())


def _best_horizontal(
    gray: Any, y_start: float, y_end: float, x1: float, x2: float
) -> Optional[Tuple[int, float]]:
    """在指定纵向区间里找支持度最高的横线（门楣 / 地坎）。"""
    best = None
    for y in range(int(y_start), int(y_end)):
        support = _h_support(gray, y, x1, x2)
        if support >= 0.25 and (best is None or support > best[1]):
            best = (y, support)
    return best


def refine_roi(
    frame: Any,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    max_shift_x: float = 0.035,
    max_shift_y: float = 0.025,
) -> Optional[Tuple[float, float, float, float]]:
    """把人工框选的两条边吸附到最近的强边缘（门框 / 门缝），提升标定精度。

    返回 ``(x1, y1, x2, y2)``；frame 不可用时原样返回排序后的坐标。
    """
    left, right = sorted([float(x1), float(x2)])
    top, bottom = sorted([float(y1), float(y2)])
    if not (0.0 <= left < right <= 1.0 and 0.0 <= top < bottom <= 1.0):
        return None
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001
        return (left, top, right, bottom)
    try:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        height, width = gray.shape[:2]
        if width < 32 or height < 32:
            return (left, top, right, bottom)
        y_lo, y_hi = int(max(0, top * height)), int(min(height - 1, bottom * height))
        x_lo, x_hi = int(max(0, left * width)), int(min(width - 1, right * width))
        ys = np.arange(y_lo, y_hi, 2)
        xs = np.arange(x_lo, x_hi, 2)

        def snap_x(value: float) -> float:
            if len(ys) < 4:
                return value
            px = int(round(value * width))
            shift = max(2, int(max_shift_x * width))
            best_score, best_x = 0.0, px
            for cand in range(max(4, px - shift), min(width - 4, px + shift) + 1):
                diff = np.abs(
                    gray[ys, cand + 3].astype(np.int16) - gray[ys, cand - 3].astype(np.int16)
                )
                score = float(np.clip(diff, 0, 40).mean())
                if score > best_score:
                    best_score, best_x = score, cand
            return best_x / float(width) if best_score >= 6.0 else value

        def snap_y(value: float) -> float:
            if len(xs) < 4:
                return value
            py = int(round(value * height))
            shift = max(2, int(max_shift_y * height))
            best_score, best_y = 0.0, py
            for cand in range(max(4, py - shift), min(height - 4, py + shift) + 1):
                diff = np.abs(
                    gray[cand + 3, xs].astype(np.int16) - gray[cand - 3, xs].astype(np.int16)
                )
                score = float(np.clip(diff, 0, 40).mean())
                if score > best_score:
                    best_score, best_y = score, cand
            return best_y / float(height) if best_score >= 6.0 else value

        nl, nr = snap_x(left), snap_x(right)
        nt, nb = snap_y(top), snap_y(bottom)
        if nr - nl < 0.02 or nb - nt < 0.02:
            return (left, top, right, bottom)
        return (min(nl, nr), min(nt, nb), max(nl, nr), max(nt, nb))
    except Exception:  # noqa: BLE001
        return (left, top, right, bottom)


class DoorConsensus:
    """多帧门区共识：只接受在连续帧里反复出现、位置一致的门区。

    单帧里床梯 / 柜门 / 反光都可能凑出两条竖线；要求 ``min_hits`` 帧落在同一
    位置（IoU ≥ threshold），再做中位数合并，能显著压住一次性误检。
    """

    def __init__(
        self, window: int = 16, min_hits: int = 3,
        iou_threshold: float = 0.45, min_confidence: float = 0.0,
    ) -> None:
        self._items: deque = deque(maxlen=int(window))
        self.min_hits = max(1, int(min_hits))
        self.iou_threshold = float(iou_threshold)
        self.min_confidence = float(min_confidence)

    def reset(self) -> None:
        self._items.clear()

    @staticmethod
    def _iou(a: DoorRoi, b: DoorRoi) -> float:
        ix1, iy1 = max(a.x1, b.x1), max(a.y1, b.y1)
        ix2, iy2 = min(a.x2, b.x2), min(a.y2, b.y2)
        iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
        inter = iw * ih
        area_a = max(1e-9, (a.x2 - a.x1) * (a.y2 - a.y1))
        area_b = max(1e-9, (b.x2 - b.x1) * (b.y2 - b.y1))
        return inter / max(1e-9, area_a + area_b - inter)

    def add(self, roi: Optional[DoorRoi]) -> Optional[DoorRoi]:
        if roi is None or not roi.identified or not plausible(roi):
            return None
        if roi.confidence < self.min_confidence:
            return None
        self._items.append(roi)
        clusters = []
        for item in self._items:
            for cluster in clusters:
                if self._iou(item, cluster[0]) >= self.iou_threshold:
                    cluster.append(item)
                    break
            else:
                clusters.append([item])
        best = max(clusters, key=len)
        if len(best) < self.min_hits:
            return None
        xs1 = sorted(item.x1 for item in best)
        ys1 = sorted(item.y1 for item in best)
        xs2 = sorted(item.x2 for item in best)
        ys2 = sorted(item.y2 for item in best)
        seams = sorted(item.seam_x for item in best)
        mid = len(best) // 2
        confidence = min(
            0.99,
            sum(item.confidence for item in best) / float(len(best))
            + 0.02 * min(5, len(best)),
        )
        return DoorRoi(
            xs1[mid], ys1[mid], xs2[mid], ys2[mid], seams[mid],
            SOURCE_AUTO, round(float(confidence), 4),
        )


def _band_candidate(frame: Any, min_confidence: float) -> Optional[DoorRoi]:
    """按「竖直亮/暗带」找门：门与两侧墙面通常有稳定的整列亮度差。

    这条通路补上了纯 Hough 直线的短板：鱼眼镜头会把门框压弯，直线检测会漏，
    而整列中位亮度差仍然存在。只在对比度、边界支持、门楣/地坎都够强时返回。
    """
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    try:
        height, width = frame.shape[:2]
        if width < 160 or height < 120:
            return None
        scale = 480.0 / float(width)
        small = cv2.resize(
            frame, (int(round(width * scale)), int(round(height * scale)))
        )
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sh, sw = gray.shape[:2]
        y1, y2 = int(0.16 * sh), int(0.86 * sh)
        if y2 - y1 < 20:
            return None
        prof = np.median(gray[y1:y2].astype(np.float32), axis=0)
        prof = np.convolve(prof, np.ones(7) / 7.0, mode="same")
        deriv = np.convolve(
            prof, np.array([-1, -1, -1, 0, 1, 1, 1], dtype=np.float32), mode="same"
        )
        thr = max(5.0, float(np.percentile(np.abs(deriv), 94)))
        raw = [x for x in range(8, sw - 8) if abs(deriv[x]) >= thr]
        groups = []
        for x in raw:
            if groups and x - groups[-1][-1] <= 5:
                groups[-1].append(x)
            else:
                groups.append([x])
        edges = []
        for group in groups:
            x = max(group, key=lambda item: abs(deriv[item]))
            lo, hi = max(1, x - 4), min(sw - 1, x + 5)
            refined = max(range(lo, hi), key=lambda item: abs(prof[item + 1] - prof[item - 1]))
            edges.append(refined)
        edges = sorted(set(edges))
        best: Optional[DoorRoi] = None
        for i in range(len(edges)):
            for j in range(i + 1, len(edges)):
                xl, xr = edges[i], edges[j]
                gap = xr - xl
                if gap < 0.10 * sw or gap > 0.80 * sw:
                    continue
                # 贴着画面边缘的「门」多半是墙/柜体，宁可交给人工标定
                if xl < 0.03 * sw or xr > 0.95 * sw:
                    continue
                inside = (
                    float(np.mean(prof[xl + 5:xr - 4]))
                    if gap > 12 else float(prof[(xl + xr) // 2])
                )
                left_slice = prof[max(0, int(xl - 0.10 * sw)):max(1, xl - 3)]
                right_slice = prof[min(sw - 1, xr + 3):min(sw, int(xr + 0.10 * sw))]
                outside = [
                    float(np.mean(part)) for part in (left_slice, right_slice) if len(part)
                ]
                if not outside:
                    continue
                contrast = abs(inside - float(np.mean(outside)))
                if contrast < 10:
                    continue
                sup_l = _v_support(gray, xl, y1, y2)
                sup_r = _v_support(gray, xr, y1, y2)
                if min(sup_l, sup_r) < 0.30:
                    continue
                top_hit = _best_horizontal(gray, 0.04 * sh, 0.42 * sh, xl + 4, xr - 3)
                bot_hit = _best_horizontal(gray, 0.55 * sh, 0.97 * sh, xl + 4, xr - 3)
                ty = top_hit[0] if top_hit else int(0.10 * sh)
                by = bot_hit[0] if bot_hit else int(0.88 * sh)
                if by - ty < 0.30 * sh:
                    continue
                edge_score = (sup_l + sup_r) / 2.0
                contrast_score = min(1.0, contrast / 60.0)
                span_score = min(1.0, (by - ty) / (0.70 * sh))
                h_score = (
                    (top_hit[1] if top_hit else 0.0)
                    + (bot_hit[1] if bot_hit else 0.0)
                ) / 2.0
                width_score = max(0.0, 1.0 - abs(gap / sw - 0.42) / 0.58)
                confidence = (
                    0.30 * edge_score
                    + 0.25 * contrast_score
                    + 0.17 * span_score
                    + 0.15 * h_score
                    + 0.13 * width_score
                )
                if confidence < min_confidence:
                    continue
                roi = DoorRoi(
                    xl / float(sw), ty / float(sh), xr / float(sw), by / float(sh),
                    (xl + xr) / 2.0 / float(sw), SOURCE_AUTO, round(confidence, 4),
                )
                if not plausible(roi):
                    continue
                if best is None or roi.confidence > best.confidence:
                    best = roi
        return best
    except Exception:  # noqa: BLE001
        return None


def _line_pair_candidate(frame: Any, min_confidence: float) -> Optional[DoorRoi]:
    """Hough 双竖线候选（保留作为结构化画面的兜底）。"""
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return None
    try:
        height, width = frame.shape[:2]
        if width < 160 or height < 120:
            return None
        scale = 480.0 / float(width)
        small = cv2.resize(frame, (int(round(width * scale)), int(round(height * scale))))
        sh, sw = small.shape[:2]
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(gray, 50, 150)
        lines = cv2.HoughLinesP(
            edges,
            1,
            math.pi / 180.0,
            threshold=60,
            minLineLength=int(0.40 * sh),
            maxLineGap=int(0.10 * sh),
        )
        if lines is None:
            return None
        verticals = []
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            dx, dy = abs(int(x2) - int(x1)), abs(int(y2) - int(y1))
            if dy >= 0.40 * sh and dx <= 0.08 * dy:
                verticals.append(
                    (min(y1, y2), max(y1, y2), int((x1 + x2) / 2), dy / float(sh))
                )
        if len(verticals) < 2:
            return None
        tol = 0.02 * sw
        clusters = []
        for y1, y2, x, strength in sorted(verticals, key=lambda item: item[2]):
            for cluster in clusters:
                if abs(cluster["x"] - x) <= tol:
                    cluster["x"] = (cluster["x"] + x) / 2.0
                    cluster["y1"] = min(cluster["y1"], y1)
                    cluster["y2"] = max(cluster["y2"], y2)
                    cluster["strength"] = max(cluster["strength"], strength)
                    break
            else:
                clusters.append(
                    {"x": x, "y1": y1, "y2": y2, "strength": strength, "hits": 1}
                )
        best = None
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                a, b = clusters[i], clusters[j]
                left, right = sorted([a["x"], b["x"]])
                gap = right - left
                if gap < 0.25 * sw or gap > 0.80 * sw:
                    continue
                overlap = max(0, min(a["y2"], b["y2"]) - max(a["y1"], b["y1"]))
                span = overlap / float(sh)
                if span < 0.45:
                    continue
                score = span * 1.6 + (1.0 - abs(gap / float(sw) - 0.45)) * 0.8
                score += (a["strength"] + b["strength"]) * 0.3
                if best is None or score > best[0]:
                    best = (score, left, right, max(a["y1"], b["y1"]), min(a["y2"], b["y2"]))
        if best is None:
            return None
        score, left, right, top, bottom = best
        # 贴边候选多半是把墙/柜门当成门；精确优先，交给人工标定
        if left < 0.04 * sw or right > 0.96 * sw:
            return None
        base = max(0.0, min(1.0, score / 2.9))
        try:
            ys = range(max(0, int(top)), min(sh, int(bottom)), 2)
            contrasts = []
            for x in (left, right):
                values = [
                    abs(float(gray[y, x + 3]) - float(gray[y, x - 3]))
                    for y in ys
                    if 3 <= x - 3 and x + 3 < sw
                ]
                contrasts.extend(values)
            edge_score = min(1.0, (sum(contrasts) / max(1, len(contrasts))) / 45.0)
            h_score = (
                _h_support(gray, top, left, right)
                + _h_support(gray, bottom, left, right)
            ) / 2.0
            confidence = 0.78 * base + 0.14 * edge_score + 0.08 * h_score
        except Exception:  # noqa: BLE001
            confidence = base
        confidence = max(0.0, min(1.0, confidence))
        if confidence < min_confidence:
            return None
        roi = DoorRoi(
            left / float(sw), top / float(sh), right / float(sw), bottom / float(sh),
            (left + right) / 2.0 / float(sw), SOURCE_AUTO, round(confidence, 4),
        )
        return roi if plausible(roi) else None
    except Exception:  # noqa: BLE001 - 任何几何失败都退化为「未识别」
        return None


def detect_candidate(frame: Any, min_confidence: float = AUTO_MIN_CONFIDENCE) -> Optional[DoorRoi]:
    """从单帧里找门区候选（双竖线 + 整列亮度带两条通路）。

    只在证据足够强、且门区尺寸合理时返回；找不到就返回 None —— 宁可让上层
    显示「未识别」，也不给一个错的门区去触发假「贴门 / 卡门」。
    """
    best: Optional[DoorRoi] = None
    for detector in (_band_candidate, _line_pair_candidate):
        candidate = detector(frame, min_confidence)
        if candidate is not None and (best is None or candidate.confidence > best.confidence):
            best = candidate
    return best
