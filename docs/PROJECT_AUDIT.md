# Elevator-Trapped-Alert 项目审计报告（阶段一 · 只读审查 + P0 修复）

> 审计日期：2026-12-10 ~ 12-11
> 审计仓库：`hjy20/Elevator-Trapped-Alert`，分支 `main`，HEAD `0d7e6e5` + 工作区未提交改动
> 审计方式：**读代码 + 实际跑命令 + 真实 ONNX 推理**，不因文件存在就判定功能完成
> 审计边界：未改 `common/schema.py`、未改 A/B/C 数据契约、未伪造任何真实视频识别结果、未推送 Git
> 环境：Python 3.14.3（契约要求 3.10/3.11，见 §5-1）、onnxruntime 1.32、OpenCV 5.1、无 torch/ultralytics

---

## 0. 一页结论

**项目主体是真实可运行的工程原型**：A/B/C 三层都有实质实现，316 个单测、11 项端到端冒烟、37 项前端验收全部通过，真实 ONNX 权重能加载并逐帧推理。

**但有 4 个必须先说清楚的问题，其中 2 个本次已修、2 个必须由团队决策：**

| # | 结论 | 级别 |
|---|---|---|
| P0-1 | **上传件里的 `source_kpts.jsonl` 不是这份视频的真实 YOLO 检出**：同一段视频，sidecar 从第 0 帧就有 2 个高置信人体，而真实 ONNX 推理前 10 秒 0 人、之后 1 人。看板「已识别 2 人 / 倒地 90%」展示的是 sidecar 结果，不能当作 YOLO 真实识别结果 | **P0（诚实性）** |
| P0-2 | `make_backend(auto)` 只看配置里的 ONNX 路径，配置名（yolov8n）与实际权重（yolo11n）不一致时直接跳过 ONNX，落到没装的 ultralytics → **auto 全链路不可用** | **P0（已修）** |
| P0-3 | `vision/configs/default.json` 的 `model.onnx` 指向不存在的 `models/yolov8n-pose.onnx`，与仓库唯一权重 `yolo11n-pose.onnx` 不符 | **P0（已修）** |
| P0-4 | 对外指标口径：`model.eval --real` 下 trapped/pry/faint **全部判为 normal**（漏报率 0.75）；`results/EVAL_REPORT.md` 仍写着合成数据 F1=1.0，两份产物互相矛盾 | **P0（口径）** |

**真实视频评测（本次新增，全部为真实 ONNX 推理）**：2 段/643 帧，结果如实——渲染场景人数 MAE 1.43、倒地召回 0；真实监控录屏人数 MAE 0、倒地召回 0.355、告警延迟 2.3s。详见 `results/real_video_eval.md`。

**12 项逐项结论**：✅ 6 项通过、⚠️ 4 项通过但有条件/残留、❌ 2 项不通过（均为 P0，其中 2 项已修）。

---

## 1. 审计范围与工作区现状

### 1.1 已审查目录
`vision/` · `data/` · `model/` · `common/` · `service/` · `dashboard/` · `scripts/` · `tests/` · `results/` · `docs/`

### 1.2 工作区未提交改动（审计基于工作区现状）

| 类别 | 文件 |
|---|---|
| A 侧本次 P0 修复 | `vision/config.py`、`vision/configs/default.json`、`vision/sources.py`、`vision/rules.py`、`vision/temporal.py`、`tests/test_vision_backend.py`、`tests/test_vision_quality.py`、`data/scripts/eval_real_video.py`、`data/labels/real_*.json` |
| 上一轮遗留（竖屏分辨率 / TTA 坐标回映射 / UI 误检过滤 / 默认 ONNX 路径） | `service/upload.py`、`service/upload_features.py`、`dashboard/index.html`、`docs/DATA_DICT.md`、`scripts/check_frontend.py` |
| 评测产物（已用 `--real` 重跑，数字是诚实的差结果，见 P0-4） | `results/metrics.*`、`results/claims.json`、`results/vision_regression.*`、`results/*decision.json`、`results/timeline_*.jsonl` 等 |
| 本轮新增文档 | `docs/PROJECT_AUDIT.md`（本文件）、`results/real_video_eval.md/.json`、`results/real_video_*_vision.jsonl` |

