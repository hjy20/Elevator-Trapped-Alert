# B · 算法与决策 —— 编码任务拆解（tasks.md）

> 上游依据：`docs/spec/requirement.md`（SPEC-ELEV-RESCUE-001 v1.1，123 条 EARS 需求，DEC-01/02/03）、`docs/spec/design.md`（2140 行，B 侧技术实现方案）。
> 已落地只读基线：`common/schema.py`（`CONTRACT_VERSION="L1-1.0"`）、`tests/test_schema_contract.py`（11 项通过）、`requirements.lock.txt`。
> 团队任务卡：`E:\DSH工作区\电梯困人预警-交付包\B_算法与决策_任务卡.md`、`00_协作总览与接口契约.md`。

## 0. 范围、约束与阅读方式

### 0.1 范围边界（硬约束）

| 项 | 本次规划范围 | 明确不做 |
|---|---|---|
| 目录 | `model/`、`results/`、`tests/`（B 侧追加文件）、`docs/spec/`（仅本文档与本阶段回填） | `vision/`（A）、`service/`、`dashboard/`、`scripts/`（C） |
| 契约 | 只消费 `common/schema.py`，字段零增删 | 修改 `common/schema.py`、修改 `tests/test_schema_contract.py`（字节级不变） |
| 技术栈 | Python 3.10/3.11 + numpy 1.26.4 + scikit-learn 1.5.2 + matplotlib 3.9.2 | PyTorch / TensorFlow / PaddlePaddle / ONNX Runtime（`onnxruntime` 在 lock 中但归属 A） |
| 可选能力 | 1D-CNN（REQ-OPT-001）与昇腾一致性（REQ-OPT-002）只出现在末尾「可选扩展」，**不进主线依赖链** | 任何 P2 能力阻塞 D7 / D12 |
| 验收工具 | 仅用标准库 `unittest`（`python tests/test_xxx.py -v`），`pytest` 不在 lock 中 | 引入 lock 之外的测试框架 |

### 0.2 编号与追溯规则

- 任务编号 `T-B-001` ~ `T-B-034` 为主线，`T-B-OPT-01/02` 为可选扩展（不进主线）。
- 每个任务必须由「需求编号 `REQ-XXX-NNN`」或「设计章节号（如 2.4.3）」之一兜住；无追溯不立任务。
- 任务粒度以「一到两个半天可完成并可验收」为准；超过一天的必须再切分（本表已切好）。
- 按任务卡里程碑对齐：**D2–D3 状态机假数据跑通 → D4 IMU 事件检测 → D5–D6 融合与误报抑制 → D7 端到端首版指标 → D8–D10 阈值标定 + 消融 + MODEL_CARD → D11–D12 评测报告 + 代码片段解读 → D12 冻结**。

### 0.3 阶段划分

| 阶段 | 日期锚点 | 阶段目标 | 任务编号 |
|---|---|---|---|
| 阶段 0 | D2 前半天 | 解开 Q-01 阻塞、立配置源、补契约测试缺口、备假数据 | T-B-001 ~ T-B-004 |
| 阶段 1 | D2–D3 | 派生信号 + 六态状态机 + reason 生成器，假数据跑到 `OCCUPIED` 并报警 | T-B-005 ~ T-B-010 |
| 阶段 2 | D4 | IMU 三分数 + CLI + T6 测试 + 标定回填 | T-B-011 ~ T-B-015 |
| 阶段 3 | D5–D6 | 毫秒对齐 + 融合编排 + 降级钳制 + 五类误报抑制 + 双阈值切换 | T-B-016 ~ T-B-020 |
| 阶段 4 | D7 | 端到端 5 份 JSON + 首版指标 + **零误报阻断式守门** | T-B-021 ~ T-B-025 |
| 阶段 5 | D8–D10 | 阈值标定 + 四项消融 + 图 + MODEL_CARD + T9 | T-B-026 ~ T-B-030 |
| 阶段 6 | D11–D12 | 评测报告 + 代码解读 2 段 + 工程规范检查 + 冻结回归 | T-B-031 ~ T-B-034 |
| 可选 | D6 之后（有余力） | 1D-CNN 对照、昇腾一致性比对 | T-B-OPT-01/02 |

---

## 1. 任务总览表

> 「关键路径」列标 ✅ 者位于主关键路径；标 🔴 者为死亡线任务（D3 / D7 / D12 未达成必须触发降级预案）。

| 编号 | 标题 | 阶段 | 依赖前置 | 交付物 | 验收命令 | 工作量 | 关键路径 |
|---|---|---|---|---|---|---|---|
| T-B-001 | IMU 段起点 `t0_ms` 三级解析（解 Q-01） | 阶段 0 | 无（可直接开工） | `model/config.py`（`ImuConfig.start_ts_ms`/`imu_epoch_base_ms`/`resolve_start_ts_ms`）、`tests/test_time_base.py` | `python tests/test_time_base.py -v` | 半天 | ✅ |
| T-B-002 | 配置单一源与生产/演示双预设 | 阶段 0 | T-B-001 | `model/config.py`（5 个 frozen dataclass + 双预设 + CLI + 校验 + 快照）、`tests/test_config.py` | `python tests/test_config.py -v` | 一天 | ✅ |
| T-B-003 | 契约测试补强：`ts` 毫秒量级与相邻窗口断言 | 阶段 0 | `tests/test_schema_contract.py`（只读） | `tests/test_time_semantics.py` | `python tests/test_time_semantics.py -v` | 半天 | — |
| T-B-004 | 五类场景假数据生成器 | 阶段 0 | T-B-002 | `model/mock_scenario.py`、`tests/test_mock_scenario.py` | `python tests/test_mock_scenario.py -v` | 一天 | ✅ |
| T-B-005 | 派生信号层（`motion_level`/`door_open_proxy`/封顶） | 阶段 1 | T-B-002、T-B-004 | `model/signals.py`、`tests/test_signals.py` | `python tests/test_signals.py -v` | 一天 | ✅ |
| T-B-006 | 六态状态机与有序转移规则表 | 阶段 1 | T-B-005 | `model/state_machine.py`、`tests/test_state_machine.py`（第 1 批） | `python tests/test_state_machine.py -v` | 一天 | ✅ |
| T-B-007 | 时序保护、`dwell` 双量与 estop 加速 latch | 阶段 1 | T-B-006 | `model/state_machine.py` 增量、`tests/test_state_machine.py`（第 2 批） | `python tests/test_state_machine.py -v` | 一天 | ✅ |
| T-B-008 | 判决树、置信度与 reason 生成器 | 阶段 1 | T-B-006、T-B-007 | `model/reason.py` | `python tests/test_state_machine.py -v` | 一天 | ✅ |
| T-B-009 | reason 黄金用例（三条示例 + impossible pair） | 阶段 1 | T-B-008 | `tests/test_reason.py`（11 用例） | `python tests/test_reason.py -v` | 半天 | ✅ |
| T-B-010 | D2–D3 验收闸门：假数据到 `OCCUPIED` 并报警 | 阶段 1 | T-B-004、T-B-008、T-B-009 | `tests/test_acceptance.py`、`results/d2_acceptance.log` | `python tests/test_acceptance.py -v` | 半天 | 🔴 卡 D3 |
| T-B-011 | IMU 窗口切分、输入校验与 `ts` 生成（含 CLI） | 阶段 2 | T-B-001、T-B-002 | `model/imu_detect.py`（`detect_imu` + CLI）、`tests/test_imu_detect.py` | `python tests/test_imu_detect.py -v` | 一天 | ✅ |
| T-B-012 | `estop`：模长变化率 + 0.5s 峰值 + sigmoid | 阶段 2 | T-B-011 | `model/imu_detect.py::_estop_score` | `python tests/test_imu_detect.py -v` | 半天 | — |
| T-B-013 | `vibration`（2–8Hz 占比）与 `idle`（方差反向映射） | 阶段 2 | T-B-011 | `model/imu_detect.py::_vibration_score/_idle_score` | `python tests/test_imu_detect.py -v` | 一天 | — |
| T-B-014 | IMU 检测测试收口与 D4 交付 | 阶段 2 | T-B-012、T-B-013 | `tests/test_imu_detect.py`（11 用例）、`results/imu_summary_<case>.json` | `python tests/test_imu_detect.py -v` | 半天 | — |
| T-B-015 | D4 标定与初值回填（Q-09） | 阶段 2 | T-B-014 | `results/imu_calibration.md`、配置初值回填 | `python tests/test_imu_detect.py -v` | 半天 | — |
| T-B-016 | 毫秒对齐器（最近邻 500ms + 前向保持 10s） | 阶段 3 | T-B-011、T-B-014 | `model/fuse.py::Aligner/AlignInfo` | `python tests/test_fuse.py -v` | 半天 | ✅ |
| T-B-017 | 融合编排、降级钳制与后置分级 | 阶段 3 | T-B-016、T-B-008、T-B-005 | `model/fuse.py::FusionRunner/fuse` | `python tests/test_fuse.py -v` | 一天 | ✅ |
| T-B-018 | 五类误报抑制落点与注释反查（M1–M7） | 阶段 3 | T-B-017 | 四处模块注释与门控、`tests/test_false_alarm.py` | `python tests/test_false_alarm.py -v` | 一天 | ✅ |
| T-B-019 | 演示/生产双阈值切换验收（逻辑零改动） | 阶段 3 | T-B-017、T-B-018 | `tests/test_preset_switch.py`、`results/preset_switch_check.md` | `python tests/test_preset_switch.py -v` | 半天 | — |
| T-B-020 | 融合回归与对齐健康度告警（R-04 早暴露） | 阶段 3 | T-B-016、T-B-017 | `results/fusion_health.json` | `python model/fuse.py --mock` | 半天 | — |
| T-B-021 | eval 骨架：批处理、5 份 Decision JSON、timeline | 阶段 4 | T-B-020 | `model/eval.py`、`results/<case>_decision.json`×5、timeline、config_snapshot | `python model/eval.py --cases all --mock` | 一天 | ✅ |
| T-B-022 | `labels.json` 与指标计算（段级 + 帧级 + 响应时长） | 阶段 4 | T-B-021 | `results/labels.json`、`model/eval.py::compute_metrics`、`tests/test_eval.py` | `python tests/test_eval.py -v` | 一天 | ✅ |
| T-B-023 | 混淆矩阵、metrics 产物与口径固化 | 阶段 4 | T-B-022 | `results/confusion_matrix.png`、`metrics.md/csv`、`claims.json` | `python tests/test_eval.py -v` | 一天 | ✅ |
| T-B-024 | **【阻断式守门】正常场景零误报** | 阶段 4 | T-B-021、T-B-022 | `tests/test_no_false_alarm_gate.py`、`results/gate_normal_zero_fp.json` | `python tests/test_no_false_alarm_gate.py -v` | 半天 | 🔴 卡 D7 |
| T-B-025 | 端到端与确定性测试（T8） | 阶段 4 | T-B-021、T-B-023 | `tests/test_end_to_end.py` | `python tests/test_end_to_end.py -v` | 半天 | — |
| T-B-026 | 阈值标定（零误报优先） | 阶段 5 | T-B-024（守门必须先绿） | `model/eval.py --calibrate`、`results/threshold_calibration.md`、`threshold_grid.csv` | `python model/eval.py --calibrate` | 一天 | ✅ |
| T-B-027 | 四项消融实现（开关注入，不复制算法） | 阶段 5 | T-B-026 | `model/eval.py::run_ablation`、`results/ablation.csv` | `python model/eval.py --ablation` | 一天 | ✅ |
| T-B-028 | 消融可视化与一致性校验 | 阶段 5 | T-B-027 | `results/ablation.png`、`tests/test_eval.py` 消融用例 | `python tests/test_eval.py -v` | 半天 | — |
| T-B-029 | `MODEL_CARD.md` | 阶段 5 | T-B-026、T-B-027、T-B-028 | `model/MODEL_CARD.md` | `python tests/test_eval.py -v` | 一天 | ✅ |
| T-B-030 | 评测测试收口（T9 全量） | 阶段 5 | T-B-022、T-B-023、T-B-028、T-B-029 | `tests/test_eval.py`（10 用例） | `python tests/test_eval.py -v` | 半天 | — |
| T-B-031 | `results/EVAL_REPORT.md` | 阶段 6 | T-B-024、T-B-026、T-B-027、T-B-030 | `results/EVAL_REPORT.md` | 人工核对 + 禁用词扫描 | 一天 | ✅ |
| T-B-032 | 关键代码片段解读 2 段 | 阶段 6 | T-B-010、T-B-019、T-B-031 | `results/KEY_CODE_WALKTHROUGH.md` | `python tests/test_engineering_rules.py -v` | 一天 | — |
| T-B-033 | 工程规范静态检查（T10） | 阶段 6 | T-B-021 | `tests/test_engineering_rules.py` | `python tests/test_engineering_rules.py -v` | 半天 | ✅ |
| T-B-034 | **D12 冻结回归（P2 关闭 + 全量回归）** | 阶段 6 | T-B-024、T-B-025、T-B-030、T-B-031、T-B-032、T-B-033 | `results/FREEZE_CHECKLIST.md` | 15 个测试文件全绿 + 两次评测一致 | 半天 | 🔴 卡 D12 |
| T-B-OPT-01 | 1D-CNN IMU 对照实验（可选） | 可选 | T-B-014（主线全绿后） | `model/imu_cnn.py`（可选）、`results/cnn_vs_rule.md` | `python tests/test_imu_detect.py -v` | 一天 | ❌ 不进主线 |
| T-B-OPT-02 | 昇腾一致性比对（可选） | 可选 | T-B-021 + A 侧 NPU 输出 | `model/eval.py --compare-runs`、`results/npu_consistency.md` | `python model/eval.py --compare-runs a.json b.json` | 半天 | ❌ 不进主线 |

> 统计：主线 **34** 个任务（阶段 0：4 / 阶段 1：6 / 阶段 2：5 / 阶段 3：5 / 阶段 4：5 / 阶段 5：5 / 阶段 6：4），可选 **2** 个，合计 36 个。

---

## 2. 阶段 0 · D2 前置（解 Q-01 阻塞、立配置、补契约缺口、备假数据）

### T-B-001 · IMU 段起点 `t0_ms` 三级解析（解 Q-01）

- **交付物**：`model/config.py`（`ImuConfig.start_ts_ms`、`ImuConfig.imu_epoch_base_ms`、`resolve_start_ts_ms(npy_path, cfg) -> tuple[int, str]`）、`tests/test_time_base.py`
- **依赖前置**：无（**本项目第一个开工任务**，不依赖任何其他任务）
- **实现要点**：
  1. 优先级固定为 **① sidecar `<case>_imu.meta.json` 的 `start_ts_ms` → ② `cfg.imu.start_ts_ms`（CLI `--start-ts-ms`）→ ③ `cfg.imu.imu_epoch_base_ms`（默认 `1763300000000`，与 L1 样例同量级）**。
  2. 返回 `(t0_ms, source)`，`source ∈ {"sidecar", "cli", "default"}`；走默认分支必须写 WARN `ts_base_fallback`，走 sidecar 分支写 INFO `ts_base_source=sidecar`。
  3. sidecar 容错不得抛异常：文件不存在 / JSON 解析失败 / `start_ts_ms` 缺失 / 类型非 `int` / 数值小于 `10**12` → 逐级降级并 WARN `sidecar_invalid:<reason>`（REQ-FUNC-005 要求 `t0_ms` 不可解析时不抛异常）。
  4. 路径推导规则写成模块常量：`SIDECAR_SUFFIX = "_imu.meta.json"`，由 `xxx_imu.npy` → `xxx_imu.meta.json`；**本函数不读 `.npy`**（职责单一，读取留给 T-B-011）。
  5. **外部依赖**：A 侧 sidecar 字段口径未定（Q-01 需 A 在 D2 确认）。本任务先落地「CLI + 配置默认」两级可用实现，sidecar 分支以 fixture 自测；A 交付后仅替换读取路径，函数签名不变 → **D2 不被阻塞**。
- **验收方式**：
  - `python tests/test_time_base.py -v` → 3 条断言通过：
    - (a) 存在合法 sidecar 时 `source == "sidecar"` 且 `t0_ms == sidecar.start_ts_ms`；
    - (b) 无 sidecar 且传入 `--start-ts-ms 1763300123000` 时 `source == "cli"`；
    - (c) 两者皆无时 `source == "default"` 且日志捕获到 `ts_base_fallback`。
  - 附加断言：非法 sidecar（缺字段 / 字符串值 / 秒级 10 位值）均不抛异常，退到下一级。
- **追溯**：Q-01（阻塞项）、R-04、R-06、设计 2.4.2「`t0_ms` 解析策略」、REQ-FUNC-005、REQ-DATA-002、DEC-03
- **预估工作量**：半天

### T-B-002 · 配置单一源与生产/演示双预设

- **交付物**：`model/config.py`（`ThresholdConfig` / `ImuConfig` / `ReasonConfig` / `AblationSwitch` / `RuntimeConfig`、`PRESET_PRODUCTION` / `PRESET_DEMO`、`build_runtime_config`、`validate_config`、`config_snapshot`、`ConfigError`）、`tests/test_config.py`
- **依赖前置**：T-B-001（同文件串行扩展，先落 `ImuConfig` 三字段再扩全量）
- **实现要点**：
  1. 全部为 `@dataclass(frozen=True)`；`ThresholdConfig` 十项默认值 `180.0 / 0.70 / 0.60 / 0.80 / 0.80 / 0.15 / 0.05 / 2.0 / 3.0 / 120.0`；`RuntimeConfig.align_tolerance_ms=500`、`align_hold_ms=10000`。
  2. `PRESET_DEMO` **只改两项**：`dwell_threshold=8.0`、`demo_threshold=True`；其余九项与 `PRESET_PRODUCTION` 逐项相等（测试用逐字段 `assertEqual` 固化，防止悄悄分叉）。
  3. CLI 覆盖顺序唯一：`PRESET_*` → 显式参数 → `validate_config()` → 冻结。参数表按设计 2.7.3 的 11 个：`--demo`、`--dwell-threshold`、`--fall-thresh`、`--door-thresh`、`--estop-thresh`、`--idle-thresh`、`--accel-factor`、`--device-id`、`--location`、`--start-ts-ms`、`--seed`。
  4. `validate_config()` 覆盖 **8 类**非法输入（`dwell<=0`、`dwell>500`、`fall/door/estop ∉ [0,1]`、`accel<1.0`、`move_thresh<=stop_thresh`、`device_id` 为空）→ `ConfigError` 文本必须含字段名；CLI 层转退出码 2。
  5. `config_snapshot()` 必须含：10 项阈值 + `imu_epoch_base_ms` 等 IMU 参数 + `mode` + `demo_threshold` + `device_id` + `ablation` 三开关；**不得含任何 `Decision` 字段**（REQ-FUNC-043）。
  6. `config.py` 是依赖图叶子：只允许标准库，不导入 `common.schema`、不导入任何 `model/` 内模块。
- **验收方式**：
  - `python tests/test_config.py -v` → 6 个用例全绿：`test_production_defaults`、`test_demo_preset`（含九项逐项相等）、`test_cli_override`、`test_invalid_configs_rejected`（参数化 8 例，断言含字段名）、`test_snapshot_completeness`、`test_config_immutable`（`FrozenInstanceError`）。
- **追溯**：REQ-CFG-001~005、REQ-CONST-004、REQ-CONST-007、REQ-DATA-003、K9、设计 2.7.1–2.7.5
- **预估工作量**：一天

### T-B-003 · 契约测试补强：`ts` 毫秒量级与相邻窗口断言

