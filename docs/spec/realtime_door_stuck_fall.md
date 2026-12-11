# 实时「倒地 / 卡在门口」判定增量需求规格（EARS）

> **文档性质**：本文是 `docs/spec/realtime_pose_l1.md`（L1 姿态档）与 `docs/spec/realtime_camera.md`（实时链路）的**增量规格**，编号自成体系（`REQ-DF-*` / `R-DF-*` / `Q-DF-*` / `DEC-DF-*`）。
> **本轮只写规格**：零代码改动、零既有文档改动、零既有条目改写。对 `RP-*` / `RT-*` 一律「只读引用 + 追溯」。
> **用户原话（保真）**：「然后要根据方框判定，人是否倒地，是否卡住」。
> **已澄清口径**：「卡住」= **被电梯门夹住 / 卡在门口**（人框处于门区位置、横跨门缝、且门未真正关上），**不是**「被困在轿厢内久留」（后者由既有 `trapped` 承担）。

---

## 0. 阅读指南

### 0.1 目的与范围

本文回答三件事：

1. **倒地（fall）**如何仅凭「人体框 bounding box + 17 关键点」判出来，且**必须修掉现状坐姿 / 仅上半身入镜误报 `fall_prob≈0.9`**；
2. **卡在门口（stuck_at_door）**如何定义门区、如何用「框 + 门区 + 门缝中线 + 门未真关」判出来；
3. 两个判定如何**新增到 `/api/v1/camera/live` 输出**、如何与既有 `person_count` / `trapped` / U2 封顶共存、看板如何显示、如何验收。

**范围一句话**：只解决「一帧画面里的框与关键点 → 两个布尔线索 + 两个连续量」这条增量；**不解决**训练、不解决 L2 动作分类、不解决真实门磁信号、不改 `VisionOut` / `Decision` 契约形状。

**明确不在范围内**：任何实现代码、模型训练、数据库、部署脚本、`common/` / `results/` / `data/labels/` 的写入。

### 0.2 与既有文档的关系（只读引用，不改原文）

| 既有条目 / 代码 | 本文引用方式 | 是否改原文 |
|---|---|---|
| `realtime_pose_l1.md` **RP-006**（L1 六字段形状不变） | `REQ-DF-006/007` 的硬边界来源：新字段**不得进 `VisionOut`** | 否 |
| `realtime_pose_l1.md` **RP-007**（倒地持续 ≥3s 才成立） | `REQ-DF-001` 直接沿用 3s 口径 | 否 |
| `realtime_pose_l1.md` **RP-008**（无 IMU 封顶 U2、禁 U3） | `REQ-DF-003` 硬红线 | 否 |
| `realtime_pose_l1.md` **RP-013**（门区 ROI 可配 + 持续门控） | `REQ-DF-005` 把它细化为 `RT_DOOR_ROI` 格式与默认值 | 否 |
| `realtime_pose_l1.md` **RP-012**（人数抗抖五道稳定化） | `REQ-DF-008` 的迟滞/去抖同口径 | 否 |
| `realtime_camera.md` **REQ-RT-014**（L1 能力与上限） | `REQ-DF-001/004` 的能力边界来源 | 否 |
| `realtime_camera.md` **REQ-RT-018 / REQ-RT-024**（降级留痕 / 无 IMU 封顶 U2） | `REQ-DF-003/010` 直接沿用 | 否 |
| `realtime_camera.md` **NG-RT-08 / REQ-DATA-001**（`VisionOut` 六字段锁死） | `REQ-DF-007` 的禁止项来源 | 否 |
| `requirement.md` **DEC-02**（门状态无真实信号） | `REQ-DF-004` 的门状态**只能用视觉代理**的前提 | 否 |
| `requirement.md` **REQ-FUNC-046**（倒地需持续） | `REQ-DF-001` 追溯 | 否 |
| `service/realtime.py`（现状实现） | 作为**证据**引用（见 1.5），不修改 | 否 |
| `model/signals.py` / `model/reason.py` / `model/state_machine.py` / `common/schema.py` | 作为**判决契约事实**引用，不修改 | 否 |
| `scripts/check_realtime.py` / `tests/test_realtime.py` | 说明**必须同步的断言点**（见 3.4），本轮不改 | 否 |

> **不改既有条目**：本文所有需求编号为新增 `REQ-DF-*`；与 `REQ-RP-*` / `REQ-RT-*` 重叠处一律「沿用 / 展开 / 追溯」。

### 0.3 编号与优先级

| 类型 | 编号 | 含义 |
|---|---|---|
| 需求 | `REQ-DF-001 ~ 016` | 16 条，含 EARS 类型、优先级、三类验收判据、追溯 |
| 风险 | `R-DF-01 ~ 07` | 风险登记 |
| 决策 | `DEC-DF-01 ~ 05` | 本文已明确事项 |
| 未决 | `Q-DF-01 ~ 06` | 需拍板事项 |

优先级沿用项目口径：**P0 = 缺此项则两个判定不成立或违反红线**；**P1 = 影响可用性 / 可信度 / 可运维但不阻断主路径**；**P2 = 加分项，不作阻断**。

### 0.4 事实与证据口径（可复查）

| # | 事实 | 位置 |
|---|---|---|
| F1 | `_PoseDetector.detect()` 出 **人体框 `boxes` + 17 点 `kpts`**（框为 `[x,y,w,h]` 像素，点含 `conf`） | `service/realtime.py:264-296` |
| F2 | `_pose_features()` 现状 **`door_approach` 恒返回 `0.0`**（第 4 位返回值硬编码） | `service/realtime.py:440-472`（调用点 `:567`） |
| F3 | `fall_prob` 由 `_fall_prob_from_kpts()` 派生：**框 `bw ≥ 1.15×bh` 直接 +0.5**、关键点跨度 `span_x > 1.2×span_y` +0.4、躯干角 >55° +0.3 | `service/realtime.py:201-233` |
| F4 | 关键点可信门槛：可见点（`conf>0.3`）≥6 才 `kpts_ok=True`；**不区分上半身/下半身** | `service/realtime.py:463-471` |
| F5 | 门区现状为**首帧硬编码** `(0, 0.66*height, width, height)`（底部整宽条），`seam_x` 不存在 | `service/realtime.py:528/557` |
| F6 | `SignalEstimator` 在 `keypoints_ok=False` 时把 `fall_prob` 归零；无 IMU 时 `imu_present=False` | `model/signals.py:77-79, 98-100` |
| F7 | `derive_verdict` 的 U3(`faint`) 分支要求 `imu_present` → 实时链路**结构性不可达** | `model/reason.py:158-165` |
| F8 | `trapped` 需 `state==OCCUPIED && person_count≥1 && dwell>阈值`（生产 180 s / demo 8 s） | `model/state_machine.py:271-276`、`model/config.py:33,96` |
| F9 | `pry`（U2）由 `trapped && door_approach > door_thresh(0.60)` 触发 | `model/reason.py:166-167` |
| F10 | `VisionOut` 六字段与 `Decision` 九字段为**锁死区**，字段名/顺序/数量不得增删 | `common/schema.py:43-77`、`realtime_pose_l1.md` RP-006、`NG-RT-08` |
| F11 | `URGENCY_EVENT_MAP`：`0→normal`、`1→estop`、`2→{trapped,pry}`、`3→faint`；`EVENT_TYPES` 五值 | `common/schema.py:25-33` |
| F12 | `/camera/live` 现有 **23 个键**，其中已有 `fall_prob`、**无 `door_approach`**；`test_realtime` 对该集合做**全等断言** | `service/realtime.py:746-779`、`tests/test_realtime.py:60-69` |
| F13 | `check_realtime.py` 对 live 载荷只做 **`required.issubset`**（不锁死），当前 19/19 通过 | `scripts/check_realtime.py:77-80` |
| F14 | 看板实时角标**不含倒地/夹门**；`camBadgeText` 的「倒地」只用于 demo 帧 vision 文本 | `dashboard/index.html:997-1006, 1411-1415` |
| F15 | 看板闸门 `MAX_BYTES = 120*1024`；当前页面 **84,323 B**（余 ≈38.5 KB）；含 `<video>` 1 个、`<canvas>` ≥1、禁止 `https?://|<link|<img>` | `scripts/check_frontend.py:18,96,122-125`、实测 |
| F16 | 本机已存在 `models/yolo11n-pose.onnx`（11,853,451 B）→ `detect_feature_mode()` 返回 L1 | 实测；`service/realtime.py:149-165` |
| F17 | `reason` 有 **13 键白名单 + C3 断言**，未知键直接 `AssertionError` | `model/reason.py:16-32, 252-268` |
| F18 | 实时配置集中在 `service/config.py`，无 `RT_DOOR_ROI` 一项 | `service/config.py:66-77` |

