"""Cleans raw bank payee labels so the same merchant always gets the same name."""

import re
from functools import lru_cache

PREFIX_PATTERN = re.compile(r"^(CARTE|PRLV SEPA|VIR SEPA|PRLV|VIR)\s+", re.IGNORECASE)
DATE_PATTERN = re.compile(r"\b\d{2}/\d{2}(?:/\d{2,4})?\b")
CARD_REF_PATTERN = re.compile(r"\bCB\*\d+\b", re.IGNORECASE)
WHITESPACE_PATTERN = re.compile(r"\s+")
# Words that only say how an operation was paid: a rule made of them alone names nobody.
_PAYMENT_WORDS = frozenset({"CARTE", "CB", "PRLV", "VIR", "SEPA", "INST"})


def normalize_payee(raw: str, keep_prefix: bool = False) -> str:
    """Return the payee in upper case, without the noise banks add around it.

    Removes a leading CARTE, PRLV SEPA, VIR SEPA, PRLV or VIR prefix, dates (DD/MM, DD/MM/YY[YY]),
    card references (CB*1234) and repeated whitespace. With keep_prefix, the prefix stays.
    """
    text = raw.upper()
    if not keep_prefix:
        text = PREFIX_PATTERN.sub("", text)
    text = DATE_PATTERN.sub("", text)
    text = CARD_REF_PATTERN.sub("", text)
    text = WHITESPACE_PATTERN.sub(" ", text).strip()
    return text


@lru_cache(maxsize=1024)
def names_prefix(pattern: str) -> bool:
    """True when a text typed in a rule starts with a prefix that normalize_payee removes ("CARTE DIFFEREE").

    Such a text can never be found at the start of a normalized payee: the rule must also look at the
    payee with its prefix. False when nothing but payment words is typed ("CARTE", "PRLV SEPA"): the rule
    would suddenly match every card payment or every direct debit.
    """
    text = pattern.strip().upper()
    return PREFIX_PATTERN.match(text) is not None and not set(text.split()) <= _PAYMENT_WORDS
