# 实时姿态判困（L1）增量需求 / 技术要点规格

> **文档性质**：本文是 `docs/spec/realtime_camera.md` 的**增量规格**，编号自成体系（`REQ-RP-*` / `T-RP-*` / `R-RP-*` / `Q-RP-*` / `DEC-RP-*`）。
> **本轮只写规格、零代码改动、零既有文档改动。** 不修改 `realtime_camera.md` 及 `docs/spec/` 下任何既有条目的一个字；对既有契约的引用一律「只读引用 + 追溯」。
> **触发背景**：用户反馈 L0（前景块人数 `person_count`）「人数/状态乱跳、判断不准」，已拍板升级 L1，上姿态/人体检测模型（可安装 `ultralytics`+`torch`+权重；实时链路无 IMU 仍封顶 U2）。

---

## 0. 阅读指南

### 0.1 目的与范围

本文定义「在既有实时链路（L0 `realtime_heuristic`）之上，**增补 L1 `realtime_pose` 特征档**」的增量需求与技术要点，回答三个问题：

1. L1 用什么模型/依赖/权重、跑在什么环境、与既有 lock 如何相处；
2. L1 需要产出哪些特征、如何几何派生、如何做到「不伪造、不跳变」；
3. L1 如何**复用既有判决链**（`StateMachine` + `SignalEstimator`）、如何**运行时探测/降级**、如何满足**性能与稳定性**红线。

**范围一句话**：只解决「单路实时画面 → 17 点姿态 → 几何派生 6 字段 → 复用既有状态机判困」这条增量；**不解决**训练、不解决 L2 动作分类、不解决录像留存、不改任何既有接口契约。

**明确不在本文档范围内**：代码实现、模型训练、数据库、部署脚本、`common/`/`results/`/`data/labels/`/`models/` 的写入动作（`models/` 权重入仓属待拍板项 `Q-RP-02`，本轮不产生）。

### 0.2 与既有文档的关系（只读引用，不改原文）

| 既有文档 / 代码 | 本文的引用方式 | 是否改原文 |
|---|---|---|
| `docs/spec/realtime_camera.md` `REQ-RT-012`（档位可探测/可声明/可拒绝） | 本文 `REQ-RP-001/009` 是对其在 **L1 细粒度**上的展开 | 否 |
| `realtime_camera.md` `REQ-RT-014`（L1 能力与上限） | 本文 `REQ-RP-006/007/008` 展开 L1 的特征与持续性 | 否 |
| `realtime_camera.md` `REQ-RT-017`（依赖运行时探测、失败降级） | 本文 `REQ-RP-009/011` 展开 | 否 |
| `realtime_camera.md` `REQ-RT-018`（权重缺失/损坏降级留痕） | 本文 `REQ-RP-009` 展开权重校验细则 | 否 |
| `realtime_camera.md` `REQ-RT-024`（无 IMU 封顶 U2） | 本文 `REQ-RP-008` 明确沿用，禁止 U3 | 否 |
| `realtime_camera.md` **4.4 档位表** | L0/L1/L2 档位定义**原样沿用**，本文不重定义 | 否 |
| `realtime_camera.md` **6.1 错误码** `RT_POSE_UNAVAILABLE`（HTTP 501） | 本文 `REQ-RP-010` 复用该错误码语义 | 否 |
| `realtime_camera.md` **9.4 未决项 `Q-RT-01`**（是否允许装 lock 内依赖 + 权重入仓） | 本文把它**细化为 `Q-RP-01~05`**，并登记为前置拍板点 | 否 |
| `realtime_camera.md` `T-RT-008`（L1 关键点接线任务，P1） | 本文是其**需求细化来源**，任务拆解不在本文 | 否 |
| `realtime_camera.md` `AMEND-RT-08`（模块顶层禁 `numpy/onnxruntime/ultralytics` 导入） | 本文 `REQ-RP-011` 沿用并**扩到 `torch`** | 否 |
| `service/realtime.py`（L0 实现）、`service/upload_features.py` `PoseFeatureBackend`/`detect_feature_mode`（L1 复用思路） | 作为**现状证据**与**可复用实现参考**，不修改 | 否 |
| `vision/infer.py`、`vision/sources.py`、`vision/config.py`、`vision/rules.py`、`vision/geometry.py`、`vision/temporal.py` | 作为「A 侧姿态后端的既有能力」引用（yolo/onnx 后端、几何/时序规则） | 否 |
| `requirements.lock.txt` / `requirements.txt` / `vision/requirements-a.txt` | 依赖事实与**冲突点**的登记依据（见 1.4） | 否 |

> **不改既有条目**：本文所有需求编号均为新增 `REQ-RP-*`；凡与既有 `REQ-RT-*` 重叠处，一律以「沿用/展开/追溯」表述，不替换、不改写。

### 0.3 编号与优先级

| 类型 | 编号 | 含义 |
|---|---|---|
| 需求 | `REQ-RP-001 ~ 014` | 14 条，含 EARS 类型、优先级、`[机器]/[需依赖+权重]/[需设备+人工]` 判据、追溯 |
| 任务 | `T-RP-001 ~ 005` | 拆解建议（本文仅列，不实现） |
| 风险 | `R-RP-01 ~ 08` | 风险登记 |
| 决策 | `DEC-RP-01 ~ 05` | 本轮已明确事项 |
| 未决 | `Q-RP-01 ~ 05` | 需拍板事项 |

优先级沿用项目口径：**P0 = 缺此项则「L1 实时判困」不成立或会违反红线**；**P1 = 影响可用性/可运维/可信度但不阻断主路径**；**P2 = 加分项，不作阻断**。

### 0.4 事实与证据口径

