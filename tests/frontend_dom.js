/**
 * Minimal fake DOM used to run the real frontend modules in Node, driven by pytest (see
 * tests/js_runner.py). Elements are created on demand by id, keep their listeners, children,
 * attributes and text: enough to click, submit and read what a module drew. It is not a browser:
 * layout, CSS and the top layer of modal dialogs are covered by tests/e2e.
 */
"use strict";
const vm = require("vm");
const fs = require("fs");
const path = require("path");

/** Loaded first in every page, as index.html does: the other modules read window.i18n while they load. */
const I18N = ["i18n/en.js", "i18n/en-server.js", "i18n.js"].map((name) => path.join(__dirname, "..", "frontend", "js", name));

const flush = async () => {
    for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
};

/** A promise resolved (or rejected) from outside, to answer a fake server call when the test wants. */
function deferred() {
    let resolve;
    let reject;
    const promise = new Promise((ok, ko) => { resolve = ok; reject = ko; });
    return { promise, resolve, reject };
}

class Element {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.childNodes = [];
        this.parentElement = null;
        this.listeners = {};
        this.attributes = {};
        this.dataset = {};
        this.style = {};
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.open = false;
        this.files = [];
        this.className = "";
        this.text = "";
    }
    get classList() {
        const read = () => this.className.split(/\s+/).filter(Boolean);
        const write = (names) => { this.className = names.join(" "); };
        return {
            add: (...names) => write([...new Set([...read(), ...names])]),
            remove: (...names) => write(read().filter((name) => !names.includes(name))),
            contains: (name) => read().includes(name),
            toggle: (name, force) => {
                const on = force === undefined ? !read().includes(name) : Boolean(force);
                write(on ? [...new Set([...read(), name])] : read().filter((other) => other !== name));
                return on;
            },
        };
    }
    get textContent() {
        return this.text + this.childNodes.map((child) => (typeof child === "string" ? child : child.textContent)).join("");
    }
    set textContent(value) {
        this.text = String(value);
        this.childNodes = [];
    }
    get children() { return this.childNodes.filter((child) => child instanceof Element); }
    get firstElementChild() { return this.children[0] ?? null; }
    get options() { return this.descendants().filter((node) => node.tagName === "OPTION"); }
    descendants() { return this.children.flatMap((child) => [child, ...child.descendants()]); }
    adopt(node) { if (node instanceof Element) node.parentElement = this; return node; }
    append(...nodes) { this.childNodes.push(...nodes.map((node) => this.adopt(node))); }
    appendChild(node) { this.append(node); return node; }
    prepend(...nodes) { this.childNodes.unshift(...nodes.map((node) => this.adopt(node))); }
    replaceChildren(...nodes) { this.text = ""; this.childNodes = []; this.append(...nodes); }
    remove() {
        if (this.parentElement) this.parentElement.childNodes = this.parentElement.childNodes.filter((n) => n !== this);
        this.parentElement = null;
    }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return this.attributes[name] ?? null; }
    removeAttribute(name) { delete this.attributes[name]; }
    hasAttribute(name) { return name in this.attributes; }
    addEventListener(type, handler) { (this.listeners[type] ??= []).push(handler); }
    removeEventListener(type, handler) { this.listeners[type] = (this.listeners[type] ?? []).filter((h) => h !== handler); }
    dispatchEvent(event) {
        (this.listeners[event.type] ?? []).forEach((handler) => handler({ target: this, currentTarget: this, ...event }));
        return true;
    }
    /** Fire an event and hand back what the handlers returned (their promises). */
    fire(type, extra = {}) {
        const event = { type, target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, ...extra };
        return (this.listeners[type] ?? []).map((handler) => handler(event));
    }
    click() { if (!this.disabled) this.fire("click"); }
    querySelector() { return null; }
    querySelectorAll() { return []; }
    closest() { return null; }
    focus() {}
    select() {}
    scrollIntoView() {}
    showModal() { this.open = true; }
    close(value) { this.open = false; this.returnValue = value ?? this.returnValue; this.fire("close"); }
    reset() {}
}

/** One form field reachable through form.elements. */
function makeElements() {
    const fields = {};
    return new Proxy(fields, { get: (target, name) => (target[name] ??= new Element("input", String(name))) });
}

/**
 * Build a page: a document whose elements appear on demand, and a window where the given stubs
 * are globals. load(path) runs a real frontend file in it; start() fires DOMContentLoaded.
 * @param {object} globals extra globals (api, fetch...)
 * @param {{language?: string}} [options] language remembered by the browser before the page loads
 */
function makePage(globals = {}, options = {}) {
    const byId = new Map();
    const selectors = new Map();
    const document = new Element("document");
    Object.assign(document, {
        body: new Element("body"),
        documentElement: new Element("html"),
        head: new Element("head"),
        visibilityState: "visible",
        title: "NovaCompte",
        getElementById(id) {
            if (!byId.has(id)) {
                const element = new Element("div", id);
                if (id.endsWith("form")) element.elements = makeElements();
                byId.set(id, element);
            }
            return byId.get(id);
        },
        createElement: (tag) => new Element(tag),
        createElementNS: (ns, tag) => new Element(tag),
        createTextNode: (text) => String(text),
        // The markup of the page is not loaded here: nothing for i18n.js to translate.
        createTreeWalker: () => ({ nextNode: () => null }),
        querySelector: (selector) => selectors.get(selector)?.[0] ?? null,
        querySelectorAll: (selector) => selectors.get(selector) ?? [],
    });
    const stored = new Map(options.language ? [["language", options.language]] : []);
    const storage = {
        getItem: (key) => stored.get(key) ?? null,
        setItem: (key, value) => stored.set(key, String(value)),
        removeItem: (key) => stored.delete(key),
    };
    const toasts = [];
    const tabHandlers = {};
    const window = {
        document,
        console,
        localStorage: storage,
        sessionStorage: storage,
        location: { hash: "", href: "http://127.0.0.1/", reload() {}, replace() {} },
        showToast: (message, isError) => toasts.push({ message, isError: Boolean(isError) }),
        onTabShown: (tab, handler) => (tabHandlers[tab] ??= []).push(handler),
        activateTab() {},
        addEventListener() {},
        removeEventListener() {},
        open() {},
        setTimeout,
        clearTimeout,
        setInterval: () => 0,
        clearInterval() {},
        URL,
        URLSearchParams,
        Blob,
        FormData,
        Intl,
        Event: class { constructor(type) { this.type = type; } },
        MutationObserver: class { observe() {} disconnect() {} },
        NodeFilter: { SHOW_TEXT: 4 },
        Option: class extends Element {
            constructor(text, value) { super("option"); this.textContent = text; this.value = value ?? text; }
        },
        ...globals,
    };
    window.window = window;
    vm.createContext(window);
    I18N.forEach((file) => vm.runInContext(fs.readFileSync(file, "utf8"), window, { filename: file }));
    return {
        window,
        document,
        toasts,
        storage,
        byId: (id) => document.getElementById(id),
        /** Declare the elements a selector finds. */
        select: (selector, elements) => selectors.set(selector, elements),
        load: (path) => vm.runInContext(fs.readFileSync(path, "utf8"), window, { filename: path }),
        start: () => document.fire("DOMContentLoaded"),
        showTab: async (tab) => { (tabHandlers[tab] ?? []).forEach((handler) => handler({ first: true })); await flush(); },
        buttons: (root, label) => root.descendants().filter((node) => node.tagName === "BUTTON" && node.textContent === label),
    };
}

module.exports = { Element, makePage, flush, deferred };
