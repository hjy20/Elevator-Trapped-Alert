"""人脸表情分析：YuNet 检测 + ViT 表情分类（CPU 可跑，随上传件离线跑）。

设计取舍：
- 只在采样帧上跑（与姿态同一条 5 Hz 节奏），不追 30 fps；
- 检出人脸才分类，没脸就跳过——电梯里多数时间看不到正脸，硬凑没有意义；
- 输出「这张脸属于什么表情 + 概率」，看板只展示分布，不做个体身份画像；
- 权重缺失时 `available()` 返回 False，整条链路自动跳过，不影响上传判决。
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

FACE_MODEL = "models/face_detection_yunet_2023mar.onnx"
EMOTION_MODEL = "models/emotion_vit_int8.onnx"
FACES_NAME = "faces.json"

# ViT 表情头的固定顺序（见模型的 config.json id2label）
EMOTIONS: Tuple[str, ...] = (
    "Anger", "Disgust", "Fear", "Happiness", "Neutral", "Sadness", "Surprise",
)
EMOTION_ZH = {
    "Anger": "愤怒",
    "Disgust": "厌恶",
    "Fear": "害怕",
    "Happiness": "高兴",
    "Neutral": "中性",
    "Sadness": "难过",
    "Surprise": "惊讶",
}

FACE_MIN_PX = 40          # 人脸框最短边小于这个像素就不判——表情模型在 224 输入下需要足够细节
FACE_SCORE = 0.60
EMOTION_MIN_PROB = 0.40   # 最高概率低于这个值记「不确定」，不硬贴标签


def base_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def available(base: Optional[Path] = None) -> bool:
    root = Path(base) if base is not None else base_dir()
    return all((root / name).is_file() for name in (FACE_MODEL, EMOTION_MODEL))


@dataclass
class FaceHit:
    box: List[int]          # x, y, w, h（源视频像素）
    score: float
    emotion: str            # 英文键（EMOTIONS 之一）或 "Uncertain"
    emotion_zh: str
    prob: float

    def as_public(self) -> Dict[str, Any]:
        return {
            "box": [int(v) for v in self.box],
            "score": round(float(self.score), 3),
            "emotion": self.emotion,
            "emotion_zh": self.emotion_zh,
            "prob": round(float(self.prob), 3),
        }


class FaceAnalyzer:
    """懒加载两个人脸模型；单进程内复用。"""

    def __init__(self, base: Optional[Path] = None) -> None:
        self.root = Path(base) if base is not None else base_dir()
        self._detector: Any = None
        self._session: Any = None
        self._input = ""
        self._size: Tuple[int, int] = (0, 0)

    def _ensure(self, width: int, height: int) -> bool:
        if not available(self.root):
            return False
        try:
            import cv2
            import onnxruntime as ort
        except Exception:  # noqa: BLE001 - 缺依赖就整体跳过
            return False
        if self._detector is None:
            self._detector = cv2.FaceDetectorYN.create(
                str(self.root / FACE_MODEL), "", (int(width), int(height)),
                FACE_SCORE, 0.3, 500,
            )
            self._size = (int(width), int(height))
        elif self._size != (int(width), int(height)):
            self._detector.setInputSize((int(width), int(height)))
            self._size = (int(width), int(height))
        if self._session is None:
            self._session = ort.InferenceSession(
                str(self.root / EMOTION_MODEL), providers=["CPUExecutionProvider"]
            )
            self._input = self._session.get_inputs()[0].name
        return True

    def analyze(self, image: Any) -> List[FaceHit]:
        """一帧里的人脸 + 表情；没有脸返回空列表。"""
        import cv2
        import numpy as np

        h, w = image.shape[:2]
        if not self._ensure(w, h):
            return []
        try:
            _n, faces = self._detector.detect(image)
        except Exception:  # noqa: BLE001 - 单帧检测失败不影响整段
            return []
        if faces is None:
            return []
        hits: List[FaceHit] = []
        for face in faces:
            x, y, fw, fh = (float(v) for v in face[:4])
            score = float(face[-1])
            if min(fw, fh) < FACE_MIN_PX:
                continue
            x1, y1 = max(0, int(x)), max(0, int(y))
            x2, y2 = min(w, int(x + fw)), min(h, int(y + fh))
            if x2 - x1 < 8 or y2 - y1 < 8:
                continue
            emotion, prob = self._classify(image[y1:y2, x1:x2])
            hits.append(
                FaceHit(
                    box=[x1, y1, x2 - x1, y2 - y1],
                    score=score,
                    emotion=emotion,
                    emotion_zh=EMOTION_ZH.get(emotion, "不确定"),
                    prob=prob,
                )
            )
        return hits

    def _classify(self, crop: Any) -> Tuple[str, float]:
        import cv2
        import numpy as np

        rgb = cv2.cvtColor(cv2.resize(crop, (224, 224)), cv2.COLOR_BGR2RGB)
        blob = rgb.astype(np.float32) / 255.0
        blob = (blob - 0.5) / 0.5
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        logits = self._session.run(None, {self._input: blob})[0][0]
        probs = np.exp(logits - logits.max())
        probs = probs / probs.sum()
        index = int(probs.argmax())
        prob = float(probs[index])
        name = EMOTIONS[index] if index < len(EMOTIONS) else "Uncertain"
        if prob < EMOTION_MIN_PROB:
            return "Uncertain", prob
        return name, prob


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把逐帧结果压成看板要的一句话：哪种表情最多、占比多少。"""
    counts: Dict[str, int] = {}
    faces = 0
    frames_with_face = 0
    for row in rows:
        hits = row.get("faces") or []
        if hits:
            frames_with_face += 1
        for hit in hits:
            key = str(hit.get("emotion_zh") or "不确定")
            counts[key] = counts.get(key, 0) + 1
            faces += 1
    ordered = sorted(counts.items(), key=lambda item: -item[1])
    top = ordered[0][0] if ordered else ""
    top_ratio = (ordered[0][1] / faces) if ordered and faces else 0.0
    return {
        "frames": len(rows),
        "frames_with_face": frames_with_face,
        "faces": faces,
        "emotions": dict(ordered),
        "top": top,
        "top_ratio": round(float(top_ratio), 3),
    }


def analyze_video(
    video_path: Path,
    start_ts_ms: int,
    fps: float,
    step_frames: int = 6,
    max_frames: int = 300,
    deadline: Optional[float] = None,
    analyzer: Optional[FaceAnalyzer] = None,
) -> Dict[str, Any]:
    """抽样跑完整段视频，返回 {rows, summary}（rows 每行一帧，只有检出脸的帧才有内容）。"""
    import cv2

    engine = analyzer or FaceAnalyzer()
    rows: List[Dict[str, Any]] = []
    step = max(1, int(step_frames))
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        return {"rows": [], "summary": summarize([])}
    index = 0
    sampled = 0
    try:
        while sampled < int(max_frames):
            if deadline is not None and time.monotonic() > float(deadline):
                log.info("face_analyze_deadline frames=%d", sampled)
                break
            ok, image = capture.read()
            if not ok or image is None:
                break
            if index % step == 0:
                hits = engine.analyze(image)
                if hits:
                    rows.append(
                        {
                            "frame": index,
                            "ts": int(start_ts_ms) + int(round(index * 1000.0 / max(fps, 1e-6))),
                            "faces": [hit.as_public() for hit in hits],
                        }
                    )
                sampled += 1
            index += 1
    finally:
        capture.release()
    return {"rows": rows, "summary": summarize(rows)}


def load_faces(directory: Path) -> Optional[Dict[str, Any]]:
    path = Path(directory) / FACES_NAME
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload
