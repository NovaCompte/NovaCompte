"""Subscriptions tab: the regular payments the user follows, those proposed to them, their cost and their alerts.

The table only keeps what the user decided (follow, dismiss, cancelled) with the words and the amount
that recognize the payments. Dates, prices, cost and alerts are computed from the operations each time, so an import,
a correction or a deletion is always taken into account.
"""

import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlmodel import Session, select

from backend.models import Account, Category, Subscription, Transaction
from backend.services import recurring
from backend.services.errors import NotFoundError, ValidationError
from backend.services.recurring import RHYTHMS, Payment, Stream, recurring_key, related
from backend.services.suggestions_service import category_path

KINDS = ("subscription", "bill", "insurance", "loan", "other")
"""Built-in kinds. The user may type others ("Dons"): they are kept as written, and last as long as a payment has them."""
KIND_LENGTH = 40
_KIND_WORDS = {
    "abonnement": "subscription", "subscription": "subscription", "facture": "bill", "bill": "bill", "assurance": "insurance",
    "insurance": "insurance", "pret": "loan", "loan": "loan", "autre": "other", "other": "other",
}
STATUSES = ("active", "ended", "dismissed")
HISTORY_DAYS = 5 * 366
"""Operations read: enough to see a yearly payment several times."""
INCREASE_DAYS = 100
"""An increase older than this is no longer an alert; it stays in the detail of the subscription."""
IDLE_DAYS = 100
"""An account this far behind the others is no longer used: its payments have stopped, they are not just unknown."""

_INSURANCE = frozenset(
    "AESIO ALAN ALLIANZ APRIL ASSUR ASSURANCE ASSURANCES AXA CARDIF CNP GAN GENERALI GMF GROUPAMA HARMONIE MAAF MACIF MAIF MALAKOFF "
    "MATMUT MGEN MMA MUTUELLE MUTUELLES PACIFICA PREVOYANCE SWISSLIFE".split()
)
_BILLS = frozenset(
    "BOUYGUES CANTINE CHARGES CRECHE DGFIP EAU EAUX EDF EKWATEUR ELECTRICITE ENERGIE ENGIE FINANCE FINANCES FREE GAZ IMMOBILIER IMPOT "
    "IMPOTS LOYER OHM ORANGE RED SAUR SFR SOSH SUEZ SYNDIC TAXE TAXES TELEPHONE TOTALENERGIES TRESOR VATTENFALL VEOLIA".split()
)
_LOANS = frozenset("CETELEM COFIDIS EMPRUNT EMPRUNTS FRANFINANCE PRET PRETS SOFINCO YOUNITED".split())
_SMALL_WORDS = frozenset("AU AUX ET EN DU SUR OU MA MON".split())
_ACRONYMS = frozenset("AXA BNP CAF CIC CNP DGFIP EDF GAN GMF IARD LCL MAAF MACIF MAIF MGEN MMA OVH RATP RED SFR SNCF TV URSSAF".split())


# ---- Reading the operations ----


@dataclass
class _Context:
    """What every figure is computed from."""

    today: date
    payments: list[Payment]
    latest: dict[int, date]
    """Last operation of each account: a payment is late only if the account has news from after its date."""
    accounts: dict[int, Account]
    categories: dict[int, Category]


def _load(session: Session, today: date, include_separate: bool, account_ids: set[int] | None = None) -> _Context:
    """Expenses of the last years, without transfers (savings, linked loan payments) nor generated loan lines.

    Accounts tracked separately hold someone else's money: read only when include_separate is true.
    account_ids, when given, says exactly which accounts are read.
    """
    accounts = {
        account.id: account
        for account in session.exec(select(Account)).all()
        if (account.id in account_ids if account_ids is not None else include_separate or not account.tracked_separately)
    }
    rows = session.exec(
        select(
            Transaction.id, Transaction.date, Transaction.amount, Transaction.payee, Transaction.account_id,
            Transaction.category_id,
        ).where(
            Transaction.amount < 0,
            Transaction.is_transfer.is_(False),
            Transaction.loan_part.is_(None),
            Transaction.date > today - timedelta(days=HISTORY_DAYS),
            Transaction.date <= today,
        )
    ).all()
    latest = dict(
        session.exec(
            select(Transaction.account_id, func.max(Transaction.date))
            .where(Transaction.date <= today)
            .group_by(Transaction.account_id)
        ).all()
    )
    payments = [
        Payment(day, round(-amount * 100), recurring_key(payee), payee, account_id, category_id, (number,), accounts[account_id].currency)
        for number, day, amount, payee, account_id, category_id in rows
        if account_id in accounts
    ]
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    return _Context(today, payments, latest, accounts, categories)