### 1.3 本次实际跑过的命令

```text
python -m vision.doctor                                  # onnx OK / yolo 缺 ultralytics / Python 3.14
python data/scripts/validate_demo_data.py                # L1 契约 5 段全过
python -m model.eval --real                              # trapped/pry/faint 全部 normal
python -m unittest discover -s tests -t . -p "test_*.py" # 316/316 OK（见 §5-6 沙箱说明）
python -m scripts.smoke_test                             # 11/11 通过
python scripts/check_frontend.py --strict                # 37/37 通过
python data/scripts/regression.py                        # 合成场景：人数 MAE 0.015，倒地召回 0.803，无退化
python data/scripts/eval_real_video.py                   # 真实 ONNX：2 段/643 帧
```

---

## 2. 12 项逐项核对

> 每项固定回答：结论 / 问题描述 / 对应文件 / 原因 / 优先级 / 修改建议 / 验收方法 / 本次处理。

### #1 YOLO / ONNX 模型加载

- **结论**：⚠️ 可用，但双实现不一致（P0-1 的根因之一）。
- **事实**：`models/yolo11n-pose.onnx`（11,853,451 B）能被 onnxruntime 与 `cv2.dnn` 正常加载；`OnnxPoseBackend` 固定输入 640×640、CPU EP、单帧 22.9 ms（本机冷启动实测）。`ultralytics`、`torch` 未安装，`--backend yolo` 不可用（doctor 已如实报错）。
- **问题**：A 侧 `vision/sources.OnnxPoseBackend`（conf 0.30、无 TTA、单路）与 C 侧 `service/realtime._PoseDetector` + `service/upload_features._detect_tta`（conf 0.12、翻转 + 1.6× 放大、断档填充、横卧框证据）是**两套独立推理**，同一段真实视频的检出结果不同（详见 #4）。
- **对应文件**：`vision/sources.py:283`（OnnxPoseBackend）、`service/realtime.py:417`（_PoseDetector）、`service/upload_features.py:44,81,506`。
- **原因**：C 侧为了上传召回做了 TTA/低阈值补救，A 侧仍按通用离线配置；两边没有共同的评测口径。
- **优先级**：**P0**（结果口径不一致比单点精度更危险）。
- **修改建议**：短期把「A 侧离线评测」固定为 `--backend onnx` 并在报告里标注；中期抽一个共享的 `detect()` 预处理/后处理模块（含可选 TTA），A/C 共用。
- **验收方法**：`tests/test_vision_backend.py` + 同一视频 A/C 两侧人数与关键点一致性 ≤10% 的对比脚本（尚未建）。
- **本次处理**：修好 auto 选路（#3），新增真实 ONNX 评测脚本与推理日志；未动 C 侧实现。

### #2 `default.json` 路径与实际权重一致

- **结论**：✅ 已修。
- **问题描述**：`vision/configs/default.json` 的 `model.onnx` 写 `models/yolov8n-pose.onnx`，仓库实际只有 `models/yolo11n-pose.onnx`；`vision/config.py` 的内置默认值同样是旧名（上一轮已改 dataclass，但 JSON 会覆盖它，等于没改）。
- **对应文件**：`vision/configs/default.json:5`、`vision/config.py:188`。
- **原因**：契约历史表述是 YOLOv8n-Pose，实际交付同系列 nano 的 YOLO11n 权重，配置沿用了旧名。
- **优先级**：**P0**（配置与事实不符，换环境必断）。
- **修改建议**：配置、dataclass 默认值、文档统一为 `models/yolo11n-pose.onnx`；旧名只作为回退候选。
- **验收方法**：`test_default_json_points_to_actual_weight`（配置名 = 仓库实际文件名；有 ONNX 时还断言文件存在）、`test_dataclass_default_matches_json`。
- **本次处理**：已改 `default.json`；测试已加。**注意**：`service/upload_features.detect_feature_mode()` 仍先查 `models/yolov8n-pose.pt/.onnx` 再回退 yolo11n（`service/upload_features.py:267-276`），能跑但属同类隐患，建议 C 负责人顺手清掉。

### #3 `sources.py` auto 后端选择

