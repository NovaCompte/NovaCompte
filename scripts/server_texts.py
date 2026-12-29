"""French texts the server sends to the page, read from the source of backend/.

The services write their messages in French, for the page and for Claude (MCP). The page puts them in
the language of the interface when it shows them (window.i18n.server, frontend/js/i18n.js), from
frontend/js/i18n/en-server.js. This module lists the messages to translate, so that a test fails when a
new one has no English. A value of an f-string becomes {1}, {2}... in the order of the sentence, and a
plural written `mouvement{'s' if n > 1 else ''}` gives its two sentences.
"""

import ast
from itertools import product
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"

# Whole files whose texts never reach the page: the MCP layer, the console, the texts of the banks.
FILES_NOT_SHOWN = {
    "serve.py": "console", "server_mode.py": "console of the container", "services/recurring.py": "words of bank labels",
    "services/seed_categories.py": "names of categories", "services/month_status.py": "read by Claude only",
    "services/help_docs.py": "the help is still in French", "schemas.py": "a 422 body is a list, never shown as it is",
}

# Texts that look French but are not shown: data written in the base or in a file, search patterns.
NOT_SHOWN = {
    "avant mise à jour de la base", "avant fusion de categories", "avant suppression de regle", "[jeton masqué]",
    "AU AUX ET EN DU SUR OU MA MON", "DÉPENSES", "Sous-catégorie", "Groupe de catégories", "Archivée", "Nb opérations",
    "groupe de categories", "groupe de rapport", "Mouvement d'argent repris de Money", "titre interne de Money", "Repris de Money",
    "modifiée. {1}", "désactivée. {1}", "Échéance {1}/{2}", "{1} - intérêts", "Échéance {1}/{2} - {3}", "Intérêts d'emprunt",
    "Recalage : capital restant dû selon la banque {1}, écart {2}", "Remboursement de capital",
    r"^(numero |n |no |iban |identifiant )?(de |du )?(compte|account)( number| numero)?$|^iban$",
}

# Calls whose arguments go to the log or to the database.
_SILENT_CALLS = {"debug", "info", "warning", "error", "exception", "execute", "compile"}


def _variants(node: ast.expr) -> list[list[str | None]] | None:
    """The sentences a string expression can give, each as pieces: a text, or None for a value."""
    if isinstance(node, ast.Constant):
        return [[node.value]] if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        choices = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                choices.append([[part.value]])
                continue
            value = part.value
            if isinstance(value, ast.IfExp) and all(isinstance(side, ast.Constant) and isinstance(side.value, str) for side in (value.body, value.orelse)):
                choices.append([[value.body.value], [value.orelse.value]])
            else:
                choices.append([[None]])
        # The same condition decides every "s" of a sentence: all singular or all plural.
        width = max((len(choice) for choice in choices), default=1)
        aligned = [choice if len(choice) == width else choice * width for choice in choices]
        return [[piece for part in row for piece in part] for row in zip(*aligned, strict=True)] or [[""]]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _variants(node.left), _variants(node.right)
        if left is None and right is None:
            return None
        return [a + b for a, b in product(left or [[None]], right or [[None]])]
    return None


def _template(pieces: list[str | None]) -> str:
    """Sentence with its values numbered: ["Reste ", None] is "Reste {1}"."""
    count = 0
    text = ""
    for piece in pieces:
        if piece is None:
            count += 1
            text += f"{{{count}}}"
        else:
            text += piece
    return text


def server_texts(looks_french) -> dict[str, str]:
    """{sentence: "file.py:line"} of every French text of backend/ that the page can show.

    looks_french is the test of check_i18n.py; a message of a `raise` without an accent passes it less
    often, so a single French word is enough there.
    """
    found: dict[str, str] = {}
    for path in sorted(BACKEND.rglob("*.py")):
        name = path.relative_to(BACKEND).as_posix()
        if name in FILES_NOT_SHOWN or name.startswith("mcp/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))

        def visit(node: ast.AST, name: str = name) -> None:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                return  # docstring
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _SILENT_CALLS:
                return
            variants = _variants(node) if isinstance(node, ast.expr) else None
            if variants is None:
                for child in ast.iter_child_nodes(node):
                    visit(child)
                return
            for pieces in variants:
                text = _template(pieces)
                if text not in NOT_SHOWN and looks_french(text):
                    found.setdefault(text, f"{name}:{node.lineno}")

        visit(tree)
    return found
