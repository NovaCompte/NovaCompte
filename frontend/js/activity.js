/**
 * Activity indicator shared by every tab, exposed as window.activity.
 *
 * While the application waits for the server, a thin bar slides along the top of the main panel
 * and, for the operations known to be long, a label at the bottom right says what is running
 * ("Lecture des cours en ligne..."), with the elapsed time after a few seconds. Without it a slow
 * call (Yahoo, a backup, a Money import) looked like a crash.
 *
 * Every fetch of the page is counted automatically: this file wraps window.fetch, so it must be
 * loaded before any other script that calls the server. A call made in the background (presence
 * heartbeat, lock polling) passes `background: true` in its fetch options and is not counted.
 * A long operation is labelled with window.activity.track(promise, "Label...").
 *
 * Norm (docs/developpeur.md): an operation that may last more than a second goes
 * through this indicator; a known long one carries a label.
 */
(function () {
    /** Delay before the bar shows: a quick call makes nothing flicker. */
    const SHOW_DELAY_MS = 400;
    /** Grace before the bar hides: sequential calls of one screen do not make it blink. */
    const HIDE_DELAY_MS = 150;
    /** From this many seconds, the label shows the elapsed time (the application is still working). */
    const ELAPSED_AFTER_S = 8;

    /** Number of operations running, labelled or not. */
    let running = 0;
    /** Labelled operations running, in start order: id -> {label, start}. */
    const labelled = new Map();
    let nextId = 1;
    let shown = false;
    let showTimer = null;
    let hideTimer = null;
    let tickTimer = null;

    function bar() {
        return document.getElementById("activity-bar");
    }

    function labelBox() {
        return document.getElementById("activity-label");
    }

    /**
     * Write the label of the oldest labelled operation, "(+N)" when others are labelled too, and
     * the elapsed seconds once ELAPSED_AFTER_S is reached. Hidden when nothing is labelled.
     */
    function drawLabel() {
        const box = labelBox();
        if (!box) return;
        const first = labelled.values().next().value;
        if (!shown || !first) {
            box.classList.remove("on");
            return;
        }
        const others = labelled.size - 1;
        box.querySelector(".activity-text").textContent = first.label + (others > 0 ? ` (+${others})` : "");
        const seconds = Math.floor((Date.now() - first.start) / 1000);
        box.querySelector(".activity-elapsed").textContent = seconds >= ELAPSED_AFTER_S ? `${seconds} s` : "";
        box.classList.add("on");
    }

    function show() {
        showTimer = null;
        if (running === 0) return;
        shown = true;
        bar()?.classList.add("on");
        drawLabel();
        if (!tickTimer) tickTimer = setInterval(drawLabel, 1000);
    }

    function hide() {
        hideTimer = null;
        if (running > 0) return;
        shown = false;
        bar()?.classList.remove("on");
        drawLabel();
        clearInterval(tickTimer);
        tickTimer = null;
    }

    /** Count one operation in; the bar shows after SHOW_DELAY_MS if it is still running. */
    function enter() {
        running += 1;
        clearTimeout(hideTimer);
        hideTimer = null;
        if (!shown && !showTimer) showTimer = setTimeout(show, SHOW_DELAY_MS);
    }

    /** Count one operation out; the bar hides after HIDE_DELAY_MS once none is left. */
    function leave() {
        running = Math.max(0, running - 1);
        if (running > 0) return;
        clearTimeout(showTimer);
        showTimer = null;
        if (shown && !hideTimer) hideTimer = setTimeout(hide, HIDE_DELAY_MS);
    }

    /**
     * Show the indicator while an operation runs, with a label saying what it does.
     * The fetch calls inside are counted anyway: the label is what this adds.
     * @template T
     * @param {Promise<T>|function(): Promise<T>} work the operation, or a function that starts it
     * @param {string} [label] short French text ending with "...", for example "Sauvegarde en cours..."
     * @returns {Promise<T>} the operation result (errors are passed through)
     */
    async function track(work, label) {
        const id = nextId++;
        if (label) labelled.set(id, { label, start: Date.now() });
        enter();
        drawLabel();
        try {
            return await (typeof work === "function" ? work() : work);
        } finally {
            labelled.delete(id);
            leave();
            drawLabel();
        }
    }

    /**
     * Number of operations running (for tests and debugging).
     * @returns {number}
     */
    function pending() {
        return running;
    }

    const nativeFetch = window.fetch.bind(window);

    /**
     * window.fetch, counted by the indicator unless the options say `background: true`.
     * The count stops when the answer headers arrive: a long body (a file download) is labelled
     * with track() by its caller.
     * @param {RequestInfo} input
     * @param {RequestInit & {background?: boolean}} [init]
     * @returns {Promise<Response>}
     */
    window.fetch = function countedFetch(input, init) {
        if (init && init.background) {
            return nativeFetch(input, init);
        }
        enter();
        return nativeFetch(input, init).finally(leave);
    };

    window.activity = { track, pending };
})();