1. 本文**不新做设备级实测**（无 USB 摄像头 / 无权重）；凡引用现状均在仓库内可复查（给行号或文档章节）。
2. 凡「需依赖+权重」「需设备+人工」方可达的结论，一律显式标注判据类别，禁止用注入桩冒充端到端。
3. 关键现状事实（可复查）：
   - `service/realtime.py` 当前为 **L0**：`detect_feature_mode()`（`:147-160`）虽已探测 `ultralytics`+`models/yolov8n-pose.pt`，但 `_Worker._set_state()` 将 `feature_mode` 硬编码为 `FEATURE_MODE_L0`（`:219`），`_features()` 为前景减除（`:266-318`），`VisionOut(fall_prob=0.0, keypoints_ok=False)`（`:406-409`）。
   - `service/upload_features.py` 已有 **L1 复用范式**：`PoseFeatureBackend`（`:308-347`）经 `vision.infer.infer_video` 出关键点；`detect_feature_mode()`（`:110-121`）以 `ultralytics`+`models/yolov8n-pose.pt` **或** `onnxruntime`+`models/yolov8n-pose.onnx` 判定 `pose`。
   - `vision/sources.py` 已有 `YoloPoseBackend`（`:219`）、`OnnxPoseBackend`（`:278`）、`make_backend(auto)` 回退顺序「sidecar→onnx→yolo」（`:430-465`）、`iter_frames` 的跳帧复用（`:473-521`）。
   - `vision/config.py`：`ModelConfig(imgsz=480, conf=0.30, iou=0.45, max_det=12, device="cpu", kpt_conf=0.30)`；`FallConfig(angle_deg=60, window_sec=3.0, vote_ratio=0.70, hold_ratio=0.30, high_prob=0.90, hip_drop_ratio=0.50, head_below_hip=True, min_visible_kpts=6)`。
   - 判决链：`model/signals.py:77-79`（`keypoints_ok=False ⇒ fall_prob=0`）、`model/state_machine.py:248-253`（`fall_run` 以「`keypoints_ok && fall_prob>fall_thresh` 持续」累积 `fall_ms`）、`:271-276`（`trapped`）、`:144-145`（空梯复位唯一通道）、`model/reason.py:158-165`（U3 需 `trapped && keypoints_ok && imu_present && fall_persist≥3s && fall_prob>0.70`）、`model/fuse.py:145-148`（无 IMU `urgency>2 → 2` 并改写 `trapped`）。
   - 本机实测（引自 `realtime_camera.md` 1.1）：Python **3.9.12**、`cv2 5.1.0`、`ultralytics/onnxruntime` **均 MISSING**、`models/` **不存在**。
   - 依赖锁：`requirements.lock.txt:9` `ultralytics==8.3.0`、`:10` `opencv-python==4.10.0.84`、`:11` `onnxruntime==1.19.0`、`:14` `numpy==1.26.4`；**lock 未出现 `torch` 一行**。

### 0.5 本轮交付边界

| 项 | 本轮（增量规格） | 后续（实现轮） |
|---|---|---|
| 本文档 | **新建** | 按实现回填实测 |
| `docs/spec/realtime_camera.md` 等既有文档 | **零改动** | 仍零改动 |
| `service/realtime.py` | **零改动** | 增补 L1 特征分支（不删 L0） |
| `requirements*.txt`、`vision/requirements-a.txt` | **零改动**（只登记） | 仍零改动（安装以 lock 为准） |
| `models/` 权重 | **不产生**（待 `Q-RP-02` 拍板后由人工落盘） | 人工登记 sha256/许可证 |
| `scripts/` | 零改动 | 可新增 L1 自检脚本 |

---

## 1. 档位、模型与依赖

### 1.1 档位定义（沿用 4.4，不重定义）

L0/L1/L2 三档定义**原样沿用 `realtime_camera.md` 4.4**。本文只对 **L1** 补充其内部规格：

| 档位 | `feature_mode` | `keypoints_ok` | `fall_prob` | 本轮定位 |
|---|---|---|---|---|
| L0 | `realtime_heuristic` | `false` | 恒 `0.0` | 保留为**降级/回退基线**（现状实现） |
| **L1** | `realtime_pose` | `true` | 几何派生（0~1） | **本文增补目标** |
| L2 | — | — | — | 不在本期（沿用 `REQ-RT-015`） |

### 1.2 模型选型：首选 ultralytics，备选 onnxruntime

- **首选（主路径）**：`ultralytics==8.3.0` + 权重 `models/yolov8n-pose.pt`，CPU 推理。理由：`vision/sources.py:YoloPoseBackend` 已实现 `.pt` 加载与 `predict(classes=[0])` 只取人；`service/upload_features.py` 已验证同范式；`8.3.0` 正是 lock 授权版本。
- **备选（无 torch 环境 / 需要轻量部署时）**：`onnxruntime==1.19.0` + 权重 `models/yolov8n-pose.onnx`。理由：`vision/sources.py:OnnxPoseBackend` 已实现 `CPUExecutionProvider` 与 letterbox+decode；可绕开 `torch` 体积。
- **禁止**：使用 `vision/requirements-a.txt` 记录的非 lock 版本（`ultralytics==8.4.215`、`onnxruntime==1.32.0`、`numpy==2.5.5`）作为实时链路运行版本——那会与 lock（`8.3.0/1.19.0/1.26.4`）及 A/B/C 三方复现性冲突（见 1.4）。

### 1.3 权重来源 / 许可证 / sha256 登记要求

- 权重必须落在 `models/`（由 `vision/config.py:MODEL_DIR` 定义），文件名固定 `yolov8n-pose.pt`（首选）或 `yolov8n-pose.onnx`（备选）。
- 必须**登记在案**（人工登记表，可放 `docs/spec/` 或 `models/` 旁的 `WEIGHTS.md`，本轮不创建）：来源 URL/发布页、模型版本、文件 `sha256`、许可证（YOLOv8 采用 AGPL-3.0，须显式记录并评估分发义务）、文件字节数。
- 权重**不得**入 `common/`、`results/`、`data/labels/`；是否入仓（git）见 `Q-RP-02`。
- 加载前必须做「存在性 + 非空 + 可加载」三重校验，任一失败即降级 L0（`REQ-RP-009`）。

### 1.4 Python 3.9 兼容与 opencv/numpy 冲突处置

这是本轮**最高优先级的技术风险**（详见 `R-RP-01`、第 9 节结论）。必须显式约束：

1. **Python 3.9 兼容**：新增代码注解只用 `Optional/List/Dict/Any/Tuple`，数据结构 `@dataclass(frozen=True)`，禁止 `X | Y` 与 `dict[str, Any]`（沿用 `C-RT-01`）。`ultralytics 8.3.0`、`onnxruntime 1.19.0` 均有 py3.9 轮子。
2. **opencv 版本三方不一致，必须「按 lock 装、以实测锁」**：
   - lock：`opencv-python==4.10.0.84`（`requirements.lock.txt:10`）；
   - 本机实测：`cv2 5.1.0`（`realtime_camera.md` 1.1）；
   - A 侧：`opencv-python-headless==5.0.0.93`（`vision/requirements-a.txt:15`）。
   - 要求：**只登记不动 requirements**；安装/复现必须以 lock 的 `4.10.0.84` 为运行基线，若本机已装 5.1.0 且不降级，则必须验证 `cv2.dnn.NMSBoxes`、`createBackgroundSubtractorMOG2`、`imencode/imdecode` 在 5.1.0 下可用（现状 L0 已在 5.1.0 跑通，但 `OnnxPoseBackend` 的 `cv2.dnn.NMSBoxes` 需在 5.1.0 下补验）。
