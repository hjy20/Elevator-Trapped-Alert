# Elevator-Trapped-Alert · 电梯困人主动预警

> 不换电梯、不加布线，用**轿厢内视觉 + 电梯运行信号**判断"是否有人被困"，
> 输出**可解释的告警**：哪台电梯、几个人、发生了什么、为什么报警、怎么处置。
>
> 现有电梯物联网采集的是"**机器故障**"，我们采集的是"**人的处境**"。

华为 ICT 大赛 · 赛题 1「基于华为云产品打造 AI 创新应用」
华为云 ECS（FastAPI + 六页运营控制台）+ RDS for MySQL（告警落库）+ Redis（去重 / 最新状态）+ 码道 CodeArts（开发与部署）。

> **当前版本（`mason` 分支）**：六页运营控制台 + 视觉 / 服务 / 上传改进。
> v2 合并点 `311773a` 把 main 上 25 个提交的成果整体并入 mason；
> v3 在这一版之上并入 A/C 侧本机已验证的修复（ONNX 自动选路、关键点质量门控、人数保持、
> 关键点来源溯源、TTA 坐标回映射、竖屏上传、前端检查同步），并清理 IDE / 工具残留。
> 旧版 `aad21de`（「[C] 看板重做」）完整保留在历史链上；版本对照与文件级回退见
> [`docs/VERSION_HISTORY.md`](docs/VERSION_HISTORY.md)。

---

## 数据流

```
视频帧 ──► A: vision/  ──► VisionOut ──┐
                                        ├──► B: model/ ──► Decision ──► C: POST /api/v1/edge/report
IMU 窗口 ─► B: model/  ──► IMU 事件 ───┘                                    │
                                                                            ▼
                                                          RDS/Redis 落库 + 去重
                                                                            │
                                                                            ▼
                                              dashboard/ 六页运营控制台（2s 轮询 + 画面同步）
```

三人各自只碰自己的目录，`common/schema.py` 是全队唯一契约（锁定，勿改）。

---

## 登录与权限

入口仍是 `dashboard/index.html`。未登录时只显示登录页，**不会启动后台外壳、摄像头采集或视频引擎**。

- 管理员账号：**`root` / `root`**
- 会话写在 `sessionStorage`：刷新页面保持登录，关闭标签页即失效；右上角「退出」返回登录页。
- 这是**前端演示门禁**，不是服务端鉴权：接口仍按原契约开放。真实部署时请把登录与权限校验放到服务端。

<img src="docs/images/dashboard-login.png" width="520" alt="管理员登录">

---

## 六页运营控制台

登录后由 `js/ops.js` 构建外壳：左侧固定功能导航 + 顶栏（面包屑 / 搜索 / DEMO / 时钟 / 通知 / 退出 / root），页面在单页内切换，不引入任何前端框架、无构建步骤、零外链。

| 页面 | 主要内容 | 数据来源 |
|---|---|---|
| **运营总览** | KPI 四卡（今日告警 / 待处置 / 平均响应 / 在线电梯）、告警趋势、待处置列表、设备运行状态、云端链路 | `/api/v1/stats`、`/api/v1/alerts`、`/api/v1/devices`、`/api/v1/health` |
| **视频回放** | 上传入口与记录、配额、回放画面（视频 + 骨架叠加 + 源切换）、逐帧回放判定与视觉信号 | `/api/v1/upload/items`、`/api/v1/camera/sources`、`window.PRO_DASH_VISION` |
| **实时监控** | **只接本机摄像头**：实时画面 + 骨架叠加 + 门区 / 紧急按钮标定、实时判定与判据、视觉信号图；IMU 位如实标注「未接入」 | `/api/v1/camera/live`、`/api/v1/camera/frame`、`window.PRO_DASH_VISION` |
| **告警中心** | 真实告警表 + 证据帧 + 判定依据（可展开）+ 两步确认处置 + 单条删除 / 勾选多条删除 / 清空全部 | `/api/v1/alerts`、`/api/v1/camera/frame` |
| **数据分析** | 告警趋势 / 构成 / 响应时长聚合；双通道消融如实显示「暂无」 | `/api/v1/alerts` |
| **设备与云端** | 只展示有实时画面的设备 + 运行环境 / 云资源卡 | `/api/v1/devices`、`/api/v1/health`、`/api/v1/camera/live` |

