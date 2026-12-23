#!/usr/bin/env node
/**
 * NovaCompte stdio bridge for the Claude Desktop extension (.mcpb).
 *
 * Claude Desktop starts this script with the Node.js it ships, and talks MCP to it over stdio
 * (one JSON-RPC message per line). The bridge forwards every message to the NovaCompte
 * streamable HTTP endpoint with the bearer token, and writes the answers back on stdout.
 * No dependency on purpose: the extension stays a few kilobytes, nothing is downloaded, and no
 * third-party code ever sees the token.
 *
 * Environment (set by manifest.json from the values typed when installing the extension):
 * - NEWMONEY_MCP_URL: the endpoint, http://127.0.0.1:8000/mcp by default;
 * - NEWMONEY_MCP_TOKEN: the access token created in NovaCompte > Options > Assistants IA.
 *
 * Behaviour worth knowing:
 * - The server answers a POST with JSON or with a Server-Sent Events stream: both are read.
 * - The session id from the initialize answer is sent on every later request.
 * - NovaCompte stops on its own after a while and forgets its MCP sessions. When the server
 *   answers 404 to a request carrying a session id, the bridge replays the initialize
 *   handshake it recorded, then retries the request once, so Claude Desktop needs no restart.
 * - A refusal (401 wrong token, 423 locked, 503 MCP disabled, server not started) becomes a
 *   JSON-RPC error with the French message of NovaCompte, so Claude can tell the user why.
 * - Logs go to stderr, which Claude Desktop writes to its mcp-server log.
 */

"use strict";

const readline = require("node:readline");

const DEFAULT_URL = "http://127.0.0.1:8000/mcp";
const URL_ = (process.env.NEWMONEY_MCP_URL || DEFAULT_URL).trim();
const TOKEN = (process.env.NEWMONEY_MCP_TOKEN || "").trim();
const BRIDGE_ERROR = -32000;
const NOT_RUNNING_MESSAGE =
    "NovaCompte ne répond pas : lancez l'application (et déverrouillez-la), puis réessayez.";

let sessionId = null;
let protocolVersion = null;
/** The initialize request and initialized notification, kept to rebuild a lost session. */
let handshake = { initialize: null, initialized: null };
/**
 * Chain of the handshake messages (initialize, then notifications/initialized). The SDK rejects
 * a request that arrives before the initialized notification, so every message waits for this
 * chain; ordinary requests are not added to it and run side by side.
 */
let handshakeDone = Promise.resolve();
/** The reconnection in progress, shared by the requests that met the same lost session. */
let reconnecting = null;
let closing = false;

/**
 * Log a line on stderr (never stdout, which carries the protocol).
 * @param {string} text
 */
function log(text) {
    process.stderr.write(`[newmoney-bridge] ${text}\n`);
}

/**
 * Write one JSON-RPC message to Claude Desktop.
 * @param {object} message
 */
function send(message) {
    process.stdout.write(JSON.stringify(message) + "\n");
}

/**
 * Answer a request with a JSON-RPC error; notifications (no id) get nothing.
 * @param {object} message the request that failed
 * @param {string} text French explanation shown to the user
 */
function sendError(message, text) {
    if (message && message.id !== undefined && message.id !== null) {
        send({ jsonrpc: "2.0", id: message.id, error: { code: BRIDGE_ERROR, message: text } });
    }
}

/**
 * Headers of a request to NovaCompte: token, session and protocol version once known.
 * @param {boolean} withBody whether the request carries a JSON body
 * @returns {Record<string, string>}
 */
function headers(withBody) {
    const result = {
        Accept: "application/json, text/event-stream",
        Authorization: `Bearer ${TOKEN}`,
    };
    if (withBody) result["Content-Type"] = "application/json";
    if (sessionId) result["mcp-session-id"] = sessionId;
    if (protocolVersion) result["mcp-protocol-version"] = protocolVersion;
    return result;
}

/**
 * Read a Server-Sent Events body and return the JSON messages of its "message" events.
 * @param {Response} response
 * @returns {Promise<object[]>}
 */
async function readEventStream(response) {
    const messages = [];
    const text = await response.text();
    for (const block of text.replace(/\r\n/g, "\n").split("\n\n")) {
        let event = "message";
        const data = [];
        for (const line of block.split("\n")) {
            if (line.startsWith("event:")) event = line.slice(6).trim();
            else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
        }
        if (event === "message" && data.length) {
            try {
                messages.push(JSON.parse(data.join("\n")));
            } catch (error) {
                log(`unreadable event ignored: ${error.message}`);
            }
        }
    }
    return messages;
}

/**
 * Turn a refused HTTP answer into the French message to show.
 * @param {Response} response
 * @returns {Promise<string>}
 */
async function refusalMessage(response) {
    let detail = "";
    try {
        detail = (await response.json()).detail || "";
    } catch {
        // Not a NovaCompte JSON refusal.
    }
    if (response.status === 401) {
        return `${detail || "Jeton refusé"} : le jeton de l'extension n'est plus valable. Créez-en un dans NovaCompte > Options > Assistants IA, puis collez-le dans les réglages de l'extension NovaCompte, dans Claude Desktop.`;
    }
    return detail || `NovaCompte a refusé la demande (HTTP ${response.status}).`;
}

/**
 * POST one message to NovaCompte and return the answers to write.
 * @param {object} message
 * @returns {Promise<{status: number, messages: object[], refusal: string|null}>}
 */
