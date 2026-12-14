"""上传链路 · 按钮面板共识与「够不到按钮」证据、形状倒地证据。

运行：python -m unittest tests.test_upload_button -v
"""
import pathlib
import sys
import unittest

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import service.button as button_svc  # noqa: E402
import service.upload_worker as worker  # noqa: E402
from common.schema import Decision, VisionOut  # noqa: E402
from service.upload_features import _apply_lying_evidence  # noqa: E402


class PanelConsensusTest(unittest.TestCase):
    def test_needs_repeated_hits(self):
        consensus = button_svc.PanelConsensus(window=10, min_hits=3)
        panel = button_svc.ButtonPanel(0.6, 0.2, 0.7, 0.5, 0.8, "auto")
        self.assertIsNone(consensus.add([panel]))
        self.assertIsNone(consensus.add([panel]))
        stable = consensus.add([panel])
        self.assertIsNotNone(stable)
        self.assertAlmostEqual(stable.x1, 0.6, places=3)
        self.assertAlmostEqual(stable.confidence, 0.8, places=3)

    def test_blank_frame_has_no_panel(self):
        frame = np.full((480, 640, 3), 128, dtype=np.uint8)
        self.assertEqual(button_svc.detect_panels(frame, None, limit=3), [])
        self.assertIsNone(button_svc.detect_panel(frame, None))


class ApplyButtonEvidenceTest(unittest.TestCase):
    def _decision(self, ts, event, trapped):
        return Decision(
            ts=ts,
            device_id="ELEV-01",
            trapped=trapped,
            urgency=3 if event == "faint" else 2,
            location="1F",
            people_count=1,
            event_type=event,
            confidence=0.5,
            reason=["dwell=9s > 8s"],
        )

    def test_tags_faint_and_trapped_only(self):
        info = {"box": [0.6, 0.2, 0.7, 0.5], "source": "auto", "unreach_ts": [9500]}
        decisions = [
            self._decision(9500, "faint", True),
            self._decision(12000, "faint", True),
            self._decision(9500, "trapped", True),
            self._decision(9500, "normal", False),
        ]
        out = worker.apply_button_evidence(decisions, info, tolerance_ms=300)
        self.assertIn("button_unreachable=true", out[0].reason)
        self.assertIn("fall=true", out[0].reason)
        self.assertNotIn("button_unreachable=true", out[1].reason)
        self.assertIn("button_unreachable=true", out[2].reason)
        self.assertIn("fall=false", out[2].reason)
        self.assertEqual(out[3], decisions[3])

    def test_no_info_keeps_decisions(self):
        decisions = [self._decision(9500, "faint", True)]
        self.assertEqual(worker.apply_button_evidence(decisions, None), decisions)
        self.assertEqual(
            worker.apply_button_evidence(decisions, {"unreach_ts": []}), decisions
        )


class ShapeLyingEvidenceTest(unittest.TestCase):
    def _rows(self, count=40, step=200):
        return [
            VisionOut(
                ts=index * step,
                person_count=1,
                fall_prob=0.0,
                door_approach=0.0,
                crowded=0.1,
                keypoints_ok=False,
            )
            for index in range(count)
        ]

    def test_shape_evidence_raises_fall_and_keypoints_ok(self):
        rows = self._rows()
        shape_ts = [800, 1000, 1200]
        out = _apply_lying_evidence(rows, [], [], shape_ts)
        # 2 s 窗口里攒到 2 次形状证据才开始抬（ts=1000 起）
        window = [row for row in out if 1000 <= row.ts <= 1400]
        self.assertTrue(window)
        self.assertTrue(all(row.fall_prob >= 0.80 for row in window))
        self.assertTrue(all(row.keypoints_ok for row in window))
        # 证据只往后生效，不提前
        self.assertEqual([row.fall_prob for row in out if row.ts < 1000], [0.0] * 5)

    def test_no_evidence_changes_nothing(self):
        rows = self._rows(5)
        out = _apply_lying_evidence(rows, [], [], [])
        self.assertEqual(out, rows)


class PostureEvidenceTest(unittest.TestCase):
    def _decision(self, event="trapped", urgency=2, trapped=True):
        return Decision(
            ts=1000,
            device_id="ELEV-01",
            trapped=trapped,
            urgency=urgency,
            location="1F",
            people_count=1,
            event_type=event,
            confidence=0.4,
            reason=["dwell=9s > 8s"],
        )

    def test_crouch_is_written_into_reason(self):
        info = {"posture_counts": {"crouch": 40, "upright": 12}}
        out = worker.apply_posture_evidence([self._decision()], info)
        self.assertIn("posture=crouch", out[0].reason)

    def test_normal_decision_untouched(self):
        info = {"posture_counts": {"crouch": 40}}
        decision = self._decision("normal", 0, False)
        self.assertEqual(worker.apply_posture_evidence([decision], info), [decision])

    def test_upright_dominant_adds_nothing(self):
        info = {"posture_counts": {"upright": 60, "crouch": 2}}
        decision = self._decision()
        self.assertEqual(worker.apply_posture_evidence([decision], info), [decision])


if __name__ == "__main__":
    unittest.main(verbosity=2)
