"""贴门 + 用手扒门：两个证据必须落在**同一个人**身上才告警。

判据（默认）：
  1. ``door_approach >= 0.80`` 持续 3 s；
  2. 同一个人的手腕先贴近门缝（≤12% 门宽），再在 0.4~2.5 s 内向外拉动
     ≥8% 门宽，且大部分中间帧的运动方向一致；
  3. 拉动证据保持 4 s，给持续贴门留出确认时间；
  4. 门区必须是人工标定 / 上传表单（``configured``），自动门区不触发告警。

第 2 条是**动作证据**，不是「手在门附近」。手一直放门缝上、垂直挥手、
单帧关键点跳变都不会触发。门区未识别或仅自动识别时直接返回空状态，不猜门缝。

纯 Python、无 cv2 依赖；实时采集和上传视频共用，避免两条链路口径不同。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

from . import config

__all__ = [
    "DOOR_NEAR_THRESHOLD",
    "DOOR_NEAR_PERSIST_SEC",
    "HandOpenEvent",
    "DoorActionState",
    "DoorActionTracker",
]

DOOR_NEAR_THRESHOLD = float(getattr(config, "DOOR_NEAR_THRESHOLD", 0.80))
DOOR_NEAR_PERSIST_SEC = float(getattr(config, "DOOR_NEAR_PERSIST_SEC", 3.0))

# 起始位置必须贴近门缝；后续拉动距离按门宽归一，兼容不同分辨率/机位。
HAND_OPEN_START_SEAM_RATIO = 0.12
HAND_OPEN_MOVE_DOOR_RATIO = 0.08
HAND_OPEN_WINDOW_SEC = 2.5
HAND_OPEN_MIN_MOVE_SEC = 0.40
# 必须比贴门持续时间长，否则手先拉开、贴门后满 3 s 时动作证据已过期。
HAND_OPEN_HOLD_SEC = max(4.0, DOOR_NEAR_PERSIST_SEC + 1.0)
HAND_OPEN_MAX_GAP_MS = 800


@dataclass(frozen=True)
class HandOpenEvent:
    """一次「手从门缝向外拉开」的动作。"""

    start_ts: int
    end_ts: int
    wrist: int
    start_x: float
    end_x: float
    pull_px: float

    @property
    def duration_sec(self) -> float:
        return max(0.0, (self.end_ts - self.start_ts) / 1000.0)


@dataclass(frozen=True)
class DoorActionState:
    """一个采样时刻的贴门 / 扒门 / 联合判定结果。"""

    near: bool = False
    hand_open: bool = False
    forced: bool = False
    near_seconds: float = 0.0
    approach: float = 0.0
    event: Optional[HandOpenEvent] = None


@dataclass
class _NearState:
    since: Optional[int] = None
    last_ts: int = 0
    peak: float = 0.0


class DoorActionTracker:
    """按人跟踪贴门与手腕轨迹。

    ``people`` 每项为 ``(person_key, door_approach, wrist_samples)``；
    ``wrist_samples`` 是 ``(wrist_index, x_px, y_px)``，手腕索引沿用 COCO 9/10。
    人名 key 在实时链路里可用检测序号；短暂换序不会误报，只会丢掉旧轨迹。
    """

    def __init__(self) -> None:
        self._near: Dict[Any, _NearState] = {}
        self._hands: Dict[Tuple[Any, int], Deque[Tuple[int, float, float]]] = {}
        self._active_until: Dict[Any, int] = {}
        self._events: Dict[Any, HandOpenEvent] = {}
        self._fired_start: Dict[Tuple[Any, int], int] = {}

    def reset(self) -> None:
        self._near.clear()
        self._hands.clear()
        self._active_until.clear()
        self._events.clear()
        self._fired_start.clear()

    @staticmethod
    def _inside_door(door: Any, x: float, y: float, width: int, height: int) -> bool:
        """手腕在门区附近；横向允许少量外扩，给手拉出门板后的轨迹留空间。"""
        try:
            x1, x2 = float(door.x1) * width, float(door.x2) * width
            y1, y2 = float(door.y1) * height, float(door.y2) * height
        except (TypeError, ValueError, AttributeError):
            return False
        door_w = max(1.0, x2 - x1)
        door_h = max(1.0, y2 - y1)
        return (
            x1 - 0.15 * door_w <= x <= x2 + 0.15 * door_w
            and y1 - 0.08 * door_h <= y <= y2 + 0.08 * door_h
        )

    def _push_hand(
        self,
        ts: int,
        person_key: Any,
        wrist: int,
        x: float,
        y: float,
        door: Any,
        width: int,
        height: int,
    ) -> None:
        key = (person_key, int(wrist))
        history = self._hands.setdefault(key, deque())
        history.append((int(ts), float(x), float(y)))
        window_ms = int(HAND_OPEN_WINDOW_SEC * 1000)
        while history and ts - history[0][0] > window_ms:
            history.popleft()
        if len(history) < 3:
            return

        door_w = max(1.0, (float(door.x2) - float(door.x1)) * width)
        door_h = max(1.0, (float(door.y2) - float(door.y1)) * height)
        seam_x = float(door.seam_x) * width
        start_limit = HAND_OPEN_START_SEAM_RATIO * door_w
        # 门很宽时也设上限，避免要求真人拉动手臂根本达不到的距离。
        min_pull = min(90.0, max(14.0, HAND_OPEN_MOVE_DOOR_RATIO * door_w))
        min_duration = int(HAND_OPEN_MIN_MOVE_SEC * 1000)
        end_ts, end_x, end_y = history[-1]
        end_dist = abs(end_x - seam_x)

        # 从近门缝的最早候选开始找，允许 later point 拉出后才确认。
        for start_index, (start_ts, start_x, start_y) in enumerate(list(history)[:-2]):
            elapsed = end_ts - start_ts
            if elapsed < min_duration or elapsed > window_ms:
                continue
            start_dist = abs(start_x - seam_x)
            if start_dist > start_limit:
                continue
            pull = abs(end_x - start_x)
            if pull < min_pull:
                continue
            # 必须真的离门缝更远，不能只是沿门板横向走动。
            if end_dist - start_dist < 0.55 * min_pull:
                continue
            if abs(end_y - start_y) > max(0.35 * door_h, 0.12 * height):
                continue
            direction = 1.0 if end_x > start_x else -1.0
            segment = list(history)[start_index:]
            steps = 0
            forward = 0
            for i in range(1, len(segment)):
                dx = segment[i][1] - segment[i - 1][1]
                if abs(dx) < 1.0:
                    continue
                steps += 1
                if dx * direction > 0:
                    forward += 1
            if steps < 2 or forward / steps < 0.55:
                continue
            if self._fired_start.get(key) == start_ts:
                continue
            event = HandOpenEvent(
                start_ts=int(start_ts),
                end_ts=int(end_ts),
                wrist=int(wrist),
                start_x=float(start_x),
                end_x=float(end_x),
                pull_px=float(pull),
            )
            self._fired_start[key] = int(start_ts)
            self._events[person_key] = event
            self._active_until[person_key] = int(
                end_ts + HAND_OPEN_HOLD_SEC * 1000
            )
            return

    def push(
        self,
        ts: int,
        people: Sequence[Tuple[Any, float, Sequence[Tuple[int, float, float]]]],
        door: Any,
        width: int,
        height: int,
    ) -> DoorActionState:
        """推进一个采样帧；返回贴门、扒门动作和两者同时成立的状态。"""
        ts = int(ts)
        # 这条会产生 U2 告警，门区必须来自人工标定 / 上传表单。
        # 自动门区只供显示和「靠近门」参考：实测其门缝偏一点，手腕自然移动
        # 就会被误判成扒门，不能拿来触发紧急业务结论。
        if (
            not getattr(door, "identified", False)
            or str(getattr(door, "source", "")) != "configured"
            or width <= 0
            or height <= 0
        ):
            self.reset()
            return DoorActionState()

        persist_ms = int(DOOR_NEAR_PERSIST_SEC * 1000)
        seen = set()
        best_near_ms = 0
        best_approach = 0.0
        for person_key, approach, samples in people or []:
            seen.add(person_key)
            value = max(0.0, min(1.0, float(approach)))
            best_approach = max(best_approach, value)
            near = self._near.setdefault(person_key, _NearState())
            near.last_ts = ts
            if value >= DOOR_NEAR_THRESHOLD:
                if near.since is None:
                    near.since = ts
                near.peak = max(near.peak, value)
                best_near_ms = max(best_near_ms, ts - near.since)
            else:
                near.since = None
                near.peak = 0.0

            for wrist, x, y in samples or []:
                try:
                    px, py = float(x), float(y)
                except (TypeError, ValueError):
                    continue
                if self._inside_door(door, px, py, width, height):
                    self._push_hand(
                        ts, person_key, int(wrist), px, py, door, width, height
                    )

        # 短时丢帧允许继续；超过 0.8 s 没再出现的人清掉，防止 A 的动作套到 B 身上。
        for key in list(self._near):
            if ts - self._near[key].last_ts > HAND_OPEN_MAX_GAP_MS:
                del self._near[key]
                self._active_until.pop(key, None)
                self._events.pop(key, None)
        for hand_key in list(self._hands):
            history = self._hands[hand_key]
            if not history or ts - history[-1][0] > HAND_OPEN_MAX_GAP_MS:
                del self._hands[hand_key]
                self._fired_start.pop(hand_key, None)

        forced_event: Optional[HandOpenEvent] = None
        hand_open = False
        for person_key in seen:
            if person_key not in self._active_until:
                continue
            active = ts <= self._active_until[person_key]
            if not active:
                continue
            hand_open = True
            near = self._near.get(person_key)
            if near and near.since is not None and ts - near.since >= persist_ms:
                candidate = self._events.get(person_key)
                if candidate is not None and (
                    forced_event is None or candidate.pull_px > forced_event.pull_px
                ):
                    forced_event = candidate

        return DoorActionState(
            near=bool(best_near_ms >= persist_ms),
            hand_open=bool(hand_open),
            forced=bool(forced_event is not None),
            near_seconds=best_near_ms / 1000.0,
            approach=float(best_approach),
            event=forced_event,
        )
