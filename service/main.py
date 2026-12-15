"""
电梯困人主动预警 · 服务端（C 负责）

启动：python -m service.main      → http://127.0.0.1:18080/docs
双模式：
  DB_MODE=rds|sqlite      云端用 rds，本地/断网用 sqlite（连不上 RDS 自动降级）
  CACHE_MODE=redis|memory 云端用 redis，本地/断网用 memory（连不上 Redis 自动降级）

接口（契约 §7.2）：
  GET  /api/v1/health
  POST /api/v1/edge/report
  GET  /api/v1/alerts?status=active
  POST /api/v1/alerts/{id}/ack
  DELETE /api/v1/alerts?status=all      # 一键删除告警（看板使用）
看板辅助接口：
  GET  /api/v1/stats
  GET  /api/v1/devices
"""
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi import Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from typing import Optional

from . import config
from .db_local import now_ms
from .models import AlertIdsIn, DecisionIn
from . import camera as camera_svc
from . import upload as upload_svc
from . import upload_worker as upload_worker_svc
from . import realtime as realtime_svc
from starlette.concurrency import run_in_threadpool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("elevator")

# 运行时状态（避免在函数里用 global 满天飞）
STATE: Dict[str, Any] = {
    "db": None,
    "cache": None,
    "db_mode": "none",
    "cache_mode": "none",
    "db_error": "",
    "cache_error": "",
}


def _load_db() -> None:
    """优先 RDS，失败自动降级 SQLite —— 云端断库也能继续演示。"""
    if config.DB_MODE == "rds":
        try:
            from . import db_rds as mod

            mod.init_db()
            STATE.update(db=mod, db_mode="rds", db_error="")
            log.info("数据层：华为云 RDS (MySQL) 已连接")
            return
        except Exception as exc:  # noqa: BLE001 连接/建表任何异常都降级
            STATE["db_error"] = f"{type(exc).__name__}: {exc}"
            log.warning("RDS 连接失败，自动降级到 SQLite：%s", STATE["db_error"])
    from . import db_local as mod

    mod.init_db()
    STATE.update(db=mod, db_mode="sqlite")
    log.info("数据层：SQLite（本地兜底）%s", config.DB_SQLITE_PATH.name)


def _load_cache() -> None:
    if config.CACHE_MODE == "redis":
        try:
            from . import cache_redis as mod

            mod.init()
            STATE.update(cache=mod, cache_mode="redis", cache_error="")
            log.info("缓存层：华为云 Redis 已连接")
            return
        except Exception as exc:  # noqa: BLE001
            STATE["cache_error"] = f"{type(exc).__name__}: {exc}"
            log.warning("Redis 连接失败，自动降级到内存：%s", STATE["cache_error"])
    from . import cache_memory as mod

    mod.init()
    STATE.update(cache=mod, cache_mode="memory")
    log.info("缓存层：内存（本地兜底）")


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("启动中… DB_MODE=%s CACHE_MODE=%s", config.DB_MODE, config.CACHE_MODE)
    _load_db()
    _load_cache()
    camera_svc.bootstrap()  # 画面源预载（幂等，每次启动只记一次「画面源载入」）
    upload_worker_svc.start(STATE["db"], STATE["cache"])  # 上传任务队列（含重启恢复）
    if realtime_svc.enabled():
        realtime_svc.start(_emit_realtime)  # 实时摄像头采集（默认关闭，需 REALTIME_ENABLE=1）
    log.info("就绪：http://127.0.0.1:%s/docs", config.PORT)
    yield
    realtime_svc.stop()  # 停止实时采集线程（daemon 兜底）
    upload_worker_svc.stop()  # 停止上传 worker（daemon 兜底）
    log.info("已停止")


app = FastAPI(
    title="电梯困人主动预警 · 服务端",
    description="采集「是否有人被困」的可解释告警：楼层 / 人数 / 紧急度 / 判定理由",
    version="1.0.0",
    lifespan=lifespan,
)


def _db():
    if STATE["db"] is None:
        raise HTTPException(status_code=503, detail="数据层未就绪")
    return STATE["db"]


def _cache():
    if STATE["cache"] is None:
        raise HTTPException(status_code=503, detail="缓存层未就绪")
    return STATE["cache"]


