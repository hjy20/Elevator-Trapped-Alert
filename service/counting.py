"""人数锁存（实时摄像头 + 视频分析共用）。

规则：人数上升立即生效；已确定的人数，短暂漏检/遮挡不改；
只有连续 ``hold_ms`` 都低于当前值，才真正下调。
"""
from __future__ import annotations


class CountStabilizer:
    """把逐帧/逐采样的人数锁存成稳定值。"""

    def __init__(self, hold_ms: int = 5000) -> None:
        self.hold_ms = int(hold_ms)
        self.count = 0
        self._low_since = 0

    def reset(self) -> None:
        self.count = 0
        self._low_since = 0

    def update(self, raw: int, ts: int) -> int:
        raw = max(0, min(8, int(raw)))
        now = int(ts)
        if raw >= self.count:
            self.count = raw
            self._low_since = 0
            return self.count
        if not self._low_since:
            self._low_since = now
        elif now - self._low_since >= self.hold_ms:
            self.count = raw
            self._low_since = 0
        return self.count