- **交付物**：`tests/test_time_semantics.py`（新增文件，**不改** `tests/test_schema_contract.py`）
- **依赖前置**：现有 `tests/test_schema_contract.py`（作为对照基线，只读）
- **实现要点**：
  1. `test_ts_millisecond_scale`：对 `VisionOut` / `IMUEvent` / `Decision` 三个 `ts` 均断言 `10**12 <= ts < 10**13`（13 位量级）且 `isinstance(ts, int)`；这正是现有 11 项测试的覆盖缺口（现有用例用 `ts=0`、`ts=10000`）。
  2. `test_imu_ts_adjacent_gap`：构造 3 条 `IMUEvent(ts=1763300000000 + i*10000)`，断言相邻差恒为 `10000`、`window_sec == 10.0`；同时断言 `isinstance(ts, int)`。
  3. `test_dwell_ms_conversion`：`stop_enter_ts=1763300000000`、`now_ts=1763300190000` → `raw_dwell_ms == 190000`、`dwell_sec == 190.0`（`1e-9` 容差）。**不 import `model.*`**，保证 D2 早期即可运行。
  4. `test_no_second_scale_leak`：断言 `180*1000` 与 `raw_dwell_ms` 同数量级（`10**5`），并用 `abs(180 - 190000) > 1000` 反向证明「秒/毫秒混用会差 3 个数量级」。
  5. 文件末尾 `if __name__ == "__main__": unittest.main(verbosity=2)`，与既有契约测试的运行方式保持一致。
- **验收方式**：
  - `python tests/test_time_semantics.py -v` → 4 条通过；
  - `python tests/test_schema_contract.py -v` → 仍 **11 项通过**（证明补强是追加而非改写）。
- **追溯**：REQ-DATA-002、REQ-FUNC-005、REQ-FUNC-020、REQ-FUNC-049、DEC-03、R-05、设计 1.2.2 未覆盖项 1–3、2.10.2 T1
- **预估工作量**：半天

### T-B-004 · 五类场景假数据生成器

- **交付物**：`model/mock_scenario.py`（`ScenarioBundle` / `ScenarioExpectation` / `generate_scenario` / `make_frames`）、`tests/test_mock_scenario.py`
- **依赖前置**：T-B-002（需要 `RuntimeConfig` 与预设）
- **实现要点**：
  1. `generate_scenario(kind, cfg, seed=0)` 支持五类 `normal / estop / trapped / pry / faint`；提供 `fps=1`（D2–D3 用，220 帧量级）与 `fps=25`（D7 用）两种模式，`ts` 一律 13 位毫秒递增。
  2. `make_frames()` 内置五条序列（`normal_sequence` / `trapped_sequence` / `pry_sequence` / `faint_sequence` / `estop_sequence`），严格按设计 2.10.2 T4 描述构造：`normal` = IDLE 静止 2s → 运行 3s → 停稳 1s → 门开 3s → 门关 1s → 人数 2 → 门开。
  3. 合成 IMU：600 步 `(3,200,3) float32`，含「急停脉冲 / 5Hz 正弦 / 近零方差 / 持续运动」四类；落盘默认到 `results/_mock/`，**绝不写入 `common/demo_data/`**（目录边界 REQ-CONST-003）。
  4. 随机性只用 `np.random.default_rng(seed)`；同 seed 两次生成的 `asdict` 结果必须完全相等（确定性 REQ-QUAL-001）。
  5. 每个 bundle 携带 `expected(event_type, urgency, trapped)`，取值对齐 requirement 附录 A，作为单测与 `--mock` 的自校验基准。
- **验收方式**：
  - `python tests/test_mock_scenario.py -v` → 5 类 bundle 均非空；`expected` 与附录 A 逐类一致；同 seed 两次序列 `==`；`ts` 全为 13 位且严格递增。
- **追溯**：REQ-FUNC-042、REQ-ACC-002、REQ-QUAL-001、REQ-DATA-002、设计 2.2.2 B-8、2.10.2 T4 假数据构造器
- **预估工作量**：一天

---

## 3. 阶段 1 · D2–D3 状态机假数据跑通

### T-B-005 · 派生信号层（`motion_level` / `door_open_proxy` / 人数封顶）

- **交付物**：`model/signals.py`（`SignalEstimator`、`FrameEvidence`）、`tests/test_signals.py`
- **依赖前置**：T-B-002、T-B-004
- **实现要点**：
  1. `FrameEvidence` 为 `frozen dataclass`，字段严格按设计 2.3.2：`ts / person_count / fall_prob / door_approach / crowded / keypoints_ok / motion_level / door_open_signal / imu_estop / imu_idle / imu_vibration / imu_present / flags`；`imu_*` 为 `float | None`。
  2. `motion_level` 派生：有 IMU 时 `clip(1 - idle + 0.3 * vibration, 0, 1)`；无 IMU 时用「人数变化 + `door_approach` 变化」在 1s 窗口内的变化量代理，并在 `flags` 加 `imu_unavailable`。
  3. `door_open_proxy` 三证据联合（**不依赖单一条件**，针对 R-01）：人数较上一帧变化 ≥1、`door_approach` 单帧骤降 ≥0.25、`motion_level` 由 `≥move_thresh` 掉到 `<stop_thresh`；命中后保持 `1000ms`（hold），任何命中帧 `flags += technical_debt`。
  4. `person_count = min(raw_person_count, schema.PERSON_COUNT_MAX)`，原始值写结构化日志字段 `raw_person_count`；`fall_prob/door_approach/crowded` 越界裁剪到 `[0,1]` 并 WARN `field_clipped`。
  5. `reset()` 清空 hold 起点与 `last_person_count`；每段视频 `new SignalEstimator()`，**禁止模块级可变状态**（REQ-QUAL-001）。
  6. 注释固定前缀 `# suppress: <误报场景> -> <REQ 编号>`（本任务至少覆盖 M4 人数封顶与 M1 门开代理抖动两条）。
- **验收方式**：
  - `python tests/test_signals.py -v` → 5 条通过：`idle=0.9 → motion_level≈0.1 < move_thresh`；`imu=None` 时人数 2→3 产生 `motion_level>0`；`person_count=12 → evidence.person_count==8` 且日志含 `raw_person_count=12`；人数变化帧起门开信号保持后转 False；门开帧 `flags` 含 `technical_debt`。
- **追溯**：REQ-FUNC-030、REQ-FUNC-041、REQ-FUNC-011/012、REQ-QUAL-001、R-01、设计 1.1.2 扩展项、2.8 M1/M4
- **预估工作量**：一天

### T-B-006 · 六态状态机与有序转移规则表

- **交付物**：`model/state_machine.py`（`ElevatorState` / `RunClock` / `MachineContext` / `TransitionRule` / `StateMachine`）、`tests/test_state_machine.py`（第 1 批 10 用例）
- **依赖前置**：T-B-005
- **实现要点**：
  1. `ElevatorState` 仅 6 个成员（`IDLE/MOVING/STOPPED/DOOR_OPEN/DOOR_CLOSED/OCCUPIED`），初始 `IDLE`；`MachineContext` 字段按设计 2.1.3(1) 全量落地（含 `raw_dwell_ms` / `accel_extra_ms` / 6 个 `_RunClock` / `transition_count` / `alarmed` / `first_alarm_ts`）。
  2. `RunClock.update(cond, now_ts)` 只保存 `since_ts: int | None`，返回**毫秒数**；所有「持续 1s/3s」判定一律 `Δms >= 1000 / 3000`，**禁止帧计数**（A 侧可能跳帧）。
  3. 规则表为模块级 `tuple[TransitionRule, ...]`，**顺序即优先级**，逐格对应 requirement 附录 B；未命中任何规则 → 自环 + WARN `undefined_transition`（不抛异常）。
  4. 三处顺序必须写死：① 急停优先于停稳（`estop` 命中时 `stop_enter_ts` 取当帧）；② 门开优先于一切滞留；③ `OCCUPIED` 的撤离（门开/空梯/运动恢复）优先于自环判决。
  5. `step(vision, imu_event)` 模块级函数 = 懒创建默认实例，仅用于单帧调试；批量必须用 `StateMachine(cfg)` 实例（`fuse` 每段新建，防串扰）。
  6. 进入 `STOPPED` 记 `stop_enter_ts = 当帧 ts` 且 raw/extra 双清零；`DOOR_OPEN` 时 `stop_enter_ts = None`；`DOOR_CLOSED` 时重置为门关时刻。
- **验收方式**：
  - `python tests/test_state_machine.py -v` → 转移类 10 条通过：初始 `IDLE` 且枚举成员数 6；六态均可达（`transition_count`）；转移表 6 状态 × 8 类输入无空白；25 帧（40ms 步长）→ `MOVING`；运动 2s 后静止 1s → `STOPPED` 且 `stop_enter_ts==当帧 ts`、`raw_dwell_ms==0`；`estop=0.95` 强制 `STOPPED`；`OCCUPIED` 门开当帧 `DOOR_OPEN`+`trapped=False`；`DOOR_OPEN` 连续 60s `dwell_sec==0`；门开 3s 后关 1s → `DOOR_CLOSED`；`DOOR_CLOSED`+人数 2 → `OCCUPIED`。
- **追溯**：REQ-FUNC-009~020、REQ-FUNC-044、REQ-QUAL-004、设计 2.1.3(1)、requirement 附录 B
- **预估工作量**：一天

### T-B-007 · 时序保护、`dwell` 双量与 estop 加速 latch

- **交付物**：`model/state_machine.py` 增量、`tests/test_state_machine.py`（第 2 批 6 用例）
- **依赖前置**：T-B-006
- **实现要点**：
  1. 时序保护：`vision.ts <= ctx.last_ts` → `dropped_frames += 1`、WARN `ts_regression`（含 `prev_ts`/`cur_ts`）、**不推进状态、不累加 dwell、不动任何 `_RunClock`**；输出上一有效判决的定格复制，`ts` 取 `ctx.last_ts`（Q-07 裁定「推进丢弃、输出保留」）。
  2. `raw_dwell_ms = now_ts - stop_enter_ts`（仅基准存在时）；`effective_dwell_ms = raw_dwell_ms + accel_extra_ms`；哨兵：`raw < 0` 或 `raw > 86_400_000` → ERROR `suspicious_time_unit`（R-05 的防秒制泄漏手段）。
  3. latch 四条件固化：`estop > th` → `latch=True` 且记 `estop_latch_ts`；`estop <= th` → `False`；`None` 且 `now - estop_latch_ts <= 10000ms` → 保持；`> 10000ms` → `False`。
  4. 增量规则：`accel_extra_ms += round(Δms * (dwell_accel_factor - 1))`，仅当 `latch == True` 且 `state ∈ {STOPPED, DOOR_CLOSED, OCCUPIED}`。
  5. 判决比较用整数：`effective_dwell_ms > round(dwell_threshold * 1000)`，**严格大于**（等值不判，REQ-FUNC-049）。
  6. `raw` 与 `effective` 双量并存：`REQ-FUNC-020` 的 `190000ms → 190.0s` 精确可测，`REQ-FUNC-027` 的「100s→约 200s」也可测（K1 / Q-10）。
- **验收方式**：
  - `python tests/test_state_machine.py -v` → 追加 6 条通过：`ts=[1763300000000, 1763300000000, 1763299999000, 1763300001000]` 仅首末生效且 `dropped_frames==2`、`raw_dwell_ms` 单调不减；全序列 `imu_event=None` 仍可达 `OCCUPIED` 且 `trapped=True`；`dwell=8.000s`、`th=8s` → `trapped=False`；五个非 `OCCUPIED` 状态遍历均 `trapped=False`；`estop=0.92` 每 10s 一次、真实 100s → `raw≈100000ms`、`effective≈200000ms`（±5%）；一次 estop 后 12s 无事件 → `latch=False` 且 `effective≈raw`。
- **追溯**：REQ-FUNC-021/022/023/027/049、REQ-QUAL-001、DEC-03、Q-07、Q-10、R-05、K1、设计 2.1.3(2)
- **预估工作量**：一天

### T-B-008 · 判决树、置信度与 reason 生成器

- **交付物**：`model/reason.py`（`Verdict` / `ReasonContext` / `ReasonBuilder` / `render_reason` / `assert_pair_legal` / `derive_verdict`）
- **依赖前置**：T-B-006、T-B-007
- **实现要点**：
  1. 判决树严格按 V1→V5 顺序匹配第一条：`faint`（`trapped ∧ keypoints_ok ∧ fall_run≥3000ms ∧ fall_prob>fall_thresh`）→ `pry`（`trapped ∧ door_approach>door_thresh`）→ `trapped` → `estop`（`imu_estop>estop_thresh`）→ `normal`；`faint` 优先于 `pry`（Q-04 裁定）。
  2. 四道硬约束落地并在返回前断言：① `trapped ⟹ urgency>=2`；② `urgency=1 ⟹ event_type=="estop"`；③ `urgency=3 ⟹ event_type=="faint" ∧ trapped`；④ `imu_present=False ⟹ urgency != 3`（本模块只断言，钳制在 `fuse` 后置执行）。
  3. `reason` 九阶段固定 pipeline，空阶段不产出：`dwell`（**必出**）→ `person` → `fall`/`keypoints` → `door_approach` → `imu`（estop→idle→vibration 固定顺序）→ `crowded` → `imu_unavailable` → `technical_debt`（仅 `urgency>=2`）→ `demo_threshold`（仅 `demo_mode=True`）。
  4. 数值格式：`dwell` 取 0 或 1 位小数（整数秒不带小数点）、概率类 2 位小数、`person_count` 整数、标记型 `key=true` / `technical_debt=door_signal_proxy`；**`dwell` 只出秒**，`reason` 中不得出现 10 位以上数字。
  5. 置信度：五通道权重 `dwell=0.40 / person=0.25 / imu=0.20 / fall=0.10 / door=0.05`，按可用通道归一；`estop` 判决用 `0.6*estop + 0.4*(1-s_dwell)`；`normal` 用 `clip(1-max(s_dwell, estop), 0.05, 1.0)`；统一 `round(x, 6)`。
  6. 返回前执行 C1–C4 自检（非空、`normal` ≤2 条、白名单+结构正则、`URGENCY_EVENT_MAP` 组合合法），失败 `AssertionError` 并打印完整 `reason` 便于定位。
- **验收方式**：
  - `python tests/test_state_machine.py -v` → 受影响的 trapped 判决与九字段用例仍全绿；
  - `python tests/test_reason.py -v` → 本阶段可先跑判决树 5 条与 `test_pair_legal_raises`；`urgency=1 + trapped` 必须 `ValueError`。
- **追溯**：REQ-FUNC-032~038、REQ-EXPL-001~007、DEC-01、REQ-FUNC-047、K4/K6、设计 2.5.4 / 2.5.6 / 2.6.1–2.6.3
- **预估工作量**：一天

### T-B-009 · reason 黄金用例（三条示例 + impossible pair）

- **交付物**：`tests/test_reason.py`（11 用例，设计 2.6.4 三条示例落为期望值）
- **依赖前置**：T-B-008
- **实现要点**：
  1. **示例 1 · trapped（生产阈值）** 期望**逐条字符串相等**（顺序敏感）：
     `["dwell=412s > 180s", "person_count=1 >= 1", "imu.idle=0.91 > 0.80", "technical_debt=door_signal_proxy"]`；
     输入证据：`dwell=412s`、`th=180`、`person=1`、`fall=0.31`、`door=0.22`、`estop=0.12`、`idle=0.91`、`vibration=0.20`、`crowded=0.15`、`keypoints_ok=True`。
  2. **示例 2 · pry（演示阈值 8s）** 期望：
     `["dwell=95s > 8s", "person_count=2 >= 1", "door_approach=0.82 > 0.60", "imu_unavailable=true", "technical_debt=door_signal_proxy", "demo_threshold=true"]`。
  3. **示例 3 · faint** 期望：
     `["dwell=212s > 180s", "person_count=1 >= 1", "fall_prob=0.87 > 0.70", "imu.estop=0.92 > 0.80", "imu.idle=0.88 > 0.80", "technical_debt=door_signal_proxy"]`；`urgency==3`、`event_type=="faint"`。
  4. **impossible pair 校验**：`test_pair_legal_raises` 构造 `urgency=1 + event_type="trapped"` → `ValueError`；并补两条对称反例 `urgency=3 + "pry"`、`urgency=2 + "faint"` 均拒绝（DEC-01 的机器表达）。
  5. 辅助用例：`normal` 的 `1 <= len(reason) <= 2`；五类判决的键全部 ∈ 13 键白名单；无「检测到异常 / 疑似困人 / 请及时处理」；无 `\d{10,}` 毫秒泄漏；`keypoints_ok=False` 时含 `keypoints_unreliable=true` 且 `event_type != "faint"`；`crowded=0.1 vs 0.9` 置信度单调下降而 `trapped` 不变。
- **验收方式**：
  - `python tests/test_reason.py -v` → **11 条通过**，其中 `test_unique_trapped_reason`、`test_pry_demo_reason`、`test_faint_reason` 为逐条字符串相等断言（不接受「包含」）。
- **追溯**：REQ-EXPL-001~007、REQ-FUNC-029/032/033/035/036/047、DEC-01、设计 2.6.4「三条完整示例可直接作为单测期望值」、2.10.2 T5
- **预估工作量**：半天

### T-B-010 · D2–D3 验收闸门：假数据跑到 `OCCUPIED` 并报警

- **交付物**：`tests/test_acceptance.py`（两条验收用例）、`results/d2_acceptance.log`
- **依赖前置**：T-B-004、T-B-008、T-B-009
- **实现要点**：
  1. `test_acceptance_state_machine_reaches_occupied`：用 `mock_scenario` 生成 trapped 场景（1 帧/秒、约 220 帧、13 位毫秒 `ts`），逐帧 `StateMachine.step()`；断言状态轨迹依次包含 `IDLE / MOVING / STOPPED / DOOR_CLOSED / OCCUPIED`。
  2. 断言存在 `trapped=True` 帧；首个 `trapped=True` 帧满足 `urgency==2`、`event_type=="trapped"`、`dwell_sec > 8.0`。
  3. 全部 `Decision` 通过九字段校验（字段名/类型/取值范围：`urgency ∈ 0..3`、`people_count ∈ 0..8`、`confidence ∈ [0,1]`）且 `reason` 非空。
  4. 把完整状态轨迹 + 首个告警帧 JSON 写入 `results/d2_acceptance.log`（作为 REQ-ACC-002 的机器证据）。
  5. `test_acceptance_imu_five_cases_nonempty`：5 段合成 npy（600 步）→ `detect_imu`，每段 `len>=3`、`window_sec` 全 10.0、`ts` 相邻差 10000；**D3 时以 `unittest.skipUnless` 跳过，T-B-011/T-B-014 完成后必须转为全绿**。
  6. 失败时打印完整状态轨迹（设计要求：越晚发现代价越大）。
- **验收方式**：
  - `python tests/test_acceptance.py -v` → `test_acceptance_state_machine_reaches_occupied` **PASS**（D3 晚间必须绿）；IMU 用例此时为 skip 并显式打印 `SKIP: pending T-B-014`。
- **追溯**：REQ-ACC-002、REQ-ACC-003、REQ-QUAL-004、REQ-FUNC-009~019、设计 2.10.3
- **预估工作量**：半天（**卡 D3 死亡线**）

---

## 4. 阶段 2 · D4 IMU 事件检测

### T-B-011 · IMU 窗口切分、输入校验与 `ts` 生成（含 CLI）

