"""Independent check of the securities taken over from Money.

Recomputes, straight from the Money tables, the cash, the units and the value of every investment
account. It shares nothing with mny_portfolio on purpose: a mistake there must not hide itself here.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

NO_DATE = "9999"
SIGNS = {1: 1, 9: 1, 10: 1, 12: 1, 2: -1, 13: -1}
"""What each activity does to the units."""
INCOMES = (3, 4, 6, 7)


def _number(value: object) -> Decimal:
    """Number of a row, 0 when it cannot be read or makes no sense."""
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return Decimal(0)
    return number if number.is_finite() and abs(number) < Decimal("1e12") else Decimal(0)


def _cents(value: object) -> Decimal:
    """Amount of a row to the cent, as Money shows it."""
    return _number(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def money_figures(tables: dict[str, list[dict]], today: str) -> list[dict]:
    """Figures of each investment account according to Money: hacct, cash, units by hsec, value of the securities.

    Cash: opening balances plus every row of the cash account, plus the rows of the investment
    account that are no activity. Units: open lots where Money keeps lots, else what came in
    minus what went out. Price: the latest one up to today (YYYY-MM-DD); value is None when a held
    security is in another currency, or has no price as recent as its last buy or sale.
    unread: activities these rules cannot count, so that nothing is called equal to Money.
    """
    accounts = {row.get("hacct"): row for row in tables.get("ACCT", [])}
    quantities = {row.get("htrn"): _number(row.get("qty")) for row in tables.get("TRN_INV", [])}
    other_currencies = {row.get("hcrnc") for row in tables.get("CRNC", []) if str(row.get("szIsoCode") or "").strip().upper() not in ("", "EUR")}
    foreign = {row.get("hsec") for row in tables.get("SEC", []) if row.get("hcrnc") in other_currencies}
    linked = {pair.get(side) for pair in tables.get("TRN_XFER", []) for side in ("htrnFrom", "htrnLink")}
    ignored = {row.get("hsec") for row in tables.get("SEC", []) if row.get("sct") in (7, 9)}
    rows = [
        row for row in tables.get("TRN", [])
        if row.get("frq") == -1 and not int(row.get("grftt") or 0) & 64
    ]
    latest: dict[object, tuple[str, int, Decimal]] = {}
    for row in tables.get("SP", []):
        day, price = str(row.get("dt") or NO_DATE)[:10], _number(row.get("dPrice"))
        if day <= today and not day.startswith("+") and price > 0:
            found = (day, int(row.get("hsp") or 0), price)
            latest[row.get("hsec")] = max(latest.get(row.get("hsec"), found), found)
    last_trade: dict[object, str] = {}
    for row in rows:
        day = str(row.get("dt") or "")[:10]
        if row.get("act") in (1, 2) and row.get("hsec") is not None and re.fullmatch(r"(19|20|21)\d\d-\d\d-\d\d", day):
            last_trade[row["hsec"]] = max(last_trade.get(row["hsec"], ""), day)
    result = []
    for hacct, account in accounts.items():
        if account.get("at") != 5:
            continue
        related = accounts.get(account.get("hacctRel"))
        paired = (
            related is not None and related.get("at") != 5 and related.get("hacctRel") == hacct
            and related.get("hcrnc") not in other_currencies
        )
        unread = 0
        cash = _cents(account.get("amtOpen")) + (_cents(related.get("amtOpen")) if paired else 0)
        units: dict[object, Decimal] = {}
        lots: dict[object, Decimal] = {}
        for row in rows:
            if paired and row.get("hacct") == account.get("hacctRel"):
                cash += _cents(row.get("amt"))
            elif row.get("hacct") == hacct:
                act, hsec, amount = row.get("act"), row.get("hsec"), _cents(row.get("amt"))
                quantity = quantities.get(row.get("htrn"), Decimal(0))
                if hsec in (None, -1) and act not in SIGNS and act not in INCOMES and act != 8:
                    cash += amount
                elif act in INCOMES or act == 8:
                    if row.get("htrn") not in linked and amount and act != 8:
                        unread += 1
                elif act in SIGNS and quantity > 0 and hsec not in ignored and hsec not in (None, -1):
                    units[hsec] = units.get(hsec, Decimal(0)) + SIGNS[act] * quantity
                elif amount or quantity:
                    unread += 1
        for lot in tables.get("LOT", []):
            if lot.get("hacct") == hacct and lot.get("hsec") not in ignored:
                held = _number(lot.get("qty")) if lot.get("lott") == 0 else Decimal(0)
                lots[lot.get("hsec")] = lots.get(lot.get("hsec"), Decimal(0)) + held
        units.update(lots)
        units = {hsec: round(quantity, 10) for hsec, quantity in units.items() if round(quantity, 10)}
        value: Decimal | None = Decimal(0)
        for hsec, quantity in units.items():
            if hsec not in latest or hsec in foreign or latest[hsec][0] < last_trade.get(hsec, ""):
                value = None
                break
            value += (quantity * latest[hsec][2]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result.append({"hacct": hacct, "cash": cash, "units": units, "value": value, "unread": unread})
    return result
