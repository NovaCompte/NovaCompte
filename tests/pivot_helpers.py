"""Test helpers to read run_pivot results section by section."""

SIGNED_FIELDS = ("total", "monthly_average", "compare_total", "delta", "delta_pct")


def _data_sign(row: dict, sign: int) -> dict:
    """Copy of a row with its amounts back in the data sign (expenses negative)."""
    copy = dict(row)
    copy["values"] = {key: sign * value for key, value in row["values"].items()}
    for name in SIGNED_FIELDS:
        if copy.get(name) is not None:
            copy[name] = sign * copy[name]
    return copy


def data_rows(result: dict) -> list[dict]:
    """All section rows in order (income first), amounts in the data sign.

    Lets the tests written before the income / expense sections keep asserting
    signed amounts (an expense of 10 reads -10).
    """
    return [
        _data_sign(row, section["sign"])
        for section in result["sections"]
        for row in section["rows"]
    ]


def section(result: dict, key: str) -> dict:
    """The section with this key ("income" or "expense"); KeyError when absent."""
    for item in result["sections"]:
        if item["key"] == key:
            return item
    raise KeyError(key)