### 设备在线口径

- **只看实时摄像头**：`/api/v1/devices` 只返回状态为 `LIVE` 的实时摄像头设备（当前为本机摄像头 `ELEV-RT-001`）。
- 打开中 / 重连中 / 失败 / 离线 / 只有上传件的设备都不展示，也不计入「在线电梯」。
- 设备在线数 / 总数由实时画面状态推导；摄像头接不上时设备数为 0，页面显示「暂无设备」。
- 设备页的「最后画面」取实时画面最后一帧时间，模型版本取 `feature_mode`（如 `realtime_pose`）。

### 画面 / 门区异常告警

在实时链路上新增三类边沿告警（持续满足条件才触发，恢复后重新武装）：

| 异常 | 判据 | 告警 |
|---|---|---|
| **画面黑屏** | 平均亮度 ≤ 28 持续 ≥ 2 s，且黑屏前 1.5 s 内画面里还有人 | U2 · 画面黑屏 |
| **卡门** | 人体框持续压在门区（重叠 ≥ 0.35、跨门缝、覆盖门宽 ≥ 50%）≥ 2 s | U2 · 卡门 |
| **手腕贴门（辅助证据）** | 腕部持续落在门框 ROI 且距门缝 ≤ 0.28 门宽 ≥ 1.5 s；只作辅助证据，**不再单独触发扒门告警** | 观察 · 不单独告警 |
| **贴门扒门** | **同一个人** `door_approach ≥ 0.80` 持续 ≥ 3 s，且手腕先在门缝附近（≤12% 门宽），再在 0.4–2.5 s 内向外拉动 ≥8% 门宽；只贴门或只碰门都不触发；**门区必须人工标定 / 随视频上传** | U2 · 贴门扒门（`door_forced_open=true`） |
| **双手扒门** | 同上「贴门 ≥ 3 s」，但要求**两只手同时向左右两侧撑开**：各拉开 ≥6% 门宽、总开度 ≥14%、两只手方向相反且都离门缝更远；额外要求**手在门区上部（≤65% 门高）且人不是横躺**（排除躺地张臂、模型左右手标签翻反这两种假动作） | U2 · 双手扒门（`hand_open_gesture=both`） |
| **手卡门** | 腕部持续落在门缝带内（距门缝 ≤ 5% 门宽、且在门区竖直范围内）≥ 1.5 s；**门区必须是人工标定 / 随视频上传的**，自动门区不采信 | U2 · 手卡门（手/腕夹在门缝） |
| **够不到紧急按钮** | 紧急按钮面板可自动识别（多阈值扫描 + 跨帧共识），也可点「标定按钮」手动框选；站姿按「肩部 - 0.45×身高」的可达高度，**倒姿必须手腕真的落进按钮框**才算够得到；按钮区未标定时退化为「倒地 + 手腕没举过肩线」推断 | 倒地够不到 → U3「倒地 · 够不到按钮」；被困/够不到 → U2「够不到紧急按钮」 |

契约的 `event_type` 仍保持 `normal / estop / trapped / pry / faint` 不变；卡门、黑屏、够不到按钮在 `reason` 里写 `door_stuck=true` / `blackout=true` / `button_unreachable=true`，看板优先显示细分标签，详情里保留完整判据。按钮区未标定/未识别时不做可达判定，看板如实显示「紧急按钮：未标定/未识别」。

> 「贴门扒门」的手部证据来自**手腕从门缝向外拉动的轨迹**，不是门磁/门机信号；
> 它能识别“正在用手扒门”的动作，但不能证明门板已完全打开。需要“门确实开了”的
> 硬结论时应接门磁或门机信号。阈值可通过 `.env` 的 `DOOR_NEAR_THRESHOLD` 与
> `DOOR_NEAR_PERSIST_SEC` 调整；实时与上传回放共用 `service/door_action.py`。
>
> **手卡门为什么要求门区可信**：自动识别出来的门区在非轿厢场景里常常落在画面正中
> （实测一段走廊片子的"门缝"就在 x≈0.50，人从那里正常走过 3.1 s 就会被判成手卡门）。
> 门区没标定时宁可不判、如实显示「门区未标定」，也不发一条会误报的告警。
> 标定方式：实时监控页点两下门框；上传件可以带 `x-upload-door-roi`（`scripts/upload_video.py --door-roi`）。

