"""自动识别电梯按钮面板（规则近似 · C）。

现实里没有现成的「电梯按钮」检测模型，这里用几何 + 亮斑规则做保守候选：

  1. 只在门区左右两侧的搜索带里找（按钮面板基本都装在门旁）；
  2. 自适应阈值找「按钮亮斑」小连通域（圆形按钮比面板亮），按面积/长宽比过滤；
  3. 把距离相近的 2 个以上亮斑聚成一簇，簇的包围盒外扩一点就是面板候选；
  4. 候选要满足面板面积、长宽比、高度范围、离门够近，才给出置信度；
  5. 找不到就返回 ``None`` —— 宁可显示「按钮未识别」，也不瞎猜一个位置。

所有坐标对外都是归一化的 ``[x1, y1, x2, y2]``（0-1），与 ``service.door`` 保持一致。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

# 搜索带：门区左右各外扩 3%~40% 画幅
SEARCH_NEAR = 0.03
SEARCH_FAR = 0.40

# 亮斑（按钮）过滤（按缩放后 480 宽计）
BLOB_MIN_AREA_RATIO = 0.00002   # 画幅占比
BLOB_MAX_AREA_RATIO = 0.0025
BLOB_MIN_ASPECT = 0.45
BLOB_MAX_ASPECT = 2.2

# 面板候选过滤
PANEL_MIN_AREA_RATIO = 0.0015
PANEL_MAX_AREA_RATIO = 0.060
PANEL_MIN_ASPECT = 0.25
PANEL_MAX_ASPECT = 3.2
PANEL_MIN_CENTER_Y = 0.18
PANEL_MAX_CENTER_Y = 0.88

# 簇内亮斑间距（按缩放后 480 宽计）
CLUSTER_GAP_RATIO = 0.055
MIN_BLOBS = 2
MIN_CONFIDENCE = 0.55


@dataclass(frozen=True)
class ButtonPanel:
    """归一化按钮面板区域。"""

    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float = 0.0
    source: str = "auto"

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    def as_public(self) -> List[float]:
        return [
            round(self.x1, 4),
            round(self.y1, 4),
            round(self.x2, 4),
            round(self.y2, 4),
        ]

    def contains(self, x: float, y: float) -> bool:
        return self.x1 <= x <= self.x2 and self.y1 <= y <= self.y2


def parse_button_roi(raw: Any, width: int, height: int) -> Optional[ButtonPanel]:
    """解析客户端 / 配置里的按钮区 `x1,y1,x2,y2`（像素），转归一化。"""
    text = str(raw or "").strip()
    if not text or width <= 0 or height <= 0:
        return None
    try:
        parts = [float(item) for item in text.split(",")]
    except (TypeError, ValueError):
        return None
    if len(parts) != 4:
        return None
    x1, y1, x2, y2 = parts
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        return None
    return ButtonPanel(
        x1 / float(width),
        y1 / float(height),
        x2 / float(width),
        y2 / float(height),
        1.0,
        "client",
    )


def _cluster_blobs(
    blobs: Sequence[Tuple[float, float, float, float]], gap: float
) -> List[List[int]]:
    """按中心距离把亮斑聚成簇（并查集），返回每簇的索引列表。"""
    count = len(blobs)
    if count == 0:
        return []
    parent = list(range(count))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for i in range(count):
        cx_i = (blobs[i][0] + blobs[i][2]) / 2.0
        cy_i = (blobs[i][1] + blobs[i][3]) / 2.0
        for j in range(i + 1, count):
            cx_j = (blobs[j][0] + blobs[j][2]) / 2.0
            cy_j = (blobs[j][1] + blobs[j][3]) / 2.0
            if math.hypot(cx_i - cx_j, cy_i - cy_j) <= gap:
                root_i, root_j = find(i), find(j)
                if root_i != root_j:
                    parent[root_j] = root_i

    groups: dict = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(index)
    return [members for members in groups.values() if members]


def _search_bands(door: Any, width: int, height: int) -> List[Tuple[int, int]]:
    """门区左右两条竖直搜索带（像素 x 范围）。"""
    near = SEARCH_NEAR * width
    far = SEARCH_FAR * width
    left_edge = float(getattr(door, "x1", 0.0)) * width
    right_edge = float(getattr(door, "x2", 0.0)) * width
    bands: List[Tuple[int, int]] = []
    left = (int(max(0, left_edge - far)), int(max(0, left_edge - near)))
    right = (int(min(width, right_edge + near)), int(min(width, right_edge + far)))
    if left[1] - left[0] >= 0.04 * width:
        bands.append(left)
    if right[1] - right[0] >= 0.04 * width:
        bands.append(right)
    return bands


def detect_panel(frame: Any, door: Any) -> Optional[ButtonPanel]:
    """从单帧里找按钮面板候选；证据不足返回 None。

    ``frame`` 为 BGR ndarray，``door`` 为 ``service.door.DoorRoi``（归一化）。
    """
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001
        return None

    try:
        height, width = frame.shape[:2]
    except Exception:  # noqa: BLE001
        return None
    if width < 160 or height < 120:
        return None
    if not getattr(door, "identified", False):
        return None

    bands = _search_bands(door, width, height)
    if not bands:
        return None

    scale = 480.0 / float(width)
    small = cv2.resize(frame, (int(round(width * scale)), int(round(height * scale))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sh, sw = gray.shape[:2]
    try:
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 21, 8
        )
    except Exception:  # noqa: BLE001
        return None
    try:
        count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(binary, 8)
    except Exception:  # noqa: BLE001
        return None

    frame_area = float(sw * sh)
    blobs: List[Tuple[float, float, float, float]] = []
    for index in range(1, int(count)):
        x, y, w, h, area = (
            float(stats[index][0]),
            float(stats[index][1]),
            float(stats[index][2]),
            float(stats[index][3]),
            float(stats[index][4]),
        )
        if w < 2 or h < 2:
            continue
        ratio = area / frame_area
        if not (BLOB_MIN_AREA_RATIO <= ratio <= BLOB_MAX_AREA_RATIO):
            continue
        aspect = w / max(1.0, h)
        if not (BLOB_MIN_ASPECT <= aspect <= BLOB_MAX_ASPECT):
            continue
        center_x = (x + w / 2.0) / sw
        center_y = (y + h / 2.0) / sh
        if not (PANEL_MIN_CENTER_Y <= center_y <= PANEL_MAX_CENTER_Y):
            continue
        in_band = any(
            band[0] / float(sw) - 0.02 <= center_x <= band[1] / float(sw) + 0.02
            for band in bands
        )
        if not in_band:
            continue
        blobs.append((x, y, x + w, y + h))

    if len(blobs) < MIN_BLOBS:
        return None

    best: Optional[Tuple[float, ButtonPanel]] = None
    for members in _cluster_blobs(blobs, CLUSTER_GAP_RATIO * sw):
        if len(members) < MIN_BLOBS:
            continue
        xs1 = [blobs[i][0] for i in members]
        ys1 = [blobs[i][1] for i in members]
        xs2 = [blobs[i][2] for i in members]
        ys2 = [blobs[i][3] for i in members]
        pad_x = 0.35 * (max(xs2) - min(xs1))
        pad_y = 0.35 * (max(ys2) - min(ys1))
        x1 = max(0.0, min(xs1) - pad_x)
        y1 = max(0.0, min(ys1) - pad_y)
        x2 = min(float(sw), max(xs2) + pad_x)
        y2 = min(float(sh), max(ys2) + pad_y)
        panel_w = x2 - x1
        panel_h = y2 - y1
        if panel_w <= 1 or panel_h <= 1:
            continue
        area_ratio = (panel_w * panel_h) / frame_area
        if not (PANEL_MIN_AREA_RATIO <= area_ratio <= PANEL_MAX_AREA_RATIO):
            continue
        aspect = panel_w / panel_h
        if not (PANEL_MIN_ASPECT <= aspect <= PANEL_MAX_ASPECT):
            continue
        center_y = (y1 + y2) / 2.0 / sh
        if not (PANEL_MIN_CENTER_Y <= center_y <= PANEL_MAX_CENTER_Y):
            continue
        # 置信度：亮斑数量（封顶 6） + 靠近门 + 长宽比合理
        count_score = min(1.0, len(members) / 6.0)
        center_x = (x1 + x2) / 2.0 / sw
        door_cx = (float(getattr(door, "x1", 0.0)) + float(getattr(door, "x2", 1.0))) / 2.0
        near_score = max(0.0, 1.0 - abs(center_x - door_cx) / 0.45)
        aspect_score = 1.0 - min(1.0, abs(math.log(max(aspect, 1e-3))) / 1.6)
        confidence = 0.45 * count_score + 0.35 * near_score + 0.20 * aspect_score
        if confidence < MIN_CONFIDENCE:
            continue
        panel = ButtonPanel(
            x1 / sw,
            y1 / sh,
            x2 / sw,
            y2 / sh,
            round(float(confidence), 3),
            "auto",
        )
        if best is None or panel.confidence > best[1].confidence:
            best = (confidence, panel)
    return best[1] if best is not None else None


def detect_panel_from_video(path: Any, max_frames: int = 60) -> Optional[ButtonPanel]:
    """从视频前若干帧里找按钮面板（取置信度最高、出现最稳的一个）。"""
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return None
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return None
    try:
        from . import door as door_svc

        door = None
        best: Optional[ButtonPanel] = None
        for index in range(int(max_frames)):
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            if door is None:
                door = door_svc.detect_candidate(frame)
                if door is None or not door.identified:
                    return None
            panel = detect_panel(frame, door)
            if panel is not None and (best is None or panel.confidence > best.confidence):
                best = panel
        return best
    finally:
        capture.release()