3. **numpy ABI 冲突**：lock `numpy==1.26.4` vs A 侧 `numpy==2.5.5`。混装会触发 `numpy.core.multiarray failed to import`（C-ABI 不兼容）。要求：以 lock `1.26.4` 为唯一运行版本；**先装 numpy 再装 ultralytics/torch**，禁止让 pip 自动把 numpy 升到 2.x。
4. **禁止擅自改依赖文件**：`requirements*.txt` 与 `vision/requirements-a.txt` 一律零改动（沿用 `DEC-RT-01` / `AMEND-RT-07`）；任何版本对齐以人工安装命令 + 登记表落地（`Q-RP-01`）。

### 1.5 torch CPU 体积与「lock 未显式锁 torch」处置

- `requirements.lock.txt` **没有 `torch` 行**；而 `ultralytics` 强依赖 `torch`/`torchvision`，`pip install ultralytics` 会自动拉取 torch（CPU 版下载体积约数百 MB，含依赖可达 GB 级）。这会造成**「lock 之外隐式引入大依赖」**。
- 处置要求（只登记，不改文件）：
  1. 若走 **首选 ultralytics**：必须显式用 CPU 源安装（`--index-url https://download.pytorch.org/whl/cpu`），并在权重/依赖登记表中记录实际落地的 `torch` 版本与体积；
  2. 若**不接受** torch 体积/隐式依赖，则走 **备选 onnxruntime**（`onnxruntime==1.19.0` 已在 lock，体积远小），代价是需先离线导出 `.onnx`（可用 A 侧 `vision/onnx_export.py`）；
  3. 选哪条路径 = `Q-RP-01` 拍板，本文给出两方案，不预设。

#### 需求条目（第 1 章）

**REQ-RP-001｜[状态驱动]｜P0｜L1 档位可探测且落到 realtime_pose**
当运行时同时满足「`importlib.util.find_spec("ultralytics")` 非空 + `models/yolov8n-pose.pt` 存在且非空」或「`find_spec("onnxruntime")` 非空 + `models/yolov8n-pose.onnx` 存在且非空」时，系统必须将 `feature_mode` 置为 `realtime_pose` 并在 `/camera/live.feature_mode` 与源 item `feature_mode` 同步暴露；否则不得声称 L1。

- 验收：`[机器]` 用桩 `find_spec` + 临时空/非空权重，断言 `detect_feature_mode` 返回 `"realtime_pose"` 仅当二者同时成立；`[机器]` 档位取值只允许 4.4 表枚举；`[需依赖+权重]` 实装后 `/camera/live.feature_mode == "realtime_pose"`。
- 追溯：`REQ-RT-012`、4.4、`service/upload_features.py:110-121`、`service/realtime.py:147-160`、T-RP-001。

**REQ-RP-002｜[普遍]｜P0｜模型与依赖必须限定在 lock 授权集合内**
系统必须只接受 `ultralytics==8.3.0`（首选）或 `onnxruntime==1.19.0`（备选）作为 L1 推理运行时；**禁止**在实时链路使用 `vision/requirements-a.txt` 中的 `8.4.215/1.32.0/numpy==2.5.5` 等非 lock 版本；**禁止**修改任何 `requirements*.txt`。

- 验收：`[机器]` `git status --short requirements*` 为空；`[机器]` 运行时打印的 `ultralytics.__version__`/`onnxruntime.__version__` 等于 lock 版本（版本自检）；`[机器]` `grep` 无 `8.4.215|1.32.0` 出现在新增运行时路径；`[人工]` 依赖登记表记录实际版本。
- 追溯：`requirements.lock.txt:9-11`、`vision/requirements-a.txt:24-26`、`DEC-RT-01`、`AMEND-RT-07`、`Q-RP-01`、T-RP-001。

**REQ-RP-003｜[普遍]｜P0｜权重来源/许可证/sha256 必须登记**
系统引用的姿态权重必须在登记表登记：来源、版本、`sha256`、许可证、字节数；权重必须落 `models/` 且不入 `common/`/`results/`/`data/labels/`。

- 验收：`[人工]` 登记表四条齐全且 `sha256` 可复算一致；`[机器]` `git status --short` 不含 `common/`/`results/`/`data/labels/` 下权重文件；`[机器]` 加载前校验 `Path.is_file() and stat().st_size>0`。
- 追溯：`REQ-RT-004`、`MAN-RT-03`、`Q-RP-02`、T-RP-001。

**REQ-RP-004｜[普遍]｜P0｜py3.9 + opencv + numpy 兼容红线**
系统必须保证新增代码 Python 3.9 可导入（`python -c "import service.realtime"` 退出码 0）；运行基线以 lock 为准（`opencv-python==4.10.0.84`、`numpy==1.26.4`）；若实测环境为 `cv2 5.1.0`/其它版本，必须验证 `cv2.dnn.NMSBoxes` 与 `imencode/imdecode` 可用，否则视为 L1 不可用并降级 L0。

- 验收：`[机器]` `python -c "import service.realtime"` 退出码 0；`[机器]` `grep -nE ": *[A-Za-z0-9_.\[\]]+ *\|"` 在新增代码无输出；`[机器]` 启动自检打印 `cv2/numpy` 版本并断言 `cv2` 关键 API 可调用；`[需依赖+权重]` 实装后关键点推理不报 ABI 错误。
- 追溯：`C-RT-01`、1.4、`R-RP-01`、`Q-RP-01`、T-RP-001。

**REQ-RP-005｜[普遍]｜P1｜torch 体积与「未显式锁」必须登记并可切换 onnx**
若采用 ultralytics 路径，系统必须在登记表记录实际落地的 `torch`/`torchvision` 版本与 CPU 版下载体积；必须提供「切换为 onnxruntime 备选路径」的配置开关（无需改代码即可改后端）。

- 验收：`[人工]` 登记表含 torch 版本/体积；`[机器]` 后端选择可由配置（如 `VISION_BACKEND=auto|yolo|onnx`）驱动，`auto` 在 `.onnx` 存在且 onnxruntime 可用时优先 onnx；`[机器]` `requirements*.txt` 未出现 torch 新增行。
- 追溯：`requirements.lock.txt`（无 torch 行）、1.5、`vision/sources.py:430-465`、`Q-RP-01`、T-RP-001。

---

## 2. L1 特征输出

### 2.1 L1 六字段语义（形状不变，语义升级）

`VisionOut` 六字段形状**不得变**（`common/schema.py` 锁死区，沿用 `NG-RT-08`）。L1 只改变取值来源与语义：