- **交付物**：`model/imu_detect.py`（`detect_imu` / `detect_imu_with_config` / `RuleBasedImuDetector` 骨架 / CLI）、`tests/test_imu_detect.py`（第 1 批）
- **依赖前置**：T-B-001、T-B-002
- **实现要点**：
  1. 严格整窗切分：`n_win = N // 200`；`tail = N - n_win*200`；`tail > 0` → WARN `tail_dropped:<n> steps`；`n_win == 0` → 返回 `[]` + WARN `insufficient window: N=199 < 200`（**禁止补零伪造事件**）。
  2. 校验顺序固定：`ndim==3` → `shape[1:]==(200,3)` → `dtype==float32` → `np.isfinite().all()`；任一失败抛 `ValueError`，文本必须含**文件名与实际 shape/dtype**。
  3. `ts_i = t0_ms + (i+1)*10000`（窗口结束时刻），`t0_ms` 来自 T-B-001 的 `resolve_start_ts_ms()`；`window_sec` 恒 `schema.IMU_WINDOW_SEC`（10.0）。
  4. CLI：`python model/imu_detect.py --npy <path> [--start-ts-ms <int>] [--out <json>] [--verbose]`；`ValueError` → **退出码 2 + 明确错误文本**（不打印 traceback）；`--help` 完整说明。
  5. 本模块**禁止** import `state_machine` / `fuse` / `reason` / `eval` / `vision`；返回注解只含 `IMUEvent`，不出现 `trapped`/`urgency`（REQ-FUNC-007 职责隔离）。
  6. 文件头注释写明「10 秒窗口只做事件检测，困人由状态机 + 长时间累积判定」。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` → 窗口类 6 条通过：`N=600 → 3`；`N=650 → 3` + WARN `tail_dropped`；`N=199 → []` + WARN `insufficient window`；`window_sec` 全 10.0；相邻 `ts` 差 10000 且 13 位；5 类非法 npy 均 `ValueError` 且文本含文件名/形状。
  - `python model/imu_detect.py --npy <fixture>` → 退出码 0；非法输入退出码 2。
- **追溯**：REQ-FUNC-001/005/006/007/008、REQ-DATA-009、REQ-QUAL-002、设计 2.2.2 B-1/B-4、2.4.1/2.4.2
- **预估工作量**：一天

### T-B-012 · `estop`：模长变化率 + 0.5s 峰值 + sigmoid

- **交付物**：`model/imu_detect.py::_estop_score`、`tests/test_imu_detect.py` 的 estop 用例
- **依赖前置**：T-B-011
- **实现要点**：
  1. 模长 `a[t] = sqrt(ax²+ay²+az²)`；变化率 `r[t] = |a[t]-a[t-1]|/0.05`（`t=1..199`，单位：归一化单位/秒）。
  2. 短时峰值：长度 10 步（0.5s）滑窗取**峰值**（不是均值，急停是突变，平均会稀释）。
  3. `estop = 1/(1+exp(-gain*(peak-center)))`，`center=estop_rate_center`（初值 0.55）、`gain=estop_rate_gain`（初值 6.0），结果 `clip(0,1)`。
  4. **不做跨窗平滑**（融合层已有最近邻 + 前向保持，双处平滑会让告警延迟指标失真）。
  5. 注释 `# suppress: 轻微晃动 -> REQ-FUNC-048`：短窗峰值 + `center` 取正常段 P99 + `estop_thresh=0.8` 三重保证。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` → 急停脉冲（第 100–110 步幅值 3× 基线）`estop >= 0.8`；平稳段（±5% 噪声）`estop < 0.6`；任意输入 `0 <= estop <= 1`。
- **追溯**：REQ-FUNC-002、REQ-FUNC-048、设计 2.4.3、2.8 M5
- **预估工作量**：半天

### T-B-013 · `vibration`（2–8Hz 占比）与 `idle`（方差反向映射）

- **交付物**：`model/imu_detect.py::_vibration_score/_idle_score`、`tests/test_imu_detect.py` 对应用例
- **依赖前置**：T-B-011
- **实现要点**：
  1. `vibration`：逐通道去均值 → `rfft` 功率谱 → `P[20:81] / P[1:100]`（`Δf=0.1Hz`，2–8Hz 含端点）→ 三通道取 `max` → 分段线性 `clip((ratio-low)/(high-low), 0, 1)`，初值 `low=0.25`、`high=0.60`。
  2. `idle`：三通道方差均值 `var` → `1/(1+exp(gain*(var-center)))`，初值 `center=0.020`、`gain=120.0`；方差越小 → `idle→1`。
  3. `vibration` 取三通道 `max`（任一轴异常即异常），**不是 mean**；分母必须剔除 DC `bin 0`。
  4. 注释写明 `idle` 不直接驱动状态转移，只经 `signals.motion_level = 1 - idle` 间接影响 `MOVING`/`STOPPED`，并在 `reason` 中作「确实停着不动」的辅助证据。
  5. 全部参数从 `ImuConfig` 注入，模块内零阈值字面量。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` → 5Hz 单频 `vibration > 0.7` 且比平稳段高 >0.4；任意输入 `0 <= vibration <= 1`；全零 200 步 `idle >= 0.9`；持续运动 `idle <= 0.2`。
- **追溯**：REQ-FUNC-003、REQ-FUNC-004、REQ-FUNC-028、REQ-CFG-001、R-03、设计 2.4.4 / 2.4.5
- **预估工作量**：一天

### T-B-014 · IMU 检测测试收口与 D4 交付

- **交付物**：`tests/test_imu_detect.py`（T6 全 11 用例）、`results/imu_summary_<case>.json`
- **依赖前置**：T-B-012、T-B-013
- **实现要点**：
  1. 补齐 5 类非法 npy 用例：`NaN` / `Inf` / `float64` / `(N,199,3)` / `(N,200,2)`，逐条断言错误文本含文件名与形状。
  2. `test_no_vision_import`：`sys.modules` + AST 双重检查，确认 `model.imu_detect` 未导入 `vision` / `state_machine`。
  3. 对 5 段 npy 批量跑 `detect_imu`，落 `results/imu_summary_<case>.json`（每窗 `ts/estop/vibration/idle` 摘要）；A 未交付真实 npy 时使用 T-B-004 合成数据并显式标注 `source=mock`。
  4. 断言 `demo_estop` 段 `max(estop)` 比 `demo_normal` 高 ≥0.2（REQ-ACC-003 的可判别性证据）。
  5. 把 T-B-010 的 IMU 验收用例从 skip 转为启用，确认 `python tests/test_acceptance.py -v` 两条全绿。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` → **11 条通过**；
  - `python tests/test_acceptance.py -v` → **2 条通过**（IMU 用例不再 skip）；
  - `python model/imu_detect.py --npy common/demo_data/demo_estop_imu.npy --verbose` → 退出码 0 并打印摘要表。
- **追溯**：REQ-FUNC-001~008、REQ-ACC-003、REQ-QUAL-005、设计 2.10.2 T6
- **预估工作量**：半天

### T-B-015 · D4 标定与初值回填（Q-09）

- **交付物**：`results/imu_calibration.md`、`model/config.py` 初值更新、`docs/spec/requirement.md` 第 9 节阈值表数值行回填
- **依赖前置**：T-B-014
- **实现要点**：
  1. `estop_rate_center` 取正常段 `peak` 的 **P99**；`estop_rate_gain` 由 `sigmoid(gain*(3b-b)) >= 0.8 → 12b >= 1.386` 反解，并留 10% 余量。
  2. `vib_ratio_low` 取正常段 `ratio` 的 P95；`vib_ratio_high` 取异常振动段 `ratio` 中位数。
  3. `idle_var_center` 取「运行段方差」与「静止段方差」分布中点；`idle_var_gain` 保证 `var≈0 → idle≥0.95`、`var≥0.05 → idle≤0.05`。
  4. `idle_thresh / move_thresh / stop_thresh` 初值（0.80 / 0.15 / 0.05）在假数据 + 5 段上验证后回填；通过则记录「维持初值」。
  5. 标定记录必须写明样本段名、统计量、选定值与理由；**先写「正常场景误报=0」，再写召回**（REQ-CONST-005 的顺序要求）。
  6. 回填后必须回归 `tests/test_config.py` 与 `tests/test_imu_detect.py`，不得因换初值变红。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` 与 `python tests/test_config.py -v` 在回填后全绿；
  - `results/imu_calibration.md` 首行含「正常场景误报=0」，且每项阈值附数据来源。
- **追溯**：REQ-CONST-004、REQ-CONST-005、REQ-FUNC-002/003/004、Q-09、OPN-03、设计 2.4.3–2.4.5
- **预估工作量**：半天

---

## 5. 阶段 3 · D5–D6 融合与误报抑制

### T-B-016 · 毫秒对齐器（最近邻 500ms + 前向保持 10s）

- **交付物**：`model/fuse.py::Aligner`、`AlignInfo`、`tests/test_fuse.py` 对齐用例
- **依赖前置**：T-B-011、T-B-014
- **实现要点**：
  1. 预先将 `imu` 的 `ts` 转 `np.ndarray[int64]`，用 `numpy.searchsorted` 二分，每帧 `O(log W)`。
  2. 三档判定固定顺序：① `|e* - f| <= 500ms` → `nearest`；② `e_prev = max{e <= f}` 且 `f - e_prev <= 10000ms` → `hold`；③ 否则 `none`。
  3. 等距情形取**较早**事件（`side="left"` 后比较左右邻居），保证确定性（REQ-QUAL-001）。
  4. 每帧记录 `AlignInfo(match, delta_ms)`，写入 timeline 日志（REQ-EVAL-008 的人工复核入口）。
  5. 按设计 2.1.3(3) 的验收对照自测：事件 `10000/20000/30000`、帧 `31000` → 最近邻差 11000 失败、前向保持 11000 > 10000 失败 → `none`。
- **验收方式**：
  - `python tests/test_fuse.py -v` → 5 条对齐用例通过：`ts=10000` 帧 `10400` → nearest；帧 `10600` → 回落分支（按实现口径断言 `hold` 或 `none`）；事件 `30000` 帧 `40000` → `hold` 且 `delta_ms==10000`；帧 `41000` → `None`；等距取较早。
- **追溯**：REQ-FUNC-026、REQ-FUNC-022、REQ-QUAL-001、K3、设计 2.1.3(3)、2.5.2
- **预估工作量**：半天

### T-B-017 · 融合编排、降级钳制与后置分级

- **交付物**：`model/fuse.py`（`FusionRunner` / `fuse` / `fuse_with_config`）、`tests/test_fuse.py` 其余用例
- **依赖前置**：T-B-016、T-B-008、T-B-005
- **实现要点**：
  1. 入口防御性稳定排序（按 `ts`，不信任外部顺序）；`vision == []` → 返回 `[]` + 日志说明（不得凭 IMU 伪造 `trapped`）。
  2. 每段 `new SignalEstimator(cfg)` + `new StateMachine(cfg)`；每帧 `align → estimator.update → machine.step_evidence` → append；返回 `len == len(vision)`。
  3. `imu` 为空 / 文件缺失 / `detect_imu` 抛 `ValueError` → `imu_present=False`、全对齐 `None`、**返回前逐条 `urgency = min(urgency, 2)`**（钳制在判决之后，保留 `faint` 证据供日志与复核，K5）。
  4. `keypoints_ok=False` → `fall_prob` 置 0（**置 0 占位，不是跳过**）+ `flags += keypoints_unreliable`；概率越界裁剪；`person_count` 封顶。
  5. 门代理生效 → `flags += technical_debt`，`urgency >= 2` 时写入 `reason`（`normal` 帧只进结构化日志，避免突破 ≤2 条上限）。
  6. 单帧内部异常 → 该帧输出 `normal / confidence=0` + ERROR，**不中断整段**（REQ-QUAL-002）。
- **验收方式**：
  - `python tests/test_fuse.py -v` → **9 条通过**：750 帧 → 750 条；空 vision + 强 estop → `[]` 且无 `trapped`；`imu=[]` → 全部 `reason` 含 `imu_unavailable=true` 且无 `urgency==3`；`person_count=12 → people_count==8`；降级输出 `dataclasses.asdict` 键集合 == 契约 9 键；概率 1.3/-0.2 裁剪；单帧异常不中断。
- **追溯**：REQ-FUNC-025/029/030/031/039/041/043、REQ-QUAL-002、K5/K6、设计 2.5.1 / 2.5.3 / 2.1.3(3) 降级路径
- **预估工作量**：一天

### T-B-018 · 五类误报抑制落点与注释反查（M1–M7）

- **交付物**：`model/state_machine.py` / `model/signals.py` / `model/reason.py` / `model/imu_detect.py` 的门控与注释、`tests/test_false_alarm.py`
- **依赖前置**：T-B-017
- **实现要点**：
  1. 逐条落地设计 2.8 的 M1–M7，每处注释固定前缀 `# suppress: <场景> -> <REQ 编号>`；可用 `grep -rn "suppress:" model/` 反查 ≥7 条。
  2. **M1 正常到站**：门开信号为真 → `stop_enter_ts=None`、`raw_dwell_ms=0`、`accel_extra_ms=0`、`alarmed=False`、当帧 `trapped=False`。
  3. **M2 检修停梯/空梯**：`person_count == 0 ⟹ trapped=False`（**无论 dwell 多长**），持续 3s 后回 `IDLE` 并清零。
  4. **M3 蹲下捡东西**：`fall_run >= fall_persist_sec*1000`（3s）才允许 faint；单帧或 2s 弯腰不成立。**M6 门长开**：`DOOR_OPEN` 超 120s 只记 `long_open`，dwell 恒 0，不判困人。
  5. **M4 人多拥挤**：`crowded` 只降 `confidence`（`s_person *= (1 - 0.5*crowded)`）并写 `crowded=...`，**不得把 `trapped=True` 改为 False**；`people_count` 仍封顶 8。**M5 轻微晃动**：`estop < 0.8` 且无 estop 事件。**M7 时序抖动**：回退帧不推进、不累加。
  6. 测试逐条构造反例：正常到站、检修停梯 600s 人 0、蹲下 2s、拥挤 0.9、日常晃动、门开 130s、`ts` 抖动。
- **验收方式**：
  - `python tests/test_false_alarm.py -v` → **7 条通过**，每条测试名可映射到 M1–M7；
  - `grep -rn "suppress:" model/ | wc -l` ≥ 7。
- **追溯**：REQ-FUNC-044~050、REQ-CONST-005、REQ-FUNC-050、设计 2.8 M1–M7（M3' 髋高属 A，不在 B 侧实现）
- **预估工作量**：一天

### T-B-019 · 演示/生产双阈值切换验收（逻辑零改动）

- **交付物**：`tests/test_preset_switch.py`、`results/preset_switch_check.md`
- **依赖前置**：T-B-017、T-B-018
- **实现要点**：
  1. 同一份 **20 秒** trapped 假数据：`PRESET_PRODUCTION`（180s）跑 → `trapped=True` 出现次数为 **0**；`PRESET_DEMO`（8s）跑 → 出现 `trapped=True`，且 `reason` 含 `demo_threshold=true` 与 `dwell=... > 8s`。
  2. 两次运行共用同一个 `fuse_with_config()`；用 AST 扫描断言算法模块函数体内**不存在** `if demo:` / `if cfg.demo_threshold:` 分叉（`demo_threshold` 只作为 `ReasonBuilder` 上下文）。
  3. CLI 等价性：`--dwell-threshold 8` 与 `--demo` 产生等价判决（逐帧 `trapped/urgency/event_type` 完全相等），`reason` 差异仅「demo 标记 + 阈值数值」。
  4. 20 秒数据必须能触发 → 断言首个 `trapped=True` 帧距首个停稳时刻 `≤20000ms`（演示现场不冷场）。
  5. 结论写入 `results/preset_switch_check.md`：列出两次配置快照差异（仅 `dwell_threshold` 与 `demo_threshold` 两项），并注明「代码逻辑零改动」。
- **验收方式**：
  - `python tests/test_preset_switch.py -v` → **4 条通过**；
  - 手工执行 `python model/eval.py --cases all --mock` 与 `python model/eval.py --cases all --mock --demo`，比较 5 份 JSON 的 `trapped` 序列：演示版出现报警、生产版为 0。
- **追溯**：REQ-CFG-003、REQ-CONST-007、REQ-EXPL-006、REQ-CFG-002、K10、设计 2.7.2「只改配置不改逻辑」、任务卡坑 1
- **预估工作量**：半天

### T-B-020 · 融合回归与对齐健康度告警（R-04 早暴露）

- **交付物**：`results/fusion_health.json`、`model/fuse.py` 对齐统计增量
- **依赖前置**：T-B-016、T-B-017
- **实现要点**：
  1. 统计每段 `match` 分布（`nearest/hold/none` 占比）与 `mean(|delta_ms|)`，落 `results/fusion_health.json`。
  2. `none` 占比 **> 50%** → 显式 WARN `imu_alignment_degraded`（R-04 的「指标表面正常、IMU 实际全废」必须在 D7 前暴露）。
  3. `hold` 连续超过一个窗长（>10000ms）必须告警，保证 latch 与对齐口径一致。
  4. 对 5 段假数据跑一遍，输出健康度表；断言 estop 段 `nearest` 占比 > 30%。
  5. 健康度表进 `results/EVAL_REPORT.md` 的「数据与对齐质量」小节（T-B-031 引用）。
- **验收方式**：
  - `python tests/test_fuse.py -v` → 原 9 条 + 新增 2 条（健康度统计、none 占比 WARN）全绿；
  - `python model/fuse.py --mock --report-health` → 退出码 0 并打印每段 `nearest/hold/none` 占比表。
- **追溯**：R-04、REQ-FUNC-026、REQ-EVAL-008、设计 2.11.1 R-04 缓解措施②③
- **预估工作量**：半天

---

## 6. 阶段 4 · D7 端到端 + 首版指标

### T-B-021 · eval 骨架：批处理、5 份 Decision JSON、timeline

- **交付物**：`model/eval.py`（`load_case` / `run_case` / `materialize` / CLI）、`results/<case>_decision.json` ×5、`results/timeline_<case>.jsonl`、`results/config_snapshot.json`
- **依赖前置**：T-B-020
- **实现要点**：
  1. CLI：`--cases all|<逗号列表>`、`--demo`、`--labels`、`--out`、`--seed`、`--ablation`、`--mock`、`--vision-dir`；`--mock` 使用 T-B-004 合成数据，**A 未交付时不阻塞 D7**。
  2. npy 用 `mmap_mode='r'` 控制内存；VisionOut 序列从 A 的 JSONL 逐行 `VisionOut(**d)` 构造，字段不符则跳过该帧并 WARN（不中断）。
  3. 落盘：`<case>_decision.json`（`asdict`、`ensure_ascii=False`、浮点 `round(x,6)`、禁 `NaN/Inf`）、`timeline_<case>.jsonl`（`ts/state/trapped/urgency/event_type/dwell_ms/raw_dwell_ms/flags/match/delta_ms`）、`config_snapshot.json`。
  4. 退出码：全部成功 0；单段失败记 `FAILED` 其余继续（仍 0）；全部失败 1；配置非法 2。
  5. 日志首行固定 `{"event":"run_start","config":config_snapshot(cfg)}`，其余运行日志统一 JSON Lines 写 `results/run_<ts>.jsonl`（REQ-CFG-005、REQ-QUAL-003）。
  6. 控制台打印 `[i/5] <case> ... frames=... event=... trapped_frames=... OK|FAILED`；对 `urgency ≥ 2` 的帧打印四项告警要素 `location/people_count/urgency/reason`（REQ-FUNC-053）。
  7. `--timing` 开关：输出单窗检测 P95、批处理总耗时与进程 RSS 峰值（REQ-PERF-001/002/003）；RSS 取数在 Windows/Linux 均可用的实现路径，取不到时打印 `RSS=N/A` 而非崩溃。
- **验收方式**：
  - `python model/eval.py --cases all --mock --out results/` → 退出码 0；
  - `ls results/*_decision.json | wc -l` == **5**；逐个 `python -c "json.load(open(f))"` 成功且字段缺失数为 0；`timeline_*.jsonl` 行数 == 对应帧数。
- **追溯**：REQ-EVAL-001、REQ-DATA-004/005/009、REQ-CFG-005、REQ-FUNC-051/053、REQ-QUAL-002/003、REQ-PERF-001/002/003、设计 2.9.1 / 2.9.6
- **预估工作量**：一天

### T-B-022 · `labels.json` 与指标计算（段级 + 帧级 + 响应时长）

- **交付物**：`results/labels.json`、`model/eval.py::segment_level/compute_metrics/write_claims`、`tests/test_eval.py` 指标手算用例
- **依赖前置**：T-B-021
- **实现要点**：
  1. `labels.json` 结构严格按设计 2.9.2：`expected_event` / `expected_urgency` / `observed_ms` / `stop_enter_ts` / `note`；**人工标注产物，纳入版本管理，评测不得自动生成**。
  2. 段级 `pred_event = 段内优先级最高 event_type`（`faint > pry > trapped > estop > normal`，等价 `urgency` 最大者）；帧级作为辅助定位口径。
  3. 指标集：每类 P/R/F1、`trapped` 二分类（段级 + 帧级）、漏报率、段级/帧级误报率、平均响应时长 `first_alarm_ts - (stop_enter_ts + round(th*1000))`（同帧记 0.0）。
  4. 分母为 0 时输出 `0.0` 并标 `n/a(no positive)`，**不得省略行**（空值数必须为 0）。
  5. 「次/天」只在 `observed_hours > 0` 时计算：`fp_episodes / observed_hours * 24`，并在 `claims.json` 标 `extrapolated: true` 与 `observed_hours`。
  6. 所有输入固定 `--seed`，两次运行浮点差异 ≤ `1e-6`。
