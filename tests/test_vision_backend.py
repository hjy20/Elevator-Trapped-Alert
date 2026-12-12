"""T-A-P0 · 视觉后端选择与 ONNX 权重路径的回归测试。

背景（issue 里点名的问题）：

* ``vision/configs/default.json`` 的 ``model.onnx`` 写的是 ``models/yolov8n-pose.onnx``，
  但仓库实际随附的权重是 ``models/yolo11n-pose.onnx``（``models/*.onnx`` 不进 Git，
  由 ``python vision/onnx_export.py`` 生成/下载）。
* ``sources.make_backend(auto)`` 以前只判断"配置里那一个路径是否存在"，
  配置名不存在就直接跳过 ONNX，再落到没安装的 ultralytics 上 —— ``auto`` 不可用。

本文件把这两条都钉成测试，防止以后改配置/改工厂时又悄悄回到旧行为。
"""

from __future__ import annotations

import json
import pathlib
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vision import sources  # noqa: E402
from vision.config import PROJECT_ROOT, load_config  # noqa: E402

DEFAULT_JSON = PROJECT_ROOT / "vision" / "configs" / "default.json"
MODELS = PROJECT_ROOT / "models"
TMP = PROJECT_ROOT / ".tmp"
# 首选权重（换模型时只改这一行）；库里没有就退到上一代，保证测试在有任意一代权重时仍可跑。
ACTUAL_WEIGHT = "yolo26n-pose.onnx"
FALLBACK_WEIGHT = "yolo11n-pose.onnx"
if not (MODELS / ACTUAL_WEIGHT).exists() and (MODELS / FALLBACK_WEIGHT).exists():
    ACTUAL_WEIGHT = FALLBACK_WEIGHT

try:  # onnxruntime 是 A 侧可选依赖，没装就跳过加载类断言
    import onnxruntime  # noqa: F401

    HAS_ORT = True
except ImportError:  # pragma: no cover - 环境相关
    HAS_ORT = False


def _any_onnx() -> pathlib.Path | None:
    if not MODELS.is_dir():
        return None
    return next(iter(sorted(MODELS.glob("*.onnx"))), None)


class TestWeightPathConfig(unittest.TestCase):
    """配置里的权重名必须和仓库事实一致。"""

    def test_default_json_points_to_actual_weight(self):
        payload = json.loads(DEFAULT_JSON.read_text(encoding="utf-8-sig"))
        onnx_name = pathlib.Path(payload["model"]["onnx"]).name
        self.assertEqual(
            onnx_name,
            ACTUAL_WEIGHT,
            "default.json 的 model.onnx 必须指向仓库实际随附的权重",
        )
        shipped = MODELS / onnx_name
        if _any_onnx() is not None:
            self.assertTrue(shipped.exists(), f"配置指向 {onnx_name}，但 models/ 里没有它")

    def test_dataclass_default_matches_json(self):
        payload = json.loads(DEFAULT_JSON.read_text(encoding="utf-8-sig"))
        cfg = load_config()
        self.assertEqual(cfg.model.onnx, payload["model"]["onnx"])

    def test_onnx_candidates_cover_stale_and_actual_names(self):
        cfg = load_config()
        cfg.model.onnx = "models/yolov8n-pose.onnx"  # 模拟旧配置/旧文档里的名字
        names = [path.name for path in sources.onnx_candidates(cfg)]
        self.assertIn("yolov8n-pose.onnx", names)
        self.assertIn(ACTUAL_WEIGHT, names)

    @unittest.skipUnless(_any_onnx() is not None, "仓库未生成/下载 ONNX 权重")
    def test_resolve_falls_back_to_shipped_weight(self):
        cfg = load_config()
        cfg.model.onnx = "models/yolov8n-pose.onnx"
        resolved = sources.resolve_onnx_weight(cfg)
        self.assertTrue(resolved.exists())
        self.assertEqual(resolved.name, ACTUAL_WEIGHT)

    def test_explicit_missing_path_is_not_silently_swapped(self):
        cfg = load_config()
        with self.assertRaises(FileNotFoundError) as ctx:
            sources.resolve_onnx_weight(cfg, "models/definitely-missing-pose.onnx")
        self.assertIn("definitely-missing-pose.onnx", str(ctx.exception))


