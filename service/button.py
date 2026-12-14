"""自动识别电梯按钮面板（规则近似 · C）。

现实里没有现成的「电梯按钮」检测模型，这里用几何 + 亮斑规则做保守候选：

  1. 在门区左右两侧的搜索带里找（按钮面板基本都装在门旁）；门区未标定时
     退化成「整幅找」，否则没标门区的视频永远给不出按钮结论；
  2. 自适应阈值找「按钮亮斑」小连通域（圆形按钮比面板亮），按面积/长宽比过滤；
  3. 多种阈值参数各扫一遍（真实画面里按钮亮度跨度很大，单组参数会漏）；
  4. 把距离相近的 2 个以上亮斑聚成一簇，簇的包围盒外扩一点就是面板候选；
  5. 候选要满足面板面积、长宽比、高度范围、不贴画面边，才给出置信度；
  6. 跨帧做 **共识**（``PanelConsensus``）：同一位置的候选要连续出现若干帧
     才认定，单帧反光/水印凑出来的"面板"进不了结论；
  7. 找不到就返回 ``None`` —— 宁可显示「按钮未识别」，也不瞎猜一个位置。

所有坐标对外都是归一化的 ``[x1, y1, x2, y2]``（0-1），与 ``service.door`` 保持一致。
"""
from __future__ import annotations

import math
from collections import deque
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
# 不贴画面边：贴边的"亮斑簇"基本是水印、镜子反光、屏幕边缘
PANEL_EDGE_MARGIN = 0.04
# 面板在画面里的最大尺寸占比（超过就是墙/门/整块背景，不是按钮面板）
PANEL_MAX_WIDTH_RATIO = 0.30
PANEL_MAX_HEIGHT_RATIO = 0.50
# 面板是给人伸手按的，不可能贴地：底边低于这个比例（更靠画面下方）一律不信
PANEL_MAX_BOTTOM_Y = 0.75
PANEL_MIN_TOP_Y = 0.04

# 簇内亮斑间距（按缩放后 480 宽计）
CLUSTER_GAP_RATIO = 0.055
MIN_BLOBS = 2
MIN_CONFIDENCE = 0.55

# 多参数扫描：真实画面（逆光、暗角、鱼眼）里按钮的对比度差别很大，
# 单一组 (blockSize, C) 只覆盖一种亮度条件，漏检会直接导致"够不到按钮"永远不触发。
SCAN_PARAMS: Tuple[Tuple[int, int], ...] = ((21, 8), (15, 5), (31, 10), (25, 6))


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
    panels = detect_panels(frame, door, limit=1)
    return panels[0] if panels else None


