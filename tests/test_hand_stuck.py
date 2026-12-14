"""手/腕卡在门缝里：几何判据、时序保持、告警升级。

运行：python -m unittest tests.test_hand_stuck -v
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import service.upload_worker as worker  # noqa: E402
from common.schema import Decision  # noqa: E402
from service import door as door_svc  # noqa: E402
from service.hand_stuck import (  # noqa: E402
    HAND_STUCK_PERSIST_SEC,
    HandStuckTracker,
    door_trusted_for_hand_stuck,
    hand_in_seam,
)


def kp(points, conf=0.9):
    out = [[0.0, 0.0, 0.0] for _ in range(17)]
    for index, (x, y) in points.items():
        out[index] = [float(x), float(y), conf]
    return out


class HandInSeamTest(unittest.TestCase):
    def setUp(self):
        # 门区 x 0.4~0.6（1000px 画幅 → 400~600），门缝 0.5 → 500px，门宽 200px
        self.door = door_svc.parse_roi("0.40,0.20,0.60,0.90,0.50")
        self.assertTrue(self.door.identified)

    def test_wrist_on_seam_is_hit(self):
        hit = hand_in_seam(kp({9: (505, 500)}), self.door, 1000, 800)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.wrist, 9)
        self.assertLessEqual(hit.dx_ratio, 0.05)

    def test_wrist_far_from_seam_is_not_hit(self):
        # 距门缝 60px = 30% 门宽 —— 可能是扒门，但不算"卡在缝里"
        self.assertIsNone(hand_in_seam(kp({9: (560, 500)}), self.door, 1000, 800))

    def test_wrist_outside_door_height_is_not_hit(self):
        self.assertIsNone(hand_in_seam(kp({9: (500, 80)}), self.door, 1000, 800))

    def test_unreliable_wrist_is_not_hit(self):
        self.assertIsNone(hand_in_seam(kp({9: (500, 500)}, conf=0.10), self.door, 1000, 800))

    def test_both_wrists_picks_closer(self):
        hit = hand_in_seam(kp({9: (515, 500), 10: (502, 400)}), self.door, 1000, 800)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.wrist, 10)


class HandStuckTrackerTest(unittest.TestCase):
    def test_requires_sustained_presence(self):
        tracker = HandStuckTracker(HAND_STUCK_PERSIST_SEC)
        hit = hand_in_seam(kp({9: (500, 500)}), door_svc.parse_roi("0.4,0.2,0.6,0.9,0.5"), 1000, 800)
        self.assertFalse(tracker.push(0, hit))
        self.assertFalse(tracker.push(500, hit))
        self.assertFalse(tracker.push(1000, hit))
        self.assertTrue(tracker.push(1500, hit))

    def test_gap_resets(self):
        tracker = HandStuckTracker(1.0)
        hit = hand_in_seam(kp({9: (500, 500)}), door_svc.parse_roi("0.4,0.2,0.6,0.9,0.5"), 1000, 800)
        tracker.push(0, hit)
        tracker.push(2000, hit)          # 中间断档过（没喂帧），但时间连续 → 直接成立
        tracker.push(2200, None)         # 手离开 → 清零
        self.assertFalse(tracker.push(2400, hit))


class DoorTrustTest(unittest.TestCase):
    def test_only_calibrated_door_counts(self):
        calibrated = door_svc.parse_roi("0.4,0.2,0.6,0.9,0.5")
        self.assertTrue(door_trusted_for_hand_stuck(calibrated))
        auto = door_svc.DoorRoi(0.4, 0.2, 0.6, 0.9, 0.5, door_svc.SOURCE_AUTO, 0.95)
        self.assertFalse(door_trusted_for_hand_stuck(auto))
        self.assertFalse(door_trusted_for_hand_stuck(door_svc.UNIDENTIFIED))
        self.assertFalse(door_trusted_for_hand_stuck(None))


class ApplyHandStuckEvidenceTest(unittest.TestCase):
    def _decision(self, ts, event="normal", urgency=0, trapped=False):
        return Decision(
            ts=ts,
            device_id="ELEV-01",
            trapped=trapped,
            urgency=urgency,
            location="1F",
            people_count=1,
            event_type=event,
            confidence=0.2,
            reason=["dwell=3s <= 8s"],
        )

    def test_normal_decision_is_upgraded(self):
        info = {"hand_stuck_ts": [1000, 1200, 2500]}
        out = worker.apply_hand_stuck_evidence([self._decision(1200)], info)
        self.assertTrue(out[0].trapped)
        self.assertEqual(out[0].urgency, 2)
        self.assertEqual(out[0].event_type, "trapped")
        self.assertIn("hand_stuck=true", out[0].reason)

    def test_outside_window_untouched(self):
        info = {"hand_stuck_ts": [1000]}
        decision = self._decision(9000)
        self.assertEqual(worker.apply_hand_stuck_evidence([decision], info), [decision])

    def test_existing_alert_keeps_urgency(self):
        info = {"hand_stuck_ts": [1000]}
        out = worker.apply_hand_stuck_evidence([self._decision(1000, "faint", 3, True)], info)
        self.assertEqual(out[0].urgency, 3)
        self.assertEqual(out[0].event_type, "faint")
        self.assertIn("hand_stuck=true", out[0].reason)

    def test_no_info_is_noop(self):
        decisions = [self._decision(1000)]
        self.assertEqual(worker.apply_hand_stuck_evidence(decisions, None), decisions)


if __name__ == "__main__":
    unittest.main(verbosity=2)