# ---- Decisions and streams ----


def _match(records: list[Subscription], streams: list[Stream]) -> dict[int, Stream]:
    """Stream of each decision, by its id. A stream belongs to one decision only.

    A stream that contains the amount kept with the decision comes first, then the same words,
    then the closest price: two subscriptions of one merchant are told apart by their price.
    """
    pairs = []
    for record in records:
        cents = round(record.amount * 100)
        for number, stream in enumerate(streams):
            if not any(related(record.payee_key, key) for key in {item.key for item in stream.payments}):
                continue
            known = any(item.cents == cents for item in stream.payments)
            gap = min(abs(item.cents - cents) for item in stream.payments) / max(cents, 1)
            if known or gap <= recurring.SIMILAR - 1 or not stream.steady:
                pairs.append((not known, record.payee_key != stream.key, gap, record.id, number))
    found: dict[int, Stream] = {}
    used: set[int] = set()
    for _, _, _, record_id, number in sorted(pairs):
        if record_id not in found and number not in used:
            found[record_id] = streams[number]
            used.add(number)
    return found


def _by_hand(record: Subscription, payments: list[Payment], taken: set[int]) -> Stream | None:
    """Payments of a decision that no stream explains: added by hand after one payment, or irregular dates.

    Those of the very amount of the decision, whatever their dates, then others of a near price at the expected
    dates only: the merchant may also be a shop, whose purchases are not this payment.
    """
    cents = round(record.amount * 100)
    # The label may gain a word later; a shorter one ("AMAZON" for "AMAZON PRIME") names the shop.
    pool = [
        item for item in payments
        if (item.key == record.payee_key or item.key.startswith(f"{record.payee_key} ")) and not taken.intersection(item.ids)
    ]
    chosen = [item for item in pool if item.cents == cents]
    if not chosen:
        return None
    chosen.sort(key=lambda item: (item.day, item.ids))
    stream = Stream(RHYTHMS[record.rhythm], recurring.same_day(chosen), steady=True)
    known = {number for item in chosen for number in item.ids}
    recurring.extend(stream, pool, known, forward=False)
    recurring.extend(stream, pool, known, forward=True)
    return stream


def _reference(context: _Context, account_id: int) -> date:
    """The day up to which the account is known: its last operation, since a statement may not be imported yet.

    A closed account, or one the others have left far behind, gives no more news: waiting for it would keep its
    payments running for ever.
    """
    account = context.accounts[account_id]
    last = context.latest.get(account_id, context.today)
    newest = max((context.latest[number] for number in context.accounts if number in context.latest), default=last)
    if account.is_closed:
        return context.today
    return newest if (newest - last).days > IDLE_DAYS else last


# ---- What is shown ----


def display_name(key: str) -> str:
    """A readable name from the words of the label: "TESLA SUBSCRIPTION" gives "Tesla Subscription", "EDF" stays."""
    words = []
    for word in key.split():
        if words and words[-1].upper() == word:
            continue
        if word in _SMALL_WORDS:
            words.append(word.lower())
        else:
            words.append(word if word in _ACRONYMS else word.capitalize())
    return " ".join(words)


def _is_renamed(record: Subscription) -> bool:
    """Whether the name is the user's own: the screen then recalls the bank label, no longer readable in it."""
    return record.name != display_name(record.payee_key)


def guess_kind(stream: Stream, category: str | None) -> str:
    """subscription, bill, insurance or loan, from the words of the label and of the category; the user can change it."""
    words = set(stream.key.split()) | set(recurring_key(category or "").split())
    if words & _INSURANCE:
        return "insurance"
    if words & _LOANS or {"CREDIT", "IMMOBILIER"} <= words:
        return "loan"
    if words & _BILLS or not stream.steady:
        return "bill"
    return "subscription"


