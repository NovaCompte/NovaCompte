"""Cleans raw bank payee labels so the same merchant always gets the same name."""

import re

PREFIX_PATTERN = re.compile(r"^(CARTE|PRLV SEPA|VIR SEPA|PRLV|VIR)\s+", re.IGNORECASE)
DATE_PATTERN = re.compile(r"\b\d{2}/\d{2}(?:/\d{2,4})?\b")
CARD_REF_PATTERN = re.compile(r"\bCB\*\d+\b", re.IGNORECASE)
WHITESPACE_PATTERN = re.compile(r"\s+")


def normalize_payee(raw: str) -> str:
    """Return the payee in upper case, without the noise banks add around it.

    Removes a leading CARTE, PRLV SEPA, VIR SEPA, PRLV or VIR prefix, dates (DD/MM, DD/MM/YY[YY]),
    card references (CB*1234) and repeated whitespace.
    """
    text = raw.upper()
    text = PREFIX_PATTERN.sub("", text)
    text = DATE_PATTERN.sub("", text)
    text = CARD_REF_PATTERN.sub("", text)
    text = WHITESPACE_PATTERN.sub(" ", text).strip()
    return text
