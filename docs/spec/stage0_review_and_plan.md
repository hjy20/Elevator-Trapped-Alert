# 阶段 0 · 项目审查报告与开发实施计划

> 依据：你的《电梯困人主动预警项目——总开发指令》阶段 0 要求
> 审查人：全栈开发工程师（技术负责人角色）
> 审查日期：2026-12-10
> 审查方式：完整阅读文档 + 逐文件审查仓库 + 实际运行测试（非"看代码猜结论"）
> 状态：**待你确认后进入阶段 1**

---

## 0. 执行摘要（先看这段，30 秒读懂）

用大白话说，审查结果和你指令里的假设有一个**重大出入**，必须先讲清楚：

> **你要求"从零创建项目"，但当前工作区里这个项目其实已经基本做完了。**

| 你的指令假设 | 实际情况 |
|---|---|
| 需要先建骨架、写 hello-world 告警 | 已有 22 个 API、27 个测试文件、300 个测试用例 |
| 需要 A/B/C 三个模块从零开发 | A/B/C 三个模块都已有完整实现和交接文档 |
| 需要造演示数据 | 5 段演示视频 + IMU + 关键点真值已齐备 |
| 需要从零跑通测试 | 实测 300 个测试，**299 通过，1 个因缺依赖失败** |

所以阶段 0 的核心结论不是"开始写代码"，而是：**这个任务的正确做法是先决定方向**——是"在现有成果上对齐、补缺、验收、上云"，还是"推倒重来"。推倒重来会丢掉队友 A/B 的成果且违背契约第 8.4 条（不许 AI 越界改别人的目录），**我不建议**。

同时有 **3 个必须你拍板的问题**（详见第 6 节），其中最要紧的是：**你指令里要我读的 4 份文档，工作区里只有 1 份。**

---

## 1. 文档审查

### 1.1 四份指定文档的到位情况

你的指令要求先完整阅读这 4 份文件：

| # | 指令中的路径 | 实际状态 |
|---|---|---|
| 1 | `project_docs/00_协作总览与接口契约.md` | ✅ 找到，已完整阅读（505 行，v3 合并定稿） |
| 2 | `project_docs/A_数据与感知_任务卡.md` | ❌ **工作区不存在** |
| 3 | `project_docs/B_算法与决策_任务卡.md` | ❌ **工作区不存在** |
| 4 | `project_docs/C_云服务与交付_任务卡.md` | ❌ **工作区不存在** |

工作区里**没有 `project_docs/` 这个目录**，全盘搜索 `*任务卡*.md` 也是零结果。我不会凭空编造这三份任务卡的内容，也不会去翻你的个人目录（这是你之前明确要求过的边界）。

**替代材料**：仓库里有功能等价的规格文档，我已纳入审查：

- `docs/spec/requirement.md` —— B 的 EARS 需求规格（v1.1，含 IMU/状态机/融合/降级/指标）
- `docs/spec/design.md`、`docs/spec/tasks.md` —— 设计与任务分解
- `docs/A_HANDOVER.md` —— A 给 B/C 的交接说明（含 VisionOut 用法、数据对齐方式）
- `common/demo_data/README.md` —— 5 段演示数据说明
- 你本人此前提供的 C 任务卡内容（对话历史中已有，对应云服务与交付职责）

**👉 需要你决定**：是把 3 份任务卡放进工作区让我读，还是同意我用上述替代文档作为需求依据？（第 6 节问题 1）

### 1.2 已读契约的核心要点（这是全队的"宪法"）

《00_协作总览与接口契约 v3》的关键约束，我已逐条记录：

**赛题硬要求（决定取舍的北极星）**
- 华为云部署 + 可视化 Demo；必须用码道 CodeArts；必须关联 RDS、Redis；必须云上部署
- 评审权重：**创新性 60% + 应用价值 40%**
- 初赛不要求 Demo 链接，但**要求方案是云上部署的**——云服务要真做
- 优先级：**云上 Demo（硬要求）> 视觉 > IMU**