### 0.5 本轮交付边界

| 项 | 本轮（增量规格） | 实现轮 |
|---|---|---|
| 本文档 | **新建** | 按实现回填实测 |
| `docs/spec/realtime_pose_l1.md`、`realtime_camera.md` 等 | **零改动** | 仍零改动 |
| `service/realtime.py` | **零改动** | 新增纯几何函数 + 状态字段（不删 L0/L1） |
| `common/schema.py` | **零改动** | 仍零改动（新字段只进 live 载荷） |
| `dashboard/index.html` | **零改动** | 仅追加上下文文案，37 条断言不删 |
| `tests/test_realtime.py`、`scripts/check_realtime.py` | **零改动** | 同步 key 集合 + 新增纯函数断言 |
| `requirements*.txt`、`models/` | **零改动** | 仍零改动 |

---

## 1. 组件定位

### 1.1 核心职责

本组件负责**在既有 L1 实时链路的特征层，用「人体框 + 17 关键点 + 门区几何」派生「倒地」「卡在门口」两个线索**，实现「不依赖 IMU、不伪造紧急度」的视觉补充判定。

### 1.2 核心输入

1. **上游采集帧**：`service/realtime.py` 采集线程的每帧 `image`（BGR，由 `cap.read()` 得到）。
2. **人体检测结果**：`_PoseDetector.detect(image)` 输出的 `boxes`（每人 `[x,y,w,h]` 像素）与 `kpts`（每人 17×3，`conf` 0~1）。
3. **门区配置**：`RT_DOOR_ROI`（归一化矩形 + 门缝中线 `seam_x`），缺省回落内置默认。
4. **采集墙钟**：`ts`（13 位毫秒），用于计算持续时长 `*_run_ms`。

### 1.3 核心输出

1. **`/api/v1/camera/live` 三个新增键**：`fall`(bool)、`stuck_at_door`(bool)、`door_approach`(0~1 float)。
2. **既有判决链输入**：`VisionOut.fall_prob`（仅此一条进判决；`door_approach` 由 `VisionOut.door_approach` 进判决）。
3. **看板角标文本**：「倒地 —/XX%」「夹门 是/—」等（文案见 5.3）。
4. **诊断 `note` 追加段**：`fall=...`、`stuck=...`、`door_roi=default|configured`（只进 `/camera/live.note`，**不进 `Decision.reason`**）。

### 1.4 职责边界

**本组件不做**：

1. 不做「困在轿厢内久留」判定——那是 `trapped`（`state==OCCUPIED && dwell>阈值`，F8），本文不改其条件。
2. 不做真实门磁/门开关信号——`DEC-02` 明确无真实门信号，门状态只能用视觉代理（F6、`door_open_signal`）。
3. 不升紧急度——无 IMU，本文任何判定都**不得**产生 `urgency=3` / `event_type="faint"`（RP-008、F7、F11）。
4. 不做动作类别识别（挥手/按按钮/扒门分类）——未达 L2，不得声称（`REQ-RT-015/016`）。
5. 不做人脸/身份/去重（`NG-RT-01`）。
6. 不新增 `event_type` 或 `urgency` 取值（除非 `Q-DF-02` 拍板「只增不改」方案，见 5.2.3 影响面）。
7. 不把 `fall` / `stuck_at_door` 写入 `VisionOut`（违反 RP-006 / `NG-RT-08` / F10）。

---

## 2. 领域术语

**倒地（fall）**
: 指画面中某人的**人体框与关键点几何同时呈现「躯干接近水平 + 头部不高于髋部 + 下肢可见」**，且该状态**连续保持 ≥ `fall_persist_sec`（默认 3.0 s）**；单帧或短暂疑似不成立。

**倒地概率（fall_prob）**
: 0~1 的连续量，表示「当前帧几何上有多像倒地」；**不等于**真实倒地概率，且**不得**对外当作准确率使用。

**卡在门口（stuck_at_door）**
: 指某人的**人体框落在门区带内、水平横跨门缝中线、且门区处于「门未真正关上」状态**，并**连续保持 ≥ `stuck_persist_sec`（默认 2.0 s）**。

**门区（door ROI）**
: 画面中「电梯门开合所占的矩形带」，用归一化坐标 `(x1,y1,x2,y2)` 描述；现实例为**底部整宽 34%** 的条带。

**门缝中线（seam_x）**
: 双开门闭合时两扇门相接的竖直线的 x 坐标；**横跨门缝**是「被门夹住」区别于「站在门口」的关键几何。

**门未真正关上**
: 视觉代理定义——门区带内**持续存在人体前景/人框**（人挡住了门），而不是靠真实门磁；对应当前 `door_open_signal` 的口径但**不限于**它。

**持续成立（run）**
: 以毫秒计的条件连续满足时长；由 `RunClock` 语义（`now − since`）计算，断帧/断流时**冻结**而非清零。

**迟滞（hysteresis）**
: 进入判定用高阈值 + 持续时间，解除判定用低阈值 + 释放延时，避免边界帧反复翻转。

**线索级（clue-level）**
: 只作为「可解释线索 + 置信度加权」进入看板，**不单独改变 `trapped` 或 `urgency`**。

---

## 3. 角色与边界

### 3.1 核心角色

- **值班员**：在实时看板上查看「倒地 / 夹门」角标，据此人工核实；本判定不替代人工处置。
- **运维/标定人员**：为每台电梯做一次门区标定（写 `RT_DOOR_ROI`）。

### 3.2 外部系统

- **实时采集线程（`service/realtime._Worker`）**：提供帧、检测框、关键点、墙钟。
- **姿态后端（`_PoseDetector` / onnx 权重）**：提供 `boxes + kpts`；缺失时降级 L0。
- **既有判决链（`SignalEstimator` + `StateMachine` + `derive_verdict`）**：消费 `VisionOut`，产出 `Decision`。
- **看板（`dashboard/index.html`）**：消费 `/camera/live` 与 `/camera/frame`。

### 3.3 交互上下文

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
left to right direction
actor "值班员" as OP
actor "标定人员" as CAL
rectangle "实时倒地/卡门判定\n(特征层增量)" as DF
cloud "USB/内网RTSP 摄像头" as CAM
component "姿态后端\n(yolo11n-pose.onnx)" as POSE
component "SignalEstimator +\nStateMachine (既有)" as B
component "看板 /camera/live" as UI

