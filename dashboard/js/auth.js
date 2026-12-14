/* ============================================================
 * auth.js — 后台登录门禁（演示）
 * ------------------------------------------------------------
 * 管理员账号：root / root
 * 会话写在 sessionStorage：关闭标签页即失效，刷新页面保持登录。
 *
 * 注意：这是前端的演示门禁，不是服务端鉴权；接口本身仍按原样
 * 开放。若要用于真实环境，需要把登录与权限校验放到服务端。
 * ============================================================ */
(function () {
  "use strict";

  var USER = "root";
  var PASS = "root";
  var KEY = "elevator-ops-auth";
  var MAX_AGE = 12 * 60 * 60 * 1000; // 12 小时

  function readSession() {
    try {
      var raw = sessionStorage.getItem(KEY);
      if (!raw) return null;
      var data = JSON.parse(raw);
      if (!data || data.user !== USER || !data.ts) return null;
      if (Date.now() - Number(data.ts) > MAX_AGE) return null;
      return data;
    } catch (e) {
      return null;
    }
  }

  function isAuthenticated() { return !!readSession(); }
  function username() { var s = readSession(); return s ? s.user : ""; }

  function screenEl() { return document.getElementById("loginScreen"); }

  function setError(msg) {
    var el = document.getElementById("loginError");
    if (!el) return;
    el.textContent = msg || "";
    if (!msg) return;
    el.classList.remove("show");
    // 重新触发抖动动画
    void el.offsetWidth;
    el.classList.add("show");
  }

  function showLogin() {
    document.documentElement.classList.remove("is-authed");
    var screen = screenEl();
    if (!screen) return;
    screen.hidden = false;
    screen.classList.remove("leaving");
    var pass = document.getElementById("loginPass");
    if (pass) {
      pass.value = "";
      setTimeout(function () { pass.focus(); }, 40);
    }
  }

  function finishLogin() {
    var screen = screenEl();
    if (screen) {
      screen.classList.add("leaving");
      setTimeout(function () {
        screen.hidden = true;
        screen.classList.remove("leaving");
      }, 320);
    }
    if (typeof window.__OPS_BOOT__ === "function") window.__OPS_BOOT__();
  }

  function attemptLogin() {
    var userEl = document.getElementById("loginUser");
    var passEl = document.getElementById("loginPass");
    var user = userEl ? String(userEl.value || "").trim() : "";
    var pass = passEl ? String(passEl.value || "") : "";
    if (!user || !pass) {
      setError("请输入账号和密码");
      if (!user && userEl) userEl.focus();
      else if (passEl) passEl.focus();
      return;
    }
    if (user !== USER || pass !== PASS) {
      setError("账号或密码错误，请重新输入");
      if (passEl) { passEl.value = ""; passEl.focus(); }
      return;
    }
    try { sessionStorage.setItem(KEY, JSON.stringify({ user: USER, ts: Date.now() })); } catch (e) {}
    setError("");
    var btn = document.getElementById("loginSubmit");
    if (btn) btn.disabled = true;
    finishLogin();
  }

  function logout() {
    try { sessionStorage.removeItem(KEY); } catch (e) {}
    // 重新加载，确保所有页面状态与定时器一起复位
    window.location.reload();
  }

  function bind() {
    var screen = screenEl();
    if (!screen) return;
    if (isAuthenticated()) {
      document.documentElement.classList.add("is-authed");
      screen.hidden = true;
      return;
    }
    showLogin();

    var form = document.getElementById("loginForm");
    if (form) {
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        attemptLogin();
      });
    }
    var passEl = document.getElementById("loginPass");
    var userEl = document.getElementById("loginUser");
    [userEl, passEl].forEach(function (el) {
      if (!el) return;
      el.addEventListener("input", function () {
        if (el === passEl) { /* 保留 */ }
        setError("");
      });
    });
    var eye = document.getElementById("loginEye");
    if (eye && passEl) {
      eye.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var show = passEl.type === "password";
        passEl.type = show ? "text" : "password";
        eye.setAttribute("aria-label", show ? "隐藏密码" : "显示密码");
        var showIcon = document.getElementById("loginEyeShow");
        var hideIcon = document.getElementById("loginEyeHide");
        if (showIcon) showIcon.hidden = show;
        if (hideIcon) hideIcon.hidden = !show;
        passEl.focus();
      });
    }
  }

  window.__OPS_AUTH__ = {
    isAuthenticated: isAuthenticated,
    getUsername: username,
    logout: logout,
    login: attemptLogin
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();
