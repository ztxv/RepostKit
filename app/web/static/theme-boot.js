/* RepostKit — paints the saved appearance before the app starts, so there is no flash of
   the default theme. Loaded synchronously from <head> (same origin, allowed by the CSP).
   Mirrors resolveScheme() in src/lib/theme.ts; the app re-applies the server-side choice
   as soon as it has loaded. */
(function () {
  try {
    var root = document.documentElement;
    var saved = {};
    try {
      saved = JSON.parse(window.localStorage.getItem("rk.appearance") || "{}") || {};
    } catch (e) {
      saved = {};
    }
    var family = ["obsidian", "glacier", "studio"].indexOf(saved.family) >= 0 ? saved.family : "obsidian";
    var mode = ["light", "dark", "system"].indexOf(saved.mode) >= 0 ? saved.mode : "system";
    var scheme = mode;
    if (mode === "system") {
      var wa = window.Telegram && window.Telegram.WebApp;
      if (wa && wa.initData && (wa.colorScheme === "light" || wa.colorScheme === "dark")) scheme = wa.colorScheme;
      else scheme = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    }
    root.setAttribute("data-family", family);
    root.setAttribute("data-theme", scheme);
    try {
      if (window.localStorage.getItem("rk.nav") === "collapsed") root.setAttribute("data-nav", "collapsed");
    } catch (e) {
      /* ignore */
    }
  } catch (e) {
    /* never block startup */
  }
})();
