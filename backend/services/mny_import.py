"""Build the database from a Microsoft Money (.mny) file extracted to JSON Lines.

The .mny file is an encrypted MSISAM database that Python cannot open. The Java tool
tools/mny/MnyExtract.java reads it (read-only) and writes one JSON Lines file per Money table
(ACCT, CAT, PAY, TRN, TRN_SPLIT, TRN_XFER, and SEC, SP, TRN_INV, LOT for the securities, see
mny_portfolio). This module turns that extract into accounts,
categories, transactions, splits and linked transfers.

Money conventions relied upon (checked against a real file):
- TRN.frq != -1 marks a scheduled-bill template, not a real transaction: skipped.
- TRN.grftt bit 64 marks a split child; its parent (bit 32) carries the total and the
  children (listed in TRN_SPLIT) carry category and amount. Children are not transactions.
- TRN_XFER pairs the two sides of a transfer (htrnFrom, htrnLink); both carry hacctLink.
- CAT has three levels: 0 = REVENUS / DEPENSES roots (give the kind), 1 = category,
  2 = subcategory. Transactions filed directly on a root stay uncategorized.
- TRN.cs: 1 = cleared, 2 = reconciled.
- A row that cannot be read (no date, no account, amount not a number, duplicate) is left out
  with its reason: every row read is imported, merged or set aside, and the totals are checked.
- Dates far in the future ("+10000-...") mean "no date".
"""

import json
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from sqlmodel import Session, select

from backend.models import (
    Account,
    Category,
    ImportBatch,
    Instrument,
    InstrumentPrice,
    PayeeMemory,
    PortfolioOperation,
    Transaction,
    TransactionSplit,
)
from backend.services.account_types import default_availability, guess_type_from_name
from backend.services.dedup import compute_dedup_hash
from backend.services.mny_control import money_figures
from backend.services.mny_portfolio import (
    INCOME_CATEGORIES,
    INVESTMENT_AT,
    UNIT_TOLERANCE,
    CashRole,
    PortfolioPlan,
    carve_split_cash,
    money_cents,
    parse_money_date,
    plan_portfolio,
)
from backend.services.payee_normalize import normalize_payee
from backend.services.portfolio_engine import CENT
from backend.services.portfolio_service import account_portfolio

SPLIT_CHILD_FLAG = 64
CLEARED_BY_CS = {1: "cleared", 2: "reconciled"}

_SAVINGS = re.compile(r"livret|\blep\b|[ée]pargne|bloqu", re.IGNORECASE)
_INVESTMENTS = re.compile(
    r"\bpea\b|\bpea[- ]?pme\b|\bpee\b|\bpei\b|\bper\b|\bpere\b|\bpero\b|\bperin\b|\bperco\w*|\bperec\w*|\bcto\b"
    r"|assurance[ -]vie|comptes?[ -]titres?|linxea|spirica|arpeges|trade republic|robo",
    re.IGNORECASE,
)
# Two letters are too short to be read in lower case ("av. Foch").
_INVESTMENT_INITIALS = re.compile(r"\b(AV|CT)\b")
# CT also means "court terme" in a loan name ("Pret CT"): a loan word wins over the initials. C-150.
_LOAN = re.compile(r"\bpr[eê]t\b|\bemprunt|\bcr[ée]dit\b", re.IGNORECASE)
MAX_ISSUES = 500
"""Issues listed in the summary; the rest is only counted."""
NEUTRAL_NOTE = "Mouvement d'argent repris de Money"


def read_extract(extract_dir: Path) -> dict[str, list[dict]]:
    """Load every *.jsonl file of the extract into {table name: list of row dicts}.

    Rows of TRN without an htrn (an empty row Money leaves behind) are dropped.
    """
    tables: dict[str, list[dict]] = {}
    for path in sorted(Path(extract_dir).glob("*.jsonl")):
        with path.open(encoding="utf-8") as handle:
            tables[path.stem] = [json.loads(line) for line in handle if line.strip()]
    return normalize_tables(tables)