**技术路线（已定，不再讨论）**
- 双通道融合：视觉为主 + IMU 为辅 + 云边协同
- 视觉主通道理由：IMU 不知道"轿厢里有没有人"，而人数是必填字段
- IMU 只做事件检测（10 秒窗口）不做困人判定（判据是 180 秒滞留，差 18 倍）

**L1 数据契约（🔴 锁死不改）**
- `IMUEvent`：`ts / estop / vibration / idle / window_sec`
- `VisionOut`：`ts / person_count / fall_prob / door_approach / crowded / keypoints_ok`
- `Decision`：`ts / device_id / trapped / urgency / location / people_count / event_type / confidence / reason`
- `urgency` 0-3 对应 `event_type`：0=normal / 1=estop / 2=trapped|pry / 3=faint
- `reason` 只列触发项且必须带具体数值，禁止"系统判断为困人"这类空话

**协作规则**
- 分支 `feat/a`、`feat/b`、`feat/c`，每天合并到 main，D12 功能冻结
- 不写绝对路径（用 pathlib + .env）、不用中文文件名、依赖必须锁版本
- **禁止 AI 越界改别人的目录**

### 1.3 文档之间发现的冲突与不一致

| # | 冲突点 | 说明 | 建议处理 |
|---|---|---|---|
| D1 | 你的指令要求 Python 3.10/3.11，实际仓库文档（契约 7.4）也这么写，但**本机 venv 是 Python 3.14.3** | 版本不一致，详见 4.1 | 见第 6 节问题 2 |
| D2 | 你的指令说"视觉用 YOLOv8n-Pose"，契约 7.4 写 `ultralytics 8.3.x`，但仓库实际用的是 **`yolo11n-pose.onnx`（YOLO11n）** | 模型代次不一致（YOLOv8n vs YOLO11n），但接口一致 | 答辩材料需统一口径，见 4.3 |
| D3 | 契约要求视频 1280×720/25fps/英文文件名；`demo_upload/` 里的真实演示视频是中文名 + 竖屏 | 演示素材与契约不一致 | 演示素材属"C 的展示素材"，可标注为"补充演示"，不冒充契约数据 |

---

## 2. 仓库现状审查

### 2.1 审查对象

工作区有 3 个相关目录，本次审查以**当前正在运行、与 GitHub 仓库对应的** `Elevator-Trapped-Alert/` 为准：

- `Elevator-Trapped-Alert/` ← 本次审查对象（main 分支，HEAD=`0d7e6e5`，即 GitHub 仓库主线，服务正在 18080 端口运行）
- `华为ICT比赛文件/` ← 你 earlier 让我建的 C 线副本（内容较早，非当前主线）
- `C_D1_starter/` ← 只有两份入门文档（D1_CODEARTS_PROMPTS、D1_RUNBOOK_FOR_BEGINNERS）

### 2.2 代码模块盘点（全部已实现）

| 模块 | 文件 | 行数 | 状态 |
|---|---|---|---|
| 共享契约 | `common/schema.py` | 77 | ✅ 与 L1 契约完全一致，已核对 |
| 服务入口 | `service/main.py` | 524 | ✅ 22 个 API 路由 |
| 本地库 | `service/db_local.py` | 220 | ✅ SQLite 兜底 |
| RDS 适配 | `service/db_rds.py` | 271 | ✅ 已实现 |
| 缓存 | `service/cache_memory.py` / `cache_redis.py` | 49 / 58 | ✅ 双模式 |
| 数据模型 | `service/models.py` | 54 | ✅ |
| 视觉感知 | `vision/infer.py` / `rules.py` / `visualize.py` | 280/254/351 | ✅ A 已实现 |
| 状态机 | `model/state_machine.py` | 387 | ✅ 六态状态机 |
| IMU 检测 | `model/imu_detect.py` | 230 | ✅ |
| 评估 | `model/eval.py` | 882 | ✅ 含指标、混淆矩阵、消融 |
| 前端 | `dashboard/index.html` | 2616 | ✅ JS 内联（故 `app.js` 缺失不影响运行） |
| 演示脚本 | `scripts/mock_edge.py` / `play_case.py` / `check_env.py` | 117/229/121 | ✅ |
| 依赖 | `requirements.txt` / `requirements.lock.txt` | 17/21 | ✅ 有宽松版+锁定版 |

