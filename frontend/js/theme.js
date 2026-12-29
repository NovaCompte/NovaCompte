/**
 * Light/dark theme, display density and discreet mode. Each choice is stored server-side
 * (settings "theme", "density" and "privacy") and in localStorage, so the inline script in
 * index.html can apply it before first paint. Without a saved choice the system preference
 * decides the theme, the density is compact and amounts are shown. The setting
 * "privacy_on_unlock" (Options > Affichage) asks lock.js to hide the amounts after every unlock.
 */

/**
 * Settings the user changed on this page. A saved value that arrives after the click (slow
 * server) is older than the choice and must not undo it (the eye button would show the amounts
 * again).
 */
const chosenHere = new Set();

/**
 * Apply a theme to the page, remember it locally, update the toggle button and
 * announce it with a "theme:changed" event (charts redraw on it: a canvas does not follow CSS).
 * @param {"light"|"dark"} theme
 */
function applyTheme(theme) {
    const changed = document.documentElement.getAttribute("data-theme") !== theme;
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("theme", theme);
    renderThemeToggle(theme);
    if (changed) {
        document.dispatchEvent(new CustomEvent("theme:changed", { detail: { theme } }));
    }
}

/**
 * Make the toggle button name the theme it switches to, with the matching icon.
 * @param {"light"|"dark"} theme the theme currently applied
 */
function renderThemeToggle(theme) {
    const button = document.getElementById("theme-toggle-button");
    if (!button) {
        return;
    }
    const label = theme === "dark" ? window.t("Thème clair") : window.t("Thème sombre");
    const text = document.createElement("span");
    text.className = "nav-text";
    text.textContent = label;
    button.replaceChildren(window.ui.icon(theme === "dark" ? "sun" : "moon"), text);
    button.title = label;
}

/**
 * Wire the theme toggle button, then load the saved theme from the server.
 */