def normalize_tables(tables: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Drop the TRN rows without an htrn (an empty row Money leaves behind) and return the tables.

    Shared by read_extract (files) and mny_extract (Java stream) so both give the importer the same data.
    """
    tables["TRN"] = [row for row in tables.get("TRN", []) if "htrn" in row]
    return tables


def account_kind(money_account: dict) -> tuple[str, str]:
    """Return (type, availability) for a Money account, guessed from its Money type and name.

    Money's own account types do not distinguish the French products (Livret, PEA, PEE...),
    so the name decides; Money type 1 is a credit card and type 5 an investment account. An
    investment account gets its precise type when the name names the product (Assurance vie,
    PEA, PER, PEE), "titres" (compte titres) otherwise; a savings account named PEL, CEL or
    "bloque" is Epargne bloquee. The availability is the one of the type (account_types).
    """
    name = money_account.get("szFull") or ""
    if money_account.get("at") == 1:
        return "carte", "daily"
    is_investment = money_account.get("at") == INVESTMENT_AT
    by_initials = _INVESTMENT_INITIALS.search(name) and not _LOAN.search(name)
    guess = None if _LOAN.search(name) else guess_type_from_name(name)
    if is_investment or _INVESTMENTS.search(name) or by_initials:
        account_type = guess if guess in ("assurance_vie", "pea", "per", "pee") else "titres"
    elif _SAVINGS.search(name):
        account_type = "epargne_bloquee" if guess == "epargne_bloquee" else "epargne"
    else:
        account_type = "courant"
    return account_type, default_availability(account_type)


def _institution(name: str) -> Optional[str]:
    """Institution from a "Bank - Account" style name, or None when the name has no dash."""
    head, sep, _ = name.partition(" - ")
    return head.strip() if sep else None


def _import_categories(session: Session, money_categories: list[dict]) -> dict[int, int]:
    """Create the category tree and return {Money hcat: app category id} for levels 1 and 2."""
    by_id = {row["hcat"]: row for row in money_categories}

    def kind_of(row: dict) -> str:
        while row.get("nLevel", 0) > 0 and row.get("hcatParent") in by_id:
            row = by_id[row["hcatParent"]]
        return "revenu" if (row.get("szFull") or "").upper().startswith("REVENU") else "depense"

    mapping: dict[int, int] = {}
    for level in (1, 2):
        for row in sorted(money_categories, key=lambda r: (r.get("szFull") or "").lower()):
            if row.get("nLevel") != level:
                continue
            parent_id = mapping.get(row.get("hcatParent")) if level == 2 else None
            if level == 2 and parent_id is None:
                continue
            category = Category(
                name=(row.get("szFull") or "").strip() or f"Catégorie {row['hcat']}",
                kind=kind_of(row),
                parent_id=parent_id,
                is_archived=bool(row.get("fHidden")),
            )
            session.add(category)
            session.flush()
            mapping[row["hcat"]] = category.id
    return mapping


def _fold(text: str) -> str:
    """Text without case nor accents, to compare category names."""
    return "".join(char for char in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(char)).strip()


def _income_category(session: Session, act: int, cache: dict[int, int]) -> int:
    """Category of an income or expense of a security, found by name and kind, created when Money has none."""
    if act not in cache:
        name, kind = INCOME_CATEGORIES[act]
        found = [
            category for category in session.exec(select(Category).where(Category.kind == kind).order_by(Category.id)).all()
            if _fold(category.name) == _fold(name)
        ]
        category = found[0] if found else Category(name=name, kind=kind)
        if not found:
            session.add(category)
            session.flush()
        cache[act] = category.id
    return cache[act]


class _RowLedger:
    """Fate of every TRN row: exactly one of imported, merged or set aside (with its reason)."""

    def __init__(self) -> None:
        self.imported = 0
        self.merged = 0
        self.reasons: Counter = Counter()

    def set_aside(self, reason: str) -> None:
        self.reasons[reason] += 1

    def summary(self, read: int) -> dict:
        """Counts for the user; ValueError when a row is missing, which would be a loss in silence."""
        aside = sum(self.reasons.values())
        if self.imported + self.merged + aside != read:
            raise ValueError(f"{read} rows read, {self.imported + self.merged + aside} accounted for")
        return {
            "read": read, "imported": self.imported, "merged": self.merged, "set_aside": aside,
            "reasons": [{"reason": reason, "count": count} for reason, count in self.reasons.most_common()],
        }


TEMPLATE_REASON = "Échéance programmée (pas une opération)"


def _real_rows(rows: list[dict], split_links: list[dict], ledger: _RowLedger) -> list[dict]:
    """Rows that are operations; the others go to the ledger (templates, split lines, duplicates, no account).

    A split line counts as merged when its parent is one of the operations.
    """
    parents = {link.get("htrn"): link.get("htrnParent") for link in split_links}
    real: list[dict] = []
    children: list[dict] = []
    seen: set = set()
    for row in rows:
        if row["htrn"] in seen:
            ledger.set_aside("Doublon (même numéro Money)")
            continue
        seen.add(row["htrn"])
        if row.get("frq") != -1:
            ledger.set_aside(TEMPLATE_REASON)
        elif row.get("grftt", 0) & SPLIT_CHILD_FLAG:
            children.append(row)
        elif row.get("emptied"):
            ledger.merged += 1  # a split whose parts all became operations of their own (carve_split_cash)
        elif row.get("hacct") is None:
            ledger.set_aside("Compte introuvable")
        else:
            real.append(row)
    kept = {row["htrn"] for row in real}
    for row in children:
        if parents.get(row["htrn"]) in kept:
            ledger.merged += 1
        else:
            ledger.set_aside("Ligne de ventilation sans opération")
    return real


def _import_accounts(
    session: Session, tables: dict[str, list[dict]], real: list[dict], plan: PortfolioPlan, filename: str
) -> tuple[dict[int, Account], dict[int, ImportBatch]]:
    """Create the accounts and their import batch, by Money hacct; a merged cash account shares those of its account."""
    first_date: dict[int, date] = {}
    for row in real:
        day = parse_money_date(row.get("dt"))
        home = plan.cash_of.get(row["hacct"], row["hacct"])
        if day and (home not in first_date or day < first_date[home]):
            first_date[home] = day
    money_accounts: dict[int, dict] = {}
    for row in tables.get("ACCT", []):
        money_accounts.setdefault(row["hacct"], row)
    cash_row = {home: money_accounts[hacct] for hacct, home in plan.cash_of.items()}

    accounts: dict[int, Account] = {}
    batches: dict[int, ImportBatch] = {}
    for order, (hacct, row) in enumerate(money_accounts.items()):
        if hacct in plan.cash_of or hacct in plan.watch:
            continue
        name = (row.get("szFull") or "").strip()
        account_type, availability = account_kind(row)
        parts = [row, cash_row[hacct]] if hacct in cash_row else [row]
        opening = sum((money_cents(part.get("amtOpen")) or 0 for part in parts))
        opened = [day for part in parts if (day := parse_money_date(part.get("dtOpen")))]
        account = Account(
            name=name,
            type=account_type,
            availability=availability,
            institution=_institution(name),
            currency=plan.foreign.get(hacct, "EUR"),
            opening_balance=float(opening),
            opening_date=min(opened) if opened else first_date.get(hacct) or date.today(),
            is_closed=all(bool(part.get("fClosed")) for part in parts),
            notes=row.get("mComment"),
            sort_order=order,
            has_portfolio=hacct in plan.investment,
        )
        session.add(account)
        session.flush()
        accounts[hacct] = account
        batch = ImportBatch(account_id=account.id, filename=filename, format="MNY")
        session.add(batch)
        session.flush()
        batches[hacct] = batch
    for cash, home in plan.cash_of.items():
        accounts[cash], batches[cash] = accounts[home], batches[home]
    return accounts, batches


def _import_instruments(session: Session, plan: PortfolioPlan) -> dict[int, int]:
    """Create the securities, their journal prices excepted; return {Money hsec: instrument id}."""
    ids: dict[int, int] = {}
    for hsec, planned in sorted(plan.instruments.items()):
        instrument = Instrument(name=planned.name, kind=planned.kind, isin=planned.isin, symbol=planned.symbol)
        session.add(instrument)
        session.flush()
        ids[hsec] = instrument.id
    for (hsec, day), price in plan.prices.items():
        session.add(InstrumentPrice(instrument_id=ids[hsec], date=day, price=price, source="money"))
    return ids


def _portfolio_checks(
    session: Session, tables: dict[str, list[dict]], plan: PortfolioPlan, accounts: dict[int, Account], instruments: dict[int, int]
) -> list[dict]:
    """Compare every securities account, as the application shows it, with mny_control's own figures."""
    today = date.today()
    hsec_of = {instrument_id: hsec for hsec, instrument_id in instruments.items()}
    checks = []
    for figures in money_figures(tables, today.isoformat()):
        hacct = figures["hacct"]
        if hacct not in plan.investment:
            continue
        # Every operation of Money counts, future ones included, at the latest known price.
        portfolio = account_portfolio(session, accounts[hacct].id)
        imported = {hsec_of[line["instrument"]["id"]]: line for line in portfolio["lines"]}
        differences = []
        if portfolio["cash"] != figures["cash"]:
            differences.append("Espèces différentes")
        for hsec in sorted(set(imported) | set(figures["units"]), key=str):
            held = imported[hsec]["quantity"] if hsec in imported else 0
            expected = figures["units"].get(hsec, 0)
            if abs(held - expected) > UNIT_TOLERANCE:
                name = plan.instruments[hsec].name if hsec in plan.instruments else f"Titre Money {hsec}"
                differences.append(f"{name} : {held:f} parts au lieu de {expected:f}" if held else f"{name} : aucune part au lieu de {expected:f}")
        total_money = None if figures["value"] is None else figures["cash"] + figures["value"]
        if figures["unread"]:
            differences.append(f"{figures['unread']} mouvement(s) de titres non compris")
        # Each line is rounded to the cent on both sides.
        tolerance = CENT * len(portfolio["lines"])
        if total_money is not None and abs(portfolio["total"] - total_money) > tolerance and not differences:
            differences.append("Valeur différente")
        status = "different" if differences else "partial" if total_money is None else "same"
        checks.append({
            "account": accounts[hacct].name, "cash": portfolio["cash"], "cash_money": figures["cash"],
            "total": portfolio["total"], "total_money": total_money, "ok": status == "same", "status": status, "differences": differences,
        })
    return checks


def import_money_extract(session: Session, tables: dict[str, list[dict]], filename: str = "money.mny") -> dict:
    """Write the whole Money extract into an empty database and return a summary.

    Creates one ImportBatch per account (format "MNY"), fills payee memory from categorized
    single-category transactions, and links transfer pairs through linked_transaction_id.
    The securities follow the plan of mny_portfolio and are then checked against mny_control.
    The summary holds the counters, "rows" (fate of every TRN row) and "portfolio" (securities,
    issues, checks). ValueError when a row is neither imported, merged nor set aside.
    The caller is responsible for starting from an empty database.
    """
    category_map = _import_categories(session, tables.get("CAT", []))
    payees = {row["hpay"]: (row.get("szFull") or "").strip() for row in tables.get("PAY", [])}
    money_tables = tables
    tables = carve_split_cash(tables)
    transactions = {row["htrn"]: row for row in tables["TRN"]}
    ledger = _RowLedger()
    real = _real_rows(tables["TRN"], tables.get("TRN_SPLIT", []), ledger)
    plan = plan_portfolio(tables, real)
    account_map, batches = _import_accounts(session, tables, real, plan, filename)
    instruments = _import_instruments(session, plan)

    children: dict[int, list[dict]] = {}
    for link in sorted(tables.get("TRN_SPLIT", []), key=lambda r: r.get("iSplit", 0)):
        child = transactions.get(link["htrn"])
        if child is not None:
            children.setdefault(link["htrnParent"], []).append(child)

    created: dict[int, Transaction] = {}
    pending_splits: dict[int, list[TransactionSplit]] = {}
    memory: Counter = Counter()
    per_batch: Counter = Counter()
    uncategorized: Counter = Counter()
    income_categories: dict[int, int] = {}
    incomes = 0

    def add_cash(account: Account, hacct: int, day: date, amount: float, role: CashRole, external_id: str,
                 payee: str = "", memo: Optional[str] = None, cleared: Optional[str] = None) -> Transaction:
        """Cash of a security: an income with its category, or a movement that counts in no report."""
        label = payee or role.label
        category_id = _income_category(session, role.act, income_categories) if role.act is not None else None
        transaction = Transaction(
            account_id=account.id, date=day, amount=amount, raw_payee=label, payee=label,
            normalized_payee=normalize_payee(label) if label else None,
            memo=memo if memo or role.act is not None else NEUTRAL_NOTE,
            category_id=category_id, category_source="import" if category_id is not None else None,
            is_transfer=role.act is None, transfer_target_name=account.name if role.act is None else None,
            instrument_id=instruments.get(role.hsec), cleared_status=cleared,
            import_batch_id=batches[hacct].id, external_id=external_id,
            dedup_hash=compute_dedup_hash(account.id, day, amount, label),
        )
        session.add(transaction)
        per_batch[hacct] += 1
        return transaction

    for row in real:
        htrn = row["htrn"]
        if htrn in plan.merged:
            ledger.merged += 1
            continue
        if htrn in plan.aside:
            ledger.set_aside(plan.aside[htrn])
            continue
        if htrn in plan.journal:
            ledger.imported += 1
            continue
        account = account_map.get(row["hacct"])
        day = parse_money_date(row.get("dt"))
        cents = money_cents(row.get("amt") or 0)
        if account is None or day is None or cents is None:
            ledger.set_aside(
                "Compte introuvable" if account is None
                else "Date absente ou impossible" if day is None else "Montant illisible"
            )
            continue
        ledger.imported += 1
        home = plan.cash_of.get(row["hacct"], row["hacct"])
        payee = payees.get(row.get("lHpay"), "")
        amount = float(cents)
        role = plan.cash_roles.get(htrn)
        if role is not None:
            incomes += role.act is not None
            created[htrn] = add_cash(
                account, home, day, amount, role, f"mny:{htrn}", payee, row.get("mMemo"), CLEARED_BY_CS.get(row.get("cs")),
            )
            continue
        split_rows = children.get(htrn, [])
        link_account = account_map.get(plan.forced_links.get(htrn, row.get("hacctLink")))
        linked_elsewhere = link_account is not None and link_account is not account
        # Between an account and its own cash account, without a pair to merge: still no income nor expense.
        internal = link_account is account and (row["hacct"] in plan.investment or row["hacct"] in plan.cash_of)
        is_transfer = (linked_elsewhere or internal or htrn in plan.forced_links) and not split_rows
        category_id = None if (is_transfer or split_rows) else category_map.get(row.get("hcat"))
        normalized = normalize_payee(payee) if payee else None
        transaction = Transaction(
            account_id=account.id,
            date=day,
            amount=amount,
            raw_payee=payee,
            payee=payee,
            normalized_payee=normalized,
            memo=row.get("mMemo"),
            category_id=category_id,
            category_source="import" if category_id is not None else None,
            is_split=bool(split_rows),
            is_transfer=is_transfer,
            transfer_target_name=link_account.name if is_transfer and link_account is not None else None,
            cleared_status=CLEARED_BY_CS.get(row.get("cs")),
            import_batch_id=batches[home].id,
            external_id=f"mny:{htrn}",
            dedup_hash=compute_dedup_hash(account.id, day, amount, payee),
        )
        session.add(transaction)
        created[htrn] = transaction
        per_batch[home] += 1
        if split_rows:
            for child in split_rows:
                transaction_split = TransactionSplit(
                    category_id=category_map.get(child.get("hcat")),
                    amount=float(money_cents(child.get("amt")) or 0),
                    memo=child.get("mMemo") if child.get("mMemo") not in (None, "_") else None,
                )
                pending_splits.setdefault(htrn, []).append(transaction_split)
        elif category_id is not None and normalized:
            memory[(normalized, category_id)] += 1
        elif not is_transfer:
            uncategorized[home] += 1

    extra_transactions = 0
    for extra in plan.extra_cash:
        incomes += extra.role.act is not None
        extra_transactions += 1
        add_cash(account_map[extra.hacct], extra.hacct, extra.day, float(extra.amount), extra.role, f"mny:{extra.htrn}:titre")
    for operation in plan.operations:
        session.add(PortfolioOperation(
            account_id=account_map[operation.hacct].id, instrument_id=instruments[operation.hsec], date=operation.day,
            kind=operation.kind, quantity=operation.quantity, unit_price=operation.unit_price, fees=operation.fees,
            cost=operation.cost, note=operation.note,
        ))
        session.flush()  # ids in the order of the journal: they decide between two statements of a day

    session.flush()
    split_count = 0
    for htrn, split_list in pending_splits.items():
        for transaction_split in split_list:
            transaction_split.transaction_id = created[htrn].id
            session.add(transaction_split)
            split_count += 1

    linked = 0
    for pair in tables.get("TRN_XFER", []):
        source, target = created.get(pair.get("htrnFrom")), created.get(pair.get("htrnLink"))
        if source is None or target is None or source is target or source.account_id == target.account_id:
            continue
        if source.linked_transaction_id is not None or target.linked_transaction_id is not None:
            continue
        source.linked_transaction_id = target.id
        target.linked_transaction_id = source.id
        linked += 1

    now = datetime.now(timezone.utc)
    for (normalized, category_id), hits in memory.items():
        session.add(PayeeMemory(normalized_payee=normalized, category_id=category_id, hit_count=hits, last_used=now))

    for hacct, batch in batches.items():
        if hacct in plan.cash_of:
            continue
        batch.count_total = batch.count_new = per_batch[hacct]
        batch.count_uncategorized = uncategorized[hacct]
    rows = ledger.summary(len(tables["TRN"]))
    session.flush()
    checks = _portfolio_checks(session, money_tables, plan, account_map, instruments) if plan.status == "included" else []
    session.commit()

    return {
        "accounts": len(account_map) - len(plan.cash_of),
        "categories": len(category_map),
        "transactions": len(created) + extra_transactions,
        "splits": split_count,
        "transfers_linked": linked,
        "uncategorized": sum(uncategorized.values()),
        "skipped": rows["set_aside"] - ledger.reasons[TEMPLATE_REASON],
        "rows": rows,
        "portfolio": {
            "status": plan.status,
            "accounts": len(plan.investment),
            "instruments": len(instruments),
            "operations": len(plan.operations),
            "incomes": incomes,
            "prices": len(plan.prices),
            "prices_aside": [{"reason": reason, "count": count} for reason, count in plan.prices_aside.most_common()],
            "issues": plan.issues[:MAX_ISSUES],
            "issues_total": len(plan.issues),
            "checks": checks,
        },
    }
