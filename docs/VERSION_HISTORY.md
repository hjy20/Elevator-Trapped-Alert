# 版本与回退（`mason` 分支）

> 目的：每次改动都能找回"之前的文件"，不靠记忆、不靠 force push。
> 所有版本都以 git tag 固化在远端，tag 指向的整棵树可直接在 GitHub **Tags** 页浏览。

## 1. 版本对照

| tag | 提交 | 内容 |
|---|---|---|
| `mason-v1-legacy` | `aad21de` | 旧版单页看板（「[C] 看板重做：主告警卡 + 三档紧急度梯度 + 冲突/重伤呈现」） |
| `mason-v2-merged` | `cb5191a` | 六页运营控制台 + main 上 25 个提交整体并入 + README 更新（本次清理前的状态） |
| `mason-v3-cleanup` | `411cc28` | 并入 A/C 侧本机已验证的修复 + 清理 IDE / 工具残留 |
| `mason-v4-screenshots` | 本提交 | README 增加六页界面预览（`docs/images/` 六张 1600×900 截图），代码零改动 |
| `mason-v5-yolo26s` | 本提交 | 姿态权重换 yolo26s-pose（回退 yolo11n）+ 输入 640 + ONNX 后端支持 yolo26 端到端输出 |
| `mason-v6-face` | 本提交 | 人脸表情（YuNet + ViT 表情分类，上传件抽样）+ AI 分析面板展示（当前版本） |

```bash
git fetch --tags
git tag -l 'mason-*'
```

## 2. v3 改了什么（一句话版）

- **视觉**：`auto` 后端按候选列表找实际 ONNX 权重（配置名 yolov8n / 实际 yolo11n 不一致也能跑）；显式路径写错则报错而不是悄悄换模型；关键点质量不合格的人不参与倒地 / 贴门判定；人数整段漏检保持 0.6 s；空场景不再每帧跑推理。
- **服务/上传**：`kpts_source` 贯通到接口与看板；TTA 放大路坐标回映射；手机竖屏上传不再被拒；录屏 UI 贴边小框不再计入人数。
- **前端检查**：`scripts/check_frontend.py` 适配拆分后的 `css/style.css` / `js/*.js`，从 30/34 变为 37/37。
- **评测**：新增 `data/scripts/eval_real_video.py`、`data/labels/real_*.json` 与 `results/real_video_eval.*`（真实 ONNX 推理，2 段素材，结果仅用于暴露问题）。
- **清理**：见下一节。

## 2.1 v4 补充（界面预览）

- 新增 `docs/images/dashboard-{overview,upload,live,alerts,analytics,devices}.png`，宽度 1600，单张 197~262 KB，合计约 1.3 MB。
- README 新增「界面预览」表格，用相对路径引用缩略图（GitHub 直接渲染），每页一句用途说明。
- 截图取自 mason 当前版本的干净演示状态：3 起告警 / 1 条待处置 / 平均响应 48 秒 / 4 台在线；实时页为仓库自带**渲染演示素材**回放，不含真实乘客人像、本机路径或 token。
- 截图脚本与原始 1920×1080 图不入库，避免仓库膨胀。

## 3. 本次删除的文件（需要时可找回）

| 文件 | 为什么删 | 找回 |
|---|---|---|
| `.idea/misc.xml`、`.idea/modules.xml`、`.idea/vcs.xml`、`.idea/workspace.xml` | JetBrains 个人 IDE 配置，`workspace.xml` 还带本机路径；`.gitignore` 已忽略 `.idea/`，本就不该入库 | `git show mason-v2-merged:.idea/workspace.xml > workspace.xml` |
| `yunMaDao.iml` | IDE 模块文件，随 `.idea/` 一起清理 | `git show mason-v2-merged:yunMaDao.iml > yunMaDao.iml` |
| `.merkle-snapshot.json` | 外部工具生成的临时哈希快照（只含 `common/schema.py`、`common/__init__.py`、`tests/test_schema_contract.py` 三个文件），无任何代码 / 文档引用 | `git show mason-v2-merged:.merkle-snapshot.json > .merkle-snapshot.json` |
| `results/vision_demo_pry_debug.json` | 无引用的调试输出（142 KB），正式产物是 `results/vision_demo_pry.json` | `git show mason-v2-merged:results/vision_demo_pry_debug.json > vision_demo_pry_debug.json` |

一次性全部找回（会把文件写回工作区，不会改动提交历史）：

```bash
git checkout mason-v2-merged -- .idea yunMaDao.iml .merkle-snapshot.json \
    results/vision_demo_pry_debug.json
```

## 4. 明确没有动的部分

- **演示口径的评测产物**：`results/metrics.*`、`results/demo_*_decision.json`、`results/timeline_*.jsonl` 等保持原样。用 `--real` 重跑会显著改变演示数字（漏报率等），属于对外口径决策，本次不擅自覆盖；需要时另行处理。
- `requirements*.txt`、`00_协作总览与接口契约.md`、`results_integration/`、`results/annotated/`、`demo_upload/`、`common/demo_data/` 均保留（分别被文档 / 测试 / 演示引用）。
- 没有改写任何历史提交，没有 force push。

## 5. 回退整份分支

```bash
# 只读查看旧版（推荐，不动当前工作区）
git worktree add ../mason-v2 mason-v2-merged

# 以旧版为准继续开发：从 tag 开新分支，或对当前分支 git revert 相应提交
git switch -c fix-from-v2 mason-v2-merged
```

> `mason` 的提交历史只追加、不改写；所有旧版本都能从 tag 或完整 SHA 找到。
