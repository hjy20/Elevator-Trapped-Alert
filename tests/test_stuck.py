"""门口重复动作（卡住）检测单测。

运行：python -m unittest tests.test_stuck -v
"""
import math
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import service.stuck as stuck  # noqa: E402
from common.schema import Decision  # noqa: E402

STEP_MS = 33


def _kpts(center_x, wrist_y):
    """17 个关键点：肩/髋/膝/踝按站姿排，手腕位置由参数控制。"""
    points = []
    for index in range(17):
        points.append([center_x, 300.0, 0.1])
    # 0-4 头
    points[0] = [center_x, 100.0, 0.9]
    points[1] = [center_x - 10, 95.0, 0.9]
    points[2] = [center_x + 10, 95.0, 0.9]
    points[3] = [center_x - 15, 100.0, 0.9]
    points[4] = [center_x + 15, 100.0, 0.9]
    # 5-6 肩，11-12 髋
    points[5] = [center_x - 25, 150.0, 0.95]
    points[6] = [center_x + 25, 150.0, 0.95]
    points[11] = [center_x - 20, 250.0, 0.95]
    points[12] = [center_x + 20, 250.0, 0.95]
    # 7-8 手腕（重复动作的主要信号）
    points[7] = [center_x - 20, float(wrist_y), 0.9]
    points[8] = [center_x + 20, float(wrist_y), 0.9]
    # 13-16 膝/踝
    points[13] = [center_x - 20, 320.0, 0.9]
    points[14] = [center_x + 20, 320.0, 0.9]
    points[15] = [center_x - 20, 400.0, 0.9]
    points[16] = [center_x + 20, 400.0, 0.9]
    return points


def _rows(count=120, center=lambda i: 200, wrist=lambda i: 300, door=0.7):
    rows = []
    for index in range(count):
        rows.append(
            {
                "frame": index,
                "ts": 1763300180000 + index * STEP_MS,
                "persons": [_kpts(center(index), wrist(index))],
                "fall": [0.0],
                "door": [door],
                "vision": {"door_approach": door},
            }
        )
    return rows


class StuckDetectTest(unittest.TestCase):
    def test_repeated_press_is_stuck(self):
        # 每 8 帧一个来回（约 0.26 s 一次），持续 3 s
        rows = _rows(count=180, wrist=lambda i: 300 + 40 * math.sin(i / 4.0))
        flags = stuck.detect_stuck_rows(rows)
        self.assertTrue(any(flags))
        self.assertGreaterEqual(sum(1 for flag in flags if flag), 45)

    def test_walking_back_and_forth_is_not_stuck(self):
        # 只是来回走/踱步，人没有停在原地做同一个动作
        rows = _rows(count=180, center=lambda i: 200 + 60 * math.sin(i / 6.0))
        self.assertFalse(any(stuck.detect_stuck_rows(rows)))

    def test_straight_walk_is_not_stuck(self):
        rows = _rows(count=180, center=lambda i: 150 + i * 2)
        self.assertFalse(any(stuck.detect_stuck_rows(rows)))

    def test_standing_still_is_not_stuck(self):
        rows = _rows(count=180)
        self.assertFalse(any(stuck.detect_stuck_rows(rows)))

    def test_away_from_door_is_not_stuck(self):
        rows = _rows(count=180, wrist=lambda i: 300 + 40 * math.sin(i / 4.0), door=0.1)
        self.assertFalse(any(stuck.detect_stuck_rows(rows)))

    def test_short_oscillation_is_not_stuck(self):
        rows = _rows(count=20, wrist=lambda i: 300 + 40 * math.sin(i / 4.0))
        self.assertFalse(any(stuck.detect_stuck_rows(rows)))

    def test_read_missing_file(self):
        self.assertEqual(stuck.detect_stuck_file(ROOT / "no_such_file.jsonl"), [])

    def test_read_bad_lines_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "source_kpts.jsonl"
            path.write_text('{"ts": 1, "persons": []}\nnot-json\n', encoding="utf-8")
            self.assertEqual(len(stuck.read_rows(path)), 1)


def _decision(index, trapped=False):
    return Decision(
        ts=1763300180000 + index * STEP_MS,
        device_id="ELEV-3F-001",
        trapped=trapped,
        urgency=2 if trapped else 0,
        location="3F",
        people_count=1,
        event_type="trapped" if trapped else "normal",
        confidence=0.4,
        reason=["dwell=1s <= 8s"],
    )


class MarkStuckTest(unittest.TestCase):
    def test_marks_run_as_trapped_and_one_edge(self):
        decisions = [_decision(index) for index in range(120)]
        flags = [40 <= index < 110 for index in range(120)]
        marked = stuck.mark_stuck(decisions, flags)
        self.assertTrue(marked[40].trapped)
        self.assertEqual(marked[40].event_type, "trapped")
        self.assertEqual(marked[40].urgency, 2)
        self.assertIn("door_repeat=", marked[40].reason[-1])
        self.assertFalse(marked[39].trapped)
        self.assertFalse(marked[110].trapped)
        edges = stuck.mark_stuck(decisions, flags)
        rising = 0
        previous = False
        for item in edges:
            active = item.trapped or item.event_type == "faint"
            if active and not previous:
                rising += 1
            previous = active
        self.assertEqual(rising, 1)

    def test_keeps_faint(self):
        decisions = [_decision(index) for index in range(120)]
        decisions[60] = Decision(
            ts=decisions[60].ts,
            device_id="ELEV-3F-001",
            trapped=True,
            urgency=2,
            location="3F",
            people_count=1,
            event_type="faint",
            confidence=0.9,
            reason=["fall=0.9"],
        )
        flags = [40 <= index < 110 for index in range(120)]
        marked = stuck.mark_stuck(decisions, flags)
        self.assertEqual(marked[60].event_type, "faint")
        self.assertEqual(marked[60].reason, ["fall=0.9"])

    def test_length_mismatch_is_noop(self):
        decisions = [_decision(index) for index in range(10)]
        self.assertEqual(len(stuck.mark_stuck(decisions, [True])), 10)


if __name__ == "__main__":
    unittest.main()