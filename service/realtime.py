"""实时摄像头接入与 L0 判困（`realtime_camera.md` · T-RT-001~007/009 的 L0 切片）。

能力边界（L0，`REQ-RT-013/016`）：
  - 打开本机 USB 摄像头（`cv2.VideoCapture`，`CAP_DSHOW -> CAP_MSMF -> 默认` 回退）；
  - 逐帧产出**画面统计量**（人数 / 门区占用 / 拥挤度），`fall_prob` 恒 `0.0`、
    `keypoints_ok` 恒 `False`（无姿态模型，绝不伪造倒地）；
  - 复用既有 `StateMachine` + `SignalEstimator` 推进判决（不另写滞留计时/复位）；
  - 无 IMU 时紧急度封顶 U2（复刻 `FusionRunner` 后置钳制）；
  - `trapped` 边沿触发上报，另每 5 s 发一次心跳，维持设备在线；
  - 暴露 MJPEG 实时流与单帧 JPEG（看板实时分支用）。

模块顶层只 import 标准库 + `service.config` + `common.schema`，保证
`python -c "import service.realtime"` 在无 cv2 / 无 numpy / 无模型依赖时也能退出码 0
（`REQ-RT-017`）；`cv2` / `model.*` 一律在采集线程内懒加载。
"""
import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterator, Optional, Tuple

from common.schema import Decision, VisionOut

from . import config
from . import button as button_svc
from . import door as door_svc
from . import door_action as door_action_svc
from . import hand_stuck as hand_stuck_svc
from .counting import CountStabilizer

log = logging.getLogger("elevator.realtime")

LIVE_SOURCE_ID = "rt_main"
WATERMARK = "实时画面 · 非取证"
FEATURE_MODE_L0 = "realtime_heuristic"
FEATURE_MODE_L1 = "realtime_pose"
# 姿态权重候选（按优先级）：yolo26s 精度更高，yolo11n 留作回退
POSE_ONNX_NAMES = ("yolo26s-pose.onnx", "yolo11n-pose.onnx")
STREAM_BOUNDARY = "frame"

STATE_DISABLED = "DISABLED"
STATE_OPENING = "OPENING"
STATE_LIVE = "LIVE"
STATE_DROPPED = "DROPPED"
STATE_RECONNECTING = "RECONNECTING"
STATE_FAILED = "FAILED"

RT_ERROR_CODES: Tuple[str, ...] = (
    "RT_DISABLED",
    "RT_DEVICE_NOT_FOUND",
    "RT_DEVICE_BUSY",
    "RT_OPEN_TIMEOUT",
    "RT_DROPPED",
    "RT_RECONNECT_EXHAUSTED",
    "RT_POSE_UNAVAILABLE",
    "RT_STREAM_PUBLIC_FORBIDDEN",
    "RT_BAD_REQUEST",
    "RT_NOT_READY",
    "RT_INTERNAL",
)

_RECONNECT_DELAYS = (1, 2, 4, 8, 16)
_HEARTBEAT_MS = 5000
# trapped 必须连续为假满 10s 才重新武装边沿（防门区/人数抖动导致同一困人事件反复上报）
_REARM_HOLD_MS = 10000
_JPEG_QUALITY = 70

# 画面黑屏：平均亮度低于阈值并持续 2s，且黑屏前 1.5s 内画面里还有人 → 告警。
# 用「突然黑 + 前一秒有人」而不是单纯「黑」，避免夜间/关灯场景误报。
BLACK_LUMA_MAX = 28.0
BLACK_PERSIST_MS = 2000
BLACK_PERSON_RECENT_MS = 1500
# 扒门：腕部持续贴近门缝 1.5s；卡门沿用 STUCK_PERSIST_MS（2s 的三证持续）。
PRY_PERSIST_MS = 1500
# 紧急按钮：够不到持续 2s 才告警（避免抬手的瞬时姿态抖动）。
BUTTON_PERSIST_MS = 2000
BUTTON_AUTO_EVERY = 120      # 未人工标定时，每 120 帧尝试自动识别一次按钮面板

# 贴门：`door_approach` 是「人体框底边中点离门区有多近」，1.0 = 人就站在门口。
# 阈值 0.80 对应的实际距离：approach = 1 - 水平距离/(0.35×画幅)，
# 所以 0.80 ≈ 离门区外沿 7% 画幅（1088 宽的画面约 76 px），再往外就衰减成"路过"。
# 持续 3s 才算"贴在门口"：走过门口、开门瞬间都会短暂接近，不该报警。
# 两个值都可以用环境变量覆盖（写进 .env 即可，不用改代码）。
DOOR_NEAR_THRESHOLD = float(getattr(config, "DOOR_NEAR_THRESHOLD", 0.80) or 0.80)
DOOR_NEAR_PERSIST_MS = int(
    round(float(getattr(config, "DOOR_NEAR_PERSIST_SEC", 3.0) or 3.0) * 1000)
)


# ---------------------------------------------------------------- 数据结构


@dataclass(frozen=True)
class RealtimeConfig:
    """实时链路配置（来自 .env，`REQ-RT-032` 默认关闭）。"""

    enable: bool
    mode: str
    device_index: int
    target_fps: int
    step: int
    dwell_sec: float
    device_id: str
    location: str
    video_source: str = ""
    max_reconnect: int = 5

    @property
    def enabled(self) -> bool:
        # 实时总开关与「演示源模式」解耦：看板要能同时提供「实时 ⇄ 演示」，
        # 因此只要 REALTIME_ENABLE=1 就启动采集，CAMERA_SOURCE_MODE 仍决定 demo 源清单。
        return bool(self.enable)


@dataclass
class LiveStatus:
    """采集线程对外发布的状态快照（`/camera/live`）。"""

    state: str = STATE_DISABLED
    reason: str = ""
    feature_mode: str = FEATURE_MODE_L0
    fps_effective: float = 0.0
    frames_read: int = 0
    frames_dropped: int = 0
    frame_seq: int = 0
    last_frame_ts: int = 0
    width: int = 0
    height: int = 0
    reconnect_count: int = 0
    last_gap_ms: int = 0
    dwell_sec: float = 0.0
    person_count: int = 0
    fall_prob: float = 0.0
    fall: bool = False
    stuck_at_door: bool = False
    door_pry: bool = False
    door_near: bool = False
    hand_open: bool = False
    hand_open_both: bool = False
    door_forced_open: bool = False
    door_approach: float = 0.0
    door_roi: str = door_svc.SOURCE_UNIDENTIFIED
    door_box: Optional[list] = None
    door_conf: float = 0.0
    dwell_sec_live: float = 0.0
    blackout: bool = False
    blackout_sec: float = 0.0
    luma: float = 0.0
    button_box: Optional[list] = None
    button_conf: float = 0.0
    button_source: str = "none"
    button_unreachable: bool = False
    button_fall: bool = False


@dataclass
class _FeatState:
    """跨帧保留的启发式特征状态（人数只增不减 + 空帧归零防抖）。"""

    last_count: int = 0
    empty_run: int = 0
    prev_gray: Any = None


class EdgeDetector:
    """`trapped` 假→真边沿检测（`REQ-RT-023`）。

    `hold_ms > 0` 时增加「回落保持」：`trapped` 必须连续为假满 `hold_ms` 才重新武装。
    门区距离/人数在阈值附近抖动时，同一困人事件会反复真假切换；没有保持时间的话，
    每次假→真都会再上报一条重复告警。
    """

    def __init__(self, hold_ms: int = 0) -> None:
        self._armed = True
        self._hold_ms = max(0, int(hold_ms))
        self._false_since: Optional[int] = None

    def update(self, trapped: bool, now_ms: Optional[int] = None) -> bool:
        if trapped:
            self._false_since = None
            if self._armed:
                self._armed = False
                return True
            return False
        if self._hold_ms <= 0 or now_ms is None:
            # 没有保持时间/时间基准时保持旧语义：一回落就重新武装
            self._armed = True
            self._false_since = None
            return False
        if self._false_since is None:
            self._false_since = int(now_ms)
        if int(now_ms) - self._false_since >= self._hold_ms:
            self._armed = True
            self._false_since = None
        return False


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return float(low if value < low else high if value > high else value)


def mjpeg_chunk(jpeg: bytes, boundary: str = STREAM_BOUNDARY) -> bytes:
    """把一帧 JPEG 包成 multipart 片段（`REQ-RT-027`）。"""
    head = (
        "--%s\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
        % (boundary, len(jpeg))
    )
    return head.encode("ascii") + jpeg + b"\r\n"


def live_source_id() -> str:
    return LIVE_SOURCE_ID


def is_live_source(source_id: str) -> bool:
    return str(source_id or "") == LIVE_SOURCE_ID


def detect_feature_mode(base_dir: Optional[Any] = None) -> str:
    """运行时探测档位：有可用姿态 onnx 权重则 L1，否则 L0（`REQ-RT-012`、RP-001）。"""
    from importlib.util import find_spec
    from pathlib import Path

    base = Path(base_dir) if base_dir is not None else Path(__file__).resolve().parent.parent
    if any((base / "models" / name).is_file() and (base / "models" / name).stat().st_size > 0
           for name in POSE_ONNX_NAMES):
        return FEATURE_MODE_L1
    weights = base / "models" / "yolov8n-pose.pt"
    if (
        find_spec("ultralytics") is not None
        and weights.is_file()
        and weights.stat().st_size > 0
    ):
        return FEATURE_MODE_L1
    return FEATURE_MODE_L0


