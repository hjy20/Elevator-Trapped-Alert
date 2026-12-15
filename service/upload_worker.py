"""用户上传真实视频 · 任务编排与判决上报（C · T-UP-006/007）。

职责：
  1. 单进程队列（并发 1 + 排队 3，总容量 4）与任务状态机；
  2. 600 s 超时、阶段进度、重启恢复；
  3. `probe → extract → judge → report` 四阶段推进；
  4. 仅 `trapped` 上升沿入库，绕过实时 `/edge/report` 的 30 s 去重（D-UP-04）；
  5. 写 `vision.json` / `decisions.json` / `upload.json`，并失效画面源缓存。

依赖由 `start(db, cache)` 注入，不 import `service.main`、不 import `fastapi`。
"""
import dataclasses
import hashlib
import json
import logging
import os
import queue
import shutil
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from model.config import PRESET_DEMO, RuntimeConfig
from model.eval import load_vision_sequence
from model.fuse import FusionRunner

from common.schema import Decision, VisionOut

from . import config
from . import stuck as stuck_svc
from .upload import (
    DECISIONS_NAME,
    SOURCE_NAME,
    VISION_NAME,
    VISION_PART_NAME,
    Accepted,
    UploadError,
    UploadRecord,
    UploadTask,
    UploadTimeout,
    _atomic_write_text,
    accept_body,
    item_payload,
    manifest_payload,
    now_ms,
    parse_task_id,
    public_kpts_source,
    read_manifest,
    record_from_manifest,
    record_from_manifest as _record_from_manifest,
    scan_manifests,
    source_id_of,
    task_id_of,
    ttl_ms,
    upload_dir,
    validate_time_window,
    write_manifest,
)
from .upload_features import (
    FeatureResult,
    PoseUnavailable,
    detect_feature_mode,
    extract_rows,
    load_kpts_sidecar,
    validate_heuristic_vision,
    validate_vision_shape,
    write_vision_json,
)

log = logging.getLogger("elevator.upload.worker")

ACTIVE_LIMIT = 4
# 紧急按钮面板 + "够不到按钮"帧（由特征阶段产出，判决阶段消费）
BUTTON_NAME = "source_button.json"
# 判断某帧是否属于"够不到按钮"时允许的时间容差（采样 5 Hz，一帧约 200 ms）
BUTTON_MATCH_TOLERANCE_MS = 600
# 可以拿「靠近门」当判困硬门槛的门区来源。弱自动识别（auto_weak）只算参考：
# 门区错一次不该把"困人"一起判错。
TRAP_TRUSTED_ROI_SOURCES = ("client", "sidecar", "auto")
_POISON = "__stop__"


def roi_trusted_for_trap(roi_source: Any) -> bool:
    """该门区来源是否可信到可以当「困人」的硬门槛。"""
    return str(roi_source or "") in TRAP_TRUSTED_ROI_SOURCES


def _queue_size() -> int:
    try:
        return max(1, int(getattr(config, "UPLOAD_QUEUE_SIZE", 3)))
    except (TypeError, ValueError):
        return 3


def _timeout_sec() -> float:
    try:
        return max(1.0, float(getattr(config, "UPLOAD_TASK_TIMEOUT_SEC", 600)))
    except (TypeError, ValueError):
        return 600.0


def _report_enabled() -> bool:
    try:
        return int(getattr(config, "UPLOAD_REPORT", 1)) != 0
    except (TypeError, ValueError):
        return True


def build_runtime_config(record: UploadRecord) -> RuntimeConfig:
    """上传件默认 demo 预设（dwell=8 s），设备/楼层从记录注入。"""
    cfg = dataclasses.replace(
        PRESET_DEMO, device_id=record.device_id, location=record.location
    )
    try:
        dwell = float(getattr(config, "UPLOAD_DWELL_SECONDS", 8.0))
        fall_persist = float(getattr(config, "UPLOAD_FALL_PERSIST_SEC", 1.5))
    except (TypeError, ValueError):
        dwell, fall_persist = 8.0, 1.5
    if (
        dwell != cfg.thresholds.dwell_threshold
        or fall_persist != cfg.thresholds.fall_persist_sec
    ):
        cfg = dataclasses.replace(
            cfg,
            thresholds=dataclasses.replace(
                cfg.thresholds,
                dwell_threshold=dwell,
                fall_persist_sec=max(0.0, float(fall_persist)),
            ),
        )
    return cfg