**注**：`dashboard/app.js` 契约里列了，但实际 JS 全部内联在 `index.html` 里。这是等价实现，不算缺失功能，只是目录结构与契约字面描述略有出入。

### 2.3 API 清单（22 个，远超契约要求的 4 个基础接口）

- **契约要求的基础接口**：`GET /health`、`POST /edge/report`、`GET /alerts`、`POST /alerts/{id}/ack`、`DELETE /alerts`
- **看板增强**：`GET /stats`、`GET /devices`
- **实时画面子系统**：`camera/sources`、`camera/video`（支持 Range）、`camera/kpts`、`camera/frame`、`camera/health`、`camera/session`、`camera/live`、`camera/stream`、`camera/door`
- **上传视频链路**：`POST /upload/video`、`POST /upload/kpts/{id}`、`GET /upload/tasks/{id}`、`GET/DELETE /upload/items`、`GET /upload/items/{id}`

### 2.4 数据资产（齐全，且是真实数据不是编造）

- `common/demo_data/`：**5 段演示视频**（normal/estop/trapped/pry/faint，各 1–1.3 MB）+ 对应 `_imu.npy`（12 KB，符合 `(N,200,3)`）+ `_imu_raw.npy` + `_kpts.jsonl` 关键点真值 + meta
- `data/labels/`：5 份弱标签；`data/processed/`：5 份 GT
- `demo_upload/`：3 段补充演示视频（含中文名，属展示素材）

### 2.5 模型资产

- `models/yolo11n-pose.onnx`（12 MB）—— 真实预训练权重，CPU 可跑
- 关键点侧车（`source_kpts.jsonl`）与 ONNX 推理双路径，实测可用（上一轮已修复 TTA 坐标回映射 bug）

### 2.6 测试实测结果（关键，非推测）

```
运行命令：python -m unittest discover -s tests -p "test_*.py"
实际结果：Ran 300 tests in 4.420s → FAILED (errors=1)

唯一的失败：
  test_eval.TestArtifacts.test_confusion_matrix_written
  原因：ModuleNotFoundError: No module named 'matplotlib'
  性质：环境缺依赖，不是代码逻辑错误
```

**结论：299/300 通过，代码质量 baseline 良好。** 补装 matplotlib 即可全绿。

### 2.7 Git 状态（必须小心）

```
分支：main，HEAD = 0d7e6e5 fix(upload): 强制重跑不再覆盖在播文件
工作区：脏（有未提交改动）
  - service/upload.py、service/upload_features.py  ← 我上一轮修的两个 bug（竖屏分辨率 + TTA坐标/UI误检）
  - dashboard/index.html                            ← 我上一轮修的错误文案
  - results/ 下约 20 个文件                          ← 之前就存在的改动，非我改的
```

**风险**：直接 commit 全部会把别人/之前的 results 改动一起提交。应按文件精确提交。

### 2.8 运行环境（与契约冲突，详见 4.1）

- 本机 venv：Python **3.14.3**；系统 Python 3.13.14
- 已装：fastapi 0.166.0、uvicorn 0.56.0、pydantic 2.14.4、numpy 2.5.5、opencv-python 5.1.0.95、onnxruntime 1.32.0
- 缺失：matplotlib、scikit-learn、mysql-connector-python、redis、ultralytics、pytest
- 契约锁定版本（requirements.lock.txt）要求 Python 3.10/3.11 + 一整套精确版本，本机**几乎全部不符**

---

## 3. 需求与契约对齐分析

### 3.1 已满足的契约要求

