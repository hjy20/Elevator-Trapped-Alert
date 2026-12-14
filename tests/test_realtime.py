"""实时摄像头 L0 的纯逻辑单元测试（realtime_camera.md · T-RT-001~007 切片）。

只覆盖不依赖真实设备/浏览器的部分：配置开关、边沿检测、MJPEG 片段、L0 红线、
`/camera/live` payload 形状。真实采集与渲染仍需设备/人工（MAN-RT-*）。
"""
import unittest

from service import button as button_svc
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

    def test_missing_legs_horizontal_body_is_fall(self):
        """腿被画面裁掉、但人已经横过来 —— 旧规则要求膝/踝可见，这里必须能判。

        电梯摄像头装在轿厢顶部，人躺下后腿脚常常出画面；旧实现
        （下肢 >= 2 点 + 躯干角 > 65°）在这种机位下永远判不出倒地。
        """
        kp = self._kpts({5: (100, 100), 6: (120, 100), 11: (150, 100), 12: (160, 100)})
        prob, raw = rt._fall_metrics((95, 95, 80, 60), kp)
        self.assertGreaterEqual(prob, 0.80)
        self.assertTrue(raw)

    def test_missing_legs_upright_body_is_not_fall(self):
        """腿不可见但身体仍是竖长条：没有倒地证据，不许报。"""
        kp = self._kpts({5: (100, 100), 6: (120, 100), 11: (105, 260), 12: (115, 260)})
        prob, raw = rt._fall_metrics((95, 95, 60, 200), kp)
        self.assertEqual(prob, 0.0)
        self.assertFalse(raw)

    def test_squatting_is_crouch_not_fall(self):
        """蹲下：髋部很低，但躯干长度没变（不压扁）→ 判蹲下，不判倒地。"""
        kp = self._kpts({
            5: (100, 180), 6: (140, 180),
            11: (105, 320), 12: (135, 320),
            13: (100, 300), 14: (140, 300),
            15: (100, 335), 16: (140, 335),
        })
        prob, raw = rt._fall_metrics((90, 140, 80, 200), kp)
        self.assertLessEqual(prob, 0.20)
        self.assertFalse(raw)

    def test_squatting_in_corner_is_not_fall(self):
        """鱼眼俯视里"蹲在角落"：人变矮变宽、躯干仍竖直、头在髋上面 → 蹲坐，不是倒地。

        旧形状判据（只看框宽/高 + 躯干被压短）会把这种姿态误判成倒地，
        实测某段片子里人蹲坐在角落按按钮，躯干角 0~17°、框宽/高 0.96~1.10。
        """
        kp = self._kpts({
            5: (480, 545), 6: (430, 560),       # 肩宽 ~52px
            11: (460, 620), 12: (450, 626),     # 肩-髋 ~70px（躯干被透视压短）
            13: (600, 640), 14: (470, 660),     # 膝/踝可见但都贴着地面
            15: (660, 700), 16: (480, 720),
        })
        prob, raw = rt._fall_metrics((370, 430, 340, 380), kp)
        self.assertLessEqual(prob, 0.35)
        self.assertFalse(raw)

    def test_flat_body_is_still_fall(self):
        """完全压平（竖向跨度 ≈ 肩宽）时不再看角度 —— 那是真躺下了。"""
        kp = self._kpts({
            5: (480, 545), 6: (430, 560),
            11: (470, 560), 12: (465, 562),     # 肩中点-髋中点只有 ~15px
        })
        prob, raw = rt._fall_metrics((370, 430, 340, 380), kp)
        self.assertGreaterEqual(prob, 0.80)
        self.assertTrue(raw)

    def test_wrist_reach_up_and_fallen_without_reach(self):
        panel = button_svc.ButtonPanel(0.6, 0.3, 0.7, 0.4, 1.0, "configured")
        raised = self._kpts({5: (100, 300), 6: (140, 300), 9: (120, 200), 10: (130, 380)})
        self.assertTrue(rt._wrist_reach_up(raised, (90, 280, 80, 200)))
        self.assertFalse(rt._fallen_without_reach(raised, (90, 280, 80, 200), True))

        down = self._kpts({5: (100, 300), 6: (140, 300), 9: (110, 400), 10: (130, 420)})
        self.assertFalse(rt._wrist_reach_up(down, (90, 280, 80, 200)))
        self.assertTrue(rt._fallen_without_reach(down, (90, 280, 80, 200), True))
        # 站着的人手放下是正常姿态，不参与"够不到"判定
        self.assertFalse(rt._fallen_without_reach(down, (90, 280, 80, 200), False))

        ok, _dist = rt._person_can_reach_button(
            (90, 400, 80, 200), down, panel, 1000, 1000, True
        )
        self.assertFalse(ok)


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

    def test_blackout_needs_persistent_dark_and_recent_person(self):
        now = 100_000
        # 黑屏 2.5s，黑屏前 0.8s 还有人 → 命中
        self.assertTrue(rt._blackout_hit(now, now - 2500, now - 3300))
        # 只黑了 1s → 不命中
        self.assertFalse(rt._blackout_hit(now, now - 1000, now - 1500))
        # 黑屏前 3s 就没有人了 → 不命中
        self.assertFalse(rt._blackout_hit(now, now - 2500, now - 5500))
        # 从未有人 → 不命中
        self.assertFalse(rt._blackout_hit(now, now - 2500, 0))

    def test_wrist_near_door_seam_is_pry(self):
        roi = (0.2, 0.3, 0.8, 0.9, 0.5)
        kp = [[0.0, 0.0, 0.0] for _ in range(17)]
        kp[7] = [500.0, 500.0, 0.9]   # 门缝中线 x=500
        self.assertTrue(rt._wrist_door_pry(kp, 1000, 1000, roi))
        kp[7] = [250.0, 500.0, 0.9]   # 离门缝太远
        self.assertFalse(rt._wrist_door_pry(kp, 1000, 1000, roi))
        kp[7] = [500.0, 100.0, 0.9]   # 门区上方，不在门框内
        self.assertFalse(rt._wrist_door_pry(kp, 1000, 1000, roi))
        kp[7] = [500.0, 500.0, 0.1]   # 关键点不可信
        self.assertFalse(rt._wrist_door_pry(kp, 1000, 1000, roi))

    def test_button_calibration_persists(self):
        import pathlib
        import tempfile

        from service import config

        old_base = config.BASE_DIR
        old_worker = rt._WORKER
        rt._WORKER = None
        with tempfile.TemporaryDirectory() as tmp:
            config.BASE_DIR = pathlib.Path(tmp)
            try:
                result = rt.set_button_from_points(0.6, 0.3, 0.7, 0.4)
                self.assertIsNotNone(result)
                self.assertEqual(result["button_box"], [0.6, 0.3, 0.7, 0.4])
                panel = rt.load_saved_button()
                self.assertIsNotNone(panel)
                self.assertEqual(panel.source, "configured")
            finally:
                config.BASE_DIR = old_base
                rt._WORKER = old_worker

    def test_emergency_button_reach(self):
        panel = button_svc.ButtonPanel(0.6, 0.3, 0.7, 0.4, 1.0, "configured")
        size = (1000, 1000)

        def kp(points):
            out = [[0.0, 0.0, 0.0] for _ in range(17)]
            for index, value in points.items():
                out[index] = list(value)
            return out

        # 站姿成年人：肩部足够高，按钮可达
        tall = kp({5: (500, 350, 0.9), 6: (520, 350, 0.9), 7: (480, 600, 0.9), 8: (540, 600, 0.9)})
        ok, _ = rt._person_can_reach_button((400, 200, 200, 600), tall, panel, *size, False)
        self.assertTrue(ok)

        # 个子矮：按钮底边高于「肩部 - 0.55×身高」的可达高度
        short = kp({5: (500, 575, 0.9), 6: (520, 575, 0.9), 7: (480, 760, 0.9), 8: (540, 760, 0.9)})
        ok, gap = rt._person_can_reach_button((400, 500, 150, 300), short, panel, *size, False)
        self.assertFalse(ok)
        self.assertGreater(gap, 0)

        # 倒地且手腕离按钮很远：够不到
        fallen = kp({7: (450, 750, 0.9), 8: (550, 760, 0.9)})
        ok, _ = rt._person_can_reach_button((400, 700, 300, 120), fallen, panel, *size, True)
        self.assertFalse(ok)

        # 倒地但手正好在按钮区：够得到
        hand_on = kp({7: (650, 350, 0.9), 8: (660, 360, 0.9)})
        ok, dist = rt._person_can_reach_button((400, 700, 300, 120), hand_on, panel, *size, True)
        self.assertTrue(ok)
        self.assertEqual(dist, 0.0)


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
            "door_pry", "door_approach", "door_roi", "door_box", "door_conf",
            "dwell_live_sec", "blackout", "blackout_sec", "luma",
            "button_box", "button_conf", "button_source", "button_unreachable", "button_fall",
            "door_near", "hand_open", "hand_open_both", "door_forced_open",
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
