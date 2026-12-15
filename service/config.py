"""
配置读取：只用标准库手写解析 .env，不引入额外依赖。
优先级：真实环境变量 > .env 文件 > 代码默认值。
"""
import os
from pathlib import Path

# 项目根目录（service/ 的上一层），所有路径都基于它，禁止写绝对路径
BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file() -> None:
    """把 .env 里的键值塞进 os.environ（不覆盖已存在的真实环境变量）。"""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_env_file()


def _s(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _i(name: str, default: int) -> int:
    try:
        return int(_s(name, str(default)))
    except ValueError:
        return default


def _f(name: str, default: float) -> float:
    """读浮点配置；写错（空串 / 拼错 / 带单位）时退回默认值，不让服务起不来。"""
    try:
        return float(_s(name, str(default)))
    except ValueError:
        return float(default)


DB_MODE = _s("DB_MODE", "sqlite").lower() or "sqlite"        # rds | sqlite
CACHE_MODE = _s("CACHE_MODE", "memory").lower() or "memory"   # redis | memory
HOST = _s("HOST", "0.0.0.0") or "0.0.0.0"                     # 监听地址；部署在反代后应设 127.0.0.1
PORT = _i("PORT", 18080)

RDS_HOST = _s("RDS_HOST")
RDS_PORT = _i("RDS_PORT", 3306)
RDS_USER = _s("RDS_USER")
RDS_PASSWORD = _s("RDS_PASSWORD")
RDS_DB = _s("RDS_DB", "elevator")

REDIS_HOST = _s("REDIS_HOST")
REDIS_PORT = _i("REDIS_PORT", 6379)
REDIS_PASSWORD = _s("REDIS_PASSWORD")

# 业务常量（看板与统计共用）
DEVICE_OFFLINE_MS = 120_000      # 2 分钟没上报视为设备离线
DEDUP_WINDOW_SEC = 30            # 同设备同紧急度 30s 内去重
STATE_TTL_SEC = 60               # 最新状态缓存 60s

DASHBOARD_DIR = BASE_DIR / "dashboard"
# 可用环境变量 DB_SQLITE_PATH 覆盖（自检脚本据此指向临时库，避免测试设备号污染正式库）
DB_SQLITE_PATH = Path(_s("DB_SQLITE_PATH", str(BASE_DIR / "elevator.db")))

# 现场画面（摄像头视图）开关与源模式（camera.md 2.2 C-CAM-09）
CAMERA_ENABLE = _s("CAMERA_ENABLE", "1")                      # "0"/"false" 视为关闭
CAMERA_SOURCE_MODE = (_s("CAMERA_SOURCE_MODE", "demo").lower() or "demo")  # demo|file|usb|rtsp

# 实时摄像头接入（realtime_camera.md · L0 档，默认关闭，需显式开启）
REALTIME_ENABLE = _s("REALTIME_ENABLE", "0")                   # "1" 才开启真实采集
RT_DEVICE_INDEX = _i("RT_DEVICE_INDEX", 0)                     # USB 摄像头索引
RT_TARGET_FPS = _i("RT_TARGET_FPS", 8)                        # 有效推理帧率预算
RT_STEP = _i("RT_STEP", 2)                                    # 抽帧步长（仅影响特征计算频率）
RT_DWELL_SEC = float(_s("RT_DWELL_SEC", "8.0") or "8.0")       # 演示阈值 8 s
RT_DEVICE_ID = _s("RT_DEVICE_ID", "ELEV-RT-001")              # 实时源设备编号
RT_LOCATION = _s("RT_LOCATION", "3F")                         # 实时源楼层
RT_VIDEO_SOURCE = _s("RT_VIDEO_SOURCE", "")                   # 用视频文件冒充设备（无摄像头调试）
RT_POSE_MODEL = _s("RT_POSE_MODEL", "")                       # 姿态模型 onnx 路径（默认 yolo26n-pose.onnx，缺失时回退 yolo11n-pose.onnx）
RT_DOOR_ROI = _s("RT_DOOR_ROI", "")                           # 门区归一化 x1,y1,x2,y2,门缝中线x（默认 0,0.66,1,1,0.5）
RT_TRAP_DOOR = float(_s("RT_TRAP_DOOR", "0.60") or "0.60")    # 困人条件：靠近门 ≥ 该值（门区识别后生效）
RT_TRAP_PERSONS = _i("RT_TRAP_PERSONS", 1)                    # 困人条件：人数 ≥ 该值

# 用户上传真实视频（upload_video_design.md 5.3）
UPLOAD_MAX_BYTES = _i("UPLOAD_MAX_BYTES", 209715200)           # 200 MiB / 件
UPLOAD_QUOTA_BYTES = _i("UPLOAD_QUOTA_BYTES", 2147483648)      # 2 GiB / 总量
UPLOAD_QUOTA_ITEMS = _i("UPLOAD_QUOTA_ITEMS", 20)              # 20 件
UPLOAD_TTL_MS = _i("UPLOAD_TTL_MS", 86400000)                  # 24 h
UPLOAD_MIN_DURATION_MS = _i("UPLOAD_MIN_DURATION_MS", 4000)    # 4 s
UPLOAD_MAX_DURATION_MS = _i("UPLOAD_MAX_DURATION_MS", 600000)  # 600 s
UPLOAD_TASK_TIMEOUT_SEC = _i("UPLOAD_TASK_TIMEOUT_SEC", 600)
UPLOAD_QUEUE_SIZE = _i("UPLOAD_QUEUE_SIZE", 3)
UPLOAD_CHUNK_SIZE = _i("UPLOAD_CHUNK_SIZE", 262144)            # 256 KB
UPLOAD_FRAME_STEP = _i("UPLOAD_FRAME_STEP", 2)
UPLOAD_DWELL_SECONDS = float(_s("UPLOAD_DWELL_SECONDS", "8.0") or "8.0")
UPLOAD_REPORT = _i("UPLOAD_REPORT", 1)                        # 0=只判不发
UPLOAD_TRAP_DOOR = float(_s("UPLOAD_TRAP_DOOR", "0.60") or "0.60")  # 上传视频困人的「靠近门」阈值
UPLOAD_TRAP_PERSONS = _i("UPLOAD_TRAP_PERSONS", 1)            # 上传视频困人的「人数」阈值

# 贴门告警：door_approach ≥ 阈值并持续足够久 → 单独发一条「持续贴门」。
# door_approach=1.0 表示人体框底边中点落在门区 x 范围内；它按
#   approach = 1 - 水平距离 / (0.35 × 画幅宽)
# 线性衰减，所以 0.80 ≈ 离门区外沿 7% 画幅（1088 px 宽约 76 px）。
# 0.60 是「判困」的门槛（够得着就行，可以站在门口偏一点），
# 0.80 才是「贴在门口」——两者故意分开，避免把判困条件当成贴门证据。
DOOR_NEAR_THRESHOLD = _f("DOOR_NEAR_THRESHOLD", 0.80)
DOOR_NEAR_PERSIST_SEC = _f("DOOR_NEAR_PERSIST_SEC", 3.0)
# 上传件（离线、无 IMU）的倒地持续时长：视觉层已经用 3 s 窗口 / 1.5 s 形状证据确认过，
# 状态机再等 3 s 会让"最后几秒才倒下"的短片（10 s 素材很常见）永远报不出来。
UPLOAD_FALL_PERSIST_SEC = float(_s("UPLOAD_FALL_PERSIST_SEC", "1.5") or "1.5")