| 契约要求 | 状态 | 证据 |
|---|---|---|
| L1 三结构字段不多不少 | ✅ | `common/schema.py` 逐字段核对一致 |
| urgency 0-3 + 5 类 event_type | ✅ | `URGENCY_EVENT_MAP` 与契约 6.4 一致 |
| reason 可解释、带数值 | ✅ | `tests/test_reason.py` 等覆盖 |
| 双模式 DB/CACHE 切换 | ✅ | `DB_MODE`/`CACHE_MODE` 环境变量 + 双实现 |
| SQLite 断网兜底 | ✅ | 实测 `/health` 返回 `db=sqlite cache=memory` |
| 2 秒轮询看板 | ✅ | `dashboard/index.html` 内联 JS |
| 服务端口 18080、单进程 | ✅ | 实测服务在跑，smoke_test 11/11 |
| 视频→VisionOut→IMU→状态机→Decision | ✅ | `tests/test_end_to_end.py`、`test_fuse.py` |
| 5 类场景回归 | ✅ | `common/demo_data/` 5 段齐全 + 对应测试 |

### 3.2 未满足 / 有偏差的要求

| # | 要求 | 偏差 | 严重度 |
|---|---|---|---|
| G1 | 你的指令：Python 3.10/3.11 | 本机 3.14.3，lock 文件按 3.10/3.11 写 | P0 |
| G2 | 你的指令：Matplotlib 等依赖可用 | 缺 matplotlib 导致 1 个测试失败 | P0（易修） |
| G3 | 华为云 RDS/Redis/ECS 真实开通 | 无法从工作区确认是否已开通；`db_rds.py`/`cache_redis.py` 代码已就绪但未实测连真云 | P0（需你确认） |
| G4 | "不得把模拟输出冒充真实模型检测" | 契约 5 类演示数据是合成素材（有 `_kpts.jsonl` 侧车），`demo_upload/` 才是真实视频；材料中需明确标注区分 | P1 |
| G5 | 视觉模型 YOLOv8n-Pose | 实际用 YOLO11n-Pose（接口一致，代次不同） | P1（口径） |
| G6 | 你的指令要求读齐 4 份任务卡 | 缺 3 份 | P0（需你提供） |

---

## 4. 技术风险与接口问题（按严重度）

### 4.1 【P0】Python 与依赖版本不一致 —— 最可能让答辩现场翻车

**大白话**：项目文档锁定的是 Python 3.10/3.11 + 一整套老版本库，但你现在这台机器装的是 Python 3.14 + 全新版本的库。新版本库内部行为可能变（比如 NumPy 2.x 对 1.x 的兼容差异），比赛当天换机器照样可能踩坑。

**具体**：
- 契约 7.4 / `requirements.lock.txt`：Python 3.10/3.11、numpy 1.26.4、opencv 4.10.0.84、onnxruntime 1.19.0、fastapi 0.115.0
- 本机：Python 3.14.3、numpy 2.5.5、opencv 5.1.0.95、onnxruntime 1.32.0、fastapi 0.166.0
- 实测后果之一：`matplotlib` 没装，导致 300 个测试里 1 个失败

**风险预演**：答辩现场如果换机器、或按 lock 文件装依赖，可能出现"在我这能跑、换机器就崩"。

**建议方案（2 选 1，需你拍板）**：
- **方案 A（推荐）**：保持 3.14 + 现有新版本环境（已实测能跑），把 `requirements.lock.txt` 更新为"实测通过版本"并在群里同步——代价是偏离契约字面要求，但契约 7.4 本身说"以 lock 为准"，同步更新 lock 是合规路径。
- **方案 B**：严格按契约装 Python 3.11 + lock 全量依赖，重建 venv——最保险但耗时，且本机未必有 3.11。

### 4.2 【P0】云服务真实性未确认

**大白话**：代码的"云模式"写好了，但到底有没有真的买华为云的 RDS、Redis、ECS，我从代码和文件里看不出来。赛题硬性要求"关联 RDS/Redis + 云上部署"，这块必须是真的，不能只靠本地 SQLite 演示。

**风险**：如果云服务没真开通，创新分（60%）和应用价值分（40%）都会受影响。

