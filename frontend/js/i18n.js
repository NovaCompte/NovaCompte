/**
 * Language of the interface, exposed as window.i18n (and window.t, window.tn).
 *
 * The French sentence is its own key, as with gettext: the page and the modules keep their
 * French text, and frontend/js/i18n/en.js gives the English of each sentence. A sentence without
 * a translation is shown in French, never as a technical key.
 *
 * Loaded before every other module: they build their number and date formats from i18n.locale
 * while they load. Changing the language reloads the page, so no screen has to redraw itself.
 */
(function () {
    "use strict";

    const LANGUAGES = ["fr", "en"];
    const PENDING_KEY = "language_pending";
    const LOCALES = { fr: "fr-FR", en: "en-GB" };

    /** Language remembered by this browser; French without a choice. boot.js applies the same rule. */
    function rememberedLanguage() {
        let saved = null;
        try {
            saved = localStorage.getItem("language");
        } catch {
            // Storage unavailable: French.
        }
        return LANGUAGES.includes(saved) ? saved : "fr";
    }

    const lang = rememberedLanguage();
    const messages = (window.I18N_MESSAGES ?? {})[lang] ?? {};
    const plurals = new Intl.PluralRules(LOCALES[lang]);
    const frenchPlurals = new Intl.PluralRules("fr-FR");

    /** Mark between the units and the decimals: a comma in French, a point in English. */
    const decimalMark = new Intl.NumberFormat(LOCALES[lang]).format(0.5).charAt(1);

    /** One space for each run of white space: the page wraps its sentences over several lines. */
    function normalize(text) {
        return text.replace(/\s+/g, " ").trim();
    }

    /** Put the values in a sentence: fill("{n} lignes", { n: 3 }) is "3 lignes". An unknown name stays as written. */
    function fill(text, params) {
        return params ? text.replace(/\{(\w+)\}/g, (whole, name) => (name in params ? String(params[name]) : whole)) : text;
    }

    /**
     * Sentence in the language of the interface.
     * @param {string} text the French sentence, with its values as {name}; never a concatenation
     * @param {object} [params] values of the sentence
     * @returns {string}
     */
    function t(text, params) {
        return fill(messages[text] ?? text, params);
    }

    /**
     * Sentence that depends on a number. Each language picks its own form: 0 is singular in
     * French ("0 opération") and plural in English ("0 operations"). {count} is filled in, written
     * in the format of the language.
     * @param {number} count
     * @param {string} one French singular, e.g. "{count} opération"
     * @param {string} other French plural, e.g. "{count} opérations"
     * @param {object} [params] other values of the sentence
     * @returns {string}
     */
    function tn(count, one, other, params) {
        const rules = lang === "fr" ? frenchPlurals : plurals;
        // French also has a "many" form (1 000 000 d'opérations): the plural says it well enough.
        const text = rules.select(Math.abs(count)) === "one" ? one : other;
        return t(text, { count: new Intl.NumberFormat(LOCALES[lang]).format(count), ...params });
    }

    /**
     * The pieces of a sentence that holds elements (an amount hidden in discreet mode, a button), in the
     * order of the language: nodes(t("payé {amount} au lieu de {expected}"), { amount: element, expected: element }).
     * @param {string} text a sentence already translated, its values still as {name}
     * @param {Object<string, Node|string>} values
     * @returns {Array<Node|string>} to give to append()
     */
    function nodes(text, values) {
        return text.split(/\{(\w+)\}/).map((piece, index) => (index % 2 ? values[piece] ?? `{${piece}}` : piece)).filter((piece) => piece !== "");
    }

    const serverTexts = (lang !== "fr" && window.I18N_SERVER) || {};
    const serverLabels = (lang !== "fr" && window.I18N_SERVER_LABELS) || {};

    /** A sentence of the server with values, as an expression that finds them. The longest sentence is tried first. */
    const serverPatterns = Object.keys(serverTexts)
        .filter((text) => text.includes("{1}"))
        .sort((a, b) => b.length - a.length)
        .map((text) => ({
            expression: new RegExp(`^${text.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{\d\}/g, "([^]*?)")}$`),
            english: serverTexts[text],
        }));

    /**
     * Sentence written by the server, in the language of the interface. The services answer in French:
     * the same sentences are read by Claude, whose language does not follow the page. A value of the
     * sentence is translated too when it is itself a sentence of the server ("il a encore 3 opérations").
     * @param {string} text
     * @returns {string}
     */
    function server(text) {
        if (lang === "fr") {
            return text;
        }
        const exact = serverTexts[text] ?? messages[text];
        if (exact !== undefined) {
            return exact;
        }
        for (const { expression, english } of serverPatterns) {
            const found = expression.exec(text);
            if (found) {
                const values = found.slice(1).map((value) => value.split(", ").map(server).join(", "));
                return english.replace(/\{(\d)\}/g, (whole, number) => values[number - 1] ?? whole);
            }
        }
        return text;
    }

    /** Name the server gives to a computed row or column ("Non catégorisé"), not to be mixed up with a name typed by the user. */
    function serverLabel(text) {
        const directly = /^\(directement sur ([^]*)\)$/.exec(text);
        return directly && lang !== "fr" ? server(text) : serverLabels[text] ?? text;
    }

    // Fields of the answers that hold a sentence of the server. The other fields hold data of the user.
    const SENTENCE_FIELDS = new Set(["detail", "message", "reason", "problem", "notice", "date_notice", "sign_notice", "backup_warning", "error"]);

    /**
     * Answer of the server with its sentences and computed labels in the language of the interface.
     * An error can carry two texts: `detail`, sometimes in English, and `detail_fr`.
     * @template T
     * @param {T} body decoded JSON, changed in place
     * @returns {T}
     */
    function fromServer(body) {
        if (body && typeof body.detail_fr === "string") {
            const translated = server(body.detail_fr);
            body.detail = lang === "fr" || translated !== body.detail_fr ? translated : body.detail;
        }
        if (lang !== "fr") {
            translateFields(body);
        }
        return body;
    }

    function translateFields(value) {
        if (Array.isArray(value)) {
            value.forEach(translateFields);
        } else if (value && typeof value === "object") {
            for (const [key, item] of Object.entries(value)) {
                if (typeof item !== "string") {
                    translateFields(item);
                } else if (SENTENCE_FIELDS.has(key)) {
                    value[key] = server(item);
                } else if (key === "label") {
                    value[key] = serverLabel(item);
                }
            }
        }
    }

    /** Attributes of the page that a user reads or hears. */
    const TEXT_ATTRIBUTES = ["title", "aria-label", "placeholder", "alt", "data-empty"];

    /**
     * Translate the texts already present under root: text nodes and TEXT_ATTRIBUTES. Meant for the
     * markup of index.html, once, before any user data is drawn: a category that happens to be
     * called like a label must not be translated. Does nothing in French.
     * @param {Element} root
     */
    function applyTranslations(root) {
        if (lang === "fr" || !root) {
            return;
        }
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const translated = messages[normalize(node.data)];
            if (translated !== undefined) {
                // The spaces around the text separate it from an icon or a tag: they stay.
                node.data = node.data.match(/^\s*/)[0] + translated + node.data.match(/\s*$/)[0];
            }
        }
        for (const name of TEXT_ATTRIBUTES) {
            for (const element of root.querySelectorAll(`[${name}]`)) {
                const translated = messages[normalize(element.getAttribute(name))];
                if (translated !== undefined) {
                    element.setAttribute(name, translated);
                }
            }
        }
    }

    /**
     * Remember a language in this browser (boot.js reads it before the page is drawn).
     * @param {"fr"|"en"} next
     * @returns {boolean} whether the page must be reloaded to show it
     */
    function remember(next) {
        if (!LANGUAGES.includes(next)) {
            return false;
        }
        try {
            localStorage.setItem("language", next);
        } catch {
            return false; // Not remembered: reloading would change nothing, again and again.
        }
        return next !== lang;
    }

    /**
     * Remember a language chosen before the base is open (first screen, lock screen): the base
     * takes it once open (initLanguage in theme.js), instead of putting its own back.
     * @param {"fr"|"en"} next
     * @returns {boolean} whether the page must be reloaded to show it
     */
    function choose(next) {
        const reload = remember(next);
        if (reload) {
            localStorage.setItem(PENDING_KEY, next);
        }
        return reload;
    }

    /** Language chosen before the base was open, forgotten once read; null without one. */
    function takePending() {
        try {
            const next = localStorage.getItem(PENDING_KEY);
            localStorage.removeItem(PENDING_KEY);
            return LANGUAGES.includes(next) ? next : null;
        } catch {
            return null;
        }
    }

    /** Whether this browser already remembers a language: if not, the one of the computer applies. */
    function isRemembered() {
        try {
            return LANGUAGES.includes(localStorage.getItem("language"));
        } catch {
            return true; // Storage unavailable: nothing could be remembered anyway.
        }
    }

    window.i18n = { lang, locale: LOCALES[lang], decimalMark, t, tn, nodes, fromServer, applyTranslations, remember, choose, takePending, isRemembered };
    window.t = t;
    window.tn = tn;

    // The scripts are at the end of the body: the markup is there, and no module has drawn yet.
    if (document.body) {
        applyTranslations(document.body);
    }
})();