- **结论**：✅ 已修。
- **问题描述（复现）**：修复前用默认配置对无 sidecar 的视频调用 `make_backend(cfg, video)`，直接抛
  `RuntimeError: 没有可用的姿态后端（未安装 ultralytics）` —— 明明 `models/yolo11n-pose.onnx` 就在，却完全没用上。
- **对应文件**：`vision/sources.py:488`（`make_backend`）、`:444`（`onnx_candidates`）、`:462`（`resolve_onnx_weight`）。
- **原因**：auto 只判断 `resolve_path(cfg.model.onnx).exists()` 一个路径；配置名不存在就 `pass`，直接落到 `YoloPoseBackend`。
- **优先级**：**P0**。
- **修改建议**：auto 要按「配置路径 → 已知别名（yolo11n/yolov8n）→ `models/*pose*.onnx`」找实际权重；显式 `--backend onnx` 传错路径要报错且列出已尝试路径，不能悄悄换模型。
- **验收方法**：`test_auto_picks_onnx_from_alias_when_config_name_is_stale`、`test_auto_loads_real_onnx_session`、`test_explicit_missing_path_is_not_silently_swapped`、`test_sidecar_still_wins_for_synthetic_demos`。
- **本次处理**：已实现并 8/8 通过；`vision/doctor.py` 的 ONNX 探测也随之受益。

### #4 真实视频识别流程

- **结论**：❌ **不通过（P0-1，诚实性）**。
- **问题描述**：仓库里能跑的「真实视频」实际有两条完全不同的链路：

| 入口 | 关键点来源 | 是否真实 YOLO | 产物 |
|---|---|---|---|
| `vision/infer.py`（A 侧） | 无 sidecar → ONNX；有 `*_kpts.jsonl` → **SyntheticBackend 直接读文件** | 有 sidecar 时 **不是** | `results/vision_*.json`、评测指标 |
| `service/upload_features.PoseFeatureBackend` | 只认 sidecar，`infer_video(backend="synthetic")` | **不是** | `vision.json`、看板 AI 面板 |
| `service/upload_features.Cv2PoseBackend` | cv2.dnn + TTA 真推理 | 是 | `source_kpts.jsonl`、`vision.json` |

- **实测证据（最关键）**：上传件 `36863548…`（渲染晕倒视频）的 `source_kpts.jsonl` 从第 0 帧起就是 **2 人、关键点平均置信度 0.93**；而用真实 ONNX 对同一段 `source.mp4` 逐帧推理，**前 ~10 秒 0 人，之后只检出 1 人**（框 91×192，站立者）。也就是说：看板「现场画面已识别 2 人」与「AI 分析人数 2 / 倒地 0.90」来自 sidecar 关键点，**不是这份视频的真实检测结果**。
- **对应文件**：`vision/sources.py:405`（SyntheticBackend）、`vision/sources.py:536`（iter_frames）、`service/upload_features.py:464`（PoseFeatureBackend）、`:506`（Cv2PoseBackend）、`scripts/play_case.py`（回放预生成 Decision）。
- **原因**：为了让演示稳定，链路优先读 sidecar / 预生成 Decision；sidecar 一旦是合成的、或来自另一版推理，就会被当成当前视频的真实结果展示。
- **优先级**：**P0**（答辩若被问「这 2 个人是模型检出的吗」，现有材料答不上来）。
- **修改建议**：① 任何展示/报告都必须带「关键点来源：YOLO 实时 / sidecar（合成或缓存）」标识；② 真实推理评测固定 `--backend onnx` 并保存推理日志（本次已做）；③ 不要再把 sidecar 结果写成「已识别」。
- **验收方法**：`data/scripts/eval_real_video.py`（强制 onnx）+ `results/real_video_*_vision.jsonl` 推理日志；看板接口后续应返回 `kpts_source` 字段（需 C 侧改，见 §5）。
- **本次处理**：新增真实视频评测流程与 2 段人工真值；**未改**已有 `vision.json`/sidecar 数据；把结论写进本报告与 `results/real_video_eval.md`。

### #5 关键点可信度

