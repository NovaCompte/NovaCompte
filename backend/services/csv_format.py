"""How the CSV exports are written so that a French Excel opens them as they are."""

from typing import Optional

CSV_BOM = chr(0xFEFF)  # UTF-8 BOM so Excel detects the encoding
CSV_NEWLINE = "\r\n"
CSV_DELIMITER = ";"
CSV_FORMULA_PREFIXES = "=+-@\t\r"


def csv_number(value: Optional[float]) -> str:
    """Format a number for French Excel: 2 decimals, comma separator, no "-0,00", empty for None."""
    return "" if value is None else f"{round(value, 2) + 0.0:.2f}".replace(".", ",")


def csv_text(value: str) -> str:
    """Neutralize spreadsheet formula injection: a leading quote makes Excel read text."""
    return "'" + value if value[:1] and value[:1] in CSV_FORMULA_PREFIXES else value