async function post(message) {
    const response = await fetch(URL_, { method: "POST", headers: headers(true), body: JSON.stringify(message) });
    const newSession = response.headers.get("mcp-session-id");
    if (newSession) sessionId = newSession;
    if (response.status === 202 || response.status === 204) {
        return { status: response.status, messages: [], refusal: null };
    }
    if (!response.ok) {
        return { status: response.status, messages: [], refusal: await refusalMessage(response) };
    }
    const type = response.headers.get("content-type") || "";
    if (type.includes("text/event-stream")) {
        return { status: response.status, messages: await readEventStream(response), refusal: null };
    }
    const text = await response.text();
    if (!text.trim()) return { status: response.status, messages: [], refusal: null };
    const body = JSON.parse(text);
    return { status: response.status, messages: Array.isArray(body) ? body : [body], refusal: null };
}

/**
 * Note the negotiated protocol version from an initialize answer.
 * @param {object[]} messages
 */
function rememberProtocol(messages) {
    for (const answer of messages) {
        if (answer && answer.result && answer.result.protocolVersion) {
            protocolVersion = answer.result.protocolVersion;
        }
    }
}

/**
 * Open a new session with the recorded handshake, after NovaCompte restarted. The answer to
 * the replayed initialize is not shown to Claude Desktop, which already has one. On failure
 * (locked again, application closed) the lost session id is kept, so that the next request is
 * answered 404 and tries again instead of going out without a session for good.
 * @returns {Promise<boolean>} whether the session was rebuilt
 */
async function reconnect() {
    if (!handshake.initialize) return false;
    if (!reconnecting) {
        reconnecting = (async () => {
            const lost = sessionId;
            let opened = false;
            sessionId = null;
            log("session lost (NovaCompte restarted?), opening a new one");
            try {
                const answer = await post(handshake.initialize);
                if (answer.refusal || !sessionId) return false;
                rememberProtocol(answer.messages);
                if (handshake.initialized) await post(handshake.initialized);
                opened = true;
                return true;
            } finally {
                if (!opened) sessionId = lost;
            }
        })().finally(() => {
            reconnecting = null;
        });
    }
    return reconnecting;
}

/**
 * Forget the current session before a new initialize, and close it on the server (best effort).
 * Claude Desktop may initialize the same bridge process again (its shared pool for Cowork and
 * Code sessions does): sent with the old session id, the initialize would be answered 404
 * once that session is gone, and never opens a new session while it is alive.
 */
async function dropSession() {
    const previous = sessionId;
    sessionId = null;
    protocolVersion = null;
    if (!previous) return;
    try {
        await fetch(URL_, {
            method: "DELETE",
            headers: { Authorization: `Bearer ${TOKEN}`, "mcp-session-id": previous },
        });
    } catch {
        // NovaCompte gone: nothing to close.
    }
}

/**
 * Post a message, opening a new session and retrying once when the server has lost ours.
 * A request arriving while a session is being reopened waits for it: it would otherwise go
 * out without a session id, or before the initialized notification, and be refused.
 * @param {object} message
 */
async function postInSession(message) {
    if (message.method === "initialize") return post(message);
    if (reconnecting) await reconnecting;
    const used = sessionId;
    const answer = await post(message);
    if (answer.status !== 404) return answer;
    // Another request may already have reopened it, or be doing so.
    const renewed = reconnecting || sessionId === used ? await reconnect() : true;
    return renewed ? post(message) : answer;
}

/**
 * Forward one message from Claude Desktop and write the answers.
 * @param {object} message
 */
async function forward(message) {
    if (message.method === "initialize") {
        handshake.initialize = message;
        await dropSession();
    }
    if (message.method === "notifications/initialized") handshake.initialized = message;
    try {
        const answer = await postInSession(message);
        if (answer.refusal) {
            log(`refused: ${answer.refusal}`);
            sendError(message, answer.refusal);
            return;
        }
        if (message.method === "initialize") rememberProtocol(answer.messages);
        answer.messages.forEach(send);
    } catch (error) {
        log(`request failed: ${error.message}`);
        sendError(message, NOT_RUNNING_MESSAGE);
    }
}

/**
 * Handle one stdin line: handshake messages one after the other, every other message once the
 * handshake so far is through.
 * @param {string} line
 */
function handleLine(line) {
    if (!line.trim()) return;
    let message;
    try {
        message = JSON.parse(line);
    } catch (error) {
        log(`unreadable message ignored: ${error.message}`);
        return;
    }
    if (message.method === "initialize" || message.method === "notifications/initialized") {
        handshakeDone = handshakeDone.then(() => forward(message));
        return;
    }
    handshakeDone.then(() => forward(message));
}

/**
 * Close the NovaCompte session (best effort) and exit when Claude Desktop closes stdin.
 */
async function shutdown() {
    if (closing) return;
    closing = true;
    if (sessionId) {
        try {
            await fetch(URL_, { method: "DELETE", headers: headers(false) });
        } catch {
            // NovaCompte already gone.
        }
    }
    process.exit(0);
}

if (!TOKEN) {
    log("NEWMONEY_MCP_TOKEN is empty: every request will be refused");
}
log(`forwarding to ${URL_}`);
const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", handleLine);
input.on("close", () => {
    // Let the requests in flight finish before closing the session.
    setTimeout(shutdown, 200);
});
