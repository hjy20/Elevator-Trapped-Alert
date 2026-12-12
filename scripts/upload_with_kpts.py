"""两段式上传：视频 + 关键点侧车（`*_kpts.jsonl`）。

与看板「上传视频判困」里的可选关键点文件同一条链路：

    1. POST /api/v1/upload/video      （带 X-Upload-Kpts-Follows: 1，视频先落盘不排队）
    2. POST /api/v1/upload/kpts/{id}  （原始 JSONL，校验通过后写 source_kpts.jsonl 并排队）
    3. GET  /api/v1/upload/tasks/{id} （轮询进度）

适用场景（也是设计意图）：
  - 边缘端只回传骨架 + 视频，云端不再重复跑推理；
  - 演示素材没有"真人"时，用合成数据的关键点真值验证「判定规则 → 告警 → 看板」这条链。

用法：
    python scripts/upload_with_kpts.py --video common/demo_data/demo_faint.mp4 \
        --kpts common/demo_data/demo_faint_kpts.jsonl \
        --device-id ELEV-2F-001 --location 2F --start-ts-ms 1796727600000 --process
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

DEFAULT_BASE = "http://127.0.0.1:18080"


def _request(method: str, url: str, data: bytes = None, headers=None, timeout=600):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw[:400]}


def upload_video(
    base: str, video: Path, device_id: str, start_ts_ms: int, location: str, name: str, defer: bool
):
    data = video.read_bytes()
    headers = {
        "Content-Type": "video/mp4",
        "Content-Length": str(len(data)),
        "X-Upload-Device-Id": device_id,
        "X-Upload-Start-Ts-Ms": str(int(start_ts_ms)),
        "X-Upload-Name": name or video.name,
    }
    if location:
        headers["X-Upload-Location"] = location
    if defer:
        headers["X-Upload-Kpts-Follows"] = "1"
    return _request("POST", base + "/api/v1/upload/video", data, headers)


def upload_kpts(base: str, upload_id: str, kpts: Path):
    data = kpts.read_bytes()
    headers = {"Content-Type": "application/x-ndjson", "Content-Length": str(len(data))}
    return _request("POST", base + "/api/v1/upload/kpts/%s" % upload_id, data, headers)


def poll_task(base: str, task_id: str, timeout_s: float = 600.0):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        status, body = _request("GET", base + "/api/v1/upload/tasks/%s" % task_id, timeout=60)
        if status != 200:
            return body
        last = body
        state = str(body.get("state") or "")
        if state in ("done", "failed"):
            return body
        sys.stdout.write(
            "\r    进度 %3s%%  %s/%s 帧  %-10s"
            % (body.get("progress", 0), body.get("frames_done", 0), body.get("frames_total", 0), state)
        )
        sys.stdout.flush()
        time.sleep(1.0)
    return last or {"state": "timeout"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="两段式上传：视频 + 关键点侧车")
    parser.add_argument("--video", required=True)
    parser.add_argument("--kpts", required=True, help="关键点 JSONL（每行一帧 17 点）")
    parser.add_argument("--device-id", default="",
                        help="设备编号，可留空（服务端记为 UPLOAD-AUTO，不校验格式）")
    parser.add_argument("--start-ts-ms", type=int, default=0, help="录制起始时间（13 位毫秒），默认取现在")
    parser.add_argument("--location", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--process", action="store_true", help="同步等到处理完成")
    args = parser.parse_args(argv)

    video = Path(args.video)
    kpts = Path(args.kpts)
    if not video.is_file():
        print("[x] 视频不存在：%s" % video)
        return 2
    if not kpts.is_file():
        print("[x] 关键点不存在：%s" % kpts)
        return 2
    start_ts = int(args.start_ts_ms) or int(time.time() * 1000)

    print("[1/3] 上传视频（延迟排队）%s  %.2f MB" % (video.name, video.stat().st_size / 1048576))
    status, body = upload_video(
        args.base, video, args.device_id, start_ts, args.location, args.name, defer=True
    )
    print("      HTTP %s  %s" % (status, json.dumps(body, ensure_ascii=False)[:240]))
    if status not in (200, 201, 202) or not isinstance(body, dict):
        return 1
    upload_id = body.get("upload_id")
    if not upload_id:
        print("[x] 未返回 upload_id")
        return 1

    print("[2/3] 补传关键点 %s  %.2f MB" % (kpts.name, kpts.stat().st_size / 1048576))
    status, body = upload_kpts(args.base, upload_id, kpts)
    print("      HTTP %s  %s" % (status, json.dumps(body, ensure_ascii=False)[:240]))
    if status not in (200, 201, 202) or not isinstance(body, dict):
        return 1
    task_id = body.get("task_id")
    if not task_id:
        print("[x] 未返回 task_id")
        return 1

    if not args.process:
        print("[3/3] 已排队，任务号 %s" % task_id)
        return 0

    print("[3/3] 等待处理 …")
    task = poll_task(args.base, task_id)
    print()
    print(json.dumps(task, ensure_ascii=False, indent=2))
    return 0 if task.get("state") == "done" else 1


if __name__ == "__main__":
    sys.exit(main())