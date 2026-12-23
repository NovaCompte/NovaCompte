/**
 * Presence signal: tells the server that a NovaCompte page is open, so that the application
 * started by the Windows launcher can stop when its last page is closed.
 *
 * Each page load draws a random id and sends it, as a small JSON body, with every signal: the
 * server tells the pages apart, so closing one window never stops it while another is open.
 * A heartbeat (POST /app/heartbeat) goes out at load, then every 20 s, whether the application
 * is locked or not (the lock screen is a page too). When the page goes away (pagehide, which
 * also fires on a reload) a beacon (POST /app/closing) goes out: when it was the last page, the
 * server waits 10 s for a new heartbeat before stopping. A page restored from the back/forward
 * cache sends a heartbeat at once, since its timer was frozen.
 *
 * Loaded before lock.js and independent of api.js: these routes need no session, and a refused
 * or failed signal is ignored (the next one is sent anyway). Nothing here touches the idle
 * lock: only the activity signal of lock.js does.
 */
(function () {
    "use strict";

    const HEARTBEAT_URL = "/app/heartbeat";
    const CLOSING_URL = "/app/closing";
    const HEARTBEAT_INTERVAL_MS = 20000;
    const JSON_TYPE = "application/json";
    const FALLBACK_ID_LENGTH = 32;

    /**
     * Draw the id of this page load: a random UUID, or random hexadecimal digits where
     * crypto.randomUUID does not exist (it needs a secure context). Only letters, digits and
     * hyphens, at most 64 characters: what the server accepts.
     * @returns {string}
     */
    function newPageId() {
        if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
            return crypto.randomUUID();
        }
        let id = "";
        while (id.length < FALLBACK_ID_LENGTH) {
            id += Math.floor(Math.random() * 16).toString(16);
        }
        return id;
    }

    const pageId = newPageId();
    const body = JSON.stringify({ id: pageId });

    /**
     * Tell the server this page is open. Failures are ignored: the next heartbeat retries.
     */
    function sendHeartbeat() {
        fetch(HEARTBEAT_URL, {
            method: "POST",
            headers: { "Content-Type": JSON_TYPE },
            body: body,
            keepalive: true,
            // Not shown by the activity indicator (js/activity.js): nothing the user waits for.
            background: true,
        }).catch(function () {});
    }

    /**
     * Tell the server this page is going away (the browser sends it even while unloading).
     */
    function sendClosing() {
        navigator.sendBeacon(CLOSING_URL, new Blob([body], { type: JSON_TYPE }));
    }

    /**
     * Send a heartbeat when the page comes back from the back/forward cache.
     * @param {PageTransitionEvent} event
     */
    function onPageShow(event) {
        if (event.persisted) {
            sendHeartbeat();
        }
    }

    sendHeartbeat();
    setInterval(sendHeartbeat, HEARTBEAT_INTERVAL_MS);
    window.addEventListener("pagehide", sendClosing);
    window.addEventListener("pageshow", onPageShow);
})();