def _evolution(stream: Stream) -> float | None:
    """Change in percent of a bill between its last twelve months and the twelve before; None when too short."""
    if stream.steady:
        return None
    last = stream.last.day
    year = [item.cents for item in stream.payments if (last - item.day).days < 360]
    before = [item.cents for item in stream.payments if 360 <= (last - item.day).days < 720]
    if not before or abs(len(year) - len(before)) > 1 or len(before) < 3:
        return None
    return round((sum(year) / len(year)) / (sum(before) / len(before)) * 100 - 100, 1)


def _item(context: _Context, stream: Stream | None, record: Subscription | None) -> dict:
    """One line of the tab: a followed, cancelled or dismissed payment (record) or a proposal (record None)."""
    if stream is None:
        return {
            "id": record.id, "key": record.payee_key, "name": record.name, "renamed": _is_renamed(record), "kind": record.kind,
            "status": record.status,
            "rhythm": record.rhythm, "currency": "EUR", "amount": record.amount, "yearly": 0.0, "monthly": 0.0,
            "steady": True, "count": 0, "first_date": None, "last_date": None, "next_date": None, "state": "unknown",
            "changes": [], "evolution": None, "accounts": [], "category_id": None, "category": None, "payments": [],
            "note": record.note, "ended_on": record.ended_on, "alerts": [],
        }
    if record is not None and record.rhythm != stream.rhythm.code:
        stream = Stream(RHYTHMS[record.rhythm], stream.payments, stream.steady)
    facts = recurring.stream_facts(stream)
    last = stream.last
    category = context.categories.get(last.category_id)
    path = category_path(category, context.categories) if category else None
    reference = _reference(context, last.account_id)
    due = recurring.next_payment(stream)
    if record is not None and record.status == "ended" and not (record.ended_on and record.ended_on > context.today):
        state = "ended"
    elif recurring.is_stopped(last.day, stream.rhythm, reference):
        state = "stopped"
    elif (reference - due).days > recurring.grace_days(stream.rhythm):
        state = "late"
    else:
        state = "ok"
    account_ids = list(dict.fromkeys(item.account_id for item in reversed(stream.payments)))
    item = {
        "id": record.id if record else None,
        "key": record.payee_key if record else stream.key,
        "name": record.name if record else display_name(stream.key),
        "renamed": record is not None and _is_renamed(record),
        "kind": record.kind if record else guess_kind(stream, path),
        "status": record.status if record else "proposed",
        "rhythm": stream.rhythm.code,
        "currency": last.currency,
        "amount": facts.amount / 100,
        "yearly": facts.yearly / 100,
        "monthly": round(facts.yearly / 12) / 100,
        "steady": stream.steady,
        "count": len(stream.payments),
        "first_date": stream.payments[0].day,
        "last_date": last.day,
        "next_date": due if state in ("ok", "late") else None,
        "state": state,
        "changes": [
            {"date": change.day, "before": change.before / 100, "after": change.after / 100} for change in facts.changes
        ],
        "evolution": _evolution(stream),
        "accounts": [context.accounts[number].name for number in account_ids],
        "category_id": last.category_id,
        "category": path,
        "payments": [
            {"date": item.day, "amount": item.cents / 100, "payee": item.payee, "transaction_ids": list(item.ids)}
            for item in reversed(stream.payments)
        ],
        "note": record.note if record else None,
        "ended_on": record.ended_on if record else None,
    }
    item["alerts"] = _alerts(item, record, due, reference) if record else []
    return item


def _alerts(item: dict, record: Subscription, due: date, reference: date) -> list[dict]:
    """What deserves a look: an increase, a payment that did not come, one taken after the cancellation.

    An alert is silenced once its date is covered by seen_until ("Vu").
    """
    alerts = []
    if record.status == "active":
        change = item["changes"][-1] if item["changes"] else None
        if change and change["after"] > change["before"] and (reference - change["date"]).days <= INCREASE_DAYS:
            alerts.append({"type": "increase", "date": change["date"], "before": change["before"], "after": change["after"]})
        if item["state"] in ("late", "stopped"):
            alerts.append({"type": "missing", "date": due})
    elif record.status == "ended" and record.ended_on and item["last_date"] > record.ended_on:
        alerts.append({"type": "after_end", "date": item["last_date"], "amount": item["payments"][0]["amount"]})
    return [alert for alert in alerts if record.seen_until is None or alert["date"] > record.seen_until]


def kind_order(kinds) -> list[str]:
    """The built-in kinds, then those of the user by name, "other" last."""
    own = sorted((kind for kind in set(kinds) if kind not in KINDS), key=_plain)
    return [*KINDS[:-1], *own, KINDS[-1]]