| 字段 | L1 取值 | 约束 |
|---|---|---|
| `person_count` | 检测框数（`classes=[0]` 人体框），封顶 **8**（`PERSON_COUNT_MAX`） | 经连续 N 帧确认 + 3 帧中值/只增不减 + 空帧确认，禁止逐帧跳变 |
| （17 关键点） | COCO-17，`(x,y,conf)`×17/人 | 不直接进 `VisionOut`，供 `fall_prob`/`door_approach` 几何派生与看板骨架叠加 |
| `fall_prob` | 几何派生 0~1（见 2.2） | `keypoints_ok=True` 时方有效；3 秒持续性满足才置高值 |
| `door_approach` | 腕部/身体靠近门区（ROI+`seam_x`）占比，持续门控 | 0~1 |
| `crowded` | 人体框面积和 / 画面面积，饱和映射 | 0~1 |
| `keypoints_ok` | L1 = `True`（关键点可信） | 关键点不可信时（逆光/遮挡）必须降级 `False` 并令 `fall_prob` 归零（`model/signals.py:77-79` 已实现联动） |

### 2.2 fall_prob 几何派生要点（技术要点，供实现参考，非契约）

沿用 A 侧 `vision/geometry.py` 与 `vision/temporal.py` 的既有几何/时序规则，单帧证据 + 3 秒投票两段式：

- **躯干角度**：髋中点→肩中点向量与画面竖直方向夹角；站立≈0–20°、坐≈30–50°、躺≈70–90°。
- **头脚/头髋高差**：头部中心 y 明显低于髋部 y（整个人倒着）判为疑似。
- **髋高比**：髋部高度 / 站立参考（≈0.45×体长），过低且躯干仍竖直 → 判「蹲/弯腰」弱证据，不单独触发（防误报）。
- **单帧疑似判据（任一成立即疑似）**：躯干角 ≥ `angle_deg`（默认 60°）**或** 头低于髋（`head_below_hip=True`）；且非 `crouch_like`。
- **3 秒窗口投票**：`window_sec=3.0` 内「可评估帧」中疑似帧占比 ≥ `vote_ratio`（默认 0.70）→ `fall_prob=high_prob`（0.90）；解除用更低阈值 `hold_ratio`（0.30）做迟滞。
- **倒地持续性（fall_persist_sec）**：`model/state_machine.py:248-253` 以「`keypoints_ok && fall_prob>fall_thresh(0.70)` 连续成立」累积 `fall_ms`，需 ≥ `fall_persist_sec`（默认 **3.0 s**，`model/config.py:41`）方视为「倒地成立」（该门槛本用于 U3，实时链路因无 IMU 不可达 U3，但**倒地线索的成立判定仍沿用 3 s**）。

### 2.3 关键约束

- **不得伪造**：权重不可用/关键点不可信时，`fall_prob` 必须为 `0.0`、`keypoints_ok=False`，**禁止**输出伪骨架或伪倒地值（沿用 `REQ-RT-013/016`）。
- **倒地须持续 ≥3s**：单帧疑似不得直接产出高置信倒地；必须经过 3 秒窗口投票 + `fall_run` 3 秒累积（`REQ-RP-007`）。
- **封顶 8**：`person_count` 一律 `min(8, …)`（`model/signals.py:62-64` 也会二次封顶）。

#### 需求条目（第 2 章）

**REQ-RP-006｜[普遍]｜P0｜L1 必须产出六字段且形状不变**
当档位为 L1 时，系统必须每帧产出 `VisionOut` 六字段：`person_count`（检测框数、封顶 8）、`fall_prob`（几何派生）、`door_approach`（腕部/门区占比、持续门控）、`crowded`、`keypoints_ok=True`；字段名/数量/顺序与既有契约逐项一致。

- 验收：`[机器]` 逐帧 `asdict(vision).keys()` 严格等于六字段；`[机器]` `0 ≤ person_count ≤ 8`、`0 ≤ fall_prob/door_approach/crowded ≤ 1`；`[需依赖+权重]` L1 帧 `keypoints_ok is True` 且骨架可叠加；`[机器]` 代码审查 `fall_prob` 赋值点非恒 `0.0`（L1 分支）。
- 追溯：`REQ-RT-014`、4.4、`common/schema.py:43-53`、`vision/rules.py:166-173`、T-RP-002。

**REQ-RP-007｜[状态驱动]｜P0｜倒地必须持续 ≥3s 才成立**
系统必须以「单帧几何证据 + 3 秒窗口投票（`vote_ratio≥0.70`）+ `fall_run` 累积 ≥ `fall_persist_sec`（默认 3.0s）」三段判定倒地成立；单帧或短暂（<3s）疑似倒地（如蹲下、弯腰、系鞋带）**不得**判定为倒地成立。

- 验收：`[机器]` 注入「蹲下 ≤3s」序列 → `fall_prob` 不进入高值锁定（`latched=False`）；`[机器]` 注入「持续 ≥3s 疑似倒地」序列 → `fall_prob≈0.90` 且 `fall_ms≥3000`；`[机器]` `FallFilter` 参数 `window_sec==3.0`、`vote_ratio==0.70`、`hold_ratio==0.30` 可查；`[需设备+人工]` 真人蹲下/倒地各 20 次复核。
- 追溯：`REQ-FUNC-046`、`REQ-RT-014`、`vision/temporal.py:92-154`、`vision/geometry.py:264-307`、`model/state_machine.py:248-253`、T-RP-002。

---

## 3. 判决复用与红线

### 3.1 只调用、不复制

- 实时链路必须继续走既有判决链：`SignalEstimator.update(vision, None)` → `StateMachine.step_evidence(evidence, None)`（与 `service/realtime.py:411-413` 现状一致；等价于 `FusionRunner.run(vision, [])` 的内部路径 `model/fuse.py:143-144`）。
- **禁止**在实时模块内实现第二套 `dwell`/复位/urgent 逻辑（沿用 `C-RT-05`、`REQ-RT-022`）。
- `device_id`/`location` 由 `RuntimeConfig` 注入（`service/realtime.py:344-350` 已实现）。

### 3.2 无 IMU 封顶 U2 与 event_type 红线

