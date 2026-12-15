/* ============================================================
 * 梯安运营后台 · 正式脚本（六页）
 * 版式来源：已确认的浅色运营后台样片（ops_overview / ops_live）。
 *   · 运营总览：KPI + 告警趋势 + 待处置 + 设备运行
 *   · 视频回放：真实配额 / 上传记录 / 打开原上传面板
 *   · 实时监控：沿用原 camPanel（视频/判定链路不换）+ 实时判定 + 视觉信号
 *   · 告警中心：真实告警表 + 证据帧 + 判定依据 + 两步确认处置
 *   · 数据分析：真实告警聚合（趋势/构成/响应时长）
 *   · 设备与云端：真实设备表 + 云资源与环境
 * 所有数字来自真实接口；取不到显示「暂无 / —」，不编造。
 * ============================================================ */
(function () {
  "use strict";
  if (window.__OPS_SHELL__) return;
  window.__OPS_SHELL__ = true;

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var esc = function (t) {
    return String(t == null ? "" : t).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };
  var num = function (v) {
    if (v == null || v === "") return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  };
  var f2 = function (v) { return v == null ? "—" : Number(v).toFixed(2); };
  var pad = function (n) { return n < 10 ? "0" + n : "" + n; };
  var fmtHM = function (ts) {
    if (ts == null) return "—";
    var d = new Date(Number(ts));
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  };
  var fmtDT = function (d) {
    if (d == null || d === "") d = new Date();
    else if (!(d instanceof Date)) d = new Date(Number(d));
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
      " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  };
  var fmtDTShort = function (ts) {
    if (ts == null) return "—";
    var d = new Date(Number(ts));
    return pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  };
  var isToday = function (ts) {
    var d = new Date(Number(ts)), n = new Date();
    return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  };
  var fmtBytes = function (b) {
    var n = num(b);
    if (n == null) return "—";
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return (n / 1024).toFixed(1) + " KB";
    return n + " B";
  };
  var fmtDurSec = function (sec) {
    if (sec == null || !isFinite(sec)) return "—";
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return sec + " 秒";
    if (sec < 3600) return Math.floor(sec / 60) + " 分 " + (sec % 60) + " 秒";
    return Math.floor(sec / 3600) + " 小时 " + Math.floor(sec % 3600 / 60) + " 分";
  };

  function fetchJSON(url, opts) {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, 4000);
    var o = opts || {};
    o.signal = ctrl.signal;
    o.cache = "no-store";
    return fetch(url, o)
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .finally(function () { clearTimeout(timer); });
  }
  function safe(p) {
    return p.catch(function () { return null; });
  }

  var ICON = {
    grid: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/></svg>',
    cloudUp: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18a4.5 4.5 0 0 1-.9-8.9 5.5 5.5 0 0 1 10.8-1A4 4 0 0 1 17 18"/><path d="M12 12.5v6"/><path d="M9.5 15 12 12.5 14.5 15"/></svg>',
    monitor: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4.5" width="18" height="12.5" rx="2"/><path d="M9 20.5h6"/><path d="M12 17v3.5"/></svg>',
    bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9.5a6 6 0 0 1 12 0c0 5 2 6 2 6H4s2-1 2-6"/><path d="M10 19a2 2 0 0 0 4 0"/></svg>',
    chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v16h16"/><path d="M7 14l3.5-4 3 2.5L18 7"/></svg>',
    server: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/></svg>',
    menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/></svg>',
    camera: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8.5A1.5 1.5 0 0 1 5 7h2l1.5-2h7L17 7h2a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5v-9Z"/><circle cx="12" cy="13" r="3.5"/></svg>',
    alertT: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 21.5 20h-19L12 3.5Z"/><path d="M12 10v4"/><path d="M12 17h.01"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
    elevator: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="3.5" width="14" height="17" rx="2"/><path d="M12 3.5v17"/><path d="M8.4 9.5 9.8 8l1.4 1.5"/><path d="M15.6 14.5 14.2 16l-1.4-1.5"/></svg>',
    download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11"/><path d="M7.5 11 12 15.5 16.5 11"/><path d="M4.5 19.5h15"/></svg>',
    chevR: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5.5 15.5 12 9 18.5"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12.5 9.5 17.5 19.5 7"/></svg>',
    checkC: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M8.5 12.2l2.4 2.4 4.6-4.8"/></svg>',
    dash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 12h12"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><path d="M12 8h.01"/></svg>',
    play: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5.5 18 12 8 18.5V5.5Z"/></svg>',
    expand: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4H4v5"/><path d="M15 4h5v5"/><path d="M9 20H4v-5"/><path d="M15 20h5v-5"/></svg>',
    cpu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6.5" y="6.5" width="11" height="11" rx="2"/><path d="M9.5 6.5v-2M14.5 6.5v-2M9.5 19.5v-2M14.5 19.5v-2M6.5 9.5h-2M6.5 14.5h-2M19.5 9.5h-2M19.5 14.5h-2"/></svg>',
    uplink: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5"/><path d="M6.5 10.5 12 5l5.5 5.5"/></svg>',
    cloud: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18a4.5 4.5 0 0 1-.9-8.9 5.5 5.5 0 0 1 10.8-1A4 4 0 0 1 17 18H7Z"/></svg>',
    db: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="6" rx="7" ry="2.8"/><path d="M5 6v12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8V6"/><path d="M5 12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8"/></svg>',
    arrowR: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h13"/><path d="M13 6.5 18.5 12 13 17.5"/></svg>',
    shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 19.5 6v5.5c0 4.6-3.2 7.6-7.5 9-4.3-1.4-7.5-4.4-7.5-9V6L12 3.5Z"/></svg>',
    file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M13.5 3.5h-7a1.5 1.5 0 0 0-1.5 1.5v14a1.5 1.5 0 0 0 1.5 1.5h9a1.5 1.5 0 0 0 1.5-1.5V8L13.5 3.5Z"/><path d="M13.5 3.5V8H18"/><path d="M8.5 12.5h6M8.5 16h6"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 1 0-2.3 6.3"/><path d="M20 4.5V11h-6.5"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.5h15"/><path d="M9 6.5V4.8A1.3 1.3 0 0 1 10.3 3.5h3.4A1.3 1.3 0 0 1 15 4.8v1.7"/><path d="M6.5 6.5 7.4 19a1.5 1.5 0 0 0 1.5 1.4h6.2a1.5 1.5 0 0 0 1.5-1.4l.9-12.5"/><path d="M10 10.5v6M14 10.5v6"/></svg>',
    wifi: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 9a13 13 0 0 1 17 0"/><path d="M6.5 12.5a8.5 8.5 0 0 1 11 0"/><path d="M9.5 16a4 4 0 0 1 5 0"/><path d="M12 19.5h.01"/></svg>',
    layers: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 21 8l-9 4.5L3 8l9-4.5Z"/><path d="M4.5 12.5 12 16.25l7.5-3.75"/><path d="M4.5 16.5 12 20.25l7.5-3.75"/></svg>',
    sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="3.5"/><path d="M12 2.5v2M12 19.5v2M4.5 12h-2M21.5 12h-2M5.3 5.3 3.9 3.9M20.1 20.1l-1.4-1.4M18.7 5.3l1.4-1.4M3.9 20.1l1.4-1.4"/></svg>',
    moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 15.2A8.5 8.5 0 0 1 8.8 4a8.5 8.5 0 1 0 11.2 11.2Z"/></svg>'
  };

  var URG_LABEL = { 0: "正常", 1: "关注", 2: "告警", 3: "紧急" };
  var EVT_LABEL = { normal: "正常乘梯", estop: "电梯急停", trapped: "人员被困", pry: "扒门求助", faint: "有人倒地" };
  // 契约事件类型只有 trapped/pry；黑屏、卡门、扒门的细分标签写在 reason 里。
  function alertLabel(a) {
    var text = ((a && a.reason) || []).join(" ");
    if (/button_unreachable=true/.test(text)) {
      return /fall=true/.test(text) ? "倒地 · 够不到按钮" : "够不到紧急按钮";
    }
    if (/hand_stuck=true/.test(text)) {
      return /fall=true/.test(text) ? "倒地 · 手卡门" : "手卡门（手/腕夹在门缝）";
    }
    if (/door_forced_open=true/.test(text)) {
      var both = /hand_open_gesture=both/.test(text);
      var label = both ? "贴门双手扒门" : "贴门扒门";
      return (a && a.event_type) === "faint" ? "倒地 · " + label : label;
    }
    if (/blackout=true/.test(text)) return "画面黑屏";
    if (/door_stuck=true/.test(text)) return "卡门";
    if (/door_pry=true/.test(text)) return "扒门";
    return EVT_LABEL[(a && a.event_type) || ""] || (a && a.event_type) || "未知事件";
  }
  var KPTS_LABEL = {
    yolo_live: "YOLO 实时推理",
    sidecar: "随件侧车 · 非实时检出",
    upload_cache: "上传处理缓存 · 非实时检出"
  };
  var UP_ITEM_STATE = {
    received: "已接收", queued: "排队中", running: "处理中", extracted: "已抽帧",
    judged: "已判定", reported: "已生成报告", done: "完成", failed: "失败"
  };
  var UP_STATE_CLS = {
    received: "s-wait", queued: "s-wait", running: "s-run", extracted: "s-done",
    judged: "s-done", reported: "s-done", done: "s-done", failed: "s-fail"
  };
  var UP_VERDICT = { normal: "正常", trapped: "困人", faint: "有人倒地", pry: "扒门", estop: "急停" };
  var AL_STATUS_LABEL = { active: "待处置", acked: "已处置" };

  function readTheme() {
    try {
      return localStorage.getItem("elevator-ops-theme") === "light" ? "light" : "dark";
    } catch (e) {
      return "dark";
    }
  }

  var state = {
    page: "overview",
    theme: readTheme(),
    stats: null, alerts: [], devices: [], health: null, cam: null, camLive: null,
    upload: null, uploadErr: false, sources: [],
    vision: null, series: [], range: "today",
    liveBuilt: false, upBuilt: false, alBuilt: false, anBuilt: false, dvBuilt: false,
    sigTimer: null, lastJudgeAt: 0,
    selAlert: null, alFilter: "all", alQuery: "", alChecked: {},
    upDelArmed: {},
    anRange: "7d"
  };

  /* ---------- 外壳 ---------- */
  var NAV = [
    ["overview", "运营总览", ICON.grid],
    ["upload", "视频回放", ICON.cloudUp],
    ["live", "实时监控", ICON.monitor],
    ["alerts", "告警中心", ICON.bell],
    ["analytics", "数据分析", ICON.chart],
    ["devices", "设备与云端", ICON.server]
  ];
  var CRUMB = {
    overview: "运营总览", upload: "视频回放", live: "实时监控",
    alerts: "告警中心", analytics: "数据分析", devices: "设备与云端"
  };
  var PAGE_ID = {
    overview: "oPageOverview", upload: "oPageUpload", live: "oPageLive",
    alerts: "oPageAlerts", analytics: "oPageAnalytics", devices: "oPageDevices"
  };

  function buildShell() {
    var navHtml = NAV.map(function (n) {
      var badge = n[0] === "alerts" ? '<span class="o-nav-badge" id="oNavBadge" hidden>0</span>' : "";
      return '<button type="button" data-page="' + n[0] + '">' + n[2] + "<span>" + n[1] + "</span>" + badge + "</button>";
    }).join("");
    document.body.insertAdjacentHTML("afterbegin",
      '<div id="opsRoot" class="' + (state.theme === "dark" ? "theme-dark" : "") + '">' +
        '<aside class="o-side">' +
          '<div class="o-logo"><span class="o-logo-mark">' + ICON.elevator + "</span>" +
            '<div class="o-logo-text"><b>梯安</b><i>ELEVATOR GUARD</i></div></div>' +
          '<div class="o-menu-label">功能菜单</div>' +
          '<nav class="o-nav">' + navHtml + "</nav>" +
          '<div class="o-side-spacer"></div>' +
          '<div class="o-side-card" id="oSideCard">' +
            '<div class="o-sc-head"><i></i><span id="oSideTitle">系统自检中…</span></div>' +
            '<div class="o-sc-row"><span>设备在线</span><b id="oSideDev">—</b></div>' +
            '<div class="o-sc-row"><span>数据库</span><b id="oSideDb">—</b></div>' +
            '<div class="o-sc-row"><span>缓存</span><b id="oSideCache">—</b></div>' +
            '<div class="o-sc-foot" id="oSideFoot">最近检查 —</div>' +
          "</div>" +
          '<div class="o-ver">v1.0</div>' +
        "</aside>" +
        '<div class="o-main-wrap">' +
          '<header class="o-top">' +
            '<button type="button" class="o-burger" id="oBurger" aria-label="收起菜单">' + ICON.menu + "</button>" +
            '<div class="o-crumb"><span>运营中心</span><i>/</i><b id="oCrumbNow">运营总览</b></div>' +
            // 顶栏搜索框已移除：实时监控页改为摄像头权限入口（点击弹浏览器权限提示框）
            '<button type="button" class="o-btn o-cam-perm" id="oCamPermBtn" hidden>' + ICON.camera +
              '<span id="oCamPermText">开启摄像头权限</span></button>' +
            '<div class="o-top-right">' +
              '<span class="o-clock" id="oClock">—</span>' +
              '<button type="button" class="o-bell" id="oThemeTop" aria-label="切换界面明暗"></button>' +
              '<button type="button" class="o-bell" id="oBell" aria-label="通知"><span hidden></span>' + ICON.bell + "<i id=\"oBellDot\" hidden></i></button>" +
              '<button type="button" class="o-logout" id="oLogout" aria-label="退出登录">退出</button>' +
              '<div class="o-user"><span class="o-ava">R</span><div><b>root</b><small>管理员</small></div></div>' +
            "</div>" +
          "</header>" +
          '<main class="o-main">' +
            '<section id="oPageOverview" class="o-page"></section>' +
            '<section id="oPageUpload" class="o-page" hidden></section>' +
            '<section id="oPageLive" class="o-page" hidden></section>' +
            '<section id="oPageAlerts" class="o-page" hidden></section>' +
            '<section id="oPageAnalytics" class="o-page" hidden></section>' +
            '<section id="oPageDevices" class="o-page" hidden></section>' +
          "</main>" +
        "</div>" +
      "</div>" +
      '<div id="oToast" role="status" aria-live="polite"></div>'
    );
    // 上传弹窗挂在 body 下（不在 #opsRoot 内），用 body 上的主题类把弹窗也带上深色。
    document.body.classList.toggle("theme-dark", state.theme === "dark");
    renderOverviewSkeleton();
    syncThemeToggle();
    bindShell();
  }

  function renderOverviewSkeleton() {
    $("#oPageOverview").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>运营总览</h1><p>今日告警与设备运行概况 · 数据更新于 <span id=\"oOvUpdated\">—</span></p></div>" +
        '<div class="o-page-actions">' +
          '<button type="button" class="o-btn" id="oThemeToggle" aria-pressed="false" title="切换界面明暗"></button>' +
          '<button type="button" class="o-btn" id="oExport">' + ICON.download + "导出日报</button>" +
          '<button type="button" class="o-btn primary" id="oGoAlerts">查看告警' + ICON.chevR + "</button>" +
        "</div>" +
      "</div>" +
      '<div class="o-kpis">' +
        kpiHtml("oKToday", "今日告警", "blue", ICON.bell) +
        kpiHtml("oKPending", "待处置告警", "red", ICON.alertT) +
        kpiHtml("oKAck", "平均响应时长", "amber", ICON.clock) +
        kpiHtml("oKDev", "在线电梯", "green", ICON.elevator) +
      "</div>" +
      '<div class="o-ov-grid">' +
        '<section class="o-card o-trend">' +
          '<div class="o-card-head"><div><h2>告警趋势</h2><p id="oTrendSub">最近 24 小时 · 每小时告警量</p></div>' +
            '<div class="o-head-right"><span class="o-trend-legend"><span><i></i>告警量</span></span>' +
            '<span class="o-seg" id="oTrendSeg"><b data-range="today" class="on">今日</b><b data-range="7d">近 7 天</b></span></div>' +
          "</div>" +
          '<div class="o-trend-body" id="oTrendBox"></div>' +
          '<div class="o-trend-foot"><span>峰值 <b id="oTrendPeak">—</b></span><span class="o-grow"></span><span id="oTrendSum">—</span></div>' +
        "</section>" +
        '<section class="o-card o-pending">' +
          '<div class="o-card-head"><div><h2>待处置告警<span class="o-pend-count zero" id="oPendCount">0</span></h2><p>按紧急度排序 · 最近 24 小时记录</p></div>' +
            '<div class="o-head-right"><button type="button" class="o-link" id="oPendAll">全部告警' + ICON.chevR + "</button></div>" +
          "</div>" +
          '<div id="oPendList"></div>' +
          '<div class="o-progress">' +
            '<div class="o-pg-head"><span>今日处置进度</span><b id="oPgNum">—</b></div>' +
            '<div class="o-bar"><i id="oPgBar" style="width:0%"></i></div>' +
            '<div class="o-pg-foot"><span>平均响应 <b id="oPgAck">—</b></span><span>已处置 <b id="oPgDone">—</b></span></div>' +
          "</div>" +
        "</section>" +
        '<section class="o-card o-devices">' +
          '<div class="o-card-head"><div><h2>设备运行状态</h2><p id="oDevSub">全部电梯设备 · 共 — 台</p></div>' +
            '<div class="o-head-right"><button type="button" class="o-link" id="oDevAll">查看设备' + ICON.chevR + "</button></div>" +
          "</div>" +
          '<div class="o-dev-body">' +
            '<div class="o-dev-big"><div class="o-dev-label">在线电梯</div>' +
              '<div class="o-dev-value"><span id="oDevOn">—</span><small> / <span id="oDevAllN">—</span> 台</small></div>' +
              '<div class="o-bar"><i id="oDevBar" style="width:0%"></i></div>' +
              '<div class="o-dev-note">实时画面在线</div>' +
            "</div>" +
            '<div class="o-dev-list" id="oDevList"></div>' +
          "</div>" +
          '<div class="o-dev-strip" id="oDevStrip" hidden></div>' +
        "</section>" +
      "</div>";
  }

  function kpiHtml(id, label, tone, icon) {
    return '<article class="o-card o-kpi" id="' + id + '">' +
      '<div class="o-kpi-icon ' + tone + '">' + icon + "</div>" +
      '<div class="o-kpi-label">' + label + "</div>" +
      '<div class="o-kpi-value" id="' + id + 'V">–</div>' +
      '<div class="o-kpi-foot" id="' + id + 'F">—</div>' +
    "</article>";
  }

  function syncThemeToggle() {
    var dark = state.theme === "dark";
    var btn = $("#oThemeToggle");
    if (btn) {
      btn.innerHTML = (dark ? ICON.sun : ICON.moon) + (dark ? "浅色模式" : "深色模式");
      btn.setAttribute("aria-pressed", dark ? "true" : "false");
    }
    var top = $("#oThemeTop");
    if (top) {
      top.innerHTML = dark ? ICON.sun : ICON.moon;
      top.setAttribute("aria-label", dark ? "切换到浅色模式" : "切换到深色模式");
      top.title = dark ? "切换到浅色模式" : "切换到深色模式";
    }
  }

  function toggleTheme() {
    state.theme = state.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("elevator-ops-theme", state.theme); } catch (e) { /* 隐私模式下仅本次生效 */ }
    $("#opsRoot").classList.toggle("theme-dark", state.theme === "dark");
    document.body.classList.toggle("theme-dark", state.theme === "dark");
    syncThemeToggle();
  }

  function bindShell() {
    $("#oThemeToggle").addEventListener("click", toggleTheme);
    $("#oThemeTop").addEventListener("click", toggleTheme);
    $("#oLogout").addEventListener("click", function () {
      if (window.__OPS_AUTH__ && typeof window.__OPS_AUTH__.logout === "function") {
        window.__OPS_AUTH__.logout();
      } else {
        window.location.reload();
      }
    });
    $$(".o-nav button").forEach(function (btn) {
      btn.addEventListener("click", function () { go(btn.getAttribute("data-page")); });
    });
    $("#oGoAlerts").addEventListener("click", function () { go("alerts"); });
    $("#oPendAll").addEventListener("click", function () { go("alerts"); });
    $("#oDevAll").addEventListener("click", function () { go("devices"); });
    $("#oExport").addEventListener("click", exportAlertsCsv);
    $("#oTrendSeg").addEventListener("click", function (e) {
      var b = e.target.closest("b[data-range]");
      if (!b) return;
      state.range = b.getAttribute("data-range");
      $$("#oTrendSeg b").forEach(function (x) { x.classList.toggle("on", x === b); });
      $("#oTrendSub").textContent = state.range === "today" ? "最近 24 小时 · 每小时告警量" : "最近 7 天 · 每天告警量";
      renderTrend();
    });
    $("#oBurger").addEventListener("click", function () {
      document.getElementById("opsRoot").classList.toggle("side-off");
      var off = document.getElementById("opsRoot").classList.contains("side-off");
      document.querySelector(".o-side").style.display = off ? "none" : "";
    });
    $("#oBell").addEventListener("click", function () {
      toast("演示环境未配置通知通道 · 通知中心暂无数据");
    });
    $("#oCamPermBtn").addEventListener("click", requestCamPermission);
    window.addEventListener("resize", function () {
      renderTrend();
      drawSignal();
      if (state.page === "analytics" && state.anBuilt) renderAnalytics();
    });
  }

  function toast(text) {
    var el = $("#oToast");
    if (!el) return;
    el.textContent = text;
    el.classList.add("show");
    clearTimeout(el.__t);
    el.__t = setTimeout(function () { el.classList.remove("show"); }, 2200);
  }

  /* ---------- 摄像头权限（实时监控页顶栏入口） ---------- */
  function camPermLabel(perm) {
    if (perm === "granted") return "摄像头已授权";
    if (perm === "denied") return "权限被拒 · 点击重试";
    return "开启摄像头权限";
  }

  function paintCamPerm(perm) {
    var btn = $("#oCamPermBtn");
    var txt = $("#oCamPermText");
    if (txt) txt.textContent = camPermLabel(perm);
    if (btn) btn.classList.toggle("granted", perm === "granted");
  }

  // 进实时页时读一次浏览器权限状态；权限变化（用户在站点设置里改）同步刷新按钮。
  function syncCamPermState() {
    paintCamPerm(state.camPerm);
    if (!(navigator.permissions && navigator.permissions.query)) return;
    navigator.permissions.query({ name: "camera" }).then(function (p) {
      state.camPerm = p.state;
      paintCamPerm(p.state);
      p.onchange = function () {
        state.camPerm = p.state;
        paintCamPerm(p.state);
      };
    }).catch(function () { /* 个别浏览器不支持 camera 查询，保持按钮默认文案 */ });
  }

  // 点击 → getUserMedia 触发浏览器原生权限提示框；授权即开启权限。
  // 画面采集在服务端进行，这里拿到授权后立即释放浏览器侧的流，只保留权限状态。
  function requestCamPermission() {
    var btn = $("#oCamPermBtn");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("当前环境不支持摄像头权限申请（需 localhost 或 HTTPS 访问）");
      return;
    }
    if (btn) btn.disabled = true;
    navigator.mediaDevices.getUserMedia({ video: true }).then(function (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      state.camPerm = "granted";
      paintCamPerm("granted");
      toast("摄像头权限已开启");
      refreshAll();
    }).catch(function (err) {
      var name = (err && err.name) || "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        state.camPerm = "denied";
        paintCamPerm("denied");
        toast("摄像头权限被拒绝：请在浏览器地址栏左侧的站点设置里允许摄像头，然后重试");
      } else if (name === "NotFoundError" || name === "OverconstrainedError") {
        toast("未检测到可用摄像头设备，请连接摄像头后重试");
      } else {
        toast("摄像头权限申请失败：" + (name || "未知错误"));
      }
    }).then(function () {
      if (btn) btn.disabled = false;
    });
  }

  // 上传面板沿用 index.html 里的原生实现，这里只负责把它打开。
  function openUploadPanel() {
    var panel = document.getElementById("uploadPanel");
    if (!panel) { toast("上传面板未加载"); return; }
    if (panel.hidden) {
      if (typeof window.openUpload === "function") window.openUpload();
      else { panel.hidden = false; document.body.classList.add("modal-open"); }
    }
  }

  function armConfirm(btn, done) {
    if (btn.__armed) {
      clearTimeout(btn.__t);
      btn.__armed = false;
      if (btn.__oldText != null) btn.textContent = btn.__oldText;
      done();
      return;
    }
    btn.__armed = true;
    var old = btn.textContent;
    btn.__oldText = old;
    btn.textContent = "再点一次确认";
    btn.__t = setTimeout(function () {
      btn.__armed = false;
      btn.textContent = old;
    }, 3000);
  }

  /* ---------- 切页 ---------- */
  function go(page) {
    state.page = page;
    // 深色主题对所有页面生效；浅色主题保持原样。
    $("#opsRoot").classList.toggle("theme-dark", state.theme === "dark");
    $$(".o-nav button").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-page") === page);
    });
    $("#oCrumbNow").textContent = CRUMB[page] || page;
    // 摄像头权限入口只在实时监控页出现
    var permBtn = $("#oCamPermBtn");
    if (permBtn) permBtn.hidden = page !== "live";
    if (page === "live") syncCamPermState();
    Object.keys(PAGE_ID).forEach(function (k) {
      var el = document.getElementById(PAGE_ID[k]);
      if (el) el.hidden = k !== page;
    });
    if (page === "live") {
      buildLivePage();
      moveCamPanel();
      syncWorkspacePage("live");
      startSignalLoop();
      renderJudge(state.vision);
    } else if (page === "upload") {
      // 回放页复用同一套画面 / 判定组件，只是强制回放模式
      buildLivePage();
      ensureUploadPage();
      moveCamPanel();
      syncWorkspacePage("playback");
      startSignalLoop();
      renderJudge(state.vision);
      renderUpload();
    } else if (page === "alerts") {
      ensureAlertsPage();
      renderAlertsPage();
    } else if (page === "analytics") {
      ensureAnalyticsPage();
      renderAnalytics();
    } else if (page === "devices") {
      ensureDevicesPage();
      renderDevicesPage();
    } else {
      renderTrend();
    }
    if (page !== "live" && page !== "upload" && typeof window.setMediaPage === "function") {
      window.setMediaPage("idle");
    }
    $(".o-main").scrollTop = 0;
  }

  /* ---------- CSV 导出 ---------- */
  function downloadCsv(name, head, rows) {
    var csv = "\ufeff" + [head].concat(rows).map(function (r) {
      return r.map(function (x) { return '"' + String(x == null ? "" : x).replace(/"/g, '""') + '"'; }).join(",");
    }).join("\n");
    var url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    var link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }

  function exportAlertsCsv() {
    try {
      var head = ["id", "时间", "设备", "楼层", "事件", "紧急度", "状态"];
      var rows = state.alerts.slice().sort(function (a, b) { return a.id - b.id; }).map(function (a) {
        return [a.id, fmtDT(new Date(Number(a.ts))), a.device_id, a.location || "",
          alertLabel(a), URG_LABEL[a.urgency] || a.urgency, a.status];
      });
      downloadCsv("告警明细.csv", head, rows);
      toast("已导出告警明细 CSV（真实接口数据 " + rows.length + " 条）");
    } catch (e) {
      toast("导出失败：" + e.message);
    }
  }

  /* ---------- 实时监控页 ---------- */
  function buildLivePage() {
    if (state.liveBuilt) return;
    state.liveBuilt = true;
    $("#oPageLive").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>实时监控</h1><p>仅接入本机摄像头 · 画面与判定同源（PRO_DASH_VISION）</p></div>" +
        '<div class="o-page-actions">' +
          '<span class="o-live-pill off" id="oLivePill"><i></i><span id="oLivePillText">等待画面</span></span>' +
          '<button type="button" class="o-btn o-icon-only" id="oExpandBtn" aria-label="放大查看">' + ICON.expand + "</button>" +
        "</div>" +
      "</div>" +
      '<div id="oLiveWorkspaceSlot">' +
      '<div class="o-live-grid" id="oMediaWorkspace">' +
        '<div class="o-media-slot" id="oMediaSlot"></div>' +
        '<section class="o-card o-judge">' +
          '<div class="o-card-head"><div><h2 id="oJudgeTitle">实时判定</h2><p id="oJudgeSub">本地摄像头 · 视觉单通道判定</p></div>' +
            '<div class="o-head-right"><span class="o-jchip u0" id="oJChip">待机</span></div>' +
          "</div>" +
          '<div class="o-judge-body">' +
            '<div class="o-judge-top"><div><div class="o-jtitle" id="oJTitle">等待画面</div>' +
              '<div class="o-jmeta" id="oJMeta">—</div></div></div>' +
            '<div class="o-jmetrics">' +
              '<div><span>人数</span><b id="oJMP">—</b></div>' +
              '<div><span>倒地概率</span><b id="oJMF">—</b></div>' +
              '<div><span>贴门程度</span><b id="oJMD">—</b></div>' +
              '<div><span>拥挤度</span><b id="oJMC">—</b></div>' +
            "</div>" +
            '<div class="o-judge-sec-title">判定依据</div>' +
            '<div class="o-jreasons" id="oJReasons"></div>' +
            '<div class="o-jadvice" id="oJAdvice">' + ICON.info + "<span>—</span></div>" +
            '<div class="o-jnotice">' + ICON.bell + '<span>通知记录：演示环境未配置通知通道（送达 0 条，不发送真实通知）</span></div>' +
            '<div class="o-jactions" id="oJudgeActions">' +
              '<button type="button" class="o-btn primary" id="oAckBtn">' + ICON.check + "确认处置</button>" +
            "</div>" +
            '<div class="o-jmsg" id="oJMsg"></div>' +
            '<div class="o-jfoot" id="oJFoot">数据源：现场画面当前帧 · 骨架来源 —</div>' +
          "</div>" +
        "</section>" +
        '<section class="o-card o-signal">' +
          '<div class="o-card-head"><div><h2>视觉信号 · 本页采样</h2><p>来自现场画面当前帧（PRO_DASH_VISION）· 非历史存储</p></div>' +
            '<div class="o-head-right"><span class="o-sig-chip calm" id="oSigChip">FALL —</span></div>' +
          "</div>" +
          '<div class="o-sig-body">' +
            '<div class="o-sig-legend"><s style="display:inline-flex;align-items:center;gap:5px"><i style="background:#e5484d"></i>倒地</s>' +
              '<s style="display:inline-flex;align-items:center;gap:5px"><i style="background:#d97706"></i>贴门</s>' +
              '<s style="display:inline-flex;align-items:center;gap:5px"><i style="background:#64748b"></i>拥挤</s>' +
              '<span style="margin-left:auto" id="oSigCount">0 点</span></div>' +
            '<canvas id="oSigCanvas" class="o-sig-canvas"></canvas>' +
          "</div>" +
        "</section>" +
      "</div>" +
      "</div>";

    $("#oExpandBtn").addEventListener("click", function () {
      var big = document.getElementById("camBigBtn");
      if (big) big.click();
    });
    $("#oAckBtn").addEventListener("click", function () {
      var btn = $("#oAckBtn");
      armConfirm(btn, onJudgeAck);
    });
  }

  function moveCamPanel() {
    var cam = document.getElementById("camPanel");
    var slot = $("#oMediaSlot");
    if (!cam || !slot || cam.parentElement === slot) return;
    cam.classList.add("ops-cam");
    slot.appendChild(cam);
    var media = cam.querySelector(".cam-media");
    if (media && !cam.querySelector(".o-live-stats")) {
      media.insertAdjacentHTML("afterend",
        '<div class="o-live-stats">' +
          '<div><span>当前人数</span><b id="oStP">—</b></div>' +
          '<div><span>倒地概率</span><b id="oStF">—</b></div>' +
          '<div><span>贴门程度</span><b id="oStD">—</b></div>' +
          '<div><span>拥挤度</span><b id="oStC">—</b></div>' +
        "</div>");
    }
  }

  // 同一套「画面 + 判定 + 信号」组件在实时监控与视频回放两页之间搬移。
  function moveWorkspace(targetId) {
    var ws = document.getElementById("oMediaWorkspace");
    var slot = document.getElementById(targetId);
    if (ws && slot && ws.parentElement !== slot) slot.appendChild(ws);
  }

  function syncWorkspacePage(page) {
    var playback = page === "playback";
    // 切页即换信号源：清掉上一页的采样，避免实时/回放数据串页。
    state.vision = null;
    state.series = [];
    moveWorkspace(playback ? "oPlaybackWorkspaceSlot" : "oLiveWorkspaceSlot");
    var ws = document.getElementById("oMediaWorkspace");
    if (!ws) return;
    ws.classList.toggle("is-playback", playback);
    var cam = document.getElementById("camPanel");
    if (cam) cam.classList.toggle("is-replay", playback);

    var title = document.getElementById("oJudgeTitle");
    var sub = document.getElementById("oJudgeSub");
    if (title) title.textContent = playback ? "回放判定" : "实时判定";
    if (sub) sub.textContent = playback ? "上传视频逐帧判定 · 非实时" : "本地摄像头 · 视觉单通道判定";
    var actions = document.getElementById("oJudgeActions");
    if (actions) actions.hidden = playback;

    // 实时页：不显示上传源下拉、回放/播放控件；回放页：反向。
    var sel = document.getElementById("camSource");
    if (sel) {
      sel.hidden = !playback || sel.options.length <= 1;
      var autoOpt = sel.querySelector('option[value="auto"]');
      if (autoOpt) autoOpt.hidden = playback;
    }
    var modeBtn = document.getElementById("camModeBtn");
    if (modeBtn) modeBtn.hidden = true;
    var doorBtn = document.getElementById("doorBtn");
    if (doorBtn) doorBtn.hidden = playback;
    var doorResetBtn = document.getElementById("doorResetBtn");
    if (doorResetBtn) doorResetBtn.hidden = playback;
    var buttonBtn = document.getElementById("buttonBtn");
    if (buttonBtn) buttonBtn.hidden = playback;
    ["camPlay", "camRetry", "camTime"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.hidden = !playback;
    });

    if (typeof window.setMediaPage === "function") {
      window.setMediaPage(playback ? "playback" : "live");
    }
  }

  function kptsSrcLabel(v) {
    if (!v) return "—";
    var key = String(v.kpts_source || "");
    if (KPTS_LABEL[key]) return KPTS_LABEL[key];
    if (v.mode === "live") {
      return /pose/i.test(String(v.feature_mode || "")) ? KPTS_LABEL.yolo_live : "L0 档位 · 无姿态";
    }
    return "来源未标记";
  }

  function onJudgeAck() {
    var active = state.alerts.filter(function (a) { return a.status === "active"; });
    if (!active.length) {
      $("#oJMsg").textContent = "当前无待处置告警 · 演示提示";
      return;
    }
    var a = active[0];
    fetchJSON("/api/v1/alerts/" + a.id + "/ack", { method: "POST" }).then(function () {
      $("#oJMsg").textContent = "已确认处置告警 #" + a.id;
      refreshAll();
    }).catch(function () {
      $("#oJMsg").textContent = "处置请求失败（接口异常或已被处置）";
    });
  }

  function reasonRow(level, text) {
    var icon = level === "ok" ? '<span class="ok">' + ICON.checkC + "</span>"
      : level === "warn" ? '<span class="warn">' + ICON.alertT + "</span>"
      : '<span class="na">' + ICON.dash + "</span>";
    return '<div class="o-jreason">' + icon + "<span>" + text + "</span></div>";
  }

  function renderJudge(v) {
    if (!$("#oJTitle")) return;
    var now = Date.now();
    if (now - state.lastJudgeAt < 150 && (state.page === "live" || state.page === "upload")) return;
    state.lastJudgeAt = now;

    var pid = $("#oLivePill"), ptxt = $("#oLivePillText");
    var liveMode = v && v.mode === "live";
    if (pid) {
      if (!v || !v.mode || v.mode === "idle") {
        pid.className = "o-live-pill off";
        ptxt.textContent = state.page === "live" ? "摄像头未连接" : "等待画面";
      } else {
        pid.className = "o-live-pill " + (liveMode ? "on" : "off");
        ptxt.textContent = liveMode ? "直播中" : "回放中";
      }
    }

    var persons = v ? num(v.person_count) : null;
    var fall = v ? num(v.fall_prob) : null;
    var door = v ? num(v.door_approach) : null;
    var crowd = v ? num(v.crowded) : null;
    var kp = v ? num(v.keypoints) : null;

    var title = "等待画面", chip = "待机", chipCls = "u0";
    if (v && v.mode && v.mode !== "idle") {
      if (fall != null && fall >= 0.7) { title = "倒地风险"; chip = "紧急 · U3"; chipCls = "u3"; }
      else if (v.blackout) { title = "画面持续黑屏"; chip = "告警 · U2"; chipCls = "u2"; }
      else if (v.button_unreachable) { title = "够不到紧急按钮"; chip = "告警 · U2"; chipCls = "u2"; }
      else if (v.door_forced_open) {
        title = v.hand_open_both ? "双手扒门" : "贴门扒门";
        chip = "告警 · U2"; chipCls = "u2";
      }
      else if (v.door_stuck) { title = "卡门异常"; chip = "告警 · U2"; chipCls = "u2"; }
      else if (v.door_pry) {
        title = "手部贴近门缝 · 未构成贴门扒门"; chip = "观察 · U1"; chipCls = "u1";
      }
      else if (door != null && door >= 0.8) {
        title = "持续贴门 · 未检测到扒门动作"; chip = "观察 · U1"; chipCls = "u1";
      }
      else if (persons === 0) { title = "画面无人"; chip = "关注 · U1"; chipCls = "u1"; }
      else if (persons != null) { title = "已识别 " + persons + " 人"; chip = "正常"; chipCls = "u0"; }
    }
    $("#oJTitle").textContent = title;
    $("#oJChip").textContent = chip;
    $("#oJChip").className = "o-jchip " + chipCls;
    $("#oJMeta").textContent = v && v.mode
      ? (v.mode === "live" ? "实时摄像头" : (v.label || "回放画面")) +
        (v.source_id ? " · " + v.source_id : "") +
        (v.frame != null ? " · 第 " + v.frame + " 帧" : "")
      : "等待现场画面数据";

    var setM = function (id, val, hotIf, warmIf, unit) {
      var el = $(id);
      if (!el) return;
      el.textContent = val;
      el.className = hotIf ? "hot" : warmIf ? "warm" : "";
      if (unit) el.insertAdjacentHTML("beforeend", " <small>" + unit + "</small>");
    };
    setM("#oJMP", persons == null ? "—" : persons, false, false, "人");
    setM("#oJMF", f2(fall), fall != null && fall >= 0.7, fall != null && fall >= 0.4);
    setM("#oJMD", f2(door), false, door != null && door >= 0.4);
    setM("#oJMC", f2(crowd), crowd != null && crowd >= 0.75, crowd != null && crowd >= 0.35);

    var rs = [];
    if (fall != null) {
      rs.push(fall >= 0.7
        ? reasonRow("warn", "<b>倒地概率 " + f2(fall) + " ≥ 0.70</b>（视觉阈值，触发提示）")
        : reasonRow("ok", "倒地概率 " + f2(fall) + " &lt; 0.70 阈值"));
    }
    if (kp != null) {
      var kpOk = v.keypoints_ok !== false && (persons === 0 || kp >= 5);
      rs.push(kpOk
        ? reasonRow("ok", "关键点 <b>" + kp + " 个</b> · 可作倒地/贴门姿态证据")
        : reasonRow("warn", "关键点 " + kp + " 个 · 低可信，不参与高风险判定"));
    } else if (v && v.mode) {
      rs.push(reasonRow("na", "本帧无关键点 · 仅统计人数"));
    }
    if (v && v.mode === "live" && v.blackout) {
      rs.push(reasonRow("warn", "画面持续黑屏 <b>" +
        (v.blackout_sec == null ? "—" : Number(v.blackout_sec).toFixed(1) + "s") +
        "</b> · 黑屏前 1.5s 内仍有人员"));
    }
    if (v && v.mode === "live" && v.door_stuck) {
      rs.push(reasonRow("warn", "人体框持续压在门区 · <b>判定卡门</b>"));
    }
    if (v && v.mode === "live" && v.door_forced_open) {
      rs.push(reasonRow("warn", (v.hand_open_both
        ? "持续贴门 ≥0.80 + <b>双手向左右两侧撑开</b>"
        : "持续贴门 ≥0.80 + 手从门缝向外拉开") + " · <b>判定扒门</b>"));
    }
    if (v && v.mode === "live" && v.door_pry) {
      rs.push(reasonRow("na", "腕部贴近门缝（仅辅助证据，不单独报警）"));
    }
    if (v && v.mode === "live") {
      if (v.button_unreachable) {
        rs.push(reasonRow("warn", "紧急按钮：<b>够不到</b>" +
          (v.button_fall ? "（倒地）" : "（高度/距离超出可达范围）")));
      } else if (v.button_box) {
        rs.push(reasonRow("ok", "紧急按钮：已识别 · 当前可够到"));
      } else {
        rs.push(reasonRow("na", "紧急按钮：未标定/未识别 · 不参与判定（可点「标定按钮」）"));
      }
    }
    rs.push(reasonRow("na", "骨架来源：<b>" + esc(kptsSrcLabel(v)) + "</b>"));
    rs.push(reasonRow("na", "IMU 急停信号：<b>未接入 · 暂无数据</b>（视觉单通道判定）"));
    if (v && v.mode === "live" && v.door_roi === "unidentified") {
      rs.push(reasonRow("na", "门区未标定 · 贴门不参与判定（可点「标定门区」或「重新识别」）"));
    } else if (v && v.mode === "live" && v.door_roi === "auto") {
      rs.push(reasonRow("ok", "门区自动识别 · 置信度 <b>" +
        Math.round((v.door_conf || 0) * 100) + "%</b>"));
    } else if (v && v.mode === "live" && v.door_roi === "configured") {
      rs.push(reasonRow("ok", "门区已人工标定 · 已按门框强边缘吸附"));
    }
    $("#oJReasons").innerHTML = rs.join("");

    $("#oJAdvice").innerHTML = v && v.mode === "live" && v.blackout
      ? ICON.info + "<span>画面持续黑屏且黑屏前有人：已按异常告警。请检查供电、遮挡或摄像头连接。</span>"
      : v && v.mode === "live" && v.button_unreachable
        ? ICON.info + "<span>紧急按钮够不到：已按异常告警。请确认是否有人倒地或按钮高度超出可达范围，并尽快联系值班室。</span>"
        : v && v.mode === "live" && (v.door_stuck || v.door_pry)
        ? ICON.info + "<span>门区异常动作：卡门为人体持续压在门区，扒门为腕部持续贴近门缝；已触发告警。</span>"
        : v && v.mode !== "live"
          ? ICON.info + "<span>当前为上传回放画面（非实时）：判定用于演示阈值链路。真实接入后超阈值将生成告警并通知值班室。</span>"
          : ICON.info + "<span>实时画面按帧判定；触发阈值将生成告警。IMU 通道未接入，请知悉判定依据仅来自视觉。</span>";

    var foot = $("#oJFoot");
    if (foot) {
      foot.textContent = "数据源：现场画面当前帧（PRO_DASH_VISION）· 骨架来源：" +
        kptsSrcLabel(v) + " · 刷新随画面帧";
    }

    var sp = $("#oStP"), sf = $("#oStF"), sd = $("#oStD"), sc = $("#oStC");
    if (sp) {
      sp.textContent = persons == null ? "—" : persons;
      if (persons != null) sp.insertAdjacentHTML("beforeend", " <small>人</small>");
      sf.textContent = f2(fall);
      sf.className = fall != null && fall >= 0.7 ? "hot" : fall != null && fall >= 0.4 ? "warm" : "";
      sd.textContent = f2(door);
      sd.className = door != null && door >= 0.4 ? "warm" : "";
      sc.textContent = f2(crowd);
      sc.className = crowd != null && crowd >= 0.35 ? "warm" : "";
    }
    var chipEl = $("#oSigChip");
    if (chipEl) {
      chipEl.textContent = "FALL " + f2(fall);
      chipEl.className = "o-sig-chip " + (fall != null && fall >= 0.7 ? "hot" : "calm");
    }
    drawSignal();
  }

  function startSignalLoop() {
    if (state.sigTimer) return;
    state.sigTimer = setInterval(function () {
      if (state.page === "live" || state.page === "upload") { drawSignal(); renderJudge(state.vision); }
    }, 1000);
  }

  /* ---------- 曲线工具 ---------- */
  function niceTop(values) {
    var m = 0;
    values.forEach(function (v) { if (v > m) m = v; });
    if (m < 4) return 4;
    return Math.ceil(m / 2) * 2;
  }

  function smoothPath(pts) {
    if (pts.length < 2) return "";
    var d = "M" + pts[0][0].toFixed(1) + "," + pts[0][1].toFixed(1);
    for (var i = 0; i < pts.length - 1; i++) {
      var p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += "C" + c1x.toFixed(1) + "," + c1y.toFixed(1) + " " + c2x.toFixed(1) + "," + c2y.toFixed(1) +
        " " + p2[0].toFixed(1) + "," + p2[1].toFixed(1);
    }
    return d;
  }

  function buildTrendData() {
    var buckets = [];
    var now = new Date();
    if (state.range === "today") {
      var base = new Date(now.getFullYear(), now.getMonth(), now.getDate(), now.getHours(), 0, 0, 0);
      for (var i = 23; i >= 0; i--) {
        var t0 = new Date(base.getTime() - i * 3600e3);
        buckets.push({ t0: t0, label: pad(t0.getHours()) + ":00", n: 0 });
      }
      state.alerts.forEach(function (a) {
        for (var k = buckets.length - 1; k >= 0; k--) {
          if (a.ts >= buckets[k].t0.getTime() && a.ts < buckets[k].t0.getTime() + 3600e3) {
            buckets[k].n++; break;
          }
        }
      });
    } else {
      for (var j = 6; j >= 0; j--) {
        var d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate() - j, 0, 0, 0, 0);
        buckets.push({ t0: d0, label: (d0.getMonth() + 1) + "-" + d0.getDate(), n: 0, day: true });
      }
      state.alerts.forEach(function (a) {
        for (var k = 0; k < buckets.length; k++) {
          var t0 = buckets[k].t0.getTime(), t1 = t0 + 24 * 3600e3;
          if (a.ts >= t0 && a.ts < t1) { buckets[k].n++; break; }
        }
      });
    }
    return buckets;
  }

  function renderTrend() {
    var box = $("#oTrendBox");
    if (!box) return;
    var buckets = buildTrendData();
    var vals = buckets.map(function (b) { return b.n; });
    var total = vals.reduce(function (s, v) { return s + v; }, 0);
    var peak = buckets.reduce(function (best, b) { return b.n > best.n ? b : best; }, buckets[0]);
    var top = niceTop(vals);
    var W = Math.max(320, box.clientWidth || 900);
    var H = 272, padL = 34, padR = 16, padT = 12, padB = 26;
    var innerW = W - padL - padR, innerH = H - padT - padB;
    var stepX = innerW / (buckets.length - 1 || 1);
    var pts = buckets.map(function (b, i) {
      var x = padL + i * stepX;
      var y = padT + innerH - (top ? b.n / top * innerH : 0);
      return [x, y];
    });
    var line = smoothPath(pts);
    var area = line + "L" + pts[pts.length - 1][0].toFixed(1) + "," + (padT + innerH) + "L" + pts[0][0].toFixed(1) + "," + (padT + innerH) + "Z";
    var grid = "", labels = "";
    var tickStep = top % 4 === 0 ? top / 4 : 2;
    var lignes = Math.round(top / tickStep);
    for (var g = 0; g <= lignes; g++) {
      var vv = g * tickStep;
      var y = padT + innerH - innerH * g / lignes;
      grid += '<line x1="' + padL + '" y1="' + y + '" x2="' + (W - padR) + '" y2="' + y + '" stroke="var(--ochart-grid, #eef1f6)" stroke-width="1"/>';
      labels += '<text x="' + (padL - 9) + '" y="' + (y + 4) + '" text-anchor="end" font-size="10.5" fill="var(--ochart-axis, #5f6f82)">' + vv + "</text>";
    }
    var xl = "";
    var every = state.range === "today" ? 4 : 1;
    buckets.forEach(function (b, i) {
      if (i % every === 0 || i === buckets.length - 1) {
        var x = padL + i * stepX;
        xl += '<text x="' + x + '" y="' + (H - 7) + '" text-anchor="middle" font-size="10.5" fill="var(--ochart-axis, #5f6f82)">' + b.label + "</text>";
      }
    });
    var avg = total / buckets.length;
    var avgY = padT + innerH - (top ? avg / top * innerH : 0);
    var avgLine = '<line x1="' + padL + '" y1="' + avgY.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + avgY.toFixed(1) + '" stroke="var(--ochart-avg, #c3ccd8)" stroke-width="1" stroke-dasharray="4 5"/>' +
      '<text x="' + (W - padR - 2) + '" y="' + (avgY - 7).toFixed(1) + '" text-anchor="end" font-size="10.5" fill="var(--ochart-axis, #5f6f82)" stroke="var(--ocard)" stroke-width="3" paint-order="stroke">均值 ' + avg.toFixed(1) + " 起</text>";

    box.innerHTML =
      '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="告警趋势折线图">' +
        "<defs><linearGradient id=\"oGradT\" x1=\"0\" y1=\"0\" x2=\"0\" y2=\"1\">" +
          '<stop offset="0%" stop-color="var(--oblue-line, #2f6bff)" stop-opacity=".16"/>' +
          '<stop offset="100%" stop-color="var(--oblue-line, #2f6bff)" stop-opacity="0"/>' +
        "</linearGradient></defs>" +
        grid + avgLine +
        '<path d="' + area + '" fill="url(#oGradT)"/>' +
        '<path d="' + line + '" fill="none" stroke="var(--oblue-line, #2f6bff)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
        pts.map(function (p) {
          return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="2.6" fill="var(--ocard)" stroke="var(--oblue-line, #2f6bff)" stroke-width="1.8"/>';
        }).join("") +
        labels + xl +
      "</svg>";

    var peakLabel = state.range === "today"
      ? pad(peak.t0.getHours()) + ":00–" + pad((peak.t0.getHours() + 1) % 24) + ":00 · " + peak.n + " 起"
      : peak.label + " · " + peak.n + " 起";
    $("#oTrendPeak").textContent = peak.n ? peakLabel : "暂无告警";
    var todayN = state.stats ? (state.stats.today_total || 0) : 0;
    var ackedToday = state.alerts.filter(function (a) { return isToday(a.ts) && a.status === "acked"; }).length;
    $("#oTrendSum").textContent = state.range === "today"
      ? "近 24 小时 " + total + " 起 · 今日已处置 " + ackedToday + " / " + todayN
      : "近 7 天 " + total + " 起";
  }

  function drawSignal() {
    var cv = $("#oSigCanvas");
    if (!cv) return;
    var dpr = window.devicePixelRatio || 1;
    var w = cv.clientWidth || 500, h = cv.clientHeight || 150;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    }
    var ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var padL = 26, padR = 8, padT = 8, padB = 18;
    ctx.strokeStyle = "#eef1f6"; ctx.lineWidth = 1;
    for (var i = 0; i <= 4; i++) {
      var y = padT + (h - padT - padB) * i / 4;
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    }
    ctx.fillStyle = "#5f6f82"; ctx.font = "10px 'Microsoft YaHei', sans-serif";
    ctx.textAlign = "right";
    ["1.0", "0.75", "0.5", "0.25", "0"].forEach(function (t, i) {
      var y = padT + (h - padT - padB) * i / 4;
      ctx.fillText(t, padL - 7, y + 3.5);
    });
    var cnt = $("#oSigCount");
    var pts = state.series;
    if (cnt) cnt.textContent = pts.length + " 点";
    if (pts.length < 2) {
      ctx.fillStyle = "#6b7a8c"; ctx.textAlign = "center"; ctx.font = "11px 'Microsoft YaHei', sans-serif";
      ctx.fillText("等待画面数据…", w / 2, h / 2 + 4);
      return;
    }
    var now = Date.now();
    var span = Math.max(15, (now - pts[0].t) / 1000 + 2);
    var x0 = now - span * 1000;
    var innerW = w - padL - padR, innerH = h - padT - padB;
    ctx.textAlign = "center";
    ctx.fillStyle = "#5f6f82";
    for (var s = 0; s <= 3; s++) {
      var sec = Math.round(span * s / 3);
      var x = padL + innerW * s / 3;
      ctx.fillText("-" + sec + "s", x, h - 5);
    }
    function drawLine(key, color, width) {
      ctx.strokeStyle = color; ctx.lineWidth = width;
      ctx.beginPath();
      var started = false;
      for (var i = 0; i < pts.length; i++) {
        var v = pts[i][key];
        if (v == null) { started = false; continue; }
        var x = padL + innerW * ((pts[i].t - x0) / (span * 1000));
        var y = padT + innerH - Math.max(0, Math.min(1, v)) * innerH;
        if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
      }
      ctx.stroke();
    }
    drawLine("fall", "#e5484d", 2);
    drawLine("door", "#d97706", 1.6);
    drawLine("crowd", "#64748b", 1.4);
  }

  /* ---------- 视频回放 ---------- */
  function ensureUploadPage() {
    if (state.upBuilt) return;
    state.upBuilt = true;
    $("#oPageUpload").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>视频回放</h1><p>上传视频、回放画面与逐帧判定 · 记录来自 /api/v1/upload/items</p></div>" +
        '<div class="o-page-actions">' +
          '<button type="button" class="o-btn" id="oUpRefresh">' + ICON.refresh + "刷新列表</button>" +
          '<button type="button" class="o-btn primary" id="oUpOpen">' + ICON.cloudUp + "上传视频</button>" +
        "</div>" +
      "</div>" +
      '<div id="oPlaybackWorkspaceSlot" class="o-playback-slot"></div>' +
      '<div class="o-up-grid">' +
        '<div class="o-up-stack">' +
          '<section class="o-card o-dropcard">' +
            '<div class="o-drop" id="oUpDrop">' +
              '<span class="o-drop-ico">' + ICON.cloudUp + "</span>" +
              '<div class="o-drop-main"><b>把视频拖到这里，直接进判定链路</b>' +
                "<span>MP4 / MOV · 单文件 ≤ 200 MB · 时长 4–600 秒 · 选好视频即可上传</span></div>" +
              '<button type="button" class="o-btn primary" id="oUpPick">选择视频</button>' +
            "</div>" +
          "</section>" +
          '<section class="o-card o-up-list">' +
            '<div class="o-card-head"><div><h2>上传记录</h2><p id="oUpSub">—</p></div>' +
              '<div class="o-head-right"><span class="o-cloud-chip ok" id="oUpQuotaChip">—</span></div></div>' +
            '<div class="o-up-head"><span>文件</span><span>状态</span><span>告警</span><span>接收时间</span><span style="text-align:right">操作</span></div>' +
            '<div class="o-rows" id="oUpRows" style="max-height:430px"></div>' +
          "</section>" +
        "</div>" +
        '<div class="o-up-side">' +
          '<section class="o-card">' +
            '<div class="o-card-head"><div><h2>接入概况</h2><p>来自 /api/v1/camera/sources 与 /api/v1/health</p></div></div>' +
            '<div class="o-kv" id="oUpStat"></div>' +
          "</section>" +
          '<section class="o-card">' +
            '<div class="o-card-head"><div><h2>存储配额</h2><p>服务端默认上限（service/upload.py）</p></div></div>' +
            '<div class="o-quota">' +
              '<div class="o-q-head"><span>已用空间</span><b id="oQuotaSpace">—</b></div>' +
              '<div class="o-bar"><i id="oQuotaBar" style="width:0%"></i></div>' +
              '<div class="o-q-foot"><span id="oQuotaItems">—</span><span>默认上限 2 GB · 20 件</span></div>' +
            "</div>" +
          "</section>" +
          '<section class="o-card">' +
            '<div class="o-card-head"><div><h2>上传须知</h2><p>服务端校验规则（默认配置）</p></div></div>' +
            '<ul class="o-note-list">' +
              "<li>单文件 ≤ 200 MB · 时长 4–600 秒</li>" +
              "<li>配额 2 GB / 20 件 · 记录保留 24 小时</li>" +
              "<li>无需填写设备 / 楼层 / 门区，服务端自动归档（设备记为 UPLOAD-AUTO）</li>" +
              "<li>处理链路：服务端抽帧 + 视觉判定，结论标注「用户上传 · 非取证」</li>" +
              "<li>上传记录到期自动清理，演示环境不发送真实通知</li>" +
            "</ul>" +
          "</section>" +
        "</div>" +
      "</div>";

    $("#oUpOpen").addEventListener("click", openUploadPanel);
    $("#oUpRefresh").addEventListener("click", function () { refreshAll(); });

    // 拖拽接入：拖进来的文件直接塞进原上传面板的 file input，复用既有校验与提交逻辑
    var drop = $("#oUpDrop");
    function openPanel() { openUploadPanel(); }
    function feedFile(file) {
      openPanel();
      var input = document.getElementById("upFile");
      if (!input || typeof DataTransfer === "undefined") return false;
      try {
        var dt = new DataTransfer();
        dt.items.add(file);
        input.files = dt.files;
        input.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      } catch (e) {
        return false;
      }
    }
    $("#oUpPick").addEventListener("click", openPanel);
    ["dragenter", "dragover"].forEach(function (ev) {
      drop.addEventListener(ev, function (e) {
        e.preventDefault();
        drop.classList.add("over");
      });
    });
    ["dragleave", "dragend"].forEach(function (ev) {
      drop.addEventListener(ev, function () { drop.classList.remove("over"); });
    });
    drop.addEventListener("drop", function (e) {
      e.preventDefault();
      drop.classList.remove("over");
      var files = e.dataTransfer && e.dataTransfer.files;
      if (!files || !files.length) return;
      var file = files[0];
      if (file.type && file.type.indexOf("video/") !== 0) {
        toast("只支持视频文件（MP4 / MOV）");
        return;
      }
      if (!feedFile(file)) toast("没能自动载入文件，请在弹窗里手动选择");
      else toast("已载入 " + file.name);
    });
  }

  function renderUpload() {
    if (!state.upBuilt) return;
    var up = state.upload || {};
    var quota = up.quota || {};
    var items = up.items || [];
    var q = $("#oUpQuotaChip");
    if (state.uploadErr) {
      q.textContent = "接口异常";
      q.className = "o-cloud-chip warn";
    } else {
      var pct = quota.bytes_limit ? Math.round((quota.bytes_used || 0) / quota.bytes_limit * 100) : 0;
      q.textContent = "已用 " + pct + "%";
      q.className = "o-cloud-chip " + (pct >= 90 ? "warn" : "ok");
    }
    $("#oUpSub").textContent = "最近 " + items.length + " 件 · 服务端记录（自动刷新）";

    var rows = items.slice().sort(function (a, b) { return (b.received_ms || 0) - (a.received_ms || 0); });
    if (!rows.length) {
      $("#oUpRows").innerHTML = '<div class="o-empty"><b>暂无上传记录</b>点击右上角「上传视频」接入新视频（走真实上传链路）</div>';
    } else {
      $("#oUpRows").innerHTML = rows.map(function (it) {
        var st = it.state || "";
        var stLabel = UP_ITEM_STATE[st] || st || "—";
        var stCls = UP_STATE_CLS[st] || "s-wait";
        var dur = it.duration_ms ? (it.duration_ms / 1000).toFixed(1) + " 秒" : "—";
        var alN = (it.alert_ids || []).length;
        var armed = !!state.upDelArmed[it.upload_id];
        return '<div class="o-up-row" data-up="' + esc(it.upload_id) + '">' +
          '<div><div class="o-up-name">' + esc(it.original_name || it.upload_id) + "</div>" +
            '<div class="o-up-sub">' + dur + " · " + fmtBytes(it.bytes) + " · " + esc(it.source_id || "") + "</div></div>" +
          '<div><span class="o-ustate ' + stCls + '">' + esc(stLabel) + "</span></div>" +
          "<div>" + (alN ? alN + " 条" : "—") + "</div>" +
          "<div>" + fmtDTShort(it.received_ms) + "</div>" +
          '<div class="o-up-acts">' + (armed
            ? '<button type="button" class="o-link danger armed" data-up-del="' + esc(it.upload_id) + '">确认删除</button>'
            : '<button type="button" class="o-link" data-up-cam="' + esc(it.source_id || "") + '">查看画面</button>' +
              '<button type="button" class="o-link danger" data-up-del="' + esc(it.upload_id) + '">删除</button>') + '</div>' +
        "</div>";
      }).join("");
      $$("#oUpRows .o-up-row").forEach(function (row) {
        var id = row.getAttribute("data-up");
        var camBtn = row.querySelector("[data-up-cam]");
        var delBtn = row.querySelector("[data-up-del]");
        if (camBtn) {
          camBtn.addEventListener("click", function () {
            var sid = camBtn.getAttribute("data-up-cam");
            var src = state.sources.filter(function (s) { return s.source_id === sid; })[0];
            if (src) openPlayback(src.source_id);
            else toast("该记录的画面源已过期或未加载");
          });
        }
        if (delBtn) {
          delBtn.addEventListener("click", function () {
            // 删除二次确认的状态必须存在 state 上：表格每 5 秒 refreshAll 重建 DOM，
            // 挂在按钮节点上的 __armed 会被丢掉，导致「再点一次确认」永远点不到。
            if (state.upDelArmed[id]) {
              clearTimeout(state.upDelArmed[id]);
              delete state.upDelArmed[id];
              fetchJSON("/api/v1/upload/items/" + encodeURIComponent(id), { method: "DELETE" })
                .then(function () {
                  toast("已删除上传记录（服务端同步清理）");
                  refreshAll();
                })
                .catch(function (err) {
                  var msg = String((err && err.message) || "");
                  toast(msg.indexOf("409") >= 0
                    ? "删除失败：视频正在播放，先关闭画面再试"
                    : "删除失败，请稍后重试");
                  refreshAll();
                });
              return;
            }
            state.upDelArmed[id] = setTimeout(function () {
              delete state.upDelArmed[id];
              if (state.page === "upload") renderUpload();
            }, 3000);
            renderUpload();
          });
        }
      });
    }

    var used = num(quota.bytes_used), limit = num(quota.bytes_limit);
    $("#oQuotaSpace").textContent = fmtBytes(used) + " / " + fmtBytes(limit);
    $("#oQuotaBar").style.width = (limit ? Math.min(100, Math.round(used / limit * 100)) : 0) + "%";
    $("#oQuotaItems").textContent = "记录 " + (quota.items_used == null ? "—" : quota.items_used) +
      " / " + (quota.items_limit == null ? "—" : quota.items_limit) + " 件";

    var s = state.stats || {}, h = state.health || {}, cam = state.cam || {};
    var srcN = state.sources.length;
    var devTotal = s.devices_total == null ? state.devices.length : s.devices_total;
    var devOn = s.devices_online == null ? state.devices.filter(function (d) { return d.online; }).length : s.devices_online;
    var camMode = cam.mode === "live" ? "摄像头接入" : cam.mode === "demo" ? "演示视频源" : (cam.mode || "—");
    $("#oUpStat").innerHTML =
      '<div class="o-kv-row"><span>视频源</span><b>' + srcN + " 路</b></div>" +
      '<div class="o-kv-row"><span>设备在线</span><b>' + devOn + " / " + devTotal + "</b></div>" +
      '<div class="o-kv-row"><span>上传通道</span><b class="' + (state.uploadErr ? "warn" : "ok") + '">' + (state.uploadErr ? "接口异常" : "正常") + "</b></div>" +
      '<div class="o-kv-row"><span>画面模式</span><b>' + esc(camMode) + "</b></div>" +
      '<div class="o-kv-row"><span>处理链路</span><b>服务端抽帧 + 视觉判定</b></div>' +
      '<div class="o-kv-row"><span>数据形态</span><b>' + esc(h.db_mode || "—") + " · " + esc(h.cache_mode || "—") + "</b></div>";
  }

  /* ---------- 告警中心 ---------- */
  function ensureAlertsPage() {
    if (state.alBuilt) return;
    state.alBuilt = true;
    $("#oPageAlerts").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>告警中心</h1><p>全部告警来自 /api/v1/alerts（服务端持久化）· 处置后写入 ack 状态</p></div>" +
        '<div class="o-page-actions">' +
          '<button type="button" class="o-btn" id="oAlRefresh">' + ICON.refresh + "刷新</button>" +
          '<button type="button" class="o-btn" id="oAlExport">' + ICON.download + "导出明细</button>" +
          '<button type="button" class="o-btn danger" id="oAlBulkDelete" disabled>删除选中</button>' +
          '<button type="button" class="o-btn danger" id="oAlClear">清空全部</button>' +
        "</div>" +
      "</div>" +
      '<div class="o-al-bar">' +
        '<span class="o-al-tabs" id="oAlTabs">' +
          '<b data-filter="all" class="on">全部<span class="o-tab-n" id="oAlNAll">0</span></b>' +
          '<b data-filter="active">待处置<span class="o-tab-n" id="oAlNActive">0</span></b>' +
          '<b data-filter="acked">已处置<span class="o-tab-n" id="oAlNAcked">0</span></b>' +
        "</span>" +
        '<label class="o-search">' + ICON.search +
          '<input id="oAlSearch" type="text" placeholder="搜索事件 / 位置 / 设备 / 编号" aria-label="搜索告警">' +
        "</label>" +
        '<span class="o-al-chips">' +
          '<span class="o-uchip u3" id="oAlCU3">紧急 —</span>' +
          '<span class="o-uchip u2" id="oAlCU2">告警 —</span>' +
          '<span class="o-uchip u1" id="oAlCU1">关注 —</span>' +
        "</span>" +
      "</div>" +
      '<div class="o-al-grid">' +
        '<section class="o-card o-al-list">' +
          '<div class="o-card-head"><div><h2>告警记录</h2><p id="oAlSub">—</p></div>' +
            '<div class="o-head-right"><span class="o-schip" id="oAlCount">0 条</span></div></div>' +
          '<div class="o-al-head"><span class="o-al-check"><input type="checkbox" id="oAlSelectAll" aria-label="全选当前筛选结果"></span><span>事件</span><span>位置 / 设备</span><span>人数</span><span>置信度</span><span>触发时间</span><span>状态</span></div>' +
          '<div class="o-rows" id="oAlRows" style="max-height:592px"></div>' +
        "</section>" +
        '<section class="o-card o-al-detail">' +
          '<div class="o-card-head"><div><h2>告警详情</h2><p>复核证据帧 · 判定依据 · 处置闭环</p></div>' +
            '<div class="o-head-right" id="oAlStateChip"></div></div>' +
          '<div class="o-al-detail-body" id="oAlDetail"></div>' +
        "</section>" +
      "</div>";

    $("#oAlTabs").addEventListener("click", function (e) {
      var b = e.target.closest("b[data-filter]");
      if (!b) return;
      state.alFilter = b.getAttribute("data-filter");
      state.alChecked = {};
      $$("#oAlTabs b").forEach(function (x) { x.classList.toggle("on", x === b); });
      renderAlertsPage();
    });
    $("#oAlSearch").addEventListener("input", function () {
      state.alQuery = this.value.trim();
      state.alChecked = {};
      renderAlertsPage();
    });
    $("#oAlSelectAll").addEventListener("change", function () {
      var rows = alertFiltered().slice(0, 100);
      if (this.checked) rows.forEach(function (a) { state.alChecked[a.id] = true; });
      else rows.forEach(function (a) { delete state.alChecked[a.id]; });
      renderAlertsPage();
    });
    $("#oAlRefresh").addEventListener("click", function () { refreshAll(); });
    $("#oAlExport").addEventListener("click", exportAlertsCsv);
    $("#oAlClear").addEventListener("click", function () {
      var btn = $("#oAlClear");
      if (!state.alerts.length) { toast("没有可删除的告警记录"); return; }
      armConfirm(btn, function () {
        fetchJSON("/api/v1/alerts?status=all", { method: "DELETE" }).then(function (res) {
          state.selAlert = null;
          state.alChecked = {};
          toast("已删除 " + ((res && res.deleted) || 0) + " 条告警记录");
          refreshAll();
        }).catch(function () {
          toast("删除失败：接口不可用或没有权限");
        });
      });
    });
    $("#oAlBulkDelete").addEventListener("click", function () {
      var btn = $("#oAlBulkDelete");
      var ids = Object.keys(state.alChecked).map(Number).filter(function (id) { return isFinite(id); });
      if (!ids.length) { toast("请先勾选要删除的告警"); return; }
      armConfirm(btn, function () {
        fetchJSON("/api/v1/alerts/bulk-delete", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ ids: ids })
        }).then(function (res) {
          state.alChecked = {};
          state.selAlert = null;
          toast("已删除选中的 " + ((res && res.deleted) || 0) + " 条告警");
          refreshAll();
        }).catch(function () {
          toast("批量删除失败：接口不可用或没有权限");
        });
      });
    });
  }

  function alertFiltered() {
    var q = state.alQuery.toLowerCase();
    return state.alerts.filter(function (a) {
      if (state.alFilter !== "all" && a.status !== state.alFilter) return false;
      if (!q) return true;
      var hay = [
        alertLabel(a),
        a.location || "", a.device_id || "", String(a.id),
        (a.reason || []).join(" ")
      ].join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    }).sort(function (a, b) { return (b.ts || 0) - (a.ts || 0); });
  }

  function renderAlertsPage() {
    if (!state.alBuilt) return;
    var all = state.alerts;
    var nActive = all.filter(function (a) { return a.status === "active"; }).length;
    var nAcked = all.filter(function (a) { return a.status === "acked"; }).length;
    $("#oAlNAll").textContent = all.length;
    $("#oAlNActive").textContent = nActive;
    $("#oAlNAcked").textContent = nAcked;
    var byU = { 3: 0, 2: 0, 1: 0 };
    all.forEach(function (a) { if (byU[a.urgency] != null) byU[a.urgency]++; });
    $("#oAlCU3").textContent = "紧急 " + byU[3];
    $("#oAlCU2").textContent = "告警 " + byU[2];
    $("#oAlCU1").textContent = "关注 " + byU[1];

    var rows = alertFiltered();
    var sel = rows.filter(function (a) { return a.id === state.selAlert; })[0] || rows[0] || null;
    state.selAlert = sel ? sel.id : null;
    $("#oAlCount").textContent = rows.length + " 条";
    $("#oAlSub").textContent = "按触发时间倒序 · " +
      (state.alFilter === "all" ? "全部记录" : state.alFilter === "active" ? "待处置" : "已处置") +
      (state.alQuery ? " · 搜索「" + state.alQuery + "」" : "");

    if (!rows.length) {
      $("#oAlRows").innerHTML = '<div class="o-empty"><b>暂无匹配告警</b>调整筛选条件或等待新告警上报</div>';
    } else {
      $("#oAlRows").innerHTML = rows.slice(0, 100).map(function (a) {
        var u = a.urgency == null ? 0 : Number(a.urgency);
        var checked = !!state.alChecked[a.id];
        return '<div class="o-al-row' + (a.id === state.selAlert ? " selected" : "") + '" data-al="' + a.id + '">' +
          '<label class="o-al-check"><input type="checkbox" data-al-check="' + a.id + '"' +
            (checked ? " checked" : "") + ' aria-label="选择告警 #' + a.id + '"></label>' +
          '<div class="o-al-ev">' + esc(alertLabel(a)) + "</div>" +
          '<div class="o-al-loc">' + esc(a.location || "位置未知") + "<small>" + esc(a.device_id || "") + "</small></div>" +
          "<div>" + (a.people_count == null ? "—" : a.people_count) + " 人</div>" +
          "<div>" + Math.round((a.confidence || 0) * 100) + "%</div>" +
          "<div>" + fmtDTShort(a.ts) + "</div>" +
          '<div><span class="o-schip' + (a.status === "active" ? " red" : "") + '">' +
            (AL_STATUS_LABEL[a.status] || a.status || "—") + "</span></div>" +
        "</div>";
      }).join("");
      $$("#oAlRows .o-al-row").forEach(function (row) {
        row.addEventListener("click", function () {
          state.selAlert = Number(row.getAttribute("data-al"));
          renderAlertsPage();
        });
        var wrap = row.querySelector(".o-al-check");
        var cb = row.querySelector("[data-al-check]");
        if (wrap) wrap.addEventListener("click", function (e) { e.stopPropagation(); });
        if (cb) {
          cb.addEventListener("change", function () {
            var id = Number(cb.getAttribute("data-al-check"));
            if (cb.checked) state.alChecked[id] = true;
            else delete state.alChecked[id];
            syncAlertSelection();
          });
        }
      });
    }
    syncAlertSelection();
    renderAlertDetail(sel);
  }

  function syncAlertSelection() {
    var rows = alertFiltered().slice(0, 100);
    var checked = rows.filter(function (a) { return !!state.alChecked[a.id]; }).length;
    var bulk = $("#oAlBulkDelete");
    if (bulk) {
      bulk.disabled = checked === 0;
      bulk.textContent = checked ? "删除选中 (" + checked + ")" : "删除选中";
    }
    var all = $("#oAlSelectAll");
    if (all) {
      all.checked = rows.length > 0 && checked === rows.length;
      all.indeterminate = checked > 0 && checked < rows.length;
    }
  }

  function matchSource(item) {
    if (!item || !state.sources.length) return null;
    var ts = Number(item.ts) || 0;
    var dev = item.device_id || "";
    var same = state.sources.filter(function (s) { return !dev || s.device_id === dev; });
    var inWin = same.filter(function (s) {
      return ts >= Number(s.anchor_ts_ms) && ts <= Number(s.anchor_ts_ms) + Number(s.duration_ms);
    });
    return inWin.length ? inWin[inWin.length - 1] : (same.length === 1 ? same[0] : null);
  }

  function shotUrl(item) {
    var src = matchSource(item);
    if (!src) return "";
    var ts = Number(item.ts) || 0;
    var fps = Number(src.fps) || 25;
    var frame = Math.max(0, Math.min(
      Number(src.frames) - 1,
      Math.round((ts - Number(src.anchor_ts_ms)) / (1000 / fps))
    ));
    return "/api/v1/camera/frame?source_id=" + encodeURIComponent(src.source_id) + "&frame=" + frame;
  }

  function renderAlertDetail(a) {
    var box = $("#oAlDetail");
    var chipBox = $("#oAlStateChip");
    if (!box) return;
    if (!a) {
      chipBox.innerHTML = "";
      box.innerHTML = '<div class="o-empty"><b>暂无告警详情</b>左侧暂无匹配记录</div>';
      return;
    }
    var u = a.urgency == null ? 0 : Number(a.urgency);
    var url = shotUrl(a);
    chipBox.innerHTML = '<span class="o-uchip u' + u + '">' + (URG_LABEL[u] || "告警") + " U" + u + "</span>" +
      '<span class="o-schip' + (a.status === "active" ? " red" : "") + '" style="margin-left:8px">' +
      (AL_STATUS_LABEL[a.status] || a.status || "—") + "</span>";

    var reasons = (a.reason || []).map(function (r) {
      return reasonRow("ok", esc(r));
    });
    if (!reasons.length) reasons.push(reasonRow("na", "服务端未附判定依据"));
    reasons.push(reasonRow("na", "IMU 急停信号：<b>未接入 · 暂无数据</b>（视觉单通道判定）"));

    var timeline =
      '<div class="o-tl-row"><div class="o-tl-rail"><span class="o-tl-dot red"></span><span class="o-tl-line"></span></div>' +
        '<div class="o-tl-body"><b>告警触发</b> ' + fmtDT(a.ts) + "<small>" + esc(alertLabel(a)) + " · " + esc(a.location || "位置未知") + "</small></div></div>" +
      '<div class="o-tl-row"><div class="o-tl-rail"><span class="o-tl-dot ' + (a.ack_ts ? "green" : "") + '"></span></div>' +
        '<div class="o-tl-body"><b>' + (a.ack_ts ? "确认处置" : "等待确认") + "</b> " +
        (a.ack_ts ? fmtDT(a.ack_ts) : "—") + "<small>" + (a.ack_ts ? "处置人：值班员（演示）" : "待值班员复核处置") + "</small></div></div>";

    var actions = (a.status === "active"
      ? '<button type="button" class="o-btn primary" id="oAlAck">' + ICON.check + "确认处置</button>"
      : '<button type="button" class="o-btn" disabled>' + ICON.check + "已处置</button>") +
      '<button type="button" class="o-btn" id="oAlCam">' + ICON.monitor + "查看画面</button>" +
      '<button type="button" class="o-link danger" id="oAlDelete" style="margin-left:auto">删除记录</button>';

    box.innerHTML =
      '<div class="o-al-dt-top"><div><div class="o-al-dt-title">' +
        esc(alertLabel(a)) + " · " + esc(a.location || "位置未知") +
        "</div><div class=\"o-al-dt-sub\">#" + a.id + " · " + esc(a.device_id || "—") + " · " + fmtDT(a.ts) +
        (a.trapped ? " · 有人被困" : "") + "</div></div></div>" +
      '<div class="o-ev' + (url ? "" : " empty") + '" id="oAlEv">' +
        (url
          ? '<img src="' + url + '" alt="告警证据帧">'
          : '<div class="o-ev-ph">该告警无对应画面源<br>（画面源未覆盖此设备 / 时段，或已过期）</div>') +
      "</div>" +
      '<div class="o-al-metrics">' +
        "<div><span>人数</span><b>" + (a.people_count == null ? "—" : a.people_count + " 人") + "</b></div>" +
        "<div><span>置信度</span><b>" + Math.round((a.confidence || 0) * 100) + "%</b></div>" +
        "<div><span>紧急度</span><b" + (u >= 3 ? ' class="hot"' : "") + ">U" + u + " " + (URG_LABEL[u] || "") + "</b></div>" +
        "<div><span>楼层</span><b>" + esc(a.location || "未知") + "</b></div>" +
      "</div>" +
      '<div class="o-judge-sec-title">判定依据（' + (a.reason || []).length + " 条）</div>" +
      '<div class="o-jreasons">' + reasons.join("") + "</div>" +
      '<div class="o-judge-sec-title">处置时间线</div>' +
      '<div class="o-timeline">' + timeline + "</div>" +
      '<div class="o-jactions">' + actions + "</div>" +
      '<div class="o-jmsg" id="oAlMsg"></div>' +
      '<div class="o-jfoot">数据源 /api/v1/alerts · 记录由服务端持久化 · 证据帧来自 /api/v1/camera/frame</div>';

    var img = box.querySelector(".o-ev img");
    if (img) {
      img.addEventListener("error", function () {
        var evBox = box.querySelector(".o-ev");
        evBox.classList.add("empty");
        evBox.innerHTML =
          '<div class="o-ev-ph">证据帧加载失败（画面源可能已过期）</div>';
      });
    }
    var ackBtn = $("#oAlAck");
    if (ackBtn) {
      ackBtn.addEventListener("click", function () {
        armConfirm(ackBtn, function () {
          fetchJSON("/api/v1/alerts/" + a.id + "/ack", { method: "POST" }).then(function () {
            toast("已确认处置告警 #" + a.id);
            refreshAll();
          }).catch(function (e) {
            var msg = String(e && e.message || "");
            toast(/404/.test(msg) ? "该告警已被处置" : "处置请求失败（接口异常）");
            refreshAll();
          });
        });
      });
    }
    var camBtn = $("#oAlCam");
    if (camBtn) {
      camBtn.addEventListener("click", function () {
        var src = matchSource(a);
        if (src) openPlayback(src.source_id);
        else if (a.device_id && a.device_id === liveDeviceId()) openLivePage();
        else toast("该告警无对应画面源");
      });
    }
    var deleteBtn = $("#oAlDelete");
    if (deleteBtn) {
      deleteBtn.addEventListener("click", function () {
        armConfirm(deleteBtn, function () {
          fetchJSON("/api/v1/alerts/" + a.id, { method: "DELETE" }).then(function () {
            state.selAlert = null;
            delete state.alChecked[a.id];
            toast("已删除告警 #" + a.id);
            refreshAll();
          }).catch(function (e) {
            var msg = String(e && e.message || "");
            toast(/404/.test(msg) ? "该告警已被删除" : "删除失败（接口异常）");
            refreshAll();
          });
        });
      });
    }
  }

  /* ---------- 数据分析 ---------- */
  function ensureAnalyticsPage() {
    if (state.anBuilt) return;
    state.anBuilt = true;
    $("#oPageAnalytics").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>数据分析</h1><p id=\"oAnSub\">统计周期 近 7 天 · 数据来自 /api/v1/alerts（服务端记录）</p></div>" +
        '<div class="o-page-actions">' +
          '<span class="o-seg" id="oAnSeg"><b data-days="7d" class="on">近 7 天</b><b data-days="30d">近 30 天</b></span>' +
          '<button type="button" class="o-btn" id="oAnExport">' + ICON.download + "导出明细</button>" +
        "</div>" +
      "</div>" +
      '<div class="o-kpis">' +
        kpiHtml("oAnK1", "告警总量", "blue", ICON.bell) +
        kpiHtml("oAnK2", "困人 / 倒地事件", "red", ICON.alertT) +
        kpiHtml("oAnK3", "紧急告警 U3", "amber", ICON.shield) +
        kpiHtml("oAnK4", "处置率", "green", ICON.checkC) +
      "</div>" +
      '<div class="o-an-grid">' +
        '<section class="o-card o-an-trend">' +
          '<div class="o-card-head"><div><h2>告警趋势</h2><p id="oAnTrendSub">近 7 天 · 每日告警量</p></div>' +
            '<div class="o-head-right"><span class="o-trend-legend"><span><i></i>告警量</span></span></div></div>' +
          '<div class="o-an-trend-body" id="oAnTrendBox"></div>' +
          '<div class="o-an-foot"><span>峰值 <b id="oAnPeak">—</b></span><span>合计 <b id="oAnTotal">—</b></span></div>' +
        "</section>" +
        '<section class="o-card o-an-donut">' +
          '<div class="o-card-head"><div><h2>事件类型构成</h2><p>按事件类型统计</p></div></div>' +
          '<div class="o-donut-wrap"><div class="o-donut-svg" id="oAnDonut"></div><div class="o-legend" id="oAnLegend"></div></div>' +
        "</section>" +
        '<section class="o-card o-an-hist">' +
          '<div class="o-card-head"><div><h2>响应时长分布</h2><p>触发到确认处置（仅已处置样本）</p></div></div>' +
          '<div class="o-hist-body" id="oAnHistBox"></div>' +
          '<div class="o-an-foot" id="oAnHistFoot">—</div>' +
        "</section>" +
      "</div>";

    $("#oAnSeg").addEventListener("click", function (e) {
      var b = e.target.closest("b[data-days]");
      if (!b) return;
      state.anRange = b.getAttribute("data-days");
      $$("#oAnSeg b").forEach(function (x) { x.classList.toggle("on", x === b); });
      renderAnalytics();
    });
    $("#oAnExport").addEventListener("click", exportAlertsCsv);
  }

  function rangeAlerts() {
    var days = state.anRange === "30d" ? 30 : 7;
    var start = Date.now() - days * 86400e3;
    return state.alerts.filter(function (a) { return Number(a.ts) >= start; });
  }

  function renderAnalytics() {
    if (!state.anBuilt) return;
    var days = state.anRange === "30d" ? 30 : 7;
    var al = rangeAlerts();
    var nTrapped = al.filter(function (a) { return a.event_type === "trapped" || a.event_type === "faint"; }).length;
    var nU3 = al.filter(function (a) { return Number(a.urgency) >= 3; }).length;
    var nAcked = al.filter(function (a) { return a.status === "acked"; }).length;
    var rate = al.length ? Math.round(nAcked / al.length * 100) : null;

    $("#oAnK1V").innerHTML = al.length + " <small>起</small>";
    $("#oAnK1F").textContent = "近 " + days + " 天 · 服务端记录";
    $("#oAnK2V").innerHTML = nTrapped + " <small>起</small>";
    $("#oAnK2F").textContent = "事件类型 trapped + faint";
    $("#oAnK3V").innerHTML = nU3 + " <small>起</small>";
    $("#oAnK3F").textContent = "紧急度 U3";
    $("#oAnK4V").innerHTML = (rate == null ? "—" : rate + " <small>%</small>");
    $("#oAnK4F").textContent = "已处置 " + nAcked + " / " + al.length;

    $("#oAnSub").textContent = "统计周期 近 " + days + " 天 · 数据来自 /api/v1/alerts（服务端记录）";
    $("#oAnTrendSub").textContent = "近 " + days + " 天 · 每日告警量";

    var buckets = [];
    var now = new Date();
    for (var j = days - 1; j >= 0; j--) {
      var d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate() - j, 0, 0, 0, 0);
      buckets.push({ t0: d0, label: (d0.getMonth() + 1) + "-" + d0.getDate(), n: 0 });
    }
    al.forEach(function (a) {
      for (var k = 0; k < buckets.length; k++) {
        var t0 = buckets[k].t0.getTime(), t1 = t0 + 86400e3;
        if (a.ts >= t0 && a.ts < t1) { buckets[k].n++; break; }
      }
    });

    var box = $("#oAnTrendBox");
    if (box) {
      var vals = buckets.map(function (b) { return b.n; });
      var total = vals.reduce(function (s, v) { return s + v; }, 0);
      var peakB = buckets.reduce(function (best, b) { return b.n > best.n ? b : best; }, buckets[0]);
      var top = niceTop(vals);
      var W = Math.max(320, box.clientWidth || 800);
      var H = 190, padL = 32, padR = 14, padT = 10, padB = 24;
      var innerW = W - padL - padR, innerH = H - padT - padB;
      var stepX = innerW / (buckets.length - 1 || 1);
      var pts = buckets.map(function (b, i) {
        return [padL + i * stepX, padT + innerH - (top ? b.n / top * innerH : 0)];
      });
      var line = smoothPath(pts);
      var area = line + "L" + pts[pts.length - 1][0].toFixed(1) + "," + (padT + innerH) + "L" + pts[0][0].toFixed(1) + "," + (padT + innerH) + "Z";
      var grid = "", labels = "";
      var tickStep = top % 4 === 0 ? top / 4 : 2;
      var lignes = Math.round(top / tickStep);
      for (var g = 0; g <= lignes; g++) {
        var vv = g * tickStep;
        var y = padT + innerH - innerH * g / lignes;
        grid += '<line x1="' + padL + '" y1="' + y + '" x2="' + (W - padR) + '" y2="' + y + '" stroke="var(--ochart-grid, #eef1f6)" stroke-width="1"/>';
        labels += '<text x="' + (padL - 8) + '" y="' + (y + 4) + '" text-anchor="end" font-size="10.5" fill="var(--ochart-axis, #5f6f82)">' + vv + "</text>";
      }
      var every = days > 14 ? 5 : 1;
      var xl = "";
      buckets.forEach(function (b, i) {
        if (i % every === 0 || i === buckets.length - 1) {
          xl += '<text x="' + (padL + i * stepX).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle" font-size="10.5" fill="var(--ochart-axis, #5f6f82)">' + b.label + "</text>";
        }
      });
      box.innerHTML =
        '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="每日告警趋势">' +
          "<defs><linearGradient id=\"oGradA\" x1=\"0\" y1=\"0\" x2=\"0\" y2=\"1\">" +
            '<stop offset="0%" stop-color="var(--oblue-line, #2f6bff)" stop-opacity=".14"/>' +
            '<stop offset="100%" stop-color="var(--oblue-line, #2f6bff)" stop-opacity="0"/>' +
          "</linearGradient></defs>" +
          grid +
          '<path d="' + area + '" fill="url(#oGradA)"/>' +
          '<path d="' + line + '" fill="none" stroke="var(--oblue-line, #2f6bff)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
          pts.map(function (p) {
            return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="2.6" fill="var(--ocard)" stroke="var(--oblue-line, #2f6bff)" stroke-width="1.8"/>';
          }).join("") + labels + xl +
        "</svg>";
      $("#oAnPeak").textContent = peakB.n ? peakB.label + " · " + peakB.n + " 起" : "暂无告警";
      $("#oAnTotal").textContent = total + " 起";
    }

    renderDonut(al);
    renderHist(al);
  }

  function renderDonut(al) {
    var defs = [
      ["trapped", "人员被困", "#e5484d"],
      ["faint", "有人倒地", "#f0a04b"],
      ["estop", "电梯急停", "#5f8dff"],
      ["pry", "扒门求助", "#a78bfa"],
      ["normal", "正常乘梯", "#7c8ea6"],
      ["other", "其他", "#94a3b8"]
    ];
    var counts = {};
    al.forEach(function (a) {
      var k = defs.some(function (d) { return d[0] === a.event_type; }) ? a.event_type : "other";
      counts[k] = (counts[k] || 0) + 1;
    });
    var total = al.length;
    var r = 52, cx = 66, cy = 66, C = 2 * Math.PI * r;
    var segs = "", acc = 0;
    if (!total) {
      segs = '<circle cx="66" cy="66" r="52" fill="none" stroke="var(--oline-2, #e8ecf2)" stroke-width="18"/>';
    } else {
      defs.forEach(function (d) {
        var n = counts[d[0]] || 0;
        if (!n) return;
        var len = n / total * C;
        segs += '<circle cx="66" cy="66" r="52" fill="none" stroke="' + d[2] + '" stroke-width="18" ' +
          'stroke-dasharray="' + len.toFixed(2) + ' ' + (C - len).toFixed(2) + '" ' +
          'stroke-dashoffset="' + (-acc).toFixed(2) + '" transform="rotate(-90 66 66)"/>';
        acc += len;
      });
    }
    $("#oAnDonut").innerHTML =
      '<svg viewBox="0 0 132 132" role="img" aria-label="事件类型构成环形图">' + segs +
        '<text x="66" y="61" text-anchor="middle" font-size="22" font-weight="700" fill="var(--otext, #1a2430)">' + total + "</text>" +
        '<text x="66" y="79" text-anchor="middle" font-size="10.5" fill="var(--omuted, #5f6f82)">起告警</text>' +
      "</svg>";
    var legend = defs.filter(function (d) { return (counts[d[0]] || 0) > 0; }).map(function (d) {
      var n = counts[d[0]] || 0;
      return '<div class="o-legend-row"><i style="background:' + d[2] + '"></i>' +
        '<span class="o-lg-name">' + d[1] + "</span><b>" + n + "</b><small>" +
        (total ? Math.round(n / total * 100) : 0) + "%</small></div>";
    }).join("");
    $("#oAnLegend").innerHTML = legend || '<div class="o-legend-row" style="color:var(--omuted)">暂无告警样本</div>';
  }

  function renderHist(al) {
    var durations = al.filter(function (a) { return a.status === "acked" && a.ack_ts; })
      .map(function (a) { return (Number(a.ack_ts) - Number(a.ts)) / 1000; })
      .filter(function (s) { return isFinite(s) && s >= 0; });
    var edges = [60, 300, 900, 3600];
    var names = ["<1 分", "1–5 分", "5–15 分", "15–60 分", "≥60 分"];
    var counts = [0, 0, 0, 0, 0];
    durations.forEach(function (s) {
      var i = 0;
      while (i < edges.length && s >= edges[i]) i++;
      counts[i]++;
    });
    var box = $("#oAnHistBox");
    var W = Math.max(320, (box && box.clientWidth) || 700);
    var H = 150, padL = 30, padR = 10, padT = 14, padB = 24;
    var innerW = W - padL - padR, innerH = H - padT - padB;
    var max = Math.max.apply(null, counts.concat([1]));
    var slot = innerW / counts.length;
    var bars = "", xl = "";
    counts.forEach(function (n, i) {
      var bw = Math.min(46, slot * 0.52);
      var x = padL + slot * i + (slot - bw) / 2;
      var h = max ? n / max * innerH : 0;
      var y = padT + innerH - h;
      bars += '<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) +
        '" rx="4" fill="' + (n ? "var(--oblue-line, #2f6bff)" : "var(--oline-2, #e8ecf2)") + '"/>' +
        '<text x="' + (x + bw / 2).toFixed(1) + '" y="' + (y - 5).toFixed(1) + '" text-anchor="middle" font-size="10.5" fill="var(--osub, #5c6b7f)">' + n + "</text>";
      xl += '<text x="' + (padL + slot * i + slot / 2).toFixed(1) + '" y="' + (H - 7) + '" text-anchor="middle" font-size="10.5" fill="var(--ochart-axis, #5f6f82)">' + names[i] + "</text>";
    });
    box.innerHTML =
      '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="响应时长分布柱状图">' +
        '<line x1="' + padL + '" y1="' + (padT + innerH) + '" x2="' + (W - padR) + '" y2="' + (padT + innerH) + '" stroke="var(--ochart-grid, #eef1f6)" stroke-width="1"/>' +
        bars + xl +
      "</svg>";
    if (!durations.length) {
      $("#oAnHistFoot").textContent = "暂无已处置样本 · 等待处置数据";
    } else {
      var sum = durations.reduce(function (s, v) { return s + v; }, 0);
      var sorted = durations.slice().sort(function (a, b) { return a - b; });
      var median = sorted[Math.floor(sorted.length / 2)];
      $("#oAnHistFoot").textContent = "样本 " + durations.length + " 条 · 平均 " +
        fmtDurSec(sum / durations.length) + " · 中位 " + fmtDurSec(median);
    }
  }

  /* ---------- 设备与云端 ---------- */
  function ensureDevicesPage() {
    if (state.dvBuilt) return;
    state.dvBuilt = true;
    $("#oPageDevices").innerHTML =
      '<div class="o-page-head">' +
        "<div><h1>设备与云端</h1><p>设备表来自 /api/v1/devices · 运行环境来自 /api/v1/health</p></div>" +
        '<div class="o-page-actions">' +
          '<button type="button" class="o-btn" id="oDvRefresh">' + ICON.refresh + "刷新状态</button>" +
          '<button type="button" class="o-btn" id="oDvExport">' + ICON.download + "导出清单</button>" +
        "</div>" +
      "</div>" +
      '<div class="o-kpis">' +
        kpiHtml("oDvK1", "接入设备", "blue", ICON.elevator) +
        kpiHtml("oDvK2", "在线设备", "green", ICON.wifi) +
        kpiHtml("oDvK3", "实时画面", "amber", ICON.monitor) +
        kpiHtml("oDvK4", "回放源", "blue", ICON.monitor) +
      "</div>" +
      '<div class="o-dv-grid">' +
        '<section class="o-card o-dv-table">' +
          '<div class="o-card-head"><div><h2>设备接入</h2><p id="oDvSub">全部电梯设备 · 共 — 台</p></div>' +
            '<div class="o-head-right"><span class="o-cloud-chip ok" id="oDvOn">—</span></div></div>' +
          '<div class="o-dv-head"><span>设备</span><span>状态</span><span>模型版本</span><span>最后画面</span><span style="text-align:right">操作</span></div>' +
          '<div class="o-rows" id="oDvRows"></div>' +
        "</section>" +
        '<div class="o-dv-side">' +
          '<section class="o-card">' +
            '<div class="o-card-head"><div><h2>云资源与环境</h2><p>服务端实际运行形态</p></div></div>' +
            '<div class="o-kv" id="oDvEnv"></div>' +
          "</section>" +
        "</div>" +
      "</div>";

    $("#oDvRefresh").addEventListener("click", function () { refreshAll(); });
    $("#oDvExport").addEventListener("click", exportDevicesCsv);
  }

  function exportDevicesCsv() {
    try {
      var head = ["device_id", "在线", "模型版本", "最后画面"];
      var rows = state.devices.map(function (d) {
        return [d.device_id, d.online ? "在线" : "离线", d.model_version || "",
          fmtDT(new Date(Number(d.last_seen)))];
      });
      downloadCsv("设备清单.csv", head, rows);
      toast("已导出设备清单 CSV（" + rows.length + " 台）");
    } catch (e) {
      toast("导出失败：" + e.message);
    }
  }

  function renderDevicesPage() {
    if (!state.dvBuilt) return;
    var devs = state.devices.slice().sort(function (a, b) {
      return (b.online - a.online) || ((b.last_seen || 0) - (a.last_seen || 0));
    });
    var on = devs.filter(function (d) { return d.online; }).length;
    var total = devs.length;
    $("#oDvSub").textContent = "全部电梯设备 · 共 " + total + " 台";
    $("#oDvOn").textContent = on + " / " + total + " 在线";
    $("#oDvOn").className = "o-cloud-chip " + (on > 0 ? "ok" : "warn");

    var liveState = (state.camLive && state.camLive.state) || "DISABLED";
    var liveOn = liveState === "LIVE";
    var liveDev = (state.camLive && state.camLive.device_id) || liveDeviceId();
    $("#oDvK1V").innerHTML = total + " <small>台</small>";
    $("#oDvK1F").textContent = "接入实时摄像头的设备";
    $("#oDvK2V").innerHTML = on + " <small>台</small>";
    $("#oDvK2F").innerHTML = '<span class="' + (on ? "ok" : "bad") + '">' + (on ? "实时画面在线" : "暂无实时画面") + "</span>";
    $("#oDvK3V").innerHTML = liveOn ? "在线" : "未接入";
    $("#oDvK3F").textContent = liveOn ? "本机摄像头 LIVE" : "未连接摄像头，不展示设备";
    $("#oDvK4V").innerHTML = state.sources.length + " <small>路</small>";
    $("#oDvK4F").textContent = "camera/sources 已登记";

    if (!devs.length) {
      $("#oDvRows").innerHTML = '<div class="o-empty"><b>暂无设备</b>未接入实时摄像头；设备只按实时画面展示</div>';
    } else {
      $("#oDvRows").innerHTML = devs.map(function (d) {
        var liveCamera = liveOn && d.device_id === liveDev;
        var hasSrc = liveCamera || state.sources.some(function (s) { return s.device_id === d.device_id; });
        var nAlert = Number(d.alert_count == null ? 0 : d.alert_count);
        var sub = (liveCamera ? "实时摄像头在线" : hasSrc ? "有回放画面源" : "无画面源") +
          " · " + nAlert + " 条告警";
        if (!hasSrc && nAlert === 0 && !d.online) sub = "空设备 · 无告警无画面，可用 clean_devices.py 清理";
        return '<div class="o-dv-row">' +
          '<div><div class="o-up-name" style="font-family:Consolas,monospace">' + esc(d.device_id || "—") + "</div>" +
            '<div class="o-up-sub">' + sub + "</div></div>" +
          '<div><span class="o-dchip ' + (d.online ? "on" : "off") + '">' + (d.online ? "在线" : "离线") + "</span></div>" +
          '<div class="o-mono" style="color:var(--omuted)">' + esc(d.model_version || "—") + "</div>" +
          "<div style=\"font-size:11.5px;color:var(--omuted)\">" + fmtDTShort(d.last_seen) + "</div>" +
          '<div style="text-align:right"><button type="button" class="o-link" data-dv-cam="' + esc(d.device_id || "") + '">查看画面</button></div>' +
        "</div>";
      }).join("");
      $$("#oDvRows .o-dv-row").forEach(function (row) {
        var btn = row.querySelector("[data-dv-cam]");
        if (!btn) return;
        btn.addEventListener("click", function () {
          var dev = btn.getAttribute("data-dv-cam");
          var src = state.sources.filter(function (s) { return s.device_id === dev; })[0];
          if (src) openPlayback(src.source_id);
          else if (dev === liveDeviceId()) openLivePage();
          else toast("该设备暂无画面源");
        });
      });
    }

    var h = state.health || {}, cam = state.cam || {};
    var dbTxt = h.db_mode === "rds" ? "华为云 RDS" : (h.db_mode === "sqlite" ? "SQLite 兜底" : (h.db_mode || "—"));
    var cacheTxt = h.cache_mode === "redis" ? "华为云 Redis" : (h.cache_mode === "memory" ? "内存兜底" : (h.cache_mode || "—"));
    $("#oDvEnv").innerHTML =
      '<div class="o-kv-row"><span>部署形态</span><b>本地演示环境</b></div>' +
      '<div class="o-kv-row"><span>数据库</span><b>' + esc(dbTxt) + "</b></div>" +
      '<div class="o-kv-row"><span>缓存</span><b>' + esc(cacheTxt) + "</b></div>" +
      '<div class="o-kv-row"><span>回放源</span><b>' + state.sources.length + " 路</b></div>" +
      '<div class="o-kv-row"><span>判定链路</span><b>视觉单通道 · IMU 未接入</b></div>' +
      '<div class="o-kv-row"><span>服务状态</span><b class="' + (h.degraded ? "warn" : "ok") + '">' + (h.degraded ? "降级运行" : "正常") + "</b></div>";
  }

  /* ---------- 查看画面 ---------- */
  // 实时监控只接本地摄像头；上传视频一律进「视频回放」页。
  function openPlayback(sid) {
    if (!sid) { toast("画面源未知"); return; }
    go("upload");
    setTimeout(function () {
      try {
        if (typeof window.camSwitch === "function") window.camSwitch(sid, false);
        else toast("画面切换接口未就绪");
      } catch (e) {
        toast("画面切换失败：" + e.message);
      }
    }, 0);
  }
  function openLivePage() { go("live"); }
  function liveDeviceId() {
    return (state.camLive && state.camLive.device_id) || "";
  }

  /* ---------- 数据刷新 ---------- */
  function refreshAll() {
    Promise.all([
      safe(fetchJSON("/api/v1/stats")),
      safe(fetchJSON("/api/v1/alerts?status=all&limit=500")),
      safe(fetchJSON("/api/v1/devices")),
      safe(fetchJSON("/api/v1/health")),
      safe(fetchJSON("/api/v1/camera/health")),
      safe(fetchJSON("/api/v1/upload/items")),
      safe(fetchJSON("/api/v1/camera/sources")),
      safe(fetchJSON("/api/v1/camera/live"))
    ]).then(function (res) {
      state.stats = res[0] || state.stats || {};
      state.alerts = (res[1] && res[1].items) || state.alerts || [];
      // 设备页只保留在线设备：离线/正在连接的设备不展示。
      state.devices = (((res[2] && res[2].items) || state.devices || [])).filter(function (d) {
        return !!d.online;
      });
      state.health = res[3] || state.health || {};
      state.cam = res[4] || state.cam || {};
      state.uploadErr = !res[5];
      state.upload = res[5] || state.upload || {};
      state.sources = (res[6] && res[6].items) || state.sources || [];
      state.camLive = res[7] || state.camLive || {};
      renderAll();
    }).catch(function () {
      var up = $("#oOvUpdated");
      if (up) up.textContent = "接口异常";
    });
  }

  function renderAll() {
    renderSide();
    renderKpis();
    renderTrend();
    renderPending();
    renderDevices();
    var up = $("#oOvUpdated");
    if (up) up.textContent = fmtHM(Date.now());
    if (state.page === "upload" && state.upBuilt) renderUpload();
    if (state.page === "alerts" && state.alBuilt) renderAlertsPage();
    if (state.page === "analytics" && state.anBuilt) renderAnalytics();
    if (state.page === "devices" && state.dvBuilt) renderDevicesPage();
  }

  function renderSide() {
    var s = state.stats || {}, h = state.health || {};
    var degraded = h.db_mode !== "rds" || h.cache_mode !== "redis";
    var head = $("#oSideTitle");
    if (head) head.textContent = degraded ? "兜底运行中" : "系统运行正常";
    var dot = $(".o-side-card .o-sc-head i");
    if (dot) dot.classList.toggle("warn", degraded);
    var on = s.devices_online == null ? "—" : s.devices_online;
    var all = s.devices_total == null ? "—" : s.devices_total;
    $("#oSideDev").textContent = on + " / " + all;
    $("#oSideDb").textContent = h.db_mode === "rds" ? "RDS" : (h.db_mode || "—");
    $("#oSideCache").textContent = h.cache_mode === "redis" ? "Redis" : (h.cache_mode || "—");
    $("#oSideFoot").textContent = "最近检查 " + fmtHM(Date.now());
    var badge = $("#oNavBadge");
    var active = s.active_count || 0;
    if (badge) {
      badge.textContent = active;
      badge.hidden = !active;
    }
    var bellDot = $("#oBellDot");
    if (bellDot) bellDot.hidden = !active;
  }

  function renderKpis() {
    var s = state.stats || {};
    var today = s.today_total || 0;
    var active = s.active_count || 0;
    var avg = s.avg_ack_seconds;
    var devOn = s.devices_online || 0;
    var devAll = s.devices_total || state.devices.length || 0;
    var ackedToday = state.alerts.filter(function (a) { return isToday(a.ts) && a.status === "acked"; }).length;

    $("#oKTodayV").innerHTML = today + " <small>起</small>";
    $("#oKTodayF").innerHTML = '<span class="ok">✓ 已处置 ' + ackedToday + "</span> · 未处置 " + Math.max(0, today - ackedToday);

    $("#oKPendingV").innerHTML = active + " <small>条</small>";
    if (active === 0) {
      $("#oKPendingF").innerHTML = '<span class="ok">当前无待处置</span> · 告警均已闭环';
    } else {
      var byUrg = { 3: 0, 2: 0, 1: 0, 0: 0 };
      state.alerts.forEach(function (a) { if (a.status === "active") byUrg[a.urgency] = (byUrg[a.urgency] || 0) + 1; });
      $("#oKPendingF").innerHTML = '<span class="bad">紧急 ' + byUrg[3] + "</span> · 告警 " + byUrg[2] + " · 关注 " + byUrg[1];
    }

    // 13,498 秒 这种读数没人看得懂，按量级换成「3 小时 44 分」
    var ackTxt;
    if (avg == null) ackTxt = "—";
    else if (avg < 60) ackTxt = Math.round(avg) + " <small>秒</small>";
    else if (avg < 3600) ackTxt = Math.floor(avg / 60) + " <small>分 " + Math.round(avg % 60) + " 秒</small>";
    else ackTxt = Math.floor(avg / 3600) + " <small>小时 " + Math.round(avg % 3600 / 60) + " 分</small>";
    $("#oKAckV").innerHTML = ackTxt;
    $("#oKAckF").textContent = "已处置告警 · 触发到确认";

    $("#oKDevV").innerHTML = devOn + " <small>/ " + devAll + " 台</small>";
    $("#oKDevF").innerHTML = devAll
      ? '<span class="ok">实时摄像头在线</span> · 画面即在线'
      : '<span class="bad">暂无实时画面</span> · 不展示离线设备';
  }

  function renderPending() {
    var active = state.alerts.filter(function (a) { return a.status === "active"; })
      .sort(function (a, b) { return (b.urgency - a.urgency) || (b.ts - a.ts); });
    var recent = state.alerts.slice().sort(function (a, b) { return b.ts - a.ts; }).slice(0, 4);
    var cnt = $("#oPendCount");
    cnt.textContent = active.length;
    cnt.className = "o-pend-count" + (active.length ? "" : " zero");

    var html = "";
    if (!active.length) {
      html += '<div class="o-pend-empty">' + ICON.checkC + "当前无待处置告警 · 已全部处置</div>" +
        '<div class="o-pend-sub">最近告警（含已处置）</div>';
    }
    var rows = active.length ? active : recent;
    html += '<div class="o-pend-list">' + rows.map(function (a) {
      var u = a.urgency == null ? 0 : Number(a.urgency);
      var chip = '<span class="o-uchip u' + u + '">' + (URG_LABEL[u] || "告警") + " U" + u + "</span>";
      var status = a.status === "active"
        ? '<span class="o-uchip u3" style="background:#fdecec">待处置</span>'
        : '<span class="o-schip">已处置</span>';
      return '<div class="o-pend-row" data-alert="' + a.id + '">' + chip +
        '<div class="o-pr-main"><div class="o-pr-title">' +
          esc(alertLabel(a)) + " · " + esc(a.location || "位置未知") + " · " + esc(a.device_id || "") +
        '</div><div class="o-pr-meta">' + (a.people_count || 0) + " 人 · 置信度 " +
          Math.round((a.confidence || 0) * 100) + "% · " + fmtHM(a.ts) +
        '</div></div><div class="o-pr-side">' + status + ICON.chevR + "</div></div>";
    }).join("") + "</div>";
    $("#oPendList").innerHTML = html;
    $$("#oPendList .o-pend-row").forEach(function (row) {
      row.addEventListener("click", function () {
        state.selAlert = Number(row.getAttribute("data-alert"));
        go("alerts");
      });
    });

    var today = (state.stats && state.stats.today_total) || 0;
    var ackedToday = state.alerts.filter(function (a) { return isToday(a.ts) && a.status === "acked"; }).length;
    var pct = today ? Math.round(ackedToday / today * 100) : 0;
    $("#oPgNum").textContent = ackedToday + " / " + today + " · " + pct + "%";
    $("#oPgBar").style.width = pct + "%";
    var avg = state.stats && state.stats.avg_ack_seconds;
    $("#oPgAck").textContent = avg == null ? "—" : fmtDurSec(avg);
    var ackedAll = state.alerts.filter(function (a) { return a.status === "acked"; }).length;
    $("#oPgDone").textContent = ackedAll + " 条";
  }

  function renderDevices() {
    var devs = state.devices;
    var on = devs.filter(function (d) { return d.online; }).length;
    var total = devs.length;
    $("#oDevSub").textContent = "全部电梯设备 · 共 " + total + " 台";
    $("#oDevOn").textContent = on;
    $("#oDevAllN").textContent = total;
    $("#oDevBar").style.width = (total ? Math.round(on / total * 100) : 0) + "%";
    $("#oDevBar").style.background = on ? "#16a34a" : "#e5484d";

    $("#oDevList").innerHTML = devs.map(function (d) {
      return '<div class="o-dev-item"><span class="o-dev-name">' + esc(d.device_id || "—") + "</span>" +
        '<span class="o-dchip ' + (d.online ? "on" : "off") + '">' + (d.online ? "在线" : "离线") + "</span>" +
        '<span class="o-dev-seen">' + fmtHM(d.last_seen) + "</span></div>";
    }).join("");

    var strip = $("#oDevStrip");
    var offCount = total - on;
    if (offCount > 0 && total > 0) {
      var latest = devs.reduce(function (m, d) { return Math.max(m, Number(d.last_seen) || 0); }, 0);
      strip.hidden = false;
      strip.style.background = "";
      strip.style.color = "";
      strip.innerHTML = ICON.alertT + "<span>" + offCount + " 台设备无实时画面 · 最近画面 " + fmtHM(latest) +
        " · 请检查边缘网关网络与供电</span><span class=\"o-strip-tag\">需检查</span>";
    } else if (total > 0) {
      strip.hidden = false;
      strip.style.background = "var(--ogreen-bg)";
      strip.style.color = "var(--ogreen)";
      strip.innerHTML = ICON.checkC + "<span>实时摄像头在线 · 画面正常</span>";
    } else {
      strip.hidden = true;
    }
  }

  /* ---------- 视觉事件 ---------- */
  window.addEventListener("prodash:vision", function (e) {
    var v = e.detail;
    state.vision = v;
    if (v && v.mode && v.mode !== "idle") {
      state.series.push({
        t: Date.now(),
        fall: num(v.fall_prob),
        door: num(v.door_approach),
        crowd: num(v.crowded)
      });
      if (state.series.length > 900) state.series.shift();
    }
    if (state.page === "live" || state.page === "upload") renderJudge(v);
  });

  /* ---------- 启动 ---------- */
  window.__OPS_GO__ = go;
  var booted = false;

  function startApp() {
    if (booted) return;
    booted = true;
    // 登录后才启动摄像头 / 视频引擎
    if (typeof window.__OPS_START_MEDIA__ === "function") window.__OPS_START_MEDIA__();
    buildShell();
    go("overview");
    refreshAll();
    setInterval(refreshAll, 5000);
    setInterval(function () {
      var el = $("#oClock");
      if (el) el.textContent = fmtDT(new Date());
    }, 1000);
    var clock = $("#oClock");
    if (clock) clock.textContent = fmtDT(new Date());
  }
  window.__OPS_BOOT__ = startApp;

  // 已登录则直接进入；未登录时由 auth.js 在登录成功后调用 __OPS_BOOT__。
  if (!window.__OPS_AUTH__ || window.__OPS_AUTH__.isAuthenticated()) startApp();
})();
