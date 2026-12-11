"""A · 视觉规则层加固的回归测试（P0）。

覆盖 issue 里点名的三处"用不可信信息下高风险结论"：

1. 关键点质量不合格的帧**不参与**倒地 / 贴门判定（旧行为会直接投票，可能误报紧急告警）；
2. 关键点质量合格时，倒地判定仍然照常生效（不能为了防误报把真倒地也压掉）；
3. 人体短时漏检（蹲下、被门框遮住）不再让「人数」瞬间掉到 0，且超时后必须失效。
"""

from __future__ import annotations

import pathlib
import sys
import unittest

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vision.geometry import (  # noqa: E402
    L_ANK,
    L_EAR,
    L_ELB,
    L_EYE,
    L_HIP,
    L_KNE,
    L_SHO,
    L_WRI,
    NOSE,
    R_ANK,
    R_EAR,
    R_ELB,
    R_EYE,
    R_HIP,
    R_KNE,
    R_SHO,
    R_WRI,
    Person,
)
from vision.rules import VisionEngine  # noqa: E402
from vision.sources import Frame  # noqa: E402

FPS_MS = 40  # 25 fps


def standing_person(x: float = 500.0, top: float = 200.0, conf: float = 0.90) -> Person:
    """一个竖直站立的完整人（17 点全可信）。"""
    k = np.zeros((17, 3), dtype=np.float32)
    k[:, 2] = conf
    k[NOSE] = (x, top + 10, conf)
    k[L_EYE] = (x - 8, top, conf)
    k[R_EYE] = (x + 8, top, conf)
    k[L_EAR] = (x - 30, top + 10, conf)
    k[R_EAR] = (x + 30, top + 10, conf)
    k[L_SHO] = (x - 30, top + 80, conf)
    k[R_SHO] = (x + 30, top + 80, conf)
    k[L_ELB] = (x - 50, top + 140, conf)
    k[R_ELB] = (x + 50, top + 140, conf)
    k[L_WRI] = (x - 60, top + 190, conf)
    k[R_WRI] = (x + 60, top + 190, conf)
    k[L_HIP] = (x - 25, top + 200, conf)
    k[R_HIP] = (x + 25, top + 200, conf)
    k[L_KNE] = (x - 25, top + 300, conf)
    k[R_KNE] = (x + 25, top + 300, conf)
    k[L_ANK] = (x - 25, top + 400, conf)
    k[R_ANK] = (x + 25, top + 400, conf)
    return Person(k)


def lying_person(x: float = 800.0, y: float = 500.0, conf: float = 0.90) -> Person:
    """一个横躺的人：躯干与竖直方向 ~90°，髋部贴地。"""
    k = np.full((17, 3), conf, dtype=np.float32)
    k[NOSE] = (x - 200, y - 10, conf)
    k[L_EYE] = (x - 190, y - 20, conf)
    k[R_EYE] = (x - 180, y - 20, conf)
    k[L_EAR] = (x - 210, y - 10, conf)
    k[R_EAR] = (x - 170, y - 10, conf)
    k[L_SHO] = (x - 160, y, conf)
    k[R_SHO] = (x - 120, y, conf)
    k[L_ELB] = (x - 100, y + 30, conf)
    k[R_ELB] = (x - 80, y + 30, conf)
    k[L_WRI] = (x - 40, y + 40, conf)
    k[R_WRI] = (x, y + 40, conf)
    k[L_HIP] = (x + 120, y, conf)
    k[R_HIP] = (x + 160, y, conf)
    k[L_KNE] = (x + 230, y, conf)
    k[R_KNE] = (x + 270, y, conf)
    k[L_ANK] = (x + 330, y, conf)
    k[R_ANK] = (x + 370, y, conf)
    return Person(k)


def low_quality_lying_person(x: float = 800.0, y: float = 500.0) -> Person:
    """横躺姿态，但只有 6 个点可信、平均置信度 0.19 —— 质量不合格。"""
    low = 0.05
    k = np.full((17, 3), low, dtype=np.float32)
    confident = {
        L_SHO: (x - 160, y, 0.45),
        R_SHO: (x - 120, y, 0.45),
        L_HIP: (x + 120, y, 0.45),
        R_HIP: (x + 160, y, 0.45),
        L_EYE: (x - 190, y - 20, 0.45),
        R_EYE: (x - 170, y - 20, 0.45),
    }
    for index, value in confident.items():
        k[index] = value
    return Person(k)


