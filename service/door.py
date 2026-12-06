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


def detect_candidate(frame: Any, min_confidence: float = AUTO_MIN_CONFIDENCE) -> Optional[DoorRoi]:
    """从单帧里找「双竖直门框」候选。

    只在证据足够强时返回（两张长竖直线、跨度 25%~80% 画幅、纵向重叠 ≥45% 画幅）；
    找不到就返回 None —— 宁可让上层显示「未识别」，也不瞎猜。
    """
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
                # 评分：纵向重叠为主，跨度接近半幅加分，线条强度为辅
                score = span * 1.6 + (1.0 - abs(gap / float(sw) - 0.45)) * 0.8
                score += (a["strength"] + b["strength"]) * 0.3
                if best is None or score > best[0]:
                    best = (score, left, right, max(a["y1"], b["y1"]), min(a["y2"], b["y2"]))
        if best is None:
            return None
        score, left, right, top, bottom = best
        confidence = max(0.0, min(1.0, score / 2.9))
        if confidence < min_confidence:
            return None
        return DoorRoi(
            left / float(sw),
            top / float(sh),
            right / float(sw),
            bottom / float(sh),
            (left + right) / 2.0 / float(sw),
            SOURCE_AUTO,
            confidence,
        )
    except Exception:  # noqa: BLE001 - 任何几何失败都退化为「未识别」
        return None
