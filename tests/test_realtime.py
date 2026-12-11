"""实时摄像头 L0 的纯逻辑单元测试（realtime_camera.md · T-RT-001~007 切片）。

只覆盖不依赖真实设备/浏览器的部分：配置开关、边沿检测、MJPEG 片段、L0 红线、
`/camera/live` payload 形状。真实采集与渲染仍需设备/人工（MAN-RT-*）。
"""
import unittest

from service import realtime as rt


def _cfg(**kw):
    base = dict(
        enable=True,
        mode="usb",
        device_index=0,
        target_fps=8,
        step=2,
        dwell_sec=8.0,
        device_id="ELEV-RT-001",
        location="3F",
    )
    base.update(kw)
    return rt.RealtimeConfig(**base)


class CountStabilizerTest(unittest.TestCase):
    def test_rising_applies_immediately(self):
        stab = rt.CountStabilizer(hold_ms=5000)
        self.assertEqual(stab.update(1, 1000), 1)
        self.assertEqual(stab.update(2, 1200), 2)

    def test_flicker_does_not_drop_confirmed_count(self):
        stab = rt.CountStabilizer(hold_ms=5000)
        stab.update(2, 1000)
        # 连续 4 秒只检到 1 人：人数保持 2（漏检不刷新）
        for ts in (2000, 3000, 4000, 5000):
            self.assertEqual(stab.update(1, ts), 2)
        # 从第一次低于当前值起累计满 5 秒，才允许下调
        self.assertEqual(stab.update(1, 7000), 1)

    def test_recovering_person_raises_again(self):
        stab = rt.CountStabilizer(hold_ms=5000)
        stab.update(1, 1000)
        stab.update(1, 2000)
        self.assertEqual(stab.update(3, 2500), 3)

    def test_empty_after_hold_drops_to_zero(self):
        stab = rt.CountStabilizer(hold_ms=5000)
        stab.update(2, 1000)
        self.assertEqual(stab.update(0, 2000), 2)
        self.assertEqual(stab.update(0, 7000), 0)

    def test_reset(self):
        stab = rt.CountStabilizer(hold_ms=5000)
        stab.update(2, 1000)
        stab.reset()
        self.assertEqual(stab.update(1, 2000), 1)


class EdgeDetectorTest(unittest.TestCase):
    def test_edge_fires_once_until_reset(self):
        edge = rt.EdgeDetector()
        self.assertTrue(edge.update(True))      # 假→真：上报
        self.assertFalse(edge.update(True))     # 持续：不重复
        self.assertFalse(edge.update(False))    # 回落
        self.assertTrue(edge.update(True))      # 再次困人：可再报

    def test_hold_suppresses_flicker_rearm(self):
        edge = rt.EdgeDetector(hold_ms=10000)
        self.assertTrue(edge.update(True, 0))
        self.assertFalse(edge.update(True, 1000))
        # 回落 3 秒又回来：同一事件，不再上报
        self.assertFalse(edge.update(False, 2000))
        self.assertFalse(edge.update(True, 5000))
        # 回落满 10 秒后才算事件结束，下一次假→真可再报
        self.assertFalse(edge.update(False, 6000))
        self.assertFalse(edge.update(True, 15000))
        self.assertFalse(edge.update(False, 16000))
        self.assertFalse(edge.update(False, 26500))
        self.assertTrue(edge.update(True, 27000))


class MjpegTest(unittest.TestCase):
    def test_chunk_boundary_and_body(self):
        chunk = rt.mjpeg_chunk(b"\xff\xd8abc\xff\xd9")
        self.assertTrue(chunk.startswith(b"--frame\r\n"))
        self.assertIn(b"Content-Type: image/jpeg", chunk)
        self.assertIn(b"\xff\xd8abc\xff\xd9", chunk)
        self.assertTrue(chunk.endswith(b"\r\n"))


class ConfigTest(unittest.TestCase):
    def test_enabled_follows_flag_only(self):
        # 实时开关与演示源模式解耦：mode=demo 时也要能开摄像头（看板「实时 ⇄ 演示」）
        self.assertTrue(_cfg(mode="demo").enabled)
        self.assertTrue(_cfg(mode="usb").enabled)
        self.assertTrue(_cfg(mode="rtsp").enabled)
        self.assertFalse(_cfg(enable=False).enabled)

    def test_dwell_positive_default(self):
        self.assertGreater(rt.load_config().dwell_sec, 0.0)