def detect_panels(frame: Any, door: Any = None, limit: int = 3) -> List[ButtonPanel]:
    """单帧里找多个按钮面板候选（按置信度降序）。

    与 ``detect_panel`` 的区别：门区未标定时不再直接放弃，而是整幅搜索 ——
    真实上传视频里门区常常识别不出来，但按钮面板本身是稳定可见的。
    误检由 ``PanelConsensus`` 的跨帧共识来清理。
    """
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001
        return []

    try:
        height, width = frame.shape[:2]
    except Exception:  # noqa: BLE001
        return []
    if width < 160 or height < 120:
        return []

    identified = bool(getattr(door, "identified", False))
    bands_px = _search_bands(door, width, height) if identified else []
    bands = (
        [(band[0] / float(width), band[1] / float(width)) for band in bands_px]
        if bands_px
        else [(0.0, 1.0)]
    )

    scale = 480.0 / float(width)
    small = cv2.resize(frame, (int(round(width * scale)), int(round(height * scale))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sh, sw = gray.shape[:2]
    frame_area = float(sw * sh)
    blobs: List[Tuple[float, float, float, float]] = []
    for block, cval in SCAN_PARAMS:
        try:
            binary = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, block, cval
            )
            count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(binary, 8)
        except Exception:  # noqa: BLE001
            continue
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
            if not any(band[0] - 0.02 <= center_x <= band[1] + 0.02 for band in bands):
                continue
            blobs.append((x, y, x + w, y + h))

    if len(blobs) < MIN_BLOBS:
        return []

    candidates: List[ButtonPanel] = []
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
        if panel_w / float(sw) > PANEL_MAX_WIDTH_RATIO:
            continue
        if panel_h / float(sh) > PANEL_MAX_HEIGHT_RATIO:
            continue
        # 贴画面边（水印 / 屏幕边缘 / 镜子反光）一律不信
        if (
            x1 < PANEL_EDGE_MARGIN * sw
            or y1 < PANEL_EDGE_MARGIN * sh
            or x2 > (1.0 - PANEL_EDGE_MARGIN) * sw
            or y2 > (1.0 - PANEL_EDGE_MARGIN) * sh
        ):
            continue
        # 按钮面板是给人伸手按的：贴地（画面下沿）的亮斑簇不是面板
        if y2 / sh > PANEL_MAX_BOTTOM_Y or y1 / sh < PANEL_MIN_TOP_Y:
            continue
        center_y = (y1 + y2) / 2.0 / sh
        if not (PANEL_MIN_CENTER_Y <= center_y <= PANEL_MAX_CENTER_Y):
            continue
        # 置信度：亮斑数量（封顶 6） + 长宽比合理 + 面积适中 +（有门区时）靠近门
        count_score = min(1.0, len(members) / 6.0)
        aspect_score = 1.0 - min(1.0, abs(math.log(max(aspect, 1e-3))) / 1.6)
        area_score = 1.0 - min(
            1.0, abs(math.log(max(area_ratio, 1e-6) / 0.010)) / 1.8
        )
        if identified:
            center_x = (x1 + x2) / 2.0 / sw
            door_cx = (float(getattr(door, "x1", 0.0)) + float(getattr(door, "x2", 1.0))) / 2.0
            near_score = max(0.0, 1.0 - abs(center_x - door_cx) / 0.45)
            confidence = (
                0.40 * count_score
                + 0.25 * near_score
                + 0.20 * aspect_score
                + 0.15 * area_score
            )
        else:
            confidence = 0.45 * count_score + 0.30 * aspect_score + 0.25 * area_score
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
        candidates.append(panel)

    candidates.sort(key=lambda item: item.confidence, reverse=True)
    kept: List[ButtonPanel] = []
    for panel in candidates:
        if any(_panel_iou(panel, other) > 0.45 for other in kept):
            continue
        kept.append(panel)
        if len(kept) >= max(1, int(limit)):
            break
    return kept


def _panel_iou(a: ButtonPanel, b: ButtonPanel) -> float:
    ix = max(0.0, min(a.x2, b.x2) - max(a.x1, b.x1))
    iy = max(0.0, min(a.y2, b.y2) - max(a.y1, b.y1))
    inter = ix * iy
    union = a.width * a.height + b.width * b.height - inter
    return inter / union if union > 0 else 0.0


class PanelConsensus:
    """跨帧按钮面板共识：同一位置的候选要连续出现 min_hits 帧才认定。

    为什么必须跨帧：单帧里反光、水印、指示牌都能凑出一簇亮斑，而真正的按钮
    面板在画面里是**静止**的，会稳定地出现在同一位置。用"帧计数"而不是
    "候选计数"，重复候选不会把一个位置刷成高票。
    """

    def __init__(
        self,
        window: int = 40,
        min_hits: int = 3,
        iou_threshold: float = 0.35,
        min_confidence: float = 0.45,
    ) -> None:
        self._frames: deque = deque(maxlen=max(1, int(window)))
        self.min_hits = max(1, int(min_hits))
        self.iou_threshold = float(iou_threshold)
        self.min_confidence = float(min_confidence)

    def reset(self) -> None:
        self._frames.clear()

    @property
    def frames_seen(self) -> int:
        return len(self._frames)

    def add(self, panels: Sequence[ButtonPanel]) -> Optional[ButtonPanel]:
        self._frames.append([p for p in (panels or []) if p.confidence >= self.min_confidence])
        clusters: List[dict] = []
        for frame_index, frame_panels in enumerate(self._frames):
            for panel in frame_panels:
                for cluster in clusters:
                    if _panel_iou(panel, cluster["anchor"]) >= self.iou_threshold:
                        cluster["frames"].add(frame_index)
                        cluster["panels"].append(panel)
                        break
                else:
                    clusters.append(
                        {"anchor": panel, "frames": {frame_index}, "panels": [panel]}
                    )
        if not clusters:
            return None
        best = max(
            clusters,
            key=lambda c: (len(c["frames"]), max(p.confidence for p in c["panels"])),
        )
        if len(best["frames"]) < self.min_hits:
            return None
        panels = best["panels"]
        x1 = _median([p.x1 for p in panels])
        y1 = _median([p.y1 for p in panels])
        x2 = _median([p.x2 for p in panels])
        y2 = _median([p.y2 for p in panels])
        confidence = _median([p.confidence for p in panels])
        return ButtonPanel(
            float(x1),
            float(y1),
            float(x2),
            float(y2),
            round(float(confidence), 3),
            "auto",
        )


def _median(values: Sequence[float]) -> float:
    ordered = sorted(float(v) for v in values)
    if not ordered:
        return 0.0
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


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
        consensus = PanelConsensus(window=int(max_frames), min_hits=3)
        best: Optional[ButtonPanel] = None
        for index in range(int(max_frames)):
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            if door is None and index <= 20:
                door = door_svc.detect_candidate(frame)
            found = detect_panels(frame, door, limit=3)
            stable = consensus.add(found)
            if stable is not None:
                best = stable
                break
            if found and (best is None or found[0].confidence > best.confidence):
                best = found[0]
        return best
    finally:
        capture.release()
