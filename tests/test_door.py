"""门区定位 / 靠近门 / 阈值判困（2026-12-06 增量）。

运行：python -m unittest tests.test_door -v
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.schema import VisionOut  # noqa: E402
from model.config import PRESET_DEMO, ThresholdConfig  # noqa: E402
from model.fuse import FusionRunner  # noqa: E402
from service import door as door_svc  # noqa: E402

START = 1763300180000


class DoorParseTest(unittest.TestCase):
    def test_valid(self):
        roi = door_svc.parse_roi("0.1,0.2,0.6,0.9,0.35")
        self.assertIsNotNone(roi)
        self.assertEqual(roi.source, door_svc.SOURCE_CONFIGURED)
        self.assertTrue(roi.identified)
        self.assertEqual(roi.as_public(), [0.1, 0.2, 0.6, 0.9])

    def test_invalid(self):
        for bad in ("", "bad", "0.1,0.2", "0.6,0.2,0.1,0.9", "0.1,0.9,0.6,0.2", "1.2,0,0.6,1"):
            self.assertIsNone(door_svc.parse_roi(bad), bad)

    def test_seam_must_be_inside_door(self):
        self.assertIsNone(door_svc.parse_roi("0.1,0.2,0.6,0.9,0.8"))


class ApproachTest(unittest.TestCase):
    def setUp(self):
        self.door = door_svc.parse_roi("0.40,0.30,0.60,0.95,0.50")

    def test_inside_is_full(self):
        # 1000 宽：门区 x=400~600，框中心 500 → 1.0
        self.assertEqual(door_svc.approach([450, 600, 100, 200], self.door, 1000, 800), 1.0)

    def test_distance_decays(self):
        near = door_svc.approach([300, 600, 100, 200], self.door, 1000, 800)
        far = door_svc.approach([0, 600, 20, 200], self.door, 1000, 800)
        self.assertGreater(near, far)
        self.assertEqual(far, 0.0)

    def test_unidentified_never_fakes(self):
        self.assertEqual(door_svc.approach([450, 600, 100, 200], door_svc.UNIDENTIFIED, 1000, 800), 0.0)


class DoorCandidateTest(unittest.TestCase):
    def test_two_vertical_edges_detected(self):
        import numpy as np

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[:, :] = 90
        frame[80:420, 200:206] = 250
        frame[80:420, 434:440] = 250
        roi = door_svc.detect_candidate(frame, min_confidence=0.0)
        self.assertIsNotNone(roi)
        self.assertEqual(roi.source, door_svc.SOURCE_AUTO)
        self.assertLess(roi.x1, roi.x2)

    def test_blank_frame_is_unidentified(self):
        import numpy as np

        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.assertIsNone(door_svc.detect_candidate(frame, min_confidence=0.0))


class TrappedThresholdTest(unittest.TestCase):
    def _rows(self, door):
        return [
            VisionOut(
                ts=START + index * 1000,
                person_count=1,
                fall_prob=0.0,
                door_approach=door,
                crowded=0.2,
                keypoints_ok=True,
            )
            for index in range(20)
        ]

    def test_far_from_door_is_not_trapped(self):
        cfg = PRESET_DEMO
        decisions = FusionRunner(cfg, door_trap_threshold=0.60).run(self._rows(0.2), [])
        self.assertFalse(any(item.trapped for item in decisions))

    def test_near_door_traps_after_dwell(self):
        decisions = FusionRunner(PRESET_DEMO, door_trap_threshold=0.60).run(self._rows(0.9), [])
        hit = [item for item in decisions if item.trapped]
        self.assertTrue(hit)
        # 「靠近门」已经是困人门槛时，不再改写成「扒门」
        self.assertEqual(hit[-1].event_type, "trapped")

    def test_threshold_off_keeps_old_rule(self):
        decisions = FusionRunner(PRESET_DEMO, door_trap_threshold=None).run(self._rows(0.0), [])
        self.assertTrue(any(item.trapped for item in decisions))


if __name__ == "__main__":
    unittest.main()
