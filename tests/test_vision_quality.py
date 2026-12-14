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
from vision.config import FallConfig  # noqa: E402
from vision.geometry import FallFeatures  # noqa: E402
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


class TestFallTransition(unittest.TestCase):
    """立转倒瞬态（vision/temporal.py FallFilter）。

    检测到"刚才还直立、现在躯干近水平"的瞬态时，投票窗口从姿态切换那刻
    重新计票，避免倒地前的直立帧稀释证据（否则告警延迟恒等于
    vote_ratio × window_sec ≈ 2.1s）。
    """

    def test_fall_after_standing_latches_fast(self):
        # 站 1s 后倒地：倒地后 ~0.8s（而非 ~2.1s）就应给出高概率
        engine = VisionEngine()
        outputs = feed(engine, lambda i: [lying_person()] if i >= 25 else [standing_person()], 60)
        high = [i for i, o in enumerate(outputs) if o.fall_prob >= 0.85]
        self.assertTrue(high, "真倒地最终必须锁存")
        self.assertLessEqual(high[0], 25 + 25, "倒地后 1s 内应锁存（旧逻辑需 ~2.1s）")

    def test_short_bend_does_not_latch(self):
        # 站 1s -> 横向弯腰 0.4s -> 站：视觉层不应给出 >= 0.7
        engine = VisionEngine()
        outputs = feed(engine, lambda i: [lying_person()] if 25 <= i < 35 else [standing_person()], 100)
        self.assertLess(
            max(o.fall_prob for o in outputs),
            0.7,
            "0.4s 的短弯腰不应在视觉层锁存倒地",
        )

    def test_micro_recovery_keeps_latch(self):
        # 倒地 2s -> 短暂起身 0.2s -> 继续躺：锁存应保持，概率不掉坑
        engine = VisionEngine()

        def persons(i: int):
            if i < 25 or 75 <= i < 80:
                return [standing_person()]
            return [lying_person()]

        outputs = feed(engine, persons, 120)
        self.assertGreaterEqual(
            min(o.fall_prob for o in outputs[80:95]),
            0.85,
            "倒地中的短暂起身不应清空已锁存的倒地证据",
        )

    def test_true_recovery_releases(self):
        # 倒地 1.6s -> 持续站立：滑窗迟滞解除后概率必须回落
        engine = VisionEngine()
        outputs = feed(engine, lambda i: [lying_person()] if 25 <= i < 65 else [standing_person()], 150)
        self.assertLess(outputs[-1].fall_prob, 0.7, "真起身 3.4s 后倒地概率应解除")


class TestShapeLyingEvidence(unittest.TestCase):
    """鱼眼俯视机位：躯干角判不出来时，靠"身体压扁 / 躯干被透视压短"认倒地。"""

    @staticmethod
    def _person(box, points, conf=0.9) -> Person:
        k = np.zeros((17, 3), dtype=np.float32)
        for index, (x, y) in points.items():
            k[index] = (float(x), float(y), conf)
        return Person(keypoints=k, bbox=box)

    def test_shape_latches_without_any_angle(self):
        from vision.temporal import FallFilter

        cfg = FallConfig(shape_persist_sec=0.6)
        fall_filter = FallFilter(cfg)
        features = FallFeatures(shape_lying=True, evaluable=True, suspect=True, prob=0.85)
        probs = [fall_filter.update(i * 200, features) for i in range(6)]
        self.assertAlmostEqual(max(probs), cfg.high_prob, places=3)

    def test_short_shape_does_not_latch(self):
        from vision.temporal import FallFilter

        cfg = FallConfig(shape_persist_sec=1.5)
        fall_filter = FallFilter(cfg)
        shape = FallFeatures(shape_lying=True, evaluable=True, suspect=True, prob=0.85)
        clear = FallFeatures(shape_lying=False, evaluable=True, suspect=False, prob=0.0)
        probs = [fall_filter.update(i * 200, shape if i < 2 else clear) for i in range(20)]
        self.assertLess(max(probs), 0.7, "0.4s 的形状证据不该锁存倒地")

    def test_box_shape_needs_detector_bbox(self):
        """框来自关键点外推时不能用"框很扁"当证据（关键点本来就抖）。"""
        from vision.geometry import fall_features

        points = {
            L_SHO: (100, 100), R_SHO: (120, 100),
            L_HIP: (200, 100), R_HIP: (220, 100),
        }
        derived = self._person(None, points)
        self.assertFalse(derived.bbox_external)
        self.assertFalse(fall_features(derived, FallConfig()).shape_lying)

        detected = self._person([90, 90, 120, 60], points)
        self.assertTrue(detected.bbox_external)
        self.assertTrue(fall_features(detected, FallConfig()).shape_lying)

    def test_squatting_in_corner_is_crouch_not_lying(self):
        """鱼眼俯视下"蹲在角落"：人变矮变宽但躯干竖直 → 蹲坐，不判倒地。"""
        from vision.geometry import fall_features

        person = self._person(
            [370, 430, 710, 810],
            {
                L_SHO: (480, 545), R_SHO: (430, 560),
                L_HIP: (460, 620), R_HIP: (450, 626),
                L_KNE: (600, 640), R_KNE: (470, 660),
                L_ANK: (660, 700), R_ANK: (480, 720),
            },
        )
        features = fall_features(person, FallConfig(), (1088, 816))
        self.assertFalse(features.shape_lying)
        self.assertFalse(features.suspect)
        self.assertEqual(features.posture, "crouch")
        self.assertLessEqual(features.prob, 0.35)

    def test_flat_body_detected_even_when_torso_is_vertical(self):
        """完全压平（竖向跨度≈肩宽）时，即使躯干角很小也算倒地。"""
        from vision.geometry import fall_features

        person = self._person(
            [370, 430, 710, 810],
            {
                L_SHO: (480, 545), R_SHO: (430, 560),
                L_HIP: (470, 560), R_HIP: (465, 562),
            },
        )
        features = fall_features(person, FallConfig(), (1088, 816))
        self.assertTrue(features.shape_lying)
        self.assertEqual(features.posture, "lying")
        self.assertGreaterEqual(features.prob, 0.80)

    def test_crouching_person_is_labelled_crouch(self):
        from vision.geometry import fall_features

        person = self._person(
            [90, 140, 80, 200],
            {
                L_SHO: (100, 180), R_SHO: (140, 180),
                L_HIP: (105, 320), R_HIP: (135, 320),
                L_KNE: (100, 300), R_KNE: (140, 300),
                L_ANK: (100, 335), R_ANK: (140, 335),
            },
        )
        features = fall_features(person, FallConfig(), (1000, 1000))
        self.assertFalse(features.suspect)
        self.assertTrue(features.crouch_like)
        self.assertEqual(features.posture, "crouch")


if __name__ == "__main__":
    unittest.main(verbosity=2)
