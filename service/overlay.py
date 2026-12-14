"""检测结果叠加绘制：把检测框、17 点骨架、倒地置信度画回画面上。

看板的所有画面（回放帧 / 告警证据帧 / 实时快照）都经过这里，保证"识别结果落在人身上"，
而不是只给一个数字。绘制只用 cv2，不引入新依赖；任何异常都返回原图，绝不影响判决链路。
"""

from typing import Any, Iterable, List, Optional, Sequence, Tuple

# BGR：正常=绿，告警=红（与看板的涨跌/告警配色一致）
NORMAL_BGR = (60, 190, 60)
ALERT_BGR = (40, 40, 220)
TEXT_BGR = (245, 245, 245)
BAR_BGR = (24, 26, 32)
SKELETON_BGR = (0, 214, 255)

# COCO-17 骨架连线（左/右各一条 + 躯干 + 头）
SKELETON: Tuple[Tuple[int, int], ...] = (
    (0, 1), (0, 2), (1, 3), (2, 4),
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12),
    (11, 13), (13, 15), (12, 14), (14, 16),
)

KP_MIN_CONF = 0.30


def _as_boxes(boxes: Iterable[Sequence[float]]) -> List[List[int]]:
    out: List[List[int]] = []
    for box in boxes or []:
        try:
            x, y, w, h = (int(float(v)) for v in list(box)[:4])
        except (TypeError, ValueError):
            continue
        out.append([x, y, w, h])
    return out


def draw_detections(
    image: Any,
    boxes: Iterable[Sequence[float]],
    kpts: Optional[Iterable[Any]] = None,
    *,
    fall_prob: float = 0.0,
    alert: bool = False,
    count: Optional[int] = None,
    fall_threshold: float = 0.70,
    fall_probs: Optional[Sequence[float]] = None,
) -> Any:
    """在 `image` 的副本上画框 + 骨架 + HUD，返回新图（原图不改）。"""
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001 - 没有 cv2 就原样返回
        return image

    canvas = image.copy() if hasattr(image, "copy") else image
    try:
        height, width = canvas.shape[:2]
    except Exception:  # noqa: BLE001
        return image

    # 逐人着色：只有倒地的那个人变红，站着的人保持绿框
    probs = [float(v) for v in (fall_probs or [])]
    box_list = _as_boxes(boxes)
    kp_list = list(kpts or [])
    thickness = max(2, int(round(min(width, height) / 320.0)))
    radius = max(2, thickness)

    for i, (x, y, w, h) in enumerate(box_list):
        prob = probs[i] if i < len(probs) else float(fall_prob)
        person_alert = bool(alert) or prob >= fall_threshold
        cv2.rectangle(
            canvas, (x, y), (x + w, y + h), ALERT_BGR if person_alert else NORMAL_BGR, thickness
        )
        kp = kp_list[i] if i < len(kp_list) else None
        if kp is None:
            continue
        try:
            points = np.asarray(kp, dtype="float32").reshape(-1, 3)
        except Exception:  # noqa: BLE001
            continue
        if points.shape[0] < 17:
            continue
        for a, b in SKELETON:
            if points[a][2] >= KP_MIN_CONF and points[b][2] >= KP_MIN_CONF:
                cv2.line(
                    canvas,
                    (int(points[a][0]), int(points[a][1])),
                    (int(points[b][0]), int(points[b][1])),
                    SKELETON_BGR,
                    thickness,
                )
        for p in points:
            if p[2] >= KP_MIN_CONF:
                cv2.circle(canvas, (int(p[0]), int(p[1])), radius, (60, 240, 255), -1)

    hot = bool(alert)  # 无人时也允许调用方强制标告警
    if box_list:
        people = int(count) if count is not None else len(box_list)
        peak = max([max(0.0, float(fall_prob))] + [max(0.0, v) for v in probs])
        hot = bool(alert) or peak >= fall_threshold
        text = "persons=%d  fall=%.2f" % (people, peak)
        if hot:
            text += "  ALERT"
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = max(0.42, min(0.9, width / 1280.0 * 0.75))
        pad = max(4, thickness * 2)
        (tw, th), base = cv2.getTextSize(text, font, scale, thickness)
        top = max(2, thickness)
        cv2.rectangle(canvas, (0, 0), (tw + pad * 2, top + th + base + pad), BAR_BGR, -1)
        cv2.putText(
            canvas,
            text,
            (pad, top + th),
            font,
            scale,
            ALERT_BGR if hot else TEXT_BGR,
            max(1, thickness - 1),
            cv2.LINE_AA,
        )

    if hot:
        cv2.rectangle(canvas, (0, 0), (width - 1, height - 1), ALERT_BGR, max(4, thickness * 2))

    return canvas