def low_quality_door_person(seam_x: float = 1130.0, y: float = 300.0) -> Person:
    """手正贴在门缝上（默认 ROI 的门缝 x=1130），但整体关键点质量不合格。"""
    low = 0.05
    k = np.full((17, 3), low, dtype=np.float32)
    confident = {
        L_SHO: (seam_x - 45, y - 50, 0.45),
        R_SHO: (seam_x + 45, y - 50, 0.45),
        L_HIP: (seam_x - 35, y + 90, 0.45),
        R_HIP: (seam_x + 35, y + 90, 0.45),
        L_WRI: (seam_x - 5, y, 0.45),
        R_WRI: (seam_x + 5, y, 0.45),
    }
    for index, value in confident.items():
        k[index] = value
    return Person(k)


def frame(index: int, ts: int, persons) -> Frame:
    return Frame(index=index, ts=ts, image=None, persons=list(persons), backend="test")


def feed(engine: VisionEngine, persons_per_frame, frames: int, start_ts: int = 1_000_000):
    out = []
    for i in range(frames):
        persons = persons_per_frame(i)
        out.append(engine.process(frame(i, start_ts + i * FPS_MS, persons)))
    return out


class TestQualityGate(unittest.TestCase):
    def test_unreliable_keypoints_do_not_vote_fall(self):
        engine = VisionEngine()
        outputs = feed(engine, lambda _i: [low_quality_lying_person()], 100)
        self.assertGreaterEqual(max(o.fall_prob for o in outputs), 0.0)
        self.assertEqual(
            max(o.fall_prob for o in outputs),
            0.0,
            "关键点质量不合格的帧不应产生倒地证据",
        )
        self.assertFalse(any(o.keypoints_ok for o in outputs))
        notes = engine.last_result.notes if engine.last_result else []
        self.assertTrue(any("quality_gated" in n for n in notes))

    def test_unreliable_keypoints_do_not_vote_door(self):
        engine = VisionEngine()
        outputs = feed(engine, lambda _i: [low_quality_door_person()], 60)
        self.assertEqual(max(o.door_approach for o in outputs), 0.0)

    def test_reliable_lying_person_still_triggers_fall(self):
        engine = VisionEngine()
        outputs = feed(engine, lambda _i: [lying_person()], 100)
        self.assertGreaterEqual(max(o.fall_prob for o in outputs), 0.85)
        self.assertTrue(any(o.keypoints_ok for o in outputs))

    def test_standing_person_does_not_trigger_fall(self):
        engine = VisionEngine()
        outputs = feed(engine, lambda _i: [standing_person()], 100)
        self.assertLess(max(o.fall_prob for o in outputs), 0.30)
        self.assertTrue(any(o.keypoints_ok for o in outputs))


class TestCountHold(unittest.TestCase):
    def test_short_dropout_keeps_previous_count(self):
        engine = VisionEngine()
        people = [standing_person(400.0), standing_person(900.0)]
        outputs = feed(engine, lambda i: people if i < 25 else [], 25 + 10)  # 1s 有人 + 0.4s 空
        self.assertTrue(all(o.person_count == 2 for o in outputs[2:]), [o.person_count for o in outputs])

    def test_dropout_expires_after_hold_sec(self):
        engine = VisionEngine()
        people = [standing_person(400.0), standing_person(900.0)]
        outputs = feed(engine, lambda i: people if i < 25 else [], 25 + 40)  # 空 1.6s
        self.assertEqual(outputs[-1].person_count, 0, "超过 hold_sec 必须归零，不能无限保持")

    def test_single_frame_dropout_already_smoothed(self):
        engine = VisionEngine()
        people = [standing_person(400.0)]
        outputs = feed(engine, lambda i: [] if i == 10 else people, 25)
        self.assertTrue(all(o.person_count == 1 for o in outputs), [o.person_count for o in outputs])


if __name__ == "__main__":
    unittest.main(verbosity=2)