**建议**：需要你明确告诉我云资源状态，我再决定是"接真云并实测"还是"只交付部署方案文档并如实说明"（契约 12 节 L4 降级预案）。

### 4.3 【P1】模型名称口径不统一

契约和你指令都写 YOLOv8n-Pose，实际用 YOLO11n-Pose。接口一致、功能等价，但答辩材料（PPT/技术文档/MODEL_CARD）必须统一口径，否则评委问细节时答不上来。建议：以实际用的 YOLO11n-Pose 为准，在文档里说明"选用同系列更新的 n ano 模型，接口与契约一致"。

### 4.4 【P1】未提交改动与队友成果混杂

工作区 `results/` 下约 20 个文件是之前就改过的，和我这轮修的 3 个源码文件混在一起。提交时必须按文件精确 add，否则会误提交别人的中间产物。

### 4.5 【P2】"演示素材 vs 真实检测" labeling

`common/demo_data/` 是合成演示素材（带关键点侧车），`demo_upload/` 才是真实视频。按你指令第 11 条"不许把模拟输出冒充真实模型检测"，所有材料里必须标注清楚哪些是真检测、哪些是接口测试用的合成数据。

---

## 5. 开发实施计划（基于现状重新规划）

> **重要**：你原指令的阶段 1–5（骨架、算法、视觉、联调、前后端）在本仓库里**已经完成**。因此我按"验证—对齐—补缺—上云—交付"重新编排，不推倒重来。每阶段设验收门，未过不进下一阶段。

### 阶段 1：环境对齐与基线固化（对应原阶段 0–1 的收尾）

**目标**：解决 4.1 的版本冲突，让 300 个测试全绿，把环境固定下来。

**任务**：
1. 拍板方案 A 或 B（第 6 节问题 2）
2. 补装缺失依赖（至少 matplotlib；如选 B 则全量重建）
3. 重跑 `unittest discover`，目标 300/300 通过
4. 重跑 `scripts/smoke_test.py`，目标 11/11
5. 把实测通过的依赖版本固化到 lock 文件并同步

**验收**：测试 300/300 + smoke 11/11 + `/health` ok，三项实跑输出留档。

**依赖**：你拍板版本方案。

### 阶段 2：契约与文档对齐（对应原阶段 2–4 的复核）

**目标**：确认 A/B/C 三大模块的输出严格符合 L1，且材料口径一致。

**任务**：
1. 补齐/确认 3 份任务卡（第 6 节问题 1）
2. 逐字段复核 `VisionOut`/`IMUEvent`/`Decision` 实测输出（跑 `test_schema_contract.py` + 真实视频各一次）
3. 五类场景端到端实跑一次（`play_case.py` 5 个 case），记录真实 Decision
4. 统一模型口径（YOLO11n），更新 `docs/DATA_DICT.md`、`MODEL_CARD.md`
5. 标注"合成演示 vs 真实检测"

**验收**：5 类场景 Decision 全部符合契约、reason 非空带数值，测试全过。

**依赖**：阶段 1 通过。

### 阶段 3：云服务对接与部署（对应原阶段 5–6）

**目标**：把代码里的云模式接真云并实测，或按降级预案如实交付。

**任务**：
1. 确认华为云 RDS/Redis/ECS 状态（第 6 节问题 3）
2. 若已开通：配置 .env（不写死密码）、实测 `DB_MODE=rds CACHE_MODE=redis` 下告警落库/查询/去重
3. 部署 FastAPI 到 ECS + systemd 服务 + 公网访问验证
4. 断网兜底回归：切回 `sqlite+memory` 仍能演示
5. 若未开通：产出部署方案文档并如实说明（契约 L4 预案）

**验收**：云模式实测通过（或降级文档齐备）+ 离线兜底实测通过。

**依赖**：阶段 2 通过 + 云资源确认。

### 阶段 4：材料与答辩准备（对应原阶段 7）

**目标**：把已有的 README/TECH_DOC/DATA_DICT/MODEL_CARD/DEPLOY/PPT_OUTLINE/VIDEO_SCRIPT 核实为真实可用，补齐 EVAL_REPORT 的真实指标。

