"""Securities of a Money extract: decides what becomes of every row of an investment account.

Pure reading, no database: plan_portfolio turns the Money tables into a PortfolioPlan that
mny_import then writes. Conventions read on a real file (see the design of 25/11/2026):

- ACCT.at = 5 is an investment account; hacctRel links it, both ways, to its cash account. Both
  become one NovaCompte account.
- TRN.act gives the activity, TRN_INV its quantity (always positive), price and fees. TRN.hcat is
  not reliable on those rows and is never read.
- The cash side is a second TRN row of the opposite amount, paired by TRN_XFER. It may be in the
  cash account (merged: the buy or sale itself moves the cash), in another account (then the
  securities row stays a transfer, and the buy or sale offsets it) or missing.

Whatever is odd never stops the import and is never dropped in silence: the cash is kept, as a
neutral movement when its meaning is unknown, the number of units is kept by a statement, and the
case is listed in issues or reasons.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation

from backend.models import PortfolioOperation
from backend.services.portfolio_engine import ZERO, Position, apply_operation, line_value, round_cents
from backend.services.portfolio_service import ISIN

INVESTMENT_AT = 5
IGNORED_SECURITY_TYPES = {7: "indice", 9: "titre interne de Money"}
STOCK_TYPE = 1
BUY, SELL, DIVIDEND, INTEREST, OTHER_INCOME, OTHER_EXPENSE, CAPITAL_RETURN, REINVEST, REINVEST_INTEREST, ADD, REMOVE = (
    1, 2, 3, 4, 6, 7, 8, 9, 10, 12, 13,
)
"""Money activities (TRN.act). 10, reinvested interest, was read on a test file on 28/11/2026: same
shape as 9 (negative amount, no cash row, units, price and fees in TRN_INV)."""
INCOME_ACTS = {DIVIDEND, INTEREST, OTHER_INCOME, OTHER_EXPENSE}
QUANTITY_ACTS = {BUY, SELL, REINVEST, REINVEST_INTEREST, ADD, REMOVE}
ADDING_ACTS = {BUY, REINVEST, REINVEST_INTEREST, ADD}
KNOWN_ACTS = INCOME_ACTS | QUANTITY_ACTS | {CAPITAL_RETURN}
INCOME_LABELS = {
    DIVIDEND: "Dividende",
    INTEREST: "Intérêts",
    OTHER_INCOME: "Autre revenu",
    OTHER_EXPENSE: "Frais",
    CAPITAL_RETURN: "Remboursement de capital",
}
INCOME_CATEGORIES = {
    DIVIDEND: ("Dividendes", "revenu"),
    INTEREST: ("Intérêts", "revenu"),
    OTHER_INCOME: ("Autres revenus", "revenu"),
    OTHER_EXPENSE: ("Frais bancaires", "depense"),
}
MAX_NUMBER = Decimal("1000000000000")
TENTH_DECIMAL = Decimal("0.0000000001")
UNIT_TOLERANCE = Decimal("0.000001")
"""Money adds floats: below this, two numbers of units are the same."""
MIN_YEAR, MAX_YEAR = 1900, 2200


def money_decimal(value: object) -> Decimal | None:
    """Number of a Money row as a Decimal with at most 10 decimals; None when missing, infinite or out of range."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if not number.is_finite() or abs(number) > MAX_NUMBER:
        return None
    return number.quantize(TENTH_DECIMAL, rounding=ROUND_HALF_UP).normalize() + ZERO


def money_cents(value: object) -> Decimal | None:
    """Amount of a Money row rounded to the cent, or None when unreadable."""
    number = money_decimal(value)
    return None if number is None else round_cents(number)


def parse_money_date(value: object) -> date | None:
    """Date part of a Money timestamp; None for a missing, sentinel ("+10000-...") or impossible date."""
    if not isinstance(value, str) or value.startswith("+"):
        return None
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return day if MIN_YEAR <= day.year <= MAX_YEAR else None


def has_security(row: dict) -> bool:
    """Whether a TRN row names a security; Money writes -1 for "none" in several columns."""
    return row.get("hsec") not in (None, -1)