关键前端约束（改 `dashboard/` 前请先看）：

- **数据同源**：实时页与回放页的画面、人数、倒地 / 贴门 / 拥挤与判据都来自同一份 `window.PRO_DASH_VISION`，不允许各面板各拉一个接口导致数字互相打架。
- **来源如实**：骨架来源会标注「YOLO 实时推理 / 随件侧车（非实时检出）/ 上传处理缓存（非实时检出）」；推断不出来就显示「未标记」，不猜。
- **不编造**：接口没有的数据显示「暂无」；IMU 没有在线通道就显示「未接入 · 暂无数据（视觉单通道判定）」。
- 原生 HTML/CSS/JS，无新增依赖；文本对比度 ≥ 4.5，以克制的渐变与层次提升质感，不用粒子 / 炫技背景。

文件构成：

```
dashboard/
├── index.html          页面骨架（现场画面 #camPanel / 上传弹窗 #uploadPanel 与音频视频逻辑）
├── css/
│   ├── style.css       现场画面与上传弹窗的基础样式（只保留仍被复用的部分）
│   ├── ops.css         六页运营控制台样式（深色高级主题 + 浅色主题）
│   ├── login.css       登录页样式
│   └── icon.svg        内联图标（无外部图标库）
└── js/
    ├── auth.js         登录门禁（root/root，sessionStorage 会话）
    ├── ops.js          六页外壳、路由、图表与五个运营页面
    └── video.js        视频播放、骨架叠加、画面源切换、门区标定
```

> 旧版单页看板的 HTML 区块、`dashboard.js`（旧告警轮询 / AI 分析区）与
> `charts.js`（旧 canvas 图表）在六页外壳接管后已不再显示，已随本次改版删除；
> 图表由 `ops.js` 内联绘制。

---

## 界面预览

> 以下为登录页与六页运营控制台的真实截图（1600×900，演示数据）。
> 实时监控只展示本机摄像头画面（演示环境使用演示素材源）；
> 上传视频的回放与判定统一在「视频回放」页，关键点来源如实标注。

| 页面 | 预览 | 用途 |
|---|---|---|
| **管理员登录** | <a href="docs/images/dashboard-login.png"><img src="docs/images/dashboard-login.png" width="320" alt="管理员登录"></a> | 未登录只显示登录页；账号 root / 密码 root，登录后才启动后台与画面引擎。 |
| **运营总览** | <a href="docs/images/dashboard-overview.png"><img src="docs/images/dashboard-overview.png" width="320" alt="运营总览"></a> | 一屏掌握今日告警、待处置、平均响应、在线电梯和云端链路。 |
| **视频回放** | <a href="docs/images/dashboard-upload.png"><img src="docs/images/dashboard-upload.png" width="320" alt="视频回放"></a> | 上传本地视频，回放画面并逐帧给出人数、倒地 / 贴门 / 拥挤判据；下方查看记录、配额与处理状态。 |
| **实时监控** | <a href="docs/images/dashboard-live.png"><img src="docs/images/dashboard-live.png" width="320" alt="实时监控"></a> | 仅接本机摄像头：实时画面 + 人体框 / 骨架叠加 + 门区标定；右侧同步给出实时判据和关键点来源。 |
| **告警中心** | <a href="docs/images/dashboard-alerts.png"><img src="docs/images/dashboard-alerts.png" width="320" alt="告警中心"></a> | 按时间 / 紧急度查看告警，附现场证据帧、可解释判据和两步处置闭环。 |
| **数据分析** | <a href="docs/images/dashboard-analytics.png"><img src="docs/images/dashboard-analytics.png" width="320" alt="数据分析"></a> | 告警趋势、事件构成与响应时长分布；没有数据时如实显示「暂无」。 |
| **设备与云端** | <a href="docs/images/dashboard-devices.png"><img src="docs/images/dashboard-devices.png" width="320" alt="设备与云端"></a> | 设备在线状态与画面源、运行环境、云边链路一目了然。 |