class FallGeometryTest(unittest.TestCase):
    def _kpts(self, points):
        kp = [(0.0, 0.0, 0.0)] * 17
        for index, (x, y) in points.items():
            kp[index] = (float(x), float(y), 0.9)
        return kp

    def test_sitting_does_not_look_like_fall(self):
        kp = self._kpts({
            5: (100, 100), 6: (120, 100),
            11: (105, 140), 12: (115, 140),
            13: (100, 180), 14: (120, 180),
            15: (100, 220), 16: (120, 220),
        })
        prob, raw = rt._fall_metrics((95, 95, 30, 130), kp)
        self.assertLessEqual(prob, 0.20)
        self.assertFalse(raw)

    def test_lying_counts_as_fall(self):
        kp = self._kpts({
            5: (100, 150), 6: (100, 165),
            11: (200, 150), 12: (200, 165),
            13: (240, 150), 14: (240, 165),
            15: (280, 150), 16: (280, 165),
        })
        prob, raw = rt._fall_metrics((90, 140, 220, 40), kp)
        self.assertGreaterEqual(prob, 0.80)
        self.assertTrue(raw)

    def test_missing_legs_never_reports_fall(self):
        kp = self._kpts({5: (100, 100), 6: (120, 100), 11: (150, 100), 12: (160, 100)})
        prob, raw = rt._fall_metrics((95, 95, 80, 60), kp)
        self.assertEqual(prob, 0.0)
        self.assertFalse(raw)


class DoorGeometryTest(unittest.TestCase):
    def test_parse_door_roi(self):
        self.assertEqual(rt._parse_door_roi(""), (rt.DEFAULT_DOOR_ROI, False))
        self.assertEqual(rt._parse_door_roi("bad"), (rt.DEFAULT_DOOR_ROI, False))
        self.assertEqual(
            rt._parse_door_roi("0.1,0.5,0.9,1.0,0.4"),
            ((0.1, 0.5, 0.9, 1.0, 0.4), True),
        )
        # 门缝中线必须落在门区 x 范围内
        self.assertFalse(rt._parse_door_roi("0.1,0.5,0.9,1.0,0.95")[1])

    def test_box_straddling_door_is_stuck(self):
        roi = (0.0, 0.6, 1.0, 1.0, 0.5)
        approach, stuck = rt._box_door_metrics((250, 700, 500, 200), 1000, 1000, roi)
        self.assertGreaterEqual(approach, 0.35)
        self.assertTrue(stuck)

    def test_box_standing_at_side_is_not_stuck(self):
        roi = (0.0, 0.6, 1.0, 1.0, 0.5)
        _approach, stuck = rt._box_door_metrics((0, 700, 200, 200), 1000, 1000, roi)
        self.assertFalse(stuck)


class PayloadTest(unittest.TestCase):
    def setUp(self):
        rt.reset_state()

    def test_live_payload_shape_and_l0(self):
        payload = rt.live_payload()
        expected = {
            "enabled", "state", "reason", "feature_mode", "source_id", "mode",
            "device_index", "device_id", "location", "dwell_sec", "note",
            "watermark", "fps_effective", "frames_read", "frames_dropped",
            "frame_seq", "last_frame_ts", "width", "height", "reconnect_count",
            "last_gap_ms", "person_count", "fall_prob", "fall", "stuck_at_door",
            "door_approach", "door_roi", "door_box", "door_conf", "dwell_live_sec",
            "trap_door", "trap_persons", "kpts_source",
        }
        self.assertEqual(set(payload.keys()), expected)
        # L0 无姿态：live 不能自称有关键点来源
        self.assertIsNone(payload["kpts_source"])
        self.assertEqual(payload["feature_mode"], rt.FEATURE_MODE_L0)
        self.assertEqual(payload["watermark"], rt.WATERMARK)
        self.assertIn("未启用姿态模型", payload["note"])
        self.assertIn(payload["state"], (
            rt.STATE_DISABLED, rt.STATE_OPENING, rt.STATE_LIVE,
            rt.STATE_DROPPED, rt.STATE_RECONNECTING, rt.STATE_FAILED,
        ))

    def test_source_items_empty_when_disabled(self):
        if not rt.load_config().enabled:
            self.assertEqual(rt.source_items(), [])

    def test_is_live_source(self):
        self.assertTrue(rt.is_live_source("rt_main"))
        self.assertFalse(rt.is_live_source("cabin"))
        self.assertFalse(rt.is_live_source(""))

    def test_feature_mode_l0_without_weights(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(rt.detect_feature_mode(tmp), rt.FEATURE_MODE_L0)

    def test_feature_mode_l1_with_onnx(self):
        from pathlib import Path

        model = Path(rt.__file__).resolve().parent.parent / "models" / "yolo11n-pose.onnx"
        if model.is_file():
            self.assertEqual(rt.detect_feature_mode(), rt.FEATURE_MODE_L1)

    def test_rt_error_codes(self):
        self.assertEqual(len(set(rt.RT_ERROR_CODES)), len(rt.RT_ERROR_CODES))
        self.assertEqual(rt.RT_ERROR_CODES[0], "RT_DISABLED")


if __name__ == "__main__":
    unittest.main()