def totals(items: list[dict]) -> list[dict]:
    """Cost of the followed payments still running, by currency (the largest first), whole and by kind."""
    found: dict[str, dict] = {}
    for item in items:
        if item["state"] not in ("ok", "late"):
            continue
        total = found.setdefault(item["currency"], {"currency": item["currency"], "count": 0, "yearly": 0.0, "by_kind": defaultdict(float)})
        total["count"] += 1
        total["yearly"] += item["yearly"]
        total["by_kind"][item["kind"]] += item["yearly"]
    result = []
    for total in sorted(found.values(), key=lambda value: -value["yearly"]):
        yearly = round(total["yearly"], 2)
        by_kind = {kind: round(total["by_kind"][kind], 2) for kind in kind_order(total["by_kind"]) if total["by_kind"].get(kind)}
        result.append({**total, "yearly": yearly, "monthly": round(yearly / 12, 2), "by_kind": by_kind})
    return result


def overview(
    session: Session,
    include_separate: bool = False,
    today: date | None = None,
    account_ids: set[int] | None = None,
) -> dict:
    """Everything the tab shows.

    {"items": followed, "proposals": regular payments without a decision, still running, "ended", "dismissed",
    "totals": cost by currency, "kinds": built-in kinds and those the user added, "alerts": [{subscription_id, name, type, date, ...}], "has_separate": whether some
    accounts are left out}. Each list is sorted by cost over a year, the highest first.

    today and account_ids serve the printable review: a past day, and exactly these accounts.
    """
    context = _load(session, today or date.today(), include_separate, account_ids)
    records = list(session.exec(select(Subscription).order_by(Subscription.id)).all())
    streams = recurring.find_streams(context.payments)
    matched = _match(records, streams)
    taken = {number for stream in streams for item in stream.payments for number in item.ids}
    lists: dict[str, list[dict]] = {"active": [], "ended": [], "dismissed": []}
    for record in records:
        stream = matched.get(record.id)
        if stream is None:
            stream = _by_hand(record, context.payments, taken)
            if stream is not None:
                taken.update(number for item in stream.payments for number in item.ids)
        lists[record.status].append(_item(context, stream, record))
    used = {id(stream) for stream in matched.values()}
    proposals = [_item(context, stream, None) for stream in streams if id(stream) not in used]
    proposals = [item for item in proposals if item["state"] != "stopped"]
    for group in (*lists.values(), proposals):
        group.sort(key=lambda item: (-item["yearly"], item["name"]))
    alerts = [
        {"subscription_id": item["id"], "name": item["name"], "currency": item["currency"], **alert}
        for item in (*lists["active"], *lists["ended"])
        for alert in item["alerts"]
    ]
    alerts.sort(key=lambda alert: alert["date"], reverse=True)
    return {
        "items": lists["active"],
        "proposals": proposals,
        "ended": lists["ended"],
        "dismissed": lists["dismissed"],
        "totals": totals(lists["active"]),
        "kinds": kind_order(record.kind for record in records),
        "alerts": alerts,
        "has_separate": session.exec(select(Account.id).where(Account.tracked_separately.is_(True))).first() is not None,
    }


def dashboard_alerts(session: Session, today: date | None = None) -> dict:
    """Alerts of the dashboard: {"alerts", "proposals": number of regular payments to review}.

    Nothing is computed, and nothing asked, until the user follows a first payment in the tab.
    """
    if session.exec(select(Subscription.id).where(Subscription.status != "dismissed")).first() is None:
        return {"alerts": [], "proposals": 0}
    data = overview(session, today=today)
    return {"alerts": data["alerts"], "proposals": len(data["proposals"])}


# ---- Decisions ----


def _checked(field: str, value: str, allowed) -> str:
    """The value when it is one of the allowed codes, else ValidationError."""
    if value not in allowed:
        raise ValidationError(f"Invalid {field}: {value}", f"Valeur inconnue pour {field} : {value}.")
    return value