- **验收方式**：
  - `python tests/test_eval.py -v` → `test_metrics_hand_computed`：3 段小样本（正/负混合）的 P/R/F1 与 Python 手算值一致（`1e-9`）；`trapped_precision/recall` 段级 + 帧级均有值。
- **追溯**：REQ-EVAL-003、REQ-EVAL-005/006、REQ-ACC-005、REQ-QUAL-001、设计 2.9.2 / 2.9.3
- **预估工作量**：一天

### T-B-023 · 混淆矩阵、metrics 产物与口径固化

- **交付物**：`results/confusion_matrix.png`、`results/metrics.md`、`results/metrics.csv`、`results/claims.json`、`model/eval.py::plot_confusion/write_metrics`
- **依赖前置**：T-B-022
- **实现要点**：
  1. 5×5 事件矩阵 + 2×2 `trapped` 矩阵；行列标签为五类事件名 / `trapped` / `non_trapped`。
  2. `matplotlib` **函数内延迟导入**，不得出现在 `model/__init__.py` 导入链（冷启动 ≤3s，REQ-PERF-004）。
  3. `metrics.md` 头部由代码生成（禁止手写）：`SCOPE_STATEMENT` 原文 + 样本量 + `observed_hours` + 生成命令 + `config_snapshot.json` 路径。
  4. 「误报次数/天」列标题必须写成「误报次数/天（基于 X 秒观测换算，仅示意，不可外推）」。
  5. `claims.json` 每个数字带 `{metric, value, source_file, source_line, scope, extrapolated}`。
  6. 产物文件名全英文小写，路径相对项目根（REQ-DATA-006/007）。
- **验收方式**：
  - `python model/eval.py --cases all --mock --out results/` → `confusion_matrix.png`、`metrics.md`、`metrics.csv`、`claims.json` 均存在且非空；
  - `python tests/test_eval.py -v` → `test_confusion_labels`、`test_scope_statement_present`、`test_fp_per_day_label`、`test_claims_traceable` 通过。
- **追溯**：REQ-EVAL-002、REQ-EVAL-004/005/006、REQ-CONST-006、K8、设计 2.9.5 / 2.9.6
- **预估工作量**：一天

### T-B-024 · 【阻断式守门】正常场景零误报

- **交付物**：`tests/test_no_false_alarm_gate.py`、`results/gate_normal_zero_fp.json`
- **依赖前置**：T-B-021、T-B-022
- **实现要点**：
  1. 对 `demo_normal`（无真实数据时用 T-B-004 的 normal 场景，20 秒 / 300 帧）跑全链路 `detect_imu → fuse`，断言 `sum(d.trapped for d in decisions) == 0`；出现即 `AssertionError`，并打印首个误报帧的 `ts` + 完整 `reason`。
  2. 同时断言 `max(urgency) <= 1`、帧级误报率 `== 0.0`，计数写入 `results/gate_normal_zero_fp.json`（`normal_frames` / `trapped_true` / `first_fp_ts`）。
  3. **阻断式语义**：本用例失败 → 禁止进入 D8 阈值标定（T-B-026 的前置条件），并在 `results/EVAL_REPORT.md` 的「守门记录」中留痕。
  4. 覆盖门开清零路径：断言 normal 段至少出现一次 `DOOR_OPEN` 转移且 `alarmed=False`、`raw_dwell_ms==0`（M1 生效证据）。
  5. 该守门必须对生产预设与演示预设**各跑一次**（两种配置都零误报）。
- **验收方式**：
  - `python tests/test_no_false_alarm_gate.py -v` → 2 条通过（生产/演示各一条），输出 `normal_frames=X trapped_true=0 fp_rate=0.0`。
- **追溯**：REQ-ACC-005、REQ-FUNC-044/037、REQ-FUNC-050、REQ-CONST-005、设计 2.8 / 2.9.3 误报率口径
- **预估工作量**：半天（**卡 D7 死亡线**）

### T-B-025 · 端到端与确定性测试（T8）

- **交付物**：`tests/test_end_to_end.py`
- **依赖前置**：T-B-021、T-B-023
- **实现要点**：
  1. `--mock` 生成五类场景 → `fuse`，5 组输出非空、九字段合法、`reason` 非空。
  2. 断言 `{d.event_type}` 覆盖 `normal/estop/trapped/pry/faint` 五类（REQ-FUNC-052）。
  3. JSON 写盘再 `json.load`：字段缺失 0、无 `NaN`/`Infinity`。
  4. 同输入跑 3 次，三次 `asdict` 深度相等（浮点 `1e-6`）→ 证明确定性（REQ-QUAL-001 / REQ-EVAL-007）。
  5. 断言 5 份文件名匹配 `^[a-z0-9_]+_decision\.json$`，无中文名。
- **验收方式**：
  - `python tests/test_end_to_end.py -v` → **4 条通过**。
- **追溯**：REQ-FUNC-042/051/052/054、REQ-DATA-005/006、REQ-QUAL-001、REQ-EVAL-007、设计 2.10.2 T8
- **预估工作量**：半天

---

## 7. 阶段 5 · D8–D10 阈值标定 + 消融 + MODEL_CARD

### T-B-026 · 阈值标定（零误报优先）

- **交付物**：`model/eval.py --calibrate`、`results/threshold_calibration.md`、`results/threshold_grid.csv`
- **依赖前置**：T-B-024（守门必须先绿，否则标定无意义）
- **实现要点**：
  1. 网格：`dwell_threshold ∈ {6, 8, 10, 150, 180, 200}`（演示/生产分段）、`fall_thresh ∈ {0.6, 0.7, 0.8}`、`door_thresh ∈ {0.5, 0.6, 0.7}`、`estop_thresh ∈ {0.7, 0.8, 0.9}`；固定 `--seed`。
  2. 选择顺序写死：**先过滤「normal 段 `trapped=True` 帧数 == 0」的候选集**，再在剩余集内按 `trapped recall → F1` 排序（REQ-FUNC-050 的机器实现）。
  3. 输出表**先列「正常场景误报=0」，再列召回**；顺序颠倒视为不满足（REQ-CONST-005 验收原文）。
  4. 每个阈值附选择理由与数据来源（哪一段、哪一统计量）；被淘汰候选保留一行（可追溯）。
  5. 回填 `model/config.py` 默认与 `MODEL_CARD.md`；若初值通过则记录「维持初值」。
- **验收方式**：
  - `python model/eval.py --cases all --mock --calibrate` → 退出码 0，生成 `threshold_calibration.md` 与 `threshold_grid.csv`；
  - `python tests/test_eval.py -v` → `test_calibration_order` 通过（断言「正常场景误报=0」出现位置早于 recall 行）。
- **追溯**：REQ-CONST-004/005、REQ-FUNC-050、REQ-CFG-002、Q-09、设计 2.7 / 2.9.4
- **预估工作量**：一天

### T-B-027 · 四项消融实现

- **交付物**：`model/eval.py::run_ablation`、`results/ablation.csv`、`model/config.py::AblationSwitch` 接线
- **依赖前置**：T-B-026
- **实现要点**：
  1. `baseline` 全 `True`；`no_fall` 强制 `fall_prob=0`（等价 keypoints 降级路径）；`no_imu` 注入 `imu=[]`（走 `imu_unavailable` + 钳制 ≤2）；`no_temporal` 关闭 `fall_persist_sec` + 全部 `_RunClock` 最短持续 + estop 0.5s 峰值保持（**门开清零保留**，属业务语义非滤波器）。
  2. 消融只通过 `AblationSwitch` 注入，**禁止复制第二套 `step` / 规则表**（防止「消融版本」与主版本代码分叉）。
  3. 产物 `ablation.csv`：4 行 × `{precision, recall, f1, fp_count, delta_*}`，**每格必填**，`n/a` 不下沉为空白（REQ-EVAL-010）。
  4. 结论句方向必须与 `delta` 符号一致；某项无提升必须如实写「无显著提升」（REQ-EVAL-012）。
  5. 消融口径（Q-06 裁定）写入 `MODEL_CARD.md`（T-B-029）。
- **验收方式**：
  - `python model/eval.py --cases all --mock --ablation` → 退出码 0；
  - `python tests/test_eval.py -v` → `test_ablation_four_rows` 通过；`ablation.csv` 恰 **4 数据行**且无空单元格。
- **追溯**：REQ-EVAL-009、REQ-EVAL-010、REQ-EVAL-012、OPN-06、Q-06、K10、设计 2.9.4
- **预估工作量**：一天

### T-B-028 · 消融可视化与一致性校验

- **交付物**：`results/ablation.png`、`tests/test_eval.py` 消融用例
- **依赖前置**：T-B-027
- **实现要点**：
  1. 分组柱状图（4 组 × 4 指标），每柱标注相对 `baseline` 的 `delta`。
  2. 图与 `ablation.csv` 必须由**同一份 `rows`** 渲染，保证数值一致；测试先断言数据源一致再校验图产物存在。
  3. 断言 4 行 × 4 指标非空，`delta` 符号与结论句方向一致。
  4. `matplotlib` 延迟导入；图内标签全英文，避免中文字体缺字方框。
- **验收方式**：
  - `python tests/test_eval.py -v` → `test_ablation_four_rows`、`test_ablation_delta_consistency` 通过；
  - `results/ablation.png` 可打开、非空（文件大小 > 10KB）。
- **追溯**：REQ-EVAL-011、REQ-EVAL-012、REQ-ACC-007、设计 2.9.4 消融产物
- **预估工作量**：半天

### T-B-029 · `MODEL_CARD.md`

- **交付物**：`model/MODEL_CARD.md`
- **依赖前置**：T-B-026、T-B-027、T-B-028
- **实现要点**：
  1. 六节齐全：任务定义与输入输出、规则组成（视觉规则 + IMU 检测 + 状态机）、数据（训练数据＝无 / 验证数据＝5 段）、指标表 + 消融表、已知局限与技术债（R-01/R-02/R-03/R-04/R-08）、与现有方案的差异。
  2. **演示参数单列一节**：`dwell_threshold` 生产 180s / 演示 8s，`demo_threshold=true` 标记机制，以及「只换预设、不改逻辑」（K10）。
  3. 口径字符串逐字引用 `SCOPE_STATEMENT`；不得出现「准确率 X%」「商用级」「SOTA」「95%」等（禁用词扫描会红）。
  4. 明确五条设计裁定：白名单不含 `state`/`door_state`（Q-03）、`faint` 优先 `pry`（Q-04）、消融口径（Q-06）、丢弃帧仍输出（Q-07）、双 `dwell` 量（Q-10）。
  5. 路径采用 `model/MODEL_CARD.md`（Q-08 裁定），并在文中注明与任务卡 `docs/MODEL_CARD.md` 的差异及理由。
  6. 技术债每条写「影响 / 缓解 / 残留 / 关联需求」，与设计 2.11.1 一致，不把 A 侧约束算作 B 的功劳。
- **验收方式**：
  - `python tests/test_eval.py -v` → `test_banned_words`、`test_model_card_sections` 通过；
  - 人工按 REQ-ACC-008 五要素核对：数据来源与规模 / 判据与阈值 / 指标口径 / 已知局限 / 演示参数声明，缺一即不合格。
- **追溯**：REQ-ACC-008、REQ-CONST-009、REQ-EVAL-005/006、R-01~R-04、R-08、Q-03/Q-04/Q-06/Q-07/Q-08/Q-10、设计 2.11 / 2.9.5
- **预估工作量**：一天

### T-B-030 · 评测测试收口（T9 全量）

- **交付物**：`tests/test_eval.py`（10 用例）
- **依赖前置**：T-B-022、T-B-023、T-B-028、T-B-029
- **实现要点**：
  1. 覆盖：指标手算校验、混淆矩阵标签、四行消融、口径常量、次/天标题、禁用词、`claims.json` 可追溯、标定顺序、消融 delta 一致、`MODEL_CARD` 六节。
  2. 禁用词正则覆盖 `准确率\s*\d+\s*%`、`商用级`、`SOTA`、`state-of-the-art`、`95%`、`99%`、`高精度`；扫描范围 `results/metrics.md`、`model/MODEL_CARD.md`、`results/*.json`。
  3. 断言每个指标数字都能定位到 `source_file` + `source_line`（或 `key_path`），无出处数字数为 0。
  4. 测试自身不得依赖网络/GPU/真实样本（REQ-PERF-004）。
- **验收方式**：
  - `python tests/test_eval.py -v` → **10 条通过**。
- **追溯**：REQ-EVAL-001~012、REQ-CONST-006、设计 2.10.2 T9、2.9.5 三道机制
- **预估工作量**：半天

---

## 8. 阶段 6 · D11–D12 报告、代码解读与冻结

### T-B-031 · `results/EVAL_REPORT.md`

- **交付物**：`results/EVAL_REPORT.md`
- **依赖前置**：T-B-024、T-B-026、T-B-027、T-B-030
- **实现要点**：
  1. 五节齐全：数据集说明（5 段 × 5 类，来源/条件/局限）、指标表（漏报/误报/响应时长）、消融表、失败案例分析（哪些没判对 + 为什么）、技术债清单。
  2. 首段必须有「**守门记录**」：引用 `results/gate_normal_zero_fp.json` 的 `normal_frames` 与 `trapped_true=0`（T-B-024 的机器证据）。
  3. 每个数字可回溯到 `results/` 文件对应行；失败案例必须带 `ts` 与 `reason` 原文。
  4. 技术债逐条对齐 R-01~R-04 / R-08，写清「缓解 / 残留 / 是否已承认」。
  5. 措辞：所有指标标注「在自建场景库（5 段/5 类）上测得」；「次/天」必须同时给 `observed_hours` 并标「仅示意，不可外推」。
- **验收方式**：
  - 人工按任务卡 D11 清单核对 5 节齐全；
  - `grep -c "在自建场景库（5 段/5 类）上测得" results/EVAL_REPORT.md` ≥ 1；
  - `python tests/test_eval.py -v` 的禁用词扫描对 `EVAL_REPORT.md` 亦通过（把该文件纳入扫描范围）。
- **追溯**：REQ-ACC-007、REQ-CONST-006、REQ-EVAL-005/006/012、REQ-ACC-009 素材、任务卡 D11–D12
- **预估工作量**：一天

### T-B-032 · 关键代码片段解读 2 段

- **交付物**：`results/KEY_CODE_WALKTHROUGH.md`
- **依赖前置**：T-B-010、T-B-019、T-B-031
- **实现要点**：
  1. **片段 1**：`StateMachine.step` 的推进链（时序保护 → dwell 累加 → 规则匹配 → `trapped` 判定），原文 ≤30 行 + 逐行注释。
  2. **片段 2**：`ReasonBuilder.build` 的九阶段拼接与白名单校验，原文 ≤30 行。
  3. 每段四段式：**问题 → 思路 → 代码 → 效果**；效果必须引用 `ablation.csv` / `metrics.md` 的具体数字，不得空口说「效果好」。
  4. 代码原文必须与仓库当前代码**逐字一致**（测试用 hash 或片段匹配校验），防止文档与代码漂移。
  5. 补一句演示/生产切换的说明（引用 T-B-019 的结论），这是答辩高频追问点。
- **验收方式**：
  - 人工核对四段式齐全、每段含「输入→判据→输出→为何这样设计」；
  - `python tests/test_engineering_rules.py -v` → `test_walkthrough_snippets_in_sync` 通过（片段在源码中存在）。
- **追溯**：REQ-ACC-009、REQ-CONST-009、任务卡「关键代码片段解读 2 段」、协作总览第 13 节
- **预估工作量**：一天

### T-B-033 · 工程规范静态检查（T10）

- **交付物**：`tests/test_engineering_rules.py`
- **依赖前置**：T-B-021（`model/` 已成型）
- **实现要点**：
  1. AST 解析 `model/*.py` 的 `Import`/`ImportFrom`：无 `vision` / `service` / `dashboard` / `scripts`；依赖方向（`imu_detect` 不导入 `state_machine`/`fuse`；`config` 不导入任何 `model/` 内模块）。
  2. 正则扫 `model/`、`results/`：无盘符 `[A-Za-z]:\\`、无用户目录前缀；文件名匹配 `^[a-z0-9_.]+$`。
  3. `git diff --stat common/schema.py` 输出为空；`tests/test_schema_contract.py` 内容哈希与基线一致（字节级不变）。
  4. 解析 `requirements.lock.txt`：B 三依赖为 `==` 精确版本；无 PyTorch/TensorFlow/PaddlePaddle；`model/` 源码中不出现 `import onnxruntime`（该依赖虽在 lock 中但归属 A）。
  5. `test_no_matplotlib_in_init`：`model/__init__.py` 导入链不含 `matplotlib`（冷启动 ≤3s）。
  6. `test_cross_platform_paths`：源码中无字符串拼接的路径分隔符（`"\\"` / `"/"` 硬编码），路径统一经 `pathlib.Path`；文件读写显式 `encoding="utf-8"`、JSON `ensure_ascii=False`；同一命令在 Windows 与 Linux 下路径输出等价（REQ-QUAL-006）。
- **验收方式**：
  - `python tests/test_engineering_rules.py -v` → **7 条通过**。
- **追溯**：REQ-QUAL-005/006、REQ-DATA-006/007/010、REQ-CONST-001/002/003、REQ-PERF-004、设计 2.1.2 依赖方向与工程规则(7)、2.10.2 T10
- **预估工作量**：半天

### T-B-034 · D12 冻结回归（P2 关闭 + 全量回归）

- **交付物**：`results/FREEZE_CHECKLIST.md`、全量测试绿
- **依赖前置**：T-B-024、T-B-025、T-B-030、T-B-031、T-B-032、T-B-033
- **实现要点**：
  1. 依次执行附录 A 的 15 个测试文件（既有契约基线 1 个 + 新增 14 个：时间语义、配置、信号、状态机、reason、IMU、融合、误报、预设切换、守门、端到端、评测、工程规范、验收），记录通过数；**任何红项禁止冻结**。
  2. 关闭全部 P2 开关后（默认即关闭）端到端 5 段与评测全绿，产物可复现（REQ-OPT-003）。
  3. 一键复现两次：`python model/eval.py --cases all --mock --seed 0` 两次 `metrics` 差异为 0（浮点 `1e-6`）。
  4. 冻结清单：契约文件哈希、阈值表、产物清单、已知局限、责任人与日期；D12 后只允许缺陷修复。
  5. 归档 `docs/spec/tasks.md` 的勾选状态与 `results/FREEZE_CHECKLIST.md`。
- **验收方式**：
  - 15 条命令全部退出码 0（见附录 A 的冻结回归命令清单）；
  - 两次评测 `metrics.csv` 逐格相等（浮点 `1e-6`）；
  - `results/FREEZE_CHECKLIST.md` 无未勾选项。
- **追溯**：REQ-CONST-008、REQ-ACC-010、REQ-ACC-011、REQ-FUNC-054、REQ-EVAL-007、REQ-OPT-003、任务卡 D12 冻结
- **预估工作量**：半天（**卡 D12 死亡线**）

---

## 9. 可选扩展任务（不进主线，不阻塞 D7 / D12）

> 依据 REQ-OPT-003：任一项失败或延期，系统必须整体回退到 MVP，且不改变 L1 契约、不影响 D12 功能冻结。**开关关闭时行为必须与 MVP 完全一致。**

### T-B-OPT-01 · 1D-CNN IMU 对照实验

