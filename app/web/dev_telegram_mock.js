// Development/test stand-in for https://telegram.org/js/telegram-web-app.js.
// Served ONLY by `python -m app devserver`. The launch data below is genuinely signed
// (with the dev server's fake bot token) and verified server-side like production data.
(function () {
  "use strict";
  var params = new URLSearchParams(location.search);
  var dark = params.get("theme")
    ? params.get("theme") === "dark"
    : !(window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches);
  var initData = __INIT_DATA__;
  if (params.get("tg") === "none") return; // simulate "opened outside Telegram"
  if (params.get("tg") === "bad") initData = initData.replace(/hash=[0-9a-f]{4}/, "hash=0000");
  var version = params.get("tgver") || "8.0";
  var handlers = {};
  var calls = [];
  function record(name, arg) {
    calls.push({ name: name, arg: arg === undefined ? null : arg, t: Date.now() });
  }
  function emit(event, data) {
    (handlers[event] || []).slice().forEach(function (fn) {
      try { fn.call(WebApp, data); } catch (e) { console.error(e); }
    });
  }
  var themeDark = {
    bg_color: "#17212b", text_color: "#f5f5f5", hint_color: "#708499",
    link_color: "#6ab3f3", button_color: "#5288c1", button_text_color: "#ffffff",
    secondary_bg_color: "#232e3c", header_bg_color: "#17212b", accent_text_color: "#6ab2f2",
    section_bg_color: "#17212b", subtitle_text_color: "#708499", destructive_text_color: "#ec3942"
  };
  var themeLight = {
    bg_color: "#ffffff", text_color: "#000000", hint_color: "#999999",
    link_color: "#2481cc", button_color: "#2481cc", button_text_color: "#ffffff",
    secondary_bg_color: "#efeff3", header_bg_color: "#ffffff", accent_text_color: "#2481cc",
    section_bg_color: "#ffffff", subtitle_text_color: "#999999", destructive_text_color: "#ff3b30"
  };
  function cmp(a, b) {
    var x = a.split("."), y = b.split(".");
    for (var i = 0; i < Math.max(x.length, y.length); i++) {
      var d = (parseInt(x[i] || "0", 10)) - (parseInt(y[i] || "0", 10));
      if (d) return d;
    }
    return 0;
  }
  var safeTop = parseInt(params.get("safetop") || "0", 10);
  var contentTop = parseInt(params.get("contenttop") || "0", 10);
  var BackButton = {
    isVisible: false,
    show: function () { this.isVisible = true; record("BackButton.show"); return this; },
    hide: function () { this.isVisible = false; record("BackButton.hide"); return this; },
    onClick: function (fn) { (handlers.backButtonClicked = handlers.backButtonClicked || []).push(fn); return this; },
    offClick: function (fn) {
      handlers.backButtonClicked = (handlers.backButtonClicked || []).filter(function (f) { return f !== fn; });
      return this;
    }
  };
  var WebApp = {
    initData: initData,
    initDataUnsafe: {},
    version: version,
    platform: params.get("platform") || "ios",
    colorScheme: dark ? "dark" : "light",
    themeParams: dark ? themeDark : themeLight,
    isExpanded: true,
    viewportHeight: window.innerHeight,
    viewportStableHeight: window.innerHeight,
    safeAreaInset: { top: safeTop, bottom: parseInt(params.get("safebottom") || "0", 10), left: 0, right: 0 },
    contentSafeAreaInset: { top: contentTop, bottom: 0, left: 0, right: 0 },
    isClosingConfirmationEnabled: false,
    isVerticalSwipesEnabled: true,
    BackButton: BackButton,
    HapticFeedback: {
      impactOccurred: function (s) { record("haptic.impact", s); return this; },
      notificationOccurred: function (s) { record("haptic.notification", s); return this; },
      selectionChanged: function () { record("haptic.selection"); return this; }
    },
    MainButton: { show: function () {}, hide: function () {}, setText: function () {}, onClick: function () {}, offClick: function () {} },
    isVersionAtLeast: function (v) { return cmp(version, v) >= 0; },
    ready: function () { record("ready"); },
    expand: function () { record("expand"); },
    close: function () { record("close"); },
    onEvent: function (e, fn) { (handlers[e] = handlers[e] || []).push(fn); },
    offEvent: function (e, fn) { handlers[e] = (handlers[e] || []).filter(function (f) { return f !== fn; }); },
    setHeaderColor: function (c) { record("setHeaderColor", c); },
    setBackgroundColor: function (c) { record("setBackgroundColor", c); },
    setBottomBarColor: function (c) { record("setBottomBarColor", c); },
    enableClosingConfirmation: function () { this.isClosingConfirmationEnabled = true; record("closingConfirmation", true); },
    disableClosingConfirmation: function () { this.isClosingConfirmationEnabled = false; record("closingConfirmation", false); },
    disableVerticalSwipes: function () { this.isVerticalSwipesEnabled = false; record("verticalSwipes", false); },
    enableVerticalSwipes: function () { this.isVerticalSwipesEnabled = true; record("verticalSwipes", true); },
    openLink: function (url) { record("openLink", url); },
    openTelegramLink: function (url) { record("openTelegramLink", url); },
    downloadFile: function (p, cb) { record("downloadFile", p); if (cb) cb(true); },
    showAlert: function (m, cb) { record("showAlert", m); if (cb) cb(); },
    showConfirm: function (m, cb) { record("showConfirm", m); if (cb) cb(true); }
  };
  try {
    var parsed = new URLSearchParams(initData);
    WebApp.initDataUnsafe = { user: JSON.parse(parsed.get("user") || "null"), auth_date: parsed.get("auth_date") };
  } catch (e) { /* ignore */ }
  var root = document.documentElement.style;
  root.setProperty("--tg-safe-area-inset-top", safeTop + "px");
  root.setProperty("--tg-content-safe-area-inset-top", contentTop + "px");
  window.Telegram = { WebApp: WebApp };
  window.__tgMock = {
    calls: calls,
    emit: emit,
    setTheme: function (scheme) {
      WebApp.colorScheme = scheme;
      WebApp.themeParams = scheme === "dark" ? themeDark : themeLight;
      emit("themeChanged");
    },
    back: function () { emit("backButtonClicked"); }
  };
})();
