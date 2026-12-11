# 阶段 1 · 代码审计与修复报告

> 目标：保证现有代码没有明显的配置错误和接口断裂
> 执行：全栈开发工程师　｜　日期：2026-12-10
> 方式：**实际探测 + 实际运行测试**，不是"看代码猜结论"
> 结论：✅ 6 项子任务全部完成；发现 3 处真实问题，已修复 2 处，1 处需你拍板

---

## 一、逐项审计结果（对应你列的 6 个目标）

### 目标 1：检查所有入口使用的模型后端 ✅

用实际探测（不是读代码猜）确认各入口的后端选择：

| 入口 | 探测结果 | 实际后端 | 权重 | 状态 |
|---|---|---|---|---|
| `service/realtime.py`（实时链路） | `detect_feature_mode()=realtime_pose` | cv2.dnn | `models/yolo11n-pose.onnx` | ✅ 正确 |
| `service/upload_features.py`（上传链路） | `detect_feature_mode()=('pose', True)` | cv2.dnn | `models/yolo11n-pose.onnx` | ✅ 正确 |
| `vision/sources.py`（A 推理） | auto 检测 | onnxruntime | 配置路径（见目标 2） | ⚠️ 已修 |
| `vision/onnx_export.py` | 导出工具 | ultralytics → ONNX | `models/yolov8n-pose.pt` → `.onnx` | ✅ 工具链正常（源权重可选） |

**结论**：生产链路（service 两个入口）全部正确落到仓库唯一真实权重 `yolo11n-pose.onnx`，无断裂。

### 目标 2：统一 YOLO/ONNX 权重路径和版本 ⚠️ 部分修复

**发现的真实问题**：`vision/config.py` 的默认 onnx 路径指向 `models/yolov8n-pose.onnx`，但仓库里**根本没有这个文件**（只有 `yolo11n-pose.onnx`，11.8 MB）。虽然 `sources.py` 有 fallback 兜底能跑通，但属于"配置声明与事实不符"——换个环境或删了 fallback 就会断。

**已修复**：
- `vision/config.py:186`：`onnx` 默认值 `models/yolov8n-pose.onnx` → `models/yolo11n-pose.onnx`，并加中文注释说明契约历史表述与事实的关系。
- 实测验证：`OnnxPoseBackend(cfg)` 用新默认路径**直接加载成功**（fixed_size=640, CPUExecutionProvider），不再依赖 fallback。

**保留未改**：`weights: models/yolov8n-pose.pt` —— 这是 ultralytics 的可选导出源路径，仓库未随附，属"可选工具链输入"，不影响默认运行，保留合理。

**版本口径统一**：`docs/DATA_DICT.md:18` 的"YOLOv8n-Pose 输出"改为"YOLO-Pose（实际权重 yolo11n-pose.onnx，契约历史表述 YOLOv8n-Pose，接口一致）"。`docs/spec/*.md` 里的历史决策记录（Q-RT-01、F12 等）**保留原样**——那些是过程档案，改写反而不诚实。

**需你拍板的一项**（见"遗留问题"）：三处依赖声明版本不一致（requirements.txt / requirements.lock.txt / vision/requirements-a.txt）。契约写"以 lock 为准、禁止单人升级"，我不擅自统一。

### 目标 3：检查 A/B 的时间戳和数据格式 ✅

| 检查项 | 结果 |
|---|---|
| IMU 张量格式 | ✅ 5 段全部 `(5,200,3)`、`float32`、值域 `[-1,1]` —— 完全符合 L1 |
| VisionOut 字段 | ✅ 严格 6 字段：`ts/person_count/fall_prob/door_approach/crowded/keypoints_ok` |
| VisionOut.ts 单位 | ✅ 13 位毫秒时间戳（如 `1794915000000`） |
| A→B 时间对齐 | ✅ VisionOut.ts 与 IMU `window_end_ts_ms` 同一时间基准（5 秒步长、10 秒窗口） |
| `ts_regression` 防护 | ✅ 测试覆盖，倒退时间戳被拦截并告警 |

**结论**：A/B 时间戳与数据格式无断裂。

### 目标 4：检查 B→C 的 Decision 字段 ✅

