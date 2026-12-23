/**
 * One register of what would be lost if the page went away now.
 *
 * A browser asks before leaving through the beforeunload event. The window of the Mac application
 * has no such question: it reads window.unsaved.any() before quitting. Both rely on this register,
 * so a screen that holds unsaved input declares it here, once.
 */
(function () {
    "use strict";

    /** @type {Map<string, function(): boolean>} what each screen answers to "anything unsaved?" */
    const checks = new Map();

    /**
     * Declare a screen that can tell by itself whether it holds unsaved input.
     * @param {string} id name of the screen; declaring it again replaces the previous check
     * @param {(function(): boolean)|null} check null to forget the screen
     */
    function watch(id, check) {
        if (check) checks.set(id, check);
        else checks.delete(id);
    }

    /**
     * Declare or withdraw something unsaved.
     * @param {string} id name of the screen
     * @param {boolean} on
     */
    function set(id, on) {
        watch(id, on ? () => true : null);
    }

    /**
     * Tell whether anything would be lost. A check that fails counts as nothing: it must not hide the others.
     * @returns {boolean}
     */
    function any() {
        return [...checks.values()].some((check) => {
            try {
                return Boolean(check());
            } catch (error) {
                console.warn("unsaved check failed", error);
                return false;
            }
        });
    }

    window.addEventListener("beforeunload", (event) => {
        if (any()) {
            event.preventDefault();
            event.returnValue = "";
        }
    });

    window.unsaved = { set, watch, any };
})();
