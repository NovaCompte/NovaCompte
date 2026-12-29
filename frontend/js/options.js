// Options tab: MCP connection of the AI assistants (Claude, and any other one).
//
// Connection syntax verified on 2026-11-14 against:
// - Claude Code docs, https://code.claude.com/docs/en/mcp, and `claude mcp add --help`:
//   `claude mcp add [options] <name> <url>` with `--transport http` and `--scope user`;
//   .mcp.json entries need "type": "http" and "url" (a url without type is skipped).
// - mcp-remote README, https://github.com/geelen/mcp-remote: Claude Desktop config uses
//   "command": "npx", "args": ["mcp-remote", "<url>"]; plain http:// URLs need the
//   `--allow-http` flag after the URL (no localhost exception documented).
//   The config file location is NOT fixed: older builds use %APPDATA%\Claude\, recent Windows
//   builds %LOCALAPPDATA%\Claude-Data\claude_<id>\ (seen on 2026-11-20), the MSIX package
//   %LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\. The page therefore never
//   shows a path: it sends the user to Settings > Developer > Edit config, and the install
//   script probes these locations in turn.
//   Custom headers (README, "Custom Headers"): `--header "Authorization: Bearer <token>"`; on
//   Windows spaces inside `args` get mangled, so the README's workaround is used below: the
//   argument `Authorization:${AUTH_HEADER}` (no space) with AUTH_HEADER set in "env".
// - `claude mcp add --header "Name: value"` and "headers": {...} in .mcp.json carry the bearer
//   token that /mcp requires since 2.0.0.
// Other assistants, formats read on 2026-12-20:
// - LM Studio (https://lmstudio.ai/docs/app/plugins/mcp) and Cursor (https://cursor.com/docs/mcp):
//   {"mcpServers": {"<name>": {"url", "headers"}}}.
// - VS Code (https://code.visualstudio.com/docs/copilot/reference/mcp-configuration):
//   {"servers": {"<name>": {"type": "http", "url", "headers"}}}.

const MCP_SERVER_NAME = "newmoney";
const MCP_ENABLED_KEY = "mcp_enabled";
const MCP_TOKEN_PLACEHOLDER = "<votre-jeton>";
const MCP_EXTENSION_URL = "/mcp/extension.mcpb";
/** Where the browser saves the downloaded extension, as PowerShell writes it. */
const MCP_EXTENSION_DOWNLOADED = "$env:USERPROFILE\\Downloads\\newmoney.mcpb";
/** The same for the Terminal of a Mac. */
const MCP_EXTENSION_DOWNLOADED_MAC = "$HOME/Downloads/newmoney.mcpb";

const CLAUDE_CODE = "claude_code";
const CLAUDE_DESKTOP = "claude_desktop";
/** Every assistant that is not Claude: they share one token (I-242). */
const OTHER_ASSISTANT = "other_assistant";

/**
 * What each client's card shows (C-183: one token per client). Claude Desktop is the normal
 * way; Claude Code sits in the closed "Mode avancé" block; the other assistants share a card.
 * label names the client as a subject, tokenLabel follows the word "jeton".
 */
const MCP_CLIENT_UI = {
    [CLAUDE_DESKTOP]: {
        label: "Claude Desktop",
        tokenLabel: "Claude Desktop",
        button: "mcp-desktop-token-btn",
        value: "mcp-desktop-token-value",
        hint: "mcp-desktop-token-hint",
        usage: "mcp-desktop-usage",
        afterRegenerate: window.t("recollez-le dans les réglages de l'extension NovaCompte, dans Claude Desktop"),
    },
    [CLAUDE_CODE]: {
        label: "Claude Code",
        tokenLabel: "Claude Code",
        button: "mcp-cc-token-btn",
        value: "mcp-cc-token-value",
        hint: "mcp-cc-hint",
        usage: "mcp-cc-usage",
        afterRegenerate: window.t("relancez la commande ou utilisez « Connecter Claude Code »"),
    },
    [OTHER_ASSISTANT]: {
        label: window.t("votre assistant"),
        tokenLabel: window.t("pour votre assistant"),
        button: "mcp-other-token-btn",
        value: "mcp-other-token-value",
        hint: "mcp-other-token-hint",
        usage: "mcp-other-usage",
        afterRegenerate: window.t("recollez la configuration dans chaque assistant qui l'utilise"),
    },
};

/**
 * Sentence added to the confirmation of a new token: on this computer the token follows the
 * computer, so the old one stops in every account folder. Server mode has a single folder: nothing
 * is added there (like the card line "La connexion d'un assistant vaut pour tous les dossiers").
 * @returns {string} the sentence with a leading space, or an empty text in server mode
 */
function everyFolderNote() {
    return document.body.classList.contains("server-mode") ? "" : ` ${window.t("L'ancien jeton cessera de marcher dans tous les dossiers.")}`;
}

let mcpInfo = null;
// The tokens just created, kept in memory only (the server never shows a token twice).
const mcpTokens = { claude_code: null, claude_desktop: null, other_assistant: null };

/**
 * Token to write in a client's snippets: the one just created, else a placeholder to replace.
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @returns {string}
 */
function snippetToken(client) {
    return mcpTokens[client] || MCP_TOKEN_PLACEHOLDER;
}

/**
 * Claude Code command that registers the MCP server for the user, with the bearer token.
 * @param {string} url MCP endpoint
 * @param {string} token access token (or the placeholder)
 * @returns {string}
 */
function claudeCodeCommand(url, token) {
    return `claude mcp add --scope user --transport http ${MCP_SERVER_NAME} ${url} --header "Authorization: Bearer ${token}"`;
}

