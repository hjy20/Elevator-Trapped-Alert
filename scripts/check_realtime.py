"""实时摄像头 L0 静态/纯函数验收（realtime_camera.md · CMD-RT-10 的本地子集）。

用法：
  python scripts/check_realtime.py          # 全部断言
  python scripts/check_realtime.py --strict # 同义（任一失败退出 1）

只验证可在本机离线跑通的结构与纯逻辑；真实采集/浏览器渲染需设备与人工（MAN-RT-*）。
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from service import camera as cam  # noqa: E402
from service import config as cfg  # noqa: E402
from service import realtime as rt  # noqa: E402

PAGE = ROOT / "dashboard" / "index.html"
MAIN = ROOT / "service" / "main.py"


def _feature_mode_empty():
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        return rt.detect_feature_mode(tmp)


def main() -> int:
    parser = argparse.ArgumentParser(description="实时摄像头 L0 验收")
    parser.add_argument("--strict", action="store_true")
    parser.parse_args()

    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print("  %s %s%s" % ("✓" if ok else "✗", name, ("  (%s)" % detail) if detail else ""))

    print("实时摄像头 L0 验收")
    check("service/realtime.py 存在", (ROOT / "service" / "realtime.py").is_file())
    check("配置含 REALTIME_ENABLE", hasattr(cfg, "REALTIME_ENABLE"))
    check("配置含 RT_DWELL_SEC", hasattr(cfg, "RT_DWELL_SEC"))
    check("配置含 RT_DEVICE_INDEX", hasattr(cfg, "RT_DEVICE_INDEX"))
    check("配置含 RT_DOOR_ROI", hasattr(cfg, "RT_DOOR_ROI"))

    main_text = MAIN.read_text(encoding="utf-8")
    check("main 注册 /camera/live", "/api/v1/camera/live" in main_text)
    check("main 注册 /camera/stream", "/api/v1/camera/stream" in main_text)

    page = PAGE.read_text(encoding="utf-8")
    check("看板引用 /camera/live", "/api/v1/camera/live" in page)
    check("看板引用 /camera/frame", "/api/v1/camera/frame" in page)
    check("看板水印含 实时画面 · 非取证", "实时画面 · 非取证" in page)

    check("RT 错误码与既有 11 码不冲突", set(rt.RT_ERROR_CODES).isdisjoint(set(cam.ERROR_CODES)))
    check("RT 错误码唯一", len(set(rt.RT_ERROR_CODES)) == len(rt.RT_ERROR_CODES))

    chunk = rt.mjpeg_chunk(b"\xff\xd8x\xff\xd9")
    check("MJPEG 片段带 boundary 与 JPEG 头",
          chunk.startswith(b"--frame\r\n") and b"\xff\xd8" in chunk)

    check("无权重时档位为 L0", _feature_mode_empty() == rt.FEATURE_MODE_L0)
    _onnx = next(
        (ROOT / "models" / n for n in ("yolo26n-pose.onnx", "yolo11n-pose.onnx")
         if (ROOT / "models" / n).is_file()),
        None,
    )
    if _onnx is not None:
        check("有 onnx 权重时档位为 L1", rt.detect_feature_mode() == rt.FEATURE_MODE_L1)

    src = (ROOT / "service" / "realtime.py").read_text(encoding="utf-8")
    import re

    check(
        "realtime.py 顶层无 numpy/onnxruntime/ultralytics/torch 导入",
        # 只查模块顶层（第 0 列）：函数里的延迟导入是允许的，正是"没装依赖也能起服务"的做法
        re.search(r"^(import|from)\s+(numpy|onnxruntime|ultralytics|torch)", src, re.M) is None,
    )

    payload = rt.live_payload()
    required = {"enabled", "state", "feature_mode", "source_id", "watermark", "note"}
    check("live payload 关键字段齐全", required.issubset(set(payload.keys())))
    check("live payload 含倒地/夹门线索",
          {"fall", "fall_prob", "stuck_at_door", "door_approach", "door_roi"}.issubset(set(payload.keys())))
    check("live payload 含门区框与判困阈值",
          {"door_box", "door_conf", "trap_door", "trap_persons"}.issubset(set(payload.keys()))
          and 0.0 <= float(payload["trap_door"]) <= 1.0 and int(payload["trap_persons"]) >= 1)
    check("note 含倒地/夹门/判困诊断片段",
          "fall=" in payload["note"] and "stuck_at_door=" in payload["note"]
          and "door_roi=" in payload["note"] and "trap_door=" in payload["note"])
    check("L0 note 含未启用姿态模型", "未启用姿态模型" in payload["note"])

    if not rt.load_config().enabled:
        check("实时关闭时 source_items 为空", rt.source_items() == [])
        check("实时关闭时 source_id 为空", payload["source_id"] == "")

    passed, total = sum(results), len(results)
    print("结果：%d/%d 通过" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())