- **交付物**：`model/imu_cnn.py`（可选，独立环境）、`results/cnn_vs_rule.md`
- **依赖前置**：T-B-014（主线全绿后，**不进入主线依赖链**）
- **实现要点**：
  1. 通过 `ImuDetector` 协议（`score_window(win) -> (estop, vibration, idle)`）替换实现，`RuleBasedImuDetector` 恒为默认值；CLI 开关 `--imu-backend cnn`。
  2. **不引入 DL 框架到主依赖**：`requirements.lock.txt` 不改动；若启用需单独环境并在文档声明。
  3. 必须有独立对比表（规则 vs CNN 的 P/R/F1）；指标无提升则记录「未采用」并**不上线**。
  4. 开关关闭时行为与 MVP 字节级一致（同输入两次 `asdict` 相等）。
- **验收方式**：
  - `python tests/test_imu_detect.py -v` 在 `--imu-backend rule`（默认）下全绿；
  - 开启后输出 `results/cnn_vs_rule.md`，含四行对比数字；无论结果如何都不得改动默认配置。
- **追溯**：REQ-OPT-001、REQ-CONST-001、REQ-OPT-003、REQ-DATA-010、设计 2.12、2.1.3(4) `ImuDetector` 扩展点
- **预估工作量**：一天（有余力才做）

### T-B-OPT-02 · 昇腾一致性比对

- **交付物**：`model/eval.py --compare-runs`、`results/npu_consistency.md`
- **依赖前置**：T-B-021 + A 侧 NPU 输出（外部依赖）
- **实现要点**：
  1. `python model/eval.py --compare-runs a.json b.json`：逐帧比对 `trapped/urgency/event_type` 完全一致、分数误差 ≤ `1e-3`。
  2. B 侧只保证可移植性：纯 numpy、无全局可变状态、无随机性、`round(x,6)` 确定性输出。
  3. **不引入 CANN / ATC 依赖**，不修改 `requirements.lock.txt`；昇腾适配本身只由 A 负责。
  4. 输出差异表（首个不一致帧的 `ts` + 字段 + 两端值）。
- **验收方式**：
  - 对同一段数据在 CPU 与 NPU 上的两份 Decision JSON 执行比对命令 → 退出码 0；
  - 人为注入 2e-3 差异 → 命令退出码 1 并定位到该帧。
- **追溯**：REQ-OPT-002、REQ-OPT-003、设计 2.12
- **预估工作量**：半天（有余力才做）

---

## 10. 依赖关系图

```mermaid
graph TD
    subgraph P0["阶段 0 · D2 前置"]
        T001["T-B-001<br/>t0_ms 三级解析（解 Q-01）"]
        T002["T-B-002<br/>配置单一源 + 双预设"]
        T003["T-B-003<br/>ts 毫秒契约补强"]
        T004["T-B-004<br/>五类假数据生成器"]
    end

    subgraph P1["阶段 1 · D2–D3 状态机跑通"]
        T005["T-B-005<br/>派生信号层"]
        T006["T-B-006<br/>六态状态机"]
        T007["T-B-007<br/>时序保护 + estop 加速"]
        T008["T-B-008<br/>判决树 + confidence + reason"]
        T009["T-B-009<br/>reason 黄金用例"]
        T010["T-B-010<br/>D3 验收闸门 🔴"]
    end

    subgraph P2["阶段 2 · D4 IMU 检测"]
        T011["T-B-011<br/>窗口切分 + 校验 + CLI"]
        T012["T-B-012<br/>estop"]
        T013["T-B-013<br/>vibration + idle"]
        T014["T-B-014<br/>T6 收口 + D4 交付"]
        T015["T-B-015<br/>D4 标定回填"]
    end

    subgraph P3["阶段 3 · D5–D6 融合与误报"]
        T016["T-B-016<br/>毫秒对齐器"]
        T017["T-B-017<br/>融合编排 + 降级钳制"]
        T018["T-B-018<br/>M1–M7 误报抑制"]
        T019["T-B-019<br/>双阈值切换验收"]
        T020["T-B-020<br/>对齐健康度"]
    end

    subgraph P4["阶段 4 · D7 端到端"]
        T021["T-B-021<br/>eval 骨架 + 5 份 JSON"]
        T022["T-B-022<br/>labels + 指标"]
        T023["T-B-023<br/>混淆矩阵 + 口径固化"]
        T024["T-B-024<br/>零误报守门 🔴"]
        T025["T-B-025<br/>T8 端到端确定性"]
    end

    subgraph P5["阶段 5 · D8–D10"]
        T026["T-B-026<br/>阈值标定"]
        T027["T-B-027<br/>四项消融"]
        T028["T-B-028<br/>消融图 + 一致性"]
        T029["T-B-029<br/>MODEL_CARD"]
        T030["T-B-030<br/>T9 测试收口"]
    end

    subgraph P6["阶段 6 · D11–D12"]
        T031["T-B-031<br/>EVAL_REPORT"]
        T032["T-B-032<br/>代码解读 2 段"]
        T033["T-B-033<br/>工程规范 T10"]
        T034["T-B-034<br/>D12 冻结 🔴"]
    end

    subgraph OPT["可选扩展（不进主线）"]
        O01["T-B-OPT-01<br/>1D-CNN 对照"]
        O02["T-B-OPT-02<br/>昇腾一致性"]
    end

    T001 --> T002
    T002 --> T004
    T003 -.独立可并行.-> T002
    T004 --> T005
    T005 --> T006
    T006 --> T007
    T007 --> T008
    T008 --> T009
    T009 --> T010
    T001 --> T011
    T002 --> T011
    T011 --> T012
    T011 --> T013
    T012 --> T014
    T013 --> T014
    T014 --> T015
    T011 --> T016
    T014 --> T016
    T016 --> T017
    T008 --> T017
    T005 --> T017
    T017 --> T018
    T017 --> T019
    T018 --> T019
    T016 --> T020
    T017 --> T020
    T020 --> T021
    T021 --> T022
    T022 --> T023
    T021 --> T024
    T022 --> T024
    T021 --> T025
    T023 --> T025
    T024 --> T026
    T026 --> T027
    T027 --> T028
    T026 --> T029
    T027 --> T029
    T028 --> T029
    T022 --> T030
    T023 --> T030
    T028 --> T030
    T029 --> T030
    T024 --> T031
    T026 --> T031
    T027 --> T031
    T030 --> T031
    T010 --> T032
    T019 --> T032
    T031 --> T032
    T021 --> T033
    T024 --> T034
    T025 --> T034
    T030 --> T034
    T031 --> T034
    T032 --> T034
    T033 --> T034
    T014 -.可选.-> O01
    T021 -.可选.-> O02

    classDef p0 fill:#e8f4ff,stroke:#2563eb
    classDef p1 fill:#eaf7ea,stroke:#16a34a
    classDef p2 fill:#fff7e6,stroke:#d97706
    classDef p3 fill:#f3e8ff,stroke:#7c3aed
    classDef p4 fill:#ffe8e8,stroke:#dc2626
    classDef p5 fill:#e6fffa,stroke:#0d9488
    classDef p6 fill:#f4f4f5,stroke:#52525b
    classDef opt fill:#fafafa,stroke:#9ca3af,stroke-dasharray: 4 3

    class T001,T002,T003,T004 p0
    class T005,T006,T007,T008,T009,T010 p1
    class T011,T012,T013,T014,T015 p2
    class T016,T017,T018,T019,T020 p3
    class T021,T022,T023,T024,T025 p4
    class T026,T027,T028,T029,T030 p5
    class T031,T032,T033,T034 p6
    class O01,O02 opt
```

**主关键路径（唯一串联链）**：

```
T-B-001 → T-B-002 → T-B-004 → T-B-005 → T-B-006 → T-B-007 → T-B-008 → T-B-009 → T-B-010
        → T-B-011 → T-B-016 → T-B-017 → T-B-018 → T-B-020 → T-B-021 → T-B-022 → T-B-024
        → T-B-026 → T-B-027 → T-B-029 → T-B-031 → T-B-034
```

**可并行支线（不改变关键路径长度）**：

| 支线 | 任务 | 可并行窗口 | 说明 |
|---|---|---|---|
| 契约补强 | T-B-003 | D2 全程与 T-B-002 并行 | 不 import `model.*`，随时可跑 |
| 算法子路径 | T-B-012、T-B-013 | D4 内与 T-B-011 完成后并行 | 两个分数互不依赖 |
| 测试子路径 | T-B-014、T-B-015 | D4 末尾串行 | 标定依赖测试全绿 |
| 切换与健康度 | T-B-019、T-B-020 | D6 可与 T-B-018 并行 | 均依赖 T-B-017 |
| 端到端支线 | T-B-023、T-B-025 | 可与 T-B-024 并行 | 守门不依赖图产物 |
| 消融支线 | T-B-028、T-B-030 | D10 与 T-B-029 并行 | 均基于 T-B-027 |
| 文档支线 | T-B-032、T-B-033 | D11–D12 并行 | 互不依赖 |

---

## 11. 关键路径与死亡线对照表

| 死亡线 | 时间 | 必须达成的任务 | 任务链 | 不达成的降级动作（协作总览第 12 节） |
|---|---|---|---|---|
| **D3** | D3 晚 | T-B-010（假数据到 `OCCUPIED` 并 `trapped=True`） | T-B-001 → 002 → 004 → 005 → 006 → 007 → 008 → 009 → **010** | 砍 IMU 通道，只留视觉；`fuse` 走 `imu=[]` 降级路径（T-B-017 已内置） |
| **D7** | D7 晚 | T-B-024（`demo_normal` `trapped=True` 次数 == 0）+ T-B-021（5 份 JSON） | T-B-011 → 016 → 017 → 018 → 020 → 021 → 022 → **024** | 状态机降级为纯规则（本就是 MVP）；A 未交付则 `--mock` 产出 5 份 JSON，D7 指标标注「合成数据」 |
| **D12** | D12 | T-B-034（15 个测试文件全绿 + 两次评测一致 + P2 关闭回归） | T-B-024 → 026 → 027 → 029 → 031 → **034** | 冻结清单如实记录未完成项；PM 侧只做缺陷修复与材料完善（REQ-CONST-008） |

**卡住 D3 的任务（缺一则 D3 红）**：T-B-002、T-B-004、T-B-005、T-B-006、T-B-007、T-B-008、T-B-009、T-B-010。
**卡住 D7 的任务（缺一则 D7 红）**：T-B-011、T-B-016、T-B-017、T-B-018、T-B-021、T-B-022、T-B-024。
**卡住 D12 的任务（缺一则不能冻结）**：T-B-024、T-B-025、T-B-030、T-B-031、T-B-032、T-B-033、T-B-034。

**关键路径上的注意力分配建议**：

| 时段 | 关键路径焦点 | 其他可并行项 |
|---|---|---|
| D2 上午 | T-B-001（Q-01 必须先解） | T-B-003 |
| D2 下午–D2 晚 | T-B-002 | T-B-003 |
| D3 上午 | T-B-004 → T-B-005 | — |
| D3 下午–D3 晚 | T-B-006 → T-B-007 → T-B-008 → T-B-009 → T-B-010 | — |
| D4 | T-B-011 → T-B-014 → T-B-015 | T-B-012、T-B-013 并行 |
| D5 | T-B-016 → T-B-017 | — |
| D6 | T-B-018 → T-B-020 | T-B-019 |
| D7 | T-B-021 → T-B-022 → **T-B-024** | T-B-023、T-B-025 |
| D8–D9 | T-B-026 → T-B-027 | T-B-028 |
| D10 | T-B-029 → T-B-030 | — |
| D11 | T-B-031 | T-B-033 |
| D12 | T-B-032 → **T-B-034** | — |

---

## 12. 外部依赖清单（A / C 侧需提供什么、何时前到位）

| 编号 | 提供方 | 需要提供的内容 | 最晚时间 | 阻塞任务 | B 侧降级实现（已内置于任务） |
|---|---|---|---|---|---|
| **A-DEP-1** | A | `<case>_imu.meta.json` sidecar，字段 `{"start_ts_ms": <13 位 int>}`，与 `common/demo_data/<case>_imu.npy` 同目录同 basename | **D2 上午**（Q-01 截止） | T-B-001（唯一外部依赖项） | **CLI `--start-ts-ms` + 配置默认 `imu_epoch_base_ms=1763300000000` 两级可用**；sidecar 分支以 fixture 自测，A 交付后只改读取路径、签名不变 → **D2 不阻塞** |
| A-DEP-2 | A | 5 段 `<case>_imu.npy`（`(N,200,3) float32`、20Hz、归一化 `[-1,1]`） | D4 上午 | T-B-014 | 用 T-B-004 合成 npy（600 步）并标注 `source=mock` |
| A-DEP-3 | A | 5 段 `VisionOut` JSONL（字段严格六字段、`ts` 13 位毫秒、25fps） | **D7 上午**（催办项） | T-B-021 | `--mock` 走 T-B-004 合成序列；D7 指标必须标注「合成数据」 |
| A-DEP-4 | A | `data/DATA_DICT.md` 中声明 `fall_prob` 是否已内含「髋部高度」几何条件（Q-05） | D4 | T-B-029（MODEL_CARD 局限声明） | B 只做 3s 持续性，髋高在 `MODEL_CARD`「已知局限」如实声明，不算 B 的功劳 |
| C-DEP-1 | C | 看板/接口样例（`Decision` 九字段能否被消费、30s 去重口径） | D3 | 无（不阻塞 B 实现） | B 只保证 `Decision` 可直接作为 `/edge/report` 请求体（`asdict` 无信封），信封由 C 加 |
| C-DEP-2 | C | `scripts/play_case.py` 回放器（与 B 的 5 份 JSON 对齐） | D7 | 无 | T-B-025 的端到端测试不依赖 C 的回放器，用本地 `json.load` 验证 |
| C-DEP-3 | C | RDS / Redis 双模式就绪（不影响 B） | D8–D10 | 无 | B 不持有任何数据库，无降级需求 |
| — | 队长/A | Q-03 / Q-04 / Q-06 / Q-07 / Q-08 / Q-10 的最终确认（影响文档口径，不影响代码走向） | D3 / D5 / D8 / D3 / D11 / D5 | T-B-029、T-B-031 | 本任务书已按设计的临时裁定执行，确认后仅更新 `MODEL_CARD` 与 `EVAL_REPORT` 措辞 |

> **唯一可能影响 D2 的外部依赖是 A-DEP-1（sidecar）**。T-B-001 已把它设计为「外部依赖 + 降级实现」：sidecar 缺失时自动落到 CLI 或配置默认并 WARN，D2 的关键路径（T-B-002 → T-B-004 → T-B-010）不依赖 sidecar 存在。

---

## 附录 A · 冻结回归命令清单（T-B-034 用）

```bash
python tests/test_schema_contract.py -v          # 既有 11 项（不得改动）
python tests/test_time_semantics.py -v           # T-B-003
python tests/test_config.py -v                   # T-B-002
python tests/test_signals.py -v                  # T-B-005
python tests/test_state_machine.py -v            # T-B-006 / T-B-007
python tests/test_reason.py -v                   # T-B-009
python tests/test_imu_detect.py -v               # T-B-014
python tests/test_fuse.py -v                     # T-B-016 / T-B-017 / T-B-020
python tests/test_false_alarm.py -v              # T-B-018
python tests/test_preset_switch.py -v            # T-B-019
python tests/test_no_false_alarm_gate.py -v      # T-B-024（阻断式）
python tests/test_end_to_end.py -v               # T-B-025
python tests/test_eval.py -v                     # T-B-030
python tests/test_engineering_rules.py -v        # T-B-033
python tests/test_acceptance.py -v               # T-B-010（REQ-ACC-002/003）
```

同时执行两条产物命令并比较两次结果：

```bash
python model/eval.py --cases all --mock --seed 0 --out results/
python model/eval.py --cases all --mock --seed 0 --out results/_rerun/
diff results/metrics.csv results/_rerun/metrics.csv   # 期望无差异（浮点 1e-6 内）
```

## 附录 B · 需求覆盖自检表

| 需求组 | 覆盖任务 | 覆盖说明 |
|---|---|---|
| REQ-FUNC-001~008（IMU 检测） | T-B-001、T-B-011~T-B-015 | 窗口切分、三分数、校验、`ts` 生成、CLI |
| REQ-FUNC-009~024（状态机） | T-B-005~T-B-007、T-B-010 | 六态、转移表、dwell 双量、时序保护 |
| REQ-FUNC-025~031（融合） | T-B-016、T-B-017、T-B-020 | 对齐、逐帧输出、降级、空输入 |
| REQ-FUNC-032~038（分级） | T-B-008、T-B-009 | 判决树、confidence、location |
| REQ-FUNC-039~043（降级鲁棒） | T-B-017、T-B-025 | `imu_unavailable`、封顶、契约不破坏 |
| REQ-FUNC-044~050（误报抑制） | T-B-018、T-B-019、T-B-024、T-B-026 | M1–M7 + 零误报守门 + 标定顺序 |
| REQ-FUNC-051~054（端到端） | T-B-021、T-B-025、T-B-034 | 5 份 JSON、五类覆盖、一键复现 |
| REQ-EXPL-001~007（可解释性） | T-B-008、T-B-009 | reason 九阶段、黄金用例、白名单 |
| REQ-DATA-001~011（数据接口） | T-B-003、T-B-021、T-B-033 | 毫秒语义、落盘、JSON 合法、工程规范 |
| REQ-EVAL-001~012（评测消融） | T-B-021~T-B-023、T-B-027、T-B-028、T-B-030 | 指标、混淆矩阵、四行消融、口径 |
| REQ-CFG-001~005（配置） | T-B-002、T-B-019 | 单一源、双预设、CLI、校验、留痕 |
| REQ-CONST-001~010（约束） | T-B-015、T-B-026、T-B-029、T-B-033、T-B-034 | 技术栈、契约锁死、目录边界、标定优先级、冻结 |
| REQ-QUAL-001~006（质量属性） | T-B-002、T-B-005、T-B-021、T-B-033 | 确定性、非法输入不崩溃、结构化日志、可测试性、模块边界、跨平台 |
| REQ-PERF-001~003（性能） | T-B-021（`--timing`）、T-B-020、T-B-034 | 单窗 P95、批处理总耗时、RSS 峰值；实测数值 D7–D10 补录 |
| `REQ-ACC-001`、`REQ-ACC-004`、`REQ-ACC-006`、`REQ-ACC-011` | T-B-021、T-B-025、T-B-008、T-B-009、T-B-031、T-B-034 | 文档基线、端到端 5→5、理由可读、可选隔离 |
| REQ-ACC-002/003/005/007/008/009/010 | T-B-010、T-B-014、T-B-024、T-B-029、T-B-031、T-B-032、T-B-034 | 逐条验收锚点 |
| REQ-OPT-001~003（可选） | T-B-OPT-01/02 | 仅作可选扩展，关闭时不阻塞主线 |

> 未在本表覆盖的实现项：`REQ-FUNC-040`（视频规格防护）归 A；`REQ-DATA-011` 的 HTTP 信封由 C 添加；`REQ-PERF-004`（离线可运行）由 T-B-033 的依赖与静态检查保证。`REQ-PERF-001~003` 的实测数据在 T-B-020（对齐耗时）、T-B-021（`--timing`：单窗 P95 / 批处理总耗时 / RSS 峰值）与 T-B-034（复现）中留痕，具体数值待 D7–D10 补录。

---

## 附录 C · 设计章节 → 任务兜底映射

> 与附录 B 互补：附录 B 回答"每条需求由哪个任务兜住"，本表回答"每个设计小节由哪个任务落地"，用于 D1 评审与 D12 冻结时双向核对。标注"全局"者为架构/说明性章节，不单独派任务。

