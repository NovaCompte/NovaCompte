/**
 * Aide tab: renders the documentation (Markdown + Mermaid) and searches it.
 *
 * The server (GET /help/...) sends raw Markdown plus the list of headings with their
 * anchors; this module renders with marked, sanitizes with DOMPurify, then gives the
 * rendered headings those anchors in order, so links and search results always match.
 * Mermaid (5 MB) is loaded on first use only. Exposes window.openHelp for the "?" buttons.
 */

const HELP_TAB_ID = "tab-aide";
const HELP_DEFAULT_DOC = "demarrage";
const HELP_SEARCH_DELAY_MS = 250;
const HELP_SEARCH_LIMIT = 30;
const MERMAID_SRC = "/static/assets/mermaid.min.js";

let helpDocs = [];
let helpCurrent = null;
// Id of the document being fetched or rendered, null when idle.
let helpPendingId = null;
let helpSearchTimer = null;
let helpSearchCounter = 0;
let helpRenderCounter = 0;
let mermaidLoading = null;

/**
 * Element of the Aide tab by id.
 * @param {string} id
 * @returns {HTMLElement}
 */
function helpEl(id) {
    return document.getElementById(id);
}

/**
 * Escape text for insertion as HTML.
 * @param {string} text
 * @returns {string}
 */
function helpEscape(text) {
    return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/**
 * Lower case without accents, same rule as the server search (normalize: NFD, marks
 * removed, casefold). "ß" is turned into "ss" by hand: toLowerCase keeps it, casefold does not.
 * @param {string} text
 * @returns {string}
 */
function helpFold(text) {
    return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/ß/g, "ss");
}

/**
 * Escaped HTML of a snippet with every query word wrapped in <mark>, accents and case ignored.
 * @param {string} snippet
 * @param {string} query
 * @returns {string}
 */
function helpHighlight(snippet, query) {
    // Letters and digits of any script, as the server's search terms (help_docs._TERM_RE).
    const terms = helpFold(query).match(/[\p{L}\p{N}]+/gu) || [];
    // Fold char by char to keep a map from folded positions back to the original text.
    let folded = "";
    const origin = [];
    for (let i = 0; i < snippet.length; i += 1) {
        const piece = helpFold(snippet[i]);
        for (const char of piece) {
            folded += char;
            origin.push(i);
        }
    }
    const highlighted = new Array(snippet.length).fill(false);
    for (const term of terms) {
        let at = folded.indexOf(term);
        while (at !== -1) {
            for (let k = at; k < at + term.length; k += 1) highlighted[origin[k]] = true;
            at = folded.indexOf(term, at + term.length);
        }
    }
    let html = "";
    let open = false;
    for (let i = 0; i < snippet.length; i += 1) {
        if (highlighted[i] && !open) { html += "<mark>"; open = true; }
        if (!highlighted[i] && open) { html += "</mark>"; open = false; }
        html += helpEscape(snippet[i]);
    }
    return open ? html + "</mark>" : html;
}

/**
 * Load Mermaid once, on first need.
 * @returns {Promise<object>} the global mermaid object
 */
function loadMermaid() {
    if (!mermaidLoading) {
        mermaidLoading = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = MERMAID_SRC;
            script.onload = () => resolve(window.mermaid);
            script.onerror = () => {
                mermaidLoading = null;
                reject(new Error(window.t("Mermaid introuvable")));
            };
            document.head.appendChild(script);
        });
    }
    return mermaidLoading;
}

/**
 * Replace each ```mermaid code block of the container by its diagram.
 * A diagram that fails to render stays visible as code, and the temporary element Mermaid
 * adds to the page while rendering is removed (it stayed at the bottom of the page).
 * @param {HTMLElement} container
 * @param {number} token render counter value; a newer render cancels this one
 */
async function renderMermaidBlocks(container, token) {
    const blocks = [...container.querySelectorAll("pre > code.language-mermaid")];
    if (blocks.length === 0) {
        return;
    }
    let mermaid;
    try {
        mermaid = await loadMermaid();
    } catch (error) {
        return;
    }
    const dark = document.documentElement.getAttribute("data-theme") === "dark";
    // SVG text labels (htmlLabels false) are measured in the page itself; HTML labels
    // inherit the help page CSS after measurement and end up clipped.
    const fontFamily = getComputedStyle(container).fontFamily;
    mermaid.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: dark ? "dark" : "default",
        fontFamily,
        themeVariables: { fontFamily },
        htmlLabels: false,
        flowchart: { htmlLabels: false },
    });
    for (const [index, code] of blocks.entries()) {
        const id = `help-mermaid-${token}-${index}`;
        try {
            const { svg } = await mermaid.render(id, code.textContent);
            if (token !== helpRenderCounter) {
                return;
            }
            const figure = document.createElement("div");
            figure.className = "help-diagram";
            figure.innerHTML = svg;
            code.parentElement.replaceWith(figure);
        } catch (error) {
            code.parentElement.classList.add("help-diagram-error");
            removeMermaidLeftovers(id);
        }
    }
}