# ---------------------------------------------------------------- 接口


@app.get("/api/v1/health", summary="健康检查")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "time": now_ms(),
        "db_mode": STATE["db_mode"],
        "cache_mode": STATE["cache_mode"],
        "degraded": bool(STATE["db_error"] or STATE["cache_error"]),
    }


def _anomaly_subtype(reason) -> str:
    """从 reason 里识别黑屏/卡门/扒门/够不到按钮等细分类型，用于去重与前端标签。"""
    text = " ".join(str(item) for item in (reason or []))
    if "button_unreachable=true" in text:
        return "button_unreachable_fall" if "fall=true" in text else "button_unreachable"
    if "blackout=true" in text:
        return "blackout"
    if "door_stuck=true" in text:
        return "door_stuck"
    if "door_pry=true" in text:
        return "door_pry"
    return ""


@app.post("/api/v1/edge/report", summary="接收边缘端 Decision 上报")
def report(d: DecisionIn) -> Dict[str, Any]:
    db, cache = _db(), _cache()
    payload = d.model_dump()
    ts = payload["ts"] or now_ms()
    payload["ts"] = ts
    subtype = _anomaly_subtype(payload.get("reason"))

    # 心跳与最新状态：无论是否告警都要更新
    db.upsert_device(payload["device_id"], ts)
    cache.set_state(payload["device_id"], payload, config.STATE_TTL_SEC)

    # urgency=0 且未困人 → 只刷新心跳，不产生告警记录（看板保持干净）
    if payload["urgency"] == 0 and not payload["trapped"]:
        return {"ok": True, "alert": False, "dedup": False, "id": None}

    # 去重：同设备同紧急度 30s 内只留一条；黑屏/卡门/扒门按子类型单独计时，
    # 否则同一台电梯的困人告警会把黑屏告警一起挡掉。
    dedup_key = f"alert:{payload['device_id']}:{payload['urgency']}"
    if subtype:
        dedup_key += ":" + subtype
    is_first = cache.setnx(dedup_key, config.DEDUP_WINDOW_SEC)
    if not is_first:
        log.info(
            "去重丢弃 device=%s urgency=%s subtype=%s",
            payload["device_id"],
            payload["urgency"],
            subtype or "-",
        )
        return {"ok": True, "alert": True, "dedup": True, "id": None}

    # 同一事件仍有「活动告警」：不重复入库。
    # 30s 窗口只挡抖动；这里挡的是「人一直被困、告警没人处置」的整段时间——
    # 状态机逐帧输出、门区/人数在阈值附近来回，都不该把同一件事写成十几条。
    # 黑屏/卡门/扒门是独立事件，不能被同设备的困人活动告警挡住。
    if not subtype and db.has_active_alert(
        payload["device_id"],
        payload["event_type"],
        payload["urgency"],
        payload["location"],
    ):
        log.info(
            "同一事件活动告警已存在，跳过重复 device=%s event=%s urgency=%s",
            payload["device_id"],
            payload["event_type"],
            payload["urgency"],
        )
        return {"ok": True, "alert": True, "dedup": True, "id": None}

    alert_id = db.insert_alert(payload)
    log.info(
        "入库 #%s device=%s urgency=%s location=%s people=%s event=%s subtype=%s",
        alert_id,
        payload["device_id"],
        payload["urgency"],
        payload["location"],
        payload["people_count"],
        payload["event_type"],
        subtype or "-",
    )
    return {"ok": True, "alert": True, "dedup": False, "id": alert_id}