def _plain(text: str) -> str:
    """Text without accents nor case, to compare what the user types."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").casefold() or text.casefold()


def _kind(session: Session, value: str | None) -> str:
    """The kind to store: a built-in code (also given by its French or English name), one already used, or a new one.

    "pret" gives "loan", and "dons" gives "Dons" when a payment already has it: one kind never has two spellings.
    """
    name = " ".join((value or "").split())
    if not name:
        raise ValidationError("A kind is required", "Le type est obligatoire.")
    if len(name) > KIND_LENGTH:
        raise ValidationError(f"Kind too long (max {KIND_LENGTH})", f"Le type est trop long ({KIND_LENGTH} caractères au plus).")
    if name in KINDS:
        return name
    plain = _plain(name)
    if plain in _KIND_WORDS:
        return _KIND_WORDS[plain]
    used = session.exec(select(Subscription.kind).distinct()).all()
    return next((kind for kind in used if _plain(kind) == plain), name)


def _get(session: Session, subscription_id: int) -> Subscription:
    """The decision, or NotFoundError."""
    record = session.get(Subscription, subscription_id)
    if record is None:
        raise NotFoundError("Subscription not found", f"Abonnement introuvable (id {subscription_id}).")
    return record


def decide(session: Session, decisions: list[dict]) -> list[int]:
    """Follow or dismiss payments; returns the ids. All are checked before the first is written.

    Each decision has rhythm, status ("active" or "dismissed"), optional name, kind and note, and tells which
    payment: key and amount of a proposal, or transaction_id of an expense (added by hand). Deciding
    again on the same key and amount changes the existing decision.
    """
    ready = []
    for decision in decisions:
        _checked("rhythm", decision["rhythm"], RHYTHMS)
        _checked("status", decision["status"], ("active", "dismissed"))
        kind = _kind(session, decision["kind"]) if decision.get("kind") else None
        key, amount = decision.get("key"), decision.get("amount")
        if decision.get("transaction_id") is not None:
            transaction = session.get(Transaction, decision["transaction_id"])
            if transaction is None:
                raise NotFoundError("Transaction not found", f"Opération introuvable (id {decision['transaction_id']}).")
            if transaction.amount >= 0 or transaction.is_transfer:
                raise ValidationError("Only an expense can be followed", "Seule une dépense peut être suivie.")
            key, amount = recurring_key(transaction.payee), -transaction.amount
        if not key or not amount:
            raise ValidationError("Payment not described", "Indiquez l'opération, ou la clé et le montant de la proposition.")
        ready.append((key, round(amount, 2), kind, decision))

    ids = []
    for key, amount, kind, decision in ready:
        record = session.exec(
            select(Subscription).where(Subscription.payee_key == key, Subscription.amount == amount)
        ).first() or Subscription(payee_key=key, amount=amount, name=display_name(key), kind="subscription", rhythm=decision["rhythm"], status="active")
        record.rhythm = decision["rhythm"]
        record.status = decision["status"]
        record.ended_on = None
        record.kind = kind or record.kind
        record.name = (decision.get("name") or "").strip() or record.name
        if decision.get("note") is not None:
            record.note = decision["note"].strip() or None
        record.updated_at = datetime.now(timezone.utc)
        session.add(record)
        session.flush()
        ids.append(record.id)
    session.commit()
    return ids


def update(session: Session, subscription_id: int, changes: dict, today: date | None = None) -> None:
    """Change a decision. Only the given keys: name, kind, rhythm, note, status, ended_on, seen.

    status "ended" keeps the date of the cancellation (ended_on, today by default), used to see a payment taken
    after it. seen true silences the alerts up to today.
    """
    record = _get(session, subscription_id)
    today = today or date.today()
    if "name" in changes:
        name = (changes["name"] or "").strip()
        if not name:
            raise ValidationError("A name is required", "Le nom est obligatoire.")
        record.name = name
    if "kind" in changes:
        record.kind = _kind(session, changes["kind"])
    if "rhythm" in changes:
        record.rhythm = _checked("rhythm", changes["rhythm"], RHYTHMS)
    if "note" in changes:
        record.note = (changes["note"] or "").strip() or None
    if "status" in changes:
        record.status = _checked("status", changes["status"], STATUSES)
    if record.status == "ended":
        record.ended_on = changes.get("ended_on") or record.ended_on or today
    else:
        record.ended_on = None
    if changes.get("seen"):
        record.seen_until = today
    record.updated_at = datetime.now(timezone.utc)
    session.add(record)
    session.commit()


def forget(session: Session, subscription_id: int) -> None:
    """Drop a decision: its payments, if still regular, are proposed again. The operations are not touched."""
    session.delete(_get(session, subscription_id))
    session.commit()