- 实时链路 `imu_present=False` ⇒ `urgency>2` 时由后置钳制改写为 `urgency=2, event_type="trapped"`（`model/fuse.py:145-148`；`service/realtime.py:418-419` 已复刻）。
- `event_type` 只允许 `{trapped, pry}`（`pry` 当 `door_approach>door_thresh`，`model/reason.py:166-169`）。
- **`faint`（U3）不可达且禁止**：`model/reason.py:158-165` 的 U3 需 `imu_present`，实时链路恒 false ⇒ U3 结构性不可达；**禁止**伪造 IMU 或强改 `event_type="faint"` 来凑 U3（沿用 `NG-RT-06`、`REQ-RT-024`）。
- **不伪造**：不得为提升 urgency 而伪造 `imu`、不得伪造关键点。

#### 需求条目（第 3 章）

**REQ-RP-008｜[状态驱动]｜P0｜判决复用既有状态机且无 IMU 封顶 U2、禁 U3**
系统必须经 `StateMachine` + `SignalEstimator`（或等价 `FusionRunner.run(vision, [])`）推进判决，**禁止**在实时模块复制 dwell/复位逻辑；实时链路必须传空 IMU，全部判决 `urgency ≤ 2`，`event_type ∈ {trapped, pry}`，**禁止**出现 `event_type="faint"` 或任何构造 `IMUEvent` 的伪造行为。

- 验收：`[机器]` `grep -c "StateMachine|FusionRunner" service/realtime*.py ≥1` 且 `grep -c "def .*dwell" =0`；`[机器]` 全量判决 `urgency<=2`、`event_type∈{trapped,pry}`；`[机器]` `grep "IMUEvent("` 在实时模块 = 0、`event_type=="faint"` 出现次数 = 0；`[机器]` `keypoints_ok=False` 时 `fall_prob` 被 `signals.py` 归零。
- 追溯：`REQ-RT-024`、`REQ-RT-022`、`C-RT-05`、`model/fuse.py:145-148`、`model/reason.py:158-169`、`model/signals.py:77-79`、T-RP-003。

---

## 4. 档位探测与降级

### 4.1 运行时探测（不落静态假设）

- 启动时以 `importlib.util.find_spec` + 权重非空**联合**判定 L1（`service/realtime.py:147-160` 已实现探测；`service/upload_features.py:110-121` 为带 onnx 备选的等价实现）。
- 探测结果必须体现在 `feature_mode` 与 `note`：L0 时 `note` 含「未启用姿态模型」字样（`service/realtime.py:578-582` 已实现）。
- 权重加载失败（空/随机字节/截断/格式非法）必须**回退 L0 并留痕**（`REQ-RT-018`）。

### 4.2 降级矩阵（L1 增量）

| 条件 | 服务端行为 | 用户感知 | 需求 |
|---|---|---|---|
| 依赖 + 权重齐备 | `feature_mode=realtime_pose`、`keypoints_ok=True` | 角标显示骨架/倒地线索 | `REQ-RP-001/006` |
| 依赖缺失（本机默认） | 降级 L0、`feature_mode=realtime_heuristic`、`fall_prob=0`、`keypoints_ok=False` | `note`「未启用姿态模型」 | `REQ-RP-009` |
| 权重缺失/空/损坏 | 降级 L0、`reason=RT_POSE_UNAVAILABLE`、WARN 合并 | 同上，不假装有姿态 | `REQ-RP-009` |
| 请求 L1（`?mode=pose`）但不可用 | 返回 `501 RT_POSE_UNAVAILABLE` | 「未启用姿态模型，仅提供人数与门区」 | `REQ-RP-010` |

#### 需求条目（第 4 章）

**REQ-RP-009｜[状态驱动]｜P0｜依赖/权重缺失必须自动降级 L0 并标注**
当依赖缺失或权重缺失/为空/损坏/加载异常时，系统必须自动降级为 L0（`feature_mode=realtime_heuristic`、`fall_prob=0.0`、`keypoints_ok=False`），在 `/camera/live.note` 标注「未启用姿态模型」并在 `reason` 记 `RT_POSE_UNAVAILABLE`（单源 1 分钟 WARN ≤1 行），**禁止**崩进程、**禁止**输出伪骨架。

- 验收：`[机器]` 屏蔽 `ultralytics/onnxruntime` 后启动 → 服务正常、`/camera/live` 200、`feature_mode=realtime_heuristic`、`keypoints_ok=False`；`[机器]` 空文件/随机字节/截断权重三种 → 全部降级 L0 且 `reason=RT_POSE_UNAVAILABLE`；`[机器]` `models/` 不存在时不产生文件系统写入尝试（`Path.exists()` 先行）；`[机器]` 三次失败日志合并 ≤1 行/分钟。
- 追溯：`REQ-RT-017/018`、6.2 降级矩阵、`service/realtime.py:147-160`、T-RP-004。

**REQ-RP-010｜[事件驱动]｜P0｜请求 pose 不可用必须返回 RT_POSE_UNAVAILABLE**
当调用方显式请求 L1 能力（如 `?mode=pose`）而当前档位为 L0（依赖/权重不可用）时，系统必须返回 `501 RT_POSE_UNAVAILABLE`，错误体形状与既有 `/camera/*` 一致，**禁止**静默返回 L0 数据冒充 L1。

- 验收：`[机器]` L0 下请求 `mode=pose` → HTTP 501、`code=RT_POSE_UNAVAILABLE`、`message` 为中文且无路径/堆栈；`[机器]` `RT_POSE_UNAVAILABLE` 存在于 `RT_ERROR_CODES`（`service/realtime.py:48` 已含）；`[机器]` `CAM_MSG` 仍 11 键不受影响。
- 追溯：`realtime_camera.md` 6.1、`REQ-RT-012`、`DEC-RT-03`、`REQ-RT-031`、T-RP-004。

---

## 5. 性能

### 5.1 预算（CPU）

- **目标有效帧率**：CPU ≥ **8 fps**（目标 8，上限 25）。此「有效帧率」指「完成一帧特征+判决并可发布/上报」的吞吐。
- **抽帧步长 `RT_STEP`**：控制特征计算频率（默认 2）；中间帧可复用上次关键点（`vision/sources.py:498-505` 的跳帧复用思想）或直接跳过，须可观测。
- **单帧推理预算**：以 `yolov8n-pose` @ `imgsz=480`、CPU 为基线，单帧模型推理预算建议 ≤ **120 ms**（含预处理/后处理），超出即触发降帧策略。
- **背压丢旧帧**：推理慢于采集时必须丢弃最旧帧、累加 `frames_dropped`，队列深度硬上限，延迟不得随运行时长增长（沿用 `REQ-RT-011`）。
- **降帧/降分辨率策略**：达不到 8 fps 时，按序降级——① 提高 `RT_STEP`（降特征频率）→ ② 降输入分辨率（如 640×480，或 `imgsz` 480 且帧先缩放）→ ③ 降 `RT_TARGET_FPS`，并在 `note`/日志标注当前档位与实测帧率。