CAL --> DF : RT_DOOR_ROI 标定（一次/台）
CAM --> DF : 帧流
DF --> POSE : 帧
POSE --> DF : boxes + 17 kpts
DF --> B : VisionOut.fall_prob / door_approach
DF --> UI : fall / fall_prob / stuck_at_door / door_approach
B --> UI : Decision(trapped, urgency≤2)
OP --> UI : 查看角标、人工核实
@enduml
```

---

## 4. DFX 约束

### 4.1 性能

1. 两个判定均为**纯几何 O(人数)** 计算，单帧增量 CPU 预算 **≤ 2 ms**（不得引入第二次模型推理）。
2. 实时链路整体有效帧率仍须 **≥ 8 fps**（沿用 RF-RP-011 / REQ-RT-009），新增计算**不得**造成 `fps_effective` 下降 >10%。
3. 状态结构体常驻内存增量 ≤ 1 KB（每路）。

### 4.2 可靠性

1. 任一帧缺框/缺点位/ROI 解析失败 → 该判定输出 **保持不变或 false**，**不得**崩线程、不得改判决链。
2. 断流（`UNCERTAIN`）期间两个 `*_run_ms` **冻结**，不得因「无数据」被当作「已恢复」（真阳性不得被清零）。
3. 持续时间一律用**墙钟差值**，不得用帧数×名义帧率。

### 4.3 安全性

1. 两个判定**不得**伪造 `IMUEvent`、`urgency=3`、`faint`（RP-008）。
2. 日志**不记关键点坐标数组**、不记帧内容（`C-RT-10`）；只记布尔与计数。
3. 门区配置不含任何凭据；`RT_DOOR_ROI` 属可公开配置。

### 4.4 可维护性

1. 两个判定必须实现为**可独立单测的纯函数**（输入：框序列/关键点/ROI/时间；输出：评分与布尔），不得把逻辑埋进线程循环。
2. `note` 必须能区分 `door_roi=default` 与 `door_roi=configured`，便于现场排障。
3. 阈值必须集中为**具名常量/配置**（`fall_persist_sec`、`stuck_persist_sec`、`kpt_conf`、`overlap_min`、`straddle_min` 等），禁止散落魔数。

### 4.5 兼容性

1. **不得改** `VisionOut` 六字段、`Decision` 九字段、`EVENT_TYPES` 五值、`URGENCY_EVENT_MAP` 四档（F10/F11）。
2. `/camera/live` 键集合**允许新增**（23 → 26），但必须**同一次提交**同步 `tests/test_realtime.py` 全等断言与 `scripts/check_realtime.py` 子集断言。
3. 看板仍**单文件、零外链、零构建**，禁 `<img>`（现有 `https?://|<link|<img` 计数为 0），既有 **37 条断言一条不删**。

---

## 5. 核心能力

### 5.1 倒地判定（fall）

#### 5.1.1 业务规则

**规则 1｜上位门槛：下肢必须可见（本轮修复误报的核心）**
必须同时满足：
1. 髋中点可估：左/右髋（COCO `11/12`）至少 1 点 `conf ≥ kpt_conf(0.35)`；
2. 下肢可见：膝（`13/14`）与踝（`15/16`）四个点中 `conf ≥ 0.35` 的点数 **≥ 2**。
若 1 或 2 不满足 → 该人本帧 **`fall_unknown`**：`fall_prob ≤ 0.30`，且**不参与** `fall_run` 累积。
a. 验收条件：输入「仅上半身入镜（髋/膝/踝全不可见）」→ `fall_prob ≤ 0.30` 且 `fall=False`；输入「站姿全身可见」→ `fall_prob ≤ 0.30` 且 `fall=False`。

**规则 2｜几何四项（加权）**
设 `H` 为画面高、`W` 为画面宽，框 `(x, y, bw, bh)`：
- `G1 = 1 if bw / max(bh,1) ≥ 1.35 else 0`（站≈0.3~0.6，坐≈0.8~1.2，躺≈1.4+）
- `G2 = 1 if trunk_angle ≥ 65° else 0`，`trunk_angle = |atan2(hip_mid_x − sh_mid_x, sh_mid_y − hip_mid_y)|`（度）
- `G3 = 1 if head_y > hip_mid_y else 0`（画面 y 向下；头低于髋）
- `G4 = 1 if hip_mid_y / H ≥ 0.55 else 0`（人倒在下半部）
- `fall_prob_raw = 0.35·G1 + 0.35·G2 + 0.20·G3 + 0.10·G4`
a. 验收条件：合成「躺姿」（`bw/bh=1.6`、躯干角 80°、头低于髋、髋高比 0.7）→ `fall_prob_raw ≥ 0.80`；合成「站姿」→ `fall_prob_raw ≤ 0.20`。

**规则 3｜坐/蹲保护（负向门）**
若「膝在髋下方」（`knee_mid_y − hip_mid_y ≥ 0.12·H`）**且** `trunk_angle < 35°` → 判定为「坐/蹲」，强制 `fall_prob_raw = min(fall_prob_raw, 0.20)`，本帧不参与累积。
a. 验收条件：合成「标准坐姿」（躯干角 10~25°、膝在髋下）→ `fall_prob ≤ 0.20`；此条必须覆盖 F3 的 `bw ≥ 1.15×bh 直接 +0.5` 旧逻辑（旧逻辑在坐姿近景下会给出 ≈0.9）。

**规则 4｜3 秒窗口投票 + 迟滞（沿用 RP-007）**
- 进入：最近 `window_sec=3.0` 的**可评估帧**中，`fall_prob_raw ≥ 0.60` 的占比 ≥ `vote_ratio=0.70` → `fall_prob = 0.90`。
- 保持：`fall` 一旦成立，维持到「占比 < `hold_ratio=0.30` **且** 持续 ≥ `release_sec=1.0`」才解除。
a. 验收条件：注入「疑似 2.5 s 后恢复站立」→ `fall=False` 全程；注入「疑似持续 3.5 s」→ `fall=True` 且 `fall_prob≈0.90`。

**规则 5｜倒地成立需持续 ≥ `fall_persist_sec`（默认 3.0 s）**
`fall_run_ms` 在 `fall_prob > fall_thresh(0.70) && keypoints_ok && 规则1满足` 时累积；`fall_run_ms ≥ 3000` 才置 `fall=True`。
a. 验收条件：持续 3 秒整 → `fall=True`；持续 2.9 秒 → `fall=False`。
b. 追溯：RP-007、`REQ-FUNC-046`、`model/state_machine.py:248-253`（同口径，`fall_run` 复用既有语义）。

**规则 6｜禁止项**
禁止把 `fall=True` 直接映射为 `urgency=3` / `event_type="faint"`；禁止构造 `IMUEvent`。
a. 验收条件：`grep "IMUEvent(" service/realtime*.py` = 0；`grep "faint" service/realtime*.py` 仅出现在注释/禁止性断言中。

#### 5.1.2 交互流程

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
participant "采集帧" as F
participant "姿态后端" as P
participant "倒地判定(纯函数+RunClock)" as D
participant "SignalEstimator" as S
participant "看板" as UI

F -> P : image
P --> D : boxes + kpts
D -> D : 可见性门槛(髋+膝/踝)\n→ 几何四项 → 坐蹲负向门
alt 不可评估
  D --> S : fall_prob ≤ 0.30（不累积）
else 可评估
  D -> D : 3s 投票 + 迟滞 → fall_prob
  D --> S : VisionOut.fall_prob