---

## 本次新版本带来的改进

- **看板**：由单页告警列表升级为六页运营控制台；告警卡带现场帧缩略图、指标卡补齐第四格、告警列表不再被压扁、上传弹窗与上传后自动识别重做。
- **视觉**：ONNX 后端按模型固定输入尺寸运行（仓库权重是 640×640）；`auto` 后端不再只看配置里那一个路径，配置名（yolov8n）与仓库实际权重（yolo11n）不一致时会按候选列表找到实际文件，显式指定错路径则明确报错而不是悄悄换模型。关键点质量不合格的人不再参与倒地 / 贴门判定（`quality_gated=N`），人数整段漏检时有 0.6 s 保持，避免"人突然消失"被误判为空厢；空场景跳帧复用不再每帧都跑推理。实时摄像头 / 门区标定 / 逐人摔倒判断可用；上传真实倒地视频增加召回补救（翻转 + 局部放大 TTA、人数短断档填充、横卧 / 持续倒地姿态证据）。
- **服务与上传**：上传件与实时画面新增 `kpts_source`（`yolo_live` / `sidecar` / `upload_cache` / 未标记），看板能如实区分"YOLO 实时检出"和"随件侧车回放"；TTA 放大路的关键点与框坐标回映射到原图（修复同一人被当成多个人 / 关键点偏移）；手机竖拍视频（长边 ≤1920、短边 ≤1080）不再被误拒；手机录屏里的头像 / 按钮 / 水印等贴边小框不再被算成乘客。同名同设备重传支持 `X-Upload-Force` 强制重跑，不覆盖在播文件；支持中文文件名；支持「视频 + 关键点」两段式上传；处理完成即失效画面源缓存；新增 `scripts/replay_upload_alerts.py`，可从 `decisions.json` 重放历史告警。
- **数据与交付**：`demo_upload/` 内置三段可上传素材（困人 / 晕倒 / 正常对照）；`results_integration/` 存放联调产物；新增 `data/scripts/eval_real_video.py` + `data/labels/real_*.json`，对真实 / 非合成素材做 ONNX 真实推理评测（结果见 `results/real_video_eval.md`，样本仅 2 段，只用于暴露问题）；视觉、模型、服务、脚本均有对应测试与自检。

---

## 快速开始（服务端）

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1                      # Git Bash: source .venv/Scripts/activate
pip install -r requirements.lock.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
copy .env.example .env                          # 默认 DB_MODE=sqlite / CACHE_MODE=memory
python scripts/check_env.py
python -m service.main
```

看到 `Uvicorn running on http://0.0.0.0:18080` 即成功。**这个窗口不要关**，另开一个窗口做测试：

```powershell
python scripts/smoke_test.py                    # 一键验收，应 11/11 通过
python scripts/play_case.py --case demo_faint --no-video
```

| 地址 | 用途 |
|---|---|
| <http://127.0.0.1:18080/> | 六页运营控制台（左侧导航切换：运营总览 / 视频上传 / 实时监控 / 告警中心 / 数据分析 / 设备与云端） |
| <http://127.0.0.1:18080/docs> | 接口文档 |
| <http://127.0.0.1:18080/api/v1/health> | 健康检查 |

> Python 版本不是 3.10/3.11（比如只有 3.14）时，lock 里的 numpy/opencv/pydantic
> 没有预编译包会装失败 —— 见 **`docs/C_SERVICE_SETUP.md`** 的兜底路线。

---

## 仓库结构