/**
 * Remove what a failed mermaid.render leaves in the page: its work element "d<id>" (with the
 * error drawing) and the element "<id>" itself, both appended to the body.
 * @param {string} id the id given to mermaid.render
 */
function removeMermaidLeftovers(id) {
    for (const leftover of [document.getElementById(`d${id}`), document.getElementById(id)]) {
        leftover?.remove();
    }
}

/**
 * Fill the document list, marking the open document.
 */
function renderHelpDocList() {
    const list = helpEl("help-doc-list");
    list.replaceChildren();
    for (const doc of helpDocs) {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = doc.title;
        button.classList.toggle("active", helpCurrent !== null && helpCurrent.id === doc.id);
        button.addEventListener("click", () => openHelp(doc.id));
        item.appendChild(button);
        list.appendChild(item);
    }
}

/**
 * Table of contents of the open document (level 2 and 3 headings).
 */
function renderHelpToc() {
    const toc = helpEl("help-toc");
    toc.replaceChildren();
    if (!helpCurrent) {
        return;
    }
    const list = document.createElement("ul");
    for (const heading of helpCurrent.headings) {
        if (heading.level < 2 || heading.level > 3) {
            continue;
        }
        const item = document.createElement("li");
        item.className = `help-toc-level-${heading.level}`;
        const link = document.createElement("a");
        link.href = `#${heading.anchor}`;
        link.textContent = heading.text;
        link.addEventListener("click", (event) => {
            event.preventDefault();
            scrollToHelpAnchor(heading.anchor);
        });
        item.appendChild(link);
        list.appendChild(item);
    }
    toc.appendChild(list);
}

/**
 * Scroll the open document to an anchor (top of the document when empty or unknown).
 * @param {string} [anchor]
 */
function scrollToHelpAnchor(anchor) {
    const content = helpEl("help-content");
    const target = anchor ? content.querySelector(`[id="${CSS.escape(anchor)}"]`) : null;
    (target || content).scrollIntoView({ block: "start" });
}

/**
 * decodeURIComponent that returns the raw text instead of throwing on a malformed escape.
 * @param {string} text
 * @returns {string}
 */
function helpDecode(text) {
    try {
        return decodeURIComponent(text);
    } catch (error) {
        return text;
    }
}

/**
 * Map a Markdown link to a help document: "demarrage.md", "guide-utilisateur.md#x", "../docs/x.md".
 * @param {string} href
 * @returns {{docId: string, anchor: string}|null} null when the link is not a help document
 */