- **结论**：✅ 判定口径清楚，本次补上「质量不合格不参与高风险判定」。
- **问题描述**：原实现 `keypoints_ok`（≥8 个可信点且平均置信度 ≥0.35）只作为给 B 的降级开关；A 侧自己算 `fall_prob` / `door_approach` 时**仍然使用同一批人**，于是一个只有 6 个点、平均置信度 0.19 的「疑似横躺」也能投出倒地票。
- **对应文件**：`vision/rules.py:113`（`_evaluate`）、`:217`（`_usable_persons`）、`vision/config.py:243`（QualityConfig）。
- **原因**：质量门控与规则层脱节。
- **优先级**：**P0**（虚假紧急告警比漏报更伤演示可信度）。
- **修改建议**：倒地/贴门只允许 `_usable_persons` 通过的人参与；没有合格人时让已有概率按时间衰减，并输出 `quality_gated=N` 说明。
- **验收方法**：`test_unreliable_keypoints_do_not_vote_fall`（低质量横躺 4 秒，fall_prob 必须 0）、`test_unreliable_keypoints_do_not_vote_door`（手贴门缝但质量不合格，door 必须 0）、`test_reliable_lying_person_still_triggers_fall`（合格横躺仍须 ≥0.85）、`test_standing_person_does_not_trigger_fall`。
- **本次处理**：已实现，7/7 通过；合成回归无退化（倒地召回 0.803 不变）。

### #6 倒地 / 贴门 / 拥挤误报

- **结论**：⚠️ 逻辑完整，真实数据仍偏弱。
- **现状**：倒地是「单帧几何（躯干角 ≥60°、头低于髋）+ 3s 窗口 ≥70% 投票 + 迟滞 0.30」；蹲下/弯腰由 `crouch_like` 降为弱证据（`vision/geometry.py:264-307`）；贴门要求手在门缝附近持续 1s、离开 1.5s 衰减；拥挤是面积比 EMA。
- **实测**：合成场景倒地误报率 0、贴门误报率 0；真实监控录屏倒地精确率 1.0、召回 0.355、延迟 2.3s；渲染晕倒片因 YOLO 检不出倒地者而召回 0。
- **问题**：① 真实场景里「倒地但关键点不可靠」只能靠 sidecar/TTA 补救，A 侧没有 C 侧的横卧框证据；② 没有「正常蹲下」的真实视频样本，蹲下误报未被真实验证。
- **对应文件**：`vision/geometry.py`、`vision/temporal.py:92`（FallFilter）、`:162`（DoorFilter）。
- **优先级**：**P1**。
- **修改建议**：补真实「蹲下/弯腰」负样本；A 侧可选加入「横卧框」证据（与 C 侧同口径）；门槛参数继续集中在 `default.json`。
- **验收方法**：真实负样本集上的 FPR；`tests/test_vision_quality.py`、`data/scripts/regression.py`。
- **本次处理**：质量门控 + 人数保持（#5、#12），未新增横卧框逻辑。

### #7 IMU 与视觉时间戳

- **结论**：✅ 离线契约一致；⚠️ 在线链路没有 IMU。
- **事实**：5 段 demo 的 IMU 均为 `[5,200,3]`、VisionOut 为 13 位毫秒、500 条/段、段级 event 与标签一致（`validate_demo_data.py` 全过）；B 侧 `model/fuse.py` 有毫秒最近邻对齐与 `ts_regression` 防护（316 单测覆盖）。
- **问题**：`service/realtime.py` 与 `service/upload_features.py` 都没有 IMU 输入/判定链路，Decision 里是 `imu_unavailable=true`；看板如实显示「IMU 未接入」。所以「视觉+IMU 双通道融合」目前只在 B 侧离线评测成立，**在线演示是视觉单通道**。
- **对应文件**：`model/fuse.py`、`model/imu_detect.py`、`service/realtime.py`、`service/upload_features.py`。
- **原因**：没有真实 IMU 设备/数据接入，C 侧只归档合成侧车。
- **优先级**：**P1**（对外表述必须写清「离线融合已验证、在线单通道」）。
- **修改建议**：答辩材料显式标注；若后续接 IMU，先在 `service` 增加采集线程与 Decision 字段，再改看板状态。
- **验收方法**：`tests/test_time_base.py`、`test_time_semantics.py`、`test_fuse.py`。本次已随全量 316 通过。
- **本次处理**：只审计与记录，未改。

### #8 状态机错误转移