> **结论前置（详见第 9 节）**：`yolov8n-pose` 在 CPU、480 输入、`RT_STEP=2`、单路条件下达到 8 fps 是**现实的**；但「1080p@25 全帧全分辨率实时推理」在纯 CPU 上**不现实**，必须降分辨率/降帧。

#### 需求条目（第 5 章）

**REQ-RP-011｜[普遍]｜P0｜L1 性能预算与背压必须满足**
系统必须在 L1、CPU、单路、480 输入、`RT_STEP` 生效条件下达到有效帧率 ≥8 fps（上限 25），单帧推理（预处理+模型+后处理）预算 ≤120 ms，推理慢于采集时丢旧帧不积压（`frames_dropped` 可见、延迟不增长）。

- 验收：`[机器]` 用预置 mp4 冒充设备跑 60 s，`fps_effective ≥8`、`frames_dropped/frames_read ≤0.2`、队列深度恒 ≤上限；`[机器]` 注入「每帧 300 ms 慢推理」桩 → `frames_dropped>0` 且内存不增长、无迟到帧回放；`[需设备+人工]` 真实 1080p@25 输入下 60 s 平均 ≥8 fps、CPU 单核 ≤70%（`MAN-RT-04` 同口径，需按降分辨率策略复核）。
- 追溯：`REQ-RT-009/011`、`G-RT-01`、`vision/config.py:ModelConfig.imgsz=480`、`R-RP-03`、T-RP-005。

---

## 6. 稳定性（消除「人数/状态乱跳」）

> 本节直接回应用户反馈的「人数/状态乱跳、判断不准」。L0 的乱跳根因：前景/背景减除对光照、残影、遮挡敏感，`person_count` 逐帧抖动、门区占比抖动，进而状态机在 `IDLE↔OCCUPIED` 边界反复。

### 6.1 五道稳定化（必须同时生效）

1. **检测框连续 N 帧确认**：一个目标需在连续 N 帧（建议 N=3，可配）均被检出，才计入 `person_count`；不足 N 帧的闪现不计。
2. **最小框尺寸过滤**：过滤面积/宽高低于阈值（如面积 < `min_area_ratio×画面`、或框高 < 画面 8%）的检测，排除远小噪声框与误检。
3. **NMS（非极大值抑制）**：`iou` 阈值（默认 0.45，`vision/config.py:ModelConfig.iou`）抑制重叠框；人体框密集时可配合 `max_det=12`。
4. **轨迹/迟滞**：为每个人分配轨迹（可用 `Person.track_id` 预留字段，`vision/geometry.py:87`），`person_count` 采用「迟滞计数」——进入需满足确认，退出需连续 M 帧确认消失（空梯复位仍由 `model/state_machine.py:144-145` 的唯一通道负责，**不得**在特征层另立复位）；倒地 `fall_prob` 采用 `hold_ratio=0.30` 迟滞解除。
5. **计数后处理**：`person_count` 再经 3 帧中值滤波（`vision/temporal.py:MedianCounter`）或「只增不减 + 空帧确认」抑制 1↔2 抖动（`service/realtime.py:296-305` 的 L0 版本思路可复用于 L1）。

### 6.2 门区 ROI 可配置

- 门区 ROI（矩形 + `seam_x` 门缝中线）必须可配置：支持「每台电梯一次」人工标定结果（`vision/config.py:DoorRoi`、`load_roi`），`service/realtime.py:362/391` 目前是硬编码 `(0, 0.66*h, w, h)`，L1 必须改为可配置 ROI（配置项或 `vision/configs/rois/*.json`）。
- `door_approach` 由腕部落入 ROI 且距 `seam_x ≤ near_ratio×门宽`、并**持续 ≥1s** 才计高分（`vision/temporal.py:DoorFilter`、`vision/geometry.py:door_features`）。

#### 需求条目（第 6 章）

**REQ-RP-012｜[普遍]｜P0｜人数与状态必须抗抖（五道稳定化同时生效）**
系统必须同时启用：① 检测框连续 N 帧确认（默认 3）② 最小框尺寸过滤 ③ NMS（`iou` 默认 0.45）④ 轨迹/迟滞计数（进入/退出均需确认）⑤ 计数后处理（中值或只增不减+空帧确认）；任一缺失即视为不达标。复位仍只能由状态机空梯通道触发。

- 验收：`[机器]` 注入「单帧闪现有人」序列 → `person_count` 不产生 0→1 跳变；`[机器]` 注入「1↔2 抖动」序列 → 输出稳定在确认值（帧间变化率显著低于输入）；`[机器]` 参数 `N`/`min_area_ratio`/`iou`/`M` 均可在配置查到且默认符合本表；`[机器]` `grep "def .*empty_run|reset"` 在实时特征层不出现「复位状态机」逻辑。
- 追溯：`REQ-RT-025`、`REQ-FUNC-045`、`vision/temporal.py:222-235`、`vision/config.py:ModelConfig`、T-RP-005。

**REQ-RP-013｜[普遍]｜P1｜门区 ROI 必须可配置且门区判定持续门控**
系统必须支持门区 ROI（矩形 + `seam_x`）按电梯配置（默认回退到内置 `DoorRoi`），`door_approach` 必须经「腕部在 ROI 且距门缝 ≤ `near_ratio×门宽` 且持续 ≥1s」门控后才给高分。

- 验收：`[机器]` 配置不同 ROI（不同分辨率）后 `door_approach` 响应随之变化；`[机器]` 手瞬入瞬出（<1s）→ `door_approach` 不给高分；`[需设备+人工]` 真实轿厢按 `near_ratio`/`persist_sec` 调参复核。
- 追溯：`vision/config.py:DoorRoi/load_roi`、`vision/geometry.py:door_features`、`vision/temporal.py:DoorFilter`、T-RP-005。

---

## 7. 依赖安全（模块顶层禁止重依赖导入）

- **强制**：实时模块**顶层只 import 标准库 + `service.config` + `common.schema`**；`numpy/onnxruntime/ultralytics/torch/cv2` 一律**函数内懒加载**。这是保证「无重依赖环境也能 `import service.realtime` 退出码 0、缺依赖时降级 L0」的前提（`service/realtime.py` 现有顶部 docstring `:12-14` 已声明该原则；`cv2` 在 `:323` 函数内导入）。
- **断言扩展**：沿用 `scripts/check_camera.py:925-926` 对 `service/camera.py` 的「无 numpy/onnxruntime/ultralytics 导入」静态断言（`AMEND-RT-08`），对**新增 L1 实时模块追加同一条断言**，并把 `torch` 纳入正则：`^\s*(import|from)\s+(numpy|onnxruntime|ultralytics|torch)\b` 在模块顶层（非函数体内）不得命中。

