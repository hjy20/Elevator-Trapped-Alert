# 部署到云服务器 · 一步一步照着做

> 目标：把「电梯困人主动预警」搬到一台云主机上，浏览器打开 `http://<公网IP>:18080/` 就能用。
> 本文是最短可行路径；生产化细节（RDS / Redis / 降级验证）见 [`DEPLOY.md`](DEPLOY.md)。

---

## 0. 先确认你要哪种部署

| 方案 | 数据库 / 缓存 | 需要什么 | 适合 |
|---|---|---|---|
| **A · 单机速通**（推荐先跑通） | SQLite + 内存 | 只要 1 台 ECS | 先把服务跑起来、给人演示 |
| **B · 云端正式** | RDS MySQL + Redis | ECS + RDS + Redis（同 VPC） | 答辩材料要体现华为云产品 |

先用 A 跑通，再按 B 把 `.env` 两行改掉即可，代码零改动。

---

## 1. 服务器要求

- Ubuntu 22.04 LTS（**系统自带 Python 3.10**，和 `requirements.lock.txt` 对齐）
  - ⚠️ Ubuntu 24.04 是 Python 3.12，依赖版本没在那上面验证过，优先 22.04
- 最低 1C2G，建议 2C4G（要跑 ONNX 姿态推理）
- 磁盘 ≥ 20 GB（精简依赖约 1.5 GB；用完整 lock 会多出 torch 约 2 GB+）
- 有公网 IP / EIP
- **安全组入方向放行 TCP 18080**

---

## 2. 本地准备（Windows 上做）

### 2.1 确认本地能跑

```powershell
python -m service.main
# 另开窗口
curl http://127.0.0.1:18080/api/v1/health
# 期望 {"status":"ok",...}
```

### 2.2 确认姿态权重在仓库里

```powershell
Get-ChildItem models\*.onnx
```

应该看到 `yolo26s-pose.onnx`（主）/ `yolo11n-pose.onnx`（回退）。

> **重要**：`.gitignore` 里 `models/*.onnx` 是被忽略的。
> 所以**不要用 `git clone` 部署**——克隆下来没有权重，服务会退化到 `feature_mode=heuristic`，
> `fall_prob` 恒 0，倒地永远判不出来。必须用 `rsync` / `scp` 把 `models/` 一起传上去。

### 2.3 准备 SSH（Windows 自带 OpenSSH）

```powershell
ssh -i C:\path\to\key.pem root@<公网IP>
```

能登进去再往下走。

---

## 3. 方式一：一键脚本（Linux / WSL / Git Bash）

仓库已经带 [`scripts/deploy_cloud.sh`](../scripts/deploy_cloud.sh)，它做四件事：
建目录 → `rsync` 代码（排除 `.venv`/`.env`/`data/raw`/`elevator.db`）→ 建 venv 装依赖 → 写 systemd 并启动。

```bash
bash scripts/deploy_cloud.sh root@<公网IP>
```

首次部署完**必须**去服务器补 `.env`（脚本有意不同步，避免密码进 Git）：

```bash
ssh root@<公网IP>
cd /opt/elevator-rescue
cp .env.example .env
vi .env          # 方案 A 保持 sqlite/memory 即可
sudo systemctl restart elevator-rescue
sudo journalctl -u elevator-rescue -n 50
```

---

## 4. 方式二：手工部署（Windows 上只有 PowerShell 时走这条）

### 4.1 传代码（在本地 PowerShell 里跑）

```powershell
$IP = "<公网IP>"
$KEY = "C:\path\to\key.pem"

# 代码（不传虚拟环境、本地库）
scp -i $KEY -r E:\云码道\Elevator-Trapped-Alert root@${IP}:/opt/elevator-rescue-tmp

# 权重单独确认一次（关键！）
scp -i $KEY E:\云码道\Elevator-Trapped-Alert\models\*.onnx root@${IP}:/opt/elevator-rescue-tmp/models/
```

> `scp -r` 会把 `.venv` 也传上去，很慢。更快的做法：
> 先在本地把 `.venv`、`.tmp`、`_ui_shots`、`data\raw\uploads`、`elevator.db` 删掉或移走再传，
> 或者用 `tar` 打包排除：
> ```powershell
> tar --exclude=.venv --exclude=.tmp --exclude=_ui_shots --exclude=data/raw --exclude=elevator.db -czf app.tgz -C "E:\云码道" Elevator-Trapped-Alert
> scp -i $KEY app.tgz root@${IP}:/tmp/
> ```
> 服务器上 `tar -xzf /tmp/app.tgz -C /opt/ && mv /opt/Elevator-Trapped-Alert /opt/elevator-rescue`

### 4.2 服务器上装环境

```bash
sudo apt-get update -qq
sudo apt-get install -y python3-venv python3-pip

cd /opt/elevator-rescue
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
# 精简依赖（推荐，不装 torch）
.venv/bin/pip install -r requirements-cloud.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
# 或完全按锁文件（会拉 ultralytics + torch，慢、占空间）
# .venv/bin/pip install -r requirements.lock.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 4.3 写 `.env`

```bash
cd /opt/elevator-rescue
cp .env.example .env
vi .env
```

**方案 A（先跑通）**：

```ini
DB_MODE=sqlite
CACHE_MODE=memory
PORT=18080
```

**方案 B（正式）**：把 RDS / Redis 的内网地址填进去

```ini
DB_MODE=rds
CACHE_MODE=redis
PORT=18080