- **结论**：⚠️ 有实质实现，但存在两处口径风险。
- **事实**：`model/state_machine.py` 六态 + 转移规则 + 门开驱动；`model/config.py` 生产 dwell=180s、demo=8s；正常段 0 误报（`results/gate_normal_zero_fp.json`）。
- **问题**：① 门开 `door_open` 由「人数变化 / 贴门骤降 / 运动骤停」三选二推断（`model/signals.py:114-137`，代码自标 `technical_debt`），不是门磁；② 生产阈值 180s 与 A 侧真实素材每段约 25s 物理冲突，`model.eval --real` 下 trapped 永不成立（P0-4）。
- **对应文件**：`model/state_machine.py`、`model/signals.py`、`model/config.py`。
- **原因**：契约无 door_open 字段；演示素材时长不足。
- **优先级**：**P1**（P0-4 是口径问题，不是状态机错误）。
- **修改建议**：材料标注「门开为旁证推断」；演示统一用 8s 预设并写明，生产 180s 单独出报告；不要混用两套数字。
- **验收方法**：`tests/test_state_machine.py`、`test_stuck.py`、`test_no_false_alarm_gate.py`（已随 316 通过）。
- **本次处理**：未改状态机；把口径问题写进 §0/§5。

### #9 A/B/C 接口一致

- **结论**：✅ 契约未破。
- **事实**：`common/schema.py` 未被修改（`tests/contract_baseline.json` 哈希测试通过）；VisionOut 6 字段、Decision 10 字段、Pydantic 校验、reason 数组还原均正常；`tests/test_schema_contract.py`、`test_end_to_end.py` 通过；`smoke_test` 里 `reason` 还原为 `['dwell=200s > 180s', 'door_state=closed']`。
- **问题**：无字段级问题；但「同名字段、不同含义」的风险存在（如 `keypoints_ok` 在 A 侧是质量门控、在 C 侧 upload 侧车路径恒由侧车决定）。
- **对应文件**：`common/schema.py`、`model/reason.py`、`service/main.py`。
- **优先级**：**P2**（文档标注即可）。
- **修改建议**：`docs/DATA_DICT.md` 里为每个字段补「谁赋值、什么条件下为真」。
- **验收方法**：`test_schema_contract.py`、`test_engineering_rules.TestContractLock`。
- **本次处理**：未动契约；Data Dictionary 待补（见 §5-5）。

### #10 FastAPI / 数据库 / 缓存 / 上传

- **结论**：✅ 功能通过；P2 级工程问题仍在。
- **事实**：本次实测服务能起，`/api/v1/health` = `{"status":"ok","db_mode":"sqlite","cache_mode":"memory"}`；`smoke_test` 11/11（上报、去重、查询、reason 还原、处置、统计、心跳）。
- **问题**：① `avg_ack_seconds` 历史异常（上轮实测 ~1700s）仍无时间窗过滤；② `uvicorn.run(host="0.0.0.0")` + 无认证 + DELETE 接口暴露，公网部署有风险；③ 上传链路的 `detect_feature_mode` 仍先查旧权重名。
- **对应文件**：`service/db_local.py`、`service/main.py`、`service/upload_features.py`。
- **原因**：本地演示优先。
- **优先级**：**P2**（不影响本地答辩，但部署前必须处理）。
- **修改建议**：ack 聚合加 `0 <= ack_ts-ts <= 86400000`；安全组只放行答辩 IP 或加 API key；清理旧权重名检查。
- **验收方法**：`python -m scripts.smoke_test`；部署后匿名 DELETE 应被拒。
- **本次处理**：未改 C 侧代码；只记录。

### #11 看板交互