#### 需求条目（第 7 章）

**REQ-RP-014｜[普遍]｜P0｜模块顶层禁止导入 numpy/onnxruntime/ultralytics/torch**
系统必须保证实时模块顶层不 `import numpy/onnxruntime/ultralytics/torch`（含 `from ... import`），所有重依赖必须在函数体内懒加载；保证无这些依赖时 `import service.realtime` 退出码 0 且可降级 L0。

- 验收：`[机器]` `grep -nE "^\s*(import|from)\s+(numpy|onnxruntime|ultralytics|torch)" service/realtime*.py` 只在函数体内命中（缩进≥4）；`[机器]` 屏蔽依赖后 `python -c "import service.realtime"` 退出码 0；`[机器]` 静态自检脚本对新增模块断言通过。
- 追溯：`REQ-RT-017`、`AMEND-RT-08`、`C-RT-02`、`service/realtime.py:12-14,323`、T-RP-004。

---

## 8. 验收判据、追溯、风险与待拍板

### 8.1 三类验收判据（本文全部需求按此归类）

| 判据类别 | 含义 | 覆盖需求示例 |
|---|---|---|
| **`[机器]`** | 无需真实依赖/权重/设备，可在本机脚本/单测断言（注入桩、静态 grep、契约形状） | `REQ-RP-001/008/009/010/012/014` 的机器项 |
| **`[需依赖+权重]`** | 需安装 lock 内依赖 + 落 `models/` 权重，方可验证推理产出/档位升级 | `REQ-RP-001/002/004/006` 的推理项、`REQ-RP-007` 部分 |
| **`[需设备+人工]`** | 需真实摄像头/真人/人工标注，验证端到端判困与倒地线索可信度 | `REQ-RP-007/013/008` 的真实复核、`REQ-RP-011` 的 1080p 复核 |

> **诚实口径**：本机现状（无依赖、无权重、无设备）只能跑 `[机器]` 项；`[需依赖+权重]` 与 `[需设备+人工]` 项在拍板并落权重/接设备前**一律视为未验证**，禁止用注入桩冒充端到端。

### 8.2 追溯矩阵（需求 → 既有条目/代码事实）

| 需求 | 优先级 | 追溯到 |
|---|---|---|
| REQ-RP-001 | P0 | `REQ-RT-012`、4.4、`service/upload_features.py:110-121` |
| REQ-RP-002 | P0 | `requirements.lock.txt:9-11`、`DEC-RT-01`、`AMEND-RT-07` |
| REQ-RP-003 | P0 | `REQ-RT-004`、`MAN-RT-03` |
| REQ-RP-004 | P0 | `C-RT-01`、1.4 冲突登记 |
| REQ-RP-005 | P1 | `requirements.lock.txt`（无 torch 行）、`vision/sources.py:430-465` |
| REQ-RP-006 | P0 | `REQ-RT-014`、`common/schema.py:43-53` |
| REQ-RP-007 | P0 | `REQ-FUNC-046`、`vision/temporal.py:92-154`、`model/state_machine.py:248-253` |
| REQ-RP-008 | P0 | `REQ-RT-024`、`model/fuse.py:145-148`、`model/reason.py:158-169` |
| REQ-RP-009 | P0 | `REQ-RT-017/018`、6.2 降级矩阵 |
| REQ-RP-010 | P0 | `realtime_camera.md` 6.1、`service/realtime.py:48` |
| REQ-RP-011 | P0 | `REQ-RT-009/011`、`vision/config.py:ModelConfig` |
| REQ-RP-012 | P0 | `REQ-RT-025`、`vision/temporal.py:222-235` |
| REQ-RP-013 | P1 | `vision/config.py:DoorRoi`、`vision/geometry.py:door_features` |
| REQ-RP-014 | P0 | `REQ-RT-017`、`AMEND-RT-08`、`scripts/check_camera.py:925-926` |

### 8.3 风险登记

| 编号 | 风险 | 触发条件 | 影响 | 缓解 |
|---|---|---|---|---|
| **R-RP-01** | **py3.9 + opencv5.1 + numpy 冲突导致装不上/导入崩** | 按 A 侧 `numpy==2.5.5`/`opencv 5.x` 混装，或 pip 自动把 numpy 升 2.x | `numpy.core.multiarray failed to import`，L1 直接不可用 | 以 lock `numpy==1.26.4`/`opencv 4.10.0.84` 为唯一基线；先装 numpy 再装 ultralytics/torch；`cv2.dnn.NMSBoxes` 在实测版本补验；失败即降级 L0 |
| **R-RP-02** | **torch 隐式引入、体积爆炸、版本不受 lock 约束** | `pip install ultralytics` 自动拉 CPU/GPU torch | 下载 GB 级、版本漂移、复现性丢失 | 首选 CPU 源显式安装并登记；或不接受则走 onnxruntime 备选；两路径可配置切换（`REQ-RP-005`） |
| **R-RP-03** | **CPU 帧率不达 8 fps** | 1080p@25 全帧全分辨率推理 | 延迟高、丢帧多、告警滞后 | `RT_STEP` 抽帧、降分辨率（480/640×480）、降 `RT_TARGET_FPS`；单路；`REQ-RP-011` 降级策略 |
| **R-RP-04** | **倒地误判（蹲下/弯腰/系鞋带）** | 单帧几何阈值 + 电梯内畸变/遮挡 | 误报、可信度受损 | 3s 持续（`fall_persist_sec`）+ 髋高双约束 + `crouch_like` 弱证据 + 迟滞（`REQ-RP-007/012`） |
| **R-RP-05** | **人数跳变仍在（检测框抖动）** | 光照/残影/鱼眼、NMS 合并/分裂 | 状态机在 `IDLE↔OCCUPIED` 反复、误告警 | 五道稳定化（`REQ-RP-012`）+ 状态机 dwell/空梯复位 |
| **R-RP-06** | **权重要么缺失要么非法/许可证风险** | 未落权重或权重损坏；AGPL-3.0 分发义务未评估 | 降级 L0 或合规质疑 | `REQ-RP-003` 登记 sha256/许可证；`REQ-RP-009` 严格校验降级 |
| **R-RP-07** | **声称越界（把倒地线索说成动作识别/准确率）** | UI/答辩话术夸大 | 虚假宣称风险 | 沿用 `REQ-RT-016`；角标缺值显「—」不显「0%」；不给准确率数字除非有独立验证集 |
| **R-RP-08** | **端到端不可在本机证明** | 无设备/无权重 | 答辩被质疑「只跑桩」 | 三档判据分离（8.1），`[需设备+人工]` 单列，禁止桩冒充 |

