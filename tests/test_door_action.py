"""贴门 + 用手扒门：必须同一人、两证同时成立。

运行：python -m unittest tests.test_door_action -v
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
from service.door_action import DoorActionTracker  # noqa: E402

DOOR = door_svc.parse_roi("0.40,0.20,0.60,0.90,0.50")
WIDTH, HEIGHT = 1000, 800
SEAM_X = 500


def feed(tracker, ts, approach=1.0, x=SEAM_X, y=400, person="p1"):
    samples = [] if x is None else [(9, float(x), float(y))]
    return tracker.push(ts, [(person, approach, samples)], DOOR, WIDTH, HEIGHT)


class DoorActionTrackerTest(unittest.TestCase):
    def test_near_only_never_triggers(self):
        tracker = DoorActionTracker()
        states = [feed(tracker, ts, x=SEAM_X) for ts in range(0, 5001, 200)]
        self.assertTrue(states[-1].near)
        self.assertFalse(any(s.hand_open for s in states))
        self.assertFalse(any(s.forced for s in states))

    def test_hand_move_without_near_does_not_trigger(self):
        tracker = DoorActionTracker()
        states = []
        for ts, x in ((0, 500), (400, 520), (800, 560), (1200, 610), (4000, 610)):
            states.append(feed(tracker, ts, approach=0.20, x=x))
        self.assertTrue(any(s.hand_open for s in states))
        self.assertFalse(any(s.forced for s in states))

    def test_near_and_outward_pull_triggers_after_near_persistence(self):
        tracker = DoorActionTracker()
        states = []
        for ts, x in ((0, 500), (400, 515), (800, 545), (1200, 590),
                      (2000, 610), (2800, 610), (3200, 610)):
            states.append(feed(tracker, ts, x=x))
        self.assertTrue(any(s.hand_open for s in states))
        hit = [s for s in states if s.forced]
        self.assertTrue(hit, "持续贴门 + 向外拉动应触发")
        self.assertFalse(states[0].forced)
        self.assertGreaterEqual(hit[-1].near_seconds, 3.0)
        self.assertIsNotNone(hit[-1].event)
        self.assertGreater(hit[-1].event.pull_px, 0)

    def test_single_frame_jump_is_not_an_action(self):
        tracker = DoorActionTracker()
        feed(tracker, 0, x=500)
        state = feed(tracker, 200, x=680)
        self.assertFalse(state.hand_open)
        self.assertFalse(state.forced)

    def test_vertical_wave_is_not_an_action(self):
        tracker = DoorActionTracker()
        states = []
        for ts, y in ((0, 350), (400, 390), (800, 430), (1200, 470), (4000, 470)):
            states.append(feed(tracker, ts, y=y))
        self.assertFalse(any(s.hand_open for s in states))

    def test_two_people_cannot_be_combined(self):
        tracker = DoorActionTracker()
        states = []
        for ts, x in ((0, 500), (400, 520), (800, 560), (1200, 610), (4000, 610)):
            # A 只是贴门但手不动；B 做拉动动作却离门远。
            state = tracker.push(
                ts,
                [
                    ("near-person", 1.0, [(9, 500.0, 400.0)]),
                    ("far-person", 0.10, [(9, float(x), 400.0)]),
                ],
                DOOR,
                WIDTH,
                HEIGHT,
            )
            states.append(state)
        self.assertFalse(any(s.forced for s in states))

    def test_unidentified_door_returns_no_evidence(self):
        tracker = DoorActionTracker()
        state = tracker.push(
            1000,
            [("p1", 1.0, [(9, 500.0, 400.0)])],
            door_svc.UNIDENTIFIED,
            WIDTH,
            HEIGHT,
        )
        self.assertFalse(state.near)
        self.assertFalse(state.hand_open)
        self.assertFalse(state.forced)

    def test_auto_door_is_not_enough_for_alarm(self):
        tracker = DoorActionTracker()
        auto = door_svc.DoorRoi(
            0.4, 0.2, 0.6, 0.9, 0.5, door_svc.SOURCE_AUTO, 0.98
        )
        states = []
        for ts, x in ((0, 500), (400, 520), (800, 560), (1200, 610), (4000, 610)):
            states.append(
                tracker.push(ts, [("p1", 1.0, [(9, float(x), 400.0)])], auto, WIDTH, HEIGHT)
            )
        self.assertFalse(any(s.hand_open for s in states))
        self.assertFalse(any(s.forced for s in states))


class DoorForcedDecisionTest(unittest.TestCase):
    def _normal(self, ts=1000):
        return Decision(
            ts=ts,
            device_id="ELEV-01",
            trapped=False,
            urgency=0,
            location="1F",
            people_count=1,
            event_type="normal",
            confidence=0.2,
            reason=["dwell=1s <= 8s"],
        )

    def test_normal_is_upgraded_to_pry(self):
        out = worker.apply_door_forced_evidence(
            [self._normal()], {"door_forced_ts": [1000, 2500]}
        )
        self.assertTrue(out[0].trapped)
        self.assertEqual(out[0].urgency, 2)
        self.assertEqual(out[0].event_type, "pry")
        self.assertIn("door_forced_open=true", out[0].reason)
        self.assertIn("hand_open_motion=true", out[0].reason)

    def test_no_timestamp_means_no_alert(self):
        decision = self._normal()
        out = worker.apply_door_forced_evidence([decision], {"door_forced_ts": []})
        self.assertEqual(out, [decision])


if __name__ == "__main__":
    unittest.main(verbosity=2)