```
Elevator-Trapped-Alert/
├── common/              ★ L1 契约（schema.py 锁定）+ demo_data/ 五段演示样本
├── vision/              A：视频 → VisionOut（YOLO / ONNX / 合成三后端、门区 ROI、倒地 / 贴门 / 人数 / 拥挤规则）
├── data/                A：数据脚本、标签、逐帧真值、实拍素材整理工具
├── model/               B：IMU 检测 / 状态机 / 融合 / 评测
├── results/             B 的评测产出 + 五段 demo_*_decision.json
├── results_integration/ 联调产物（五段 Decision / timeline / 指标）
├── tests/               B 的 unittest 套件 + 契约快照
├── service/             C：FastAPI + RDS/SQLite + Redis/内存 双适配 + 实时画面 + 上传链路（upload*.py）
├── dashboard/           C：六页运营控制台（原生 HTML/CSS/JS，不装 Node）
├── demo_upload/         ★ 可直接上传的三段素材（困人 / 晕倒 / 对照，见其 README）
├── models/              yolo26s-pose.onnx（主）+ yolo11n-pose.onnx（回退），上传 / 实时姿态推理权重
├── scripts/             C：自检 / 造数据 / 回放 / 冒烟 / 部署 / 上传 / 前端验收
├── docs/                spec/（设计文档）+ DEPLOY / TECH_DOC / DATA_DICT / PPT / 视频脚本
├── requirements.lock.txt  ★ 全队唯一安装依据（LOCK-1.0，Python 3.10/3.11）
└── .env.example         双模式配置模板（真实 .env 不进 Git）
```

---

## 接口

> `common/schema.py` 是唯一数据契约；核心告警接口见契约 §7.2，画面与上传接口是 C 侧扩展。

**告警与运行状态**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/health` | 健康检查，返回实际 DB / 缓存模式与是否降级 |
| POST | `/api/v1/edge/report` | 接收 B 的 `Decision`，去重后落库 |
| GET | `/api/v1/alerts?status=active` | 告警列表（`acked` / `all` 亦可） |
| POST | `/api/v1/alerts/{id}/ack` | 确认处置 |
| DELETE | `/api/v1/alerts?status=all` | 一键删除告警（默认含已处置） |
| GET | `/api/v1/stats` | 看板统计（今日告警 / 未处理 / 平均响应 / 设备在线） |
| GET | `/api/v1/devices` | 设备在线状态（`last_seen` 超时视为离线） |

**画面与实时视觉**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/camera/sources` | 画面源清单（演示数据 / 上传件 / 实时摄像头） |
| GET | `/api/v1/camera/video` | 视频分发（支持 Range） |
| GET | `/api/v1/camera/kpts` | 关键点窗口 + 视觉分数（含来源标注） |
| GET | `/api/v1/camera/frame` | 单帧 JPEG（证据帧 / 降级通道） |
| GET | `/api/v1/camera/health` | 画面子系统自检 |
| GET / POST | `/api/v1/camera/session` | 起播对齐：登记 / 心跳 / 查询 |
| GET | `/api/v1/camera/live` | 实时摄像头状态与特征档位 |
| GET | `/api/v1/camera/stream` | 实时画面 MJPEG 流 |
| POST | `/api/v1/camera/door` | 标定门区（归一化两点） |

