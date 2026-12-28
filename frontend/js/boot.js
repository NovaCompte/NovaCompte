// Loaded in <head>, before the page is drawn. A file rather than an inline script: the content
// security policy (backend/security/headers.py) only allows scripts from files.
// Applied before first paint so the page never flashes the wrong theme or sidebar width.
(function () {
    var root = document.documentElement;
    // Language of the interface (frontend/js/i18n.js): French unless English was chosen.
    root.setAttribute("lang", localStorage.getItem("language") === "en" ? "en" : "fr");
    var theme = localStorage.getItem("theme");
    if (theme !== "light" && theme !== "dark") {
        theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    root.setAttribute("data-theme", theme);
    var sidebar = localStorage.getItem("sidebar");
    if (sidebar !== "expanded" && sidebar !== "collapsed") {
        sidebar = window.innerWidth < 1180 ? "collapsed" : "expanded";
    }
    root.setAttribute("data-sidebar", sidebar);
    // Display density (Options > Affichage), compact unless "comfortable" was chosen.
    root.setAttribute("data-density", localStorage.getItem("density") === "comfortable" ? "comfortable" : "compact");
    // Discreet mode (eye button): amounts stay blurred from the very first paint.
    root.setAttribute("data-privacy", localStorage.getItem("privacy") === "on" ? "on" : "off");
})();
