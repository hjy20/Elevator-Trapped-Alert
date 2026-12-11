/* =====================================================================
 * charts.js — 数据分析：告警趋势 / 事件统计 / 设备概况
 * 原生 canvas 手绘图表，不引入任何图表库。数据全部来自既有 REST 接口，
 * 不臆造指标；无数据时明确显示「暂无数据」，不编造漂亮曲线。
 * ===================================================================== */
(function () {
  "use strict";

  var REFRESH_MS = 5000;
  var $ = function (id) { return document.getElementById(id); };

  var COLORS = {
    grid: "#2b3846",
    axis: "#a8b6c5",
    bar: "#4cd07a",
    barHot: "#ff9a55",
    u0: "#9fb0c0", u1: "#e9c25c", u2: "#ff9a55", u3: "#ff7a7a"
  };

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

  function prep(canvas) {
    if (!canvas) return null;
    var dpr = window.devicePixelRatio || 1;
    var w = canvas.clientWidth || 600, h = 170;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx: ctx, w: w, h: h };
  }

  function empty(canvas, text) {
    var c = prep(canvas);
    if (!c) return;
    c.ctx.fillStyle = "#a8b6c5";
    c.ctx.font = '13px "Microsoft YaHei", sans-serif';
    c.ctx.textAlign = "center";
    c.ctx.fillText(text, c.w / 2, c.h / 2 + 4);
  }

  /* 告警趋势：过去 24 小时按小时分桶 */
  function drawTrend(alerts) {
    var canvas = $("trendChart");
    if (!canvas) return;
    if (!alerts || !alerts.length) { empty(canvas, "暂无告警数据"); return; }

    var c = prep(canvas);
    var ctx = c.ctx, w = c.w, h = c.h;
    var now = Date.now(), hour = 3600000;
    var buckets = [];
    for (var i = 23; i >= 0; i -= 1) {
      buckets.push({ start: now - i * hour, end: now - (i - 1) * hour, n: 0 });
    }
    alerts.forEach(function (a) {
      var ts = Number(a.ts) || 0;
      buckets.forEach(function (b) {
        if (ts >= b.start && ts < b.end) b.n += 1;
      });
    });
    var max = 1;
    buckets.forEach(function (b) { if (b.n > max) max = b.n; });

    var padL = 28, padR = 8, padT = 10, padB = 24;
    var plotW = w - padL - padR, plotH = h - padT - padB;
    var slot = plotW / buckets.length;
    var bw = Math.max(2, slot * 0.6);

    // 网格 + Y 轴刻度
    ctx.strokeStyle = COLORS.grid;
    ctx.lineWidth = 1;
    ctx.fillStyle = COLORS.axis;
    ctx.font = '11px Consolas, monospace';
    ctx.textAlign = "right";
    for (var g = 0; g <= 2; g += 1) {
      var gy = padT + plotH * (g / 2);
      ctx.beginPath(); ctx.moveTo(padL, gy + 0.5); ctx.lineTo(w - padR, gy + 0.5); ctx.stroke();
      ctx.fillText(String(Math.round(max * (1 - g / 2))), padL - 6, gy + 4);
    }

    // 柱体
    buckets.forEach(function (b, idx) {
      var bh = (b.n / max) * plotH;
      var x = padL + idx * slot + (slot - bw) / 2;
      var y = padT + plotH - bh;
      ctx.fillStyle = b.n >= max && b.n > 0 ? COLORS.barHot : COLORS.bar;
      ctx.fillRect(x, y, bw, bh);
      if (b.n > 0) {
        ctx.fillStyle = "#eef4fb";
        ctx.font = '10px Consolas, monospace';
        ctx.textAlign = "center";
        ctx.fillText(String(b.n), x + bw / 2, y - 3);
      }
    });

    // X 轴：每 4 小时标注
    ctx.fillStyle = COLORS.axis;
    ctx.font = '11px Consolas, monospace';
    ctx.textAlign = "center";
    buckets.forEach(function (b, idx) {
      if (idx % 4 === 0) {
        var label = new Date(b.start).getHours() + ":00";
        ctx.fillText(label, padL + idx * slot + slot / 2, h - 7);
      }
    });
  }

  /* 事件统计：按 event_type 计数，横向条形 */
  function drawEvents(alerts) {
    var canvas = $("eventChart");
    if (!canvas) return;
    if (!alerts || !alerts.length) { empty(canvas, "暂无事件数据"); return; }

    var c = prep(canvas);
    var ctx = c.ctx, w = c.w, h = c.h;
    var names = { normal: "正常", estop: "急停", trapped: "困人", pry: "扒门", faint: "倒地" };
    var colors = { normal: COLORS.u0, estop: COLORS.u1, trapped: COLORS.u2, pry: COLORS.u2, faint: COLORS.u3 };
    var order = ["faint", "trapped", "pry", "estop", "normal"];
    var counts = {};
    alerts.forEach(function (a) {
      var k = String(a.event_type || "unknown");
      counts[k] = (counts[k] || 0) + 1;
    });
    var rows = order.filter(function (k) { return counts[k]; }).map(function (k) {
      return { key: k, name: names[k] || k, n: counts[k], color: colors[k] || COLORS.u0 };
    });
    if (!rows.length) { empty(canvas, "暂无可统计事件"); return; }

    var max = 1;
    rows.forEach(function (r) { if (r.n > max) max = r.n; });
    var padL = 52, padR = 34, padT = 14, rowH = (h - padT - 6) / rows.length;

    rows.forEach(function (r, i) {
      var y = padT + i * rowH;
      var bh = Math.min(22, rowH * 0.55);
      ctx.fillStyle = COLORS.axis;
      ctx.font = '12px "Microsoft YaHei", sans-serif';
      ctx.textAlign = "left";
      ctx.fillText(r.name, 4, y + bh / 2 + 4);
      ctx.fillStyle = "#1d2833";
      ctx.fillRect(padL, y, w - padL - padR, bh);
      ctx.fillStyle = r.color;
      ctx.fillRect(padL, y, (r.n / max) * (w - padL - padR), bh);
      ctx.fillStyle = "#eef4fb";
      ctx.font = '12px Consolas, monospace';
      ctx.textAlign = "right";
      ctx.fillText(String(r.n), w - 6, y + bh / 2 + 4);
    });
  }

  /* 图例：用真实设备在线数填充，避免摆设 */
  function fillLegend(devices) {
    var box = $("chartLegend");
    if (!box || !devices) return;
    var items = devices.items || [];
    var online = items.filter(function (d) { return !!d.online; }).length;
    box.innerHTML =
      '<span><i style="background:#4cd07a"></i>设备在线 ' + online + '/' + items.length + '</span>' +
      '<span><i style="background:#ff9a55"></i>告警柱（近 24h）</span>' +
      '<span><i style="background:#ff7a7a"></i>倒地事件</span>' +
      '<span>数据来源：/api/v1/alerts 真实告警记录</span>';
  }

  function refresh() {
    return Promise.all([
      fetch("/api/v1/alerts?status=all&limit=500", { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      }),
      fetch("/api/v1/devices", { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
    ]).then(function (res) {
      var alerts = (res[0] && res[0].items) || [];
      drawTrend(alerts);
      drawEvents(alerts);
      fillLegend(res[1]);
    }).catch(function () {
      empty($("trendChart"), "数据加载失败");
      empty($("eventChart"), "数据加载失败");
    });
  }

  function init() {
    if (!$("trendChart") && !$("eventChart")) return;
    refresh();
    setInterval(refresh, 10000);
    window.addEventListener("resize", refresh);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