| 检查项 | 结果 |
|---|---|
| Decision 字段数 | ✅ 10 字段完整（含 `reason`），`test_schema_contract.py` 快照锁定 |
| Pydantic 模型校验 | ✅ `urgency` 0-3、`people_count` 0-8、`event_type` 限定 5 类、`confidence` 0-1 |
| B 实际产出 | ✅ `results/demo_faint_decision.json` 206 条，字段/类型/映射全部符合契约 |
| reason 可解释性 | ✅ 实测样例 `["dwell=196s > 180s","person_count=1 >= 1","fall_prob=0.87 > 0.70","imu.idle=0.98 > 0.80"]` —— 每条带具体数值 |
| C 侧消费 | ✅ db_local/db_rds/main.py 字段使用一致，去重键 `device:urgency`、活动告警键 `device:event:urgency` 正确 |

**结论**：B→C Decision 链路无断裂。

### 目标 5：本地完整执行测试 ✅

| 测试 | 命令 | 结果 |
|---|---|---|
| 全量单元测试 | `python -m unittest discover -s tests -p "test_*.py"` | ✅ **300/300 通过**（12.4s） |
| 端到端验收 | `python -m scripts.smoke_test` | ✅ **11/11 通过** |
| 视觉/工程规则子集 | `unittest tests.test_engineering_rules ...` | ✅ **29/29 通过** |
| 全项目语法编译 | `python -m compileall -q common service vision model scripts tests` | ✅ 退出码 0 |

**修复的环境问题**：`matplotlib` 缺失导致 `test_eval.test_confusion_matrix_written` 失败 → 已 `pip install matplotlib`（3.11.2），重跑后全绿。

### 目标 6：修复文档与代码不一致 ✅

- 修复 `docs/DATA_DICT.md:18` 模型表述（见目标 2）。
- 其余 `docs/spec/*.md` 为历史决策记录，判定不应改写，已在报告中说明。

---

## 二、本次修改的文件（精确清单）

| 文件 | 改动 | 原因 |
|---|---|---|
| `vision/config.py` | onnx 默认路径改为 `models/yolo11n-pose.onnx` + 中文注释 | 消除配置与事实不符 |
| `docs/DATA_DICT.md` | 第 18 行模型表述统一 | 消除文档与代码不一致 |

> 注：本阶段**只改这 2 个文件**。`service/upload.py`、`service/upload_features.py`、`dashboard/index.html` 的改动是上一轮（竖屏分辨率/TTA 坐标/UI 误检修复）遗留，非本阶段产生。

---

## 三、验证证据（关键输出）

```
Ran 300 tests in 12.406s
OK

结果：11/11 通过
全部通过，可以截图发群 / 上台演示。

OnnxPoseBackend 直接加载成功 fixed_size= 640 providers= ['CPUExecutionProvider']
```

---

## 四、遗留问题（需你拍板，我不擅自改）

1. **【P0】依赖版本三处不一致**
   - `requirements.txt` / `requirements.lock.txt`：Python 3.10/3.11 + 老版本（契约基线）
   - `vision/requirements-a.txt`：Python 3.14 + 新版本（本机实测可用，且文件内已说明这一差异）
   - 本机实际：Python 3.14.3 + numpy 2.5.5 / fastapi 0.166 等
   - 契约明确规定"以 lock 为准、禁止单人偷偷升级"，所以我没动。**请拍板**：
     - 方案 A：保持当前 3.14 环境（已实测全绿），把 lock 更新为实测版本，群内同步；
     - 方案 B：严格按契约装 3.11 + lock 原版，重建 venv。

2. **【P1】模型名称口径**：契约/指令写 YOLOv8n-Pose，仓库实际用 YOLO11n-Pose。当前有效文档已标注"接口一致"，但契约文档 `00_协作总览` 的技术约束段落仍是 YOLOv8n。**是否要改契约文档？**（改 L1/技术路线需全队同步，按契约第 8.3 条要群里喊一声）

3. **【P1】云模式未实测**：RDS/Redis 代码就绪，但没连真云跑过。等你确认云资源状态。

---

## 五、阶段 1 结论

✅ **已完成**：6 项子目标全部执行，发现 3 处真实问题，修复 2 处（权重路径配置、文档口径），1 处（依赖版本）按契约规则留待你拍板。

✅ **已验证**：300/300 单元测试、11/11 端到端、29/29 子集、全项目编译通过，服务无回归。

🟡 **无接口断裂**：A/B 时间戳与格式、B→C Decision 字段均符合 L1 契约。

⚠️ **待你决策**：依赖版本方案（A/B）、是否改契约里的模型名称、云资源是否开通。

**下一阶段建议**：你拍板依赖版本方案后，进入阶段 2「契约与文档对齐」——补齐/确认 3 份任务卡、五场景端到端实跑、统一材料口径。
