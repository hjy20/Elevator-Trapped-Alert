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

# ---- 双手扒门（两只手同时向左右两侧撑开）--------------------------------
# 双开门被双手掰开时，两只手是**反方向**运动的：一只手往左、另一只往右，
# 各自离门缝越来越远。这比单手拉动更难误判（同向挥手、张开双臂都不满足），
# 所以单只手的位移门槛比单手判据低一些，改用「总开度」兜住强度。
HAND_OPEN_BOTH_RATIO = 0.06        # 每只手至少拉开 6% 门宽
HAND_OPEN_BOTH_SPREAD_RATIO = 0.14  # 双手总开度至少 14% 门宽
HAND_OPEN_BOTH_START_RATIO = 0.20   # 起点允许离门缝 20% 门宽（手先按在两侧门板上）
HAND_OPEN_BOTH_PAIR_MS = 400        # 两只手腕时间戳相差超过这个就当没配对
# 双手必须落在门区**上部**：站着扒门时手在门板中上部（实测约 40% 门高），
# 而躺在地上张臂时手贴地面（实测约 75% 门高）。没有这条，躺姿张臂会被
# 当成双手扒门 —— 关键点模型还会在相邻帧把左右手标签弄反，看上去恰好
# 就是"一只手往左、一只手往右"，反向判据完全拦不住。
HAND_OPEN_BOTH_MAX_Y_RATIO = 0.65
# 扒门一定是站着做的：框明显横宽（w/h >= 0.85）视为躺卧，不做双手判据。
HAND_OPEN_BOTH_MAX_ASPECT = 0.85


@dataclass(frozen=True)
class HandOpenEvent:
    """一次「手从门缝向外拉开」的动作。

    ``gesture``：``single`` = 单手向外拉；``both`` = 双手同时向左右两侧撑开。
    双手事件的 ``wrist`` 记 0（不归属于某一只具体手腕）。
    """

    start_ts: int
    end_ts: int
    wrist: int
    start_x: float
    end_x: float
    pull_px: float
    gesture: str = "single"

    @property
    def duration_sec(self) -> float:
        return max(0.0, (self.end_ts - self.start_ts) / 1000.0)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "gesture": self.gesture,
            "wrist": int(self.wrist),
            "start_ts": int(self.start_ts),
            "end_ts": int(self.end_ts),
            "pull_px": round(float(self.pull_px), 1),
            "duration_sec": round(self.duration_sec, 2),
        }


@dataclass(frozen=True)
class DoorActionState:
    """一个采样时刻的贴门 / 扒门 / 联合判定结果。"""

    near: bool = False
    hand_open: bool = False
    hand_open_both: bool = False
    forced: bool = False
    near_seconds: float = 0.0
    approach: float = 0.0
    event: Optional[HandOpenEvent] = None
    event_both: Optional[HandOpenEvent] = None

    @property
    def gesture(self) -> str:
        """本次触发的手势：``both`` 优先（更明确），否则 ``single``，未触发为空串。"""
        if self.event_both is not None:
            return "both"
        if self.event is not None:
            return self.event.gesture
        return ""


@dataclass
class _NearState:
    since: Optional[int] = None
    last_ts: int = 0
    peak: float = 0.0