def load_config() -> RealtimeConfig:
    """从 `service.config` 读取实时开关（模块顶层不缓存，便于测试注入）。"""
    raw_mode = str(getattr(config, "CAMERA_SOURCE_MODE", "demo") or "demo").lower()
    flag = str(getattr(config, "REALTIME_ENABLE", "0")).strip().lower()
    enable = flag in ("1", "true", "on", "yes")
    try:
        dwell = float(getattr(config, "RT_DWELL_SEC", 8.0))
    except (TypeError, ValueError):
        dwell = 8.0
    return RealtimeConfig(
        enable=enable,
        mode=raw_mode,
        device_index=int(getattr(config, "RT_DEVICE_INDEX", 0) or 0),
        target_fps=max(1, int(getattr(config, "RT_TARGET_FPS", 8) or 8)),
        step=max(1, int(getattr(config, "RT_STEP", 2) or 2)),
        dwell_sec=dwell,
        device_id=str(getattr(config, "RT_DEVICE_ID", "ELEV-RT-001") or "ELEV-RT-001"),
        location=str(getattr(config, "RT_LOCATION", "3F") or "3F"),
        video_source=str(getattr(config, "RT_VIDEO_SOURCE", "") or ""),
    )


def _trap_door_threshold() -> float:
    """「靠近门」阈值（归一化 0~1），默认 0.60。"""
    try:
        return max(0.0, min(1.0, float(getattr(config, "RT_TRAP_DOOR", 0.60))))
    except (TypeError, ValueError):
        return 0.60


def _trap_min_persons() -> int:
    try:
        return max(1, int(getattr(config, "RT_TRAP_PERSONS", 1)))
    except (TypeError, ValueError):
        return 1


def _door_state_path() -> Any:
    from pathlib import Path

    return Path(config.BASE_DIR) / "data" / "raw" / "door_roi.json"


def load_saved_door() -> Optional[door_svc.DoorRoi]:
    """读取看板点选后落盘的门区（data/raw/door_roi.json，已 gitignore）。

    尺寸明显不像门的旧标定（例如一次误点留下的小方块）直接忽略，回退到自动候选；
    否则一个几百分点的小框会让「靠近门」恒为 1.0，产生假「贴门 / 卡门」告警。
    """
    import json
    from pathlib import Path

    path = Path(_door_state_path())
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        roi = door_svc.parse_roi(
            "%s,%s,%s,%s,%s"
            % (data["x1"], data["y1"], data["x2"], data["y2"], data.get("seam_x", 0.5))
        )
        if roi is not None and not door_svc.plausible(roi):
            log.warning("realtime_door_saved_implausible: 已忽略过小的门区标定，请重新标定")
            return None
        return roi
    except Exception:  # noqa: BLE001 - 配置损坏就当没标定
        return None


def save_door(roi: door_svc.DoorRoi) -> None:
    """保存人工标定的门区（只看 x1,y1,x2,y2）。"""
    import json

    path = _door_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "x1": round(roi.x1, 4),
        "y1": round(roi.y1, 4),
        "x2": round(roi.x2, 4),
        "y2": round(roi.y2, 4),
        "seam_x": round(roi.seam_x, 4),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _latest_frame() -> Any:
    """取采集线程最近一帧（用于标定吸附）；没有画面时返回 None。"""
    _status, jpeg, _ts = _status_snapshot()
    if not jpeg:
        return None
    try:
        import cv2
        import numpy as np

        buffer = np.frombuffer(jpeg, dtype=np.uint8)
        return cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def set_door_from_points(x1: float, y1: float, x2: float, y2: float) -> Optional[dict]:
    """看板点选两个角点 → 吸附门框边缘 → 归一化门区并热更新。

    吸附能把「大概框一下」修到真实门框/门缝上；尺寸明显不合理的框直接拒绝，
    避免误点后「靠近门」恒为 1.0 触发假告警。
    """
    left, right = sorted([float(x1), float(x2)])
    top, bottom = sorted([float(y1), float(y2)])
    frame = _latest_frame()
    refined = door_svc.refine_roi(frame, left, top, right, bottom)
    if refined is not None:
        left, top, right, bottom = refined
    roi = door_svc.parse_roi(
        "%.4f,%.4f,%.4f,%.4f,%.4f" % (left, top, right, bottom, (left + right) / 2.0)
    )
    if roi is None or not door_svc.plausible(roi):
        return None
    save_door(roi)
    worker = _WORKER
    if worker is not None:
        worker.apply_door(roi)
    return {
        "door_roi": roi.source,
        "door_box": roi.as_public(),
        "confidence": 1.0,
    }


def reset_door() -> dict:
    """清除人工门区标定并让采集线程立即重新自动识别。"""
    from pathlib import Path

    path = Path(_door_state_path())
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        log.warning("realtime_door_reset_unlink_failed")
    worker = _WORKER
    if worker is not None:
        worker.reset_door()
    return {"door_roi": door_svc.SOURCE_UNIDENTIFIED, "door_box": None, "confidence": 0.0}


def _button_state_path() -> Any:
    from pathlib import Path

    return Path(config.BASE_DIR) / "data" / "raw" / "button_roi.json"


def load_saved_button() -> Optional[button_svc.ButtonPanel]:
    """读取看板点选后落盘的紧急按钮区（data/raw/button_roi.json）。"""
    import json
    from pathlib import Path

    path = Path(_button_state_path())
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        x1, y1 = float(data["x1"]), float(data["y1"])
        x2, y2 = float(data["x2"]), float(data["y2"])
        if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
            return None
        return button_svc.ButtonPanel(x1, y1, x2, y2, 1.0, "configured")
    except Exception:  # noqa: BLE001 - 配置损坏就当没标定
        return None


def save_button(panel: button_svc.ButtonPanel) -> None:
    import json

    path = _button_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "x1": round(panel.x1, 4),
        "y1": round(panel.y1, 4),
        "x2": round(panel.x2, 4),
        "y2": round(panel.y2, 4),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def set_button_from_points(x1: float, y1: float, x2: float, y2: float) -> Optional[dict]:
    """看板点选两个角点 → 归一化紧急按钮区并落到运行中的采集线程。"""
    left, right = sorted([float(x1), float(x2)])
    top, bottom = sorted([float(y1), float(y2)])
    if not (0.0 <= left < right <= 1.0 and 0.0 <= top < bottom <= 1.0):
        return None
    panel = button_svc.ButtonPanel(left, top, right, bottom, 1.0, "configured")
    save_button(panel)
    worker = _WORKER
    if worker is not None:
        worker.apply_button(panel)
    return {
        "button_box": panel.as_public(),
        "button_source": panel.source,
        "confidence": panel.confidence,
    }


def _pose_model_path() -> Optional[Any]:
    """解析姿态 onnx 权重路径（可被 RT_POSE_MODEL 覆盖；默认 yolo26s，回退 yolo11n）。"""
    from pathlib import Path

    override = str(getattr(config, "RT_POSE_MODEL", "") or "").strip()
    base = Path(config.BASE_DIR) / "models"
    candidates = [Path(override)] if override else [base / name for name in POSE_ONNX_NAMES]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def _fall_prob_from_kpts(box: Any, kp: Any) -> float:
    """由人体框 + 17 关键点几何派生倒地概率（0~1，越像"横躺"越高）。"""
    import math

    _x, _y, bw, bh = box
    if bh <= 0:
        return 0.0
    score = 0.0
    if bw >= bh * 1.15:  # 框明显横宽
        score += 0.5
    vis = [(float(kp[i][0]), float(kp[i][1])) for i in range(17) if float(kp[i][2]) > 0.3]
    if len(vis) >= 2:
        xs = [v[0] for v in vis]
        ys = [v[1] for v in vis]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        if span_y > 0 and span_x > span_y * 1.2:
            score += 0.4

    def _mid(a: int, b: int) -> Optional[Any]:
        pa, pb = kp[a], kp[b]
        if float(pa[2]) > 0.3 and float(pb[2]) > 0.3:
            return ((float(pa[0]) + float(pb[0])) / 2.0, (float(pa[1]) + float(pb[1])) / 2.0)
        return None

    sh, hip = _mid(5, 6), _mid(11, 12)
    if sh and hip:
        dx = hip[0] - sh[0]
        dy = hip[1] - sh[1]
        ang = abs(math.degrees(math.atan2(dx, dy))) if (dx or dy) else 0.0
        if ang > 55.0:  # 躯干偏离竖直大于 55°
            score += 0.3
    return _clamp(score)


DEFAULT_DOOR_ROI = (0.0, 0.66, 1.0, 1.0, 0.5)
FALL_PERSIST_MS = 3000
STUCK_PERSIST_MS = 2000


def _parse_door_roi(raw: str) -> Tuple[Tuple[float, float, float, float, float], bool]:
    """解析 5 段归一化门区 x1,y1,x2,y2,门缝中线x；非法回落默认并返回 valid=False（REQ-DF-005）。"""
    try:
        parts = [float(p) for p in str(raw).split(",")]
        if (
            len(parts) == 5
            and all(0.0 <= p <= 1.0 for p in parts)
            and parts[0] < parts[2]
            and parts[1] < parts[3]
            and parts[0] <= parts[4] <= parts[2]
        ):
            return tuple(parts), True
    except (TypeError, ValueError):
        pass
    return DEFAULT_DOOR_ROI, False


_FALL_CFG_CACHE: Any = None


