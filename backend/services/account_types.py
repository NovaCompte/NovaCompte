"""Account types: their labels, the availability each one implies, and the guess from a name.

The type of an account is precise (Livret, PEL, Assurance vie, PEA, PER...) and decides its
availability, which is what every calculation uses (savings, net worth by availability,
Sankey, checks). The availability is only a default: the Comptes form and the MCP tools let
the user correct it for a special case (a PER held as an investment, for example).

accounts.type stays free text: an account created by an older version, an import or Claude may
carry another value, which is shown as typed and gets no default availability.

Same list, same order, as ACCOUNT_TYPES in frontend/js/accounts.js
(tests/test_account_types.py checks it).
"""

import re
from typing import Optional

# key: (label, default availability), in the order of the form, from the most to the least liquid.
ACCOUNT_TYPES: dict[str, tuple[str, str]] = {
    "courant": ("Courant", "daily"),
    "carte": ("Carte", "daily"),
    "especes": ("Espèces", "daily"),
    "epargne": ("Livret / épargne disponible", "immediate"),
    "epargne_bloquee": ("Épargne bloquée (PEL, CEL, CAT)", "locked"),
    "assurance_vie": ("Assurance vie", "invested"),
    "pea": ("PEA", "invested"),
    "per": ("PER (retraite)", "locked"),
    "pee": ("PEE / épargne salariale", "locked"),
    "titres": ("Compte titres", "invested"),
    "credit": ("Crédit", "debt"),
}

# Largest gap in days between the debit of a card on the current account and its settlement line
# on the card account: a statement closed on the 30th is often debited in the first days of the
# next month. Below half a month, so two monthly settlements of the same amount stay apart.
CARD_SETTLEMENT_WINDOW_DAYS = 15

ACCOUNT_TYPE_LABELS: dict[str, str] = {key: label for key, (label, _) in ACCOUNT_TYPES.items()}

# Guess of the precise type from an account name, tried in this order. PEE comes before PER and
# PEA so that "PEE Amundi" is not read otherwise; the loan words are left to the caller. Two
# letters (AV, CT) are only read in capitals, as in mny_import ("av. Foch").
_NAME_RULES: tuple[tuple[str, re.Pattern], ...] = (
    ("assurance_vie", re.compile(r"(?i:assurance[ -]?vie|linxea|spirica)|\bAV\b")),
    ("pee", re.compile(r"\bpee\b|\bpei\b|[ée]pargne salariale|int[ée]ressement|participation",
                       re.IGNORECASE)),
    ("per", re.compile(r"\bper\b|\bperp\b|\bpere\b|\bpero\b|\bperin\b|\bperco\w*|\bperec\w*|retraite",
                       re.IGNORECASE)),
    ("pea", re.compile(r"\bpea\b|\bpea[- ]?pme\b", re.IGNORECASE)),
    ("titres", re.compile(r"(?i:\bcto\b|comptes?[ -]titres?|trade republic)|\bCT\b")),
    ("epargne_bloquee", re.compile(r"\bpel\b|\bcel\b|\bcat\b|bloqu|[àa] terme", re.IGNORECASE)),
)


def normalize_type(value: Optional[str]) -> str:
    """Key of a type as compared everywhere: trimmed, lower case ("PEA " -> "pea")."""
    return (value or "").strip().lower()


def is_card(account_type: Optional[str]) -> bool:
    """True for a card account: its purchases are settled by a transfer, usually once a month."""
    return normalize_type(account_type) == "carte"


def default_availability(account_type: Optional[str]) -> Optional[str]:
    """Availability implied by a type, None for a type outside ACCOUNT_TYPES."""
    entry = ACCOUNT_TYPES.get(normalize_type(account_type))
    return entry[1] if entry else None


def guess_type_from_name(name: Optional[str]) -> Optional[str]:
    """Precise type read from an account name ("Spirica Assurance Vie" -> "assurance_vie").

    Returns None when the name names no product; the caller then keeps its own type.
    """
    for key, pattern in _NAME_RULES:
        if pattern.search(name or ""):
            return key
    return None
