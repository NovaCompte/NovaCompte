/**
 * "Parcourir..." button of the data folder fields (first-run screen and Options > Sécurité).
 *
 * A browser never gives a page the full path of a folder, so the button asks the server, which
 * runs on this computer, to open the folder dialog of the system (POST /security/pick-folder). The
 * folder picked is written into the field, which stays editable: typing or pasting a path still
 * works, and the usual folder route checks the choice when the form is sent.
 *
 * Loaded before lock.js and independent of api.js: the first-run screen has no session, and
 * this route needs none.
 */
(function () {
    "use strict";

    const PICK_URL = "/security/pick-folder";
    const BROWSE_LABEL = window.t("Parcourir...");
    const NETWORK_MESSAGE = window.t("NovaCompte ne répond pas : vérifiez que l'application est lancée");

    /**
     * Ask the server for the folder dialog, starting at the folder typed in the field.
     * @param {string} initial current value of the field
     * @returns {Promise<{path: (string|null), error: (string|null)}>} path null when cancelled
     */
    async function requestFolder(initial) {
        let response;
        try {
            response = await fetch(PICK_URL, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ initial: initial || null }),
            });
        } catch {
            return { path: null, error: NETWORK_MESSAGE };
        }
        const body = window.i18n.fromServer(await response.json().catch(() => null));
        if (!response.ok) {
            const detail = body && typeof body.detail === "string" ? body.detail : window.t("Erreur inattendue (code {status})", { status: response.status });
            return { path: null, error: detail };
        }
        return { path: body && typeof body.path === "string" ? body.path : null, error: null };
    }

    /**
     * Build the "Parcourir..." button of a folder field. A folder picked replaces the value of
     * input, which then receives an "input" event (the forms reset their warnings on it).
     * @param {HTMLInputElement} input the folder field
     * @param {function(string): void} onError shows a French error next to the form
     * @returns {HTMLButtonElement}
     */
    function makeBrowseButton(input, onError) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "folder-browse";
        button.textContent = BROWSE_LABEL;
        const nameWindow = () => {
            button.title = window.platform.is("mac")
                ? window.t("Choisir le dossier dans une fenêtre du Mac")
                : window.t("Choisir le dossier dans une fenêtre de Windows");
        };
        nameWindow();
        window.platform.ready.then(nameWindow); // the first screen may be drawn before the server says it
        button.addEventListener("click", async () => {
            button.disabled = true;
            button.setAttribute("aria-busy", "true");
            try {
                const result = await requestFolder(input.value.trim());
                if (result.error) {
                    onError(result.error);
                } else if (result.path) {
                    input.value = result.path;
                    input.dispatchEvent(new Event("input", { bubbles: true }));
                }
            } finally {
                button.disabled = input.disabled;
                button.removeAttribute("aria-busy");
                input.focus();
            }
        });
        return button;
    }

    /**
     * Put input and its "Parcourir..." button side by side: the input is moved into a row
     * that takes its place in the page.
     * @param {HTMLInputElement} input the folder field, already in the page
     * @param {function(string): void} onError shows a French error next to the form
     * @returns {HTMLButtonElement} the button (to disable it with the field)
     */
    function attach(input, onError) {
        const row = document.createElement("div");
        row.className = "folder-input";
        input.replaceWith(row);
        const button = makeBrowseButton(input, onError);
        row.append(input, button);
        return button;
    }

    window.folderPicker = { attach };
})();