def _emit_realtime(decision) -> None:
    """实时采集线程 → 复用既有上报逻辑（边沿告警 + 心跳），失败只告警不拖垮采集。"""
    try:
        report(
            DecisionIn(
                ts=int(decision.ts),
                device_id=decision.device_id,
                trapped=bool(decision.trapped),
                urgency=int(decision.urgency),
                location=decision.location,
                people_count=int(decision.people_count),
                event_type=decision.event_type,
                confidence=float(decision.confidence),
                reason=list(decision.reason),
            )
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("realtime_report_failed err=%s", type(exc).__name__)


@app.get("/api/v1/alerts", summary="查询告警列表")
def alerts(
    status: str = Query("active", description="active | acked | all"),
    limit: int = Query(100, ge=1, le=500),
) -> Dict[str, Any]:
    return {"items": _db().list_alerts(status, limit)}


@app.post("/api/v1/alerts/{alert_id}/ack", summary="确认处置")
def ack(alert_id: int) -> Dict[str, Any]:
    if not _db().ack_alert(alert_id):
        raise HTTPException(status_code=404, detail=f"告警 {alert_id} 不存在或已处置")
    log.info("已确认处置 #%s", alert_id)
    return {"ok": True, "id": alert_id}


@app.delete("/api/v1/alerts/{alert_id}", summary="删除单条告警记录")
def delete_alert(alert_id: int) -> Dict[str, Any]:
    """删除单条记录；不存在时幂等返回 deleted=0。"""
    deleted = _db().delete_alert(alert_id)
    log.info("删除告警 #%s deleted=%s", alert_id, deleted)
    return {"ok": True, "id": alert_id, "deleted": deleted}


@app.post("/api/v1/alerts/bulk-delete", summary="批量删除勾选的告警")
def bulk_delete_alerts(payload: AlertIdsIn) -> Dict[str, Any]:
    """按 id 列表批量删除；空列表幂等返回 deleted=0。"""
    ids = sorted({int(item) for item in payload.ids})
    if not ids:
        return {"ok": True, "deleted": 0, "ids": []}
    if len(ids) > 500:
        raise HTTPException(status_code=400, detail="单次最多删除 500 条告警")
    deleted = _db().delete_alerts_by_ids(ids)
    log.info("批量删除告警 ids=%s deleted=%s", len(ids), deleted)
    return {"ok": True, "deleted": deleted, "ids": ids}


@app.delete("/api/v1/alerts", summary="一键删除告警（默认含已处置）")
def delete_alerts(status: str = Query("all", description="all | active | acked")) -> Dict[str, Any]:
    """看板「一键删除」：默认清空全部告警（活动 + 已处置），也可只删某一状态。

    幂等：没有可删的告警时返回 deleted=0，不报错。
    """
    if status not in ("all", "active", "acked"):
        raise HTTPException(status_code=400, detail="status 仅支持 all | active | acked")
    deleted = _db().delete_alerts(status)
    log.info("一键删除告警 status=%s 共 %s 条", status, deleted)
    return {"ok": True, "deleted": deleted, "status": status}


def _live_device_items() -> list:
    """只把「真正有实时摄像头且在 LIVE」的设备算作接入设备。

    没有实时画面（未启用 / 打开中 / 重连中 / 失败）的设备不展示，
    避免设备页出现“正在连接”和一堆离线空设备。
    """
    try:
        live = realtime_svc.live_payload()
    except Exception:  # noqa: BLE001 - 摄像头未配置时不拖垮设备页
        return []
    if not live.get("enabled") or live.get("state") != "LIVE":
        return []
    device_id = str(live.get("device_id") or "").strip()
    if not device_id:
        return []
    alert_count = 0
    try:
        for item in _db().list_devices():
            if str(item.get("device_id") or "") == device_id:
                alert_count = int(item.get("alert_count") or 0)
                break
    except Exception:  # noqa: BLE001
        pass
    return [
        {
            "device_id": device_id,
            "online": True,
            "last_seen": int(live.get("last_frame_ts") or 0),
            "model_version": str(live.get("feature_mode") or ""),
            "location": str(live.get("location") or ""),
            "alert_count": alert_count,
            "online_source": "realtime_camera",
        }
    ]


@app.get("/api/v1/stats", summary="看板统计")
def stats() -> Dict[str, Any]:
    data = _db().stats()
    live_items = _live_device_items()
    # 在线电梯口径：只看实时摄像头。没有 LIVE 画面时不计设备，也不显示离线设备。
    data["devices_total"] = len(live_items)
    data["devices_online"] = sum(1 for item in live_items if item.get("online"))
    try:
        data["camera_state"] = str(realtime_svc.live_payload().get("state") or "DISABLED")
    except Exception:  # noqa: BLE001
        data["camera_state"] = "DISABLED"
    data["db_mode"] = STATE["db_mode"]
    data["cache_mode"] = STATE["cache_mode"]
    return data


@app.get("/api/v1/devices", summary="设备在线状态")
def devices() -> Dict[str, Any]:
    return {"items": _live_device_items()}


# ---------------------------------------------------------------- 现场画面（C · camera）
# 纯追加块：既有 6 接口零变化（camera.md C-CAM-04 / AMEND-CAM-05）。
# 必须位于 app.mount("/") 之前，否则 /camera/* 会被静态页兜住（camera.md 4.1 判据 2）。


def _camera_http_error(exc: "camera_svc.CameraError") -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


@app.get("/api/v1/camera/sources", summary="画面源清单")
def camera_sources() -> Dict[str, Any]:
    try:
        return camera_svc.sources_payload()
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)


