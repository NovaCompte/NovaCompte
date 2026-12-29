/*
 * Minimal DOM for the tests that run a module of frontend/js with Node (no npm dependency).
 * It knows elements, events, datasets, classes and simple selectors (tag, #id, .class,
 * [attr="value"], descendants and comma lists): only what the tested modules use.
 *
 * makeEnv(extra) returns a sandbox whose document holds the elements asked with env.add();
 * env.load(path) runs a script in it.
 */
"use strict";
const vm = require("vm");
const fs = require("fs");
const path = require("path");

/** Loaded first in every page, as index.html does: the other modules read window.i18n while they load. */
const I18N = ["i18n/en.js", "i18n/en-server.js", "i18n.js"].map((name) => path.join(__dirname, "..", "frontend", "js", name));

class Node {
    constructor() { this.childNodes = []; this.parentNode = null; }
}

class TextNode extends Node {
    constructor(text) { super(); this.text = String(text); this.nodeType = 3; }
    get textContent() { return this.text; }
}

class Element extends Node {
    constructor(tag) {
        super();
        this.nodeType = 1;
        this.tagName = tag.toUpperCase();
        this.attributes = {};
        this.dataset = {};
        this.style = {};
        this.listeners = {};
        this.className = "";
        this.hidden = false;
        this.disabled = false;
        this._value = "";
        const node = this;
        const names = () => node.className.split(/\s+/).filter(Boolean);
        this.classList = {
            contains: (name) => names().includes(name),
            add: (...added) => { node.className = [...new Set([...names(), ...added])].join(" "); },
            remove: (...gone) => { node.className = names().filter((name) => !gone.includes(name)).join(" "); },
            toggle: (name, force) => {
                const on = force === undefined ? !names().includes(name) : Boolean(force);
                node.classList[on ? "add" : "remove"](name);
                return on;
            },
        };
    }
    get value() { return this._value; }
    set value(value) { this._value = String(value ?? ""); }
    get id() { return this.attributes.id ?? ""; }
    set id(id) { this.attributes.id = String(id); }
    get children() { return this.childNodes.filter((child) => child.nodeType === 1); }
    get firstElementChild() { return this.children[0] ?? null; }
    get nextElementSibling() {
        const siblings = this.parentNode ? this.parentNode.children : [];
        return siblings[siblings.indexOf(this) + 1] ?? null;
    }
    get parentElement() { return this.parentNode; }
    /** Fields of a form by name (or id), as HTMLFormElement.elements gives them. */
    get elements() {
        const fields = {};
        for (const field of this.querySelectorAll("input, select, textarea")) {
            const name = field.attributes.name ?? field.id;
            if (name) fields[name] = field;
        }
        return fields;
    }
    get textContent() { return this.childNodes.map((child) => child.textContent).join(""); }
    set textContent(text) { this.childNodes = []; if (text !== "" && text !== null) this.append(String(text)); }
    set innerHTML(html) { this.html = String(html); this.childNodes = []; parseInto(this, this.html); }
    get innerHTML() { return this.html ?? ""; }
    _adopt(child) {
        const node = child instanceof Node ? child : new TextNode(child);
        if (node.parentNode) node.remove.call(node);
        node.parentNode = this;
        return node;
    }
    append(...children) { for (const child of children) this.childNodes.push(this._adopt(child)); }
    appendChild(child) { this.append(child); return child; }
    prepend(...children) { this.childNodes.unshift(...children.map((child) => this._adopt(child))); }
    insertBefore(child, reference) {
        const node = this._adopt(child);
        const at = this.childNodes.indexOf(reference);
        this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, node);
        return child;
    }
    replaceChildren(...children) { this.childNodes = []; this.append(...children); }
    remove() {
        if (!this.parentNode) return;
        this.parentNode.childNodes = this.parentNode.childNodes.filter((child) => child !== this);
        this.parentNode = null;
    }
    after(node) {
        const parent = this.parentNode;
        const siblings = parent.childNodes;
        parent.insertBefore(node, siblings[siblings.indexOf(this) + 1]);
    }
    contains(node) { return node === this || this.children.some((child) => child.contains(node)); }
    setAttribute(name, value) {
        if (name.startsWith("data-")) this.dataset[camel(name.slice(5))] = String(value);
        else this.attributes[name] = String(value);
    }
    getAttribute(name) { return this.attributes[name] ?? null; }
    removeAttribute(name) { delete this.attributes[name]; }
    toggleAttribute(name, force) { if (name === "hidden") this.hidden = Boolean(force); }
    addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
    /** Run the listeners of an event and give back what they returned (promises to await). */
    fire(type, fields = {}) {
        const event = { type, target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, ...fields };
        const property = this[`on${type}`];
        return [...(property ? [property] : []), ...(this.listeners[type] ?? [])].map((listener) => listener(event));
    }
    dispatchEvent(event) { this.fire(event.type, event); return true; }
    click() { return this.fire("click"); }
    focus() { this.fire("focus"); }
    blur() { this.fire("blur"); }
    select() {}
    reset() { for (const field of Object.values(this.elements)) field.value = ""; }
    scrollIntoView() {}
    getBoundingClientRect() { return { left: 0, top: 0, bottom: 0, width: 0 }; }
    matches(selector) { return selector.split(",").some((one) => matchChain(this, one.trim().split(/\s+/))); }
    closest(selector) {
        for (let node = this; node; node = node.parentNode) if (node.matches(selector)) return node;
        return null;
    }
    querySelectorAll(selector) {
        const found = [];
        const walk = (node) => {
            for (const child of node.children) {
                if (child.matches(selector)) found.push(child);
                walk(child);
            }
        };
        walk(this);
        return found;
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
}