- **结论**：✅ 前端验收通过；⚠️ 数据来源标注必须保留。
- **事实**：`scripts/check_frontend.py --strict` **37/37**；前端负责人回报控制台 0 错误、AI 分析人数与画面同源（`window.PRO_DASH_VISION`）；系统状态 5 项、IMU 如实「未接入」、历史「全部记录」、告警时间带 HH:MM:SS。
- **问题**：看板展示的「人数 2 / 倒地 0.90」来自上传件的 sidecar 结果（#4），看板本身没有错，但它**无法区分**「YOLO 真实检出」与「sidecar 回放」。这正是 P0-1 在界面层的投影。
- **对应文件**：`dashboard/index.html`、`dashboard/js/dashboard.js`、`dashboard/js/video.js`、`scripts/check_frontend.py`。
- **优先级**：**P1**（需要接口返回 `kpts_source`，属 C 侧改动）。
- **修改建议**：`/api/v1/camera/kpts` 与 `/api/v1/upload/items` 增加 `kpts_source`（`yolo_live` / `sidecar` / `upload_cache`），看板照实显示。
- **验收方法**：截图 + 网络请求清单（前端已交）；接口字段新增后补断言。
- **本次处理**：只审计；未改前端与接口。

### #12 端到端测试覆盖

- **结论**：⚠️ 数量够、质量偏合成；本次补了真实推理覆盖。
- **事实**：全量 **316/316** 通过（含新增 16 个视觉用例）；`smoke_test` 11/11；前端 37/37；L1 数据校验 5/5。但绝大多数视觉/决策用例基于合成关键点或 mock 场景，`model.eval` 的「真实」模式其实用的是 `results/vision_demo_*.json`，而这些 VisionOut 本身产自合成 sidecar。
- **新增**：`data/scripts/eval_real_video.py` + 2 段人工真值（`data/labels/real_*.json`）+ 逐帧推理日志，第一次把「真实 ONNX 推理 vs 人工真值」纳入可复现流程。
- **问题**：真实样本只有 2 段（1 段渲染、1 段手机录屏），且渲染片对 YOLO 本身不友好；不足以支撑准确率结论。
- **优先级**：**P1**。
- **修改建议**：用现场/公开电梯监控补 10~20 段，覆盖正常、蹲下、倒地、扒门、多人遮挡、逆光；标签沿用 `data/labels/*.json` 格式，脚本不用改。
- **验收方法**：`python data/scripts/eval_real_video.py`；新增用例后指标自动更新。
- **本次处理**：流程已建，2 段已跑，结果见 §4。

---

## 3. 本次改动清单（为什么改 / 改前 / 改后 / 测试）

| 文件 | 为什么改 | 改前 | 改后 | 测试 |
|---|---|---|---|---|
| `vision/configs/default.json` | 配置与仓库事实不符（P0） | `models/yolov8n-pose.onnx`（不存在） | `models/yolo11n-pose.onnx`；quality 增 `hold_sec=0.60` | `test_vision_backend.py` |
| `vision/config.py` | 同上 + 人数保持参数 | dataclass 默认已是新名，但 JSON 会覆盖；无 hold | `QualityConfig.hold_sec` | `test_vision_backend.py` |
| `vision/sources.py` | auto 选不到 ONNX（P0） | 只看一个配置路径；显式路径缺失才报错 | `onnx_candidates` / `resolve_onnx_weight`；auto 回退别名；显式路径缺失列出候选 | `test_vision_backend.py` 8 项 |
| `vision/sources.py` | 空场景每帧都推理，FPS 白掉一半 | `index % skip == 0 or not last_persons` | 严格 `index % skip == 0` | `test_frame_skip_limits_inference_calls` |
| `vision/rules.py` | 低质量关键点也参与高风险判定（P0） | 倒地/贴门用全部检出人 | 只用 `_usable_persons`；输出 `quality_gated` | `test_vision_quality.py` |
| `vision/temporal.py` | 人短时消失导致人数归零 | 只有 3 帧中值 | 新增 `CountHolder`（≤0.6s 保持，超时归零） | `test_short_dropout_*` / `test_dropout_expires_*` |
| `tests/test_vision_backend.py`（新） | 钉住权重路径 / auto / 跳帧回归 | — | 9 个用例 | 9/9 |
| `tests/test_vision_quality.py`（新） | 钉住质量门控 / 人数保持 | — | 7 个用例 | 7/7 |
| `data/scripts/eval_real_video.py`（新） | 没有真实推理评测流程 | — | P/R/FPR/FNR/延迟/FPS/人数 MAE + 推理日志 | 实跑 2 段 |
| `data/labels/real_*.json`（新） | 真值不能由脚本生成 | — | 人工逐帧核对后的段级真值 | 人工 |