/**
 * Content of a project .mcp.json pointing at the MCP server, with the bearer token.
 * @param {string} url
 * @param {string} token access token (or the placeholder)
 * @returns {string}
 */
function projectMcpJson(url, token) {
    return JSON.stringify(
        { mcpServers: { [MCP_SERVER_NAME]: { type: "http", url, headers: { Authorization: `Bearer ${token}` } } } },
        null,
        2
    );
}

/**
 * The Claude Desktop server entry: mcp-remote bridges the stdio config of Desktop to the HTTP endpoint.
 * The header goes through an environment variable so that no space sits inside an argument.
 * @param {string} url
 * @param {string} token access token (or the placeholder)
 * @returns {object}
 */
function desktopServerEntry(url, token) {
    return {
        command: "npx",
        args: ["-y", "mcp-remote", url, "--allow-http", "--header", "Authorization:${AUTH_HEADER}"],
        env: { AUTH_HEADER: `Bearer ${token}` },
    };
}

/**
 * A whole claude_desktop_config.json holding only the NovaCompte server (for an empty file).
 * @param {string} url
 * @param {string} token access token (or the placeholder)
 * @returns {string}
 */
function desktopConfigJson(url, token) {
    return JSON.stringify({ mcpServers: { [MCP_SERVER_NAME]: desktopServerEntry(url, token) } }, null, 2);
}

/**
 * The "newmoney": {...} entry alone, to paste inside an existing "mcpServers" object.
 * Pasting a whole {"mcpServers": ...} object into a file that already has servers gives a
 * second root or a duplicate key, and Claude Desktop then silently ignores the entry.
 * @param {string} url
 * @param {string} token access token (or the placeholder)
 * @returns {string}
 */
function desktopEntryJson(url, token) {
    const lines = JSON.stringify({ [MCP_SERVER_NAME]: desktopServerEntry(url, token) }, null, 2).split("\n");
    return lines
        .slice(1, -1)
        .map((line) => line.slice(2))
        .join("\n");
}

/**
 * Where to paste each format of the "Autre assistant" card, shown under the text to copy.
 */
const OTHER_FORMAT_HINTS = {
    generic:
        window.t("Dans LM Studio ou Cursor, ouvrez le fichier mcp.json depuis les réglages MCP. S'il contient déjà des serveurs, ajoutez seulement l'entrée newmoney à l'intérieur de mcpServers."),
    vscode:
        window.t("Dans VS Code, ouvrez la palette de commandes et cherchez la configuration MCP de l'utilisateur (mcp.json). S'il contient déjà des serveurs, ajoutez seulement l'entrée newmoney à l'intérieur de servers."),
    manual:
        window.t("Donnez ces deux valeurs à votre assistant : l'adresse du serveur MCP (type HTTP, dit aussi « streamable HTTP ») et l'en-tête d'autorisation."),
};

/**
 * Connection text for an assistant other than Claude, in the format it expects.
 * @param {"generic"|"vscode"|"manual"} format
 * @param {string} url MCP endpoint
 * @param {string} token access token (or the placeholder)
 * @returns {string} JSON, or two plain lines for "manual"
 */
function otherAssistantConfig(format, url, token) {
    const headers = { Authorization: `Bearer ${token}` };
    if (format === "manual") {
        return window.t("Adresse : {url}\nEn-tête : Authorization: {Authorization}", { url, Authorization: headers.Authorization });
    }
    const config =
        format === "vscode"
            ? { servers: { [MCP_SERVER_NAME]: { type: "http", url, headers } } }
            : { mcpServers: { [MCP_SERVER_NAME]: { url, headers } } };
    return JSON.stringify(config, null, 2);
}

/**
 * The format chosen in the "Autre assistant" card.
 * @returns {"generic"|"vscode"|"manual"}
 */
function chosenOtherFormat() {
    return document.querySelector('input[name="mcp-other-format"]:checked')?.value || "generic";
}

/** Redraw the text to copy of the "Autre assistant" card, its hint and its delete button. */
function renderOtherAssistant() {
    const config = document.getElementById("mcp-other-config");
    const hint = document.getElementById("mcp-other-format-hint");
    const remove = document.getElementById("mcp-other-token-delete");
    const format = chosenOtherFormat();
    if (config && mcpInfo) config.textContent = otherAssistantConfig(format, mcpInfo.url, snippetToken(OTHER_ASSISTANT));
    if (hint) hint.textContent = OTHER_FORMAT_HINTS[format];
    if (remove) remove.hidden = !hasToken(OTHER_ASSISTANT);
}

/**
 * Delete the token shared by the other assistants, after confirmation.
 * @returns {Promise<void>}
 */