**上传**

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/upload/video` | 上传真实视频（raw body + 设备 / 录制时间 / 楼层头） |
| POST | `/api/v1/upload/kpts/{upload_id}` | 补传关键点侧车并开始处理 |
| GET | `/api/v1/upload/tasks/{task_id}` | 上传处理进度（probe → extract → judge → report） |
| GET | `/api/v1/upload/items` | 上传件清单与配额 |
| GET | `/api/v1/upload/items/{upload_id}` | 上传件详情（含判决摘要） |
| DELETE | `/api/v1/upload/items/{upload_id}` | 删除上传件视频（默认保留派生） |

`Decision` 字段见 `common/schema.py`；任何改动必须走契约流程，不得单方面修改。

---

## 双模式（保命设计）

| 场景 | `DB_MODE` | `CACHE_MODE` | 说明 |
|---|---|---|---|
| 云端正式部署 | `rds` | `redis` | 体现华为云产品使用 |
| 答辩现场断网 | `sqlite` | `memory` | **断网也能演示，绝不翻车** |
| 本地开发 | `sqlite` | `memory` | 不需要连云 |

切换只改 `.env` 两行，代码零改动。RDS / Redis 连不上时**自动降级并打日志**，
`/api/v1/health` 的 `degraded` 字段与左侧栏底部的系统自检卡可直接看到实际模式。

Redis 两个用途：告警去重（`alert:{device_id}:{urgency}`，SETNX + 30s TTL）、
最新状态缓存（`state:{device_id}`，TTL 60s）。另在落库前按「设备 + 事件 + 紧急度 + 楼层」
查一次活动告警：同一事件只要还没被处置，就不再重复入库。

---

## 各模块怎么跑

**A（视觉与数据）**：

```powershell
python vision/doctor.py                         # 环境 / 后端 / 数据 / 产物自检
python data/scripts/validate_demo_data.py       # L1 契约自检（5 段）
python vision/infer.py --all                    # 五段演示数据 → VisionOut
python data/scripts/regression.py               # 规则回归（合成场景口径）
```

换实拍素材：`python vision/calibrate_roi.py --video <视频> --name <电梯>` 标定门区，
`python data/scripts/prepare_real_video.py --input <原视频> --case <名字>` 整理成契约格式。
注意：有 `<case>_kpts.jsonl` 侧车时推理会优先读侧车；要跑真实 YOLO 推理请显式加 `--backend onnx`。

**B（模型与决策）**：

```powershell
python -m unittest discover -s tests -t . -p "test_*.py"
python model/imu_detect.py --npy results/_mock/demo_estop_imu.npy --verbose
python model/eval.py --cases all --mock --seed 0
python model/fuse.py --mock --report-health
```

**C（服务与上传）**：

```powershell
python scripts/check_upload.py --strict         # 上传链路总闸门
python scripts/check_realtime.py                # 实时链路自检
python scripts/check_camera.py                  # 画面子系统自检
python scripts/check_frontend.py --strict       # 前端静态断言（见下方说明）
```

---

## 验证与回归

本分支（`mason`）在干净检出上实测：

| 命令 | 结果 |
|---|---|
| `python -m unittest discover -s tests -t . -p "test_*.py"` | **316/316 通过** |
| `python data/scripts/validate_demo_data.py` | **L1 契约 5/5 通过** |
| `python scripts/smoke_test.py`（需先起服务） | **11/11 通过** |
| `python scripts/check_frontend.py --strict` | **37/37 通过** |

> 前端检查已适配样式拆分后的 `dashboard/css/style.css` 与 `dashboard/js/*.js`，
> 不再把本地 CSS `<link>` 误算成外链。

---

## 上传演示素材

直接上传 [`demo_upload/`](demo_upload/README.md) 里的三段，文件名即场景：

| 文件 | 预期 |
|---|---|
| `01_困人_两人被困.mp4` | 困人 2 级告警 1 条 |
| `02_晕倒_紧急.mp4` | 困人 2 级 → 晕倒 3 级，共 2 条 |
| `对照样本/03_对照_正常乘梯_应0告警.mp4` | 0 条告警（不误报） |

看板 → 左侧 **「视频回放」** → 右上角「上传视频」→ 选文件 → 直接「上传并处理」。
表单只保留视频文件：录制时间自动取自文件修改时间，设备号自动记为 `UPLOAD-AUTO`，
楼层 / 门区 / 关键点都无需填写。内置演示素材仍会由服务端按 sha256 自动配上关键点真值
（告警 `reason` 里记为 `kpts_source=demo_truth`）。

> 这三段轿厢画面是**渲染出来的**，里面没有真人：直接喂 YOLO 检不出人，服务端按哈希
> 自动配关键点真值。因此这条演示验证的是「判定规则 + 告警联动 + 工作台呈现」，
> **不代表真实监控画面的识别精度**；换成手机实拍视频后走的才是 YOLO 真推理。

上传真实视频时，`models/` 下有姿态权重（优先 `yolo26s-pose.onnx`，回退 `yolo11n-pose.onnx`）就自动走姿态档（`feature_mode=pose`），
逐帧算 `fall_prob`；倒地持续 ≥3 s 且画面里有人 → 产出 `urgency=3 / 有人倒地`（离线视频专用）。
实时摄像头仍按 `RP-008` 封顶 U2，不会因为姿态线索伪造 U3。

> 上传件（离线、无 IMU）的「倒地持续」用 `UPLOAD_FALL_PERSIST_SEC`（默认 1.5 s）而不是实时的 3 s：
> 视觉层已经用 3 s 投票窗口 / 1.5 s 形状证据确认过一遍，状态机再等 3 s，会让"最后几秒才倒下"的
> 10 s 短片永远报不出来（实测 `电梯晕倒.mp4` 从 8.8 s 才出告警）。

**倒地判定的四路证据**（`vision/geometry.py` 的 `fall_features`，任一路成立即"疑似倒地"，再由
`vision/temporal.py` 做持续确认）：

| 证据 | 判据 | 适用机位 |
|---|---|---|
| 躯干角 | 肩-髋连线与竖直方向夹角 ≥ 60° | 侧视 / 平视 |
| 头低于髋 | 头部关键点 y 明显低于髋部 | 任意 |
| 框被压扁 | 人体框 宽/高 ≥ 0.85 且 可见点竖向跨度/肩宽 ≤ 2.6 | 鱼眼俯视（人躺下后躯干在画面里仍"竖直"） |
| 躯干被透视压短 | 躯干长度/肩宽 ≤ 1.35（站立约 2.0~2.4） | 鱼眼俯视；还能把「蹲下」和「倒地」分开 |

> **形状两路都带"姿态闸门"**：只有在「躯干已经歪了（≥25°）、或头低于髋、或整个人被压平
> （竖向跨度 ≤1.35×肩宽且躯干长度 ≤1.15×肩宽）」时才算倒地。蹲坐/坐地的人躯干在画面里
> 仍然竖直（实测 0~17°）、只是变矮变宽，此时判 `posture=crouch`（蹲坐）而不是倒地 ——
> 否则"蹲在角落按按钮"会被误报成「有人倒地」。

> 旧实现要求「膝/踝至少 2 个关键点可见 + 躯干角 > 65°」。电梯摄像头装在轿厢顶部，人躺下后
> 躯干在画面里仍接近竖直，而腿脚常常出画面 —— 这条规则在真实电梯机位下**永远判不出倒地**。
> 现在形状两路与距离无关、且不依赖下肢关键点；框证据只信检测器给的框（由关键点外推的框不用，
> 避免拿抖动当证据）。形状证据持续 1.5 s 即锁存（`vision/config.py` 的 `shape_*`），
> 蹲下（躯干长度不变、只是髋部低）仍然不会触发告警。

> 门区与困人阈值（实时 + 上传共用）：
> 实时画面点「标定门区」→ 在画面上点门框的两个对角（一次即可，落盘 `data/raw/door_roi.json`）；
> 「靠近门」按人体框底边中点到门区的水平距离计算，门区未识别时显示「—」。
> 判困条件：**人数 ≥ 1 且 靠近门 ≥ 0.60 且 停留 > 8 s**（`RT_TRAP_PERSONS` / `RT_TRAP_DOOR` / `RT_DWELL_SEC` 可改）；
> **实时**画面未标定门区时不判困人（避免普通房间误报）；**上传视频**未识别门区时退回「人数 + 停留」，
> 但「靠近门」仍显示「—」，不伪造数值。

细节见 [`docs/UPLOAD_WITH_KPTS.md`](docs/UPLOAD_WITH_KPTS.md)。

---

## 已知限制（主动写，不等评委问）

| 限制 | 现状 | 处理 |
|---|---|---|
| **在线链路没有 IMU 输入** | `service/realtime.py`、上传链路都没有 IMU 采集 / 判定通道，Decision 里是 `imu_unavailable=true`；看板如实显示「未接入 · 暂无数据（视觉单通道判定）」 | 离线 B 侧的视觉 + IMU 融合评测已实现；在线接入需先有真实 IMU 设备与字段扩展 |
| **评测指标来自合成场景库** | `results/metrics.md` 明确标注「数据来源：合成场景库（mock，非真实采集）」，数字只证明管线自洽 | 实拍素材补齐后用同一套命令重跑；对外不把合成指标当现场准确率 |
| **真实场景样本少** | 公开数据里没有"困人"这一类；真实电梯监控素材仍在补 | 先保证"关键点来源可替换"：换成实拍视频即走 YOLO 真推理 |
| **门开是旁证推断** | 契约无 `door_open` 字段，门开由人数变化 / 贴门下降 / 运动骤停联合推断 | 已在 MODEL_CARD / DATA_DICT 明示；接门磁后可替换 |
| **Python 版本** | 本机可能是 3.14，契约锁定 3.10/3.11 | 按 `requirements.lock.txt` 重建 3.11 环境；临时用 3.14 见 `docs/C_SERVICE_SETUP.md` |

---

## 版本与回退

- `mason` 当前为 v3：六页运营控制台 + 视觉 / 服务 / 上传修复 + 仓库清理。
- v2 合并点 `311773a`（merge commit）把 main 上 25 个提交的成果并入 mason；v2 的末尾提交是 `cb5191a`。
- 旧版 v1 `aad21de`（「[C] 看板重做：主告警卡 + 三档紧急度梯度 + 冲突/重伤呈现」）完整保留在历史链上。
- 每个版本都打了 tag，可直接在 GitHub 的 **Tags** 页浏览整棵树，或本地：

```bash
git fetch --tags
git tag -l 'mason-*'                    # mason-v1-legacy / mason-v2-merged / mason-v3-cleanup
git show mason-v2-merged:path/to/file   # 找回单个文件（包括本次清理删掉的文件）
git worktree add ../old-mason mason-v2-merged   # 整份检出旧版查看
```

- **不要**对 `mason` 做 force push / reset；回退请用 tag 或 `git revert` 追加提交。
- 本次清理删除的文件清单、原因与逐条找回命令见 [`docs/VERSION_HISTORY.md`](docs/VERSION_HISTORY.md)。

---

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `WinError 10061 由于目标计算机积极拒绝` | **服务没启动**。先开一个窗口跑 `python -m service.main`，看到 `Uvicorn running` 再测 |
| `No module named 'fastapi'` | 没激活虚拟环境，看命令行前是否有 `(.venv)` |
| 装 numpy/pydantic 时开始编译并报 Rust / MSVC | Python 版本过高，见 `docs/C_SERVICE_SETUP.md` |
| `/docs` 404 | `app.mount("/")` 必须写在所有路由之后（已处理，勿调序） |
| `Address already in use` | 18080 被占用，`python scripts/check_ports.py` |
| 看板只看到旧版单页 | 浏览器缓存了旧 `index.html` / `ops.js`，强制刷新（Ctrl+F5）后再看左侧导航 |
| 上传处理完了，告警列表却一条都没有 | 先确认上传的是不是**对照用的正常乘梯片段**（本来就该 0 条）；若确实丢了，`python scripts/replay_upload_alerts.py --missing` 会按 `decisions.json` 把当时的告警重放回来 |
| 上报返回 422 | `Decision` 字段名/类型不符，对照 `common/schema.py` 逐字检查 |
| 看板显示"连接断开" | 服务没启动或已退出 |
| `degraded: true` | RDS/Redis 连不上已降级，检查 `.env` 与安全组 |
| `.sh` 在 Ubuntu 上报 `bad interpreter` | 换行符被转成 CRLF，仓库已用 `.gitattributes` 统一为 LF |

---

## 协作约定

| 角色 | 目录 |
|---|---|
| A 数据与感知 | `data/` `vision/` |
| B 算法与决策 | `model/` `results/` `results_integration/` `tests/` |
| C 云服务与交付 | `service/` `dashboard/` `scripts/` `docs/` |

- 提交信息带角色前缀：`[A] …` `[B] …` `[C] …`
- `main` 是集成分支，`mason` 是当前对外版本分支；个人功能分支合并后不再保留
- 改 `common/` 或 `docs/` 前先在群里说一声
- 详细 Git 流程见 `docs/GIT_GUIDE.md`