def _demo_truth_sidecars() -> Dict[str, Path]:
    """内置演示片段的 sha256 -> 关键点真值文件。

    只用于**把内置演示素材原样上传**的场景：合成轿厢没有真人，YOLO 检不出人，
    直接判 normal；这里按字节哈希认出「这是自带素材」，自动配上生成时的关键点真值，
    等价于「边缘端自带骨架」，让演示还能跑出真实的困人/倒地结论。
    用户自己的视频哈希匹配不上，永远走 YOLO 实推理。
    """
    global _DEMO_TRUTH_CACHE
    if _DEMO_TRUTH_CACHE is not None:
        return _DEMO_TRUTH_CACHE
    table: Dict[str, Path] = {}
    base = Path(config.BASE_DIR) / "common" / "demo_data"
    if base.is_dir():
        for video in sorted(base.glob("*.mp4")):
            truth = video.with_name(video.stem + "_kpts.jsonl")
            if not truth.is_file():
                continue
            try:
                table[hashlib.sha256(video.read_bytes()).hexdigest()] = truth
            except OSError:
                continue
    _DEMO_TRUTH_CACHE = table
    return table


_DEMO_TRUTH_CACHE: Optional[Dict[str, Path]] = None


def edge_alerts(decisions: List[Decision]) -> List[Tuple[int, Decision]]:
    """取「困人/倒地」的上升沿，以及同一段困人里紧急度的升级沿。

    - 起点：从非活动变成活动（困人、或有人倒地）→ 出告警；
    - 升级：已经困着，但紧急度往上跳（2 级困人 → 3 级倒地晕厥）→ 必须再出一条，
      否则「人一开始被困」报了之后「人后来晕倒」这条最要命的信息会被吞掉；
    - 降级/震荡不重复报（记住本段已经报到几级，只有更高才再出）。
    """
    edges: List[Tuple[int, Decision]] = []
    sequence = 0
    emitted_urgency = -1
    for decision in decisions:
        active = bool(decision.trapped) or str(decision.event_type) == "faint"
        if not active:
            emitted_urgency = -1
            continue
        urgency = int(decision.urgency)
        if urgency > emitted_urgency:
            edges.append((sequence, decision))
            sequence += 1
            emitted_urgency = urgency
    return edges


def decorate_reason(
    decision: Decision, feature_mode: str, roi_source: str, kpts_source: str = ""
) -> Decision:
    """D-UP-03：上传件追加 3 类扩展条目，不回灌 B 的 reason 白名单。"""
    if not decision.trapped and str(decision.event_type) != "faint":
        return decision
    extra = [
        "feature_mode=%s" % str(feature_mode),
        "roi=%s" % str(roi_source),
    ]
    if kpts_source and kpts_source != "sidecar":
        # 让人知道这条告警的骨架是怎么来的：demo_truth=内置演示素材的真值
        extra.append("kpts_source=%s" % str(kpts_source))
    if int(decision.people_count) == 0:
        extra.append("count_low_conf=true")
    return dataclasses.replace(
        decision,
        reason=list(decision.reason) + extra,
    )


def write_button_info(path: Path, result: FeatureResult) -> None:
    """把按钮面板与「够不到按钮」的时间戳落到侧车文件（供判决阶段使用）。"""
    payload = {
        "box": result.button_box,
        "source": str(result.button_source or ""),
        "unreach_ts": [int(v) for v in (result.button_unreach_ts or [])],
        "hand_stuck_ts": [int(v) for v in (result.hand_stuck_ts or [])],
        "door_forced_ts": [int(v) for v in (result.door_forced_ts or [])],
        "door_forced_both_ts": [int(v) for v in (result.door_forced_both_ts or [])],
        "posture_counts": dict(result.posture_counts or {}),
    }
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False))


def read_button_info(path: Path) -> Optional[Dict[str, Any]]:
    """读回按钮侧车；缺失/损坏都当作「没有按钮证据」（不影响判决）。"""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def apply_button_evidence(
    decisions: List[Decision],
    info: Optional[Dict[str, Any]],
    tolerance_ms: int = BUTTON_MATCH_TOLERANCE_MS,
) -> List[Decision]:
    """给「够不到按钮」窗口里的告警追加标注条目（不回灌 B 的 reason 白名单）。

    只在**已经成立的告警**上追加子类标签：一条正常的判决不会因为按钮推断而升级。
    倒地（faint）→ ``倒地 · 够不到按钮``；困人（trapped）→ ``被困且够不到按钮``。
    """
    if not info:
        return decisions
    unreach = sorted(int(v) for v in (info.get("unreach_ts") or []))
    if not unreach:
        return decisions
    box = info.get("box")
    source = str(info.get("source") or "")
    out: List[Decision] = []
    for decision in decisions:
        event = str(decision.event_type)
        if event not in ("faint", "trapped"):
            out.append(decision)
            continue
        ts = int(decision.ts)
        if not any(abs(ts - item) <= tolerance_ms for item in unreach):
            out.append(decision)
            continue
        extra = [
            "button_unreachable=true",
            "fall=true" if event == "faint" else "fall=false",
        ]
        if source:
            extra.append("button_source=%s" % source)
        if isinstance(box, (list, tuple)) and len(box) == 4:
            try:
                extra.append(
                    "button_box=%.3f,%.3f,%.3f,%.3f" % tuple(float(v) for v in box)
                )
            except (TypeError, ValueError):
                pass
        out.append(dataclasses.replace(decision, reason=list(decision.reason) + extra))
    return out