async function initTheme() {
    renderThemeToggle(document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light");
    const button = document.getElementById("theme-toggle-button");
    if (button) {
        button.addEventListener("click", async () => {
            const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
            chosenHere.add("theme");
            applyTheme(next);
            try {
                await window.api.setSetting("theme", next);
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    }

    try {
        const setting = await window.api.getSetting("theme");
        if (!chosenHere.has("theme") && (setting.value === "light" || setting.value === "dark")) {
            applyTheme(setting.value);
        }
    } catch (error) {
        // No theme saved server-side yet; keep whatever localStorage/the inline
        // head script already applied.
    }
}

/** Densities offered in Options > Affichage; "compact" is the default. */
const DENSITIES = ["compact", "comfortable"];

/**
 * Apply a display density (the CSS spacing tokens follow :root[data-density]) and remember it
 * locally, so the inline script in index.html applies it before first paint.
 * @param {"compact"|"comfortable"} density
 */
function applyDensity(density) {
    const value = DENSITIES.includes(density) ? density : "compact";
    document.documentElement.setAttribute("data-density", value);
    localStorage.setItem("density", value);
    const select = document.getElementById("density-select");
    if (select) {
        select.value = value;
    }
}

/**
 * Load the saved density (setting "density") and wire the Options > Affichage select.
 * Without a saved choice the page stays compact.
 */
async function initDensity() {
    const select = document.getElementById("density-select");
    if (select) {
        select.value = document.documentElement.getAttribute("data-density") || "compact";
        select.addEventListener("change", async () => {
            chosenHere.add("density");
            applyDensity(select.value);
            try {
                await window.api.setSetting("density", select.value);
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    }
    try {
        const setting = await window.api.getSetting("density");
        if (!chosenHere.has("density") && DENSITIES.includes(setting.value)) {
            applyDensity(setting.value);
        }
    } catch (error) {
        // Server unreachable: keep the locally remembered density.
    }
}

/**
 * Apply the discreet mode: with "on", the CSS rules on :root[data-privacy="on"] blur every
 * amount (balances, totals, report cells, charts). The choice is remembered locally so the
 * inline script in index.html blurs before first paint: amounts never flash at start-up.
 * Every eye button (class privacy-toggle) follows the state.
 * @param {boolean} on
 */
function applyPrivacy(on) {
    document.documentElement.setAttribute("data-privacy", on ? "on" : "off");
    try {
        localStorage.setItem("privacy", on ? "on" : "off");
    } catch (error) {
        // Storage unavailable: the mode still applies to this page.
    }
    renderPrivacyToggles(on);
}

/**
 * Make each eye button name the action it performs, with the matching icon: a crossed eye to
 * hide the amounts, an open eye to show them again. The sidebar button also gets its text.
 * @param {boolean} on whether the amounts are currently hidden
 */
function renderPrivacyToggles(on) {
    const label = on ? window.t("Afficher les montants") : window.t("Masquer les montants");
    for (const button of document.querySelectorAll(".privacy-toggle")) {
        const nodes = [window.ui.icon(on ? "eye" : "eye-off")];
        if (button.querySelector(".nav-text")) {
            const text = document.createElement("span");
            text.className = "nav-text";
            text.textContent = label;
            nodes.push(text);
        } else {
            button.setAttribute("aria-label", label);
        }
        button.replaceChildren(...nodes);
        button.title = label;
        button.setAttribute("aria-pressed", on ? "true" : "false");
    }
}

/**
 * Wire the eye buttons and load the saved discreet mode (setting "privacy").
 * Without a saved choice the locally remembered state (or "shown") is kept.
 */
async function initPrivacy() {
    renderPrivacyToggles(document.documentElement.getAttribute("data-privacy") === "on");
    for (const button of document.querySelectorAll(".privacy-toggle")) {
        button.addEventListener("click", async () => {
            const next = document.documentElement.getAttribute("data-privacy") !== "on";
            chosenHere.add("privacy");
            applyPrivacy(next);
            try {
                await window.api.setSetting("privacy", next ? "on" : "off");
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    }
    try {
        const setting = await window.api.getSetting("privacy");
        if (!chosenHere.has("privacy") && (setting.value === "on" || setting.value === "off")) {
            applyPrivacy(setting.value === "on");
        }
    } catch (error) {
        // Nothing saved server-side yet, or server unreachable: keep the local state.
    }
}

/**
 * Wire the Options > Affichage select "Montants au deverrouillage" (setting
 * "privacy_on_unlock", "on" or "off"). With "on", lock.js turns the discreet mode on after
 * every unlock, before the page reloads. Without a saved choice the select shows "off": the
 * amounts keep the state they had when NovaCompte was last used.
 */
async function initPrivacyOnUnlock() {
    const select = document.getElementById("privacy-unlock-select");
    if (!select) {
        return;
    }
    select.addEventListener("change", async () => {
        chosenHere.add("privacy_on_unlock");
        try {
            await window.api.setSetting("privacy_on_unlock", select.value);
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
    try {
        const setting = await window.api.getSetting("privacy_on_unlock");
        if (!chosenHere.has("privacy_on_unlock")) {
            select.value = setting.value === "on" ? "on" : "off";
        }
    } catch (error) {
        // Server unreachable: the select keeps its default.
    }
}

/**
 * Wire the Options > Affichage select "Langue" (setting "language", "fr" or "en"). The choice is
 * also remembered in the browser, which the lock screen reads before the base is open, and the
 * page reloads to show it. A browser that remembers another language than the base follows the
 * base, except for a language just chosen on the lock screen or at the first start: that one is
 * saved in the base. A base without a language takes the one shown.
 */
async function initLanguage() {
    const select = document.getElementById("language-select");
    if (!select) {
        return;
    }
    select.value = window.i18n.lang;
    select.addEventListener("change", async () => {
        chosenHere.add("language");
        try {
            await window.api.setSetting("language", select.value);
        } catch (error) {
            select.value = window.i18n.lang;
            window.showToast(error.message, true);
            return;
        }
        if (window.i18n.remember(select.value)) {
            window.location.reload();
        }
    });
    try {
        const setting = await window.api.getSetting("language");
        const pending = window.i18n.takePending();
        if (pending === window.i18n.lang ? setting.value !== pending : !setting.value && window.i18n.lang !== "fr") {
            await window.api.setSetting("language", window.i18n.lang);
            return;
        }
        if (!chosenHere.has("language") && setting.value && window.i18n.remember(setting.value)) {
            window.location.reload();
        }
    } catch (error) {
        // Server unreachable: keep the language remembered by the browser.
    }
}

document.addEventListener("DOMContentLoaded", initTheme);
document.addEventListener("DOMContentLoaded", initLanguage);
document.addEventListener("DOMContentLoaded", initDensity);
document.addEventListener("DOMContentLoaded", initPrivacy);
document.addEventListener("DOMContentLoaded", initPrivacyOnUnlock);