end
D -> D : fall_run_ms 累积 ≥ 3s → fall=True
D --> UI : /camera/live.fall + fall_prob
S --> UI : Decision(U2 封顶, trapped|pry)
@enduml
```

#### 5.1.3 异常场景

1. **仅上半身入镜**
   a. 触发条件：髋/膝/踝 `conf` 均 < 0.35。
   b. 系统行为：本帧 `fall_unknown`，`fall_prob ≤ 0.30`，不累积 `fall_run`。
   c. 用户感知：角标「倒地 —」，无告警变化。
2. **关键点不可信（逆光/遮挡）**
   a. 触发条件：可见点 < 6（`kpts_ok=False`）。
   b. 系统行为：`SignalEstimator` 将 `fall_prob` 归零（F6），`fall=False`。
   c. 用户感知：角标「倒地 —」。
3. **坐姿/蹲下/系鞋带**
   a. 触发条件：命中规则 3 负向门。
   b. 系统行为：`fall_prob ≤ 0.20`，不累积。
   c. 用户感知：无角标变化。
4. **权重缺失（L0）**
   a. 触发条件：`feature_mode=realtime_heuristic`。
   b. 系统行为：`fall_prob=0.0`、`fall=False`、`keypoints_ok=False`。
   c. 用户感知：`note`「未启用姿态模型」，角标「倒地 —」，**不得显示 0%**。
5. **断流/丢帧**
   a. 触发条件：`uncertain=True` 或连续无新帧。
   b. 系统行为：`fall_run_ms` 冻结，`fall` 保持上值。
   c. 用户感知：「画面中断 · 重连中」。

### 5.2 卡在门口判定（stuck_at_door）

#### 5.2.1 业务规则

**规则 1｜门区与门缝中线必须可配（`RT_DOOR_ROI`）**
- 格式：`"x1,y1,x2,y2,seam_x"`，**归一化到 [0,1]**，逗号分隔，允许 `0.000`~`1.000` 精度。
- 默认值（对应现状硬编码 `(0, 0.66·h, w, h)` + 居中门缝）：
  `RT_DOOR_ROI="0.000,0.660,1.000,1.000,0.500"`。
- 解析失败（缺段/越界/非数字/`x2≤x1`/`y2≤y1`）→ **回落默认值**并置 `door_roi=default`，**不得**崩线程、不得改判决。
- 默认值**只用于演示**；生产环境必须现场标定（见 5.2.2 标定说明）。
a. 验收条件：`RT_DOOR_ROI=""` → `door_roi=default` 且 ROI 等于默认；`RT_DOOR_ROI="0.1,0.5,0.9,1.0,0.4"` → 解析出对应像素矩形；`RT_DOOR_ROI="bad"` → 回落默认且 `note` 含 `door_roi=default`。

**规则 2｜门区带换算**
以**当前帧实际 `width/height`** 换算：`dx1=x1·W`、`dy1=y1·H`、`dx2=x2·W`、`dy2=y2·H`、`seam_x=seam_x·W`；分辨率变化时按比例缩放，**禁止**沿用首帧像素值。

**规则 3｜单帧卡门证据（四条件同时成立）**
对每个检测框 `B=(bx1,by1,bx2,by2)`：
- `inter_w = max(0, min(bx2,dx2) − max(bx1,dx1))`，`inter_area = inter_w × inter_h`
- `overlap = inter_area / max(1, box_area)` → **≥ 0.35**
- `straddle = (bx1 < seam_x < bx2)` 且 `seam_side_ratio = min(seam_x−bx1, bx2−seam_x) / max(1, bx2−bx1)` → **≥ 0.15**（框确实横跨门缝，不是「贴一侧」）
- `door_width_ratio = inter_w / max(1, dx2−dx1)` → **≥ 0.50**（人占门区宽度过半）
- `door_open_proxy = (门区带内人体前景/人框持续存在)`：门区带内 `person_count_in_door ≥ 1` 或 `door_approach ≥ 0.50`
a. 验收条件：合成「框横跨门缝、占门宽 0.6、重叠 0.6、门区有人」→ `stuck_raw=True`；合成「站在门侧、未跨缝」→ `stuck_raw=False`；合成「门区无人」→ `stuck_raw=False`。

**规则 4｜持续 ≥ `stuck_persist_sec`（默认 2.0 s）才成立**
`stuck_run_ms` 在 `stuck_raw=True` 时累积，`≥2000` 置 `stuck_at_door=True`；解除需连续 `release_sec=1.0` 不满足。
a. 验收条件：`stuck_raw` 持续 2.1 s → `stuck_at_door=True`；持续 1.9 s → `False`；成立后短暂 0.5 s 抖动 → 仍 `True`。

**规则 5｜多人时取「任一人成立」**
`stuck_at_door = any(person_i.stuck)`；同时输出 `stuck_person_index`（仅日志，不对外）。

**规则 6｜与 `trapped` / `person_count` 的关系**
`stuck_at_door` **不参与** `trapped` 计算（`trapped` 仍由 `OCCUPIED + dwell` 决定），**不修改** `person_count`，**不改变**状态机复位通道。
a. 验收条件：注入「stuck=True 且 dwell 未达阈值」序列 → `trapped=False` 不变；`person_count` 与未加判定时逐帧相等。

**规则 7｜禁止项**
禁止为卡门新增 `urgency` 档位；禁止在无法确定门区时输出 `stuck_at_door=True`（未标定必须为 `False` 或标注 `door_roi=default` 的低置信线索，见 `Q-DF-01`）。

#### 5.2.2 门区标定说明（`RT_DOOR_ROI`）

1. **取材**：在实拍画面中截取一帧「门已关闭」与一帧「门开启」的对照帧。
2. **确定矩形**：框住门扇开合所占区域（含门槛），记为 `(x1,y1,x2,y2)` 像素，再除以画面 `W/H` 归一化。
3. **确定门缝**：双开门闭合接缝的竖直 x（单开门取门扇边缘与门框的贴合线），归一化。
4. **写入**：`RT_DOOR_ROI="x1,y1,x2,y2,seam_x"`；重启实时线程生效。
5. **校验**：`/camera/live.note` 出现 `door_roi=configured`；在门区带内站人时 `door_approach` 明显上升。
6. **落盘边界**：标定产物**只写本地标定配置**，**禁止**写 `common/`、`results/`、`data/labels/`（`C-RT-07`）；标定对照帧不得进实时链路留存。

#### 5.2.3 事件映射（不新增枚举为前提）

**方案 A（默认，推荐）**：**零契约改动**
- 卡门**不新增** `event_type`，不上报独立事件。
- 当 `stuck_at_door=True` 且既有判决已为 `trapped`（U2）时，在 `/camera/live.note` 追加 `stuck_at_door=true` 与看板角标「夹门」；
- 若同时 `door_approach > door_thresh(0.60)`，既有 `pry`（U2）自然成立，语义近似「扒门求助」，可解释为「门口受困」，**不改 `reason` 文案**。

**方案 B（需拍板 `Q-DF-02`）：只增不改**
- `EVENT_TYPES` 追加 `"stuck"`；`URGENCY_EVENT_MAP[2]` 追加 `"stuck"`。**影响面**：`common/schema.py`（`EVENT_TYPES`/`URGENCY_EVENT_MAP`）、`tests/test_schema_contract.py` 快照、`model/reason.py` 的 `assert_pair_legal` 与 `_confidence` 分支、`dashboard/index.html` 的 `CAM_EVT`/`CAM_EVT_URG`、`scripts/check_camera.py`/`check_frontend.py` 中事件文案断言、`service/upload_features.py` 与 `vision/rules.py` 的事件映射。**不新增** urgency 值。

**方案 C**：只显示不上报（仅 `/camera/live` 字段 + 看板角标）。

#### 5.2.4 交互流程

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
participant "采集帧" as F
participant "姿态后端" as P
participant "门区解析\n(RT_DOOR_ROI)" as R
participant "卡门判定(纯函数+RunClock)" as D
participant "看板" as UI

F -> R : width/height
R --> D : dx1,dy1,dx2,dy2,seam_x
F -> P : image
P --> D : boxes + kpts
D -> D : 重叠≥0.35 + 跨缝≥0.15\n+ 占门宽≥0.50 + 门区有人
D -> D : stuck_run_ms ≥ 2s → stuck_at_door
D --> UI : live.stuck_at_door / door_approach
note over D : 不改变 trapped / person_count
@enduml
```

