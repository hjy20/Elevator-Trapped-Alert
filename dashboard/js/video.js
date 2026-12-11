/* =====================================================================
 * video.js — 现场画面「识别状态」文字条
 * 检测框与人体关键点骨架由 index.html 既有的 camOverlay 绘制；
 * 本文件把「当前这一帧到底看到了什么」翻译成人话：人数、关键点、
 * 倒地/贴门分数、关键点可信度。
 *
 * 数据只有一份来源：index.html 在播放/实时循环里发布的
 * window.PRO_DASH_VISION（同一份数据也喂给下方 AI 分析区）。
 * 上一版自己拉 /camera/kpts 并取窗口末帧，还把 vision 里的
 * fall_prob/door_approach 当成顶层字段读，结果永远显示 fall=0.00、
 * 人数也和画面不同步。这里不再重复取数。
 * ===================================================================== */
(function () {
  "use strict";

  var STALE_MS = 6000;
  var $ = function (id) { return document.getElementById(id); };
  // 当前这一帧每个人的动作（index.html 的叠加层算好后派发过来）
  var lastActs = [];

  function actText() {
    if (!lastActs.length) return "";
    var counts = {};
    for (var i = 0; i < lastActs.length; i += 1) {
      var key = String(lastActs[i] || "");
      if (!key) continue;
      counts[key] = (counts[key] || 0) + 1;
    }
    var bits = [];
    for (var name in counts) {
      if (!Object.prototype.hasOwnProperty.call(counts, name)) continue;
      bits.push(counts[name] > 1 ? name + "×" + counts[name] : name);
    }
    return bits.join(" ");
  }

  function setStatus(text, level) {
    var b = $("camRecogState");
    if (!b) return;
    b.textContent = text;
    b.classList.remove("warn", "off");
    if (level) b.classList.add(level);
  }

  function setInfo(text) {
    var el = $("camRecogInfo");
    if (el) el.textContent = text;
  }

  function two(v) {
    return v == null || !isFinite(Number(v)) ? "—" : Number(v).toFixed(2);
  }

  // 关键点来源短标签（值域 yolo_live / sidecar / upload_cache，空=未标记）
  var KPTS_SRC_SHORT = {
    yolo_live: "实时推理",
    sidecar: "随件侧车(非实时)",
    upload_cache: "处理缓存(非实时)"
  };

  function srcShort(v) {
    var key = String((v && v.kpts_source) || "");
    if (KPTS_SRC_SHORT[key]) return KPTS_SRC_SHORT[key];
    if (v && v.mode === "live") return "L0 无姿态";
    return "未标记";
  }

  function render(v) {
    if (!v || v.mode === "idle") {
      setStatus("等待画面", "warn");
      setInfo(v && v.label ? v.label : "未播放画面");
      return;
    }
    if (Date.now() - Number(v.ts || 0) > STALE_MS) {
      setStatus("识别已停滞", "warn");
      setInfo("画面超过 " + Math.round(STALE_MS / 1000) + " 秒没有新识别数据");
      return;
    }

    var n = v.person_count == null ? null : Number(v.person_count);
    var kp = v.keypoints == null ? null : Number(v.keypoints);
    var fall = v.fall_prob == null ? null : Number(v.fall_prob);
    var door = v.door_approach == null ? null : Number(v.door_approach);

    var keypointsOK = v.keypoints_ok !== false && (n === 0 || kp == null || kp >= 5);
    if (v.mode === "live" && /heuristic/.test(String(v.feature_mode || ""))) {
      keypointsOK = false; // L0 档位没有姿态，不能拿它当倒地证据
    }

    if (!keypointsOK) setStatus("关键点低可信", "warn");
    else if (fall != null && fall >= 0.7) setStatus("倒地风险", "off");
    else if (door != null && door >= 0.7) setStatus("贴门异常", "warn");
    else if (n == null) setStatus("人数未知", "warn");
    else if (n === 0) setStatus("画面无人", "");
    else setStatus("已识别 " + n + " 人", "");

    var parts = [];
    parts.push(n == null ? "人数 —" : "人数 " + n);
    if (kp != null) parts.push("关键点 " + kp);
    var act = actText();
    if (act) parts.push("动作 " + act);
    parts.push("fall=" + two(fall));
    parts.push("door=" + two(door));
    parts.push("骨架来源 " + srcShort(v));
    if (v.mode === "live") {
      parts.push(v.feature_mode === "realtime_heuristic" ? "档位 L0" : "档位 L1");
    } else if (v.frame != null) {
      parts.push("第 " + v.frame + " 帧");
    }
    setInfo(parts.join(" · "));
  }

  function refresh() {
    render(window.PRO_DASH_VISION);
  }

  function init() {
    if (!$("camRecogState")) return;
    refresh();
    window.addEventListener("prodash:vision", function (e) { render(e.detail); });
    window.addEventListener("prodash:actions", function (e) {
      lastActs = (e.detail && e.detail.acts) || [];
      refresh();
    });
    // 画面停住时不会有新事件，靠定时器把「停滞」状态亮出来。
    setInterval(refresh, 2000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
