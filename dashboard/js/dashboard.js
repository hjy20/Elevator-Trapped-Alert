/* =====================================================================
 * dashboard.js — AI 分析 / 设备管理 / 系统状态
 * 原生 JavaScript，无框架、无依赖。只增补看板右侧与下方的三块分析区，
 * 不触碰 index.html 里既有的告警轮询、上传与画面同步逻辑。
 *
 * AI 分析区的人数/倒地/贴门/拥挤：不在本文件里另拉接口，只消费
 * index.html 现场画面发布的 window.PRO_DASH_VISION（prodash:vision 事件）。
 * 这样「画面识别到几个人」与「AI 分析显示几个人」永远是同一份数据。
 * ===================================================================== */
(function () {
  "use strict";

  var POLL_MS = 3000;
  var $ = function (id) { return document.getElementById(id); };

  function fetchJSON(url) {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, 4000);
    return fetch(url, { signal: ctrl.signal, cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .finally(function () { clearTimeout(timer); });
  }

  function pct(v) {
    var n = Number(v);
    if (!isFinite(n)) return 0;
    return Math.max(0, Math.min(100, Math.round(n * 100)));
  }

  function num(v) {
    return v == null || !isFinite(Number(v)) ? null : Number(v);
  }

  /* 关键点来源人话（值域 yolo_live / sidecar / upload_cache，空=未标记）。
   * 回放件的骨架来自随件侧车或上传处理缓存，都不是 YOLO 实时检出——
   * 看板必须如实标注，避免把 sidecar 当成现场实推理。 */
  var KPTS_SRC_LABEL = {
    yolo_live: "YOLO 实时推理",
    sidecar: "随件侧车 · 非实时检出",
    upload_cache: "上传处理缓存 · 非实时检出"
  };

  function kptsSrcText(v) {
    if (!v || v.mode === "idle") return "—";
    var key = String(v.kpts_source || "");
    if (KPTS_SRC_LABEL[key]) return KPTS_SRC_LABEL[key];
    if (v.mode === "live") {
      return /pose/i.test(String(v.feature_mode || "")) ? KPTS_SRC_LABEL.yolo_live : "L0 无姿态";
    }
    return "来源未标记";
  }

  function aiSrcLineText(v) {
    return "数据来源：现场画面当前帧（/api/v1/camera/kpts）· 关键点来源：" +
      kptsSrcText(v) + " · IMU 传感器：未接入 · 暂无数据（当前为视觉单通道判定）";
  }

  function setAiScore(id, barId, text, ratio, hot, warm) {
    var el = $(id), bar = $(barId);
    if (el) el.textContent = text;
    if (bar) bar.style.width = (ratio == null ? 0 : pct(ratio)) + "%";
    var box = el && el.closest ? el.closest(".ai-score") : null;
    if (!box) return;
    box.classList.toggle("hot", !!hot);
    box.classList.toggle("warm", !!warm && !hot);
    box.classList.toggle("unknown", ratio == null);
  }

  /* ---------------- AI 分析：人数 / 倒地 / 贴门 / 拥挤 ----------------
   * 数据只取自现场画面发布的那一帧（window.PRO_DASH_VISION）：
   * 回放时是视频当前帧的 vision，实时模式是 /camera/live 快照。
   * 上一版直接读 /camera/live —— 回放时实时采集线程根本没在跑，
   * 于是画面已识别 2 人、AI 分析却是 0 人。现在两个区同源。
   * 字段缺失就显示「—」，不拿别的接口的 0 冒充现场数据。
   * ---------------------------------------------------------------- */
  var AI_STALE_MS = 6000;
  var AI_IDS = ["aiPersons", "aiFall", "aiDoor", "aiCrowd"];

  // ---- 人脸表情（上传件处理时抽样产出，按画面源取一次） ----
  var faceFor = "", faceBusy = false;

  function paintFace(payload) {
    var el = $("aiFace");
    if (!el) return;
    var s = payload && payload.available ? payload.summary : null;
    if (!s || !s.faces) {
      el.textContent = "面部表情：该画面没有人脸分析结果（仅上传件抽样分析）";
      return;
    }
    var counts = s.emotions || {};
    var keys = Object.keys(counts).slice(0, 3);
    var bits = keys.map(function (k) {
      return k + " " + Math.round(counts[k] * 100 / s.faces) + "%";
    });
    el.textContent = "面部表情：" + bits.join(" · ") +
      "（" + s.frames_with_face + " 帧检出人脸，仅供参考）";
  }

  function loadFace(sourceId) {
    if (!sourceId || faceBusy || faceFor === sourceId) return;
    faceBusy = true;
    faceFor = sourceId;
    fetch("/api/v1/camera/faces?source_id=" + encodeURIComponent(sourceId))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { paintFace(d); })
      .catch(function () { paintFace(null); })
      .then(function () { faceBusy = false; });
  }

  function aiEmpty(label) {
    var src = $("aiSrc");
    if (src) src.textContent = label || "等待画面数据";
    AI_IDS.forEach(function (id) {
      setAiScore(id, "aiBar" + id.slice(2), "—", null, false, false);
    });
    var verify = $("aiVerify");
    if (verify) {
      verify.innerHTML = "关键点质量：<b class=\"weak\">当前没有画面识别数据</b>" +
        " · 播放回放或切到「实时画面」后自动更新";
    }
    var face = $("aiFace");
    if (face) face.textContent = "面部表情：—";
    faceFor = "";
    var line = $("aiSrcLine");
    if (line) line.textContent = aiSrcLineText(null);
  }

  function paintAI(v) {
    if (!v || v.mode === "idle" || Date.now() - Number(v.ts || 0) > AI_STALE_MS) {
      aiEmpty(v && v.mode === "idle" && v.label ? v.label : "等待画面数据");
      return;
    }
    var persons = num(v.person_count);
    var fall = num(v.fall_prob);
    var door = num(v.door_approach);
    var crowded = num(v.crowded);
    var kp = num(v.keypoints);

    var src = $("aiSrc");
    if (src) {
      src.textContent = v.mode === "live"
        ? "实时摄像头" + (v.device_id ? " · " + v.device_id : "")
        : (v.label || "回放") + (v.source_id ? " · " + v.source_id : "");
    }
    var line = $("aiSrcLine");
    if (line) line.textContent = aiSrcLineText(v);
    if (v.mode !== "live") loadFace(v.source_id);

    // 人数条按「4 人」归一：2 人不该画成满格。
    setAiScore("aiPersons", "aiBarPersons", persons == null ? "—" : String(persons),
      persons == null ? null : Math.min(1, persons / 4),
      persons != null && persons >= 3, persons != null && persons >= 2);
    setAiScore("aiFall", "aiBarFall", fall == null ? "—" : fall.toFixed(2), fall,
      fall != null && fall >= 0.7, fall != null && fall >= 0.4);
    setAiScore("aiDoor", "aiBarDoor", door == null ? "—" : door.toFixed(2), door,
      door != null && door >= 0.7, door != null && door >= 0.4);
    setAiScore("aiCrowd", "aiBarCrowd", crowded == null ? "—" : crowded.toFixed(2), crowded,
      crowded != null && crowded >= 0.75, crowded != null && crowded >= 0.35);

    var parts = [];
    if (v.mode === "live") {
      var l0 = /heuristic/.test(String(v.feature_mode || ""));
      parts.push(l0
        ? "<b class=\"weak\">L0 档位（无姿态）</b> · 仅人数/门区滞留，不做动作识别"
        : "<b>姿态模型在线</b> · 倒地/贴门有视觉证据");
      if (v.door_roi === "unidentified") parts.push("门区未标定，贴门不参与判定");
    } else if (kp != null && kp > 0) {
      var ok = v.keypoints_ok !== false;
      parts.push("<b" + (ok ? "" : " class=\"weak\"") + ">" + kp + " 个关键点</b> · " +
        (ok ? "可作倒地/贴门姿态证据" : "低可信帧不参与高风险判定"));
      if (v.frame != null) parts.push("画面第 " + v.frame + " 帧");
    } else if (persons === 0) {
      parts.push("画面内未检测到人");
    } else {
      parts.push("<b class=\"weak\">本帧没有关键点</b> · 只统计人数");
    }
    if (v.mode !== "live" && fall == null && door == null && crowded == null) {
      parts.push("该画面未输出倒地/贴门/拥挤分数");
    }
    var verify = $("aiVerify");
    if (verify) verify.innerHTML = "关键点质量：" + parts.join(" · ");
  }

  function refreshAI() {
    paintAI(window.PRO_DASH_VISION);
    return Promise.resolve();
  }

  /* ---------------- 设备管理：多电梯切换 ---------------- */
  var lastDevices = [];
  var lastSources = [];

  // 点击电梯后真正驱动现场画面：找到该设备对应的画面源并触发既有切换逻辑。
  function switchToDevice(deviceId) {
    var sel = $("camSource");
    var candidates = lastSources.filter(function (s) { return String(s.device_id) === deviceId; });
    if (!sel || !candidates.length) {
      var msg = $("camMsg");
      if (msg) msg.textContent = "设备 " + deviceId + " 暂无可用画面源";
      return;
    }
    // 优先正常乘梯画面，否则取第一个可用源。
    var pick = candidates.filter(function (s) { return s.event_type === "normal"; })[0] || candidates[0];
    sel.value = pick.source_id;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function refreshDevices() {
    return Promise.all([
      fetchJSON("/api/v1/devices"),
      fetchJSON("/api/v1/alerts?status=active&limit=500"),
      fetchJSON("/api/v1/camera/sources")
    ]).then(function (res) {
      var devices = (res[0] && res[0].items) || [];
      var alerts = (res[1] && res[1].items) || [];
      lastSources = (res[2] && res[2].items) || [];
      lastDevices = devices;
      var box = $("deviceList");
      if (!box) return;
      if (!devices.length) {
        box.innerHTML = '<div class="empty">暂无设备心跳</div>';
        return;
      }
      var active = window.PRO_DASH_DEVICE || "";
      var html = devices.map(function (d) {
        var id = String(d.device_id || "");
        var online = !!d.online;
        var n = alerts.filter(function (a) { return String(a.device_id) === id; }).length;
        var cls = "dev-card" + (online ? " online" : " offline") + (id === active ? " active" : "");
        var loc = d.location ? " · " + String(d.location) : "";
        var seen = d.last_seen ? " · " + new Date(Number(d.last_seen)).toLocaleTimeString("zh-CN", { hour12: false }) : "";
        return '<div class="' + cls + '" data-device="' + id + '" role="button" tabindex="0">' +
          '<span class="dev-name">' + id + '</span>' +
          '<span class="dev-alerts">' + (n ? n + " 条告警" : "无告警") + loc + seen + '</span>' +
          '<span class="dev-status">' + (online ? "在线" : "离线") + '</span></div>';
      }).join("");
      box.innerHTML = html;

      Array.prototype.forEach.call(box.querySelectorAll(".dev-card"), function (card) {
        function pick() {
          var id = card.getAttribute("data-device");
          window.PRO_DASH_DEVICE = id;
          Array.prototype.forEach.call(box.querySelectorAll(".dev-card"), function (c) {
            c.classList.toggle("active", c === card);
          });
          switchToDevice(id);
          window.dispatchEvent(new CustomEvent("prodash:device", { detail: { device_id: id } }));
          var live = $("upLive");
          if (live) live.textContent = "已切换监控电梯 " + id;
        }
        card.addEventListener("click", pick);
        card.addEventListener("keydown", function (e) {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
        });
      });
    }).catch(function () {
      var box = $("deviceList");
      if (box) box.innerHTML = '<div class="empty">设备状态加载失败</div>';
    });
  }

  /* ---------------- 系统状态：模型 / 数据库 / 缓存 / 视频流 ---------------- */
  function setSys(key, level, text) {
    var grid = $("sysGrid");
    if (!grid) return;
    var item = grid.querySelector('[data-key="' + key + '"]');
    if (!item) return;
    item.classList.remove("ok", "warn");
    if (level) item.classList.add(level);
    var b = item.querySelector("b");
    if (b) b.textContent = text;
  }

  function refreshSystem() {
    return Promise.all([
      fetchJSON("/api/v1/health"),
      fetchJSON("/api/v1/camera/health"),
      fetchJSON("/api/v1/camera/live")
    ]).then(function (res) {
      var health = res[0] || {}, cam = res[1] || {}, live = res[2] || {};

      // 视觉模型：实时姿态档位 → 在线；L0 → 基础；演示源 → 回放。
      var poseOn = /pose/i.test(String(live.feature_mode || ""));
      setSys("model", poseOn ? "ok" : "warn",
        poseOn ? "姿态在线" : (live.enabled ? "L0 基础" : "演示回放"));

      // IMU：服务端目前没有 IMU 接入通道（侧车仅归档、不进判定），
      // 如实标「未接入 · 暂无数据」，不拿别的接口数值冒充传感器读数。
      setSys("imu", "warn", "未接入");

      setSys("db", health.db_mode === "rds" ? "ok" : "warn",
        health.db_mode === "rds" ? "RDS" : "SQLite 兜底");

      setSys("cache", health.cache_mode === "redis" ? "ok" : "warn",
        health.cache_mode === "redis" ? "Redis" : "内存兜底");

      var streamOK = !!live.enabled && !cam.degraded && !!cam.cv2;
      setSys("stream", streamOK ? "ok" : "warn",
        streamOK ? "实时 " + (live.fps_effective || 0).toFixed(0) + "fps" : "回放/降级");

      var detail = $("sysDetail");
      if (detail) {
        var parts = [
          "模型：" + (poseOn ? "YOLO-Pose 姿态推理" : (live.enabled ? "L0 人数/滞留" : "合成回放")),
          "关键点来源：" + kptsSrcText(window.PRO_DASH_VISION),
          "IMU：未接入 · 暂无数据",
          "数据库：" + (health.db_mode || "—"),
          "缓存：" + (health.cache_mode || "—"),
          "视频源：" + (cam.sources || 0) + " 路 · " + (cam.mode || "—"),
          "降级：" + (health.degraded || cam.degraded ? "是" : "否"),
          "数据来源：/api/v1/health · /api/v1/camera/*"
        ];
        detail.textContent = parts.join("　|　");
      }
    }).catch(function () {
      setSys("model", "warn", "离线");
      setSys("imu", "warn", "未接入");
      setSys("db", "warn", "离线");
      setSys("cache", "warn", "离线");
      setSys("stream", "warn", "离线");
    });
  }

  function refreshAll() {
    return Promise.all([refreshAI(), refreshDevices(), refreshSystem()]);
  }

  function init() {
    if (!$("aiPersons") && !$("deviceList") && !$("sysGrid")) return;
    // 现场画面每帧发布一次识别数据，事件驱动即时刷新 AI 分析区；
    // 定时器兜住「画面停了/数据过期」的情况。
    window.addEventListener("prodash:vision", function (e) { paintAI(e.detail); });
    refreshAll();
    setInterval(refreshAll, POLL_MS);
    // 既有代码切换设备时，同步高亮设备管理区。
    window.addEventListener("prodash:device-sync", function (e) {
      window.PRO_DASH_DEVICE = e.detail && e.detail.device_id;
      var box = $("deviceList");
      if (!box) return;
      Array.prototype.forEach.call(box.querySelectorAll(".dev-card"), function (c) {
        c.classList.toggle("active", c.getAttribute("data-device") === window.PRO_DASH_DEVICE);
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
