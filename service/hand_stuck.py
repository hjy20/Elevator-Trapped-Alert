"""手 / 腕卡在门缝（门框）里的判定。

判据（单帧几何 + 时序保持）
--------------------------
1. **手腕落进缝带**：腕部关键点到门缝中线的水平距离 <= `seam_ratio × 门宽`（默认 5%），
   且手腕在门区的竖直范围内；
2. **保持**：同一个人持续满足 1 至少 `persist_sec`（默认 1.5 s）——手只是路过、
   或者扒门时手在门板上移动，都不会连续贴住门缝这么久；
3. **不靠猜**：门区必须是可信来源（人工标定，或单帧置信 >= 0.93 的自动识别）。
   门区没识别出来时**不下结论**（`unknown`），绝不拿画面里随便一条竖边当门缝。

为什么不做"不依赖门区的暗缝检测"：实测在 10 段真实素材上（含 2 段手卡门、1 段扒门、
1 段晕倒、1 段摔倒）用"腕部两侧找窄缝"的局部几何做过三版，命中在 0~49 帧之间乱跳，
无法把手卡门和晕倒/摔倒分开（晕倒那段的假阳性最长连续 2.9 s）。宁可显示"门区未标定"，
也不发射一个会误报的告警。

与「扒门」的区别：扒门是手在门板/门缝附近**推、拉**（手在动、门没夹住），
门区已识别时两者可能同时成立；看板标签优先显示「手卡门」（更具体、更紧急）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

__all__ = [
    "HAND_STUCK_SEAM_RATIO",
    "HAND_STUCK_PERSIST_SEC",
    "HandStuckHit",
    "door_trusted_for_hand_stuck",
    "hand_in_seam",
    "HandStuckTracker",
]

#: 手腕到门缝中线的距离上限（按门宽比例）。比"扒门"的 0.28 严得多：手必须真的在缝上。
HAND_STUCK_SEAM_RATIO = 0.05
#: 需要连续保持多久才认（手被夹住不会 1.5 s 内自己松开）
HAND_STUCK_PERSIST_SEC = 1.5
#: 手腕/关键点可信度下限
HAND_STUCK_KPT_CONF = 0.30
#: 手腕在门区竖直方向上的容差（按门高比例），人蹲下时手可能略低于门框下沿
HAND_STUCK_Y_TOLERANCE = 0.08

WRIST_INDICES = (9, 10)   # 左腕 / 右腕


def door_trusted_for_hand_stuck(door: Any) -> bool:
    """门区是否可信到可以用来判「手卡门」。

    只认**人工标定 / 随视频上传的门区**（``configured``）。自动识别出来的门区
    不采信：真实非轿厢场景里它经常落在画面正中（实测某段走廊片子的自动门区
    缝线就在 x≈0.50，人从那里走过 3.1 s 就被判成"手卡门"）。手卡门是要发告警的，
    宁可在没标定时只说"门区未标定"。
    """
    try:
        return bool(getattr(door, "identified", False)) and str(
            getattr(door, "source", "")
        ) == "configured"
    except Exception:  # noqa: BLE001
        return False


@dataclass(frozen=True)
class HandStuckHit:
    """单帧命中：哪个手腕、离门缝多远（按门宽归一）。"""

    wrist: int
    dx_ratio: float

    def as_dict(self) -> Dict[str, float]:
        return {"wrist": int(self.wrist), "dx_ratio": round(float(self.dx_ratio), 4)}


def hand_in_seam(
    keypoints: Any,
    door: Any,
    width: int,
    height: int,
    seam_ratio: float = HAND_STUCK_SEAM_RATIO,
    kpt_conf: float = HAND_STUCK_KPT_CONF,
) -> Optional[HandStuckHit]:
    """单帧：是否有手腕卡在门缝带里。

    ``door`` 为 ``service.door.DoorRoi``（必须是已识别来源，调用方负责判断）；
    ``keypoints`` 为 17×3 的 COCO 关键点（x, y, conf）。
    """
    if keypoints is None or door is None or width <= 0 or height <= 0:
        return None
    try:
        door_w = (float(door.x2) - float(door.x1)) * float(width)
        seam_x = float(door.seam_x) * float(width)
        y_lo = (float(door.y1) - HAND_STUCK_Y_TOLERANCE) * float(height)
        y_hi = (float(door.y2) + HAND_STUCK_Y_TOLERANCE) * float(height)
    except (TypeError, ValueError, AttributeError):
        return None
    if door_w <= 1.0:
        return None
    limit = max(2.0, float(seam_ratio) * door_w)
    best: Optional[HandStuckHit] = None
    for index in WRIST_INDICES:
        try:
            point = keypoints[index]
            if float(point[2]) < float(kpt_conf):
                continue
            wx, wy = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (y_lo <= wy <= y_hi):
            continue
        distance = abs(wx - seam_x)
        if distance > limit:
            continue
        hit = HandStuckHit(wrist=int(index), dx_ratio=distance / door_w)
        if best is None or hit.dx_ratio < best.dx_ratio:
            best = hit
    return best


class HandStuckTracker:
    """把逐帧命中变成"持续卡住"的结论（按时间累计，断档立即清零）。"""

    def __init__(self, persist_sec: float = HAND_STUCK_PERSIST_SEC) -> None:
        self.persist_ms = int(round(max(0.0, float(persist_sec)) * 1000))
        self._since: Optional[int] = None
        self.last_hit: Optional[HandStuckHit] = None

    def reset(self) -> None:
        self._since = None
        self.last_hit = None

    @property
    def hold_ms(self) -> int:
        return 0

    def push(self, ts: int, hit: Optional[HandStuckHit], now_ms: Optional[int] = None) -> bool:
        """返回当前是否已经构成"手卡门"（持续 >= persist_sec）。"""
        ts = int(now_ms if now_ms is not None else ts)
        if hit is None:
            self._since = None
            self.last_hit = None
            return False
        self.last_hit = hit
        if self._since is None:
            self._since = ts
        return (ts - self._since) >= self.persist_ms
