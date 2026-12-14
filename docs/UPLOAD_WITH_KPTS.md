# 用演示视频跑「上传判困」（无真人素材时）

> 一句话：合成视频没有真人，YOLO 看不见人；所以演示时用**两段式上传**——视频 + 该视频的关键点
> `.jsonl` 一起传，服务端按「边缘端自带骨架」判定，链路和真实场景完全一样，只是骨架来源不同。

## 1. 为什么需要关键点

| 通道 | 骨架来源 | 合成素材表现 |
|---|---|---|
| 只传 MP4 | `models/yolo11n-pose.onnx` 现场推理 | 500 帧检出 **0 人**（卡通轿厢是 YOLO 的域外数据）→ 永远判 normal |
| 传 MP4 + `*_kpts.jsonl` | 关键点侧车（`vision.infer --backend synthetic`） | 与演示画面源一致：`demo_faint` → faint(3) |
| 只传内置演示 MP4 | **服务端按 sha256 自动认出是自带素材**，自动配它的关键点真值 | 同上，告警 reason 里会带 `kpts_source=demo_truth` |

第三行是给演示准备的便利：只要你上传的是 `common/demo_data/` 里的那几段原片（字节完全一致），
服务端自动配上它自己的骨架真值，不用再手动挑 `.jsonl`；自己拍的视频哈希对不上，永远走 YOLO。

这也是一种真实形态：**边缘盒子自己算骨架，只把视频 + 骨架回传云端**，云端不再重复跑推理。

## 2. 命令（终端，最稳）

```powershell
# 服务先跑起来
python -m service.main

# 另开一个窗口
python scripts\upload_with_kpts.py `
    --video common\demo_data\demo_faint.mp4 `
    --kpts  common\demo_data\demo_faint_kpts.jsonl `
    --device-id ELEV-2F-002 --location 2F --process
```

输出（截取）：

```
[1/3] 上传视频（延迟排队）demo_faint.mp4  1.18 MB
      HTTP 200  {"state": "awaiting_kpts", "upload_id": "b416…"}
[2/3] 补传关键点 demo_faint_kpts.jsonl  1.00 MB
      HTTP 202  {"state": "queued", "task_id": "b416…-1796727921878"}
[3/3] 等待处理 …
{"state": "done", "frames_done": 500, "alerts": {"produced": 2}}
```

看板里随即出现：画面源 `up_b416ae325bd4c0e6`（可播放、带骨架）、告警两条
`trapped(2)` → `faint(3)`。

## 3. 看板上操作（给评委看的那种）

1. 打开 `http://127.0.0.1:18080/`，点右上「上传视频」（或直接 `?upload=1` 打开弹窗）；
2. 选 `demo_faint.mp4`；**关键点文件**留空即可（内置素材自动配真值），换成自己的视频则走 YOLO；
3. 设备号和楼层都可留空（留空记为 `UPLOAD-AUTO`，不校验格式，只有 `ELEV-DEMO-001` 是演示保留号）、录制时间随便填个过去时刻 → 「上传并处理」；
4. 处理完，画面源下拉里出现 `up_…`，左侧告警卡片上直接是当时的现场帧，点一下跳到那一段画面；
5. 弹窗支持 `Esc` / 点遮罩 / 「关闭」三种退出方式。

## 4. 接口（两段式）

```http
POST /api/v1/upload/video
Content-Type: video/mp4
Content-Length: <字节数>
X-Upload-Device-Id: ELEV-2F-002
X-Upload-Start-Ts-Ms: 1796727921000
X-Upload-Location: 2F
X-Upload-Kpts-Follows: 1          ← 关键：这一段只落盘、不排队
→ 200 {"upload_id": "...", "state": "awaiting_kpts", "next": "/api/v1/upload/kpts/<id>"}

POST /api/v1/upload/kpts/<upload_id>
Content-Type: application/x-ndjson
<每行一帧 17 点，与 mp4 帧数一致>
→ 202 {"task_id": "...", "kpts_rows": 500, "state": "queued"}
```

不带 `X-Upload-Kpts-Follows` 时行为与以前完全一致（直接排队，走 YOLO）。

## 5. 告警升级（本次一并修掉）

原来只在「困人/倒地」的**上升沿**报一条：先报 `trapped(2)`，之后人晕倒（`faint(3)`）就不再报了。
现在同一段困人里**紧急度变高会再报一条**（降级/震荡不重复），所以演示时能看到：

```
告警 7  trapped(2)  2F  2 人   dwell=8s > 8s
告警 8  faint(3)    2F  2 人   dwell=14s > 8s, fall_prob=0.90 > 0.70
```

## 6. 换真实素材时

把 `--kpts` 去掉、看板上关键点文件留空即可，服务端自动用 YOLO 实推理；
`RT_POSE_MODEL` 可换更大权重（如 `yolo11s-pose.onnx`）。真实素材的验收口径见
`docs/DEPLOY.md` 与 README「真实视频」一节。