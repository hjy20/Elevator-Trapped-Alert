"""「卡住」检测：在电梯门口反复做同一个动作。

场景：人被困在电梯里，会贴着门反复按按钮、推门、敲门。这种动作有三个特征：
  1. 一直在门区附近（门区接近度高）；
  2. 人停在原地做，不是来回走动；
  3. 同一个动作周期性重复（方向反复反转，轨迹来回折返）。

判据（逐帧）：
  * 门区接近度 >= ``DOOR_MIN``；
  * 人基本停在原地（髋部横/纵位移都不超过 ``HIP_RANGE_BODY`` 个身高）；
  * 手腕（按/推/敲门）在 ``WINDOW_SEC`` 窗口内
    方向反转 >= ``MIN_REVERSALS`` 次，且 轨迹长度 / 净位移 >= ``PATH_RATIO_MIN``，
    轨迹长度 >= ``MIN_PATH_BODY * 身高``（排除关键点抖动）；
  * 以上状态连续 >= ``MIN_RUN_SEC`` 秒才算“卡住”。

上传件在 ``service/upload_worker.py`` 的判决阶段调用本模块，把这一段标成
``trapped``（困住）；看板回放通过 ``/camera/kpts`` 的 ``stuck`` 字段拿到同一份
标记，把「卡住」标签画在人物身上 —— 判定和标签同源，不会各说各话。
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

WINDOW_SEC = 2.5          # 观察重复动作的窗口
MIN_RUN_SEC = 2.0         # 持续多久算“卡住”
DOOR_MIN = 0.5            # 门区接近度下限
MIN_REVERSALS = 3         # 窗口内方向反转次数（一次“来回”算 2 次）
PATH_RATIO_MIN = 3.0      # 轨迹长度 / 净位移，来回折返才会大
MIN_PATH_BODY = 0.15      # 手腕轨迹长度至少 0.15 个身高
HIP_RANGE_BODY = 0.35     # 窗口内髋部横/纵位移不超过 0.35 身高（人得在原地）
CONF_MIN = 0.3            # 关键点可信度下限
HOLD_SEC = 1.0            # 相邻两次命中允许的断档，慢节奏动作不会碎成单帧
_MIN_STEP_PX = 2.0        # 小于这个位移视为抖动，不参与反转计数


def _point(kp: Sequence[Sequence[float]], index: int) -> Optional[Tuple[float, float]]:
    if index >= len(kp):
        return None
    item = kp[index]
    if not item or len(item) < 3:
        return None
    try:
        confidence = float(item[2])
    except (TypeError, ValueError):
        return None
    if confidence < CONF_MIN:
        return None
    try:
        return (float(item[0]), float(item[1]))
    except (TypeError, ValueError):
        return None


def _bbox(kp: Sequence[Sequence[float]]) -> Optional[Tuple[float, float, float, float]]:
    xs: List[float] = []
    ys: List[float] = []
    for item in kp:
        if not item or len(item) < 3:
            continue
        try:
            if float(item[2]) < CONF_MIN:
                continue
            xs.append(float(item[0]))
            ys.append(float(item[1]))
        except (TypeError, ValueError):
            continue
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _signals(
    kp: Sequence[Sequence[float]],
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    """返回（手腕高度, 髋部中心 x, 髋部中心 y, 身高）。"""
    left = _point(kp, 7)
    right = _point(kp, 8)
    wrist: Optional[float] = None
    if left is not None and right is not None:
        wrist = (left[1] + right[1]) / 2.0
    elif left is not None:
        wrist = left[1]
    elif right is not None:
        wrist = right[1]
    hip_left = _point(kp, 11)
    hip_right = _point(kp, 12)
    hip_x: Optional[float] = None
    hip_y: Optional[float] = None
    if hip_left is not None and hip_right is not None:
        hip_x = (hip_left[0] + hip_right[0]) / 2.0
        hip_y = (hip_left[1] + hip_right[1]) / 2.0
    elif hip_left is not None:
        hip_x, hip_y = hip_left
    elif hip_right is not None:
        hip_x, hip_y = hip_right
    box = _bbox(kp)
    if box is None:
        return wrist, hip_x, hip_y, None
    body = max(1.0, box[3] - box[1])
    return wrist, hip_x, hip_y, body


def _oscillation(
    series: Sequence[Optional[float]],
    ts: Sequence[int],
    end: int,
    window_ms: int,
) -> Tuple[int, float, float, float, float]:
    """窗口内的方向反转次数、轨迹长度、净位移、折返比、实际窗口时长。"""
    values: List[float] = []
    first = end
    for index in range(end, -1, -1):
        if ts[end] - ts[index] > window_ms:
            break
        value = series[index]
        if value is None:
            continue
        values.append(float(value))
        first = index
    values.reverse()
    if len(values) < 3:
        return (0, 0.0, 0.0, 0.0, 0.0)
    span_ms = float(ts[end] - ts[first])

    path = 0.0
    reversals = 0
    last_sign = 0
    previous: Optional[float] = None
    for value in values:
        if previous is None:
            previous = value
            continue
        delta = value - previous
        if abs(delta) < _MIN_STEP_PX:
            previous = value
            continue
        sign = 1 if delta > 0 else -1
        path += abs(delta)
        if last_sign and sign != last_sign:
            reversals += 1
        last_sign = sign
        previous = value

    net = abs(values[-1] - values[0])
    if net > 1e-6:
        ratio = path / net
    else:
        ratio = 999.0 if path > 1e-6 else 0.0
    return (reversals, path, net, ratio, span_ms)


def _within(
    series: Sequence[Optional[float]],
    ts: Sequence[int],
    end: int,
    window_ms: int,
    limit: float,
) -> bool:
    """窗口内取值是否都落在 `limit` 范围内（人没走开）。"""
    values: List[float] = []
    for index in range(end, -1, -1):
        if ts[end] - ts[index] > window_ms:
            break
        value = series[index]
        if value is None:
            continue
        values.append(float(value))
    if len(values) < 3:
        return False
    return (max(values) - min(values)) <= limit


def detect_stuck_rows(rows: Sequence[Dict[str, Any]]) -> List[bool]:
    """逐帧标记「门口重复动作」，返回与 rows 对齐的 bool 列表。"""
    total = len(rows)
    flags = [False] * total
    if total == 0:
        return flags
    try:
        ts = [int(row.get("ts") or 0) for row in rows]
    except (TypeError, ValueError):
        return flags

    wrist_series: List[Optional[float]] = [None] * total
    hipx_series: List[Optional[float]] = [None] * total
    hipy_series: List[Optional[float]] = [None] * total
    body_series: List[Optional[float]] = [None] * total
    door_series: List[float] = [0.0] * total

    for index, row in enumerate(rows):
        persons = row.get("persons") or []
        if not persons:
            continue
        door = 0.0
        doors = row.get("door") or []
        if doors:
            try:
                door = float(doors[0])
            except (TypeError, ValueError):
                door = 0.0
        if door < DOOR_MIN:
            vision = row.get("vision") or {}
            try:
                door = float(vision.get("door_approach") or 0.0)
            except (TypeError, ValueError):
                door = 0.0
        door_series[index] = door
        person = persons[0]
        if not isinstance(person, (list, tuple)) or len(person) < 5:
            continue
        wrist, hip_x, hip_y, body = _signals(person)
        wrist_series[index] = wrist
        hipx_series[index] = hip_x
        hipy_series[index] = hip_y
        body_series[index] = body

    window_ms = int(WINDOW_SEC * 1000)
    for index in range(total):
        if door_series[index] < DOOR_MIN:
            continue
        body = body_series[index]
        if body is None:
            continue
        # 人必须基本在原地（来回踱步不算“卡住”）：髋部横/纵位移不超过 0.35 身高
        limit = HIP_RANGE_BODY * body
        if not _within(hipx_series, ts, index, window_ms, limit):
            continue
        if not _within(hipy_series, ts, index, window_ms, limit):
            continue
        reversals, path, _net, ratio, span_ms = _oscillation(
            wrist_series, ts, index, window_ms
        )
        # 窗口没攒满时（视频刚开头）按比例放宽，2 次反转即可
        need = MIN_REVERSALS if span_ms >= WINDOW_SEC * 1000 - 200 else 2
        if reversals >= need and path >= MIN_PATH_BODY * body and ratio >= PATH_RATIO_MIN:
            flags[index] = True

    # 慢节奏动作在滑动窗口边缘会时有时无：允许 1 s 断档再合并
    hold_until = -1
    for index in range(total):
        if flags[index]:
            hold_until = max(hold_until, ts[index] + int(HOLD_SEC * 1000))
        elif ts[index] <= hold_until:
            flags[index] = True

    # 只有连续够久才保留，避免单帧抖动误报
    result = [False] * total
    index = 0
    while index < total:
        if not flags[index]:
            index += 1
            continue
        end = index
        while end + 1 < total and flags[end + 1]:
            end += 1
        duration = (ts[end] - ts[index]) / 1000.0
        if duration + 1e-6 >= MIN_RUN_SEC:
            for position in range(index, end + 1):
                result[position] = True
        index = end + 1
    return result


def read_rows(path: Any) -> List[Dict[str, Any]]:
    """读 `source_kpts.jsonl`；坏行跳过，文件不存在返回空列表。"""
    file_path = Path(path)
    if not file_path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        lines = file_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            row = json.loads(text)
        except (ValueError, TypeError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def detect_stuck_file(path: Any) -> List[bool]:
    return detect_stuck_rows(read_rows(path))


def mark_stuck(decisions: Sequence[Any], flags: Sequence[bool]) -> List[Any]:
    """把「卡住」的连续段标成困人（trapped），交给 `edge_alerts` 上报。

    不覆盖已判出的 faint（倒地更具体）；返回新列表，不修改入参。
    """
    if not decisions or len(flags) != len(decisions):
        return list(decisions)
    out: List[Any] = list(decisions)
    total = len(flags)
    index = 0
    while index < total:
        if not flags[index]:
            index += 1
            continue
        end = index
        while end + 1 < total and flags[end + 1]:
            end += 1
        duration = (int(decisions[end].ts) - int(decisions[index].ts)) / 1000.0
        if duration + 1e-6 >= MIN_RUN_SEC:
            for position in range(index, end + 1):
                decision = out[position]
                if bool(getattr(decision, "trapped", False)) or str(
                    getattr(decision, "event_type", "")
                ) == "faint":
                    continue
                note = (
                    "door_repeat=%.1fs" % duration
                    if position == index
                    else "stuck=1"
                )
                reason = list(getattr(decision, "reason", []) or []) + [note]
                out[position] = replace(
                    decision,
                    trapped=True,
                    event_type="trapped",
                    urgency=2,
                    confidence=max(float(getattr(decision, "confidence", 0.0)), 0.6),
                    reason=reason,
                )
        index = end + 1
    return out