def _iter_people(people: Any):
    """兼容 ``(key, approach, samples)`` 与 ``(key, approach, samples, box)`` 两种输入。

    老调用方只传三元组也能用，只是「躺卧不做双手判据」这条会因为拿不到 bbox
    而跳过（仍受腕高约束保护）。
    """
    for item in people or []:
        try:
            if len(item) >= 4:
                yield item[0], item[1], item[2], item[3]
            else:
                yield item[0], item[1], item[2], None
        except (TypeError, IndexError):
            continue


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
        # 双手扒门单独一路：手势类型不同，不能和单手共用 fired 去重键
        self._active_until_both: Dict[Any, int] = {}
        self._events_both: Dict[Any, HandOpenEvent] = {}
        self._fired_both: Dict[Any, int] = {}

    def reset(self) -> None:
        self._near.clear()
        self._hands.clear()
        self._active_until.clear()
        self._events.clear()
        self._fired_start.clear()
        self._active_until_both.clear()
        self._events_both.clear()
        self._fired_both.clear()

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

    def _push_two_hands(
        self,
        ts: int,
        person_key: Any,
        door: Any,
        width: int,
        height: int,
        box: Optional[Sequence[float]] = None,
    ) -> None:
        """双手扒门：同一人的两只手腕同时向**相反方向**离开门缝。

        和单手判据的差别不只是"多一只手"，而是**反向协同**：
        双手掰门时一只手往左、另一只手往右，两只手都离门缝越来越远；
        同向挥手、张开双臂、单手提拉都不满足这一条。

        另外要求人是站着的、手在门区上部 —— 这两条把"躺在地上张臂"挡掉：
        躺姿时手腕贴地面（门区 70% 以下），而且模型常把左右手标签弄反，
        从轨迹看恰好也是反向张开。
        """
        left = self._hands.get((person_key, 9))
        right = self._hands.get((person_key, 10))
        if not left or not right or len(left) < 3 or len(right) < 3:
            return

        # 躺卧姿态不做双手判据（框明显横宽 = 人横在画面里）
        if box is not None:
            try:
                bw, bh = float(box[2]), float(box[3])
            except (TypeError, ValueError, IndexError):
                bw, bh = 0.0, 0.0
            if bh > 1e-3 and bw / bh >= HAND_OPEN_BOTH_MAX_ASPECT:
                return

        door_w = max(1.0, (float(door.x2) - float(door.x1)) * width)
        door_h = max(1.0, (float(door.y2) - float(door.y1)) * height)
        door_y1 = float(door.y1) * height
        y_limit = door_y1 + HAND_OPEN_BOTH_MAX_Y_RATIO * door_h
        seam_x = float(door.seam_x) * width
        start_limit = HAND_OPEN_BOTH_START_RATIO * door_w
        min_each = min(70.0, max(12.0, HAND_OPEN_BOTH_RATIO * door_w))
        min_spread = min(150.0, max(26.0, HAND_OPEN_BOTH_SPREAD_RATIO * door_w))
        min_duration = int(HAND_OPEN_MIN_MOVE_SEC * 1000)
        window_ms = int(HAND_OPEN_WINDOW_SEC * 1000)
        max_dy = max(0.35 * door_h, 0.12 * height)

        end_ts_l, end_x_l, end_y_l = left[-1]
        end_ts_r, end_x_r, end_y_r = right[-1]
        if abs(end_ts_l - end_ts_r) > HAND_OPEN_BOTH_PAIR_MS:
            return
        end_ts = max(end_ts_l, end_ts_r)
        if abs(end_y_l - end_y_r) > max_dy:
            return
        # 手腕必须落在门区上部（排除贴地面张臂）
        if end_y_l > y_limit or end_y_r > y_limit:
            return

        # 以"两只手都还在缝附近"的时刻为起点，向后看它们是否反向撑开
        right_by_ts = {item[0]: item for item in right}
        for start_ts, start_x_l, start_y_l in list(left)[:-2]:
            paired = right_by_ts.get(start_ts)
            if paired is None:
                continue
            _t, start_x_r, start_y_r = paired
            elapsed = end_ts - start_ts
            if elapsed < min_duration or elapsed > window_ms:
                continue
            # 起点：两只手都得在门缝附近（手按在两扇门板上准备掰）
            if abs(start_x_l - seam_x) > start_limit:
                continue
            if abs(start_x_r - seam_x) > start_limit:
                continue
            if abs(start_y_l - start_y_r) > max_dy:
                continue
            if start_y_l > y_limit or start_y_r > y_limit:
                continue

            move_l = end_x_l - start_x_l
            move_r = end_x_r - start_x_r
            # 反向：一左一右，同向移动不算双手扒门
            if move_l * move_r >= 0:
                continue
            if abs(move_l) < min_each or abs(move_r) < min_each:
                continue
            if abs(move_l) + abs(move_r) < min_spread:
                continue
            # 两只手都必须真的离门缝更远，而不是整体平移
            if abs(end_x_l - seam_x) - abs(start_x_l - seam_x) < 0.5 * min_each:
                continue
            if abs(end_x_r - seam_x) - abs(start_x_r - seam_x) < 0.5 * min_each:
                continue
            if self._fired_both.get(person_key) == start_ts:
                continue

            event = HandOpenEvent(
                start_ts=int(start_ts),
                end_ts=int(end_ts),
                wrist=0,
                start_x=float((start_x_l + start_x_r) / 2.0),
                end_x=float((end_x_l + end_x_r) / 2.0),
                pull_px=float(abs(move_l) + abs(move_r)),
                gesture="both",
            )
            self._fired_both[person_key] = int(start_ts)
            self._events_both[person_key] = event
            self._active_until_both[person_key] = int(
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
        for person_key, approach, samples, box in _iter_people(people):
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
            # 单手历史更新完再看双手协同，避免用旧轨迹下结论
            self._push_two_hands(ts, person_key, door, width, height, box)

        # 短时丢帧允许继续；超过 0.8 s 没再出现的人清掉，防止 A 的动作套到 B 身上。
        for key in list(self._near):
            if ts - self._near[key].last_ts > HAND_OPEN_MAX_GAP_MS:
                del self._near[key]
                self._active_until.pop(key, None)
                self._events.pop(key, None)
                self._active_until_both.pop(key, None)
                self._events_both.pop(key, None)
        for hand_key in list(self._hands):
            history = self._hands[hand_key]
            if not history or ts - history[-1][0] > HAND_OPEN_MAX_GAP_MS:
                del self._hands[hand_key]
                self._fired_start.pop(hand_key, None)
        for person_key in list(self._fired_both):
            if person_key not in self._near:
                self._fired_both.pop(person_key, None)

        forced_event: Optional[HandOpenEvent] = None
        forced_both: Optional[HandOpenEvent] = None
        hand_open = False
        hand_open_both = False
        for person_key in seen:
            single_active = (
                person_key in self._active_until
                and ts <= self._active_until[person_key]
            )
            both_active = (
                person_key in self._active_until_both
                and ts <= self._active_until_both[person_key]
            )
            if not single_active and not both_active:
                continue
            hand_open = True
            hand_open_both = hand_open_both or both_active
            near = self._near.get(person_key)
            if not (near and near.since is not None and ts - near.since >= persist_ms):
                continue
            if both_active:
                candidate_both = self._events_both.get(person_key)
                if candidate_both is not None and (
                    forced_both is None
                    or candidate_both.pull_px > forced_both.pull_px
                ):
                    forced_both = candidate_both
            if single_active:
                candidate = self._events.get(person_key)
                if candidate is not None and (
                    forced_event is None or candidate.pull_px > forced_event.pull_px
                ):
                    forced_event = candidate

        return DoorActionState(
            near=bool(best_near_ms >= persist_ms),
            hand_open=bool(hand_open),
            hand_open_both=bool(hand_open_both),
            forced=bool(forced_event is not None or forced_both is not None),
            near_seconds=best_near_ms / 1000.0,
            approach=float(best_approach),
            event=forced_event,
            event_both=forced_both,
        )