**回归**：合成场景 `regression.py` 人数 MAE 0.003→0.015（人数保持带来的 0.6s 尾部拖尾，可接受；±1 命中仍 1.0），倒地召回 0.803 不变，倒地/贴门误报仍 0。

---

## 4. 真实视频/非合成素材评测（本次新增）

> 完整报告：`results/real_video_eval.md`；原始数字：`results/real_video_eval.json`；逐帧推理日志：`results/real_video_<case>_vision.jsonl`。

| case | 数据来源 | 帧数 | 人数 MAE | 倒地召回 | 倒地精度 | 告警延迟 | 关键点可用率 |
|---|---|---|---|---|---|---|---|
| `real_faint_rendered` | 渲染场景（非实拍，2 个风格化人体） | 500 | 1.43 | 0.00 | — | — | 1.00 |
| `real_cam_portrait` | 真实电梯监控（手机录屏，含 App UI） | 143 | 0.00 | 0.355 | 1.00 | 2.3 s | 0.99 |

- 模型单帧延迟：**22.9 ms ≈ 43.6 FPS**（进程刚启动、首帧、10 次中位数）；端到端 3~4 FPS 是本机连续推理后降频所致（裸 onnxruntime 循环也能复现 20ms→400ms+，与本项目代码无关）。
- **诚实结论**：渲染片里 YOLO 只能稳定检出站立者，倒地的风格化人体检不出，因此倒地召回 0——这既说明模型对非真人素材不适用，也再次印证 P0-1：sidecar 的「2 人 + 0.9 倒地」不是模型算出来的。真实监控录屏人数完全正确，倒地能检出但延迟 2.3s、召回 0.355，属于可接受但需改进的水平。
- 两段素材都**不是**现场采集的电梯实拍数据集，样本量 2 段，任何引用必须连同数据来源一起给出。

---

## 5. 未解决 / 需要拍板

1. **Python 版本**：本机 3.14.3，契约写 3.10/3.11。全量测试在本机通过，但换机器前须按 `requirements.lock.txt` 重建 3.11 环境（或全队同意更新 lock）。**需拍板**。
2. **A/C 双推理实现合并**：A 侧 ONNX（conf 0.30、无 TTA）与 C 侧 cv2.dnn+TTA（conf 0.12）结果不一致。合并会动 `service/`，按分工需 C 负责人确认。**建议下一迭代做**。
3. **看板数据来源字段**：`/camera/kpts` 等接口增加 `kpts_source`，让界面能区分真实检出与 sidecar 回放。需 C 侧改接口。
4. **真实素材缺口**：只有 2 段，且渲染片对 YOLO 不友好；建议补 10~20 段现场/公开监控（正常、蹲下、倒地、扒门、多人遮挡、逆光）。
5. **文档口径**：`docs/DATA_DICT.md` 需补「每个 VisionOut 字段谁赋值、何时为真」；`docs/PPT_OUTLINE.md` / `VIDEO_SCRIPT.md` 的模型名与「生产 180s / 演示 8s」口径需统一。
6. **测试环境的沙箱限制**：本机受限沙箱里 `tempfile` 默认 0o700 的临时目录无法创建子目录（WinError 5），导致 131 个 upload 用例在 setUp 报错；用「普通 mode 临时目录」跑，**316/316 通过**。这是运行环境问题，不是代码回归；无沙箱环境应保持全绿。
7. **`results/EVAL_REPORT.md` 仍是旧的合成口径（F1=1.0）**，与 `results/metrics.md`（`--real`，漏报 0.75）矛盾。已在 §0 指出，建议队长决定对外只保留哪一份。

---

## 6. 诚实声明

- 本报告所有「实测」结论都对应第 1.3 节实际跑过的命令；失败结果（渲染片召回 0、`--real` 三类漏报）原样保留，没有筛选或修饰。
- `source_kpts.jsonl` 的确切生成历史无法从仓库追溯；但无论它由谁生成，**它与同一视频的真实 YOLO 推理结果不一致**是实测事实，因此不能当作真实识别结果引用。
- 合成数据上的指标（倒地/贴门误报 0）只证明规则实现自洽，不构成真实电梯环境的准确率承诺。
- 本次未改 `common/schema.py`、未改 A/B/C 契约、未改 C 侧接口、未推送 Git。
