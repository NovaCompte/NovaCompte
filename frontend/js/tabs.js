/**
 * Page navigation: the sidebar buttons (.tab-bar button[data-tab]) show one .tab-panel at a time.
 * The current page is mirrored in the URL hash (#transactions), so a reload or the browser
 * back button lands on the same page. Each page keeps its own scroll position.
 * Exposes window.activateTab so other modules (help buttons...) can switch pages, and
 * window.onTabShown so each page loads its data when it is shown instead of at startup.
 */

/** Scroll position of the main area per page id, restored when coming back to a page. */
const tabScrollPositions = {};

/** Handlers registered with onTabShown, per page id. */
const tabShownHandlers = {};

/** Pages shown at least once, so a handler can tell its first showing from the next ones. */
const tabsShownOnce = new Set();

/**
 * Run a handler each time a page is shown (sidebar click, URL hash, activateTab).
 * Pages load lazily this way: at startup only the visible page fetches its data, where every
 * page used to render at DOMContentLoaded, hidden or not, and slowed the first display.
 * @param {string} tabId id of the .tab-panel
 * @param {(info: {first: boolean}) => void} handler receives first = true on the first showing
 */
function onTabShown(tabId, handler) {
    (tabShownHandlers[tabId] ??= []).push(handler);
}

/**
 * URL hash of a page: "tab-transactions" becomes "#transactions".
 * @param {string} tabId
 * @returns {string}
 */
function tabHash(tabId) {
    return `#${tabId.replace(/^tab-/, "")}`;
}

/**
 * Sidebar button of the page named by the current URL hash, if any.
 * @returns {HTMLButtonElement|null}
 */
function tabButtonFromHash() {
    const name = window.location.hash.slice(1);
    if (!/^[a-z]+$/.test(name)) {
        return null;
    }
    return document.querySelector(`.tab-bar button[data-tab="tab-${name}"]`);
}

/**
 * Show one page and mark its sidebar button active.
 * Runs the page's onTabShown handlers, unless options.notify is false: a caller that renders
 * the page itself (opening Transactions on one account) passes it to avoid a second load.
 * It does not fire the button's click listeners.
 * @param {string} tabId id of the .tab-panel to show (the button's data-tab)
 * @param {{notify?: boolean}} [options]
 */
function activateTab(tabId, options = {}) {
    const main = document.getElementById("app-main");
    const previous = document.querySelector(".tab-panel.active");
    if (main && previous && previous.id !== tabId) {
        tabScrollPositions[previous.id] = main.scrollTop;
    }
    document.querySelectorAll(".tab-bar button[data-tab]").forEach((button) => {
        const active = button.dataset.tab === tabId;
        button.classList.toggle("active", active);
        if (active) {
            button.setAttribute("aria-current", "page");
        } else {
            button.removeAttribute("aria-current");
        }
    });
    document.querySelectorAll(".tab-panel").forEach((panel) =>
        panel.classList.toggle("active", panel.id === tabId)
    );
    if (main && (!previous || previous.id !== tabId)) {
        main.scrollTop = tabScrollPositions[tabId] ?? 0;
    }
    if (window.location.hash !== tabHash(tabId)) {
        // replaceState on the first page keeps "back" from stopping on an empty hash.
        if (window.location.hash) {
            window.location.hash = tabHash(tabId);
        } else {
            window.history.replaceState(null, "", tabHash(tabId));
        }
    }
    const first = !tabsShownOnce.has(tabId);
    tabsShownOnce.add(tabId);
    if (options.notify === false) {
        return;
    }
    for (const handler of tabShownHandlers[tabId] ?? []) {
        try {
            handler({ first });
        } catch (error) {
            console.error(error);
        }
    }
}

/**
 * Wire every .tab-bar button that has a data-tab to show its page, follow the URL hash
 * (reload, back and forward buttons) and open the page named by the hash at startup, or
 * else the page marked active in the HTML (Summary), so its onTabShown handlers load it.
 * Buttons without data-tab (the theme toggle) are left alone.
 */
function initTabs() {
    document.querySelectorAll(".tab-bar button[data-tab]").forEach((button) => {
        button.addEventListener("click", () => activateTab(button.dataset.tab));
    });

    // A real click, so the modules that load their data on click do it too.
    const followHash = () => {
        const button = tabButtonFromHash();
        if (button && !button.classList.contains("active")) {
            button.click();
        }
    };
    window.addEventListener("hashchange", followHash);
    // Deferred: the other modules attach their listeners and handlers during DOMContentLoaded.
    setTimeout(() => {
        const button = tabButtonFromHash();
        if (button && !button.classList.contains("active")) {
            button.click();
            return;
        }
        const active = document.querySelector(".tab-panel.active");
        if (active) {
            activateTab(active.id);
        }
    }, 0);
}

window.activateTab = activateTab;
window.onTabShown = onTabShown;
document.addEventListener("DOMContentLoaded", initTabs);