#### 5.2.5 异常场景

1. **未标定（默认 ROI）**
   a. 触发条件：`door_roi=default`。
   b. 系统行为：按默认底部整宽判定；若 `Q-DF-01` 选「未标定不启用」，则 `stuck_at_door` 恒 `False` 并 `note` 标注。
   c. 用户感知：「门区未标定，夹门线索不可用」。
2. **门区配置非法**
   a. 触发条件：`RT_DOOR_ROI` 格式错误。
   b. 系统行为：回落默认 + WARN 1 行（合并）。
   c. 用户感知：`note` 含 `door_roi=default`。
3. **门区被完全遮挡**
   a. 触发条件：门区无前景/无框。
   b. 系统行为：`door_open_proxy=False` → `stuck_raw=False`；`stuck_run_ms` 冻结不累积。
   c. 用户感知：角标「夹门 —」。
4. **分辨率切换（RTSP 中途变分辨率）**
   a. 触发条件：`width/height` 变化。
   b. 系统行为：按规则 2 重新换算 ROI，**不重置** `stuck_run_ms`（避免误清）。
   c. 用户感知：无感。
5. **重连后第一帧**
   a. 触发条件：`RECONNECTING → LIVE`。
   b. 系统行为：`stuck_run_ms` 冻结 3 s 观察窗后再累积（避免误闪）。
   c. 用户感知：无感。

### 5.3 输出字段与看板呈现

#### 5.3.1 `/api/v1/camera/live` 键集合（23 → 26）

新增三键（**只增不改**）：

| 键 | 类型 | 取值 | 约束 |
|---|---|---|---|
| `fall` | `bool` | `true/false` | 仅在 `fall_run_ms ≥ fall_persist_sec` 时为 `true`；L0 恒 `false` |
| `stuck_at_door` | `bool` | `true/false` | 仅在 `stuck_run_ms ≥ stuck_persist_sec` 时为 `true`；未标定按 `Q-DF-01` |
| `door_approach` | `float` | `0.00~1.00` | 两位小数；L0 时仍可用前景占门区比近似 |

- `fall_prob` 已存在，语义升级为新几何派生值。
- **禁止**新增 `stream_url`、设备索引以外的敏感键；不得改既有 23 键名。
- `state=DISABLED` 时三键分别为 `false/false/0.00`（不得为 `null`，避免前端 `??` 分支歧义）。

#### 5.3.2 `source_item()`（可选 P1）

实时源 item 建议追加 `fall` / `stuck_at_door` 两键，供看板在 `sources` 路径下也能显示；`sources` **顶层键仍为 4 个**（`AMEND-RT-03`），不得新增顶层键。

#### 5.3.3 看板角标文案

| 状态 | 角标文本（追加在实时角标尾部） |
|---|---|
| L1 且 `fall=false` | `倒地 —`（不得显示 `0%`） |
| L1 且 `fall=true` | `疑似倒地 XX%`（XX=`round(fall_prob·100)`） |
| L0 | `倒地 —` |
| `stuck_at_door=true` | `夹门！` |
| `stuck_at_door=false` | `夹门 —` |
| `door_roi=default` | 状态条尾注「门区未标定」 |

约束：
1. **不删**既有 37 条断言；仅追加「夹门」/「疑似倒地」字面量断言（≥1）。
2. 保持**单文件、零外链、零构建**；`https?://|<link|<img` 计数必须仍为 **0**（页面用 `<canvas>`，**不得**引入 `<img>` 接 MJPEG）。
3. 体积上限 `MAX_BYTES=120×1024`；当前 84,323 B，净增 **≤ 2 KB**。
4. 文案不得出现「检测到异常」「疑似困人」「请及时处理」等禁用话术（`REQ-EXPL-007`）。
5. 角标缺值一律「—」，**不得**用 `0%` 冒充（`R-RP-07`）。

#### 5.3.4 `note` 追加段

`/camera/live.note` 允许追加**机器可读片段**（仅 note，不进 `Decision.reason`，F17）：

```text
fall=0/1 fall_prob=0.90 stuck_at_door=0/1 door_approach=0.62 door_roi=default|configured
```

**禁止**把 `stuck_at_door` / `fall` 写入 `Decision.reason`（会命中 13 键白名单 C3 断言，F17）。

---

## 6. 数据约束

### 6.1 实时输出载荷（`/camera/live`）

1. **键数**：`26`（既有 23 + `fall`/`stuck_at_door`/`door_approach`）。
2. **`fall` / `stuck_at_door`**：必须是 JSON 布尔，不得为 `0/1` 或字符串。
3. **`door_approach` / `fall_prob`**：必须 `0.0 ≤ v ≤ 1.0`，保留 2 位小数。
4. **`note`**：必须含码位片段，且 L0 时必须含「未启用姿态模型」。
5. **`person_count`**：仍 `0~8`，语义与取值不变。

### 6.2 门区 ROI 配置（`RT_DOOR_ROI`）

1. **格式**：`"x1,y1,x2,y2,seam_x"`，5 段，逗号分隔，归一化。
2. **范围**：每段 `0.000~1.000`；`x2 > x1`；`y2 > y1`；`x1 ≤ seam_x ≤ x2`。
3. **默认**：`"0.000,0.660,1.000,1.000,0.500"`，并在 `note` 标注 `door_roi=default`。
4. **生效**：实时线程启动时读取一次；运行期变更需重启线程（本轮不要求热更新）。
5. **隐私**：不含凭据、不含绝对路径。

### 6.3 判定状态（`LiveStatus` 增量字段）

| 字段 | 类型 | 语义 |
|---|---|---|
| `fall` | `bool` | 倒地线索成立（≥3 s） |
| `fall_run_ms` | `int` | 连续疑似时长；断流冻结 |
| `stuck_at_door` | `bool` | 卡门线索成立（≥2 s） |
| `stuck_run_ms` | `int` | 连续卡门证据时长；断流冻结 |
| `door_approach` | `float` | 门区贴门程度 |
| `door_roi` | `str` | `default` / `configured` |

约束：这些状态**只存内存**、不落盘；不得进入 `VisionOut`。

---

## 7. 需求条目

> 分布：**P0 = 10 条**（001-010）、**P1 = 4 条**（011-014）、**P2 = 2 条**（015-016）。

### 7.1 倒地判定

**REQ-DF-001｜[状态驱动]｜P0｜倒地必须持续 ≥3s 才成立**
当且仅当 `fall_prob > fall_thresh(0.70) && keypoints_ok && 下肢可见门槛满足` 连续保持 `fall_persist_sec`（默认 **3.0 s**）时，系统必须置 `fall=true`；单帧或 <3 s 的疑似倒地必须保持 `fall=false`。

- 验收：`[机器/纯函数]` 注入 2.9 s 疑似序列 → `fall=false`；注入 3.1 s → `fall=true`；`[机器]` `fall_persist_sec == 3.0` 可查；`[需真人真摄像头]` 真人倒地 20 次，事件级命中率单独统计。
- 追溯：RP-007、`REQ-FUNC-046`、`model/state_machine.py:248-253`、`model/config.py:41`。