def _fall_cfg() -> Any:
    """视觉层倒地阈值（与 ``vision/configs/default.json`` 同一份，进程内缓存）。"""
    global _FALL_CFG_CACHE
    if _FALL_CFG_CACHE is None:
        try:
            from vision.config import load_config as _load_vision_config

            _FALL_CFG_CACHE = _load_vision_config().fall
        except Exception:  # noqa: BLE001 - 视觉配置缺失时退回内置默认值
            from vision.config import FallConfig

            _FALL_CFG_CACHE = FallConfig()
    return _FALL_CFG_CACHE


def settle_fall_config() -> None:
    """测试用：清掉倒地阈值缓存（改过 vision 配置后需要重新读）。"""
    global _FALL_CFG_CACHE
    _FALL_CFG_CACHE = None


def _fall_metrics(
    box: Any,
    kp: Any,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> Tuple[float, bool]:
    """框 + 关键点判倒地（REQ-DF-002）：三路证据任一成立即"疑似倒地"。

    旧实现要求「膝/踝至少 2 个可见 + 躯干角 > 65°」，在电梯鱼眼俯视机位下
    几乎判不出倒地：人躺下后躯干在画面里仍接近竖直（头在上、脚在下，只是被
    透视压扁），而腿脚常被画面下沿裁掉，膝/踝永远不可信。

    现在改用 ``vision.geometry.fall_features`` 的三路证据：

    A. 躯干与竖直方向夹角 >= 60°（侧视/平视机位）；
    B. 头部明显低于髋部；
    C. 身体在画面里被压扁（框宽/高 >= 0.85 且 可见点竖向跨度/肩宽 <= 2.6）。

    C 与距离无关，且不依赖膝/踝，专门覆盖俯视机位下人已经躺着的情况。
    返回 ``(prob 0~1, 是否疑似倒地)``；持续性由调用方（采集线程）累计。
    """
    from vision.geometry import Person, fall_features

    try:
        _x, _y, bw, bh = (float(v) for v in box[:4])
    except (TypeError, ValueError, IndexError):
        return 0.0, False
    if bh <= 0 or bw <= 0:
        return 0.0, False
    if kp is None:
        return 0.0, False
    frame_size = None
    if width and height and int(width) > 0 and int(height) > 0:
        frame_size = (int(width), int(height))
    try:
        person = Person(
            keypoints=kp,
            bbox=[_x, _y, _x + bw, _y + bh],
        )
    except Exception:  # noqa: BLE001 - 关键点形状异常时"判不出来"，不制造告警
        return 0.0, False
    features = fall_features(person, _fall_cfg(), frame_size)
    return float(features.prob), bool(features.suspect and features.evaluable)


def _box_door_metrics(
    box: Any, width: int, height: int, roi: Tuple[float, float, float, float, float]
) -> Tuple[float, bool]:
    """框 vs 门区：返回 (door_approach∈0..1, 是否满足"卡门"三证)（REQ-DF-006）。"""
    x, y, bw, bh = box
    nx1, ny1, nx2, ny2, ncx = roi
    rx1, ry1, rx2, ry2 = nx1 * width, ny1 * height, nx2 * width, ny2 * height
    door_cx = ncx * width
    ix1, iy1 = max(x, rx1), max(y, ry1)
    ix2, iy2 = min(x + bw, rx2), min(y + bh, ry2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    overlap = (iw * ih) / float(max(1, bw * bh))
    door_approach = _clamp(overlap)
    door_w = max(1.0, rx2 - rx1)
    cover = iw / door_w
    left, right = door_cx - x, (x + bw) - door_cx
    cross = left > 0 and right > 0 and left >= 0.15 * bw and right >= 0.15 * bw
    stuck_raw = overlap >= 0.35 and cross and cover >= 0.50
    return door_approach, stuck_raw


def _blackout_hit(ts: int, black_since: int, last_person_ts: int) -> bool:
    """持续黑屏且黑屏前刚刚还有人的判定（纯函数，便于单测）。"""
    if not black_since:
        return False
    if int(ts) - int(black_since) < BLACK_PERSIST_MS:
        return False
    if not last_person_ts:
        return False
    return (int(black_since) - int(last_person_ts)) <= BLACK_PERSON_RECENT_MS


def _rect_distance(px: float, py: float, box: Tuple[float, float, float, float]) -> float:
    x1, y1, x2, y2 = box
    dx = max(x1 - px, 0.0, px - x2)
    dy = max(y1 - py, 0.0, py - y2)
    return math.hypot(dx, dy)


def _person_can_reach_button(
    box: Any,
    kp: Any,
    panel: Any,
    width: int,
    height: int,
    fallen: bool,
) -> Tuple[bool, float]:
    """返回 (当前能否触及紧急按钮, 距离像素)。

    站姿：按钮底边不能高于「肩部 - 0.45×身高」的可达高度（成年人肩到指尖约
    0.40~0.45 倍身高）；不按水平距离判，避免把车另一侧的人误判成够不到——他们
    可以走过去。
    倒姿：**必须真的够到按钮框**才算够得到 —— 人已经躺在地上，只有手落进按钮
    区域才可能按下；手离按钮框还有一段距离就是"倒地后够不到按钮"。旧规则用
    「最近手腕到按钮框 ≤ 0.55×框对角线」太宽松：躺地的人框会变宽，几乎总判够得到。
    """
    bx1, by1 = panel.x1 * width, panel.y1 * height
    bx2, by2 = panel.x2 * width, panel.y2 * height
    box_px = (bx1, by1, bx2, by2)
    # 按钮框外扩 2% 画幅：手指点在按钮边缘算按到。
    mx, my = 0.02 * width, 0.02 * height
    wrists = []
    if kp is not None:
        for index in (7, 8):
            try:
                point = kp[index]
                if float(point[2]) >= 0.3:
                    wrists.append((float(point[0]), float(point[1])))
            except (TypeError, ValueError, IndexError):
                continue
    for wx, wy in wrists:
        if bx1 - mx <= wx <= bx2 + mx and by1 - my <= wy <= by2 + my:
            return True, 0.0
    x, y, bw, bh = [float(v) for v in box[:4]]
    if fallen:
        # 倒在地上的姿态：够不到就是够不到，不再给"身体尺寸"折扣。
        if not wrists:
            distance = _rect_distance(x + bw / 2.0, y + bh / 2.0, box_px)
        else:
            distance = min(_rect_distance(wx, wy, box_px) for wx, wy in wrists)
        return False, distance
    shoulder_y = None
    if kp is not None:
        try:
            if float(kp[5][2]) >= 0.3 and float(kp[6][2]) >= 0.3:
                shoulder_y = (float(kp[5][1]) + float(kp[6][1])) / 2.0
        except (TypeError, ValueError, IndexError):
            shoulder_y = None
    if shoulder_y is None:
        shoulder_y = y + 0.22 * bh
    max_reach_y = shoulder_y - 0.45 * bh
    gap = max(0.0, max_reach_y - by2)
    return gap <= 0.0, gap


def _wrist_door_pry(
    kp: Any, width: int, height: int, roi: Tuple[float, float, float, float, float]
) -> bool:
    """腕部是否持续贴近门缝（扒门/推门的几何证据）。

    只看「手腕落进门框 ROI 且距门缝 <= 0.28 个门宽」；持续性由调用方累计
    ``PRY_PERSIST_MS``。刻意不要求双手：单手抓住/推门同样是扒门动作。
    """
    if kp is None:
        return False
    nx1, ny1, nx2, ny2, ncx = roi
    rx1, ry1, rx2, ry2 = nx1 * width, ny1 * height, nx2 * width, ny2 * height
    door_w = rx2 - rx1
    if door_w <= 1.0:
        return False
    seam_x = ncx * width
    near = max(6.0, 0.28 * door_w)
    for index in (7, 8):  # 左右腕
        try:
            point = kp[index]
            if float(point[2]) < 0.3:
                continue
            wx, wy = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if rx1 <= wx <= rx2 and ry1 <= wy <= ry2 and abs(wx - seam_x) <= near:
            return True
    return False


def _wrist_reach_up(kp: Any, box: Any, rise_ratio: float = 0.05) -> bool:
    """任意手腕是否抬到「肩线以上」——正在向上伸手（可能去够按钮）。

    这是按钮区**未识别**时的兜底证据：够按钮一定是把手举到肩膀以上。
    判不出来的时候（肩/腕不可信）返回 False —— 不确定就不下结论。
    """
    if kp is None:
        return False
    try:
        x, y, bw, bh = (float(v) for v in box[:4])
    except (TypeError, ValueError, IndexError):
        return False
    if bh <= 0:
        return False
    shoulder_y = None
    try:
        if float(kp[5][2]) >= 0.3 and float(kp[6][2]) >= 0.3:
            shoulder_y = (float(kp[5][1]) + float(kp[6][1])) / 2.0
    except (TypeError, ValueError, IndexError):
        shoulder_y = None
    if shoulder_y is None:
        shoulder_y = y + 0.22 * bh
    limit = shoulder_y - rise_ratio * bh
    for index in (9, 10):
        try:
            point = kp[index]
            if float(point[2]) >= 0.3 and float(point[1]) <= limit:
                return True
        except (TypeError, ValueError, IndexError):
            continue
    return False


def _fallen_without_reach(kp: Any, box: Any, fallen: bool) -> bool:
    """倒地且手没有举到肩线以上 → 按不到墙面按钮（按钮区未识别时的推断）。

    只对"已经倒地"的人生效：站着的人手放下是正常姿态，不能据此报"够不到"。
    """
    if not fallen:
        return False
    return not _wrist_reach_up(kp, box)


class _PoseDetector:
    """YOLO-pose ONNX 人体检测 + 17 关键点（优先 onnxruntime，回退 cv2.dnn；RP-001/006/012）。

    yolo26s 是端到端 NMS-free 导出，cv2.dnn 跑它比 onnxruntime 慢 3~5 倍，
    所以装了 onnxruntime 就优先用它；没装时仍可退回 cv2.dnn，零新增依赖的部署形态不受影响。
    """

    def __init__(self, model_path: Any) -> None:
        import cv2

        self.cv2 = cv2
        self.session = None
        self.input_name = ""
        try:
            import onnxruntime as ort

            try:
                from vision.config import pose_session_options

                session_options = pose_session_options()
            except Exception:  # noqa: BLE001 - 拿不到选项就用 ORT 默认线程
                session_options = None
            self.session = ort.InferenceSession(
                str(model_path),
                sess_options=session_options,
                providers=["CPUExecutionProvider"],
            )
            self.input_name = self.session.get_inputs()[0].name
        except Exception:  # noqa: BLE001 - 没装 onnxruntime / 模型不兼容时回退 cv2.dnn
            self.session = None
        self.net = None if self.session is not None else self._load_cv2(model_path)
        self.input = 640
        self.conf = 0.25
        self.nms = 0.45
        self.min_ratio = 0.02

    @staticmethod
    def _load_cv2(model_path: Any) -> Any:
        import os
        import tempfile
        from pathlib import Path

        import cv2

        # OpenCV 不能直接读含中文的绝对路径：先落地到 ASCII 临时文件再加载，加载后即删
        data = Path(model_path).read_bytes()
        fd, tmp = tempfile.mkstemp(suffix=".onnx")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            return cv2.dnn.readNetFromONNX(tmp)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def detect(self, image: Any) -> Tuple[list, list]:
        cv2 = self.cv2
        h, w = image.shape[:2]
        size = int(self.input)
        # 等比缩放 + 灰边填充（letterbox）：竖屏/超宽视频直接拉伸会把人物压扁，检测置信度会掉到
        # 0.05 以下（实测 486x1080 → 640x640 拉伸时），等比填充后可回到 0.5+。
        scale = min(size / float(max(1, w)), size / float(max(1, h)))
        new_w, new_h = int(round(w * scale)), int(round(h * scale))
        pad_x, pad_y = (size - new_w) // 2, (size - new_h) // 2
        canvas = cv2.copyMakeBorder(
            cv2.resize(image, (new_w, new_h)),
            pad_y, size - new_h - pad_y, pad_x, size - new_w - pad_x,
            cv2.BORDER_CONSTANT, value=(114, 114, 114),
        )
        blob = cv2.dnn.blobFromImage(
            canvas, 1.0 / 255.0, (size, size), swapRB=True, crop=False
        )
        if self.session is not None:
            out = self.session.run(None, {self.input_name: blob})[0]
        else:
            self.net.setInput(blob)
            out = self.net.forward()
        raw = out[0]
        return self._parse(raw, scale, pad_x, pad_y, w, h)

    def _parse(
        self, raw: Any, scale: float, pad_x: int, pad_y: int, w: int, h: int
    ) -> Tuple[list, list]:
        # 两种导出排布：
        #   v8/v11  (56, 8400) → 转置成 (8400, 56)：4 cxcywh + 1 conf + 17*3
        #   yolo26  (300, 57)  → 端到端 NMS-free：4 xyxy + conf + cls + 17*3（像素坐标）
        e2e = raw.ndim == 2 and raw.shape[1] == 57
        rows = raw if e2e else raw.T
        boxes, scores, kpts = [], [], []
        for row in rows:
            conf = float(row[4])
            if conf < self.conf:
                continue
            if e2e:
                x1 = (float(row[0]) - pad_x) / scale
                y1 = (float(row[1]) - pad_y) / scale
                dw = (float(row[2]) - float(row[0])) / scale
                dh = (float(row[3]) - float(row[1])) / scale
                kp = row[6:57].reshape(17, 3).astype("float32").copy()
            else:
                cx, cy, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
                # letterbox 反变换：先减 padding，再除 scale
                x1 = (cx - bw / 2.0 - pad_x) / scale
                y1 = (cy - bh / 2.0 - pad_y) / scale
                dw, dh = bw / scale, bh / scale
                kp = row[5:56].reshape(17, 3).astype("float32").copy()
            if dw < w * self.min_ratio or dh < h * self.min_ratio:
                continue
            boxes.append([int(x1), int(y1), int(dw), int(dh)])
            scores.append(conf)
            kp[:, 0] = (kp[:, 0] - pad_x) / scale
            kp[:, 1] = (kp[:, 1] - pad_y) / scale
            kpts.append(kp)
        if not boxes:
            return [], []
        try:
            idxs = cv2.dnn.NMSBoxes(boxes, scores, self.conf, self.nms)
        except Exception:  # noqa: BLE001
            idxs = list(range(len(boxes)))
        keep = [int(i) for i in (idxs if len(idxs) else [])]
        return [boxes[i] for i in keep], [kpts[i] for i in keep]


# ---------------------------------------------------------------- 采集线程


def _now_ms() -> int:
    return int(time.time() * 1000)


class _Worker(threading.Thread):
    def __init__(self, cfg: RealtimeConfig, emit: Callable[[Decision], None]) -> None:
        super().__init__(name="realtime-capture", daemon=True)
        self.cfg = cfg
        self.emit = emit
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        self.status = LiveStatus(state=STATE_DISABLED, dwell_sec=cfg.dwell_sec)
        self._jpeg = b""
        self._latest_ts = 0
        self._last_gap_ms = 0
        self._prev_ts = 0
        self._feature_mode = FEATURE_MODE_L0
        self._pose = None
        self._last_dets: Any = None
        self._count_window: deque = deque(maxlen=7)
        self._count_stab = CountStabilizer()
        self._door = door_svc.UNIDENTIFIED
        self._door_consensus = door_svc.DoorConsensus(window=16, min_hits=3)
        self._door_retry = False
        self._door_checked = 0
        self._button: Optional[button_svc.ButtonPanel] = None
        self._button_manual = False
        self._button_unreach_since = 0
        self._button_distance = 0.0
        self._fall_since = 0
        self._stuck_since = 0
        self._pry_since = 0
        self._black_since = 0
        self._hand_stuck = hand_stuck_svc.HandStuckTracker(
            hand_stuck_svc.HAND_STUCK_PERSIST_SEC
        )
        self._door_near_since = 0
        self._door_near_peak = 0.0
        self._door_action = door_action_svc.DoorActionTracker()
        self._last_person_ts = 0
        self._last_person_count = 0
        self._occupied_since = 0

    # ---- 对外读取
    def snapshot(self) -> Tuple[LiveStatus, bytes, int]:
        with self._lock:
            status = replace(self.status)
            return status, self._jpeg, self._latest_ts

    def request_stop(self) -> None:
        self._stop_evt.set()

    def apply_door(self, roi: door_svc.DoorRoi) -> None:
        """看板点选标定后热更新门区（无需重启采集线程）。"""
        with self._lock:
            self._door = roi
            self._door_consensus.reset()
            self._door_retry = False
            self._hand_stuck.reset()
            self._door_action.reset()
            self._door_near_since = 0
            self._door_near_peak = 0.0
            self.status.door_roi = roi.source
            self.status.door_box = roi.as_public()
            self.status.door_conf = float(roi.confidence)

    def reset_door(self) -> None:
        """清除门区并请求下一帧立即重新自动识别。"""
        with self._lock:
            self._door = door_svc.UNIDENTIFIED
            self._door_consensus.reset()
            self._door_retry = True
            self._hand_stuck.reset()
            self._door_action.reset()
            self._door_near_since = 0
            self._door_near_peak = 0.0
            self.status.door_roi = door_svc.SOURCE_UNIDENTIFIED
            self.status.door_box = None
            self.status.door_conf = 0.0

    def _accept_door_candidate(self, candidate: Optional[door_svc.DoorRoi]) -> bool:
        """单帧高置信直接采纳，否则走多帧共识。"""
        if candidate is None:
            return False
        accepted = None
        if candidate.confidence >= 0.93:
            accepted = candidate
        else:
            accepted = self._door_consensus.add(candidate)
        if accepted is None:
            return False
        with self._lock:
            self._door = accepted
            self._door_consensus.reset()
            self.status.door_roi = accepted.source
            self.status.door_box = accepted.as_public()
            self.status.door_conf = float(accepted.confidence)
        log.info("realtime_door_auto conf=%.2f", accepted.confidence)
        return True

    def apply_button(self, panel: button_svc.ButtonPanel) -> None:
        """看板点选标定后热更新紧急按钮区。"""
        with self._lock:
            self._button = panel
            self._button_manual = True
            self.status.button_box = panel.as_public()
            self.status.button_conf = float(panel.confidence)
            self.status.button_source = panel.source

    def _door_pixel_roi(self, width: int, height: int) -> Tuple[int, int, int, int]:
        if self._door.identified:
            return (
                int(self._door.x1 * width),
                int(self._door.y1 * height),
                int(self._door.x2 * width),
                int(self._door.y2 * height),
            )
        return (0, int(0.66 * height), width, height)

    # ---- 状态更新
    def _set_state(self, state: str, reason: str = "") -> None:
        with self._lock:
            self.status.state = state
            self.status.reason = reason
            self.status.feature_mode = self._feature_mode

    def _fail(self, code: str) -> None:
        self._set_state(STATE_FAILED, code)
        log.warning("realtime_failed reason=%s", code)

    def _publish(self, image: Any, ts: int, fall_prob: float = 0.0, alert: bool = False) -> None:
        try:
            import cv2

            drawn = image
            dets = self._last_dets
            if dets:
                try:
                    from .overlay import draw_detections

                    drawn = draw_detections(
                        image,
                        dets[0],
                        dets[1],
                        fall_prob=float(fall_prob),
                        alert=bool(alert),
                        fall_probs=getattr(self, "_last_probs", None),
                        count=len(dets[0]),
                    )
                except Exception:  # noqa: BLE001 - 叠加失败退回原图
                    drawn = image
            ok, buf = cv2.imencode(".jpg", drawn, [int(cv2.IMWRITE_JPEG_QUALITY), _JPEG_QUALITY])
            if ok:
                with self._lock:
                    self._jpeg = bytes(buf)
                    self._latest_ts = ts
        except Exception:  # noqa: BLE001 - 编码失败不阻断判决
            pass

    def _call_emit(self, decision: Decision) -> None:
        try:
            self.emit(decision)
        except Exception as exc:  # noqa: BLE001 - 上报失败不拖垮采集
            log.warning("realtime_report_failed err=%s", type(exc).__name__)

    def _emit_anomaly(
        self,
        ts: int,
        event_type: str,
        urgency: int,
        confidence: float,
        reasons: list,
        people_count: int,
        trapped: bool = False,
    ) -> None:
        """画面黑屏 / 卡门 / 扒门的边沿告警。

        契约只允许 normal/estop/trapped/pry/faint：黑屏与卡门用 trapped + reason
        里的 ``blackout=true`` / ``door_stuck=true`` 区分，前端据此显示具体标签。
        """
        self._call_emit(
            Decision(
                ts=int(ts),
                device_id=self.cfg.device_id,
                trapped=bool(trapped),
                urgency=int(urgency),
                location=self.cfg.location,
                people_count=int(people_count),
                event_type=event_type,
                confidence=float(confidence),
                reason=list(reasons),
            )
        )

    # ---- 打开设备
    def _open(self, cv2: Any) -> Optional[Any]:
        if self.cfg.video_source:
            cap = cv2.VideoCapture(self.cfg.video_source)
            return cap if cap is not None and cap.isOpened() else None
        backends = []
        for name in ("CAP_DSHOW", "CAP_MSMF"):
            value = getattr(cv2, name, None)
            if value is not None:
                backends.append(value)
        backends.append(0)
        for backend in backends:
            try:
                cap = cv2.VideoCapture(self.cfg.device_index, backend)
            except Exception:  # noqa: BLE001
                continue
            if cap is not None and cap.isOpened():
                return cap
            if cap is not None:
                cap.release()
        return None

    # ---- 特征
    def _features(self, cv2: Any, image: Any, background: Any, feat: _FeatState, roi: Tuple[int, int, int, int], width: int, height: int) -> Tuple[int, float, float]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        mask = background.apply(gray) if background is not None else None
        if feat.prev_gray is not None:
            diff = cv2.absdiff(feat.prev_gray, gray)
            _code, diff_mask = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
            mask = diff_mask if mask is None else cv2.bitwise_or(mask, diff_mask)
        feat.prev_gray = gray
        if mask is None:
            return feat.last_count, 0.0, 0.0
        try:
            mask = cv2.medianBlur(mask, 5)
        except Exception:  # noqa: BLE001
            pass
        try:
            _code, binary = cv2.threshold(mask, 200, 255, cv2.THRESH_BINARY)
        except Exception:  # noqa: BLE001
            binary = mask
        fg_pixels = int(cv2.countNonZero(binary))
        fg_ratio = fg_pixels / float(max(1, width * height))
        min_area = max(1.0, 0.002 * width * height)
        try:
            contours = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        except Exception:  # noqa: BLE001
            contours = []
        valid = [c for c in contours if cv2.contourArea(c) >= min_area]
        if fg_ratio < 0.005 or not valid:
            raw_count = 0
        else:
            raw_count = min(8, len(valid))
        if raw_count > feat.last_count:
            feat.last_count = int(raw_count)
            feat.empty_run = 0
        elif raw_count == 0:
            feat.empty_run += 1
            if feat.empty_run >= 25:
                feat.last_count = 0
                feat.empty_run = 0
        else:
            feat.empty_run = 0
        x1, y1, x2, y2 = roi
        door_area = max(1, (x2 - x1) * (y2 - y1))
        door_fg = int(cv2.countNonZero(binary[y1:y2, x1:x2]))
        door_ratio = door_fg / float(door_area)
        in_door = 0
        for item in valid:
            bx, by, bw, bh = cv2.boundingRect(item)
            if by + bh >= y1 and by <= y2 and bx < x2 and bx + bw > x1:
                in_door += 1
        person_in_door = (in_door / float(feat.last_count)) if feat.last_count else 0.0
        door = _clamp(0.6 * (door_ratio / 0.35) + 0.4 * person_in_door)
        crowd = _clamp(fg_ratio / 0.45)
        return feat.last_count, door, crowd

    # ---- L1 特征（YOLO-pose 检测 + 关键点 · 人数/倒地/卡门）
    def _pose_features(
        self, cv2: Any, image: Any, ts: int, width: int, height: int
    ) -> Tuple[
        int, float, float, float, bool, bool, bool, bool, bool, bool,
        door_action_svc.DoorActionState,
    ]:
        h, w = image.shape[:2]
        boxes, kpts = self._pose.detect(image)
        # 人数：先去噪（面积太小/贴边残框），再取最近 7 帧中位数，压住单帧漏检
        min_area = 0.002 * float(w * h)
        valid = [
            (box, kpts[i] if i < len(kpts) else None)
            for i, box in enumerate(boxes)
            if float(box[2]) * float(box[3]) >= min_area
        ]
        raw = min(8, len(valid))
        self._last_dets = ([box for box, _kp in valid], [kp for _box, kp in valid])
        self._last_probs: list = []
        self._count_window.append(raw)
        ordered = sorted(self._count_window)
        # 近期中位数先去抖，再交给锁存器：确定后 5 s 内不因漏检掉人数
        count = self._count_stab.update(int(ordered[len(ordered) // 2]), ts)
        area = 0.0
        for box, _kp in valid:
            area += float(box[2]) * float(box[3])
        crowd = _clamp((area / float(max(1, w * h))) / 0.35)
        fall_prob = 0.0
        fall_raw = False
        door = 0.0
        stuck_raw = False
        pry_raw = False
        fallen_flags = []
        for box, kp in valid:
            person_prob = 0.0
            person_fallen = False
            if kp is not None:
                fp, fraw = _fall_metrics(box, kp, width, height)
                person_prob = float(fp)
                person_fallen = bool(fraw or fp >= 0.5)
                if fp > fall_prob:
                    fall_prob = fp
                fall_raw = fall_raw or fraw
            fallen_flags.append(person_fallen)
            self._last_probs.append(person_prob)
            da = door_svc.approach(box, self._door, width, height)
            if da > door:
                door = da
            if self._door.identified:
                door_tuple = self._door.as_tuple()
                _da2, sraw = _box_door_metrics(box, width, height, door_tuple)
                stuck_raw = stuck_raw or sraw
                # 身体也要在门区附近，避免门区误识别时“手碰巧经过”就判扒门
                if da >= 0.30 and _wrist_door_pry(kp, width, height, door_tuple):
                    pry_raw = True
        if fall_raw:
            if not self._fall_since:
                self._fall_since = ts
        else:
            self._fall_since = 0
        fall_bool = bool(self._fall_since and ts - self._fall_since >= FALL_PERSIST_MS)

        # 紧急按钮可达性：任意一人够得到就算“有人能按”，避免多人场景误报。
        button_unreach_raw = False
        self._button_distance = 0.0
        if self._button is not None and valid:
            distances = []
            any_reach = False
            for index, (box, kp) in enumerate(valid):
                fallen = fallen_flags[index] if index < len(fallen_flags) else False
                reach, distance = _person_can_reach_button(
                    box, kp, self._button, width, height, bool(fallen)
                )
                distances.append(distance)
                if reach:
                    any_reach = True
            self._button_distance = min(distances) if distances else 0.0
            button_unreach_raw = not any_reach
        elif valid:
            # 按钮区未标定/未识别时的兜底推断：有人已经倒地、而且手没举到肩线以上，
            # 那就按不到墙上的按钮。证据强度弱一档，但比"完全不给结论"更有用；
            # 站着的人手放下是正常姿态，这里不参与判定（不会造成误报）。
            button_unreach_raw = any(
                _fallen_without_reach(kp, box, bool(fallen_flags[i]))
                for i, (box, kp) in enumerate(valid)
                if i < len(fallen_flags)
            )
        if button_unreach_raw:
            if not self._button_unreach_since:
                self._button_unreach_since = ts
        else:
            self._button_unreach_since = 0
        button_unreach_bool = bool(
            self._button_unreach_since
            and ts - self._button_unreach_since >= BUTTON_PERSIST_MS
        )

        if stuck_raw:
            if not self._stuck_since:
                self._stuck_since = ts
        else:
            self._stuck_since = 0
        stuck_bool = bool(self._stuck_since and ts - self._stuck_since >= STUCK_PERSIST_MS)
        if pry_raw:
            if not self._pry_since:
                self._pry_since = ts
        else:
            self._pry_since = 0
        pry_bool = bool(self._pry_since and ts - self._pry_since >= PRY_PERSIST_MS)

        # 手卡门：手腕持续卡在门缝带里。门区必须是人工标定/随视频上传的，
        # 自动识别的门区不采信 —— 否则「随便一条竖边」都会被当成门缝。
        hand_hit = None
        if hand_stuck_svc.door_trusted_for_hand_stuck(self._door):
            for _box, kp in valid:
                if kp is None:
                    continue
                hit = hand_stuck_svc.hand_in_seam(kp, self._door, width, height)
                if hit is not None and (hand_hit is None or hit.dx_ratio < hand_hit.dx_ratio):
                    hand_hit = hit
        hand_stuck_bool = self._hand_stuck.push(ts, hand_hit)

        # 贴门 + 扒门动作：逐人送进门区接近度与手腕坐标，只有同一个人
        # 两项证据同时成立，action.forced 才为真。
        action_people = []
        for person_index, (box, kp) in enumerate(valid):
            approach = door_svc.approach(box, self._door, width, height)
            wrist_samples = []
            if kp is not None:
                for wrist in (9, 10):
                    try:
                        if float(kp[wrist][2]) >= 0.30:
                            wrist_samples.append(
                                (wrist, float(kp[wrist][0]), float(kp[wrist][1]))
                            )
                    except (TypeError, ValueError, IndexError):
                        continue
            action_people.append((person_index, approach, wrist_samples, box))
        action = self._door_action.push(
            ts, action_people, self._door, width, height
        )

        kpts_ok = False
        for _box, kp in valid:
            if kp is None:
                continue
            vis = sum(1 for point in kp if float(point[2]) > 0.3)
            if vis >= 6:
                kpts_ok = True
                break
        return (count, float(door), float(crowd), float(fall_prob), fall_bool,
                stuck_bool, kpts_ok, pry_bool, button_unreach_bool, hand_stuck_bool,
                action)

    # ---- 主循环
    def run(self) -> None:
        try:
            import cv2
        except Exception as exc:  # noqa: BLE001
            self._fail("RT_INTERNAL")
            log.warning("realtime_cv2_missing err=%s", type(exc).__name__)
            return
        self._set_state(STATE_OPENING, "opening")
        cap = self._open(cv2)
        if cap is None:
            self._fail("RT_DEVICE_NOT_FOUND")
            return

        try:
            from model.config import MODE_DEMO, RuntimeConfig, ThresholdConfig
            from model.signals import SignalEstimator
            from model.state_machine import StateMachine
        except Exception as exc:  # noqa: BLE001
            cap.release()
            self._fail("RT_INTERNAL")
            log.warning("realtime_model_missing err=%s", type(exc).__name__)
            return

        rt_cfg = RuntimeConfig(
            thresholds=ThresholdConfig(dwell_threshold=float(self.cfg.dwell_sec)),
            device_id=self.cfg.device_id,
            location=self.cfg.location,
            mode=MODE_DEMO,
            demo_threshold=True,
        )
        estimator = SignalEstimator(rt_cfg)
        machine = StateMachine(
            rt_cfg,
            door_trap_threshold=_trap_door_threshold(),
            min_persons=_trap_min_persons(),
        )
        try:
            background = cv2.createBackgroundSubtractorMOG2(
                history=300, varThreshold=16, detectShadows=False
            )
        except Exception:  # noqa: BLE001
            background = None
        feat = _FeatState()
        edge = EdgeDetector(_REARM_HOLD_MS)
        stuck_edge = EdgeDetector(3000)
        pry_edge = EdgeDetector(3000)
        black_edge = EdgeDetector(3000)
        hand_stuck_edge = EdgeDetector(3000)
        button_fall_edge = EdgeDetector(3000)
        button_trap_edge = EdgeDetector(3000)
        button_plain_edge = EdgeDetector(3000)
        model_path = _pose_model_path()
        if model_path is not None:
            try:
                self._pose = _PoseDetector(model_path)
                self._feature_mode = FEATURE_MODE_L1
                log.info("realtime_pose_loaded model=%s", model_path.name)
            except Exception as exc:  # noqa: BLE001 - 权重损坏/opencv 不支持即降级 L0
                self._pose = None
                self._feature_mode = FEATURE_MODE_L0
                log.warning("realtime_pose_unavailable err=%s", type(exc).__name__)
        # 门区：人工标定（RT_DOOR_ROI / 看板点选并落盘）优先；否则首帧自动候选；都没有就是「未识别」
        configured = door_svc.parse_roi(str(getattr(config, "RT_DOOR_ROI", "") or ""))
        if configured is None:
            configured = load_saved_door()
        self._door = configured or door_svc.UNIDENTIFIED
        self._button = load_saved_button()
        self._button_manual = self._button is not None
        with self._lock:
            self.status.feature_mode = self._feature_mode
            self.status.door_roi = self._door.source
            self.status.door_conf = float(self._door.confidence)
            if self._button is not None:
                self.status.button_box = self._button.as_public()
                self.status.button_conf = float(self._button.confidence)
                self.status.button_source = self._button.source
        interval = 1.0 / float(self.cfg.target_fps)
        roi = (0, int(0.66 * 480), 640, 480)
        first_frame = True
        last_heartbeat = 0
        last_loop = time.monotonic()
        fps = 0.0

        try:
            while not self._stop_evt.is_set():
                loop_start = time.monotonic()
                ok, image = cap.read()
                if not ok or image is None:
                    if self.cfg.video_source:
                        try:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        except Exception:  # noqa: BLE001
                            self._fail("RT_DROPPED")
                            break
                        continue
                    cap = self._reconnect(cv2, cap)
                    if cap is None:
                        break
                    continue

                if first_frame:
                    first_frame = False
                    try:
                        height, width = image.shape[:2]
                    except Exception:  # noqa: BLE001
                        height, width = 480, 640
                    if not self._door.identified:
                        if self._accept_door_candidate(door_svc.detect_candidate(image)):
                            roi = self._door_pixel_roi(int(width), int(height))
                        else:
                            log.info("realtime_door_unidentified: 请在看板上点选门区")
                    roi = self._door_pixel_roi(int(width), int(height))
                    self._set_state(STATE_LIVE, "live")
                else:
                    try:
                        height, width = image.shape[:2]
                    except Exception:  # noqa: BLE001
                        pass
                    # 未识别时每 120 帧再试一次（人走动/门开关后场景可能变化）；
                    # 「重新识别」会置 _door_retry，让下一帧立即重试。
                    retry_due = self._door_retry or int(self.status.frame_seq) % 120 == 0
                    if not self._door.identified and retry_due:
                        self._door_retry = False
                        if self._accept_door_candidate(door_svc.detect_candidate(image)):
                            roi = self._door_pixel_roi(int(width), int(height))

                # 紧急按钮面板：未人工标定时，每 120 帧尝试自动识别一次。
                if (
                    self._door.identified
                    and not self._button_manual
                    and int(self.status.frame_seq) % BUTTON_AUTO_EVERY == 0
                ):
                    panel = button_svc.detect_panel(image, self._door)
                    # 自动识别只当"高置信兜底"：低置信面板常落在人身上/地面上，
                    # 一旦拿它判"够得到"会把真正的"够不到按钮"压掉。
                    if panel is not None and float(panel.confidence) >= 0.70:
                        self._button = panel
                        with self._lock:
                            self.status.button_box = panel.as_public()
                            self.status.button_conf = float(panel.confidence)
                            self.status.button_source = panel.source
                        log.info("realtime_button_auto conf=%.2f", panel.confidence)

                ts = _now_ms()
                if self._pose is not None:
                    (count, door, crowd, fall_prob, fall_bool, stuck_bool, kpts_ok,
                     pry_bool, button_unreach_bool, hand_stuck_bool,
                     door_action) = self._pose_features(
                        cv2, image, ts=ts, width=int(width), height=int(height)
                    )
                else:
                    c_l0, door, crowd = self._features(
                        cv2, image, background, feat, roi, int(width), int(height)
                    )
                    count, fall_prob, fall_bool, stuck_bool, kpts_ok, pry_bool = (
                        int(c_l0), 0.0, False, False, False, False
                    )
                    button_unreach_bool = False
                    hand_stuck_bool = False
                    door_action = door_action_svc.DoorActionState()
                    self._button_unreach_since = 0

                # 新告警必须同时满足：持续贴门 + 同一人有手从门缝向外拉开的动作。
                # 只贴门（door_near）或只碰门（hand_open）都不会触发这条告警。
                door_near_bool = bool(door_action.near)
                door_forced_bool = bool(door_action.forced)
                self._door_near_since = (
                    ts - int(door_action.near_seconds * 1000)
                    if door_near_bool else 0
                )
                self._door_near_peak = float(door_action.approach)

                # 画面黑屏：平均亮度低 + 持续 2s + 黑屏前 1.5s 内有人。
                try:
                    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                    luma = float(cv2.mean(gray)[0])
                except Exception:  # noqa: BLE001
                    luma = 255.0
                if int(count) > 0:
                    self._last_person_ts = ts
                    self._last_person_count = int(count)
                if luma <= BLACK_LUMA_MAX:
                    if not self._black_since:
                        self._black_since = ts
                else:
                    self._black_since = 0
                blackout_sec = (ts - self._black_since) / 1000.0 if self._black_since else 0.0
                blackout_bool = _blackout_hit(ts, self._black_since, self._last_person_ts)
                vision = VisionOut(
                    ts=ts,
                    person_count=int(count),
                    fall_prob=float(fall_prob),
                    door_approach=float(door),
                    crowded=float(crowd),
                    keypoints_ok=bool(kpts_ok),
                )
                # 门区识别后启用「靠近门≥阈值」的困人条件；未识别时用 1.01（不可达）保证不判困人，
                # 避免在普通房间/桌面场景里把「坐满 8 秒」误报成困人。
                machine.door_trap_threshold = (
                    _trap_door_threshold() if self._door.identified else 1.01
                )
                try:
                    evidence = estimator.update(vision, None)
                    decision = machine.step_evidence(evidence, None)
                except Exception as exc:  # noqa: BLE001 - 单帧异常不断流
                    log.warning("realtime_frame_failed err=%s", type(exc).__name__)
                    self._stop_evt.wait(interval)
                    continue
                if decision.urgency > 2:
                    decision = replace(decision, urgency=2, event_type="trapped")

                # 三类“画面/门区异常”单独成告警；契约事件类型不变，具体标签写在 reason。
                fire_black = black_edge.update(blackout_bool, ts)
                fire_stuck = stuck_edge.update(bool(stuck_bool), ts)
                # 旧「手腕贴门缝」只作辅助证据，不再独立发扒门告警；
                # 只有持续贴门 + 同一人手从门缝向外拉开才触发。
                fire_pry = pry_edge.update(bool(door_forced_bool), ts)
                fire_hand_stuck = hand_stuck_edge.update(bool(hand_stuck_bool), ts)
                if fire_black:
                    recent = max(0.0, (self._black_since - self._last_person_ts) / 1000.0)
                    self._emit_anomaly(
                        ts,
                        "trapped",
                        2,
                        0.60,
                        [
                            "blackout=true",
                            "画面持续黑屏 %.1fs（平均亮度 %.0f）" % (blackout_sec, luma),
                            "黑屏前 %.1fs 内仍有人员（%d 人）" % (recent, self._last_person_count),
                            "vision_only=true",
                        ],
                        self._last_person_count,
                    )
                elif fire_hand_stuck:
                    hit = self._hand_stuck.last_hit
                    self._emit_anomaly(
                        ts,
                        "trapped",
                        2,
                        0.62,
                        [
                            "hand_stuck=true",
                            "手/腕持续卡在门缝 %.1fs（距门缝 %.1f%% 门宽，初判腕部 %s）"
                            % (
                                self._hand_stuck.persist_ms / 1000.0,
                                (hit.dx_ratio * 100.0) if hit is not None else 0.0,
                                "左腕" if (hit is not None and hit.wrist == 9) else "右腕",
                            ),
                            "door_source=" + (self._door.source or "unknown"),
                        ],
                        int(count),
                    )
                elif fire_pry:
                    # 双手扒门（两只手反向撑开）比单手更明确，优先报它
                    is_both = door_action.event_both is not None
                    action_event = (
                        door_action.event_both if is_both else door_action.event
                    )
                    gesture_text = (
                        "双手向左右两侧撑开" if is_both else "单手从门缝向外拉开"
                    )
                    self._emit_anomaly(
                        ts,
                        "pry",
                        2,
                        0.72 if is_both else 0.68,
                        [
                            "door_forced_open=true",
                            "hand_open_gesture=both" if is_both else "hand_open_gesture=single",
                            "door_approach=%.2f >= %.2f"
                            % (float(door_action.approach), DOOR_NEAR_THRESHOLD),
                            "hand_open_motion=true",
                            "%s %.0fpx（持续贴门 %.1fs）"
                            % (
                                gesture_text,
                                action_event.pull_px if action_event else 0.0,
                                float(door_action.near_seconds),
                            ),
                            "door_source=" + (self._door.source or "unknown"),
                        ],
                        int(count),
                    )
                elif fire_stuck:
                    self._emit_anomaly(
                        ts,
                        "trapped",
                        2,
                        0.55,
                        [
                            "door_stuck=true",
                            "人体框持续压在门区 %.1fs（卡门三证）" % ((ts - self._stuck_since) / 1000.0),
                            "door_approach=%.2f" % float(door),
                        ],
                        int(count),
                    )

                # 紧急按钮可达性：倒地够不到 → 紧急；被困够不到 → 告警。
                button_fall = bool(button_unreach_bool and fall_bool)
                button_trap = bool(button_unreach_bool and decision.trapped and not fall_bool)
                button_plain = bool(button_unreach_bool and not fall_bool and not decision.trapped)
                fire_btn_fall = button_fall_edge.update(button_fall, ts)
                fire_btn_trap = button_trap_edge.update(button_trap, ts)
                fire_btn_plain = button_plain_edge.update(button_plain, ts)
                hold_sec = (ts - self._button_unreach_since) / 1000.0 if self._button_unreach_since else 0.0
                if fire_btn_fall:
                    fall_reason = [
                        "button_unreachable=true",
                        "fall=true",
                        "倒地后无法触及紧急按钮（持续 %.1fs，最近距离 %.0fpx）" % (hold_sec, self._button_distance),
                        "button_source=" + (self._button.source if self._button else "none"),
                    ]
                    if self._button is None:
                        # 按钮区没标定：这条结论是"倒地 + 手没举过肩线"推断出来的
                        fall_reason.append("button_infer=hand_below_shoulder")
                    self._emit_anomaly(
                        ts,
                        "faint",
                        3,
                        0.65,
                        fall_reason,
                        int(count),
                    )
                elif fire_btn_trap:
                    self._emit_anomaly(
                        ts,
                        "trapped",
                        2,
                        0.55,
                        [
                            "button_unreachable=true",
                            "fall=false",
                            "被困且无法触及紧急按钮（持续 %.1fs，最近距离 %.0fpx）" % (hold_sec, self._button_distance),
                            "button_source=" + (self._button.source if self._button else "none"),
                        ],
                        int(count),
                    )
                elif fire_btn_plain:
                    self._emit_anomaly(
                        ts,
                        "trapped",
                        2,
                        0.50,
                        [
                            "button_unreachable=true",
                            "fall=false",
                            "当前人员够不到紧急按钮（按钮底边高于可达高度，持续 %.1fs）" % hold_sec,
                            "button_source=" + (self._button.source if self._button else "none"),
                        ],
                        int(count),
                    )

                if edge.update(bool(decision.trapped), int(decision.ts)):
                    self._call_emit(decision)
                if decision.trapped and not decision.reason:
                    pass

                now = _now_ms()
                if not decision.trapped and now - last_heartbeat >= _HEARTBEAT_MS:
                    last_heartbeat = now
                    self._call_emit(
                        Decision(
                            ts=now,
                            device_id=self.cfg.device_id,
                            trapped=False,
                            urgency=0,
                            location=self.cfg.location,
                            people_count=int(count),
                            event_type="normal",
                            confidence=0.0,
                            reason=["live_heartbeat"],
                        )
                    )

                self._publish(
                    image,
                    ts,
                    fall_prob=float(fall_prob),
                    alert=bool(
                        decision.trapped
                        or fall_bool
                        or blackout_bool
                        or stuck_bool
                        or hand_stuck_bool
                        or door_forced_bool
                    ),
                )
                if self._prev_ts:
                    inst = 1000.0 / max(1, ts - self._prev_ts)
                    fps = inst if not fps else (0.8 * fps + 0.2 * inst)
                self._prev_ts = ts
                with self._lock:
                    self.status.state = STATE_LIVE
                    self.status.reason = ""
                    self.status.fps_effective = round(fps, 2)
                    self.status.frames_read += 1
                    self.status.frame_seq += 1
                    self.status.last_frame_ts = ts
                    self.status.width = int(width)
                    self.status.height = int(height)
                    self.status.last_gap_ms = int(self._last_gap_ms)
                    self.status.dwell_sec = float(self.cfg.dwell_sec)
                    self.status.person_count = int(count)
                    self.status.fall_prob = float(fall_prob)
                    self.status.fall = bool(fall_bool)
                    self.status.stuck_at_door = bool(stuck_bool)
                    self.status.door_pry = bool(pry_bool)
                    self.status.door_near = bool(door_near_bool)
                    self.status.hand_open = bool(door_action.hand_open)
                    self.status.hand_open_both = bool(door_action.hand_open_both)
                    self.status.door_forced_open = bool(door_forced_bool)
                    self.status.blackout = bool(blackout_bool)
                    self.status.blackout_sec = round(float(blackout_sec), 1)
                    self.status.luma = round(float(luma), 1)
                    self.status.button_box = (
                        self._button.as_public() if self._button is not None else None
                    )
                    self.status.button_conf = (
                        round(float(self._button.confidence), 2) if self._button is not None else 0.0
                    )
                    self.status.button_source = (
                        self._button.source if self._button is not None else "none"
                    )
                    self.status.button_unreachable = bool(button_unreach_bool)
                    self.status.button_fall = bool(button_fall)
                    self.status.door_approach = round(float(door), 3)
                    self.status.door_roi = self._door.source
                    self.status.door_box = self._door.as_public()
                    self.status.door_conf = round(float(self._door.confidence), 2)
                    self.status.dwell_sec_live = round(
                        float(machine.ctx.effective_dwell_ms) / 1000.0, 1
                    )

                delay = interval - (time.monotonic() - loop_start)
                if delay > 0:
                    self._stop_evt.wait(delay)
        finally:
            try:
                cap.release()
            except Exception:  # noqa: BLE001
                pass
            with self._lock:
                if self.status.state != STATE_FAILED:
                    self.status.state = STATE_DISABLED
                    self.status.reason = "stopped"

    def _reconnect(self, cv2: Any, cap: Any) -> Optional[Any]:
        try:
            cap.release()
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            self.status.state = STATE_DROPPED
            self.status.reason = "RT_DROPPED"
        for attempt, delay in enumerate(_RECONNECT_DELAYS[: self.cfg.max_reconnect], start=1):
            with self._lock:
                self.status.state = STATE_RECONNECTING
                self.status.reason = "RT_RECONNECTING"
                self.status.reconnect_count = attempt
                self._last_gap_ms = delay * 1000
            log.info("realtime_reconnect attempt=%d delay=%ds", attempt, delay)
            if self._stop_evt.wait(delay):
                return None
            fresh = self._open(cv2)
            if fresh is not None:
                with self._lock:
                    self.status.state = STATE_LIVE
                    self.status.reason = ""
                return fresh
        self._fail("RT_RECONNECT_EXHAUSTED")
        return None


# ---------------------------------------------------------------- 单例管理

_LOCK = threading.Lock()
_WORKER: Optional[_Worker] = None
_CFG: Optional[RealtimeConfig] = None
_LAST: Optional[Tuple[LiveStatus, bytes, int]] = None


def current_config() -> RealtimeConfig:
    global _CFG
    if _CFG is None:
        _CFG = load_config()
    return _CFG


def enabled() -> bool:
    return current_config().enabled


def start(emit: Callable[[Decision], None]) -> bool:
    """按配置启动采集线程；未开启直连返回 False（`REQ-RT-032`）。"""
    global _WORKER, _CFG
    cfg = load_config()
    _CFG = cfg
    if not cfg.enabled:
        return False
    import cv2  # noqa: F401 - 提前探测，缺失即静默不启动

    with _LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            return True
        _WORKER = _Worker(cfg, emit)
        _WORKER.start()
    log.info("实时通道打开 mode=%s device=%s dwell=%ss", cfg.mode, cfg.device_index, cfg.dwell_sec)
    return True


def stop() -> None:
    global _WORKER, _LAST
    with _LOCK:
        worker, _WORKER = _WORKER, None
    if worker is None:
        return
    worker.request_stop()
    worker.join(timeout=3.0)
    try:
        _LAST = worker.snapshot()
    except Exception:  # noqa: BLE001
        _LAST = None
    log.info("实时通道已关闭")


def reset_state() -> None:
    """测试用：清空单例（不触碰采集线程外的状态）。"""
    global _WORKER, _CFG, _LAST
    stop()
    _CFG = None
    _LAST = None


# ---------------------------------------------------------------- 对外 payload


def _status_snapshot() -> Tuple[LiveStatus, bytes, int]:
    worker = _WORKER
    if worker is not None:
        return worker.snapshot()
    if _LAST is not None:
        status, jpeg, ts = _LAST
        return replace(status), jpeg, ts
    cfg = current_config()
    return LiveStatus(state=STATE_DISABLED, feature_mode=FEATURE_MODE_L0, dwell_sec=cfg.dwell_sec), b"", 0


def live_payload() -> Dict[str, Any]:
    """`GET /api/v1/camera/live` 响应体（键集合稳定，`REQ-RT-012/016`）。"""
    cfg = current_config()
    status, _jpeg, latest_ts = _status_snapshot()
    note = (
        "未启用姿态模型（L0：人数/门区滞留判定，不做动作识别）"
        if status.feature_mode == FEATURE_MODE_L0
        else "已启用姿态模型"
    )
    # 诊断片段（只进 note，不进 Decision.reason）：现场排障时一眼看到倒地/夹门两个线索
    note += (
        " fall=%d fall_prob=%.2f stuck_at_door=%d door_pry=%d door_approach=%.2f door_roi=%s"
        " door_near=%d hand_open=%d hand_open_both=%d door_forced_open=%d"
        " blackout=%d luma=%.0f trap_door=%.2f trap_persons=%d dwell_live=%.1f"
    ) % (
        1 if status.fall else 0,
        float(status.fall_prob),
        1 if status.stuck_at_door else 0,
        1 if status.door_pry else 0,
        float(status.door_approach),
        status.door_roi,
        1 if status.door_near else 0,
        1 if status.hand_open else 0,
        1 if status.hand_open_both else 0,
        1 if status.door_forced_open else 0,
        1 if status.blackout else 0,
        float(status.luma),
        _trap_door_threshold(),
        _trap_min_persons(),
        float(status.dwell_sec_live),
    )
    return {
        "enabled": bool(cfg.enabled),
        "state": status.state,
        "reason": status.reason,
        "feature_mode": status.feature_mode,
        # 关键点来源：L1 姿态档位是实时 YOLO 推理；L0 无姿态 → null。
        "kpts_source": (
            "yolo_live" if status.feature_mode == FEATURE_MODE_L1 else None
        ),
        "source_id": LIVE_SOURCE_ID if cfg.enabled else "",
        "mode": cfg.mode,
        "device_index": int(cfg.device_index),
        "device_id": cfg.device_id,
        "location": cfg.location,
        "dwell_sec": float(cfg.dwell_sec),
        "note": note,
        "watermark": WATERMARK,
        "fps_effective": float(status.fps_effective),
        "frames_read": int(status.frames_read),
        "frames_dropped": int(status.frames_dropped),
        "frame_seq": int(status.frame_seq),
        "last_frame_ts": int(status.last_frame_ts or latest_ts),
        "width": int(status.width),
        "height": int(status.height),
        "reconnect_count": int(status.reconnect_count),
        "last_gap_ms": int(status.last_gap_ms),
        "person_count": int(status.person_count),
        "fall_prob": round(float(status.fall_prob), 2),
        "fall": bool(status.fall),
        "stuck_at_door": bool(status.stuck_at_door),
        "door_pry": bool(status.door_pry),
        "door_near": bool(status.door_near),
        "hand_open": bool(status.hand_open),
        "hand_open_both": bool(status.hand_open_both),
        "door_forced_open": bool(status.door_forced_open),
        "door_approach": round(float(status.door_approach), 2),
        "door_roi": status.door_roi,
        "door_box": status.door_box,
        "door_conf": float(status.door_conf),
        "dwell_live_sec": float(status.dwell_sec_live),
        "blackout": bool(status.blackout),
        "blackout_sec": float(status.blackout_sec),
        "luma": round(float(status.luma), 1),
        "button_box": status.button_box,
        "button_conf": round(float(status.button_conf), 2),
        "button_source": status.button_source,
        "button_unreachable": bool(status.button_unreachable),
        "button_fall": bool(status.button_fall),
        "trap_door": _trap_door_threshold(),
        "trap_persons": _trap_min_persons(),
    }


def source_item() -> Dict[str, Any]:
    """实时源对外 item（字段与 `CameraSource.as_public` 对齐 + 实时扩展位）。"""
    cfg = current_config()
    status, _jpeg, latest_ts = _status_snapshot()
    return {
        "source_id": LIVE_SOURCE_ID,
        "device_id": cfg.device_id,
        "label": "实时画面 · 本机摄像头",
        "event_type": "normal",
        "fps": float(cfg.target_fps),
        "frames": 0,
        "width": int(status.width),
        "height": int(status.height),
        "duration_ms": 0,
        "anchor_ts_ms": int(status.last_frame_ts or latest_ts),
        "video": False,
        "keypoints": False,
        "vision": True,
        "transport": ["stream"],
        "demo": False,
        "watermark": WATERMARK,
        "live": True,
        "rt_state": status.state,
        "feature_mode": status.feature_mode,
    }


def source_items() -> list:
    """当前应合并进 `/camera/sources.items` 的实时源（FAILED/DISABLED 时为空）。"""
    if not enabled():
        return []
    status, _jpeg, _ts = _status_snapshot()
    if status.state in (STATE_DISABLED, STATE_FAILED):
        return []
    return [source_item()]


def frame_payload(source_id: str) -> Tuple[bytes, int, int]:
    """最近一帧 JPEG（`GET /camera/frame?source_id=rt_main`）。"""
    if not is_live_source(source_id):
        raise ValueError("not_live_source")
    _status, jpeg, ts = _status_snapshot()
    if not jpeg:
        raise ValueError("no_frame")
    return jpeg, int(ts), int(ts)


def stream_generator(source_id: str, poll_sec: float = 0.1) -> Iterator[bytes]:
    """MJPEG 生成器：持续输出最近一帧，直到线程停止或换源（`REQ-RT-027`）。"""
    while not is_live_source(source_id):
        return
    last_ts = 0
    idle = 0
    while True:
        worker = _WORKER
        if worker is None:
            return
        status, jpeg, ts = worker.snapshot()
        if status.state in (STATE_DISABLED, STATE_FAILED):
            return
        if jpeg and ts != last_ts:
            last_ts = ts
            idle = 0
            yield mjpeg_chunk(jpeg)
        else:
            idle += 1
            if idle > 300:  # ~30 s 无新帧，主动结束，交给看板重连
                return
            time.sleep(poll_sec)