class TestAutoBackend(unittest.TestCase):
    """auto 后端：sidecar > ONNX（含别名回退）> yolo。"""

    def setUp(self):
        TMP.mkdir(parents=True, exist_ok=True)
        self.video = TMP / "no_sidecar_backend_test.mp4"
        self.video.write_bytes(b"")
        self.sidecar = TMP / "sidecar_backend_test_kpts.jsonl"
        if self.sidecar.exists():
            self.sidecar.unlink()

    def tearDown(self):
        for path in (self.video, self.sidecar):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    @unittest.skipUnless(HAS_ORT and _any_onnx() is not None, "需要 onnxruntime 与 ONNX 权重")
    def test_auto_picks_onnx_from_alias_when_config_name_is_stale(self):
        cfg = load_config()
        cfg.model.onnx = "models/yolov8n-pose.onnx"  # 配置名不存在

        class _FakeOnnx:
            name = "onnx"

            def __init__(self, cfg_arg, path=None):
                self.path = pathlib.Path(path) if path else None

            def close(self):
                pass

        with mock.patch.object(sources, "OnnxPoseBackend", _FakeOnnx):
            backend = sources.make_backend(cfg, self.video)
        self.assertEqual(backend.name, "onnx")
        self.assertEqual(backend.path.name, ACTUAL_WEIGHT)

    @unittest.skipUnless(HAS_ORT and _any_onnx() is not None, "需要 onnxruntime 与 ONNX 权重")
    def test_auto_loads_real_onnx_session(self):
        cfg = load_config()
        backend = sources.make_backend(cfg, self.video)
        self.assertEqual(backend.name, "onnx")
        self.assertTrue(backend.path.exists())
        backend.close()

    def test_sidecar_still_wins_for_synthetic_demos(self):
        sidecar = self.video.with_name(f"{self.video.stem}_kpts.jsonl")
        sidecar.write_text(
            json.dumps({"frame": 0, "ts": 0, "persons": [[[0.0, 0.0, 0.9]] * 17], "scores": [0.9]})
            + "\n",
            encoding="utf-8",
        )
        try:
            backend = sources.make_backend(load_config(), self.video)
            self.assertEqual(backend.name, "synthetic")
        finally:
            sidecar.unlink()


class TestIterFrames(unittest.TestCase):
    """跳帧必须真的省推理：空场景也不能每帧都跑模型。"""

    def test_frame_skip_limits_inference_calls(self):
        class _FakeReader:
            fps = 25.0
            base_ts = 0

            def __init__(self, *args, **kwargs):
                pass

            def frames(self):
                for index in range(10):
                    yield index, np.zeros((8, 8, 3), dtype=np.uint8)

            def ts_of(self, index):
                return int(index * 40)

            def close(self):
                pass

        class _StubBackend:
            name = "stub"

            def __init__(self):
                self.calls = 0

            def infer(self, image):
                self.calls += 1
                return []

            def close(self):
                pass

        stub = _StubBackend()
        cfg = load_config()
        self.assertEqual(cfg.runtime.frame_skip, 2)
        with mock.patch.object(sources, "VideoReader", _FakeReader):
            frames = list(sources.iter_frames(".tmp/unused.mp4", cfg, backend=stub))
        self.assertEqual(len(frames), 10)
        self.assertEqual(stub.calls, 5, "frame_skip=2 时 10 帧只应推理 5 次")
        self.assertTrue(frames[1].reused)


if __name__ == "__main__":
    unittest.main(verbosity=2)