@app.get("/api/v1/camera/video", summary="视频分发（支持 Range）")
def camera_video(request: Request, source_id: str = Query("", description="画面源 ID")):
    range_header = request.headers.get("range")
    try:
        status, headers, path, start, length = camera_svc.video_payload(source_id, range_header)
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)
    if status == 416:
        detail = camera_svc.error_detail(
            "CAM_RANGE_INVALID", "画面片段不可用", source_id=source_id
        )
        return JSONResponse(status_code=416, content={"detail": detail}, headers=headers)
    return StreamingResponse(
        camera_svc.iter_video_chunks(path, start, length),
        status_code=status,
        headers=headers,
    )


@app.get("/api/v1/camera/kpts", summary="关键点窗口 + 视觉分数")
def camera_kpts(
    source_id: str = Query("", description="画面源 ID"),
    from_frame: Optional[str] = Query(None, description="窗口起始帧"),
    count: Optional[str] = Query(None, description="返回帧数 1~120"),
    ts: Optional[str] = Query(None, description="告警墙钟毫秒"),
) -> Dict[str, Any]:
    try:
        return camera_svc.kpts_payload(
            source_id, from_frame=from_frame, count=count, ts=ts
        )
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)


@app.get("/api/v1/camera/frame", summary="单帧 JPEG（降级通道）")
def camera_frame(
    source_id: str = Query("", description="画面源 ID"),
    frame: Optional[str] = Query(None, description="帧号"),
    ts: Optional[str] = Query(None, description="素材时间毫秒"),
    overlay: Optional[str] = Query(None, description="是否把检测框画回画面，默认 1；传 0 取原始帧"),
) -> Response:
    annotate = str(overlay or "").strip().lower() not in ("0", "false", "no", "off")
    if realtime_svc.is_live_source(source_id):
        try:
            data, index, ts_ms = realtime_svc.frame_payload(source_id)
        except ValueError:
            raise HTTPException(
                status_code=404,
                detail=camera_svc.error_detail("CAM_NOT_READY", "实时画面尚未就绪", source_id=source_id),
            )
        return Response(
            content=data,
            status_code=200,
            headers={
                "Content-Type": "image/jpeg",
                "Cache-Control": "no-store",
                "X-Camera-Frame": str(index),
                "X-Camera-Ts": str(ts_ms),
            },
        )
    try:
        data, index, ts_ms = camera_svc.frame_payload(
            source_id, frame=frame, ts=ts, annotate=annotate
        )
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)
    return Response(
        content=data,
        status_code=200,
        headers={
            "Content-Type": "image/jpeg",
            "Cache-Control": "no-store",
            "X-Camera-Frame": str(index),
            "X-Camera-Ts": str(ts_ms),
        },
    )


@app.get("/api/v1/camera/health", summary="画面子系统自检")
def camera_health() -> Dict[str, Any]:
    return camera_svc.health_payload()


@app.post("/api/v1/camera/session", summary="起播会话登记（start/stop/heartbeat）")
async def camera_session_post(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - 非 JSON 体统一按 CAM_BAD_REQUEST 处理
        body = None
    try:
        return camera_svc.session_action(body if isinstance(body, dict) else {})
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)


@app.get("/api/v1/camera/session", summary="画面对齐状态")
def camera_session_get(source_id: str = Query("", description="画面源 ID")) -> Dict[str, Any]:
    try:
        return camera_svc.session_payload(source_id)
    except camera_svc.CameraError as exc:
        raise _camera_http_error(exc)


# ---------------------------------------------------------------- 用户上传（C · upload）
# 纯追加块：既有 6 接口与 camera 7 路由零变化；必须位于 app.mount("/") 之前。