**REQ-DF-002｜[普遍]｜P0｜必须修复坐姿/仅上半身入镜误报**
系统的倒地几何必须满足：① 髋中点可估且下肢（膝/踝）可见点 ≥2，否则 `fall_prob ≤ 0.30` 且不累积；② 躯干角门槛提升至 **65°**；③ 命中「坐/蹲负向门」时 `fall_prob ≤ 0.20`；④ 不得保留「`bw ≥ 1.15×bh` 直接 +0.5」这类会单独把坐姿/近景上半身推到高值的判据。

- 验收：`[机器/纯函数]` 合成「标准坐姿」关键点 → `fall_prob ≤ 0.20`；合成「仅上半身框（宽>高、髋/膝/踝不可见）」→ `fall_prob ≤ 0.30`；`[机器]` 代码审查 `_fall_prob_from_kpts` 的 `bw>=bh*1.15 → +0.5` 分支已移除或降权到 <0.20；`[需真人真摄像头]` 坐姿/弯腰各 20 次，`fall=false` 比例 ≥95%。
- 追溯：F3、F4、R-RP-04、`REQ-RP-007`、`vision/config.py:FallConfig`。

**REQ-DF-003｜[状态驱动]｜P0｜无 IMU 封顶 U2，倒地不得升 U3**
系统必须保证倒地判定**不产生** `urgency=3` / `event_type="faint"`：实时链路传空 IMU，倒地只作为 `fall_prob`（进置信度加权）与 `fall`（看板线索）呈现；禁止构造 `IMUEvent`、禁止强改 `event_type`。

- 验收：`[机器]` 全量判决 `urgency ≤ 2` 且 `event_type ∈ {trapped,pry}`；`[机器]` `grep "IMUEvent(" service/realtime*.py == 0`；`[机器]` `fall=true` 序列驱动判决仍 `urgency=2`；`[机器]` `faint` 仅在禁止性断言注释中出现。
- 追溯：RP-008、`REQ-RT-024`、F7、F11、`model/fuse.py:145-148`、`NG-RT-06`。

**REQ-DF-004｜[状态驱动]｜P0｜倒地成立后必须在 U2 内可解释呈现**
当 `fall=true` 时，系统必须在 `/camera/live` 暴露 `fall=true` + `fall_prob`，并在 `note` 追加 `fall=1`；若已 `trapped`，其 `confidence` 通过既有 `conf_w_fall` 通道自然加权（不新增字段）；禁止为倒地单独伪造事件。

- 验收：`[机器]` `fall=true` → `payload["fall"] is True` 且 `0.7 ≤ fall_prob ≤ 1.0`；`[机器]` `note` 含 `fall=1`；`[机器]` `Decision.reason` 中不出现 `fall_` 新键（13 键白名单不破）。
- 追溯：F17、`model/reason.py:122-134`、RP-006、`REQ-RP-008`。

### 7.2 卡门判定与门区

**REQ-DF-005｜[普遍]｜P0｜门区 ROI 必须可配且格式固定**
系统必须支持 `RT_DOOR_ROI="x1,y1,x2,y2,seam_x"`（归一化 5 段），缺省回退默认 `"0.000,0.660,1.000,1.000,0.500"`；非法值必须回落默认并在 `note` 标 `door_roi=default`；门区必须按当前帧 `width/height` 换算，禁止沿用首帧像素。

- 验收：`[机器]` 默认值解析出 `(0,0.66H,W,H)` 且 `seam_x=0.5W`；`[机器]` 非法串 `"bad"` → 回落 + `door_roi=default` + 不抛异常；`[机器]` 自定义 ROI 下 `door_approach` 随配置变化；`[需门区标定]` 现场标定后 `door_roi=configured` 且卡门命中率达标。
- 追溯：RP-013、`REQ-RT-014`、F5、F18、`vision/config.py:DoorRoi`、`REQ-SW-005`（角标联动）。

**REQ-DF-006｜[状态驱动]｜P0｜卡门必须「门区 + 横跨门缝 + 门未真关」三证同时成立**
当某人体框满足：`重叠 ≥ 0.35` **且** `跨缝（bx1<seam_x<bx2）且两侧各 ≥15%` **且** `占门宽 ≥ 0.50` **且** `门区有人/门未真关代理成立`，并连续 ≥ `stuck_persist_sec（2.0 s）` 时，系统必须置 `stuck_at_door=true`；任一条件不满足必须为 `false`。

- 验收：`[机器/纯函数]` 四条件合成正例 → `true`；缺任一条（站立门侧/门区无人/框未跨缝/框占门宽 <0.5）→ `false`；`[机器]` 1.9 s → `false`、2.1 s → `true`；`[需真人真摄像头]` 真人卡门 10 次，`stuck_at_door=true` 且无误报「正常进出」≥8 次判对。
- 追溯：`DEC-02`、F6、RP-013、`REQ-RT-024`。

**REQ-DF-007｜[普遍]｜P0｜不得改 VisionOut / Decision / 事件枚举**
系统**禁止**在 `VisionOut` 增删字段、**禁止**在 `Decision` 增删字段、**禁止**新增 `event_type` 或 `urgency` 取值（除非 `Q-DF-02` 拍板「只增不改」方案 B）；新判定只允许出现在 `/camera/live` 与看板。

- 验收：`[机器]` `asdict(VisionOut(...)).keys()` 逐项等于六字段；`[机器]` `set(EVENT_TYPES) == {"normal","estop","trapped","pry","faint"}`；`[机器]` `URGENCY_EVENT_MAP` 四档不变；`[机器]` `git diff --numstat common/schema.py` 删除列 = 0；`[机器]` `test_schema_contract` 11 项全绿。
- 追溯：F10、F11、`NG-RT-08`、`REQ-DATA-001`、RP-006。

**REQ-DF-008｜[状态驱动]｜P0｜去抖与迟滞必须显式**
两个判定必须使用「进入需持续时长 + 解除需低阈值与释放延时」的迟滞：倒地 `release_ratio=0.30` / `release_sec=1.0`；卡门 `release_sec=1.0`；`*_run_ms` 在断流/丢帧时**冻结**而非清零，重连后观察 3 s 再累积。

- 验收：`[机器]` 成立后注入 0.5 s 抖动 → 布尔不翻转；`[机器]` 注入 `uncertain=True` 帧 → `*_run_ms` 不增长也不归零；`[机器]` 参数常量可查且默认符合本表。
- 追溯：RP-012、`REQ-RT-011`、`vision/temporal.py:FanFilter/DoorFilter`（同口径参考）。

### 7.3 输出、降级与性能

**REQ-DF-009｜[普遍]｜P0｜性能不得退化（≥8 fps）**
新增两个判定的单帧计算必须 ≤ 2 ms 且不得引入第二次推理；实时链路有效帧率仍须 ≥8 fps，`frames_dropped/frames_read ≤ 0.2`。

- 验收：`[机器]` 用预置 mp4 跑 60 s，`fps_effective ≥ 8` 且与基线相比下降 ≤10%；`[机器]` 单帧几何函数压测 100 次平均 ≤ 2 ms；`[需真人真摄像头]` 1080p@25 输入 60 s 平均 ≥8 fps。
- 追溯：`REQ-RP-011`、`REQ-RT-009/011`、`G-RT-01`。

**REQ-DF-010｜[状态驱动]｜P0｜L0/缺权重必须不伪造**
当 `feature_mode=realtime_heuristic`（依赖/权重不可用）时，`fall=false`、`fall_prob=0.0`、`keypoints_ok=False`；`stuck_at_door` 若启用必须用前景近似并标注低置信（`stuck_conf=l0`），且 `note` 必须含「未启用姿态模型」；任何降级不得崩进程。

