"""视频读入 + 姿态来源（YOLO-Pose / ONNX / 合成关键点）。

一个视频永远走同一条流水线：

    视频文件 -> VideoReader（解码、缩放、算时间戳）
             -> PoseBackend（出一帧的 17 关键点）
             -> iter_frames()（带跳帧复用）
             -> rules.VisionEngine（出 VisionOut）

三种后端只在"关键点从哪来"这一点上不同：

* ``yolo``      —— 生产路径。ultralytics 加载 YOLO-Pose 权重（默认 ``yolov8n-pose.pt``，
                   仓库未随附，装了 ultralytics 才会自动下载），CPU 推理。
* ``onnx``      —— 同一系列权重的 ONNX 版本（仓库实际随附 ``models/yolo11n-pose.onnx``），
                   onnxruntime 推理（昇腾 / 无 torch 环境）。
* ``synthetic`` —— 离线兜底。读 ``<case>_kpts.jsonl`` 里的关键点轨迹，
                   用于没有实拍素材时把 A→B→C 全链路先跑通（见 DATA_DICT.md 的诚实声明）。

``auto`` 的判定顺序：有 sidecar（合成轨迹）先用它 -> models/ 下有可用的 ``*pose*.onnx``
（配置名与实际文件名不一致时自动回退）-> 有 ultralytics -> 报错并列出尝试过的路径。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

from .config import MODEL_DIR, VisionConfig, pose_session_options, resolve_path
from .geometry import Person

__all__ = [
    "Frame",
    "VideoReader",
    "PoseBackend",
    "YoloPoseBackend",
    "OnnxPoseBackend",
    "SyntheticBackend",
    "make_backend",
    "iter_frames",
    "onnx_candidates",
    "resolve_onnx_weight",
    "sidecar_path",
    "meta_path",
    "video_info",
]


# ---------------------------------------------------------------------------
# 帧结构
# ---------------------------------------------------------------------------


@dataclass
class Frame:
    """一帧：画面 + 这一帧的关键点 + 时间戳。"""

    index: int
    ts: int
    image: Optional[np.ndarray]
    persons: List[Person] = field(default_factory=list)
    backend: str = "unknown"
    infer_ms: float = 0.0
    reused: bool = False

    @property
    def has_image(self) -> bool:
        return self.image is not None


def sidecar_path(video_path: Path) -> Path:
    """合成关键点轨迹：``demo_faint.mp4`` -> ``demo_faint_kpts.jsonl``。"""
    return video_path.with_name(f"{video_path.stem}_kpts.jsonl")


def meta_path(video_path: Path) -> Path:
    return video_path.with_name(f"{video_path.stem}_meta.json")


# ---------------------------------------------------------------------------
# 视频读入
# ---------------------------------------------------------------------------


class VideoReader:
    """OpenCV 解码 + 帧率/时间基准处理。"""

    def __init__(
        self,
        video_path: "str | Path",
        *,
        max_side: Optional[int] = None,
        base_ts: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> None:
        import cv2  # 局部导入：只在真的要读视频时才需要 opencv

        self.cv2 = cv2
        self.path = resolve_path(video_path)
        if not self.path.exists():
            raise FileNotFoundError(f"找不到视频：{self.path}")
        self.capture = cv2.VideoCapture(str(self.path))
        if not self.capture.isOpened():
            raise RuntimeError(f"无法打开视频（编码器缺失？）：{self.path}")

        self.fps = float(self.capture.get(cv2.CAP_PROP_FPS) or 25.0)
        if not (1.0 <= self.fps <= 240.0):
            self.fps = 25.0
        self.raw_width = int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.raw_height = int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        self.frame_count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.max_side = max_side
        self.limit = limit
        self.base_ts = int(base_ts) if base_ts else self._infer_base_ts()

    # -- 元数据 ------------------------------------------------------------
    def _infer_base_ts(self) -> int:
        candidate = meta_path(self.path)
        if candidate.exists():
            try:
                with candidate.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                for key in ("start_ts_ms", "start_ts", "ts"):
                    if key in payload and payload[key]:
                        return int(payload[key])
            except (json.JSONDecodeError, OSError, TypeError, ValueError):
                pass
        # 没有元数据就锚到当前秒；离线批处理时同一段数据的 ts 是等差递增的
        return int(time.time() * 1000 // 1000) * 1000

    @property
    def size(self) -> Tuple[int, int]:
        return (self.raw_width, self.raw_height)

    def ts_of(self, index: int) -> int:
        return int(self.base_ts + round(index * 1000.0 / self.fps))

    # -- 读取 --------------------------------------------------------------
    def frames(self) -> Iterator[Tuple[int, np.ndarray]]:
        index = 0
        cv2 = self.cv2
        while True:
            ok, frame = self.capture.read()
            if not ok:
                break
            if self.max_side and max(frame.shape[:2]) > self.max_side:
                scale = self.max_side / float(max(frame.shape[:2]))
                frame = cv2.resize(
                    frame,
                    (int(round(frame.shape[1] * scale)), int(round(frame.shape[0] * scale))),
                    interpolation=cv2.INTER_AREA,
                )
            yield index, frame
            index += 1
            if self.limit is not None and index >= self.limit:
                break

    def close(self) -> None:
        try:
            self.capture.release()
        except Exception:
            pass

    def __enter__(self) -> "VideoReader":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def video_info(video_path: "str | Path") -> Dict[str, Any]:
    """不打开画面的轻量元数据（写 DATA_DICT 与回归报告要用）。"""
    with VideoReader(video_path) as reader:
        info = {
            "path": str(reader.path),
            "fps": round(reader.fps, 3),
            "width": reader.raw_width,
            "height": reader.raw_height,
            "frames": reader.frame_count,
            "duration_sec": round(reader.frame_count / reader.fps, 2) if reader.frame_count else None,
            "base_ts": reader.base_ts,
        }
        # 修复：VideoReader 的 __init__ 已打开文件，frame_count 可能为 0，用实际解码兜底
        if not info["frames"]:
            count = 0
            for _ in reader.frames():
                count += 1
            info["frames"] = count
            info["duration_sec"] = round(count / reader.fps, 2) if reader.fps else None
    return info


# ---------------------------------------------------------------------------
# 后端基类
# ---------------------------------------------------------------------------


class PoseBackend:
    """关键点后端接口：一帧 -> 若干 Person。"""

    name = "base"
    needs_image = True

    def infer(self, image: np.ndarray) -> List[Person]:  # pragma: no cover - 接口
        raise NotImplementedError

    #: 合成后端用它直接给某一帧的关键点
    def at(self, index: int) -> List[Person]:  # pragma: no cover - 接口
        return []

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
# ultralytics YOLO-Pose
# ---------------------------------------------------------------------------


class YoloPoseBackend(PoseBackend):
    name = "yolo"

    def __init__(self, cfg: VisionConfig, weights: Optional[str] = None) -> None:
        try:
            from ultralytics import YOLO  # 延迟导入，装不上也不影响其它后端
        except ImportError as exc:  # pragma: no cover - 环境相关
            raise RuntimeError(
                "未安装 ultralytics。请执行 `pip install -r vision/requirements-a.txt`，"
                "或改用 --backend onnx / synthetic。"
            ) from exc

        weight_path = resolve_path(weights or cfg.model.weights)
        self._weight_label = str(weight_path)
        if weight_path.exists():
            self.model = YOLO(str(weight_path))
        else:
            # 交给 ultralytics 按名字自动下载到权重目录
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            self.model = YOLO(Path(weight_path.name).stem)
        self.cfg = cfg

    def infer(self, image: np.ndarray) -> List[Person]:
        model_cfg = self.cfg.model
        results = self.model.predict(
            source=image,
            imgsz=int(model_cfg.imgsz),
            conf=float(model_cfg.conf),
            iou=float(model_cfg.iou),
            max_det=int(model_cfg.max_det),
            device=model_cfg.device,
            verbose=False,
            classes=[0],  # 只要人
            # rect=False：强制方形 letterbox。ultralytics 默认 rect=True 会按长宽比
            # 裁成一个"最小矩形"（例如 480x384），而我们的 ONNX 后端固定 480x480；
            # 两边预处理不一致时，同一帧的关键点会差 5~8 px（缩放回原图后放大），
            # 会让 .pt / .onnx 的 parity 检查得出错误结论。
            rect=False,
        )
        if not results:
            return []
        result = results[0]
        if result.keypoints is None or result.boxes is None or len(result.boxes) == 0:
            return []

        kpts = result.keypoints.data.detach().cpu().numpy().astype(np.float32)  # (N,17,3)
        boxes = result.boxes.xyxy.detach().cpu().numpy().astype(np.float32)
        scores = result.boxes.conf.detach().cpu().numpy().astype(np.float32)
        return [
            Person(keypoints=kpts[i], score=float(scores[i]), bbox=boxes[i])
            for i in range(kpts.shape[0])
        ]


# ---------------------------------------------------------------------------
# ONNX Runtime
# ---------------------------------------------------------------------------


class OnnxPoseBackend(PoseBackend):
    name = "onnx"

    def __init__(self, cfg: VisionConfig, onnx_path: Optional[str] = None) -> None:
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "未安装 onnxruntime。执行 `pip install onnxruntime`，"
                "或改用 --backend synthetic。"
            ) from exc

        path = resolve_onnx_weight(cfg, onnx_path)
        providers = ["CPUExecutionProvider"]
        available = ort.get_available_providers()
        for preferred in ("AscendExecutionProvider", "CUDAExecutionProvider"):
            if preferred in available:
                providers.insert(0, preferred)
        self.session = ort.InferenceSession(
            str(path), sess_options=pose_session_options(), providers=providers
        )
        self.path = path
        self.input_name = self.session.get_inputs()[0].name
        # 权重可能是固定输入尺寸（仓库里的 yolo11n-pose.onnx 就是 640x640），
        # 这时配置里的 imgsz=480 会被 onnxruntime 直接拒绝，按模型为准。
        input_shape = self.session.get_inputs()[0].shape
        fixed = 0
        try:
            candidate = int(input_shape[2])
            if candidate > 0 and all(int(v) == candidate for v in input_shape[2:4]):
                fixed = candidate
        except (TypeError, ValueError, IndexError):
            fixed = 0
        self.fixed_size = fixed
        self.cfg = cfg
        self._providers = providers

    # -- letterbox ---------------------------------------------------------
    @staticmethod
    def _letterbox(image: np.ndarray, size: int) -> Tuple[np.ndarray, float, int, int]:
        import cv2

        h, w = image.shape[:2]
        scale = min(size / w, size / h)
        new_w, new_h = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((size, size, 3), 114, dtype=np.uint8)
        pad_x = (size - new_w) // 2
        pad_y = (size - new_h) // 2
        canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
        return canvas, scale, pad_x, pad_y

    def infer(self, image: np.ndarray) -> List[Person]:
        import cv2

        size = int(self.fixed_size or self.cfg.model.imgsz)
        canvas, scale, pad_x, pad_y = self._letterbox(image, size)
        blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        outputs = self.session.run(None, {self.input_name: blob})
        raw = np.asarray(outputs[0])
        if raw.ndim == 3:
            raw = raw[0]
        # YOLO26 的导出是端到端（NMS-free）的 (max_det, 6 + 17*3)：
        # [x1,y1,x2,y2, conf, cls] + 17×(x,y,conf)，坐标是 letterbox 像素。
        # 和 v8/v11 的 (56, 8400) 完全是两种排布，必须分开解。
        if raw.ndim == 2 and raw.shape[1] == 57:
            return self._decode_e2e(raw, scale, pad_x, pad_y, image.shape)
        if raw.shape[0] < raw.shape[1]:          # (56, N) -> (N, 56)
            raw = raw.T
        return self._decode(raw, scale, pad_x, pad_y, image.shape)

    def _to_person(
        self, box: np.ndarray, kpts: np.ndarray, score: float, scale: float,
        pad_x: int, pad_y: int, shape: Sequence[int],
    ) -> Person:
        h, w = shape[:2]
        out_box = np.asarray(box, dtype=np.float32).copy()
        out_box[[0, 2]] = (out_box[[0, 2]] - pad_x) / scale
        out_box[[1, 3]] = (out_box[[1, 3]] - pad_y) / scale
        out_box[[0, 2]] = np.clip(out_box[[0, 2]], 0, w)
        out_box[[1, 3]] = np.clip(out_box[[1, 3]], 0, h)
        person_kpts = np.asarray(kpts, dtype=np.float32).copy()
        person_kpts[:, 0] = (person_kpts[:, 0] - pad_x) / scale
        person_kpts[:, 1] = (person_kpts[:, 1] - pad_y) / scale
        return Person(keypoints=person_kpts, score=float(score), bbox=out_box)

    def _decode_e2e(
        self, preds: np.ndarray, scale: float, pad_x: int, pad_y: int,
        shape: Sequence[int],
    ) -> List[Person]:
        model_cfg = self.cfg.model
        if preds.size == 0:
            return []
        scores = preds[:, 4]
        keep = scores >= model_cfg.conf
        preds, scores = preds[keep], scores[keep]
        if preds.shape[0] == 0:
            return []
        order = np.argsort(-scores)[: int(model_cfg.max_det)]
        persons: List[Person] = []
        for i in order:
            kpts = preds[i, 6:6 + 51].reshape(17, 3)
            persons.append(
                self._to_person(preds[i, :4], kpts, scores[i], scale, pad_x, pad_y, shape)
            )
        return persons

    def _decode(self, preds: np.ndarray, scale: float, pad_x: int, pad_y: int, shape: Sequence[int]) -> List[Person]:
        import cv2

        if preds.size == 0:
            return []
        model_cfg = self.cfg.model
        scores = preds[:, 4]
        keep = scores >= model_cfg.conf
        preds, scores = preds[keep], scores[keep]
        if preds.shape[0] == 0:
            return []

        xywh = preds[:, :4]
        boxes = np.stack(
            [
                xywh[:, 0] - xywh[:, 2] / 2,
                xywh[:, 1] - xywh[:, 3] / 2,
                xywh[:, 0] + xywh[:, 2] / 2,
                xywh[:, 1] + xywh[:, 3] / 2,
            ],
            axis=1,
        )
        indices = cv2.dnn.NMSBoxes(
            boxes.tolist(), scores.tolist(), float(model_cfg.conf), float(model_cfg.iou)
        )
        if len(indices) == 0:
            return []
        indices = np.asarray(indices).reshape(-1)
        indices = indices[: int(model_cfg.max_det)]

        kpts = preds[:, 5:5 + 51].reshape(-1, 17, 3)
        persons: List[Person] = []
        for i in indices:
            persons.append(
                self._to_person(boxes[i], kpts[i], scores[i], scale, pad_x, pad_y, shape)
            )
        return persons


# ---------------------------------------------------------------------------
# 合成关键点（离线兜底）
# ---------------------------------------------------------------------------


class SyntheticBackend(PoseBackend):
    """读 `<case>_kpts.jsonl`：每行 {frame, ts, persons:[17x[x,y,conf]], scores}。"""

    name = "synthetic"
    needs_image = False

    def __init__(self, video_path: "str | Path") -> None:
        self.path = sidecar_path(resolve_path(video_path))
        if not self.path.exists():
            raise FileNotFoundError(f"找不到关键点轨迹：{self.path}")
        self._by_frame: Dict[int, Tuple[List[Person], int]] = {}
        self.backend_note = "synthetic-keypoints"
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                persons = [
                    Person(keypoints=np.asarray(k, dtype=np.float32), score=float(s))
                    for k, s in zip(payload.get("persons", []), payload.get("scores", [1.0] * len(payload.get("persons", []))))
                ]
                self._by_frame[int(payload["frame"])] = (persons, int(payload.get("ts", 0)))
        self.frames_available = len(self._by_frame)

    def at(self, index: int) -> List[Person]:
        entry = self._by_frame.get(int(index))
        return list(entry[0]) if entry else []

    def infer(self, image: np.ndarray) -> List[Person]:  # pragma: no cover - 由 at() 驱动
        return []


# ---------------------------------------------------------------------------
# 工厂
# ---------------------------------------------------------------------------


#: 仓库/历史文档里出现过的姿态 ONNX 权重名。配置名与实际文件名不一致时按顺序回退，
#: 断网答辩时没人愿意为了一个文件名去重导模型。
KNOWN_POSE_ONNX = ("yolo26s-pose.onnx", "yolo26n-pose.onnx", "yolo11n-pose.onnx", "yolov8n-pose.onnx")


def onnx_candidates(cfg: VisionConfig) -> List[Path]:
    """按优先级列出可能存在的 ONNX 权重（含配置名、已知别名、同目录任何 *pose*.onnx）。"""
    configured = resolve_path(cfg.model.onnx)
    parent = configured.parent
    names: List[Path] = [configured]
    names.extend(parent / name for name in KNOWN_POSE_ONNX)
    if parent.is_dir():
        names.extend(sorted(parent.glob("*pose*.onnx")))
    seen = set()
    unique: List[Path] = []
    for path in names:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def resolve_onnx_weight(cfg: VisionConfig, onnx_path: Optional[str] = None) -> Path:
    """定位实际可用的 ONNX 权重。

    * 显式传 ``onnx_path`` 时以它为准（找不到就报错，不悄悄换成别的模型）；
    * 否则依次尝试配置路径、已知别名、``models/*pose*.onnx``。
    """
    if onnx_path:
        expected = resolve_path(onnx_path)
        if expected.exists():
            return expected
        raise FileNotFoundError(
            f"找不到指定的 ONNX 权重 {expected}；"
            "先运行 `python vision/onnx_export.py --export`，或去掉显式路径改用配置。"
        )
    candidates = onnx_candidates(cfg)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    tried = "\n".join(f"  - {path}" for path in candidates)
    raise FileNotFoundError(
        "找不到可用的 ONNX 权重，已尝试：\n"
        f"{tried}\n"
        "先运行 `python vision/onnx_export.py --export`，或改用 --backend yolo / synthetic。"
    )


def make_backend(
    cfg: VisionConfig,
    video_path: "str | Path",
    backend: Optional[str] = None,
) -> PoseBackend:
    """按 ``--backend`` 或配置挑后端；auto 时按"能跑就先跑"的顺序回退。"""
    video = resolve_path(video_path)
    choice = (backend or cfg.model.backend or "auto").lower()

    if choice == "synthetic":
        return SyntheticBackend(video)
    if choice == "yolo":
        return YoloPoseBackend(cfg)
    if choice == "onnx":
        return OnnxPoseBackend(cfg)
    if choice != "auto":
        raise ValueError(f"未知 backend={choice!r}，可选 auto|yolo|onnx|synthetic")

    if sidecar_path(video).exists():
        return SyntheticBackend(video)

    # 关键修复：不能只看 cfg.model.onnx 这一个路径。配置里写的可能是导出名
    # （yolov8n-pose.onnx），而仓库实际带的是 yolo11n-pose.onnx。以前这里
    # 因配置名不存在直接跳过 ONNX，再落到没装的 ultralytics 上，auto 全程不可用。
    onnx_weight = next((path for path in onnx_candidates(cfg) if path.exists()), None)
    if onnx_weight is not None:
        try:
            return OnnxPoseBackend(cfg, str(onnx_weight))
        except (RuntimeError, FileNotFoundError, ImportError):
            pass

    try:
        return YoloPoseBackend(cfg)
    except Exception as exc:  # pragma: no cover - 环境相关
        searched = ", ".join(str(path) for path in onnx_candidates(cfg))
        raise RuntimeError(
            f"{video.name} 没有可用的姿态后端（{exc}）。"
            f"已尝试的 ONNX 权重：{searched}；"
            "选项：① 装 onnxruntime 用仓库自带 ONNX；② 录真实视频后装 ultralytics；"
            "③ 生成合成演示数据 `python data/scripts/build_demo_data.py --all`。"
        ) from exc


# ---------------------------------------------------------------------------
# 统一迭代器（含跳帧复用）
# ---------------------------------------------------------------------------


def iter_frames(
    video_path: "str | Path",
    cfg: VisionConfig,
    *,
    backend: Optional[PoseBackend] = None,
    limit: Optional[int] = None,
    max_side: Optional[int] = None,
    with_image: bool = True,
    progress: bool = False,
) -> Iterator[Frame]:
    """逐帧产出 ``Frame``；跳帧时中间帧复用上一次的关键点（电梯里动作慢，几乎无损）。"""
    path = resolve_path(video_path)
    backend = backend or make_backend(cfg, path)
    skip = max(1, int(cfg.runtime.frame_skip))
    reader = VideoReader(path, max_side=max_side, limit=limit, base_ts=cfg.runtime.base_ts)
    last_persons: List[Person] = []
    synthetic = isinstance(backend, SyntheticBackend)

    try:
        for index, image in reader.frames():
            ts = reader.ts_of(index)
            reused = False
            infer_ms = 0.0
            if synthetic:
                persons = backend.at(index)
            elif index % skip == 0:
                stamp = time.perf_counter()
                persons = backend.infer(image)
                infer_ms = (time.perf_counter() - stamp) * 1000.0
                last_persons = persons
            else:
                # 跳帧复用：电梯里动作慢，中间帧的关键点几乎不变。
                # 注意空场景也走复用——以前写成 "index % skip == 0 or not last_persons"，
                # 结果空轿厢里每一帧都跑模型，端到端 FPS 直接掉一半。
                persons = last_persons
                reused = True

            # 每帧都拷一份：下游会改 keypoints（缩放/平滑），不能让复用帧互相污染
            persons = [Person(keypoints=np.array(p.keypoints, copy=True), score=p.score, bbox=None if p.bbox is None else np.array(p.bbox, copy=True)) for p in persons]

            yield Frame(
                index=index,
                ts=ts,
                image=image if with_image else None,
                persons=persons,
                backend=backend.name,
                infer_ms=infer_ms,
                reused=reused,
            )
    finally:
        reader.close()
        backend.close()