# 两段式上传里「视频已落盘、等骨架」的暂存（内存即可：丢了就从 upload.json 重建）
_PENDING_KPTS: Dict[str, Any] = {}


@app.post("/api/v1/upload/video", summary="上传真实视频（raw body + 头）")
async def upload_video(request: Request) -> JSONResponse:
    headers = {key.lower(): value for key, value in request.headers.items()}
    sink = None
    try:
        intent = upload_svc.parse_upload_headers(headers, now_ms())
        sink = upload_svc.UploadSink(intent)
        async for chunk in request.stream():
            await run_in_threadpool(sink.feed, chunk)
        result = sink.finish()
        if headers.get("x-upload-kpts-follows", "").strip() == "1":
            # 两段式：视频先落盘、先不排队，等 /upload/kpts/{id} 把骨架补上来再开跑。
            # 这是「合成素材没有真人可检测」时的演进路线：边缘端自己算骨架再上传。
            _PENDING_KPTS[result.record.upload_id] = result.record
            body = dict(result.body or {})
            body["state"] = "awaiting_kpts"
            body["next"] = "/api/v1/upload/kpts/%s" % result.record.upload_id
            return JSONResponse(status_code=200, content=body)
        accepted = upload_worker_svc.enqueue(result.record, created=result.created)
    except upload_svc.UploadError as exc:
        if sink is not None:
            sink.abort()
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail()})
    return JSONResponse(status_code=accepted.status_code, content=accepted.body)


@app.post("/api/v1/upload/kpts/{upload_id}", summary="补传关键点侧车并开始处理")
async def upload_kpts(upload_id: str, request: Request) -> JSONResponse:
    """两段式上传的第二段：raw body 为 JSONL，每行一帧 17 点。

    校验通过后写 `source_kpts.jsonl` 并排队；worker 会优先用侧车，
    不再跑 YOLO 实推理（与 `vision.infer --backend synthetic` 同一套语义）。
    """
    payload = await request.body()
    record = _PENDING_KPTS.pop(upload_id, None)
    try:
        if record is None:
            record = upload_svc.record_from_upload_id(upload_id)
        rows = upload_svc.write_kpts_sidecar(upload_id, payload, record.frames)
        accepted = upload_worker_svc.enqueue(record, created=True)
    except upload_svc.UploadError as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail()})
    body = dict(accepted.body or {})
    body["kpts_rows"] = int(rows)
    return JSONResponse(status_code=accepted.status_code, content=body)


@app.get("/api/v1/upload/tasks/{task_id}", summary="上传处理任务进度")
def upload_task(task_id: str) -> Dict[str, Any]:
    try:
        return upload_worker_svc.task_payload(task_id)
    except upload_svc.UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail())


@app.get("/api/v1/upload/items", summary="上传件清单与配额")
def upload_items() -> Dict[str, Any]:
    return upload_svc.items_payload()


@app.get("/api/v1/upload/items/{upload_id}", summary="上传件详情")
def upload_item(upload_id: str) -> Dict[str, Any]:
    try:
        return upload_svc.item_payload(upload_id)
    except upload_svc.UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail())


@app.delete("/api/v1/upload/items/{upload_id}", summary="删除上传件视频")
def upload_delete(upload_id: str, purge: str = Query("0")) -> Dict[str, Any]:
    try:
        return upload_svc.delete_item(upload_id, purge in ("1", "true", "yes"))
    except upload_svc.UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail())


# ---------------------------------------------------------------- 实时摄像头（L0 · realtime_camera.md）
# 纯追加块：既�� 6 接口与 camera/upload 路由零变化；必须位于 app.mount("/") 之前。


@app.get("/api/v1/camera/live", summary="实时摄像头状态与特征档位")
def camera_live() -> Dict[str, Any]:
    return realtime_svc.live_payload()