/** A select: its options are elements, or read from the markup given to innerHTML. */
class HTMLSelectElement extends Element {
    constructor() { super("select"); this._index = 0; }
    get options() { return this.querySelectorAll("option"); }
    get selectedIndex() { return this.options.length ? this._index : -1; }
    set selectedIndex(index) { this._index = index; }
    get value() { return this.options[this.selectedIndex]?.value ?? ""; }
    set value(value) { this._index = this.options.findIndex((option) => option.value === String(value ?? "")); }
    add(option) { this.append(option); }
    set innerHTML(html) {
        this.html = String(html);
        this.childNodes = [];
        this._index = 0;
        parseInto(this, this.html);
        const selected = this.options.findIndex((option) => option.attributes.selected !== undefined);
        if (selected >= 0) this._index = selected;
    }
    get innerHTML() { return this.html ?? ""; }
}

const VOID_TAGS = new Set(["input", "br", "use", "img", "hr", "meta", "link", "source"]);

/** Read the well-formed markup the modules write (tags, quoted attributes, text) into elements. */
function parseInto(root, html) {
    const open = [root];
    for (const [token, closing, tag, attributes] of html.matchAll(/<(\/?)([a-z][\w-]*)((?:[^>"]|"[^"]*")*)>|[^<]+/gi)) {
        const parent = open[open.length - 1];
        if (!tag) {
            if (token.trim()) parent.append(decode(token));
        } else if (closing) {
            if (open.length > 1) open.pop();
        } else {
            const node = tag === "select" ? new HTMLSelectElement() : new Element(tag);
            for (const [, name, value] of attributes.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
                const text = decode(value ?? "");
                if (name === "value") node.value = text;
                else if (name === "class") node.className = text;
                else if (["hidden", "disabled", "checked"].includes(name)) node[name] = true;
                else {
                    node.setAttribute(name, text);
                    if (name === "type") node.type = text;
                }
            }
            parent.append(node);
            if (!VOID_TAGS.has(tag) && !attributes.endsWith("/")) open.push(node);
        }
    }
}

function decode(text) {
    return text.replace(/&(amp|lt|gt|quot|#39);/g, (_, name) => ({ amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'" }[name]));
}

function camel(name) { return name.replace(/-(\w)/g, (_, letter) => letter.toUpperCase()); }

function matchSimple(node, simple) {
    const tag = /^[a-z][a-z0-9]*/i.exec(simple)?.[0];
    if (tag && node.tagName !== tag.toUpperCase()) return false;
    for (const [, id] of simple.matchAll(/#([\w-]+)(?![^[]*\])/g)) {
        if (node.id !== id) return false;
    }
    for (const [, name] of simple.matchAll(/\.([\w-]+)(?![^[]*\])/g)) {
        if (!node.classList.contains(name)) return false;
    }
    for (const [, name, , value] of simple.matchAll(/\[([\w-]+)(="([^"]*)")?\]/g)) {
        const actual = name.startsWith("data-") ? node.dataset[camel(name.slice(5))] : node.attributes[name] ?? (name === "for" ? node.htmlFor : node[name]);
        if (actual === undefined || (value !== undefined && String(actual) !== value)) return false;
    }
    return true;
}

function matchChain(node, parts) {
    if (!matchSimple(node, parts[parts.length - 1])) return false;
    if (parts.length === 1) return true;
    for (let up = node.parentNode; up; up = up.parentNode) {
        if (matchChain(up, parts.slice(0, -1))) return true;
    }
    return false;
}

/**
 * Build a sandbox with a document, a window (the sandbox itself) and the given globals.
 * @param {object} [extra] globals added to (or replacing) the defaults
 */
function makeEnv(extra = {}) {
    const create = (tag) => (tag === "select" ? new HTMLSelectElement() : new Element(tag));
    const body = create("body");
    const listeners = {};
    const document = {
        body,
        activeElement: null,
        documentElement: create("html"),
        createElement: create,
        createElementNS: (_, tag) => create(tag),
        createTextNode: (text) => new TextNode(text),
        createDocumentFragment: () => create("fragment"),
        getElementById: (id) => body.querySelector(`[id="${id}"]`),
        querySelector: (selector) => body.querySelector(selector),
        querySelectorAll: (selector) => body.querySelectorAll(selector),
        addEventListener: (type, listener) => (listeners[type] ??= []).push(listener),
        dispatchEvent: (event) => { (listeners[event.type] ?? []).forEach((listener) => listener(event)); return true; },
    };
    const stored = new Map();
    const toasts = [];
    const sandbox = {
        document,
        HTMLSelectElement,
        Element,
        Intl, Date, Math, JSON, Promise, Map, Set, WeakMap, Object, Array, Number, String, Boolean, Symbol, Error, RegExp,
        setTimeout, clearTimeout,
        localStorage: { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, String(value)) },
        Event: class { constructor(type) { this.type = type; } },
        CustomEvent: class { constructor(type) { this.type = type; } },
        MutationObserver: class { observe() {} disconnect() {} },
        Option: function (label, value) {
            const option = create("option");
            option.textContent = label;
            option.value = value;
            return option;
        },
        addEventListener: () => {},
        innerWidth: 1200,
        innerHeight: 800,
        toasts,
        showToast: (message, isError) => toasts.push({ message, isError: Boolean(isError) }),
        ...extra,
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    I18N.forEach((file) => vm.runInContext(fs.readFileSync(file, "utf8"), sandbox, { filename: file }));
    return {
        window: sandbox,
        document,
        toasts,
        load(path) { vm.runInContext(fs.readFileSync(path, "utf8"), sandbox, { filename: path }); },
        run(code) { return vm.runInContext(code, sandbox); },
        /** Create an element with an id in the body (or in `parent`). */
        add(tag, id, parent = body) {
            const node = create(tag);
            if (id) node.setAttribute("id", id);
            parent.appendChild(node);
            return node;
        },
        /** Fire DOMContentLoaded, as the page does once its scripts are loaded. */
        /** Fill the body with the markup of an HTML page (comments and scripts left out). */
        loadPage(path) {
            const html = fs.readFileSync(path, "utf8");
            const inside = html.slice(html.indexOf("<body"), html.lastIndexOf("</body>"));
            body.innerHTML = inside.replace(/<!--[\s\S]*?-->|<script[\s\S]*?<\/script>/g, "").replace(/^<body[^>]*>/, "");
        },
        ready() { document.dispatchEvent({ type: "DOMContentLoaded" }); },
    };
}

/** Let the pending promises run. */
async function settle(turns = 5) {
    for (let turn = 0; turn < turns; turn += 1) await new Promise((resolve) => setImmediate(resolve));
}

module.exports = { makeEnv, settle };