- 验收：`[机器]` 屏蔽 `models/` 后启动 → `fall=false`、`fall_prob=0.0`、`note` 含「未启用姿态模型」、`/camera/live` 200；`[机器]` L0 下 `stuck_at_door` 不得为 `true` 且 `note` 未标 `stuck_conf=l0`（若已实现近似）；`[机器]` `RT_POSE_UNAVAILABLE` 仍可触发。
- 追溯：`REQ-RP-009`、`REQ-RT-013/017/018`、F6。

### 7.4 看板与配置

**REQ-DF-011｜[事件驱动]｜P1｜看板角标显示两个线索且不破既有断言**
当实时画面进入 `RT_ON` 且收到 `/camera/live` 时，看板必须显示 `倒地 —/XX%` 与 `夹门 —/夹门！`；缺值用「—」，不得出现 `0%` 伪值；既有无外链、无 `<img>`、单文件约束保持，37 条断言一条不删。

- 验收：`[机器]` `check_frontend.py` 既有断言全过 + 新增「夹门」字面量断言 ≥1；`[机器]` `https?://|<link|<img` 计数 = 0；`[机器]` 体积 ≤120 KB 且净增 ≤2 KB；`[人工]` 实时画面角标与 payload 一致。
- 追溯：F14、F15、`REQ-SW-005`、`REQ-RT-027`、`AMEND-RT-06`。

**REQ-DF-012｜[状态驱动]｜P1｜卡门事件映射必须在既有枚举内可解释**
默认采用**方案 A**：卡门不新增 `event_type`，仅在 `/camera/live.note` 与看板角标呈现；若已 `trapped` 且 `door_approach>0.60`，走既有 `pry`（U2）语义；**禁止**在未拍板前新增 `stuck` 枚举。

- 验收：`[机器]` `note` 含 `stuck_at_door=1`；`[机器]` `stuck=true` 时 `event_type` 仍 ∈ {trapped,pry}；`[机器]` 若实现方案 B，`URGENCY_EVENT_MAP[2]` 含 `stuck` 且 `check_schema_contract` 快照同步（P1 条件项）。
- 追溯：F9、F11、F17、`Q-DF-02`。

**REQ-DF-013｜[普遍]｜P1｜卡门与 trapped / person_count 的关系必须解耦**
`stuck_at_door` 不得参与 `trapped` 计算、不得修改 `person_count`、不得触发/阻断状态机复位；`trapped` 仍严格由 `OCCUPIED + dwell` 决定。

- 验收：`[机器]` 注入 `stuck=true` 且 `dwell<阈值` → `trapped=false`；`[机器]` 开关卡门判定前后 `person_count` 序列逐帧相等；`[机器]` `grep "def .*dwell|empty_run" service/realtime*.py == 0`（`C-RT-05` 不破）。
- 追溯：F8、`C-RT-05`、`REQ-RT-022`、`model/state_machine.py:271-276`。

**REQ-DF-014｜[普遍]｜P1｜门区标定必须可操作且不污染冻结区**
系统必须提供可执行的门区标定步骤（5.2.2），标定产物只写本地配置，不得写 `common/`、`results/`、`data/labels/`，不得把标定帧纳入实时链路留存。

- 验收：`[人工]` 按 5.2.2 六步完成一台电梯标定并复现 `door_roi=configured`；`[机器]` 标定前后 `git status --short` 不含三个冻结目录。
- 追溯：RP-013、`C-RT-07`、`DEC-02`。

### 7.5 加分项

**REQ-DF-015｜[普遍]｜P2｜事件级评测口径**
当具备真人样本时，倒地与卡门必须以**事件级** precision/recall 评测（命中窗口：事件开始时刻 ±2 s），样本 ≥20 次（倒地）/ ≥10 次（卡门），并注明档位、权重、设备、标注人。

- 验收：`[需真人真摄像头]` 输出事件级指标表，注明适用档位与样本量；`[人工]` 数字不得用于对外宣称「准确率」以外的场景。
- 追溯：`Q-RP-05`、`REQ-RT-016`、4.4 准确率口径。

**REQ-DF-016｜[普遍]｜P2｜关键点骨架叠加（可选）**
看板可在实时画面上叠加「倒地 / 卡门」命中者的框与关键点，用于人工复核；不得因此引入外链库或 `<img>`。

- 验收：`[人工]` 骨架叠加与判定一致，关闭后角标仍工作。
- 追溯：F14、`REQ-RT-027`、`REQ-DF-011`。

---

## 8. 验收、追溯、风险与待拍板

### 8.1 三类验收判据

| 类别 | 含义 | 覆盖需求 |
|---|---|---|
| **`[机器/纯函数]`** | 无需设备/权重，注入合成框与关键点序列即可断言 | `REQ-DF-001/002/005/006/007/008` 的纯函数项、`REQ-DF-011` 的闸门项、`REQ-DF-013` |
| **`[需依赖+权重]`** | 需 `models/yolo11n-pose.onnx` 实推理才能验证档位/产出 | `REQ-DF-001/004` 的实推理项、`REQ-DF-009` 的 fps 项 |
| **`[需真人真摄像头]`** | 需真人、真轿厢、真实卡门/倒地场景 | `REQ-DF-002/006/015` 的真实复核、`REQ-DF-009` 的 1080p 项 |
| **`[需门区标定]`** | 需现场完成 `RT_DOOR_ROI` 标定 | `REQ-DF-005/006/014` 的现场项 |

> **诚实口径**：本机只能跑 `[机器/纯函数]` 与部分 `[需依赖+权重]`（权重已在库）；`[需真人真摄像头]` 与 `[需门区标定]` 在完成前**一律视为未验证**，禁止用注入桩冒充端到端。

### 8.2 追溯矩阵

| 需求 | 优先级 | 追溯到 |
|---|---|---|
| REQ-DF-001 | P0 | RP-007、`REQ-FUNC-046`、`model/state_machine.py:248-253` |
| REQ-DF-002 | P0 | F3/F4、`R-RP-04`、`vision/config.py:FallConfig` |
| REQ-DF-003 | P0 | RP-008、`REQ-RT-024`、F7、`model/fuse.py:145-148` |
| REQ-DF-004 | P0 | F17、`model/reason.py:122-134`、RP-006 |
| REQ-DF-005 | P0 | RP-013、F5/F18、`vision/config.py:DoorRoi` |
| REQ-DF-006 | P0 | `DEC-02`、F6、`REQ-RT-014` |
| REQ-DF-007 | P0 | F10/F11、`NG-RT-08`、`REQ-DATA-001` |
| REQ-DF-008 | P0 | RP-012、`REQ-RT-011` |
| REQ-DF-009 | P0 | `REQ-RP-011`、`REQ-RT-009/011` |
| REQ-DF-010 | P0 | `REQ-RP-009`、`REQ-RT-013/017/018` |
| REQ-DF-011 | P1 | F14/F15、`REQ-SW-005`、`REQ-RT-027` |
| REQ-DF-012 | P1 | F9/F11/F17、`Q-DF-02` |
| REQ-DF-013 | P1 | F8、`C-RT-05`、`REQ-RT-022` |
| REQ-DF-014 | P1 | RP-013、`C-RT-07` |
| REQ-DF-015 | P2 | `Q-RP-05`、`REQ-RT-016` |
| REQ-DF-016 | P2 | F14、`REQ-RT-027` |

### 8.3 风险登记

