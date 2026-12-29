/**
 * Announcement of a new version: the question asked once above the page, the line at the foot
 * of the menu, and the switch of Options > A propos that changes the answer.
 *
 * The answer is the setting "update_notice" ("on" or "off"). The server alone asks GitHub, once
 * a day at most and only with "on" (backend/services/update_notice.py); this file shows what
 * GET /updates/notice says. Nothing here is urgent: a failure to read leaves everything hidden.
 */
(function () {
    "use strict";

    const SETTING = "update_notice";

    /** Whether the server runs in Docker server mode: an update is then a new image, not an installer. */
    let serverMode = false;

    /** Count of the reads and answers: a reply older than the last one is dropped (see refresh). */
    let turn = 0;

    /**
     * Show the question, the switch and the announcement of one state.
     * @param {{choice: ("on"|"off"|null), latest: (string|null), newer: boolean, url: (string|null)}} notice
     */
    function render(notice) {
        document.getElementById("update-question").hidden = notice.choice !== null;
        const toggle = document.getElementById("update-notice-toggle");
        toggle.checked = notice.choice === "on";
        toggle.disabled = false;

        const link = document.getElementById("update-notice-link");
        const announced = notice.choice === "on" && notice.newer && String(notice.url).startsWith("https://github.com/");
        link.hidden = !announced;
        if (!announced) {
            return;
        }
        const label = window.t("Version {version} disponible", { version: notice.latest });
        document.getElementById("update-notice-text").textContent = label;
        link.href = notice.url;
        link.title = serverMode ? `${label}. ${window.t("Mettez à jour l'image du serveur.")}` : label;
        link.setAttribute("aria-label", link.title);
    }

    /**
     * Read the state from the server and show it. The reply can take a few seconds (the server
     * may be asking GitHub): it is dropped when the user answered meanwhile, or it would undo
     * that answer on the screen.
     * @returns {Promise<void>}
     */
    async function refresh() {
        turn += 1;
        const mine = turn;
        try {
            const notice = await window.api.getUpdateNotice();
            if (mine === turn) {
                render(notice);
            }
        } catch {
            // Locked or unreachable: the page already says it, and the next load asks again.
        }
    }

    /**
     * Save the answer, then show it. When the save fails the question stays and the switch goes
     * back to its former position, so that the screen never shows an answer that was not kept.
     * @param {boolean} agreed
     * @param {string} [message] sentence confirming the answer
     * @returns {Promise<void>}
     */
    async function answer(agreed, message) {
        const controls = ["update-question-yes", "update-question-no", "update-notice-toggle"].map((id) => document.getElementById(id));
        turn += 1;
        controls.forEach((control) => { control.disabled = true; });
        try {
            await window.api.setSetting(SETTING, agreed ? "on" : "off");
            render({ choice: agreed ? "on" : "off", latest: null, newer: false, url: null });
            if (message) {
                window.showToast(message);
            }
            if (agreed) {
                refresh();
            }
        } catch (error) {
            document.getElementById("update-notice-toggle").checked = !agreed;
            window.showToast(error.message, true);
        } finally {
            controls.forEach((control) => { control.disabled = false; });
        }
    }

    /**
     * Wire the controls and read the state, when there is a public repository to ask
     * (GET /health, "update_check"). Otherwise the question and the announcement stay hidden.
     * @returns {Promise<void>}
     */
    async function init() {
        let health;
        try {
            health = await window.api.getHealth();
        } catch {
            return;
        }
        if (!health || health.update_check !== true) {
            return;
        }
        serverMode = health.server_mode === true;
        document.getElementById("update-question-yes").addEventListener("click", () => {
            answer(true, window.t("C'est noté : une nouvelle version sera annoncée en bas du menu."));
        });
        document.getElementById("update-question-no").addEventListener("click", () => {
            answer(false, window.t("C'est noté. Pour changer d'avis : Options, « À propos »."));
        });
        document.getElementById("update-notice-toggle").addEventListener("change", (event) => answer(event.target.checked));
        await refresh();
    }

    document.addEventListener("DOMContentLoaded", init);
})();