function helpLinkTarget(href) {
    const match = /(?:^|\/)([\w.-]+)\.md(?:#(.*))?$/i.exec(href);
    if (!match) {
        return null;
    }
    const name = match[1].toLowerCase();
    const docId = name;
    if (!helpDocs.some((doc) => doc.id === docId)) {
        return null;
    }
    return { docId, anchor: match[2] ? helpDecode(match[2]) : "" };
}

/**
 * Route clicks on links inside the document: help documents and anchors stay in the tab,
 * web links open in a new browser tab.
 * @param {MouseEvent} event
 */
function onHelpContentClick(event) {
    const link = event.target.closest("a[href]");
    if (!link) {
        return;
    }
    const href = link.getAttribute("href");
    if (/^https?:\/\//i.test(href)) {
        link.target = "_blank";
        link.rel = "noopener";
        return;
    }
    event.preventDefault();
    if (href.startsWith("#")) {
        scrollToHelpAnchor(helpDecode(href.slice(1)));
        return;
    }
    const target = helpLinkTarget(href);
    if (target) {
        openHelp(target.docId, target.anchor);
    }
}

/**
 * Fetch, render and display a document, then scroll to the anchor.
 * @param {string} docId
 * @param {string} [anchor]
 */
async function renderHelpDoc(docId, anchor) {
    helpRenderCounter += 1;
    const token = helpRenderCounter;
    helpPendingId = docId;
    let doc;
    try {
        doc = await window.api.getHelpDoc(docId);
    } catch (error) {
        if (token === helpRenderCounter) {
            helpPendingId = null;
            window.showToast(error.message, true);
        }
        return;
    }
    if (token !== helpRenderCounter) {
        return;
    }
    const content = helpEl("help-content");
    content.innerHTML = DOMPurify.sanitize(marked.parse(doc.content));
    const rendered = content.querySelectorAll("h1, h2, h3, h4, h5, h6");
    rendered.forEach((heading, index) => {
        if (index < doc.headings.length) {
            heading.id = doc.headings[index].anchor;
        }
    });
    helpCurrent = doc;
    helpPendingId = null;
    renderHelpDocList();
    renderHelpToc();
    scrollToHelpAnchor(anchor);
    await renderMermaidBlocks(content, token);
    if (anchor && token === helpRenderCounter) {
        // Diagrams change the page height: scroll again once they are drawn.
        scrollToHelpAnchor(anchor);
    }
}

/**
 * Load the document list once.
 * @returns {Promise<boolean>} false when the list could not be loaded
 */
async function ensureHelpDocs() {
    if (helpDocs.length > 0) {
        return true;
    }
    try {
        helpDocs = await window.api.getHelpDocs();
    } catch (error) {
        window.showToast(error.message, true);
        return false;
    }
    return true;
}

/**
 * Show the Aide tab with a document, at an anchor. Used by the "?" buttons and help links.
 * @param {string} [docId] defaults to the open document, else the Démarrage document
 * @param {string} [anchor]
 */
async function openHelp(docId, anchor) {
    window.activateTab(HELP_TAB_ID);
    if (!(await ensureHelpDocs())) {
        return;
    }
    const id = docId || helpPendingId || (helpCurrent ? helpCurrent.id : HELP_DEFAULT_DOC);
    if (helpPendingId === null && helpCurrent && helpCurrent.id === id) {
        if (anchor !== undefined) {
            scrollToHelpAnchor(anchor);
        }
        return;
    }
    await renderHelpDoc(id, anchor);
}

/**
 * Show search results in place of the table of contents; an empty query shows the contents again.
 * @param {string} query
 */
async function runHelpSearch(query) {
    helpSearchCounter += 1;
    const token = helpSearchCounter;
    const results = helpEl("help-results");
    const toc = helpEl("help-toc");
    if (!query.trim()) {
        results.hidden = true;
        toc.hidden = false;
        return;
    }
    let found;
    try {
        found = await window.api.searchHelp(query, HELP_SEARCH_LIMIT);
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    if (token !== helpSearchCounter) {
        return;
    }
    results.replaceChildren();
    if (found.length === 0) {
        const empty = document.createElement("p");
        empty.className = "mcp-hint";
        empty.textContent = window.t("Aucun résultat.");
        results.appendChild(empty);
    }
    const list = document.createElement("ul");
    for (const result of found) {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "help-result";
        button.innerHTML =
            `<span class="help-result-doc">${helpEscape(result.doc_title)}</span>` +
            `<span class="help-result-section">${helpEscape(result.section)}</span>` +
            `<span class="help-result-snippet">${helpHighlight(result.snippet, query)}</span>`;
        button.addEventListener("click", () => openHelp(result.doc_id, result.anchor));
        item.appendChild(button);
        list.appendChild(item);
    }
    results.appendChild(list);
    toc.hidden = true;
    results.hidden = false;
}

/**
 * Wire the Aide tab: first opening, search field, "?" buttons, links, theme changes.
 */
function initHelpTab() {
    if (!helpEl(HELP_TAB_ID)) {
        return;
    }
    document
        .querySelector(`.tab-bar button[data-tab="${HELP_TAB_ID}"]`)
        ?.addEventListener("click", () => openHelp());
    helpEl("help-search").addEventListener("input", (event) => {
        clearTimeout(helpSearchTimer);
        const query = event.target.value;
        helpSearchTimer = setTimeout(() => runHelpSearch(query), HELP_SEARCH_DELAY_MS);
    });
    helpEl("help-content").addEventListener("click", onHelpContentClick);
    document.addEventListener("click", (event) => {
        const button = event.target.closest("[data-help]");
        if (!button) {
            return;
        }
        const [docId, anchor] = button.dataset.help.split("#");
        openHelp(docId, anchor);
    });
    // Redraw diagrams in the new theme when the theme changes while a document is open.
    new MutationObserver(() => {
        if (helpCurrent && helpPendingId === null && helpEl(HELP_TAB_ID).classList.contains("active")) {
            // The page scrolls inside #app-main, not in the window.
            const main = document.getElementById("app-main");
            const scrollTop = main ? main.scrollTop : 0;
            renderHelpDoc(helpCurrent.id).then(() => {
                if (main) {
                    main.scrollTop = scrollTop;
                }
            });
        }
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
}

window.openHelp = openHelp;
document.addEventListener("DOMContentLoaded", initHelpTab);
if (typeof module !== "undefined") {
    // Node tests (tests/test_help_js.py) read the pure text helpers.
    module.exports = { helpFold, helpHighlight, removeMermaidLeftovers };
}