### 8.4 待拍板点（`Q-RP-*`，细化自 `Q-RT-01`）

| 编号 | 待拍板问题 | 影响 | 建议倾向 | 谁拍板 |
|---|---|---|---|---|
| **Q-RP-01** | **模型选 `ultralytics(.pt)` 还是 `onnxruntime(.onnx)`？** | 决定是否引入 torch（体积/隐式依赖）与部署复杂度 | 若求「最省事」选 ultralytics+CPU torch（需接受体积）；若求「轻量/可复现」选 onnx（需先导出 `.onnx`） | 项目负责人 |
| **Q-RP-02** | **权重是否入仓（git）？** | 入仓则仓库变大/可能触 AGPL；不入仓则需单独分发 | 建议**不入二进制大包**、登记 sha256 + 单独分发/下载脚本；若入仓须评估 AGPL | 项目负责人 + 合规 |
| **Q-RP-03** | **是否接受纯 CPU 帧率（≥8fps@480，非 1080p@25）？** | 决定现场是否需降分辨率/加算力 | 建议接受 8fps@480 作为演示/试点基线，1080p 全帧明确不支持 | 项目负责人 |
| **Q-RP-04** | **是否允许安装 `torch`（lock 未显式锁）？** | 不允许则只能走 onnx 备选；允许则需登记版本体积 | 若 `Q-RP-01` 选 ultralytics 即隐含允许，须显式登记；否则走 onnx | 项目负责人 |
| **Q-RP-05** | **L1 精度验收是否采用事件级 precision/recall（≥20 样本）而非单帧准确率？** | 决定验收口径与人力标注成本 | 建议采用事件级指标，样本 ≥20 次、注明档位/权重/设备/标注人（沿用 4.4 准确率口径） | 项目负责人 + 人工标注 |

### 8.5 决策登记（本轮已明确）

| 编号 | 决策 | 结论 |
|---|---|---|
| **DEC-RP-01** | 档位路线 | 保留 L0 为降级基线，增补 L1 `realtime_pose`；L2 不做 |
| **DEC-RP-02** | 判决复用 | 沿用 `StateMachine`+`SignalEstimator`，无 IMU 封顶 U2，禁 U3/`faint`，禁伪造 |
| **DEC-RP-03** | 依赖文件 | `requirements*.txt`/`vision/requirements-a.txt` 零改动，只登记 |
| **DEC-RP-04** | 懒加载 | 模块顶层禁 `numpy/onnxruntime/ultralytics/torch`，函数内懒加载 |
| **DEC-RP-05** | 降级语义 | 依赖/权重不可用 → 自动 L0 + `note` 标注 + `RT_POSE_UNAVAILABLE` |

---

## 附录 A · 技术要点速查（供实现参考，非契约）

**A.1 推荐默认参数（沿用 A 侧 `vision/config.py`）**
- 模型：`imgsz=480`、`conf=0.30`、`iou=0.45`、`max_det=12`、`device="cpu"`、`kpt_conf=0.30`、`classes=[0]`。
- 倒地：`angle_deg=60`、`window_sec=3.0`、`vote_ratio=0.70`、`hold_ratio=0.30`、`high_prob=0.90`、`hip_drop_ratio=0.50`、`head_below_hip=True`、`min_visible_kpts=6`。
- 贴门：`near_ratio≈0.12–0.28`、`persist_sec=1.0`、`decay_sec=1.5`、`wrist_conf=0.30`。
- 拥挤：`saturation=0.55`。
- 判决门槛（既有）：`fall_thresh=0.70`、`fall_persist_sec=3.0`、`door_thresh=0.60`。

**A.2 稳定性参数（本文新增建议，取值待实现轮标定）**
- 连续确认帧 `N=3`（进入）、退出确认 `M=3`；最小框尺寸 `min_area_ratio≈0.002`、最小框高占画面比例 ≈8%。
- 计数后处理：3 帧中值 或 只增不减 + 空帧连续 25 个计算帧归零（沿用 L0 思路）。

**A.3 L1 数据流（时序示意）**

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
actor "值班员" as OP
participant "USB/内网RTSP 设备" as DEV
participant "service/realtime（采集+抽帧）" as RT
participant "L1 姿态后端\n(ultralytics/.pt 或 onnx/.onnx)" as POSE
participant "几何/时序规则\n(geometry+temporal)" as GEO
participant "SignalEstimator+StateMachine" as B
participant "告警库 /alerts" as DB
participant "看板" as UI

DEV -> RT : 帧流(read)
RT -> POSE : 抽帧(RT_STEP) 送帧推理
POSE --> RT : 17 关键点(含 conf)
RT -> GEO : 关键点 → 几何派生
GEO --> RT : person_count(封顶8)/fall_prob/door_approach/crowded/keypoints_ok=true
RT -> B : update(vision, None) → step_evidence
B --> RT : Decision(trapped, urgency≤2, trapped|pry)
note over B : 无 IMU → 封顶 U2，禁 U3/faint
RT -> DB : 仅 trapped 边沿上报(去重)
RT --> UI : MJPEG 画面 + 骨架叠加
DB --> UI : /alerts 轮询
@enduml
```

**A.4 与既有 L0 的关系**：L1 是 L0 的**特征层替换**（`_features` 前景减除 → 姿态后端+几何规则），判决层、上报层、降级/时基/背压层**全部复用**，不重写。

---

## 附录 B · docs/spec 目录清单（本文落盘时点）

```text
docs/spec/
├── camera.md                 82959 B   既有（只读）
├── camera_baseline.txt        1315 B   既有（只读）
├── camera_tasks.md           87215 B   既有（只读）
├── design.md                149030 B   既有（只读）
├── frontend.md              141780 B   既有（只读）
├── frontend_realtime_switch.md 37256 B  既有（只读）
├── integration.md            50692 B   既有（只读）
├── realtime_camera.md        85181 B   既有（只读，本文只引用）
├── requirement.md            76094 B   既有（只读）
├── supplement_ac.md          60381 B   既有（只读）
├── tasks.md                 133869 B   既有（只读）
├── upload_video.md           78800 B   既有（只读）
├── upload_video_design.md    96559 B   既有（只读）
├── upload_video_tasks.md     93354 B   既有（只读）
└── realtime_pose_l1.md        （新增，本文）
```

> 本文为 `docs/spec/` 下**唯一新增文件**；其余 14 个文件零改动。