@app.get("/api/v1/camera/stream", summary="实时画面 MJPEG 流")
def camera_stream(source_id: str = Query("", description="实时源 ID（rt_main）")) -> StreamingResponse:
    if not (realtime_svc.enabled() and realtime_svc.is_live_source(source_id)):
        raise HTTPException(
            status_code=404,
            detail=camera_svc.error_detail("CAM_SOURCE_NOT_FOUND", "未找到该实时画面源", source_id=source_id),
        )
    return StreamingResponse(
        realtime_svc.stream_generator(source_id),
        media_type="multipart/x-mixed-replace; boundary=%s" % realtime_svc.STREAM_BOUNDARY,
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/v1/camera/door", summary="标定门区（归一化两点）")
def camera_door(payload: Dict[str, float]) -> Dict[str, Any]:
    """看板点选门区两个角点（0~1 归一化坐标），热更新到运行中的实时采集线程并落盘。"""
    try:
        x1 = float(payload["x1"])
        y1 = float(payload["y1"])
        x2 = float(payload["x2"])
        y2 = float(payload["y2"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail("CAM_BAD_REQUEST", "门区坐标不合法", reason="points"),
        )
    if not all(0.0 <= value <= 1.0 for value in (x1, y1, x2, y2)):
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail("CAM_BAD_REQUEST", "门区坐标需在 0~1 之间", reason="range"),
        )
    result = realtime_svc.set_door_from_points(x1, y1, x2, y2)
    if result is None:
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail(
                "CAM_BAD_REQUEST",
                "门区范围不合法：请框住整扇门，至少占画面 10% 宽、16% 高",
                reason="shape",
            ),
        )
    return result


@app.post("/api/v1/camera/door/reset", summary="清除门区标定并重新自动识别")
def camera_door_reset() -> Dict[str, Any]:
    """删除落盘的人工门区，让实时采集线程下一帧重新跑自动识别。"""
    return realtime_svc.reset_door()


@app.post("/api/v1/camera/button", summary="标定紧急按钮区（归一化两点）")
def camera_button(payload: Dict[str, float]) -> Dict[str, Any]:
    """看板点选紧急按钮面板的两个角点，热更新并落盘；用于判断是否够得到按钮。"""
    try:
        x1 = float(payload["x1"])
        y1 = float(payload["y1"])
        x2 = float(payload["x2"])
        y2 = float(payload["y2"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail("CAM_BAD_REQUEST", "按钮区坐标不合法", reason="points"),
        )
    if not all(0.0 <= value <= 1.0 for value in (x1, y1, x2, y2)):
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail("CAM_BAD_REQUEST", "按钮区坐标需在 0~1 之间", reason="range"),
        )
    result = realtime_svc.set_button_from_points(x1, y1, x2, y2)
    if result is None:
        raise HTTPException(
            status_code=400,
            detail=camera_svc.error_detail("CAM_BAD_REQUEST", "按钮区范围不合法", reason="shape"),
        )
    return result


# ---------------------------------------------------------------- 静态页面
# ★ 必须放在所有 API 路由之后：mount 到 "/" 会兜住所有未匹配路径，
#   写太早会把 /docs 和 /openapi.json 盖掉。


class _NoCacheHtml(StaticFiles):
    """静态页一律不让浏览器"猜"缓存，改完刷新就是最新的一份。

    这里踩过两次坑，都表现为"用户看到的界面和代码不一致"：

    1. HTML 没有 Cache-Control → 浏览器启发式缓存，标签页不刷新就一直是旧 DOM；
    2. 只给 HTML 加了 no-store，js/css 仍走启发式缓存 → 会出现**新旧混搭**
       （新 JS 配旧 CSS，或反过来），界面看起来就像坏了 —— 卡片没样式、
       流程条变成裸列表。这种"半更新"比全旧更难排查。

    所以现在：HTML 用 ``no-store``（必须重新下载），js/css/图片用 ``no-cache``
    （每次都带 ETag 回服务端校验，没变就 304，代价极低但绝不会出现半旧半新）。
    """

    async def get_response(self, path, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        suffix = str(path).lower().rsplit(".", 1)[-1] if "." in str(path) else ""
        if suffix in ("html", "htm") or not suffix:
            response.headers["cache-control"] = "no-store, must-revalidate"
        else:
            response.headers["cache-control"] = "no-cache, must-revalidate"
        response.headers["pragma"] = "no-cache"
        return response


if config.DASHBOARD_DIR.exists():
    app.mount(
        "/",
        _NoCacheHtml(directory=str(config.DASHBOARD_DIR), html=True),
        name="dashboard",
    )


def main() -> None:
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="info")


if __name__ == "__main__":
    main()