def carve_split_cash(tables: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Take the parts of a split of a cash account that face a securities row out of their split.

    Returns new tables where such a part is an operation of its own, and its split is smaller by as
    much. Otherwise a buy would count as an expense and a dividend would never be an income. Only
    in the cash account of the investment account: a split of another bank account stays as the
    bank shows it.
    """
    if "TRN_INV" not in tables:
        return tables
    accounts = _unique_rows(tables.get("ACCT", []), "hacct")
    rows = {row["htrn"]: row for row in tables["TRN"]}
    parent_of = {link.get("htrn"): link.get("htrnParent") for link in tables.get("TRN_SPLIT", [])}
    carved: dict[int, dict] = {}
    parents: dict[int, dict] = {}
    for pair in tables.get("TRN_XFER", []):
        for part, facing in ((pair.get("htrnFrom"), pair.get("htrnLink")), (pair.get("htrnLink"), pair.get("htrnFrom"))):
            child, other = rows.get(part), rows.get(facing)
            parent = rows.get(parent_of.get(part))
            if child is None or other is None or parent is None or part in carved:
                continue
            account = accounts.get(other.get("hacct"), {})
            if account.get("at") != INVESTMENT_AT or parent.get("hacct") != account.get("hacctRel"):
                continue
            total = money_cents(parents.get(parent["htrn"], parent).get("amt"))
            amount = money_cents(child.get("amt"))
            if total is None or amount is None or not has_security(other):
                continue
            parents[parent["htrn"]] = {**parent, "amt": str(total - amount)}
            carved[part] = {
                **child, "hacct": parent["hacct"], "dt": parent.get("dt"), "cs": parent.get("cs"),
                "lHpay": parent.get("lHpay"), "hacctLink": other["hacct"], "frq": parent.get("frq"), "grftt": 0,
            }
    if not carved:
        return tables
    links = [link for link in tables["TRN_SPLIT"] if link.get("htrn") not in carved]
    kept = {link.get("htrnParent") for link in links}
    for htrn, parent in parents.items():
        if htrn not in kept and money_cents(parent["amt"]) == 0:
            parent["emptied"] = True
    trn = [carved.get(row["htrn"]) or parents.get(row["htrn"]) or row for row in tables["TRN"]]
    return {**tables, "TRN": trn, "TRN_SPLIT": links}


@dataclass
class PlannedInstrument:
    """A security to create."""

    name: str
    kind: str
    isin: str | None
    symbol: str | None


@dataclass
class PlannedOperation:
    """A line of the securities journal to create."""

    hacct: int
    hsec: int
    day: date
    kind: str
    quantity: Decimal
    unit_price: Decimal | None = None
    fees: Decimal = ZERO
    cost: Decimal | None = None
    note: str | None = None


@dataclass
class CashRole:
    """What a cash movement tied to a security becomes: an income of a category, or neutral (act None)."""

    hsec: int | None
    act: int | None
    label: str


@dataclass
class ExtraCash:
    """Cash movement to add in the investment account, when Money paid it straight to another account."""

    hacct: int
    htrn: int
    day: date
    amount: Decimal
    role: CashRole


@dataclass
class PortfolioPlan:
    """Everything the import has to write for the securities, and what it must say about it."""

    status: str = "none"  # none | absent (no securities table in the file) | included
    investment: set[int] = field(default_factory=set)
    """hacct of the investment accounts taken over (euros, not a watch list)."""
    cash_of: dict[int, int] = field(default_factory=dict)
    """hacct of a merged cash account -> hacct of its investment account."""
    watch: set[int] = field(default_factory=set)
    foreign: dict[int, str] = field(default_factory=dict)
    """hacct of an investment account in another currency -> currency code."""
    instruments: dict[int, PlannedInstrument] = field(default_factory=dict)
    operations: list[PlannedOperation] = field(default_factory=list)
    prices: dict[tuple[int, date], Decimal] = field(default_factory=dict)
    prices_aside: Counter = field(default_factory=Counter)
    merged: set[int] = field(default_factory=set)
    """htrn of the rows that became part of another one."""
    journal: set[int] = field(default_factory=set)
    """htrn of the securities rows that live in the journal only."""
    aside: dict[int, str] = field(default_factory=dict)
    """htrn -> reason, for the rows left out."""
    cash_roles: dict[int, CashRole] = field(default_factory=dict)
    extra_cash: list[ExtraCash] = field(default_factory=list)
    forced_links: dict[int, int] = field(default_factory=dict)
    """htrn of a securities row kept as a transfer -> hacct on the other side."""
    issues: list[dict] = field(default_factory=list)


@dataclass
class _Event:
    """One securities row, read and checked."""

    htrn: int
    act: int
    day: date
    quantity: Decimal | None
    price: Decimal | None
    fees: Decimal
    amount: Decimal | None
    effect: Decimal | None
    """Effect on the cash of the account, None when Money has no cash side."""
    emit_neutral: Callable[[], None]


def _unique_rows(rows: list[dict], key: str) -> dict:
    """First row of each key; rows without a usable key are left out."""
    result: dict = {}
    for row in rows:
        value = row.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result.setdefault(value, row)
    return result


class _Planner:
    """Builds a PortfolioPlan from the tables (see the module docstring)."""

    def __init__(self, tables: dict[str, list[dict]], real: list[dict], today: date) -> None:
        self.tables = tables
        self.today = today
        self.accounts = _unique_rows(tables.get("ACCT", []), "hacct")
        self.securities = _unique_rows(tables.get("SEC", []), "hsec")
        self.details = _unique_rows(tables.get("TRN_INV", []), "htrn")
        self.currencies = _unique_rows(tables.get("CRNC", []), "hcrnc")
        self.real = {row["htrn"]: row for row in real}
        self.everything = {row["htrn"]: row for row in tables.get("TRN", [])}
        self.plan = PortfolioPlan()
        self.split_parts = {link.get("htrn") for link in tables.get("TRN_SPLIT", [])}
        self.partners: dict[int, int] = {}
        self.by_holding: dict[tuple[int, int], list[_Event]] = {}
        self.last_day: dict[tuple[int, int], date] = {}

    def build(self) -> PortfolioPlan:
        """Plan everything, or only say why not when the file holds no securities table."""
        if not any(row.get("at") == INVESTMENT_AT for row in self.accounts.values()):
            return self.plan
        if "TRN_INV" not in self.tables:
            self.plan.status = "absent"
            return self.plan
        self.plan.status = "included"
        self._sort_accounts()
        self._pair_rows()
        self._read_rows()
        self._internal_transfers()
        self._orphan_cash()
        positions = {key: self._replay(key, events) for key, events in sorted(self.by_holding.items())}
        self._check_lots(positions)
        self._read_prices()
        self._report_splits()
        return self.plan

    # ---- Accounts ----

    def _currency(self, row: dict) -> str:
        """Currency code of an account or a security; euros when Money does not say."""
        code = self.currencies.get(row.get("hcrnc"), {}).get("szIsoCode")
        return code.strip().upper() if isinstance(code, str) and code.strip() else "EUR"

    def _account_name(self, hacct: int) -> str:
        return str(self.accounts.get(hacct, {}).get("szFull") or "").strip() or f"Compte Money {hacct}"

    def _issue(self, hacct: int, message: str, day: date | None = None, hsec: int | None = None) -> None:
        name = self._security_name(hsec) if hsec is not None else None
        self.plan.issues.append(
            {"account": self._account_name(hacct), "date": day, "security": name, "message": message}
        )

    def _sort_accounts(self) -> None:
        """Find the accounts to take over, and the cash account of each one (once, and only both ways)."""
        with_units = {lot.get("hacct") for lot in self.tables.get("LOT", [])}
        for htrn, row in self.real.items():
            if money_decimal(self.details.get(htrn, {}).get("qty")):
                with_units.add(row.get("hacct"))
        for hacct, row in self.accounts.items():
            if row.get("at") != INVESTMENT_AT:
                continue
            if row.get("fWatch") is True and hacct not in with_units:
                self.plan.watch.add(hacct)
            elif (code := self._currency(row)) != "EUR":
                self.plan.foreign[hacct] = code
                self._issue(hacct, f"Compte en {code} : ses titres ne sont pas repris.")
            else:
                self.plan.investment.add(hacct)
        for hacct in sorted(self.plan.investment):
            related = self.accounts[hacct].get("hacctRel")
            cash = self.accounts.get(related)
            if cash is None:
                continue
            if cash.get("at") == INVESTMENT_AT or cash.get("hacctRel") != hacct:
                self._issue(hacct, "Son compte de liquidités n'est pas relié dans les deux sens : il reste séparé.")
            elif self._currency(cash) != "EUR":
                self._issue(hacct, "Son compte de liquidités est en devise : il reste séparé.")
            else:
                self.plan.cash_of[related] = hacct

    def _home(self, hacct: object) -> object:
        """The account a row ends up in, once the cash accounts are merged."""
        return self.plan.cash_of.get(hacct, hacct)

    # ---- Rows ----

    def _is_securities_row(self, row: dict) -> bool:
        """A row of an investment account that is an activity (a fee of the account names no security)."""
        return row.get("hacct") in self.plan.investment and (has_security(row) or row.get("act") in KNOWN_ACTS)

    def _pair_rows(self) -> None:
        """Other side of each securities row: TRN_XFER, else the only cash row that can be it. Each is used once."""
        taken: set[int] = set()
        for pair in self.tables.get("TRN_XFER", []):
            left, right = pair.get("htrnFrom"), pair.get("htrnLink")
            if left == right or left not in self.everything or right not in self.everything:
                continue
            if left in taken or right in taken:
                continue
            taken.update((left, right))
            self.partners[left] = right
            self.partners[right] = left
        waiting: dict[tuple, list[int]] = {}
        for htrn, row in self.real.items():
            if row.get("hacct") in self.plan.cash_of and htrn not in taken:
                key = (row["hacct"], row.get("hacctLink"), row.get("dt"), money_cents(row.get("amt")))
                waiting.setdefault(key, []).append(htrn)
        for htrn, row in self.real.items():
            amount = money_cents(row.get("amt"))
            if not self._is_securities_row(row) or htrn in taken or amount is None:
                continue
            key = (row.get("hacctLink"), row["hacct"], row.get("dt"), -amount)
            candidates = waiting.get(key)
            if candidates and len(candidates) == 1:
                other = candidates.pop()
                taken.update((htrn, other))
                self.partners[htrn], self.partners[other] = other, htrn

    def _read_rows(self) -> None:
        """Give every row of the watch lists, foreign accounts and investment accounts its place."""
        for htrn, row in self.real.items():
            hacct = row.get("hacct")
            if hacct in self.plan.watch:
                self.plan.aside[htrn] = "Liste de suivi"
            elif hacct in self.plan.foreign and has_security(row):
                self.plan.aside[htrn] = "Titre d'un compte en devise"
            elif self._is_securities_row(row):
                self._read_securities_row(htrn, row)

    def _read_securities_row(self, htrn: int, row: dict) -> None:
        """Turn one securities row into an event of its holding, an income, or a reason to leave it."""
        plan = self.plan
        hacct, hsec, act = row["hacct"], row.get("hsec"), row.get("act")
        amount = money_cents(row.get("amt"))
        other = self.partners.get(htrn)
        cash = self.real.get(other)
        same_account = cash is not None and self._home(cash.get("hacct")) == hacct
        day = parse_money_date(row.get("dt")) or (parse_money_date(cash.get("dt")) if same_account else None)
        effect: Decimal | None = None
        detail = self.details.get(htrn, {})
        quantity = money_decimal(detail.get("qty"))
        if cash is not None and self._is_securities_row(cash):
            # Two securities rows facing each other (units moved between accounts): none of them is cash.
            same_account, other = False, None
        elif same_account:
            effect = money_cents(cash.get("amt"))
            if effect is None or parse_money_date(cash.get("dt")) is None:
                # Without its own amount or date the cash row is left out by the import: nothing to mirror.
                effect, same_account = None, False
            elif amount is not None and effect != -amount:
                self._issue(hacct, "Le mouvement et sa ligne d'espèces n'ont pas le même montant : celui des espèces est gardé.", day, hsec)
        elif other is not None and self._home(self.everything[other].get("hacct")) != hacct and amount is not None:
            effect = -amount  # paid to or from another account: the row stays as the transfer between both
            if cash is None and other in self.split_parts:
                self._issue(hacct, "Payé par une partie d'une opération ventilée d'un autre compte : cette partie compte comme dépense ou revenu, à corriger.", day, hsec)

        if day is None:
            plan.aside[htrn] = "Date absente ou impossible"
            return

        def keep_cash(role: CashRole) -> None:
            """Keep the cash side: its own row in the merged account, or an extra line facing the transfer."""
            if effect is None:
                return
            if same_account:
                plan.cash_roles[other] = role
            else:
                plan.extra_cash.append(ExtraCash(hacct, htrn, day, effect, role))

        def keep_row() -> None:
            """The securities row itself: the transfer to the other account, else only in the journal."""
            if effect is not None and not same_account:
                plan.forced_links[htrn] = self.everything[other].get("hacct")
            else:
                plan.journal.add(htrn)

        def neutral() -> None:
            keep_cash(CashRole(hsec if hsec in plan.instruments else None, None, f"Titres : {self._security_name(hsec)}"))

        def leave(reason: str) -> None:
            """Left out and told: paid elsewhere, the money stays as cash here; else its own cash row is neutral."""
            if effect is not None and not same_account:
                plan.forced_links[htrn] = self.everything[other].get("hacct")
                self._issue(hacct, f"{reason} : la somme reste en espèces sur le compte, à régulariser.", day, hsec)
                return
            neutral()
            plan.aside[htrn] = reason
            if effect:
                self._issue(hacct, f"{reason} : seul l'argent est repris.", day, hsec)
            elif quantity or amount:
                self._issue(hacct, f"{reason} : mouvement non repris.", day, hsec)

        if act not in KNOWN_ACTS:
            leave("Activité Money inconnue")
            return
        if not has_security(row) and act in INCOME_ACTS and effect is not None:
            # Fee or interest of the account itself.
            keep_cash(CashRole(None, act, INCOME_LABELS[act]))
            keep_row()
            return
        if not has_security(row) or not isinstance(hsec, int) or isinstance(hsec, bool):
            leave("Mouvement sans titre")
            return
        ignored = IGNORED_SECURITY_TYPES.get(self.securities.get(hsec, {}).get("sct"))
        if act in QUANTITY_ACTS and not quantity:
            leave("Liste de suivi ou quantité absente")
            return
        if ignored:
            leave(f"Mouvement sur un {ignored}")
            return
        if act in QUANTITY_ACTS and quantity < 0:
            leave("Quantité négative")
            return
        if act in INCOME_ACTS and effect is None:
            leave("Revenu ou frais sans ligne d'espèces")
            return
        self._use_security(hacct, hsec)
        if act in INCOME_ACTS:
            keep_cash(CashRole(hsec, act, f"{INCOME_LABELS[act]} {self._security_name(hsec)}"))
            keep_row()
            return
        if act == CAPITAL_RETURN:
            keep_cash(CashRole(hsec, None, f"{INCOME_LABELS[act]} {self._security_name(hsec)}"))
        elif act not in (BUY, SELL) and effect is not None:
            neutral()  # units in or out by a statement: the cash Money ties to them is kept apart
        keep_row()
        if act in (BUY, SELL) and same_account:
            plan.merged.add(other)  # undone by neutral() when the buy or sale cannot carry the cash

        def neutral_instead() -> None:
            if same_account:
                plan.merged.discard(other)
            plan.cash_roles.pop(other, None)
            neutral()

        fees = money_cents(detail.get("amtCmn"))
        event = _Event(
            htrn=htrn, act=act, day=day, quantity=quantity,
            price=money_decimal(detail.get("dPrice")),
            fees=fees if fees is not None and fees >= 0 else ZERO,
            amount=abs(amount) if amount is not None else None,
            effect=effect, emit_neutral=neutral_instead,
        )
        self.by_holding.setdefault((hacct, hsec), []).append(event)

    def _internal_transfers(self) -> None:
        """Money moved between an account and its own cash account disappears with the merge."""
        for htrn, other in self.partners.items():
            row, cash = self.real.get(htrn), self.real.get(other)
            if row is None or cash is None or htrn > other:
                continue
            if self._is_securities_row(row) or self._is_securities_row(cash):
                continue
            home = self._home(row.get("hacct"))
            if home not in self.plan.investment or home != self._home(cash.get("hacct")):
                continue
            amounts = money_cents(row.get("amt")), money_cents(cash.get("amt"))
            dates = parse_money_date(row.get("dt")), parse_money_date(cash.get("dt"))
            if None not in amounts and None not in dates and amounts[0] == -amounts[1]:
                self.plan.merged.update((htrn, other))

    def _orphan_cash(self) -> None:
        """Cash rows that say they face a securities row nobody found: kept, as neutral."""
        plan = self.plan
        for htrn, row in self.real.items():
            home = plan.cash_of.get(row.get("hacct"))
            if home is None or htrn in plan.merged or htrn in plan.cash_roles or row.get("hacctLink") != home:
                continue
            plan.cash_roles[htrn] = CashRole(None, None, self._account_name(home))
            self._issue(home, "Ligne d'espèces sans mouvement de titre : reprise comme un simple mouvement d'argent.", parse_money_date(row.get("dt")))

    # ---- Securities ----

    def _security_name(self, hsec: object) -> str:
        name = self.securities.get(hsec, {}).get("szFull")
        return " ".join(name.split())[:200] if isinstance(name, str) and name.strip() else f"Titre Money {hsec}"

    def _use_security(self, hacct: int, hsec: int) -> None:
        """Plan the creation of a security the first time it is needed."""
        plan = self.plan
        if hsec in plan.instruments:
            return
        row = self.securities.get(hsec)
        if row is None:
            self._issue(hacct, "Titre introuvable dans Money : créé sous un nom provisoire.", hsec=hsec)
            row = {}
        code = row.get("szSymbol")
        code = "".join(code.split()).upper() if isinstance(code, str) else ""
        used = {instrument.isin for instrument in plan.instruments.values()}
        isin = code if ISIN.fullmatch(code) and code not in used else None
        if ISIN.fullmatch(code) and isin is None:
            self._issue(hacct, "Code ISIN déjà porté par un autre titre : laissé vide.", hsec=hsec)
        kind = "action" if row.get("sct") == STOCK_TYPE else "autre"
        plan.instruments[hsec] = PlannedInstrument(
            name=self._security_name(hsec), kind=kind, isin=isin,
            symbol=code[:30] if code and not ISIN.fullmatch(code) else None,
        )
        if row and self._currency(row) != "EUR":
            self._issue(hacct, f"Titre en {self._currency(row)} : compté à son coût, ses cours ne sont pas repris.", hsec=hsec)

    def _is_foreign(self, hsec: int) -> bool:
        return self._currency(self.securities.get(hsec, {})) != "EUR"

    # ---- Journal ----

    def _native(self, hacct: int, hsec: int, event: _Event) -> PlannedOperation | None:
        """Buy or sale whose cash effect is exactly the one of Money, or None when there is no such operation.

        The fees take the difference between units times price and the cash; when they would be
        negative the price is taken from the cash instead.
        """
        if event.effect is None or self._is_foreign(hsec):
            return None
        quantity, buying = event.quantity, event.act == BUY
        cash = -event.effect if buying else event.effect
        if buying and cash < 0:
            return None

        def fees_for(price: Decimal) -> Decimal:
            gross = line_value(quantity, price)
            return cash - gross if buying else gross - cash

        price = event.price
        if price is None or price < 0 or fees_for(price) < 0:
            rounding = ROUND_DOWN if buying else ROUND_UP
            unrounded = max(cash / quantity, ZERO)
            if unrounded > MAX_NUMBER:
                return None
            price = unrounded.quantize(TENTH_DECIMAL, rounding=rounding)
            if event.price is not None:
                self._issue(hacct, "Cours ajusté pour retrouver le montant payé.", event.day, hsec)
        fees = fees_for(price)
        if fees < 0:
            return None
        if fees > event.fees + 1 and fees > line_value(quantity, price) / 20:
            self._issue(hacct, f"Frais de {fees} pour retrouver le montant de Money : à vérifier.", event.day, hsec)
        return PlannedOperation(hacct, hsec, event.day, "buy" if buying else "sell", quantity, price, fees)

    def _replay(self, key: tuple[int, int], events: list[_Event]) -> Position:
        """Write the journal of one holding day by day; return the final position.

        Within a day units come in before they go out, as in NovaCompte. What a buy or a sale
        cannot carry ends in one statement at the end of the day, with the units and the cost reached.
        """
        hacct, hsec = key
        positions: dict[int, Position] = {}
        days: dict[date, list[_Event]] = {}
        for event in events:
            days.setdefault(event.day, []).append(event)
        for day in sorted(days):
            before = positions.get(hsec, Position(ZERO, ZERO))
            units, cost, sellable = before.quantity, before.cost, before.quantity
            written: list[PlannedOperation] = []
            statement = False
            ordered = sorted(days[day], key=lambda event: (event.act not in ADDING_ACTS, event.act != CAPITAL_RETURN, event.htrn))
            for event in ordered:
                spent = event.amount
                if event.act in QUANTITY_ACTS and spent is None:
                    spent = line_value(event.quantity, event.price) if event.price and event.price > 0 else ZERO
                if event.act in ADDING_ACTS:
                    native = self._native(hacct, hsec, event) if event.act == BUY else None
                    units += event.quantity
                    if native is not None:
                        written.append(native)
                        sellable += event.quantity
                        cost += line_value(native.quantity, native.unit_price) + native.fees
                        continue
                    cost += spent
                    statement = True
                    if event.act == BUY and event.effect is not None:
                        event.emit_neutral()
                        self._issue(hacct, "Achat repris comme un relevé.", day, hsec)
                elif event.act == CAPITAL_RETURN:
                    back = abs(event.effect) if event.effect is not None else spent or ZERO
                    cost = max(cost - back, ZERO)
                    statement = statement or units > 0
                else:
                    native = self._native(hacct, hsec, event) if event.act == SELL and sellable >= event.quantity else None
                    if event.quantity > units:
                        self._issue(hacct, "Plus de parts sorties que détenues dans Money : le nombre est ramené à zéro.", day, hsec)
                    left = max(units - event.quantity, ZERO)
                    cost = round_cents(cost * left / units) if left else ZERO
                    units = left
                    if native is not None:
                        written.append(native)
                        sellable -= event.quantity
                        continue
                    statement = True
                    if event.act == SELL and event.effect is not None:
                        event.emit_neutral()
                        self._issue(hacct, "Vente reprise comme un relevé.", day, hsec)
            if statement:
                written.append(PlannedOperation(
                    hacct, hsec, day, "statement", units, cost=cost if units else None, note="Repris de Money",
                ))
            for operation in written:
                self._write(positions, operation)
            self.last_day[key] = day
        return positions.get(hsec, Position(ZERO, ZERO))

    def _write(self, positions: dict[int, Position], operation: PlannedOperation) -> None:
        """Keep the operation and apply it with the rules of the application itself."""
        self.plan.operations.append(operation)
        apply_operation(positions, PortfolioOperation(
            account_id=operation.hacct, instrument_id=operation.hsec, date=operation.day, kind=operation.kind,
            quantity=operation.quantity, unit_price=operation.unit_price, fees=operation.fees, cost=operation.cost,
        ))

    def _check_lots(self, positions: dict[tuple[int, int], Position]) -> None:
        """Compare the units reached with the open lots of Money, where it keeps lots; correct and say it.

        Covers what is not replayed: splits, securities transferred between accounts.
        """
        expected: dict[tuple[int, int], Decimal] = {}
        opened: dict[tuple[int, int], date] = {}
        unreadable: set[tuple[int, int]] = set()
        for lot in self.tables.get("LOT", []):
            key = (lot.get("hacct"), lot.get("hsec"))
            if key[0] not in self.plan.investment or not isinstance(key[1], int):
                continue
            if self.securities.get(key[1], {}).get("sct") in IGNORED_SECURITY_TYPES:
                continue
            quantity = money_decimal(lot.get("qty"))
            if quantity is None or quantity < 0:
                unreadable.add(key)
                continue
            is_open = lot.get("lott") == 0
            expected[key] = expected.get(key, ZERO) + (quantity if is_open else ZERO)
            day = parse_money_date(lot.get("dtOpen")) or parse_money_date(lot.get("dtBuy"))
            if is_open and day:
                opened[key] = max(opened.get(key, day), day)
        for key in sorted(unreadable):
            self._issue(key[0], "Lots illisibles dans Money : nombre de parts non contrôlé.", hsec=key[1])
        for key, units in sorted(expected.items()):
            held = positions.get(key, Position(ZERO, ZERO)).quantity
            if key in unreadable or held == units or (units and abs(held - units) <= UNIT_TOLERANCE):
                continue
            hacct, hsec = key
            self._use_security(hacct, hsec)
            days = [day for day in (self.last_day.get(key), opened.get(key)) if day]
            day = max(days) if days else self.today
            self.plan.operations.append(PlannedOperation(
                hacct, hsec, day, "statement", units, note="Nombre de parts selon Money",
            ))
            self._issue(hacct, f"Nombre de parts corrigé d'après Money : {held.normalize():f} devient {units.normalize():f}.", day, hsec)

    def _read_prices(self) -> None:
        """Prices of the securities taken over: one a day, the last one entered."""
        best: dict[tuple[int, date], tuple[int, Decimal]] = {}
        aside = self.plan.prices_aside
        for row in self.tables.get("SP", []):
            hsec, day, price = row.get("hsec"), parse_money_date(row.get("dt")), money_decimal(row.get("dPrice"))
            if row.get("hss") is not None:
                aside["Division de titre"] += 1
            elif hsec not in self.plan.instruments:
                aside["Titre sans mouvement"] += 1
            elif self._is_foreign(hsec):
                aside["Titre en devise"] += 1
            elif day is None or day > self.today:
                aside["Date absente, impossible ou future"] += 1
            elif price is None or price <= 0:
                aside["Cours absent, nul ou illisible"] += 1
            else:
                rank = row.get("hsp") if isinstance(row.get("hsp"), int) else -1
                if (hsec, day) in best:
                    aside["Plusieurs cours le même jour"] += 1
                if (hsec, day) not in best or rank >= best[hsec, day][0]:
                    best[hsec, day] = (rank, price)
        self.plan.prices = {key: price for key, (_, price) in sorted(best.items())}


    def _report_splits(self) -> None:
        """List every split of a security taken over, once per account that holds it (C-149).

        Money stores a split in SEC_SPLIT (units before and after) and ties it to its security by
        a row of SP without price whose hss names it. Read on a test file on 28/11/2026, Money
        leaves the number of units and the lots as they were: its value and its cash are those of
        the unsplit units. The import does the same, so its figures stay equal to Money's, and the
        split is only listed for the user to check the number of units.
        """
        splits = {row.get("hss"): row for row in self.tables.get("SEC_SPLIT", [])}
        holders: dict[int, set[int]] = {}
        for operation in self.plan.operations:
            holders.setdefault(operation.hsec, set()).add(operation.hacct)
        for row in self.tables.get("SP", []):
            split, hsec = splits.get(row.get("hss")), row.get("hsec")
            if split is None or hsec not in self.plan.instruments:
                continue
            day = parse_money_date(row.get("dt")) or parse_money_date(split.get("dtRecord"))
            after, before = money_decimal(split.get("cshrPost")), money_decimal(split.get("cshrPre"))
            ratio = f"{after.normalize():f} pour {before.normalize():f}" if after and before else "rapport illisible"
            for hacct in sorted(holders.get(hsec, ())):
                self._issue(
                    hacct,
                    f"Division ({ratio}) enregistrée dans Money : comme Money, le nombre de parts n'est pas changé. "
                    "Vérifiez-le sur un relevé et corrigez-le par un relevé s'il le faut.",
                    day, hsec,
                )


def plan_portfolio(tables: dict[str, list[dict]], real: list[dict], today: date | None = None) -> PortfolioPlan:
    """Plan of the securities of a Money extract.

    real: the TRN rows that are real operations (no template, no split child, no duplicate).
    """
    return _Planner(tables, real, today or date.today()).build()