RDS_HOST=rm-xxxx.mysql.rds.myhuaweicloud.com
RDS_PORT=3306
RDS_USER=root
RDS_PASSWORD=***
RDS_DB=elevator

REDIS_HOST=xxxx.dcs.myhuaweicloud.com
REDIS_PORT=6379
REDIS_PASSWORD=***
```

### 4.4 先手工起一次，确认没问题

```bash
cd /opt/elevator-rescue
.venv/bin/python -m service.main
```

看到这行就对了：

```
INFO:     Uvicorn running on http://0.0.0.0:18080
```

另开一个终端：

```bash
curl http://<公网IP>:18080/api/v1/health
```

`Ctrl+C` 停掉，进入下一步。

### 4.5 交给 systemd 常驻（掉线自动拉起）

```bash
sudo tee /etc/systemd/system/elevator-rescue.service > /dev/null <<'UNIT'
[Unit]
Description=Elevator Rescue FastAPI Service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/elevator-rescue
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/elevator-rescue/.venv/bin/python -m service.main
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable elevator-rescue
sudo systemctl restart elevator-rescue
sudo systemctl status elevator-rescue --no-pager
```

---

## 5. 验证清单

| 检查 | 命令 / 操作 | 期望 |
|---|---|---|
| 进程在跑 | `systemctl status elevator-rescue` | `active (running)` |
| 端口在听 | `ss -lntp \| grep 18080` | 有 `0.0.0.0:18080` |
| 健康检查 | `curl http://<IP>:18080/api/v1/health` | `"status":"ok"`，`degraded:false` |
| 看板能开 | 浏览器 `http://<IP>:18080/` | 出现登录页（`root` / `root`） |
| 姿态档生效 | 上传一段视频，看告警 `reason` | 有 `feature_mode=pose`、`kpts_source=upload` |
| 倒地能判 | 传 `E:\电梯困人视频\老人摔倒.mp4` | 出现「有人倒地」U3 |

上传判定这条链路**不需要摄像头**，云端直接可用。

---

## 6. 公网安全（**必须做，别跳**）

现在的登录页是**前端演示门禁**（`root`/`root` 写死在 JS 里），**接口没有任何鉴权**：
知道 IP 的人可以直接 `DELETE /api/v1/alerts?status=all` 清空你的告警。

至少选一条：

1. **安全组只放自己的出口 IP**（最简单）
   把 18080 的源地址从 `0.0.0.0/0` 改成你家/学校的公网 IP。
2. **Nginx 反代 + Basic Auth + 只暴露 80/443**
   ```bash
   sudo apt-get install -y nginx apache2-utils
   sudo htpasswd -c /etc/nginx/.htpasswd admin
   ```
   ```nginx
   server {
     listen 80;
     location / {
       auth_basic "Elevator";
       auth_basic_user_file /etc/nginx/.htpasswd;
       proxy_pass http://127.0.0.1:18080;
       proxy_read_timeout 600s;
     }
   }
   ```
   然后安全组关掉 18080 对公网，只留 80。
3. 让我给服务端加 token 校验（要改 `service/main.py`，说一声就做）。

---

## 7. 常见坑

| 现象 | 原因 / 处理 |
|---|---|
| 公网打不开 | 安全组没放行 18080；或 `ufw` 拦了：`sudo ufw allow 18080/tcp` |
| `feature_mode=heuristic`、倒地判不出 | **没传 `models/*.onnx`**（`git clone` 的典型症状），补传权重再重启 |
| 装依赖卡住/超时 | 换源：`-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| 装依赖时编译 numpy/opencv 报错 | Python 版本不对，用 Ubuntu 22.04 的 3.10 |
| `degraded: true` | RDS/Redis 连不上，看 `journalctl -u elevator-rescue -n 50`；先切回 sqlite/memory 保可用 |
| 页面上传大视频 500 | `nginx` 默认 `client_max_body_size 1m`，加 `client_max_body_size 200m;` |
| 时区不对 | `sudo timedatectl set-timezone Asia/Shanghai`（时间戳统一毫秒） |
| 中文文件名乱码 | 库表字符集 `utf8mb4`（RDS 建库时指定） |
| 门区/按钮标定没了 | `data/raw` 被排除在同步之外，重新在看板上标一次即可 |

---

## 8. 部署之后怎么更新

```bash
# 只改了前端或后端代码
bash scripts/deploy_cloud.sh root@<IP>            # 全量同步 + 重启

# 只重启（没改代码）
bash scripts/deploy_cloud.sh root@<IP> --restart-only
```

> 前端缓存已在服务端处理：HTML 用 `no-store`，js/css 用 `no-cache` 并带版本号
> （`css/ops.css?v=...`），所以更新后普通刷新就能看到新界面，不会新旧混搭。

---

## 9. 要不要 Docker？

当前仓库走的是 `venv + systemd`，对 2C4G 的 ECS 足够，也少一层排错成本。
如果你更想要容器化（一键换机、环境隔离），说一声我加 `Dockerfile` + `docker-compose.yml`
（镜像里预装 ONNX Runtime，模型挂卷）。