| 编号 | 风险 | 触发条件 | 影响 | 缓解 |
|---|---|---|---|---|
| **R-DF-01** | **门区默认值与现场不符** | 未标定直接用默认底部 34% 条带 | 卡门全漏或全误报 | 默认标注 `door_roi=default`；生产前必须标定（`Q-DF-01`）；标定后复验 |
| **R-DF-02** | **「正常进出/超载拥挤」被误判夹门** | 门口站立/多人挤在门区 | 误报「夹门」 | 跨缝 + 两侧各 ≥15% + 占门宽 ≥50% 三重约束；持续 ≥2 s；不参与 `trapped` |
| **R-DF-03** | **倒地仍只是几何近似，被当成「倒地检测」** | UI/答辩话术夸大 | 虚假宣称、信任受损 | 只称「倒地线索」；不给准确率数字；`R-RP-07` 同口径 |
| **R-DF-04** | **画面镜像/翻转/鱼眼畸变导致跨缝失效** | RTSP 相机镜像、镜头畸变 | 跨缝判据失效 | 归一化 + 首帧宽高；标定后人工核验跨缝；必要时只留「重叠+占门宽」降级判据 |
| **R-DF-05** | **新增 3 键撞既有 23 键全等断言** | 只改实现不改测试 | `test_realtime` 立刻红 | 同一次提交同步 `tests/test_realtime.py` expected 集合与 `check_realtime.py` required；文档已登记 |
| **R-DF-06** | **看板体积/断言红线被破** | 新增文案过多或引入 `<img>` | `check_frontend` 红、违反 C-RT-08 | 净增 ≤2 KB；只用文本角标；`https?://|<link|<img` 保持 0 |
| **R-DF-07** | **断流期间持续计时被清零** | 重连逻辑把 `*_run_ms` 重置 | 真阳性丢失/误清零 | 断流冻结、重连 3 s 观察窗；与 `REQ-DF-008` 同实现 |

### 8.4 待拍板点

| 编号 | 待拍板问题 | 影响 | 建议倾向 | 谁拍板 |
|---|---|---|---|---|
| **Q-DF-01** | **门区 ROI 默认值是否可用？生产是否必须现场标定后才启用卡门？** | 决定「开箱即用」与「误报率」的权衡 | 默认值仅用于演示与联调；**生产未标定 → `stuck_at_door` 恒 false 并标 `door_roi=default`**，标定后启用 | 项目负责人 + 现场实施 |
| **Q-DF-02** | **`stuck` 事件如何映射紧急度？**（A 复用 `pry`(U2) + note 标注 / B 新增 `event_type="stuck"` 只增不改 / C 只显示不上报） | 决定是否改 `common/schema.py` 与影响面 | **A**（零契约改动，`pry` 语义最近）；若必须独立语义再走 B，并列影响面（5.2.3） | 项目负责人 + 契约负责人 |
| **Q-DF-03** | **倒地是否「可显示但不上报」？** | 决定是否影响 `/alerts` 与人工处置负担 | **推荐：可显示、不上报**（无 IMU，避免把线索当告警）；只通过 `confidence` 加权与角标呈现 | 项目负责人 |
| **Q-DF-04** | **「门未真正关上」证据来源？**（A 门区持续有人 / B 复用 `door_open_signal` / C 两者与） | 决定灵敏度与误报 | **A 为主、B 为辅**；C 更严但可能漏报真实夹门 | 项目负责人 |
| **Q-DF-05** | **是否把 `stuck_at_door` / `fall` 写进 `Decision.reason`？** | 会破 13 键白名单（C3 断言） | **不写**；只进 `note` 与看板，避免改 `model/reason.py` 白名单 | 项目负责人 + 契约负责人 |
| **Q-DF-06** | **是否采用事件级指标（≥20/≥10 样本）验收？** | 决定验收成本与口径 | 采用（沿用 `Q-RP-05`） | 项目负责人 + 标注人员 |

### 8.5 决策登记

| 编号 | 决策 | 结论 |
|---|---|---|
| **DEC-DF-01** | 判定输入 | 只用「人体框 + 17 关键点 + 门区几何」，不新增模型、不依赖 IMU |
| **DEC-DF-02** | 契约边界 | 新字段只进 `/camera/live`（23→26）与看板；`VisionOut`/`Decision`/枚举零改动 |
| **DEC-DF-03** | 紧急度 | 无 IMU → 两判定均封顶 U2，禁 U3/`faint`，禁伪造 |
| **DEC-DF-04** | 持续性 | 倒地 ≥3 s、卡门 ≥2 s 才成立；断流冻结、释放延时 1 s |
| **DEC-DF-05** | 误报修复 | 下肢可见门槛 + 躯干角 65° + 坐蹲负向门，替代旧「框宽>高 +0.5」逻辑 |

---

## 附录 A · 建议默认参数（实现轮可调，非契约）

| 参数 | 默认 | 说明 |
|---|---|---|
| `fall_persist_sec` | 3.0 | 沿用 `model/config.py:41` |
| `fall_thresh` | 0.70 | 沿用 `ThresholdConfig` |
| `window_sec` / `vote_ratio` / `hold_ratio` | 3.0 / 0.70 / 0.30 | 沿用 `vision/config.py:FallConfig` |
| `release_sec`（倒地） | 1.0 | 迟滞解除 |
| `kpt_conf` | 0.35 | 关键点可见门槛（略严于现状 0.30） |
| 下肢可见点 | ≥2 | 膝/踝四点中 |
| `trunk_angle_min` | 65° | 躯干与竖直夹角 |
| `bw_bh_min` | 1.35 | 框宽高比 |
| `hip_y_ratio_min` | 0.55 | 髋中点 y / 画面高 |
| `stuck_persist_sec` | 2.0 | 卡门持续 |
| `overlap_min` | 0.35 | 框∩门区 / 框面积 |
| `seam_side_min` | 0.15 | 门缝两侧各占框宽 |
| `door_width_min` | 0.50 | 框∩门区宽 / 门区宽 |
| `release_sec`（卡门） | 1.0 | 迟滞解除 |
| `RT_DOOR_ROI` 默认 | `0.000,0.660,1.000,1.000,0.500` | 底部 34% 整宽 + 居中门缝 |

**A.1 判定数据流（时序示意）**

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
participant "帧" as F
participant "检测" as P
participant "倒地判定" as DF
participant "卡门判定" as DS
participant "判决链(既有)" as B
participant "/camera/live" as L
participant "看板" as UI

F -> P : image
P --> DF : boxes+kpts
P --> DS : boxes+kpts
DF --> B : VisionOut.fall_prob
DS --> B : VisionOut.door_approach
DF --> L : fall / fall_prob
DS --> L : stuck_at_door / door_approach
B --> UI : Decision(U2)
L --> UI : 角标「倒地 / 夹门」
@enduml
```

## 附录 B · docs/spec 目录清单（本文落盘时点）

```text
docs/spec/
├── camera.md                        既有（只读）
├── camera_baseline.txt              既有（只读）
├── camera_tasks.md                  既有（只读）
├── design.md                        既有（只读）
├── frontend.md                      既有（只读）
├── frontend_realtime_switch.md      既有（只读）
├── integration.md                   既有（只读）
├── realtime_camera.md               既有（只读，本文只引用）
├── realtime_pose_l1.md              既有（只读，本文只引用）
├── realtime_door_stuck_fall.md      ★ 本文新增
├── requirement.md                   既有（只读）
├── supplement_ac.md                 既有（只读）
├── tasks.md                         既有（只读）
├── upload_video.md                  既有（只读）
├── upload_video_design.md           既有（只读）
└── upload_video_tasks.md            既有（只读）
```

> 本文为 `docs/spec/` 下**唯一新增文件**；其余 15 个文件零改动。