| 设计小节 | 覆盖任务 | 说明 |
|---|---|---|
| 2.1 / 2.1.1 实现模型与上下文视图 | 全局（T-B-002 起） | 模块边界与依赖方向的全景说明 |
| 2.1.2 模块架构与依赖方向 | T-B-033 | import 图静态检查 |
| 2.1.3(1) 状态机数据模型与转移 | T-B-006、T-B-007 | 六态、转移表、时序保护 |
| 2.1.3(2) 毫秒时间基准 | T-B-001、T-B-003、T-B-007 | `ts` 解析、量级断言、`dwell` 双量 |
| 2.1.3(3) 融合驱动数据流时序 | T-B-016、T-B-017 | 对齐与逐帧驱动 |
| 2.1.3(4) 扩展点设计 | T-B-OPT-01、T-B-OPT-02 | 可选扩展入口 |
| 2.2.1 接口总体设计 | T-B-033 | 接口签名与依赖一致性 |
| 2.2.2 B-1/B-4 IMU 接口与 CLI | T-B-011、T-B-012、T-B-013 | 检测入口与命令行 |
| 2.2.2 B-2 `fuse` | T-B-017 | 融合编排 |
| 2.2.2 B-3 `step` | T-B-006 | 单帧调试入口 |
| 2.2.2 B-5 `eval` CLI | T-B-021 | 批处理、`--timing`、告警要素打印 |
| 2.2.2 B-6 配置构造 | T-B-002 | `build_runtime_config` / `validate_config` |
| 2.2.2 B-7 reason 渲染 | T-B-008、T-B-009 | `ReasonBuilder` 与黄金用例 |
| 2.2.2 B-8 假数据生成 | T-B-004 | 五类场景生成器 |
| 2.2.3 接口与契约一致性自检 | T-B-003、T-B-033 | 契约测试与静态检查 |
| 2.3.1 数据模型设计目标 | T-B-002、T-B-006 | 不可变配置、实例化状态载体 |
| 2.3.2 模型实现 | T-B-005、T-B-006、T-B-008 | 信号证据、上下文、判决结构 |
| 2.3.3 时间模型与数值确定性 | T-B-001、T-B-003、T-B-007 | 毫秒整数、`round(·,6)` |
| 2.4.1 IMU 层不做困人判定的前提 | T-B-011 | 职责隔离 |
| 2.4.2 窗口切分 | T-B-011 | 200 步、`ts` 生成 |
| 2.4.3 `estop` | T-B-012 | 变化率 + 峰值 + sigmoid |
| 2.4.4 `vibration` | T-B-013 | 2–8 Hz 能量占比 |
| 2.4.5 `idle` | T-B-013 | 方差反向映射 |
| 2.4.6 三分数与窗口聚合边界 | T-B-011、T-B-014 | 边界语义与测试收口 |
| 2.5.1 逐帧驱动流程 | T-B-017 | 总编排 |
| 2.5.2 毫秒最近邻对齐 | T-B-016 | `Aligner` |
| 2.5.3 关键点降级路径 | T-B-017、T-B-018 | 降级钳制与抑制 |
| 2.5.4 判决树 | T-B-008、T-B-009 | 五类推导与合法配对 |
| 2.5.5 `location` 与 `people_count` | T-B-005、T-B-008、T-B-021 | 封顶、展示、打印 |
| 2.5.6 `confidence` 口径 | T-B-008 | 归一化聚合 |
| 2.6.1 生成器目标与硬约束 | T-B-008 | 非空、只列触发项 |
| 2.6.2 标记型条目格式 | T-B-008、T-B-009 | `key=true` 写法 |
| 2.6.3 拼接顺序 | T-B-008 | 固定 pipeline |
| 2.6.4 三条完整示例 | T-B-009 | 逐条字符串相等断言 |
| 2.6.5 生成器机器校验 | T-B-009、T-B-033 | 白名单与正则校验 |
| 2.7.1 三层不可变 dataclass | T-B-002 | 配置载体 |
| 2.7.2 生产/演示双默认 | T-B-002、T-B-019 | 双预设与切换验收 |
| 2.7.3 CLI 覆盖 | T-B-002 | 命令行覆盖优先级 |
| 2.7.4 参数合法性校验 | T-B-002 | 非法配置拒绝启动 |
| 2.7.5 配置留痕 | T-B-002、T-B-021 | 配置快照与日志首行 |
| 2.8 误报抑制落点映射 | T-B-018 | M1–M7 注释反查 |
| 2.9.1 eval 输入与输出 | T-B-021、T-B-022 | 骨架与指标 |
| 2.9.2 `labels.json` 结构 | T-B-022 | 段级/帧级真值 |
| 2.9.3 指标定义与单位换算 | T-B-022、T-B-023 | 指标与混淆矩阵 |
| 2.9.4 四项消融实现 | T-B-027、T-B-028 | 开关注入与一致性 |
| 2.9.5 措辞约束固化 | T-B-023、T-B-031 | 禁用词与口径声明 |
| 2.9.6 `results/` 产物清单 | T-B-021、T-B-031 | 产物落盘 |
| 2.10.1 测试分层与文件布局 | T-B-033、T-B-034 | 静态检查与回归清单 |
| 2.10.2 T1–T10 用例设计 | T-B-003（T1）、T-B-002（T2）、T-B-005（T3）、T-B-006/007（T4）、T-B-009（T5）、T-B-014（T6）、T-B-016/017/020（T7）、T-B-025（T8）、T-B-030（T9）、T-B-033（T10） | 逐层落为测试文件 |
| 2.10.3 D2–D3 验收测试 | T-B-010 | 假数据到 `OCCUPIED` |
| 2.10.4 测试与需求覆盖校验 | T-B-034 | 冻结期逐条核对 |
| 2.11 风险与技术债 | T-B-020、T-B-029 | 对齐健康度、MODEL_CARD 局限 |
| 2.12 可选扩展点 | T-B-OPT-01、T-B-OPT-02 | P2 不阻塞主线 |
| 2.13 B 侧需求追溯矩阵 | 全局（D1 评审） | 矩阵本身即核对工具 |
| 2.14 需求侧开放问题 | T-B-001（Q-01）、T-B-015（Q-09） | 阻塞项解耦与标定回填 |
| 2.15 设计→实现→验收节奏映射 | 第 11 节关键路径与死亡线对照表 | 阶段对齐 |

> 说明：`2.13`–`2.15` 为评审与节奏类小节，按"全局"处理，不单独派任务；其余小节均有至少一个主线任务兜住。

---

**文档状态**：本文件为 B 侧**任务规划**，不含任何实现代码；`model/` 目录与 `results/` 目录在任务执行阶段才会创建。

---

## 附录 D · A/B/C 联调任务（交叉引用）

> 本附录只做指针式引用，**不定义**任务内容、不修改 T-B-001~T-B-034 任何条目。
> 联调任务的完整描述（边界、产出物、依赖、阻塞关系、风险）见 `docs/spec/integration.md` 第 5 章；
> 对应的需求条目见同文件第 3 章（`REQ-INT-001`~`REQ-INT-024`），差异清单见第 2 章（`INT-DIFF-01`~`INT-DIFF-11`），
> 验收命令见第 4 章（CMD-01~CMD-13）。

| 联调任务 | 任务主题 | `integration.md` 章节 | 关联差异 | 关联需求 |
|---|---|---|---|---|
| T-INT-001 | 三侧一次性合流并回归 | 5（任务表）、5.1（关键路径） | INT-DIFF-01 | REQ-INT-001~004 |
| T-INT-002 | 冲突消解与冻结产物保护 | 5、2.3（可维护性红线） | INT-DIFF-01 | REQ-INT-003、REQ-INT-013 |
| T-INT-003 | 真实视觉序列入口 | 5、3.2 | INT-DIFF-02、INT-DIFF-08 | REQ-INT-005、REQ-INT-008 |
| T-INT-004 | 视觉输入契约校验 | 5、3.2 | INT-DIFF-08 | REQ-INT-006 |
| T-INT-005 | 真实 IMU 张量消费验证 | 5、3.2 | INT-DIFF-03 | REQ-INT-007 |
| T-INT-006 | 侧车契约对齐（命名 + 起点字段） | 5、3.3、2.2 | INT-DIFF-03、INT-DIFF-04 | REQ-INT-009、REQ-INT-010 |
| T-INT-007 | 时基失配的可观测告警 | 5、3.3 | INT-DIFF-04 | REQ-INT-011 |
| T-INT-008 | 五类场景真实联跑（演示预设） | 5、3.4、4.2 | INT-DIFF-06 | REQ-INT-012~014 |
| T-INT-009 | 判决直通服务端与去重验证 | 5、3.5 | INT-DIFF-05 | REQ-INT-015、REQ-INT-016 |
| T-INT-010 | 看板与统计口径联调 | 5、3.5 | INT-DIFF-05 | REQ-INT-017、REQ-INT-018 |
| T-INT-011 | 演示降级路径双向验证 | 5、3.6、4.1 | INT-DIFF-07 | REQ-INT-019~021 |
| T-INT-012 | 联调验收与结论签署 | 5、4.1、4.3 | INT-DIFF-01~INT-DIFF-10 | REQ-INT-022~024 |

> 与附录 B / 附录 C 的关系：附录 B（需求→任务）与附录 C（设计→任务）覆盖的是 `REQ-XXX-NNN` 与设计章节；
> 本附录覆盖的是**跨侧联调**这一维度，两者互补，不重叠，不替代。

### 首轮执行状态（2026-11-20）

| 任务 | 状态 | 实测落点 |
|---|---|---|
| T-INT-001 | 已完成（两次 merge commit，`CMD-01` 返回 0） | 三侧同树；168 项全绿；`common/demo_data/` 非空；未 push 远端 |
| T-INT-003 | 已完成 | `model/eval.py --real`，产物 `results_integration/` |
| T-INT-004 | 已完成 | `load_vision_sequence` 逐帧六字段校验（缺失字段名入错误信息） |
| T-INT-005 | 已完成 | 5 段各 5 条 `IMUEvent`，`window_sec=10.0` |
| T-INT-006 | 已完成（B 侧兼容） | `model/config.py` 兼容 A 的 `_imu_meta.json` 与场景元数据 |
| T-INT-008 | 已完成（5/5 达标） | normal/estop/trapped/pry/faint 全部判对（见 `supplement_ac.md` 7.2） |
| T-INT-009/010/011 | 已完成（进程内直通 11/11） | `scripts/passthrough_test.py`；真实端口受本机沙箱 socketpair 限制，需换环境复验 |
| T-INT-012 | 已签署 | 结论：链路打通 + 五类 5/5；真实端口启动待环境复验 |

> **补充指针**：A 侧五类可达性与 C 侧 3.9 直通的补充需求与任务，见 `docs/spec/supplement_ac.md`（`REQ-SUP-001~020`、`T-AC-001~015`）。本附录既有 `T-B-*`、`T-INT-*` 条目不作任何修改。

> **前端补充指针**：看板前端优化需求与任务见 `docs/spec/frontend.md`（`REQ-UI-001~031`、`T-UI-001~009`）；本附录既有 `T-B-*`、`T-INT-*`、`T-AC-*` 条目不作任何修改。

> **现场画面任务指针**：摄像头视图需求与任务见 `docs/spec/camera.md`（`REQ-CAM-001~024`）与 `docs/spec/camera_tasks.md`（`T-CAM-001~008`、`CMD-CAM-01~26`）；本附录既有 `T-B-*`、`T-INT-*`、`T-AC-*`、`T-UI-*` 条目不作任何修改。

> **前端上传页任务指针（2026-12-04 增量）**：上传视频视图的需求与验收见 `docs/spec/frontend.md` 第 9 章（`REQ-UI-032~056`、`CMD-UI-20~29`、`AMEND-FUI-01~04`），可执行任务见本文件 **附录 E**（`T-UI-010~016`）。本章为纯追加，`T-B-*`、`T-INT-*`、`T-AC-*`、`T-UI-001~009`、`T-CAM-*`、`T-UP-*` 条目一条不改、编号不复用。

---

## 附录 E · 前端上传页任务（T-UI-010~016，增量）｜2026-12-04

> **上游依据**：`docs/spec/frontend.md` **第 9 章**（权威）：9.2 信息架构与状态机、9.3 表单字段、9.4 进度规格、9.5 十九条错误码映射、9.6 联动/清单/删除、9.7 `REQ-UI-032~056`、9.8 `T-UI-010~016`、9.9 `CMD-UI-20~29`。
> **契约依据**：`docs/spec/upload_video.md` 3.1（`@dataclass(frozen=True)` 字段契约）、4.2.1~4.2.5（请求/响应/清单/删除/画面源）、4.3（**19** 类错误码）、4.4（降级矩阵）。
> **本附录不含任何实现代码**；所有任务在编码阶段才落笔。
> **编号规则**：任务 `T-UI-010~016`（续 `T-UI-001~009`，不复用）；任务内子项 `T-UI-01X-Sn`（仅文档内引用，不占编号段）；`- [ ]` 为原子勾选项，**层级最多两级**（任务 → 子项）。
> **既有条目零改动声明**：本附录**不改动、不重排**第 0~12 章与附录 A~D 的任何一行；§0.1「目录边界不含 `dashboard/`」仍完整适用于 `T-B-*`，本附录是经 `frontend.md` §9 授权、与 B 侧并列的前端增量，不构成对 §0.1 的修改。

### E.1 边界、复用与冲突说明

| 既有资产 | 关系 | 判定与复用方式 |
|---|---|---|
| `service/main.py:310-354` 的 4 条上传路由 | **只消费，不实现** | `POST /api/v1/upload/video`、`GET .../tasks/{task_id}`、`GET .../items`、`DELETE .../items/{upload_id}` 已就绪；本组任务**不新增、不改写**任何 `/api/*` |
| `T-UP-001~008`（后端上传） | **前置依赖（已完成）** | 前端只按 4.2 字段契约取值；后端若后续改字段，由 `T-UP-009 --strict` 先红，前端不背锅 |
| `T-UP-009` 的 `ERROR_CODES`（19 条） | **复用口径** | 前端 `UP_ERR` 常量必须与 4.3 表**逐条等集**，不新增、不改名 |
| `T-CAM-005`（前端画面面板） | **复用，不重建** | 复用 `#camVideo`、`#camBadge`、`.cam-wm`、`camSources`、`camSwitch()`、`camFillSelect()`；**禁止新增第二个 `<video>`**（既有断言「画面 `<video>` 恰 1 个」） |
| `T-CAM-005` 对 `scripts/check_frontend.py` 的两常量改动 | **同体例续用** | 本组沿用「只放宽常量 + 追加断言、既有断言一条不删」的做法，**不新建第二套前端闸门脚本** |
| `T-B-033` / `check_frontend.py --strict` | **同一回归闸门** | 实测基线 **29/29**（非文档所写 25：camera 期已加 4 条对比度断言）；本组收口要求 ≥31/31 |
| `REQ-UI-001~031`（既有 31 条） | **必须继续满足** | 上传页打开/关闭不得破坏首屏五项、三重编码、2 s 轮询、断连兜底、二次确认 |
| `T-UI-001~009`（看板优化） | **已完成基线** | 只在其产物上追加，不改其验收结论 |
| `docs/spec/upload_video_tasks.md:22`「看板零改动」 | **已被上位文档覆盖** | 该行是 `T-UP-*` 立项时的边界；2026-12-04 的 `frontend.md` §9 把 `REQ-UP-026`（P2）提升为必须，**以第 9 章为准**，不回改 `upload_video_tasks.md`（见 E.14-②） |

**本章新增硬约束（逐条写入验收）**：单文件 `dashboard/index.html`、零构建、无外部 CDN；不新增 Python 依赖；不改既有接口路径/字段；不占用 `/api/*` 静态资源；`/docs` 保持可用；`grep -c "FormData"` 恒为 0；raw body + `video/mp4` + `X-Upload-*` 头；上传轮询与看板 2 s 轮询**不共享任何调度变量**。

### E.2 任务总览表

> 「阻断主路径」= 该项未完成则「上传视频主流程不可演示」。

| 编号 | 标题 | 优先级 | 依赖前置 | 交付物（可验收） | 验收命令（主） | 工作量 | 阻断主路径 |
|---|---|---|---|---|---|---|---|
| **T-UI-010** | 上传视图骨架与入口（顶栏按钮、四区容器、状态机容器、与 2 s 轮询隔离） | **P0** | 无（本组第一个开工） | `dashboard/index.html`（内联 CSS/DOM/JS 段）、`scripts/check_frontend.py`（追加 1~2 断言） | `python scripts/check_frontend.py --strict` + `grep -c 'id="uploadPanel"' dashboard/index.html` | 半天 | 🔴 阻断 |
| **T-UI-011** | 表单与预校验（文件/设备号/录制时间/楼层/门区 + 中文提示 + 表单锁定） | **P0** | T-UI-010 | 表单区 DOM + `upValidate()`/`upFileMeta()`/`upStartMs` | `python scripts/check_frontend.py --strict` + `python -m unittest tests.test_upload_accept -v` | 一天 | 🔴 阻断 |
| **T-UI-012** | 传输层（raw body、自定义头、传输进度、取消、错误本地化） | **P0** | T-UI-011 | 发送段 `upSend()` + `#upTrans*` 进度 | `grep -c "X-Upload-Device-Id\|X-Upload-Start-Ts-Ms" dashboard/index.html` + `grep -c "FormData" dashboard/index.html` | 半天 | 🔴 阻断 |
| **T-UI-013** | 任务进度与错误映射（≥1 s 轮询、done/failed 收敛、19 码文案表） | **P0** | T-UI-012 | `upPoll()` + `UP_ERR` 常量 + `#upProc*` 进度 | `grep -c "upload/tasks/" dashboard/index.html` + `python -m unittest tests.test_upload_task -v` | 一天 | 🔴 阻断 |
| **T-UI-014** | 上传清单与删除（配额、逐项字段、空态、二次确认、结果分型） | **P1**（承载 P0 需求，见 E.14-③） | T-UI-010（**可与 011~013 并行**） | `#upList` 清单区 + `loadUploadItems()` + 删除交互 | `grep -c "upload/items" dashboard/index.html` + `python -m unittest tests.test_upload_record -v` | 一天 | 否（并行支线） |
| **T-UI-015** | 联动与隐私（告警刷新、画面源刷新、水印切换、姿态档位、历史时间、断连） | **P0** | T-UI-013 | 结果区 + `upRefreshSources()` + `#camWm` 角标来源 | `grep -c "用户上传 · 非取证" dashboard/index.html` + `grep -c "/api/v1/camera/sources" dashboard/index.html`（≥2） | 半天 | 🔴 阻断 |
| **T-UI-016** | 可访问性与验收收口（`progressbar`/`aria-live`/44 px/窄屏 + 闸门增量断言） | **P1** | T-UI-013、T-UI-014、T-UI-015 | `check_frontend.py` 增量断言（≥31 条）+ 截图 | `python scripts/check_frontend.py --strict` + `python -m unittest discover -s tests -t . -p "test_*.py"` | 一天 | 否（收口） |

> 统计：**7** 个任务（P0 5 / P1 2），合计约 **5 人日**；不新增任何 Python 运行时依赖、不新增文件到 `dashboard/`。

### E.3 T-UI-010 · 上传视图骨架与入口（P0 · 阻断）

- **目标**：在看板内提供唯一入口与四区容器，使上传页「可打开、可关闭、不重载、不干扰 2 s 轮询」；本任务**只做骨架**，不含任何上传请求。
- **交付物**：`dashboard/index.html`（既有 `<style>` 内追加 `.upload-*` 样式；既有 `<script>` 内追加 `// === UP-BEGIN/END ===` 段）；`scripts/check_frontend.py` 追加 2 条断言。
- **依赖前置**：无（**本组第一个开工任务**；开工前 `python scripts/check_frontend.py --strict` 必须是 29/29 绿）。
- **实现要点**：
  - [ ] **T-UI-010-S1｜入口按钮**：在 `#fsBtn` 之后插入 `<button id="uploadBtn" type="button" class="link-btn" aria-label="打开上传视频视图">上传视频</button>`；`min-height:44px`；Tab 可达、Enter/Space 激活。
  - [ ] **T-UI-010-S2｜视图容器**：`<section id="uploadPanel" class="panel upload-panel" aria-label="上传视频" hidden>`，内含四个固定 id 占位：`#upForm`、`#upProgress`、`#upResult`、`#upList`；不得新增第二个 `<video>`/`<canvas>`。
  - [ ] **T-UI-010-S3｜开合逻辑**：`openUpload()` 置 `hidden=false` 并聚焦首个输入；`closeUpload()` 置 `hidden=true` 后调 `refreshNow()` 一次，保证关闭后 ≤1 个轮询周期（2.5 s）看到最新数据；**不得 `location.reload()`**。
  - [ ] **T-UI-010-S4｜状态机容器**：`const UP_STATE = {IDLE, VALIDATING, INVALID, UPLOADING, PROCESSING, SUCCESS, FAILED, CANCELLED}` + `let upState = "IDLE"`；`setUpState(next)` 只负责状态写读与文案，不承载请求。
  - [ ] **T-UI-010-S5｜调度隔离**：上传侧计时器独立命名 `upPollTimer`/`upTimer`，**禁止**读写 `currentInterval`/`nextPollAt`/`failCount`；`refresh()`、`tick()`、`tick` 内 `setTimeout(tick, 1000)` **一行不改**。
  - [ ] **T-UI-010-S6｜零副作用打开**：视图未打开且 `upState==="IDLE"` 时，页面不得因本任务引入任何网络请求（Network 面板打开前后请求集合不变）。
  - [ ] **T-UI-010-S7｜单文件零外链**：结构/样式/脚本全部内联；不新增 `<script src>`、`<link>`、CDN、字体、图标文件。