**任务**：
1. 核对每个文档里的数字是否来自真实测试（不许编造 FPS/准确率）
2. 补 `results/EVAL_REPORT.md`，指标取自 `model/eval.py` 真实输出
3. 按契约第 13 节确认 5 项必含材料齐全
4. 关键代码三段解读（倒地几何+状态机+RDS/Redis双模式）与代码实际一致

**验收**：材料清单逐项打勾，所有可量化指标有真实测试出处。

### 阶段 5：整体冻结与交付

**目标**：按契约 D12 冻结标准做最终回归与 git 交付。

**任务**：
1. 全量回归（300 测试 + smoke + 五场景 + 云/离线双模式）
2. 精确提交本轮改动（只 add 我改的源码文件，不碰 results 旧改动）
3. Conventional Commits 提交，必要时推送

**验收**：全绿 + 干净提交 + 交付摘要。

---

## 6. 需要你拍板的问题（阶段 0 的人工确认点）

在进入阶段 1 之前，请回答这 4 个问题：

1. **文档**：3 份任务卡不在工作区。是把它们放进工作区给我读，还是同意我用 `docs/spec/` 下的替代规格文档作为需求依据？
2. **环境**：Python 版本选 **方案 A**（保持 3.14，更新 lock 为实测版本，省时）还是 **方案 B**（严格装 3.11 + lock 原版，最保险）？
3. **云资源**：华为云 RDS / Redis / ECS **是否已经开通**？如果开了，给我连接信息的要求（走 .env，不写死密码）；如果没开，是否接受"离线兜底演示 + 部署方案文档"的降级路径？
4. **方向确认**：是否同意"在现有仓库上对齐/补缺/验收/上云"，而不是推倒重来？（我强烈建议前者——后者会丢失 A/B 的成果）

---

## 7. 阶段 0 交付清单（按你要求的八项格式）

1. **完成了哪些功能**：阶段 0 只做审查与规划，未新增功能。已完成：完整阅读契约文档、审查 3 个目录、逐文件盘点 A/B/C 模块、实测 300 个测试、核对 L1 契约字段、盘点数据/模型资产。

2. **创建/修改了哪些文件**：仅创建本报告 `docs/spec/stage0_review_and_plan.md`。**未修改任何代码**。

3. **每个核心文件负责什么**（审查结论）：
   - `common/schema.py` = L1 契约唯一来源，已核对一致
   - `service/main.py` = 22 个 API 的服务入口
   - `model/state_machine.py` = 六态困人判定核心
   - `vision/infer.py` = 视频→VisionOut
   - `dashboard/index.html` = 看板（JS 内联）
   - `common/demo_data/` = 5 段演示数据（真实资产）

4. **执行了哪些测试命令**：
   - `python -m unittest discover -s tests -p "test_*.py"`
   - `python -m scripts.smoke_test`（上一轮，11/11）
   - `curl /api/v1/health`（服务存活）

5. **实际测试结果**：300 个测试，299 通过，1 个失败（`matplotlib` 未安装，非代码错误）；服务健康 ok；smoke 11/11。

6. **哪些功能还没完成**：云模式连真云未实测；缺 3 份任务卡；lock 版本与本机不符；评测报告指标未核实为真实。

7. **当前存在什么问题**：见第 4 节——P0 三项（版本冲突、云资源未确认、任务卡缺失）、P1 两项（模型口径、未提交改动混杂）、P2 一项（素材标注）。

8. **下一阶段准备做什么**：等你回答第 6 节 4 个问题后，进入阶段 1「环境对齐与基线固化」，目标 300/300 测试全绿。

---

> **一句话结论（✅/🟡/⚠️ 标注）**
> ✅ 已验证：项目主体完成、契约一致、299/300 测试通过、服务可运行。
> 🟡 推测：云模式代码可用但未接真云实测。
> ⚠️ 待确认：任务卡缺失、Python 版本冲突、云资源状态、是否推倒重来（建议否）。