def _stuck_run_seconds(stamps: List[int], ts: int, gap_ms: int = 900) -> float:
    """命中时间戳里与 ``ts`` 同一段（相邻间隔 <= gap_ms）的持续秒数。"""
    ordered = sorted(int(v) for v in stamps)
    if not ordered:
        return 0.0
    runs: List[tuple] = []
    start = previous = ordered[0]
    for value in ordered[1:]:
        if value - previous > gap_ms:
            runs.append((start, previous))
            start = value
        previous = value
    runs.append((start, previous))
    nearest = min(ordered, key=lambda value: abs(value - int(ts)))
    for run_start, run_end in runs:
        if run_start <= nearest <= run_end:
            return (run_end - run_start) / 1000.0
    return 0.0


def apply_hand_stuck_evidence(
    decisions: List[Decision],
    info: Optional[Dict[str, Any]],
    tolerance_ms: int = BUTTON_MATCH_TOLERANCE_MS,
) -> List[Decision]:
    """「手/腕卡在门缝里」单独成一条告警（契约事件类型用 trapped，标签写 reason）。

    手被门夹住是会受伤的紧急情况，即便没有困人/倒地也必须报：
    把窗口内的 `normal` 判决升级成 `urgency=2 / trapped`，reason 里写 ``hand_stuck=true``；
    已经是困人/倒地的判决只追加标签，不改紧急度。
    """
    if not info:
        return decisions
    stamps = sorted(int(v) for v in (info.get("hand_stuck_ts") or []))
    if not stamps:
        return decisions
    out: List[Decision] = []
    for decision in decisions:
        ts = int(decision.ts)
        if not any(abs(ts - item) <= tolerance_ms for item in stamps):
            out.append(decision)
            continue
        hold_sec = _stuck_run_seconds(stamps, ts)
        detail = "手/腕持续卡在门缝 %.1fs" % hold_sec
        if str(decision.event_type) == "normal" and not decision.trapped:
            reason = list(decision.reason) + ["hand_stuck=true", detail]
            out.append(
                dataclasses.replace(
                    decision,
                    trapped=True,
                    urgency=2,
                    event_type="trapped",
                    reason=reason,
                )
            )
        else:
            out.append(
                dataclasses.replace(
                    decision, reason=list(decision.reason) + ["hand_stuck=true", detail]
                )
            )
    return out


def apply_posture_evidence(
    decisions: List[Decision], info: Optional[Dict[str, Any]]
) -> List[Decision]:
    """把整段的姿态结论补进判据（`posture=crouch` = 蹲坐，不是倒地）。

    契约里没有"姿态"字段，所以只在**已成立的告警**的 reason 里写清楚：
    这段片子的人是蹲坐/坐地（`crouch`），而不是躺着 —— 避免看板/复盘时
    把"人蹲在角落"误读成"人倒下了"。
    """
    if not info:
        return decisions
    counts = info.get("posture_counts") or {}
    if not isinstance(counts, dict) or not counts:
        return decisions
    dominant = max(counts.items(), key=lambda item: int(item[1] or 0))[0]
    if dominant not in ("crouch", "lying"):
        return decisions
    out: List[Decision] = []
    for decision in decisions:
        if str(decision.event_type) == "normal":
            out.append(decision)
            continue
        out.append(
            dataclasses.replace(
                decision, reason=list(decision.reason) + ["posture=%s" % dominant]
            )
        )
    return out


def apply_door_forced_evidence(
    decisions: List[Decision],
    info: Optional[Dict[str, Any]],
    tolerance_ms: int = BUTTON_MATCH_TOLERANCE_MS,
) -> List[Decision]:
    """「持续贴门 + 同一人手从门缝向外拉开」单独成一条 U2 扒门告警。

    没有困人/倒地时也会升级 normal：这条规则本身已包含持续贴门与动作两证，
    不需要再满足 8 s 滞留；已有告警只追加判据，不降低紧急度。
    """
    if not info:
        return decisions
    stamps = sorted(int(v) for v in (info.get("door_forced_ts") or []))
    if not stamps:
        return decisions
    out: List[Decision] = []
    for decision in decisions:
        ts = int(decision.ts)
        if not any(abs(ts - item) <= tolerance_ms for item in stamps):
            out.append(decision)
            continue
        hold_sec = _stuck_run_seconds(stamps, ts)
        # 双手扒门（两只手反向撑开）与单手拉动共用时间戳，靠 gesture 区分强度
        both_stamps = [int(v) for v in (info.get("door_forced_both_ts") or [])]
        is_both = any(abs(ts - item) <= tolerance_ms for item in both_stamps)
        gesture_text = "双手向左右两侧撑开" if is_both else "单手从门缝向外拉开"
        extra = [
            "door_forced_open=true",
            "hand_open_gesture=both" if is_both else "hand_open_gesture=single",
            "hand_open_motion=true",
            "door_approach>=0.80",
            "持续贴门 + %s（%.1fs）" % (gesture_text, hold_sec),
        ]
        if str(decision.event_type) == "normal" and not decision.trapped:
            out.append(
                dataclasses.replace(
                    decision,
                    trapped=True,
                    urgency=2,
                    event_type="pry",
                    reason=list(decision.reason) + extra,
                )
            )
        else:
            out.append(
                dataclasses.replace(
                    decision, reason=list(decision.reason) + extra
                )
            )
    return out


