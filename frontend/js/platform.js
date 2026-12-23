/**
 * Which system NovaCompte runs on, so that the page names the right windows and buttons.
 *
 * The server says it in /health (api.js, applyServerMode, hands the answer to learn). On a Mac the
 * body takes the class "mac": the CSS then hides the texts flagged "windows-only" and shows those
 * flagged "mac-only". Until the answer comes, and on any other system, the page keeps the Windows wording.
 */
(function () {
    "use strict";

    let system = "windows";
    let settle;

    /** Resolved once the server has answered, or could not: is() no longer changes after it. */
    const ready = new Promise((resolve) => {
        settle = resolve;
    });

    /**
     * Take the platform out of an answer of /health.
     * @param {object|null} health the answer, null when there was none
     */
    function learn(health) {
        if (health && typeof health.platform === "string") {
            system = health.platform;
            document.body.classList.toggle("mac", system === "mac");
        }
        settle();
    }

    /**
     * Tell whether NovaCompte runs on the given system.
     * @param {"windows"|"mac"|"linux"} name
     * @returns {boolean}
     */
    function is(name) {
        return system === name;
    }

    window.platform = { is, learn, ready };
})();