- **验收标准**：
  - 机器：`CMD-UI-20`（`ls dashboard` 仅 `index.html`）、`CMD-UI-22`（无外链）通过。
  - 机器：`grep -c 'id="uploadPanel"' dashboard/index.html` == 1；`grep -c 'id="uploadBtn"' dashboard/index.html` == 1；`grep -c '<video' dashboard/index.html` == 1。
  - 机器：`python scripts/check_frontend.py --strict` 退出码 0，条数 = 29 + 本任务新增（≥30），**既有 29 条全绿**。
  - 机器：`python -m py_compile service/main.py scripts/check_frontend.py` 退出码 0（证明后端与脚本零语法改动）。
  - 人工（登记至 `MAN-FUI-04`）：视图开合时 Network 无整页文档请求；看板仍 3 请求 / 2 s。
- **追溯**：`REQ-UI-032`（单文件零外链，P0）、`REQ-UI-033`（入口与视图隔离，P0）、9.2.1、`AMEND-FUI-01/02`、`C-FUI-01/03`、`C-01/C-02/C-03`、G-FUI-02/G-FUI-04。
- **预估工作量**：半天

### E.4 T-UI-011 · 表单与预校验（P0 · 阻断）

- **目标**：把 9.3 六字段落为可填、可校验、可锁定、可回填的表单，并在发送前拦截四类非法文件，做到「0 请求即拦住、拦住后可修正」。
- **交付物**：`#upForm` 内 6 个控件 + `<label for>`；`upValidate()`、`upFileMeta()`、`upFmtBytes()`、`upParseStartMs()`、`upRoiOk()`；`upInvalid` 错误汇总区。
- **依赖前置**：T-UI-010（容器与 `setUpState()` 必须已存在）。
- **实现要点**：
  - [ ] **T-UI-011-S1｜控件与标签**：`<input type="file" id="upFile" accept="video/mp4,.mp4">`、`#upDevice`、`#upStart`（`type="datetime-local"`）、`#upStartMs`（只读回显）、`#upFloor`、`<details id="upAdv">` 内 `#upRoi`；每个控件必须有 `<label for>`；`#upSubmit`/`#upCancel`。
  - [ ] **T-UI-011-S2｜设备号规范化**：仅在 `blur`/提交时 `value.trim().toUpperCase()`，不在输入过程中实时报错；正则常量 `UP_DEV_RE = /^[A-Z0-9][A-Z0-9-]{2,23}$/`；`ELEV-DEMO-001` 显式拒绝；文案「设备编号格式不对（例：ELEV-3F-001）」。
  - [ ] **T-UI-011-S3｜录制时间语义**：标签文案「录制时间（不是现在）」；`datetime-local` → 本机时区 → **13 位毫秒**写 `upStartMs` 并回显；为空禁止提交；默认值**只允许**取 `file.lastModified` 且旁注「默认取自文件修改时间，可修改」；**禁止** `Date.now()` 静默填充（`REQ-UI-037`）。
  - [ ] **T-UI-011-S4｜文件预校验**：类型（`file.type==="video/mp4"` 或 `.mp4` 后缀）、`size ≤ 209715200`、时长 `4~600 s`；本地时长用 `URL.createObjectURL(file)` + `loadedmetadata` 读取，读完立即 `revokeObjectURL`；**禁止** `FileReader.readAsArrayBuffer`/`readAsDataURL`（`C-FUI-06`）。
  - [ ] **T-UI-011-S5｜元数据回显**：选择文件后回显「文件名 + 大小（`upFmtBytes`）+ 时长 + 分辨率」；读取失败显示「文件信息待服务端确认」且**不阻断**提交（后由服务端 422 兜底）。
  - [ ] **T-UI-011-S6｜门区**：`#upRoi` 只接受 `x1,y1,x2,y2` 四非负整数且 `x2>x1`、`y2>y1`；非法即时标记 + 提交拦截「门区坐标不合法」；留空时在字段下方常驻「未填门区时按画面下部 1/3 推断」，且该提示在结果区保留（`REQ-UI-038`）。
  - [ ] **T-UI-011-S7｜楼层**：≤8 字符；空值展示为「未知楼层」，**不得渲染裸 `?`**；提交时若为空则不发送 `X-Upload-Location`（由服务端记 `?`）。
  - [ ] **T-UI-011-S8｜表单锁定**：`UPLOADING`/`PROCESSING` 期间 `#upFile/#upDevice/#upStart/#upFloor/#upRoi` 全部 `disabled`；`SUCCESS` 清空并回填上次设备号/楼层；`FAILED`/`CANCELLED` 解锁但**保留已填值**（`REQ-UI-034`）。
  - [ ] **T-UI-011-S9｜偏好回填（持久化边界）**：`localStorage` 仅写 `up.pref.device`/`up.pref.floor`/`up.pref.view` 三个短字符串；**禁止**写文件对象、视频字节、帧、告警正文（`AMEND-FUI-04`/`C-FUI-07`）。
  - [ ] **T-UI-011-S10｜提交闸门**：任一必填缺失或 `upInvalid` 非空 → `#upSubmit.disabled = true`，并在 `aria-live` 区给出对应中文提示；未选文件提示「请选择 MP4 视频」。
- **验收标准**：
  - 机器：`grep -n "A-Z0-9-" dashboard/index.html` 命中正则常量；`grep -c "ELEV-DEMO-001" dashboard/index.html` ≥1；`grep -c "录制时间" dashboard/index.html` ≥2。
  - 机器：`grep -n "Date.now()" dashboard/index.html` 结果中**不得**出现在 `upStart` 默认值赋值行（人工比对 3 行上下文）。
  - 机器：`python scripts/check_frontend.py --strict` 全绿（29 + 新增）。
  - 机器：`python -m unittest tests.test_upload_accept -v` 全绿（证明前端未改后端契约）。
  - 人工（`MAN-FUI-02` 前半）：`.mov`、`>200 MB`、`<4 s`、`>600 s` 四类样本均 **0 请求**且文案正确；换合法文件后可继续（`REQ-UI-036`）。
- **追溯**：`REQ-UI-034`（P1）、`REQ-UI-035/036/037`（P0）、`REQ-UI-038/039`（P1）、9.3 字段表与联动规则 1~5、`service/upload.py:73-74、286-303`、`DEC-UP-01`、`REQ-UP-003/010/012/020`、`C-FUI-06`。
- **预估工作量**：一天

### E.5 T-UI-012 · 传输层（P0 · 阻断）

- **目标**：按 4.2.1 用 raw body 把 `File` 流式发出，传输进度可见可取消，并把上传失败**只**呈现于本视图，不污染全局连接态。
- **交付物**：`upSend()`（`XMLHttpRequest`）、`upAbort()`、`#upTransBar/#upTransText/#upCancel`、`upHeaderSafe()`。
- **依赖前置**：T-UI-011（`upValidate()` 通过且 `upState` 置 `UPLOADING` 后才发送）。
- **实现要点**：
  - [ ] **T-UI-012-S1｜请求构造**：`new XMLHttpRequest()` → `xhr.open("POST", "/api/v1/upload/video")`；`setRequestHeader("Content-Type","video/mp4")`；必填 `X-Upload-Device-Id`、`X-Upload-Start-Ts-Ms`；可选 `X-Upload-Location`、`X-Upload-Door-Roi`、`X-Upload-Name`；头值统一过 `upHeaderSafe()`（去 CR/LF，非 ASCII 名用 `encodeURIComponent` 后再截 64）。
  - [ ] **T-UI-012-S2｜`Content-Length` 口径**：由浏览器对 `File` body **自动附加**；代码**不得**手写该头（XHR 中会被忽略或抛 `Refused to set unsafe header`）；验收改以 Network 面板核对（E.14-④）。
  - [ ] **T-UI-012-S3｜流式发送**：`xhr.send(file)` 直接传 `File` 对象，**禁止**`FileReader`/`new Blob()` 整块读入；`xhr.timeout = 0`（长传不中断，改由取消按钮兜底）；单次仅 1 个 `xhr`（`upXhr` 全局唯一）。
  - [ ] **T-UI-012-S4｜传输进度**：`xhr.upload.onprogress` → `#upTransText` 显示「已上传 X / Y（Z%）」、`#upTransBar` 同步 `aria-valuenow`；百分比**单调不减**；传输到 100% 时文案切「已上传，开始处理」。
  - [ ] **T-UI-012-S5｜取消**：`#upCancel` → `xhr.abort()` → `upState="CANCELLED"` → 文案「已取消，未产生告警」；1.5 s 后回 `IDLE` 并解锁表单、保留值。
  - [ ] **T-UI-012-S6｜响应分型**：`201/202` → 新建任务；`200` → 幂等「该视频此前已上传，继续查看处理进度」并复用返回 `task_id`（`REQ-UI-043`）；`4xx/5xx` → 解析 `detail.code`/`detail.message`，交给 T-UI-013 的 `UP_ERR` 映射。
  - [ ] **T-UI-012-S7｜两套进度物理隔离**：传输变量 `upTransPct`、处理变量 `upProcPct`；传输区 `#upTrans*`、处理区 `#upProc*`；**禁止**任一写入对方 DOM（`REQ-UI-041`）。
  - [ ] **T-UI-012-S8｜错误本地化**：上传失败只写 `#upErr` + `aria-live`；**禁止调用 `setConn()`**（`C-FUI-08`/`REQ-UI-052`）；`setConn()` 函数体一行不改。
  - [ ] **T-UI-012-S9｜并发闸门**：`upBusy` 为真时禁用 `#upSubmit` 并提示「当前有视频在处理，请稍后再传」，避免无谓触发 `503 UP_BUSY`。
- **验收标准**：
  - 机器：`CMD-UI-23`（`grep -c "X-Upload-Device-Id\|X-Upload-Start-Ts-Ms\|X-Upload-Location\|X-Upload-Door-Roi" dashboard/index.html` ≥ 3）。
  - 机器：`CMD-UI-24`（`grep -c "FormData" dashboard/index.html` == 0）；`grep -c "XMLHttpRequest" dashboard/index.html` ≥ 1；`grep -c "FileReader" dashboard/index.html` == 0。
  - 机器：`git diff -U0 dashboard/index.html | grep -c "^-.*setConn"` == 0（全局连接态零改写）。
  - 机器：`python scripts/check_frontend.py --strict` 全绿；`python -m unittest tests.test_upload_accept tests.test_upload_record -v` 全绿。
  - 人工（`MAN-FUI-01/04/10`）：100 MB 文件百分比单调递增、页面可交互；取消后回可重传态；上传期间看板仍 3 请求 / 2 s；Network 确认 `Content-Type: video/mp4` + 必填 `X-Upload-*` + `Content-Length`。
- **追溯**：`REQ-UI-040/041`（P0）、`REQ-UI-043`（P0）、`REQ-UI-052`（P1）、9.4 前两行、`REQ-UP-002/006`、4.2.1、`C-FUI-02/06/08`、G-FUI-01。
- **预估工作量**：半天

### E.6 T-UI-013 · 任务进度与错误映射（P0 · 阻断）

- **目标**：拿到 `task_id` 后以 ≥1000 ms 独立轮询收敛到 `done/failed`，并把 19 类错误码逐条翻成中文文案 + 下一步动作；`produced=0` 必须是成功而不是失败。
- **交付物**：`upPoll()`/`upStopPoll()`/`upRenderTask()`、`UP_ERR`（19 项）、`UP_STAGE`、`UP_ITEM_STATE`（供 T-UI-014 复用）、`#upProcBar/#upProcText/#upEta/#upFrames`。
- **依赖前置**：T-UI-012（必须有 `task_id` 来源与两套进度区）。
- **实现要点**：
  - [ ] **T-UI-013-S1｜首查**：收到 `task_id` 后**立即**调用一次 `GET /api/v1/upload/tasks/{task_id}`（不等定时器）；未拿到 `task_id` 前不得轮询（9.4「禁止」列）。
  - [ ] **T-UI-013-S2｜独立轮询**：`const UP_POLL_MS = 1200`（**≥1000**）；`upPollTimer = setTimeout(upPoll, UP_POLL_MS)` 串行自调度；**禁止** `setInterval`；**禁止**复用 `tick()`/`nextPollAt`/`currentInterval`（`AMEND-FUI-02`）。
  - [ ] **T-UI-013-S3｜收敛与停止**：`state==="done"||"failed"` → `upStopPoll()` 并清空定时器；连续 3 次查询失败 → `FAILED` + 「进度查询失败，请稍后重试」+ 停止；未知 `404 UP_TASK_NOT_FOUND` → 停止并给「重新上传」入口。
  - [ ] **T-UI-013-S4｜可见性**：在既有 `visibilitychange` 监听器内**追加一行** `if (typeof upResume === "function") upResume();`（与既有 `camResume` 同体例），**不新增第二个监听器**；`upPause()` 清定时器，`upResume()` 在可见时立即补查一次。
  - [ ] **T-UI-013-S5｜进度渲染**：显示 `state`/`stage`/`progress`/`frames_done`/`frames_total`/`eta_sec`/`alerts.produced`/`feature_mode`；`stage` 映射「探测中/抽帧中/判定中/生成报告中/完成」；`progress` **不得本地递减**（服务端回退除外）。
  - [ ] **T-UI-013-S6｜错误码常量**：`UP_ERR` 必须覆盖 4.3 的 **19** 个 `code`，每项含 `{http, msg, action}`，文案逐字取 9.5 表；未知 code 兜底「上传失败：<message>」并把 HTTP 状态码作为次要信息。
  - [ ] **T-UI-013-S7｜done 分支**：`progress=100`；`alerts.produced>0` → 「处理完成，产生 N 条告警」+ 告警入口；`produced===0` → 「处理完成，未产生告警」+ 原因说明（未达滞留/门区/人数阈值），**不得套用错误样式**（`REQ-UI-047`）。
  - [ ] **T-UI-013-S8｜failed 分支**：展示错误码对应文案 + `error` 原文（次要）+ 已保留帧数提示（若返回）；进度停在失败点（不回 0%）；保留表单并给「重试」入口。
  - [ ] **T-UI-013-S9｜状态解耦**：轮询失败**不**触碰 `connState`；`#uploadBtn` 的禁用只与 `connState==="offline"` 绑定（T-UI-015-S7 接线）。
- **验收标准**：
  - 机器：`grep -c "UP_" dashboard/index.html` ≥ 19；`grep -n "UP_POLL_MS" dashboard/index.html` 存在且值为 1200（≥1000）。
  - 机器：`CMD-UI-21`（`grep -o "/api/v1/upload/[a-z]*" dashboard/index.html | sort -u` 仅 `video`/`tasks`/`items` 三类）。
  - 机器：`grep -c "upload/tasks/" dashboard/index.html` ≥ 1；`grep -c "setInterval" dashboard/index.html` 与基线一致（上传侧不新增）。
  - 机器：`python scripts/check_frontend.py --strict` 全绿（本任务新增「19 码全覆盖」断言）。
  - 机器：`python -m unittest tests.test_upload_task -v` 全绿。
  - 人工（`MAN-FUI-02/03`）：至少 400/413/415/422/503/507 六类文案与动作正确；同文件二次上传走 200 分支且沿用原任务；切后台 30 s 无任务请求、切回立即补查一次。
- **追溯**：`REQ-UI-042/044`（P0）、`REQ-UI-043/047`（P0）、`REQ-UI-045`（P1，配额文案由 T-UI-014 呈现）、9.4 进度表与可访问性段、9.5 全表、4.3、`REQ-UP-024`、G-FUI-03。
- **预估工作量**：一天

### E.7 T-UI-014 · 上传清单与删除（P1 · 并行支线）

- **目标**：在视图内提供配额概览 + 只读服务端顺序的清单 + 二次确认删除，形成「上传—查看—清理」闭环；**不进入 2 s 轮询**。
- **交付物**：`#upList` 区（配额条 + `ul` 清单 + 刷新按钮）、`loadUploadItems()`、`renderUploadItems()`、`onUpDeleteClick()`、`doUpDelete()`。
- **依赖前置**：T-UI-010（容器与开合）。**并行窗口**：可与 T-UI-011~013 同时进行（文件同一、段落不同），不阻塞主路径。
- **实现要点**：
  - [ ] **T-UI-014-S1｜拉取时机**：仅「打开上传视图 / 一次上传完成 / 点击刷新」三处调用 `loadUploadItems()`；**禁止**在 `tick()`/`refresh()` 内调用（`REQ-UI-055`/9.6.2）。
  - [ ] **T-UI-014-S2｜配额**：`bytes_used/bytes_limit`（转 GB 两位小数）+ `items_used/items_limit`；占用 ≥90% 时加警示色 + 文案「空间即将用尽，请先清理」；`507` 时提供跳转到本清单的入口（`REQ-UI-045`）。
  - [ ] **T-UI-014-S3｜逐项字段**：文件名、设备号、楼层（`"?"`→「未知楼层」）、大小、时长、状态、告警条数、接收时间、到期时间；全部 `document.createElement` + `textContent` 渲染（既有断言 `innerHTML ≤ 1`）。
  - [ ] **T-UI-014-S4｜排序只读**：严格按接口返回顺序渲染；**禁止** `Array.prototype.sort` 作用于 `items`（`REQ-UI-049`）。
  - [ ] **T-UI-014-S5｜空态**：`total===0` → 「暂无上传记录」；不得显示 404/空白/加载中残留。
  - [ ] **T-UI-014-S6｜状态映射**：复用 T-UI-013 的 `UP_ITEM_STATE`：`received/extracted/judged/reported/failed` → 中文；`failed` 行提供错误码查看入口。
  - [ ] **T-UI-014-S7｜删除二次确认**：`onUpDeleteClick()` 首次只置 `dataset.confirm="1"` + 文案「再点一次确认」+ 4 s 自动复位（与既有 `onAckClick` 同体例），**首次不发请求**；二次才发 `DELETE /api/v1/upload/items/{upload_id}`；同一时刻全局只允许 1 行处于确认态。
  - [ ] **T-UI-014-S8｜删除结果分型**：`200` → 「已删除原视频，判定依据保留」并仅移除该行；`404` → 「记录不存在或已过期」+ 重拉清单；`409` → 「删除失败，请稍后重试」+ 保留该行；请求中该行按钮 `disabled` + 「删除中…」。
  - [ ] **T-UI-014-S9｜播放不新增 video**：点击清单「查看画面」走既有 `camSwitch(source_id, false)` 并展开 `#camPanel`；**不得**新建 `<video>` 元素（守住既有「`<video>` 恰 1 个」断言）。删除后若当前 `camSource` 即该源，回落到 `auto` 并重拉源。
  - [ ] **T-UI-014-S10｜删除不影响告警**：删除成功后**不**从 `nodesById`/`alertCache` 移除任何告警节点，也不触发 `setStatusTab()` 重置（`REQ-UI-050` 第 4 条）。
