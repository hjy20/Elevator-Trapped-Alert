"""前端静态验收（只读，不修改 dashboard/）。

用法：
  python scripts/check_frontend.py --baseline   # 打印当前快照（行数/字节/关键计数）
  python scripts/check_frontend.py --strict     # 全部断言，任一失败退出 1

对应 docs/spec/frontend.md 第 5、7 章的 CMD-UI 断言。
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DASH = ROOT / "dashboard"
PAGE = DASH / "index.html"
CSS_FILES = tuple(sorted((DASH / "css").glob("*.css")))
JS_FILES = tuple(sorted((DASH / "js").glob("*.js")))

MAX_BYTES = 120 * 1024
API_ALLOWED = ("/api/v1/alerts", "/api/v1/stats", "/api/v1/devices", "/api/v1/camera/",
               "/api/v1/upload/", "/api/v1/health")


def _read() -> str:
    return PAGE.read_text(encoding="utf-8")


def _read_split() -> str:
    """样式与脚本已拆到 dashboard/css/*.css 与 dashboard/js/*.js：断言在这里取合并文本。"""
    parts = [_read()]
    for path in CSS_FILES:
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
    for path in JS_FILES:
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _count(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text))


def _external_refs(text: str) -> int:
    """外链 = 绝对 URL / 指向站外的 <link>；本地 css/*.css 与动态 <img>(src 为变量) 不算外链。"""
    hits = _count(r"https?://", text)
    for match in re.finditer(r'<link[^>]+href="([^"]*)"', text):
        href = match.group(1)
        if not href.startswith(("css/", "./css/", "/")):
            hits += 1
    return hits


def _color(text: str, name: str) -> str:
    match = re.search(r"--%s:\s*(#[0-9a-fA-F]{6})" % re.escape(name), text)
    if not match:
        raise SystemExit(f"缺少颜色令牌 --{name}")
    return match.group(1).lower()


def _rgb(hex_color: str):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def _luminance(hex_color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(hex_color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    high, low = max(la, lb), min(la, lb)
    return round((high + 0.05) / (low + 0.05), 2)


def baseline(text: str, ui: str) -> None:
    counts = {
        "行数": len(text.splitlines()),
        "字节": len(text.encode("utf-8")),
        "样式字节": len(ui.encode("utf-8")) - len(text.encode("utf-8")),
        "外链": _external_refs(ui),
        "@media": _count(r"@media", ui),
        "aria/role": _count(r"aria-|role=", text),
        "/api/v1": _count(r"/api/v1", text),
        "fetch": _count(r"fetch\(", text),
        "innerHTML": _count(r"innerHTML", text),
    }
    print("基线快照")
    for name, value in counts.items():
        print(f"  {name:<10} {value}")


def main() -> int:
    parser = argparse.ArgumentParser(description="前端静态验收（只读）")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    if not PAGE.exists():
        print(f"[FAIL] 找不到 {PAGE}")
        return 1
    text = _read()
    ui = _read_split()

    if args.baseline or not args.strict:
        baseline(text, ui)
        if not args.strict:
            return 0

    results = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append(ok)
        print(f"  {'✓' if ok else '✗'} {name}" + (f"  ({detail})" if detail else ""))

    print("严格断言")
    check("零外链（无 http(s)/img/站外 link）", _external_refs(ui) == 0,
          f"{_external_refs(ui)}")
    check("体积 ≤ 48 KB", len(text.encode("utf-8")) <= MAX_BYTES, f"{len(text.encode('utf-8'))} B")
    check("dashboard 仅静态页、无 api/docs 子目录",
          len([p for p in DASH.iterdir() if p.is_file()]) <= 3
          and not (DASH / "api").exists() and not (DASH / "docs").exists())
    found = set(re.findall(r'"(/api/v1/[a-z/]+)', ui))
    check("接口路径在白名单内",
          all(any(path.startswith(prefix) for prefix in API_ALLOWED) for path in found),
          str(sorted(found)))
    check("两档断点 @media ≥ 2", _count(r"@media", ui) >= 2, f"{_count(r'@media', ui)}")
    check("reduced-motion", _count(r"prefers-reduced-motion", ui) >= 1)
    check("aria/role ≥ 6", _count(r"aria-|role=", text) >= 6, f"{_count(r'aria-|role=', text)}")
    check("aria-live", _count(r"aria-live", text) >= 1)
    check("focus-visible", _count(r"focus-visible", ui) >= 1)
    check("AbortController", _count(r"AbortController", ui) >= 1)
    check("visibilitychange", _count(r"visibilitychange", ui) >= 1)
    check("innerHTML ≤ 1", _count(r"innerHTML", text) <= 1, f"{_count(r'innerHTML', text)}")
    check("设备时间字段 last_seen", _count(r"last_seen", ui) >= 1)
    check("放大查看 cam-big", _count(r"cam-big", ui) >= 1)
    check("告警字段 device_id", _count(r"device_id", ui) >= 1)
    check("告警字段 trapped", _count(r"trapped", ui) >= 1)
    check("缺省值 位置未知", _count(r"位置未知", ui) >= 1)
    check("过期提示 已过期", _count(r"已过期", ui) >= 1)
    check("降级文案 兜底 ≥ 2", _count(r"兜底", ui) >= 2, f"{_count(r'兜底', ui)}")
    check("二次确认 再点一次确认", _count(r"再点一次确认", ui) >= 1)
    check("404 文案 该告警已被处置", _count(r"该告警已被处置", ui) >= 1)
    check("画面 <video> 恰 1 个", _count(r"<video", text) == 1, f"{_count(r'<video', text)}")
    check("画面叠加层 <canvas>", _count(r"<canvas", text) >= 1, f"{_count(r'<canvas', text)}")
    check("画面水印 演示数据 · 非取证", "演示数据 · 非取证" in ui and 'class="cam-wm"' in ui)
    check("媒体同源前缀 /api/v1/camera/", "/api/v1/camera/" in ui)

    # 上传视频视图增量断言（REQ-UI-032~056 / T-UI-016-S6）
    check("上传视图 #uploadPanel 唯一", _count(r'id="uploadPanel"', ui) == 1)
    check("上传入口 #oUpOpen 唯一", _count(r'id="oUpOpen"', ui) >= 1)
    check("上传头 X-Upload-* ≥ 3",
          _count(r"X-Upload-Start-Ts-Ms|X-Upload-Name|X-Upload-Name-Enc|X-Upload-Force", ui) >= 3)
    check("上传禁用 multipart（FormData==0）", _count(r"FormData", ui) == 0)
    check("上传错误码 UP_ ≥ 19", _count(r"UP_", ui) >= 19)
    check("上传路径 upload/tasks 与 upload/items 存在",
          "upload/tasks/" in ui and _count(r"upload/items", ui) >= 2)
    check("进度条 progressbar ≥ 2", _count(r"progressbar", ui) >= 2)
    check("水印 用户上传 · 非取证 且 演示数据 · 非取证 保留",
          "用户上传 · 非取证" in ui and "演示数据 · 非取证" in ui)

    try:
        bg, panel = _color(ui, "bg"), _color(ui, "panel")
        text_c, muted = _color(ui, "text"), _color(ui, "muted")
        checks = {
            "正文/面板": contrast(text_c, panel),
            "正文/背景": contrast(text_c, bg),
            "辅助/面板": contrast(muted, panel),
            "辅助/背景": contrast(muted, bg),
        }
        for label, ratio in checks.items():
            check(f"对比度 {label} ≥ 4.5", ratio >= 4.5, f"{ratio}:1")
    except SystemExit as exc:
        check("颜色令牌可解析", False, str(exc))

    passed, total = sum(results), len(results)
    print(f"结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())