async function deleteOtherToken() {
    const confirmed = await window.ui.confirm({
        title: window.t("Supprimer le jeton pour votre assistant ?"),
        message: window.t("Tous les assistants qui l'utilisent perdent l'accès à NovaCompte. Claude n'est pas touché.{everyFolderNote}", { everyFolderNote: everyFolderNote() }),
        confirmLabel: window.t("Supprimer"),
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    try {
        await window.api.deleteMcpToken(OTHER_ASSISTANT);
        mcpTokens[OTHER_ASSISTANT] = null;
        await refreshOptionsTab();
        window.showToast(window.t("Jeton pour votre assistant supprimé"));
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Quote text as a PowerShell single-quoted string literal (a quote is doubled).
 * @param {string} text
 * @returns {string}
 */
function psQuote(text) {
    return `'${String(text).replace(/'/g, "''")}'`;
}

/**
 * PowerShell script that installs the NovaCompte server in Claude Desktop on Windows.
 *
 * Meant to be pasted in a PowerShell window, so everything sits in one `& { ... }` block: a
 * `throw` then stops the whole script instead of only the current pasted line, and Read-Host
 * cannot swallow the rest of the paste. The script probes the known config locations (they
 * vary across Claude versions), backs the file up, merges the entry without touching other
 * servers, writes UTF-8 without BOM (Windows PowerShell 5.1 adds a BOM by default and Claude
 * then cannot read the file), checks the result and tests the token against the endpoint. It
 * does not stop Claude itself: the process name "claude" is shared with Claude Code.
 * NEWMONEY_CLAUDE_CONFIG overrides the path (used by the tests). Remove-TypeData System.Array
 * works around the 5.1 bug that serializes arrays as {"value": [...], "Count": n}.
 * The script text is ASCII only so that the console code page cannot garble it.
 * @param {string} url MCP endpoint
 * @param {string|null} token the token just created, or null to ask for it when the script runs
 * @returns {string}
 */
function desktopInstallScript(url, token) {
    return String.raw`# ${window.t('NovaCompte : installe le serveur MCP "newmoney" dans Claude Desktop (Windows).')}
# ${window.t("A coller dans une fenetre PowerShell. Les autres serveurs ne sont pas modifies ; le fichier est sauvegarde avant.")}
& {
  $ErrorActionPreference = 'Stop'
  $url = ${psQuote(url)}
  $token = ${psQuote(token || "")}
  if (-not $token) { $token = (Read-Host ${psQuote(window.t("Jeton NovaCompte (Options, Assistants IA)"))}).Trim() }
  if (-not $token) { throw ${psQuote(window.t("Aucun jeton saisi : installation annulee."))} }

  $candidates = @()
  if ($env:NEWMONEY_CLAUDE_CONFIG) { $candidates += $env:NEWMONEY_CLAUDE_CONFIG }
  $candidates += @(Get-ChildItem "$env:LOCALAPPDATA\Claude-Data\claude_*\claude_desktop_config.json" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
  $candidates += @(Get-ChildItem "$env:LOCALAPPDATA\Packages\Claude_*\LocalCache\Roaming\Claude\claude_desktop_config.json" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
  $candidates += "$env:APPDATA\Claude\claude_desktop_config.json"
  $cfg = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
  if (-not $cfg) { throw ${psQuote(window.t("Configuration Claude Desktop introuvable. Dans Claude Desktop : Parametres, Developpeur, Modifier la config (cela cree le fichier), puis relancez ce script."))} }
  Write-Host "${window.t("Fichier de configuration : {path}", { path: "$cfg" })}"

  $raw = [IO.File]::ReadAllText($cfg)
  if ($raw.Trim()) {
    try { $j = $raw | ConvertFrom-Json } catch { throw "${window.t("Le fichier n'est pas un JSON valide, rien n'a ete modifie : corrigez-le ou restaurez une sauvegarde ({path}).", { path: "$cfg" })}" }
  } else { $j = [pscustomobject]@{} }
  $backup = "$cfg.$(Get-Date -Format yyyyMMdd-HHmmss).bak"
  Copy-Item -LiteralPath $cfg -Destination $backup
  Write-Host "${window.t("Sauvegarde : {path}", { path: "$backup" })}"

  if (-not ($j.PSObject.Properties.Name -contains 'mcpServers') -or $null -eq $j.mcpServers) {
    $j | Add-Member -NotePropertyName mcpServers -NotePropertyValue ([pscustomobject]@{}) -Force
  }
  $entry = [pscustomobject]@{
    command = 'npx'
    args    = @('-y', 'mcp-remote', $url, '--allow-http', '--header', 'Authorization:${"${AUTH_HEADER}"}')
    env     = [pscustomobject]@{ AUTH_HEADER = "Bearer $token" }
  }
  $j.mcpServers | Add-Member -NotePropertyName ${psQuote(MCP_SERVER_NAME)} -NotePropertyValue $entry -Force
  Remove-TypeData System.Array -ErrorAction SilentlyContinue
  [IO.File]::WriteAllText($cfg, ($j | ConvertTo-Json -Depth 32), (New-Object Text.UTF8Encoding $false))

  $check = [IO.File]::ReadAllText($cfg) | ConvertFrom-Json
  if ($check.mcpServers.${MCP_SERVER_NAME}.env.AUTH_HEADER -ne "Bearer $token") { throw "${window.t("Verification echouee : restaurez la sauvegarde {path}.", { path: "$backup" })}" }
  Write-Host ${psQuote(window.t('Entree "{name}" ajoutee.', { name: MCP_SERVER_NAME }))} -ForegroundColor Green

  if (-not (Get-Command npx -ErrorAction SilentlyContinue)) {
    Write-Warning ${psQuote(window.t("Node.js est introuvable (npx) : installez-le depuis https://nodejs.org, sinon Claude Desktop ne pourra pas lancer le serveur."))}
  }
  $body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"newmoney-install-script","version":"1"}}}'
  $headers = @{ Authorization = "Bearer $token"; Accept = 'application/json, text/event-stream' }
  try {
    $response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri $url -Headers $headers -ContentType 'application/json' -Body $body
    Write-Host ${psQuote(window.t("Test du jeton : NovaCompte accepte ce jeton."))} -ForegroundColor Green
    $session = $response.Headers['mcp-session-id']
    if ($session) { try { Invoke-WebRequest -UseBasicParsing -Method Delete -Uri $url -Headers @{ Authorization = "Bearer $token"; 'mcp-session-id' = "$session" } | Out-Null } catch { } }
  } catch {
    $status = $null
    if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
    if ($status -eq 401) { Write-Warning ${psQuote(window.t("Test du jeton : NovaCompte refuse ce jeton (regenere depuis ?). Creez un nouveau jeton et recopiez le script."))} }
    elseif ($status -eq 503) { Write-Warning "${window.t("Test du jeton : l'acces MCP est desactive dans NovaCompte (Options, Assistants IA).")}" }
    elseif ($status -eq 423) { Write-Warning ${psQuote(window.t("Test du jeton : NovaCompte est verrouille, deverrouillez-le."))} }
    else { Write-Warning "${window.t("Test du jeton : NovaCompte ne repond pas sur {url} (application lancee ?).", { url: "$url" })}" }
  }

  Write-Host ''
  Write-Host "${window.t("Il reste a quitter completement Claude Desktop (icone pres de l'horloge, puis Quitter),")}" -ForegroundColor Cyan
  Write-Host ${psQuote(window.t("a le relancer, puis a ouvrir une NOUVELLE conversation."))} -ForegroundColor Cyan
}`;
}

/**
 * Copy text to the clipboard, with a textarea fallback when the Clipboard API is refused.
 * @param {string} text
 */
async function copyText(text) {
    try {
        await navigator.clipboard.writeText(text);
    } catch (error) {
        const area = document.createElement("textarea");
        area.value = text;
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
    }
    window.showToast(window.t("Copié dans le presse-papiers"));
}

/**
 * Offer text as a file download.
 * @param {string} filename
 * @param {string} text
 */
function downloadText(filename, text) {
    const blob = new Blob([text + "\n"], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/**
 * Save the Claude Desktop extension (GET /mcp/extension.mcpb, built by the server with this
 * page's address as the default URL). A link click, like the backup downloads, so the session
 * cookie goes with it and the page stays where it is.
 */
function downloadDesktopExtension() {
    const link = document.createElement("a");
    link.href = MCP_EXTENSION_URL;
    link.download = "newmoney.mcpb";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setDesktopInstallCommand(null);
}

/**
 * PowerShell command that hands the extension file to Claude Desktop, which then asks to
 * install it. Claude Desktop 6 (Microsoft Store package, checked on 2026-12-03) has no
 * Extensions page in its settings any more and registers no .mcpb file association, so a
 * double-click only opens the Windows "Open with" dialog; its `claude-desktop.exe` alias takes
 * the file as an argument instead.
 * @param {string|null} path the file on this computer, or null for the downloaded copy
 *   On a Mac the command is one of the Terminal, `open -a Claude`, not tried on a real Mac yet.
 * @returns {string} single quotes around a known path (nothing is expanded inside them, a
 *   quote is doubled); double quotes for the Downloads folder so $env:USERPROFILE expands
 */
function desktopInstallCommand(path) {
    if (window.platform.is("mac")) {
        const file = path ? `'${path.replace(/'/g, "'\\''")}'` : `"${MCP_EXTENSION_DOWNLOADED_MAC}"`;
        return `open -a Claude ${file}`;
    }
    const target = path ? `'${path.replace(/'/g, "''")}'` : `"${MCP_EXTENSION_DOWNLOADED}"`;
    return `claude-desktop.exe ${target}`;
}

/**
 * Write the install command shown in the Claude Desktop card.
 * @param {string|null} path see desktopInstallCommand
 */
function setDesktopInstallCommand(path) {
    const block = document.getElementById("mcp-extension-command");
    if (block) block.textContent = desktopInstallCommand(path);
}

/**
 * Open the file explorer on the extension shipped with NovaCompte, and write its path below the
 * buttons (the user picks this file from Claude Desktop). When the explorer cannot be opened
 * (another computer of the network, no data folder), the error says to download the file instead.
 */
async function showDesktopExtension() {
    const line = document.getElementById("mcp-extension-path");
    try {
        const result = await window.api.showMcpExtension();
        setDesktopInstallCommand(result.path);
        if (line) {
            line.textContent = result.opened
                ? window.t("Fichier : {path}", { path: result.path })
                : window.t("Fichier : {path} (ouvrez ce dossier vous-même).", { path: result.path });
        }
    } catch (error) {
        if (line) line.textContent = "";
        window.showToast(error.message, true);
    }
}

/**
 * Show the connection test result.
 * @param {string} message
 * @param {"ok"|"err"|undefined} kind
 */
function setTestResult(message, kind) {
    const result = document.getElementById("mcp-test-result");
    if (!result) {
        return;
    }
    result.textContent = message;
    result.className = "mcp-hint" + (kind ? ` ${kind}` : "");
}

/**
 * Reflect the MCP switch state in the toggle and status pill.
 * @param {boolean} enabled
 */
function renderMcpStatus(enabled) {
    const toggle = document.getElementById("mcp-toggle");
    const status = document.getElementById("mcp-status");
    if (toggle) {
        toggle.checked = enabled;
    }
    if (status) {
        status.textContent = enabled ? window.t("Active") : window.t("Désactivé");
        status.className = "pill " + (enabled ? "ok" : "err");
    }
}

/**
 * Fill the ready-to-copy connection snippets: the Claude Code ones carry the Claude Code
 * token, the Claude Desktop ones the Claude Desktop token, the last card the shared one.
 * @param {string} url
 */
function renderMcpSnippets(url) {
    const command = document.getElementById("mcp-cc-command");
    const projectJson = document.getElementById("mcp-json-content");
    const desktopJson = document.getElementById("mcp-desktop-json");
    const desktopScript = document.getElementById("mcp-desktop-script");
    if (command) command.textContent = claudeCodeCommand(url, snippetToken(CLAUDE_CODE));
    if (projectJson) projectJson.textContent = projectMcpJson(url, snippetToken(CLAUDE_CODE));
    if (desktopJson) desktopJson.textContent = desktopEntryJson(url, snippetToken(CLAUDE_DESKTOP));
    if (desktopScript) desktopScript.textContent = desktopInstallScript(url, mcpTokens[CLAUDE_DESKTOP]);
    renderOtherAssistant();
}

/**
 * Describe a client from its User-Agent: the page's own test button, or the raw value.
 * @param {string|null} client User-Agent recorded by the server
 * @returns {string}
 */
function describeClient(client) {
    if (!client) {
        return window.t("client inconnu");
    }
    if (/Mozilla\//.test(client)) {
        return window.t("le bouton Tester de cette page");
    }
    if (/WindowsPowerShell|PowerShell/.test(client)) {
        return window.t("le script d'installation Claude Desktop");
    }
    return client;
}

/**
 * Format a local ISO timestamp from the server as "20/11/2026 14:05".
 * @param {string} at
 * @returns {string}
 */
function formatUsageTime(at) {
    const date = new Date(at);
    if (Number.isNaN(date.getTime())) {
        return at;
    }
    return date.toLocaleString(window.i18n.locale, { dateStyle: "short", timeStyle: "short" });
}

/**
 * Show the last accepted call and the last refusal since NovaCompte started (GET /mcp/info).
 * A refusal more recent than the last use usually means a client still holds an old token,
 * so the line turns red then.
 * @param {object|null} lastUse {at, client}
 * @param {object|null} lastRefusal {at, client, detail}
 */
function renderMcpUsage(lastUse, lastRefusal) {
    const usage = document.getElementById("mcp-usage");
    if (!usage) {
        return;
    }
    const parts = [
        lastUse
            ? window.t("Dernier accès accepté : {at}, {client}.", { at: formatUsageTime(lastUse.at), client: describeClient(lastUse.client) })
            : window.t("Aucun accès accepté depuis le lancement de NovaCompte."),
    ];
    if (lastRefusal) {
        parts.push(
            window.t("Dernier refus : {at}, {client} ({detail}).", { at: formatUsageTime(lastRefusal.at), client: describeClient(lastRefusal.client), detail: lastRefusal.detail })
        );
    }
    usage.textContent = parts.join(" ");
    const staleClient = Boolean(lastRefusal) && (!lastUse || lastRefusal.at > lastUse.at);
    usage.className = "mcp-hint" + (staleClient ? " err" : "");
}

/**
 * Whether a client has a token on the server (GET /mcp/info "tokens").
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @returns {boolean}
 */
function hasToken(client) {
    return Boolean(mcpInfo && mcpInfo.tokens && mcpInfo.tokens[client]);
}

/**
 * Reflect one client's token state in its card: button label, the token shown once, the hint.
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 */
function renderClientToken(client) {
    const ui = MCP_CLIENT_UI[client];
    const token = mcpTokens[client];
    const configured = hasToken(client);
    const button = document.getElementById(ui.button);
    const value = document.getElementById(ui.value);
    const hint = document.getElementById(ui.hint);
    if (button) {
        button.textContent = configured
            ? window.t("Régénérer le jeton {name}", { name: ui.tokenLabel })
            : window.t("Créer le jeton {name}", { name: ui.tokenLabel });
    }
    if (value) {
        value.hidden = !token;
        value.textContent = token || "";
    }
    if (hint) {
        if (token) {
            hint.textContent = window.t("Copiez ce jeton {tokenLabel} maintenant : il ne sera plus jamais affiché. Il est déjà inséré dans ce qui est à copier pour {label}.", { tokenLabel: ui.tokenLabel, label: ui.label });
        } else if (configured) {
            hint.textContent = window.t("Un jeton {tokenLabel} existe, mais il n'est pas réaffichable : remplacez {MCP_TOKEN_PLACEHOLDER} par ce jeton, ou régénérez-le (seul {label} est alors à mettre à jour).", { tokenLabel: ui.tokenLabel, MCP_TOKEN_PLACEHOLDER, label: ui.label });
        } else {
            hint.textContent = window.t("Aucun jeton {tokenLabel} : {label} ne peut pas se connecter tant que vous n'en avez pas créé un.", { tokenLabel: ui.tokenLabel, label: ui.label });
        }
    }
}

/**
 * Show the last accepted call of one client under its card (GET /mcp/info "clients").
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 */
function renderClientUsage(client) {
    const line = document.getElementById(MCP_CLIENT_UI[client].usage);
    if (!line) {
        return;
    }
    const use = mcpInfo && mcpInfo.clients ? mcpInfo.clients[client] : null;
    line.textContent = use
        ? window.t("Dernier accès de {label} : {at}.", { label: MCP_CLIENT_UI[client].label, at: formatUsageTime(use.at) })
        : hasToken(client)
          ? window.t("Aucun accès de {label} depuis le lancement de NovaCompte.", { label: MCP_CLIENT_UI[client].label })
          : "";
}

/**
 * Keep a token just created for client and redraw what shows it.
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @param {string} token
 */
function rememberToken(client, token) {
    mcpTokens[client] = token;
    if (mcpInfo) {
        mcpInfo.tokens = { ...(mcpInfo.tokens || {}), [client]: true };
        mcpInfo.token_configured = true;
        renderMcpSnippets(mcpInfo.url);
    }
    renderClientToken(client);
    renderClientUsage(client);
}

/**
 * Create (or regenerate, after confirmation) the token of one client, show it once and put it in its snippets.
 * Only that client's previous token stops working.
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @returns {Promise<void>}
 */
async function createClientToken(client) {
    const ui = MCP_CLIENT_UI[client];
    if (hasToken(client)) {
        const confirmed = await window.ui.confirm({
            title: window.t("Régénérer le jeton {tokenLabel} ?", { tokenLabel: ui.tokenLabel }),
            message: window.t("L'ancien jeton {tokenLabel} cessera de fonctionner : {afterRegenerate}. Les autres jetons ne sont pas touchés.{everyFolderNote}", { tokenLabel: ui.tokenLabel, afterRegenerate: ui.afterRegenerate, everyFolderNote: everyFolderNote() }),
            confirmLabel: window.t("Régénérer"),
            danger: true,
        });
        if (!confirmed) {
            return;
        }
    }
    try {
        const { token } = await window.api.createMcpToken(client);
        rememberToken(client, token);
        window.showToast(window.t("Jeton {tokenLabel} créé", { tokenLabel: ui.tokenLabel }));
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Write a status line in the Claude Code block.
 * @param {string} message
 * @param {"ok"|"err"|""} kind
 */
function setClaudeCodeHint(message, kind) {
    const hint = document.getElementById(MCP_CLIENT_UI[CLAUDE_CODE].hint);
    if (hint) {
        hint.textContent = message;
        hint.className = "mcp-hint" + (kind ? ` ${kind}` : "");
    }
}

/**
 * Register NovaCompte in Claude Code through its CLI (a new Claude Code token is created).
 * When the CLI fails, the token is still shown and the command below carries it.
 * @returns {Promise<void>}
 */
async function connectClaudeCode() {
    if (hasToken(CLAUDE_CODE)) {
        const confirmed = await window.ui.confirm({
            title: window.t("Reconnecter Claude Code ?"),
            message: window.t("Un nouveau jeton Claude Code remplace l'ancien, Claude Desktop n'est pas touché.{everyFolderNote}", { everyFolderNote: everyFolderNote() }),
            confirmLabel: window.t("Reconnecter"),
        });
        if (!confirmed) {
            return;
        }
    }
    setClaudeCodeHint(window.t("Connexion de Claude Code en cours..."), "");
    try {
        const result = await window.api.connectClaudeCode();
        if (result.connected) {
            // Claude Code already holds the token: there is nothing left to copy.
            if (mcpInfo) mcpInfo.tokens = { ...(mcpInfo.tokens || {}), [CLAUDE_CODE]: true };
            // A token created before is revoked now: the snippets must not show it any more.
            mcpTokens[CLAUDE_CODE] = null;
            if (mcpInfo) renderMcpSnippets(mcpInfo.url);
            renderClientToken(CLAUDE_CODE);
            renderClientUsage(CLAUDE_CODE);
            renderClaudeCodeButtons();
            setClaudeCodeHint(window.t("Claude Code est connecté. Ouvrez une nouvelle session Claude Code, ou Reconnect dans /mcp."), "ok");
            window.showToast(window.t("Claude Code est connecté"));
        } else {
            rememberToken(CLAUDE_CODE, result.token);
            renderClaudeCodeButtons();
            setClaudeCodeHint(
                window.t("Claude Code n'a pas pu être configuré ({detail}). Le jeton est créé : copiez la commande ci-dessous et lancez-la dans un terminal.", { detail: result.detail || window.t("erreur inconnue") }),
                "err"
            );
        }
    } catch (error) {
        setClaudeCodeHint(error.message, "err");
    }
}

/**
 * Remove NovaCompte from Claude Code (its CLI) and delete the Claude Code token, after confirmation.
 * @returns {Promise<void>}
 */
async function removeClaudeCode() {
    const confirmed = await window.ui.confirm({
        title: window.t("Retirer NovaCompte de Claude Code ?"),
        message: window.t("Le jeton Claude Code est supprimé et l'entrée newmoney retirée de Claude Code. Claude Desktop n'est pas touché."),
        confirmLabel: window.t("Retirer"),
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    try {
        const result = await window.api.disconnectClaudeCode();
        mcpTokens[CLAUDE_CODE] = null;
        if (mcpInfo) {
            mcpInfo.tokens = { ...(mcpInfo.tokens || {}), [CLAUDE_CODE]: false };
            renderMcpSnippets(mcpInfo.url);
        }
        renderClientToken(CLAUDE_CODE);
        renderClientUsage(CLAUDE_CODE);
        renderClaudeCodeButtons();
        setClaudeCodeHint(
            result.removed
                ? window.t("NovaCompte est retiré de Claude Code.")
                : window.t("Le jeton Claude Code est supprimé, mais Claude Code n'a pas retiré l'entrée ({detail}) : elle sera simplement refusée.", { detail: result.detail || window.t("erreur inconnue") }),
            result.removed ? "ok" : "err"
        );
    } catch (error) {
        setClaudeCodeHint(error.message, "err");
    }
}

/**
 * Show the "Connecter" and "Retirer" buttons only when Claude Code is installed on this computer.
 */
function renderClaudeCodeButtons() {
    const available = Boolean(mcpInfo && mcpInfo.claude_cli);
    for (const id of ["mcp-cc-connect", "mcp-cc-remove"]) {
        const button = document.getElementById(id);
        if (button) button.hidden = !available;
    }
    const remove = document.getElementById("mcp-cc-remove");
    if (remove && available) remove.hidden = !hasToken(CLAUDE_CODE);
}

/**
 * Load GET /mcp/info and render status, snippets and the last use.
 */
async function refreshOptionsTab() {
    try {
        mcpInfo = await window.api.getMcpInfo();
    } catch (error) {
        setTestResult(window.t("Impossible de lire l'état MCP : {message}", { message: error.message }), "err");
        return;
    }
    renderMcpStatus(mcpInfo.enabled);
    for (const client of [CLAUDE_DESKTOP, CLAUDE_CODE, OTHER_ASSISTANT]) {
        renderClientToken(client);
        renderClientUsage(client);
    }
    renderClaudeCodeButtons();
    renderMcpSnippets(mcpInfo.url);
    renderMcpUsage(mcpInfo.last_use || null, mcpInfo.last_refusal || null);
}

/**
 * Send an MCP "initialize" to /mcp with the bearer token, then close the session it opened.
 * @param {string} token access token (the guard of /mcp ignores the browser cookie)
 * @returns {Promise<Response>}
 */
async function pingMcpEndpoint(token) {
    const authorization = { Authorization: `Bearer ${token}` };
    const response = await fetch("/mcp", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            Accept: "application/json, text/event-stream",
            ...authorization,
        },
        body: JSON.stringify({
            jsonrpc: "2.0",
            id: 1,
            method: "initialize",
            params: {
                protocolVersion: "2025-11-25",
                capabilities: {},
                clientInfo: { name: "newmoney-options-test", version: "1" },
            },
        }),
    });
    const sessionId = response.headers.get("mcp-session-id");
    if (sessionId) {
        fetch("/mcp", { method: "DELETE", headers: { "mcp-session-id": sessionId, ...authorization } }).catch(() => {});
    }
    return response;
}

/**
 * Token the test button uses: the one pasted in the test field, else the one just created.
 * @returns {string|null}
 */
function tokenToTest() {
    const pasted = document.getElementById("mcp-test-token")?.value.trim();
    return pasted || mcpTokens[CLAUDE_DESKTOP] || mcpTokens[CLAUDE_CODE] || mcpTokens[OTHER_ASSISTANT];
}

/**
 * Check from the browser that /mcp answers with the pasted token (or the one created on this page), and show the result.
 */
async function testMcpConnection() {
    setTestResult(window.t("Test en cours..."), "");
    await refreshOptionsTab();
    if (!mcpInfo) {
        return;
    }
    if (!mcpInfo.enabled) {
        setTestResult(window.t("L'accès MCP est désactivé : cochez l'interrupteur ci-dessus pour l'activer."), "err");
        return;
    }
    const token = tokenToTest();
    if (!token) {
        setTestResult(
            mcpInfo.token_configured
                ? window.t("Le test a besoin du jeton, qui n'est affiché qu'à sa création : collez celui de votre configuration Claude dans le champ, ou régénérez un jeton.")
                : window.t("Aucun jeton : créez-en un ci-dessous avant de tester."),
            "err"
        );
        return;
    }
    try {
        const response = await pingMcpEndpoint(token);
        if (response.ok) {
            setTestResult(
                window.t("Le serveur MCP répond sur {url} ({count} outils disponibles).", { url: mcpInfo.url, count: mcpInfo.tools.length }),
                "ok"
            );
        } else if (response.status === 401 || response.status === 423) {
            const body = window.i18n.fromServer(await response.json().catch(() => ({})));
            const stale =
                response.status === 401
                    ? ` ${window.t("Si ce jeton vient d'une configuration Claude, il a été régénéré depuis : mettez-la à jour.")}`
                    : "";
            setTestResult(window.t("Le serveur MCP répond mais refuse l'accès : {reason}.", { reason: body.detail || `HTTP ${response.status}` }) + stale, "err");
        } else {
            setTestResult(window.t("Le serveur MCP a répondu avec une erreur (HTTP {status}).", { status: response.status }), "err");
        }
    } catch (error) {
        setTestResult(window.t("Le serveur MCP ne répond pas : {message}", { message: error.message }), "err");
    }
    // The ping itself is now the last use or the last refusal: refresh that line.
    try {
        const info = await window.api.getMcpInfo();
        renderMcpUsage(info.last_use || null, info.last_refusal || null);
    } catch {
        // Informative only.
    }
}

/**
 * Wire the MCP toggle, copy, download and test buttons, then render the tab.
 */
function initOptionsTab() {
    const toggle = document.getElementById("mcp-toggle");
    if (!toggle) {
        return;
    }

    toggle.addEventListener("change", async () => {
        const enabled = toggle.checked;
        try {
            await window.api.setSetting(MCP_ENABLED_KEY, enabled ? "true" : "false");
            renderMcpStatus(enabled);
            setTestResult("", "");
            window.showToast(enabled ? window.t("Accès MCP activé") : window.t("Accès MCP désactivé"));
        } catch (error) {
            toggle.checked = !enabled;
            window.showToast(error.message, true);
        }
    });

    document.getElementById("mcp-test-btn")?.addEventListener("click", testMcpConnection);
    document.getElementById("mcp-desktop-token-btn")?.addEventListener("click", () => createClientToken(CLAUDE_DESKTOP));
    document.getElementById("mcp-cc-token-btn")?.addEventListener("click", () => createClientToken(CLAUDE_CODE));
    document.getElementById("mcp-other-token-btn")?.addEventListener("click", () => createClientToken(OTHER_ASSISTANT));
    document.getElementById("mcp-other-token-delete")?.addEventListener("click", deleteOtherToken);
    document.getElementById("mcp-other-format")?.addEventListener("change", renderOtherAssistant);
    document.getElementById("mcp-other-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(otherAssistantConfig(chosenOtherFormat(), mcpInfo.url, snippetToken(OTHER_ASSISTANT)));
    });
    document.getElementById("mcp-cc-connect")?.addEventListener("click", connectClaudeCode);
    document.getElementById("mcp-cc-remove")?.addEventListener("click", removeClaudeCode);
    document.getElementById("mcp-cc-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(claudeCodeCommand(mcpInfo.url, snippetToken(CLAUDE_CODE)));
    });
    document.getElementById("mcp-json-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(projectMcpJson(mcpInfo.url, snippetToken(CLAUDE_CODE)));
    });
    document.getElementById("mcp-json-download")?.addEventListener("click", () => {
        if (mcpInfo) downloadText(".mcp.json", projectMcpJson(mcpInfo.url, snippetToken(CLAUDE_CODE)));
    });
    document.getElementById("mcp-desktop-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(desktopEntryJson(mcpInfo.url, snippetToken(CLAUDE_DESKTOP)));
    });
    document.getElementById("mcp-desktop-full-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(desktopConfigJson(mcpInfo.url, snippetToken(CLAUDE_DESKTOP)));
    });
    document.getElementById("mcp-extension-open")?.addEventListener("click", showDesktopExtension);
    document.getElementById("mcp-extension-download")?.addEventListener("click", downloadDesktopExtension);
    setDesktopInstallCommand(null);
    window.platform.ready.then(() => setDesktopInstallCommand(null)); // a Mac has another command
    document.getElementById("mcp-extension-command-copy")?.addEventListener("click", () => {
        copyText(document.getElementById("mcp-extension-command")?.textContent || "");
    });
    document.getElementById("mcp-extension-token-copy")?.addEventListener("click", () => {
        if (mcpTokens[CLAUDE_DESKTOP]) {
            copyText(mcpTokens[CLAUDE_DESKTOP]);
        } else {
            window.showToast(window.t("Le jeton Claude Desktop n'est affiché qu'à sa création : régénérez-le pour le copier."), true);
        }
    });
    document.getElementById("mcp-desktop-script-copy")?.addEventListener("click", () => {
        if (mcpInfo) copyText(desktopInstallScript(mcpInfo.url, mcpTokens[CLAUDE_DESKTOP]));
    });

    // Loaded each time the page is shown (the switch may have changed through Claude).
    window.onTabShown("tab-options", () => refreshOptionsTab());
}

/**
 * Show the application version (GET /health) at the foot of the menu and in Options > A propos.
 * Failures are silent: the version is informative and must never block the page.
 */
async function renderAppVersion() {
    try {
        const { version } = await window.api.getHealth();
        if (!version) {
            return;
        }
        const label = `v${version}`;
        for (const id of ["app-version-sidebar", "app-version-options"]) {
            const element = document.getElementById(id);
            if (element) {
                element.textContent = label;
            }
        }
    } catch {
        // Version unavailable: leave the placeholders empty.
    }
}

/** Whether the server runs in Docker server mode (read from /health with the update row). */
let updateCheckServerMode = false;

/**
 * Show the "check for updates" row of Options > A propos when the server has a public
 * repository to ask (GET /health, "update_check"), and wire its button. Nothing is fetched
 * here beyond /health: GitHub is only reached from the click handler of the button.
 * The same answer gives the address of the source code, shown as a link next to the licence.
 * Failures are silent: the row then stays hidden.
 */
async function initUpdateCheck() {
    try {
        const health = await window.api.getHealth();
        if (!health || health.update_check !== true) {
            return;
        }
        const source = document.getElementById("source-code-link");
        if (source && typeof health.source_url === "string" && health.source_url.startsWith("https://github.com/")) {
            source.href = health.source_url;
            source.hidden = false;
        }
        document.getElementById("update-check-row")?.removeAttribute("hidden");
        document.getElementById("update-check-btn")?.addEventListener("click", checkForUpdates);
        updateCheckServerMode = health.server_mode === true;
    } catch {
        // Health unavailable: leave the row hidden.
    }
}

/**
 * Ask for the latest public release and write the answer in #update-check-result.
 * The button is disabled during the call; an error shows the French detail of the response.
 * In server mode the sentence of an available update tells to update the server image.
 * @returns {Promise<void>}
 */
async function checkForUpdates() {
    const button = document.getElementById("update-check-btn");
    const result = document.getElementById("update-check-result");
    if (!button || !result) {
        return;
    }
    button.disabled = true;
    result.textContent = "";
    try {
        const answer = await window.activity.track(window.api.checkUpdates(), window.t("Recherche d'une mise à jour..."));
        if (answer.latest === null) {
            result.textContent = window.t("Aucune version publiée pour l'instant.");
        } else if (answer.newer) {
            result.textContent = `${window.t("La version {version} est disponible.", { version: answer.latest })} `;
            const link = document.createElement("a");
            link.href = answer.url;
            link.target = "_blank";
            link.rel = "noopener";
            link.textContent = window.t("Voir la version");
            result.append(link);
            if (updateCheckServerMode) {
                result.append(` ${window.t("Mettez à jour l'image du serveur.")}`);
            }
        } else {
            result.textContent = window.t("Vous avez la dernière version ({current}).", { current: answer.current });
        }
    } catch (error) {
        result.textContent = error.message || window.t("La vérification a échoué.");
    } finally {
        button.disabled = false;
    }
}

document.addEventListener("DOMContentLoaded", initOptionsTab);
document.addEventListener("DOMContentLoaded", renderAppVersion);
document.addEventListener("DOMContentLoaded", initUpdateCheck);