- **验收标准**：
  - 机器：`grep -c "upload/items" dashboard/index.html` ≥ 2（GET 与 DELETE 各 1）；`grep -n "items.sort" dashboard/index.html` 无输出。
  - 机器：`grep -c "<video" dashboard/index.html` == 1；`grep -c "暂无上传记录" dashboard/index.html` ≥ 1。
  - 机器：`CMD-UI-21` 三类路径收敛；`python scripts/check_frontend.py --strict` 全绿。
  - 机器：`python -m unittest tests.test_upload_record -v` 全绿（items 排序/删除 3 态契约未被前端假设错）。
  - 人工（`MAN-FUI-06`）：首次点击 0 请求、二次 1 请求；404/409 文案正确；删除后告警列表不变；清单顺序与接口一致。
- **追溯**：`REQ-UI-049/050`（P0）、`REQ-UI-045`（P1）、9.6.2/9.6.3、4.2.3/4.2.4、`REQ-UP-004`、`REQ-UI-018/019`、`REQ-UI-021/028`。
- **预估工作量**：一天

### E.8 T-UI-015 · 联动与隐私（P0 · 阻断）

- **目标**：上传完成后「告警可见、画面可选、水印正确、档位如实、时间不改写」，并把断连时的入口禁用接到全局连接态。
- **交付物**：`upAfterDone()`、`upRefreshSources()`、`#camWm` 角标来源切换、结果区三块提示（姿态/历史时间/默认门区）、`#uploadBtn` 断连联动。
- **依赖前置**：T-UI-013（必须已有 `state=done`、`alerts.produced`、`start_ts_ms`、`feature_mode`）。
- **实现要点**：
  - [ ] **T-UI-015-S1｜看板刷新**：`upState="SUCCESS"` 后调一次 `refreshNow()`（既有函数，不改）；`produced>0` 时新告警须在 ≤2.5 s 内出现（前提是落入当前筛选）。
  - [ ] **T-UI-015-S2｜画面源刷新**：新增 `upRefreshSources()`：取 `GET /api/v1/camera/sources` → 更新 `camSources` → **先清空 `#camSource` 的 option 并补回「跟随告警」** 再调既有 `camFillSelect()`（既有函数只 append，直接复调会产生重复选项，这是本任务必须处理的真实约束）。
  - [ ] **T-UI-015-S3｜告警入口**：结果区「查看告警」按钮 → `setStatusTab("active")` + 滚动到 `#list` 并高亮首条新告警；**不新增接口**。
  - [ ] **T-UI-015-S4｜水印切换**：给既有 `<div class="cam-wm">` 追加 `id="camWm"`（保留 `class="cam-wm"` 与「演示数据 · 非取证」字面量），新增 `upSyncWatermark()`：`camSource.demo===false` → 「用户上传 · 非取证」，否则恢复「演示数据 · 非取证」（`AMEND-FUI-03`）。
  - [ ] **T-UI-015-S5｜姿态档位**：`feature_mode==="heuristic" || degraded===true` → 结果区常驻「未启用姿态模型 · 仅按滞留与门区判定」；页面内**禁止**「倒地检测」「准确率」等表述（`REQ-UI-051`/`C-FUI-05`）。
  - [ ] **T-UI-015-S6｜历史时间**：`upStartMs < 今日 0 点` → 「按录制时间入库，不计入今日告警」；**不得**改写 `start_ts_ms`、不得阻断（`REQ-UI-048`）。
  - [ ] **T-UI-015-S7｜断连联动**：在 `setConn()` 之后追加 `upSyncEntry()`（不改 `setConn` 本体）：`connState==="offline"` → `#uploadBtn.disabled=true` + `title="连接断开，暂不可上传"`；恢复 `online/partial` 自动解除且**表单不丢**（`REQ-UI-056`）。
  - [ ] **T-UI-015-S8｜隐私红线**：不导出帧/截图/骨架；`localStorage`/`sessionStorage` 仅偏好与既有 `camSource`；`grep -E "face|recognize|accuracy"` 零命中。
- **验收标准**：
  - 机器：`grep -c "用户上传 · 非取证" dashboard/index.html` ≥ 1 **且** `grep -c "演示数据 · 非取证" dashboard/index.html` ≥ 1（前者新增、后者必须保留以过既有水印断言）。
  - 机器：`grep -c "/api/v1/camera/sources" dashboard/index.html` ≥ 2（初始化 + 完成后刷新）；`grep -c "不计入今日告警" dashboard/index.html` ≥ 1；`grep -c "未启用姿态模型" dashboard/index.html` ≥ 1。
  - 机器：`grep -nE "face|recognize|accuracy" dashboard/index.html` 无输出；`grep -c "FileReader\|toDataURL\|toBlob" dashboard/index.html` == 0。
  - 机器：`python scripts/check_frontend.py --strict` 全绿（含既有「画面水印 演示数据 · 非取证」、「`<video>` 恰 1 个」）。
  - 机器：`python -m unittest tests.test_upload_sources tests.test_camera_sources -v` 全绿。
  - 人工（`MAN-FUI-05/07/09`）：上传困人视频后告警出现且可点进画面；角标为「用户上传 · 非取证」；昨日录制件出现「不计入今日告警」且 `/alerts` 时间未变；停服务入口禁用、恢复自动可用且表单仍在。
- **追溯**：`REQ-UI-046/047`（P0）、`REQ-UI-048`（P1）、`REQ-UI-051`（P0）、`REQ-UI-056`（P1）、9.6.1、`AMEND-FUI-03`、`REQ-UP-019/021/022`、`camera.md` 5.8、G-FUI-01/G-FUI-05。
- **预估工作量**：半天

### E.9 T-UI-016 · 可访问性与验收收口（P1 · 收口）

- **目标**：让上传视图「读屏可播报、键盘可完成、窄屏不横滚」，并把全部增量化为可复跑静态断言，形成 ≥31/31 的回归闸门。
- **交付物**：`#upTransBar`/`#upProcBar` 的 `role="progressbar"` 语义、`aria-live` 播报、44 px 触控、`@media (max-width: 768px)` 单列规则、`scripts/check_frontend.py` 增量断言与两常量调整、三档截图。
- **依赖前置**：T-UI-013、T-UI-014、T-UI-015（进度、清单、结果区均需已成型，否则断言会空转）。
- **实现要点**：
  - [ ] **T-UI-016-S1｜进度语义**：两条进度各 `role="progressbar"` + `aria-valuemin="0"` + `aria-valuemax="100"` + `aria-valuenow` + `aria-valuetext`（传输：「已上传 X MB / 共 Y MB」；处理：「已处理 A / B 帧，预计剩余 C 秒」）。
  - [ ] **T-UI-016-S2｜播报**：单一 `#upLive`（`role="status" aria-live="polite"`）在四个时点各播报一次：开始上传 / 开始处理 / 处理完成 / 处理失败；错误区 `role="alert"`（或 `aria-live="assertive"`）。
  - [ ] **T-UI-016-S3｜44 px 与键盘**：上传视图内所有 `button/input/select` 满足 `min-height:44px`；Tab 顺序为 入口→文件→设备号→录制时间→楼层→高级→提交→取消→清单；Enter/Space 可激活；`focus-visible` 环清晰（复用既有 `:focus-visible` 规则，不新建体系）。
  - [ ] **T-UI-016-S4｜窄屏单列**：在**既有** `@media (max-width: 768px)` 块内追加 `.upload-grid { grid-template-columns: 1fr }` 等规则；进度条与操作按钮 `width:100%`；375 与 768 均无横向滚动。
  - [ ] **T-UI-016-S5｜闸门常量（一次性改到位）**：`MAX_BYTES = 120 * 1024`；`API_ALLOWED` 追加 `"/api/v1/upload/"`；**其余 29 条断言一条不删、不改判定语义**（体积断言的**阈值**由 48 KB 放宽到 120 KB，属 `AMEND-FUI-01` 同一授权，与 `AMEND-CAM-03` 同体例）。
  - [ ] **T-UI-016-S6｜新增断言（≥2 条）**：建议 6 条——① `progressbar` 与 `aria-valuenow` ≥2；② `X-Upload-*` 头 ≥3 且 `FormData`==0；③ `UP_` 错误码 ≥19；④ 「用户上传 · 非取证」存在且「演示数据 · 非取证」仍在；⑤ `id="uploadPanel"` 与 `id="uploadBtn"` 各 1；⑥ `upload/tasks/` 与 `upload/items` 路径存在。
  - [ ] **T-UI-016-S7｜闸门顺序**：**先**改常量 → 跑 `--strict` 必须仍 29/29（页面未改，证明阈值放宽未掩盖既有失败）→ **再**加新断言（先红）→ 最后补实现转绿。
  - [ ] **T-UI-016-S8｜全量回归**：`python -m unittest discover -s tests -t . -p "test_*.py"` 全绿；`git status --short service requirements*.txt` 无输出。
  - [ ] **T-UI-016-S9｜截图归档**：375×667、768×1024、1920×1080 三档上传视图截图（人工/换环境，登记 `MAN-FUI-08`）。
- **验收标准**：
  - 机器：`CMD-UI-25`（`grep -c "progressbar\|aria-valuenow"` ≥ 1，实际要求 ≥2 条进度各一）。
  - 机器：`CMD-UI-26`（`python scripts/check_frontend.py --strict` 退出码 0，**≥31/31**）；`CMD-UI-27`（unittest 全绿）；`CMD-UI-28`（`git status --short service requirements*.txt` 无输出）；`CMD-UI-29`（`wc -c dashboard/index.html` ≤ 122880 B）。
  - 机器：`python -m py_compile scripts/check_frontend.py service/main.py` 退出码 0；`CMD-UI-20/22` 仍通过（单文件、零外链）。
  - 人工（`MAN-FUI-08`）：375/768 无横向滚动、无文字遮挡；仅用键盘完成「选文件→填表→上传→取消」；读屏播报四个时点各一次。
- **追溯**：`REQ-UI-053/054`（P1）、`REQ-UI-055`（P1）、`REQ-UI-032`（体积与单文件）、9.4 进度可访问性段、9.9.1、`A-01~A-07`、`REQ-UI-006/021/022/023/026/028/029`、`C-03/C-FUI-01`。
- **预估工作量**：一天

### E.10 依赖关系图

```mermaid
graph TD
    U010["T-UI-010<br/>上传视图骨架与入口 🔴"]
    U011["T-UI-011<br/>表单与预校验 🔴"]
    U012["T-UI-012<br/>传输层 🔴"]
    U013["T-UI-013<br/>任务进度与错误映射 🔴"]
    U014["T-UI-014<br/>上传清单与删除（P1 支线）"]
    U015["T-UI-015<br/>联动与隐私 🔴"]
    U016["T-UI-016<br/>可访问性与验收收口"]

    U010 --> U011
    U011 --> U012
    U012 --> U013
    U013 --> U015
    U015 --> U016
    U013 --> U016
    U014 --> U016
    U010 -.并行支线.-> U014

    classDef p0 fill:#ffe8e8,stroke:#dc2626
    classDef p1 fill:#fff7e6,stroke:#d97706
    class U010,U011,U012,U013,U015 p0
    class U014,U016 p1
```

### E.11 关键路径、并行点与阻断点

**关键路径（唯一串联链）**：

```
T-UI-010 → T-UI-011 → T-UI-012 → T-UI-013 → T-UI-015 → T-UI-016
```

| 项 | 结论 | 依据 |
|---|---|---|
| **关键路径** | `010 → 011 → 012 → 013 → 015 → 016` | 上表；每个后置任务都消费前者的 DOM id、状态变量或数据字段，串行不可换序 |
| **并行点** | `T-UI-014` 只依赖 `T-UI-010`，可与 `011/012/013` 全程并行 | 清单区与表单/传输段在 `index.html` 内为不同段落；共用函数 `UP_ITEM_STATE` 由 013 先落地、014 引用（若 013 未完成，014 先自定义同名常量并在 013 落地时合并） |
| **软并行** | `T-UI-016-S5/S6`（闸门常量与断言）可在 011 期间先写「先红」断言 | 断言只读文件文本，不依赖运行 |
| **阻断点（唯一）** | `010/011/012/013/015` 任一未完成 → **上传主路径不可演示** | 与 `frontend.md` 9.8「唯一阻断点」一致 |
| **非阻断** | `014`（P1 清单/删除）、`016`（P1 可访问性）失败只降级，不阻断主路径 | 但 P0 需求 `REQ-UI-049/050` 落在 014，见 E.14-③ |

**死亡线口径（本轮）**：P0 全绿 + `CMD-UI-26/27/28` 通过，才可宣布「上传页完成」；`MAN-FUI-01~10` 未在普通环境跑过，只能报「静态可验部分全部通过」。

### E.12 需求覆盖自检（REQ-UI-032~056）

| 需求组 | 覆盖编号 | 覆盖任务 | 覆盖说明 |
|---|---|---|---|
| 资产、入口与边界 | `REQ-UI-032/033`（P0）、`034`（P1） | T-UI-010 | 单文件零外链、入口开合、四区容器、状态机容器 |
| 表单与预校验 | `035/036/037`（P0）、`038/039`（P1） | T-UI-011 | 六字段、设备号正则、13 位录制时间、四类文件拦截、门区与元数据回显 |
| 传输与处理进度 | `040/041/042/043/044`（P0）、`045`（P1） | T-UI-012（040/041/043）、T-UI-013（042/044/045） | raw body 请求、两套进度、独立轮询、200 幂等、19 码文案、507 清理入口 |
| 结果与联动 | `046/047`（P0）、`048`（P1） | T-UI-015 | 告警/画面源刷新、水印切换、0 条合法、历史时间提示 |
| 清单与删除 | `049/050`（P0） | T-UI-014 | 配额、逐项字段、只读排序、空态、二次确认、404/409 分型 |
| 隐私、状态与体验 | `051`（P0）、`052/053/054/055/056`（P1） | T-UI-015（051/052/056）、T-UI-016（053/054/055） | 水印与隐私词、错误本地化、progressbar/aria-live/44 px、窄屏、性能边界 |

> 计数核对：25 条 = P0 15（032/033/035/036/037/040/041/042/043/044/046/047/049/050/051）+ P1 10（034/038/039/045/048/052/053/054/055/056）；每条至少被一个任务兜住，无孤儿需求。

### E.13 验收命令汇总（与 `CMD-UI-20~29` 对齐）

> 全部命令在项目根目录的 **Git Bash** 下执行；`cmd` 下可将 `grep` 换为 `findstr`，但以 Git Bash 为准（与第 7 章既有 `CMD-UI` 同体例）。

| 编号 | 命令 | 预期 | 归属任务 |
|---|---|---|---|
| `CMD-UI-20` | `ls dashboard` | 仅 `index.html`（文件数 =1） | 010、016 |
| `CMD-UI-21` | `grep -o "/api/v1/upload/[a-z]*" dashboard/index.html \| sort -u` | 仅 `video`/`tasks`/`items` 三类 | 013、014 |
| `CMD-UI-22` | `grep -nE "https?://\|<link\|<script[^>]*src\|<img" dashboard/index.html` | 无输出 | 010、016 |
| `CMD-UI-23` | `grep -c "X-Upload-Device-Id\|X-Upload-Start-Ts-Ms\|X-Upload-Location\|X-Upload-Door-Roi" dashboard/index.html` | ≥3 | 011、012 |
| `CMD-UI-24` | `grep -c "FormData" dashboard/index.html` | 0 | 012、016 |
| `CMD-UI-25` | `grep -c "progressbar\|aria-valuenow" dashboard/index.html` | ≥1（实际要求 ≥2 条进度各一） | 016 |
| `CMD-UI-26` | `python scripts/check_frontend.py --strict` | 退出码 0，≥31/31（既有 29 条不删） | 010~016（每次） |
| `CMD-UI-27` | `python -m unittest discover -s tests -t . -p "test_*.py"` | 全绿 | 016 |
| `CMD-UI-28` | `git status --short service requirements*.txt` | 无输出 | 012、015、016 |
| `CMD-UI-29` | `wc -c dashboard/index.html` | ≤122880 B（120 KB） | 016 |
| — | `python -m py_compile service/main.py scripts/check_frontend.py` | 退出码 0 | 010、016 |
| — | `python -m unittest tests.test_upload_accept -v` | 全绿（后端契约未变） | 011 |
| — | `python -m unittest tests.test_upload_accept tests.test_upload_record -v` | 全绿 | 012 |
| — | `python -m unittest tests.test_upload_task -v` | 全绿 | 013 |
| — | `python -m unittest tests.test_upload_record -v` | 全绿 | 014 |
| — | `python -m unittest tests.test_upload_sources tests.test_camera_sources -v` | 全绿 | 015 |
| — | `git diff -U0 dashboard/index.html \| grep -c "^-.*setConn"` | 0（全局连接态零改写） | 012、015 |

**每任务收口三步（沿用既有 `frontend.md` 5.2 体例）**：① 本任务新增断言先红 → ② 实现后 `--strict` 转绿且既有 29 条仍绿 → ③ 跑该任务指定的 `unittest` 证明后端/依赖零改动。

### E.14 冲突、复用与需用户拍板项

| # | 事项 | 现状/证据 | 本文件处理 | 需拍板 |
|---|---|---|---|---|
| ① | 静态闸门断言条数 | `frontend.md` 第 9 章与 `CMD-CAM-10` 写「25 条」，实测 `check_frontend.py --strict` = **29/29**（camera 期已追加 4 条对比度断言） | 以**实测 29** 为基线，收口要求 ≥31 | 否（以实测为准） |
| ② | `upload_video_tasks.md:22`「看板零改动」 | 该文为 `T-UP-*` 立项边界；`frontend.md` §9（2026-12-04）已把上传页提为必须 | 不回改 `upload_video_tasks.md`，冲突以上位第 9 章为准 | **是**（是否要同步回该文一行指针） |
| ③ | `T-UI-014` 优先级 | 9.8 表标 P1；但其承载 `REQ-UI-049/050` 两条 **P0** | 任务表标「P1（承载 P0 需求）」+ 不阻断主路径 | **是**（是否提为 P0 并纳入死亡线） |
| ④ | `Content-Length` 无法由 JS 手写 | XHR/`fetch` 对 `File` body 由浏览器自动附加，手写会被忽略/拒绝 | 静态断言只查 `X-Upload-*`；`Content-Length` 改由 Network 面板验收 | **是**（是否接受「自动附加」为 `REQ-UI-040` 合规） |
| ⑤ | 「清单可播放」与「`<video>` 恰 1 个」 | 既有断言锁死 1 个 video；新增播放器必红 | 复用 `camSwitch()` 切到既有画面面板，不新建 video | 否（既定方案） |
| ⑥ | 上传视图的形态未定死 | 9.2.1 说「视图/面板」，未说是否整屏；若整屏会与 `REQ-UI-029` 首屏五项冲突 | 默认**下方新增 panel**（不遮挡指标卡），开合不重载 | **是**（整屏 vs 侧栏 vs 下方 panel） |
| ⑦ | `REQ-UI-037` 的「禁止 `Date.now()`」不可穷尽自动化 | 静态 grep 会误伤既有 `Date.now()` 用法（`relTime`/`tick` 等） | 降为「人工比对默认值赋值行 3 行上下文」+ 代码审查项 | **是**（是否接受该条只能人工/审查） |
| ⑧ | `MAN-FUI-01~10` 不可自动化 | 需真实 MP4、真实端口、断网、读屏、100 MB、窄屏截图 | 全部登记为人工/换环境项，不冒充机器通过 | 否（受沙箱限制，如实挂账） |
| ⑨ | `T-UI-016-S5` 改动既有断言阈值 | `MAX_BYTES 48 KB → 120 KB`、`API_ALLOWED` 追加 upload | 沿用 `AMEND-CAM-03` 同体例，只放宽常量、断言不删 | **是**（确认授权 `AMEND-FUI-01` 覆盖此常量） |

> **回滚**：本组任务为纯增量，回滚 = 删除 `index.html` 中 `// === UP-BEGIN/END ===` 段、`#uploadPanel` DOM 与 `.upload-*` 样式，并把 `check_frontend.py` 的 `MAX_BYTES`/`API_ALLOWED`/新增断言回退；回滚后必须复跑 `CMD-UI-20~29` 与原第 7 章命令，确认 `REQ-UI-001~031` 仍 29/29。**不得回滚 `service/`**（本组零改动）。