def write_decisions(path: Path, decisions: List[Decision]) -> None:
    _atomic_write_text(
        path, json.dumps([asdict(item) for item in decisions], ensure_ascii=False)
    )


def read_decisions(path: Path) -> List[Decision]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise UploadError(500, "UP_INTERNAL", "判决产物格式异常")
    out: List[Decision] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            out.append(
                Decision(
                    ts=int(row["ts"]),
                    device_id=str(row["device_id"]),
                    trapped=bool(row["trapped"]),
                    urgency=int(row["urgency"]),
                    location=str(row.get("location") or "?"),
                    people_count=int(row.get("people_count") or 0),
                    event_type=str(row.get("event_type") or "normal"),
                    confidence=float(row.get("confidence") or 0.0),
                    reason=[str(item) for item in (row.get("reason") or [])],
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _task_state_for(state: str) -> str:
    return {
        "received": "queued",
        "extracted": "running",
        "judged": "running",
        "reported": "done",
        "failed": "failed",
    }.get(str(state), "queued")


class UploadTaskManager:
    """单 worker 线程 + 内存任务表；状态更新用 `dataclasses.replace`（frozen）。"""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else None
        self._queue: "queue.Queue[str]" = queue.Queue(maxsize=max(1, _queue_size()) + 1)
        self._tasks: Dict[str, UploadTask] = {}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._active = 0
        self.db: Any = None
        self.cache: Any = None
        # 本任务的骨架来源：upload(客户端补传) / sidecar(侧车文件) / demo_truth(内置演示真值)
        self.kpts_source = "upload"

    # -- 生命周期 -----------------------------------------------------

    def start(self, db: Any, cache: Any) -> None:
        self.db = db
        self.cache = cache
        self.recover_on_startup()
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="upload-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(_POISON)
        except queue.Full:
            pass
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                task_id = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if task_id == _POISON:
                break
            try:
                self._run_task(task_id)
            except Exception as exc:  # noqa: BLE001 - 单任务异常不得杀线程
                log.error("upload_task_crashed task=%s err=%s", task_id, type(exc).__name__)
            finally:
                with self._lock:
                    self._active = max(0, self._active - 1)

    # -- 入队与查询 ---------------------------------------------------

    def enqueue(self, record: UploadRecord, created: bool = True) -> Accepted:
        task_id = task_id_of(record)
        with self._lock:
            existing = self._tasks.get(task_id)
            if not created or (existing is not None and existing.state in ("queued", "running", "done")):
                state = existing.state if existing is not None else _task_state_for(record.state)
                return Accepted(200, accept_body(record, state))
            if self._active >= ACTIVE_LIMIT:
                rollback = upload_dir(record.upload_id, self.base_dir)
                import shutil

                shutil.rmtree(str(rollback), ignore_errors=True)
                raise UploadError(503, "UP_BUSY", "当前有视频在处理，请稍后再传")
            task = UploadTask(
                task_id=task_id,
                upload_id=record.upload_id,
                device_id=record.device_id,
                state="queued",
                stage="received",
                progress=0,
                frames_total=int(record.frames),
                frames_done=0,
                feature_mode=record.feature_mode,
                error=None,
                updated_ms=now_ms(),
                started_ms=now_ms(),
                reported_alert_ts=[],
            )
            self._tasks[task_id] = task
            self._active += 1
            try:
                self._queue.put_nowait(task_id)
            except queue.Full:
                self._tasks.pop(task_id, None)
                self._active = max(0, self._active - 1)
                raise UploadError(503, "UP_BUSY", "当前有视频在处理，请稍后再传")
        return Accepted(202, accept_body(record, "queued"))

    def task_payload(self, task_id: str) -> Dict[str, Any]:
        with self._lock:
            task = self._tasks.get(str(task_id))
            if task is None:
                task = self._rebuild_task(str(task_id))
            if task is None:
                raise UploadError(404, "UP_TASK_NOT_FOUND", "处理任务不存在", task_id=str(task_id))
            return self._task_public(task)

    def _rebuild_task(self, task_id: str) -> Optional[UploadTask]:
        try:
            upload_id, received = parse_task_id(task_id)
            manifest_path = upload_dir(upload_id, self.base_dir) / "upload.json"
        except UploadError:
            return None
        data = read_manifest(manifest_path)
        if data is None:
            return None
        current = now_ms()
        if int(data.get("expire_ms") or 0) < current:
            return None
        record = record_from_manifest(data)
        if record is None:
            return None
        reported = [int(value) for value in (data.get("reported_alert_ids") or [])]
        return UploadTask(
            task_id=str(task_id),
            upload_id=upload_id,
            device_id=record.device_id,
            state=_task_state_for(record.state),
            stage="done" if record.state == "reported" else record.state,
            progress=100 if record.state == "reported" else 0,
            frames_total=int(record.frames),
            frames_done=0,
            feature_mode=record.feature_mode,
            error=({"code": "UP_INTERNAL", "message": "上次处理被中断，请重新上传"} if record.state == "failed" else None),
            updated_ms=int(record.received_ms),
            started_ms=int(received),
            reported_alert_ts=reported,
        )

    def _task_public(self, task: UploadTask) -> Dict[str, Any]:
        return {
            "task_id": task.task_id,
            "upload_id": task.upload_id,
            "source_id": source_id_of(task.upload_id),
            "device_id": task.device_id,
            "state": task.state,
            "stage": task.stage,
            "progress": int(task.progress),
            "frames_total": int(task.frames_total),
            "frames_done": int(task.frames_done),
            "feature_mode": task.feature_mode,
            "eta_sec": 0 if task.state in ("done", "failed") else 0,
            "started_ms": int(task.started_ms),
            "updated_ms": int(task.updated_ms),
            "alerts": {
                "produced": len(task.reported_alert_ts),
                "first_alert_ts": task.reported_alert_ts[0] if task.reported_alert_ts else None,
            },
            "error": task.error,
        }

    # -- 恢复 ---------------------------------------------------------

    def recover_on_startup(self) -> None:
        """把中断任务置 failed / 已完成任务重建为 done；查询无副作用。"""
        current = now_ms()
        for manifest_path, data in scan_manifests(self.base_dir, current, include_expired=True):
            record = record_from_manifest(data)
            if record is None:
                continue
            state = str(data.get("state") or "")
            if state in ("received", "extracted", "judged"):
                failed = dataclasses.replace(record, state="failed")
                try:
                    write_manifest(
                        manifest_path,
                        failed,
                        reported_alert_ids=data.get("reported_alert_ids") or [],
                        reported_alert_ts=data.get("reported_alert_ts") or [],
                        final_event_type=data.get("final_event_type") or "normal",
                        roi_source=data.get("roi_source") or record.roi_source,
                    )
                except OSError:
                    continue
                log.info("upload_recovered upload=%s state=failed", record.upload_id)
                record = failed
            reported = [int(value) for value in (data.get("reported_alert_ids") or [])]
            task = UploadTask(
                task_id=task_id_of(record),
                upload_id=record.upload_id,
                device_id=record.device_id,
                state=_task_state_for(record.state),
                stage="done" if record.state == "reported" else record.state,
                progress=100 if record.state == "reported" else 0,
                frames_total=int(record.frames),
                frames_done=0,
                feature_mode=record.feature_mode,
                error=(
                    {"code": "UP_INTERNAL", "message": "上次处理被中断，请重新上传"}
                    if record.state == "failed"
                    else None
                ),
                updated_ms=int(record.received_ms),
                started_ms=int(record.received_ms),
                reported_alert_ts=reported,
            )
            with self._lock:
                self._tasks.setdefault(task.task_id, task)

    # -- 任务执行 -----------------------------------------------------

    def _run_task(self, task_id: str) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return
        started = now_ms()
        task = dataclasses.replace(
            task, state="running", stage="probe", progress=5, started_ms=started, updated_ms=now_ms()
        )
        self._store(task)
        deadline = time.monotonic() + _timeout_sec()
        try:
            record = self._load_record(task.upload_id)
            record = self.run_extract(record, task_id, deadline)
            record, decisions = self.run_judge(record, task_id, deadline)
            self.run_report(record, decisions, task_id)
            with self._lock:
                task = self._tasks.get(task_id)
                if task is not None:
                    self._tasks[task_id] = dataclasses.replace(
                        task,
                        state="done",
                        stage="done",
                        progress=100,
                        frames_done=int(task.frames_total),
                        updated_ms=now_ms(),
                    )
        except UploadTimeout as exc:
            self._fail(task_id, "UP_TIMEOUT", "视频处理超时", stage="extract", rows=exc.rows)
        except UploadError as exc:
            self._fail(task_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            log.error("upload_task_failed task=%s err=%s", task_id, type(exc).__name__)
            self._fail(task_id, "UP_INTERNAL", "处理异常，已保留现场")

    def _store(self, task: UploadTask) -> None:
        with self._lock:
            self._tasks[task.task_id] = task

    def _update_task(self, task_id: str, **changes: Any) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            changes.setdefault("updated_ms", now_ms())
            self._tasks[task_id] = dataclasses.replace(task, **changes)

    def _fail(
        self,
        task_id: str,
        code: str,
        message: str,
        stage: Optional[str] = None,
        rows: Optional[List[VisionOut]] = None,
    ) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return
        self._update_task(
            task_id,
            state="failed",
            stage=stage or task.stage,
            error={"code": str(code), "message": str(message)},
        )
        if rows:
            try:
                record = self._load_record(task.upload_id)
                write_vision_json(self._dir(record) / VISION_NAME, rows)
            except Exception:  # noqa: BLE001
                pass
        try:
            record = self._load_record(task.upload_id)
            self._write_state(record, "failed", task_id=task_id)
        except Exception:  # noqa: BLE001
            pass
        log.warning("upload_task_failed upload=%s code=%s", task.upload_id, code)

    def _dir(self, record: UploadRecord) -> Path:
        return upload_dir(record.upload_id, self.base_dir)

    def _load_record(self, upload_id: str) -> UploadRecord:
        manifest_path = upload_dir(upload_id, self.base_dir) / "upload.json"
        data = read_manifest(manifest_path)
        if data is None:
            raise UploadError(500, "UP_INTERNAL", "上传记录丢失")
        record = _record_from_manifest(data)
        if record is None:
            raise UploadError(500, "UP_INTERNAL", "上传记录损坏")
        return record

    def _write_state(
        self,
        record: UploadRecord,
        state: str,
        decisions: Optional[List[Decision]] = None,
        task_id: Optional[str] = None,
    ) -> UploadRecord:
        manifest_path = self._dir(record) / "upload.json"
        existing = read_manifest(manifest_path) or {}
        ids = [int(value) for value in (existing.get("reported_alert_ids") or [])]
        ts_list = [int(value) for value in (existing.get("reported_alert_ts") or [])]
        final = str(existing.get("final_event_type") or "normal")
        if decisions:
            final = str(decisions[-1].event_type) if decisions else "normal"
        updated = dataclasses.replace(record, state=state)
        write_manifest(
            manifest_path,
            updated,
            reported_alert_ids=ids,
            reported_alert_ts=ts_list,
            final_event_type=final,
            roi_source=updated.roi_source,
        )
        return updated

    # -- 阶段 1：特征提取 ---------------------------------------------

    def run_extract(self, record: UploadRecord, task_id: str, deadline: float) -> UploadRecord:
        self._update_task(task_id, stage="extract", progress=10)
        directory = self._dir(record)
        source = directory / SOURCE_NAME
        if not source.is_file():
            raise UploadError(500, "UP_INTERNAL", "源视频缺失")

        mode = record.feature_mode
        kpts_sidecar = directory / "source_kpts.jsonl"
        self.kpts_source = "upload"
        if not kpts_sidecar.is_file():
            # 内置演示片原样上传时，自动配齐它的关键点真值（见 _demo_truth_sidecars 说明）
            truth = _demo_truth_sidecars().get(str(getattr(record, "sha256", "") or ""))
            if truth is not None:
                try:
                    shutil.copyfile(str(truth), str(kpts_sidecar))
                    self.kpts_source = "demo_truth"
                    log.info(
                        "upload_demo_truth upload=%s case=%s", record.upload_id, truth.stem
                    )
                except OSError:
                    pass
        if kpts_sidecar.is_file():
            try:
                load_kpts_sidecar(kpts_sidecar, record.frames)
                mode = "pose"
                if self.kpts_source != "demo_truth":
                    self.kpts_source = "sidecar"
            except (ValueError, PoseUnavailable) as exc:
                raise UploadError(
                    422, "UP_NOT_DECODABLE", "关键点侧车不合法", reason=type(exc).__name__
                )

        vision_path = directory / VISION_NAME
        part_path = directory / VISION_PART_NAME
        for leftover in (vision_path, part_path):
            if leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass

        def progress(done: int, total: int) -> None:
            ratio = 10 + int(80.0 * float(done) / float(max(1, total)))
            self._update_task(
                task_id,
                frames_done=int(done),
                progress=max(10, min(90, ratio)),
            )

        try:
            result = extract_rows(
                mode=mode,
                video_path=source,
                start_ts_ms=record.start_ts_ms,
                door_roi=record.door_roi,
                fps=record.fps,
                frames_total=record.frames,
                deadline=deadline,
                progress=progress,
                part_path=part_path,
            )
        except UploadTimeout:
            raise
        except PoseUnavailable:
            result = extract_rows(
                mode="heuristic",
                video_path=source,
                start_ts_ms=record.start_ts_ms,
                door_roi=record.door_roi,
                fps=record.fps,
                frames_total=record.frames,
                deadline=deadline,
                progress=progress,
                part_path=part_path,
            )
        except UploadError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise UploadError(
                422, "UP_NOT_DECODABLE", "视频无法解码，请换 MP4(H.264)", reason=type(exc).__name__
            )

        rows = result.rows
        write_vision_json(vision_path, rows)
        # 逐帧人体关键点（回放显示"每个人在哪"）；侧车输入保留原文件，不覆盖
        kpts_path = directory / "source_kpts.jsonl"
        try:
            if result.kpts_rows:
                tmp_kpts = directory / "source_kpts.jsonl.part"
                with open(str(tmp_kpts), "w", encoding="utf-8") as handle:
                    for row in result.kpts_rows:
                        handle.write(json.dumps(row, ensure_ascii=False))
                        handle.write("\n")
                os.replace(str(tmp_kpts), str(kpts_path))
            elif not kpts_sidecar.is_file() and kpts_path.exists():
                kpts_path.unlink()
        except OSError as exc:  # noqa: BLE001 - 关键点写失败不影响判决
            log.warning("upload_kpts_write_failed upload=%s err=%s", record.upload_id, type(exc).__name__)
        # 按钮面板 + 「够不到按钮」时间戳：判决阶段据此给告警追加子类标签
        button_path = directory / BUTTON_NAME
        try:
            if (
                result.button_box
                or result.button_unreach_ts
                or result.hand_stuck_ts
                or result.door_forced_ts
            ):
                write_button_info(button_path, result)
                log.info(
                    "upload_button upload=%s box=%s unreach=%d hand_stuck=%d door_forced=%d",
                    record.upload_id,
                    result.button_box,
                    len(result.button_unreach_ts or []),
                    len(result.hand_stuck_ts or []),
                    len(result.door_forced_ts or []),
                )
            elif button_path.exists():
                button_path.unlink()
        except OSError as exc:  # noqa: BLE001 - 按钮证据写失败不影响判决
            log.warning(
                "upload_button_write_failed upload=%s err=%s",
                record.upload_id,
                type(exc).__name__,
            )
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        updated = dataclasses.replace(
            record,
            feature_mode=str(result.mode),
            keypoints_ok=(result.mode == "pose"),
            roi_source=str(result.roi_source),
            # 关键点来源随处理结果落盘：有骨架文件才标；upload/sidecar/demo_truth
            # 统一归一到对外值域（upload_cache/sidecar/sidecar）。
            kpts_source=public_kpts_source(self.kpts_source) if kpts_path.is_file() else "",
        )
        updated = self._write_state(updated, "extracted")
        self._update_task(task_id, progress=90, frames_done=len(rows), updated_ms=now_ms())
        return updated

    # -- 阶段 2：判决 -------------------------------------------------

    def run_judge(
        self, record: UploadRecord, task_id: str, deadline: float
    ) -> Tuple[UploadRecord, List[Decision]]:
        self._update_task(task_id, stage="judge", progress=92)
        directory = self._dir(record)
        vision_path = directory / VISION_NAME
        try:
            rows = load_vision_sequence(vision_path)
            validate_vision_shape(rows, record.frames, record.start_ts_ms)
            if record.feature_mode == "heuristic":
                validate_heuristic_vision(rows)
        except Exception as exc:  # noqa: BLE001
            raise UploadError(500, "UP_INTERNAL", "视觉产物校验失败", reason=type(exc).__name__)

        cfg = build_runtime_config(record)
        # 「困人」阈值：门区识别成功（client/sidecar/auto）才要求「靠近门 ≥ 阈值」；
        # 未识别时退回旧规则（人数 + 停留），避免因为没门区而永远不判困人。
        identified = roi_trusted_for_trap(record.roi_source)
        try:
            door_threshold = float(getattr(config, "UPLOAD_TRAP_DOOR", 0.60)) if identified else None
            min_persons = int(getattr(config, "UPLOAD_TRAP_PERSONS", 1))
        except (TypeError, ValueError):
            door_threshold, min_persons = (0.60 if identified else None), 1
        # 离线视频（无 IMU）用姿态证据判 U3：仅本路径放开，实时链路仍封顶 U2
        decisions = FusionRunner(
            cfg,
            allow_vision_faint=True,
            door_trap_threshold=door_threshold,
            min_persons=min_persons,
        ).run(rows, [])
        if not decisions:
            raise UploadError(500, "UP_INTERNAL", "判决未产出")
        validate_time_window(decisions, record.start_ts_ms, record.duration_ms)
        decisions = [
            decorate_reason(
                item, record.feature_mode, record.roi_source, self.kpts_source
            )
            for item in decisions
        ]
        # 门口重复动作（卡住）：与看板「卡住」标签同源，同样按困人上报
        try:
            stuck_flags = stuck_svc.detect_stuck_file(directory / "source_kpts.jsonl")
            if stuck_flags and any(stuck_flags):
                decisions = stuck_svc.mark_stuck(decisions, stuck_flags)
                log.info(
                    "upload_stuck upload=%s stuck_frames=%d",
                    record.upload_id,
                    sum(1 for flag in stuck_flags if flag),
                )
        except Exception:  # noqa: BLE001
            log.warning(
                "upload_stuck_detect_failed upload=%s", record.upload_id, exc_info=True
            )
        # 紧急按钮：把「够不到按钮」窗口标注到已成立的告警上
        try:
            button_info = read_button_info(directory / BUTTON_NAME)
            if button_info is not None:
                decisions = apply_button_evidence(decisions, button_info)
                # 手卡门：窗口内没有其他告警时单独成一条（手被门夹住是会受伤的紧急情况）
                decisions = apply_hand_stuck_evidence(decisions, button_info)
                # 贴门 + 扒门动作：两证同时成立才升级为扒门告警
                decisions = apply_door_forced_evidence(decisions, button_info)
                # 姿态结论：蹲坐 / 倒地 写进判据，避免"蹲在角落"被读成"倒下"
                decisions = apply_posture_evidence(decisions, button_info)
        except Exception:  # noqa: BLE001
            log.warning(
                "upload_button_apply_failed upload=%s", record.upload_id, exc_info=True
            )
        write_decisions(directory / DECISIONS_NAME, decisions)
        updated = self._write_state(record, "judged", decisions=decisions)
        return updated, decisions

    # -- 阶段 3：边沿上报 ---------------------------------------------

    def run_report(
        self, record: UploadRecord, decisions: List[Decision], task_id: str
    ) -> UploadRecord:
        self._update_task(task_id, stage="report", progress=97)
        directory = self._dir(record)
        manifest_path = directory / "upload.json"
        existing = read_manifest(manifest_path) or {}
        ids = [int(value) for value in (existing.get("reported_alert_ids") or [])]
        ts_list = [int(value) for value in (existing.get("reported_alert_ts") or [])]
        edges = edge_alerts(decisions)

        if _report_enabled() and self.db is not None and self.cache is not None:
            for sequence, decision in edges:
                if sequence < len(ids):
                    continue
                # 幂等键带 task_id：同一个任务重试不会重复插；强制重跑是新任务，
                # 不会被上一次的键挡住（否则重跑永远「0 条告警」）。
                key = "upload:%s:%s:%d" % (record.upload_id, task_id, sequence)
                if not self.cache.setnx(key, max(60, ttl_ms() // 1000)):
                    continue
                payload = asdict(decision)
                alert_id = int(self.db.insert_alert(payload))
                ids.append(alert_id)
                ts_list.append(int(decision.ts))
                self.db.upsert_device(record.device_id, int(record.received_ms))
                try:
                    self.cache.set_state(
                        record.device_id, payload, getattr(config, "STATE_TTL_SEC", 60)
                    )
                except Exception:  # noqa: BLE001
                    pass
                log.info(
                    "upload_alert upload=%s alert=%s urgency=%s event=%s",
                    record.upload_id,
                    alert_id,
                    decision.urgency,
                    decision.event_type,
                )

        # 摘要取「最后一条已上报事件」：片尾已恢复时最后一帧是 normal，
        # 但本片确实报过困人/倒地，清单不能写成 normal（会与告警数自相矛盾）。
        if edges:
            final_event = str(edges[-1][1].event_type)
        else:
            final_event = str(decisions[-1].event_type) if decisions else "normal"
        updated = dataclasses.replace(record, state="reported")
        write_manifest(
            manifest_path,
            updated,
            reported_alert_ids=ids,
            reported_alert_ts=ts_list,
            final_event_type=final_event,
            roi_source=updated.roi_source,
        )
        # 不论有没有告警都要失效画面源缓存：正常乘梯的视频同样要能立刻在看板上看到，
        # 否则"这次上传处理完了"这件事只有重启服务才可见（D-UP 缓存是懒加载的）。
        try:
            from . import camera as camera_svc

            camera_svc.invalidate_sources()
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None:
                self._tasks[task_id] = dataclasses.replace(
                    task,
                    reported_alert_ts=ts_list,
                    frames_total=int(task.frames_total),
                    updated_ms=now_ms(),
                )
        return updated


# ---------------------------------------------------------------- 进程级入口


_MANAGER: Optional[UploadTaskManager] = None
_MANAGER_LOCK = threading.Lock()


def start(db: Any, cache: Any, base_dir: Optional[Path] = None) -> UploadTaskManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            _MANAGER = UploadTaskManager(base_dir)
        _MANAGER.start(db, cache)
        return _MANAGER


def stop() -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        manager = _MANAGER
        _MANAGER = None
    if manager is not None:
        manager.stop()


def manager() -> UploadTaskManager:
    if _MANAGER is None:
        raise UploadError(503, "UP_BUSY", "上传服务尚未就绪")
    return _MANAGER


def enqueue(record: UploadRecord, created: bool = True) -> Accepted:
    return manager().enqueue(record, created=created)


def task_payload(task_id: str) -> Dict[str, Any]:
    return manager().task_payload(task_id)


def reset_state() -> None:
    """test-only：停 worker 并清空全局实例。"""
    stop()
