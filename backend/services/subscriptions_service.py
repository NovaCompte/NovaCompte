"""Subscriptions tab: the regular payments the user follows, those proposed to them, their cost and their alerts.

The table only keeps what the user decided (follow, dismiss, cancelled) with the words and the amount
that recognize the payments. Dates, prices, cost and alerts are computed from the operations each time, so an import,
a correction or a deletion is always taken into account.
"""

import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlmodel import Session, select

from backend.models import Account, Category, Subscription, SubscriptionLink, SubscriptionName, Transaction
from backend.services import recurring
from backend.services.errors import NotFoundError, ValidationError
from backend.services.net_worth import OWN_ACCOUNTS, AccountChoice, chosen_accounts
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

CANDIDATE_DAYS = 400
"""Operations offered for attaching: about a year, enough for a yearly payment."""
CANDIDATES = 12
SEARCHED = 30
"""Operations shown for a search, which may name a shop seen every week."""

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


def _load(session: Session, today: date, account_ids: set[int] | None = None) -> _Context:
    """Expenses of the last years, without transfers (savings, linked loan payments) nor generated loan lines.

    Every account is read, whatever the user looks at: a decision must find its payments even when its account is
    filtered out, or it would look unpaid. account_ids, when given, says exactly which accounts are read (review).
    """
    accounts = {
        account.id: account
        for account in session.exec(select(Account)).all()
        if account_ids is None or account.id in account_ids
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


def _own_key(record: Subscription) -> str:
    """Words of a decision, a repeated one counted once: a base may keep some from before recurring_key did it."""
    return " ".join(dict.fromkeys(record.payee_key.split()))


def _named(key: str, name: str) -> bool:
    """Whether a payment of this key bears this name: the same words, or more words after them, or a cut last word."""
    return recurring.begins(key, name) or (len(key.split()) == len(name.split()) and recurring.begins(name, key))


@dataclass
class _Assigned:
    """Which payments belong to which decision, once the user's links are applied."""

    records: list[Subscription]
    streams: dict[int, Stream]
    """Payments of each decision, by its id; absent when there is none."""
    proposals: list[Stream]
    names: dict[int, list[SubscriptionName]]
    detached: dict[int, set[int]]
    """Operations the user took out of each decision."""


def _rename(payments: list[Payment], records: list[Subscription], names: dict[int, list[SubscriptionName]], attached: dict[int, int]) -> list[Payment]:
    """Give the key of its decision to every payment attached to it or bearing one of its learned names.

    The detection then sees one payee, and still checks the dates and the prices. The most precise name wins, so
    "AMAZON" learned for one decision does not take the payments of the decision "AMAZON MUSIC".
    Each label is compared once with every name: a base has thousands of operations, but few distinct labels.
    """
    own = {record.id: _own_key(record) for record in records}
    known = [(own[record.id], True, record) for record in records]
    known += [(name.payee_key, False, record) for record in records for name in names[record.id]]
    bearing: dict[str, list[tuple[int, bool, int, int]]] = {}
    result = []
    for item in payments:
        number = attached.get(item.ids[0])
        if number is None:
            if item.key not in bearing:
                bearing[item.key] = [(len(name), is_own, round(record.amount * 100), record.id)
                                     for name, is_own, record in known if _named(item.key, name)]
            best = max(((length, is_own, -abs(cents - item.cents), owner) for length, is_own, cents, owner in bearing[item.key]), default=None)
            number = best[3] if best and not best[1] else None
        result.append(replace(item, key=own[number]) if number is not None else item)
    return result


def _assign(session: Session, context: _Context) -> _Assigned:
    """Find the regular payments and give each decision its own; what the user attached or detached comes first."""
    records = list(session.exec(select(Subscription).order_by(Subscription.id)).all())
    names: dict[int, list[SubscriptionName]] = defaultdict(list)
    for name in session.exec(select(SubscriptionName).order_by(SubscriptionName.id)).all():
        names[name.subscription_id].append(name)
    attached: dict[int, int] = {}
    detached: dict[int, set[int]] = defaultdict(set)
    known = {record.id for record in records}
    for link in session.exec(select(SubscriptionLink)).all():
        if link.subscription_id not in known:
            continue
        if link.attached:
            attached[link.transaction_id] = link.subscription_id
        else:
            detached[link.subscription_id].add(link.transaction_id)

    renamed = _rename(context.payments, records, names, attached)
    by_id = {item.ids[0]: item for item in renamed}
    # A detached payment waits for the user: put back in the detection, it would return to the same line.
    out = set().union(*detached.values()) - attached.keys()
    pool = [item for item in renamed if item.ids[0] not in out]
    # Someone else's payments stay apart: the same merchant paid by both would give neither a regular pace.
    groups: dict[bool, list[Payment]] = defaultdict(list)
    for item in pool:
        groups[context.accounts[item.account_id].tracked_separately].append(item)
    found = [stream for group in groups.values() for stream in recurring.find_streams(group)]
    matched = _match(records, found, attached)
    taken = {number for stream in found for item in stream.payments for number in item.ids}

    streams: dict[int, Stream] = {}
    for record in records:
        stream = matched.get(record.id)
        if stream is None:
            stream = _by_hand(record, pool, taken)
        ids = {number for item in stream.payments for number in item.ids} if stream else set()
        kept = {number for number in ids if attached.get(number, record.id) == record.id}
        kept |= {number for number, owner in attached.items() if owner == record.id and number in by_id}
        taken |= kept
        if kept != ids:
            payments = recurring.same_day(sorted((by_id[number] for number in kept), key=lambda item: (item.day, item.ids)))
            stream = Stream(stream.rhythm if stream else RHYTHMS[record.rhythm], payments, stream.steady if stream else True)
        if kept:
            streams[record.id] = stream
    used = {id(stream) for stream in matched.values()}
    proposals = [
        stream for stream in found
        if id(stream) not in used and not any(number in attached for item in stream.payments for number in item.ids)
    ]
    return _Assigned(records, streams, proposals, names, detached)


def _match(records: list[Subscription], streams: list[Stream], attached: dict[int, int]) -> dict[int, Stream]:
    """Stream of each decision, by its id. A stream belongs to one decision only.

    A stream that contains the amount kept with the decision comes first, then the same words,
    then the closest price: two subscriptions of one merchant are told apart by their price. When the price is the
    same too (a bank that takes its fee on two accounts), the attached operations tell them apart (attached: decision of
    each operation, see _anchor): a stream is left to the decision it holds an operation of, and a decision does not leave
    its own stream for one that ran at the same time. Between two streams that still suit as well, the latest wins: an
    old one of the same price would leave the current payments proposed for ever, whatever the user answers.
    """
    owners = [{attached[number] for item in stream.payments for number in item.ids if number in attached} for stream in streams]
    anchored: dict[int, date] = defaultdict(lambda: date.min)
    """Last day of the streams that hold an operation of each decision."""
    for stream, found_owners in zip(streams, owners):
        for number in found_owners:
            anchored[number] = max(anchored[number], stream.last.day)
    pairs = []
    for record in records:
        cents = round(record.amount * 100)
        for number, stream in enumerate(streams):
            if not any(related(_own_key(record), key) for key in {item.key for item in stream.payments}):
                continue
            known = any(item.cents == cents for item in stream.payments)
            gap = min(abs(item.cents - cents) for item in stream.payments) / max(cents, 1)
            if known or gap <= recurring.SIMILAR - 1 or not stream.steady:
                other = record.id not in owners[number] and (bool(owners[number]) or stream.payments[0].day <= anchored[record.id])
                pairs.append((not known, _own_key(record) != stream.key, gap, other, -stream.last.day.toordinal(), record.id, number))
    found: dict[int, Stream] = {}
    used: set[int] = set()
    for *_, record_id, number in sorted(pairs):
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
    pool = [item for item in payments if _named(item.key, _own_key(record)) and not taken.intersection(item.ids)]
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
            {
                "date": item.day, "amount": item.cents / 100, "payee": item.payee, "transaction_ids": list(item.ids),
                "account": context.accounts[item.account_id].name,
            }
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
    choice: AccountChoice = OWN_ACCOUNTS,
    today: date | None = None,
    account_ids: set[int] | None = None,
) -> dict:
    """Everything the tab shows.

    {"items": followed, "proposals": regular payments without a decision, still running, "ended", "dismissed",
    "totals": cost by currency, "kinds": built-in kinds and those the user added, "alerts": [{subscription_id, name, type, date, ...}], "hidden": followed payments of
    the other accounts}. Each list is sorted by cost over a year, the highest first.

    choice filters the lines on the account of their last payment, once every payment is matched.
    today and account_ids serve the printable review: a past day, and exactly these accounts.
    """
    context = _load(session, today or date.today(), account_ids)
    assigned = _assign(session, context)
    records = assigned.records
    shown = set(context.accounts) if account_ids is not None else {account.id for account in chosen_accounts(session, choice)}
    named = bool(choice.account_ids or choice.person_ids or choice.account_types or choice.availabilities)
    hidden = 0
    lists: dict[str, list[dict]] = {"active": [], "ended": [], "dismissed": []}
    for record in records:
        stream = assigned.streams.get(record.id)
        # A decision without any payment belongs to no account: it is left out only when accounts were asked for.
        if (stream.last.account_id not in shown) if stream else named:
            hidden += record.status == "active"
            continue
        item = _item(context, stream, record)
        item["names"] = [name.payee_key for name in assigned.names[record.id]]
        item["near"] = len(_near(context, assigned, record)) if item["state"] in ("late", "stopped") else 0
        lists[record.status].append(item)
    proposals = [_item(context, stream, None) for stream in assigned.proposals if stream.last.account_id in shown]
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
        "hidden": hidden,
    }


# ---- Operations to attach ----


def _taken(assigned: _Assigned) -> dict[int, Subscription]:
    """The decision that holds each operation."""
    records = {record.id: record for record in assigned.records}
    return {
        number: records[record_id] for record_id, stream in assigned.streams.items() for item in stream.payments for number in item.ids
    }


def _near(context: _Context, assigned: _Assigned, record: Subscription) -> list[Payment]:
    """For a payment that seems missing: the expenses of the same price (to 2 %) at one of the expected dates.

    They may be the missing payments under another label. They are only offered: a price alone proves nothing.
    """
    stream = assigned.streams.get(record.id)
    if stream is None or not stream.steady:
        return []
    taken, last, rhythm = _taken(assigned), stream.last, RHYTHMS[record.rhythm]
    return [
        item for item in context.payments
        if item.day > last.day and item.currency == last.currency and abs(item.cents - last.cents) * 50 <= last.cents
        and item.ids[0] not in taken and item.ids[0] not in assigned.detached[record.id]
        and recurring.fits(rhythm, (item.day - last.day).days)
    ]


def _operation(context: _Context, item: Payment, holder: Subscription | None) -> dict:
    """An operation of the window that attaches and detaches; taken_by names the decision that already holds it."""
    return {
        "transaction_id": item.ids[0], "date": item.day, "amount": item.cents / 100, "currency": item.currency, "payee": item.payee,
        "account": context.accounts[item.account_id].name, "taken_by": holder.name if holder else None,
    }


def links(session: Session, subscription_id: int, text: str = "", today: date | None = None) -> dict:
    """What the window of one decision needs besides the overview.

    {"names": [{"id", "key"}], the first one (id null) being its own, the others learned, "operations": its payments, one
    by one (the overview adds up those of one day), "detached": operations the user took out, "candidates": operations that look like it: those that may be the missing payment, then near
    prices, a common word first}. With a text, the candidates are the expenses whose label contains it, the latest first.
    """
    record = _get(session, subscription_id)
    context = _load(session, today or date.today())
    assigned = _assign(session, context)
    stream = assigned.streams.get(record.id)
    taken = _taken(assigned)
    mine = {number for number, holder in taken.items() if holder is record}
    out = assigned.detached[record.id]
    keys = [_own_key(record), *(name.payee_key for name in assigned.names[record.id])]
    words = {word for key in keys for word in key.split() if len(word) > 2}
    cents = stream.last.cents if stream else round(record.amount * 100)
    currency = stream.last.currency if stream else None
    near = {item.ids[0] for item in _near(context, assigned, record)}

    def rank(item: Payment) -> tuple | None:
        """Place of a candidate, the smallest first; None when nothing brings it close."""
        common = bool(words.intersection(item.key.split()))
        gap = abs(item.cents - cents)
        if item.ids[0] not in near and not (common and recurring.similar(item.cents, cents)) and gap * 20 > cents:
            return None
        return (item.ids[0] not in near, item.ids[0] in taken, not common, gap, -item.day.toordinal())

    latest_first = sorted(context.payments, key=lambda item: (item.day, item.ids), reverse=True)
    others = [item for item in latest_first if item.ids[0] not in mine and item.ids[0] not in out and currency in (None, item.currency)]
    if text.strip():
        wanted = _plain(text.strip())
        candidates = [item for item in others if wanted in _plain(item.payee)][:SEARCHED]
    else:
        ranked = [(rank(item), item.ids, item) for item in others if (context.today - item.day).days <= CANDIDATE_DAYS]
        candidates = [item for _, _, item in sorted(row for row in ranked if row[0] is not None)[:CANDIDATES]]
    return {
        "names": [{"id": None, "key": keys[0]}, *({"id": name.id, "key": name.payee_key} for name in assigned.names[record.id])],
        "operations": [_operation(context, item, None) for item in latest_first if item.ids[0] in mine],
        "detached": [_operation(context, item, taken.get(item.ids[0])) for item in latest_first if item.ids[0] in out],
        "candidates": [_operation(context, item, taken.get(item.ids[0])) for item in candidates],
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


def _expense(session: Session, transaction_id: int) -> Transaction:
    """The operation, when it can be a payment: an expense that _load reads, or its line would stay empty."""
    transaction = session.get(Transaction, transaction_id)
    if transaction is None:
        raise NotFoundError("Transaction not found", f"Opération introuvable (id {transaction_id}).")
    if transaction.amount >= 0 or transaction.is_transfer:
        raise ValidationError("Only an expense can be followed", "Seule une dépense peut être suivie.")
    if transaction.loan_part is not None:
        raise ValidationError("A generated loan line cannot be followed", "Une ligne calculée d'un crédit ne peut pas être suivie : le crédit se suit dans l'onglet Crédits.")
    if transaction.date <= date.today() - timedelta(days=HISTORY_DAYS):
        raise ValidationError("The operation is too old to be followed", "Cette opération a plus de cinq ans : elle ne peut pas être suivie.")
    return transaction


def decide(session: Session, decisions: list[dict]) -> list[int]:
    """Follow or dismiss payments; returns the ids. All are checked before the first is written.

    Each decision has rhythm, status ("active" or "dismissed"), optional name, kind and note, and tells which
    payment: key and amount of a proposal, or transaction_id of an expense (added by hand). A proposal may give both:
    the operation tells it from another one of the same words and price. Deciding again on the same payment changes
    the existing decision; a proposal that no decision holds is another payment, and gets its own.
    """
    ready = []
    for decision in decisions:
        _checked("rhythm", decision["rhythm"], RHYTHMS)
        _checked("status", decision["status"], ("active", "dismissed"))
        kind = _kind(session, decision["kind"]) if decision.get("kind") else None
        key, amount = decision.get("key"), decision.get("amount")
        if decision.get("transaction_id") is not None:
            transaction = _expense(session, decision["transaction_id"])
            if not key or not amount:
                key, amount = recurring_key(transaction.payee), -transaction.amount
        if not key or not amount:
            raise ValidationError("Payment not described", "Indiquez l'opération, ou la clé et le montant de la proposition.")
        ready.append((key, round(amount, 2), kind, decision))

    # Read once, before the first write: who holds what is what the user saw when deciding.
    assigned = _assign(session, _load(session, date.today()))
    holders = _taken(assigned)
    ids = []
    for key, amount, kind, decision in ready:
        proposal = _proposal(assigned, key, amount, decision.get("transaction_id"))
        record = _decided(session, assigned, holders, key, amount, decision.get("transaction_id"), None if proposal is None else ids)
        if record is None:
            record = Subscription(payee_key=key, amount=amount, name=display_name(key), kind="subscription", rhythm=decision["rhythm"], status="active")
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
        number = decision.get("transaction_id")
        if proposal is not None:
            _anchor(session, assigned, record, proposal)
        elif number is not None and session.exec(select(SubscriptionLink.id).where(SubscriptionLink.transaction_id == number)).first():
            attach(session, record.id, [number])  # taken out of another line, or attached to it: this one gets it
    session.commit()
    return ids


def _proposal(assigned: _Assigned, key: str, amount: float, transaction_id: int | None) -> Stream | None:
    """The proposal a decision is about: the one of this operation, or else of these words and this price; None without one."""
    for stream in assigned.proposals:
        if transaction_id is not None:
            if any(transaction_id in item.ids for item in stream.payments):
                return stream
        elif stream.key == key and recurring.stream_facts(stream).amount == round(amount * 100):
            return stream
    return None


def _decided(
    session: Session, assigned: _Assigned, holders: dict[int, Subscription], key: str, amount: float,
    transaction_id: int | None, busy: list[int] | None,
) -> Subscription | None:
    """The decision to change for this payment, None to make a new one.

    busy is None when the payment is not a proposal: the decision of the same words and price is then the one, first
    of all the one that holds the operation. For a proposal, it lists the decisions already made in the same request:
    neither those nor the ones that have payments can take it.
    """
    same = [
        record for record in session.exec(select(Subscription).where(Subscription.amount == amount).order_by(Subscription.id)).all()
        if _own_key(record) == key
    ]
    if busy is not None:
        return next((record for record in same if record.id not in assigned.streams and record.id not in busy), None)
    holder = holders.get(transaction_id)
    return holder if holder in same else next(iter(same), None)


def _anchor(session: Session, assigned: _Assigned, record: Subscription, proposal: Stream) -> None:
    """Attach the last payment of a proposal to its decision, and do the same for the decisions of the same words.

    Two payments of the same words, price and day (the fee of a bank on two accounts) have nothing else to tell them
    apart: without an operation of its own, each decision could take the payments of the other at the next import.
    """
    held = set(session.exec(select(SubscriptionLink.transaction_id).where(SubscriptionLink.attached.is_(True))).all())
    anchors = [(record, proposal)]
    anchors += [
        (other, assigned.streams[other.id]) for other in assigned.records
        if other.id != record.id and other.id in assigned.streams and _own_key(other) == _own_key(record)
    ]
    for owner, stream in anchors:
        if not held.intersection(number for item in stream.payments for number in item.ids):
            session.add(SubscriptionLink(subscription_id=owner.id, transaction_id=stream.last.ids[0], attached=True))


def attach(session: Session, subscription_id: int, transaction_ids: list[int]) -> None:
    """Say that these expenses are payments of a decision, and learn their names.

    The next payments that come under one of these names are then recognized. An operation leaves the decision it was
    attached to. All are checked before the first is written.
    """
    record = _get(session, subscription_id)
    transactions = [_expense(session, number) for number in dict.fromkeys(transaction_ids)]
    known = [_own_key(record), *session.exec(select(SubscriptionName.payee_key).where(SubscriptionName.subscription_id == record.id)).all()]
    for transaction in transactions:
        for link in session.exec(select(SubscriptionLink).where(SubscriptionLink.transaction_id == transaction.id)).all():
            if link.attached or link.subscription_id == record.id:
                session.delete(link)
        session.add(SubscriptionLink(subscription_id=record.id, transaction_id=transaction.id, attached=True))
        key = recurring_key(transaction.payee)
        if key and not any(_named(key, name) for name in known):
            session.add(SubscriptionName(subscription_id=record.id, payee_key=key))
            known.append(key)
    session.commit()


def detach(session: Session, subscription_id: int, transaction_ids: list[int]) -> None:
    """Say that these operations are not payments of a decision; the detection never puts them back in any."""
    record = _get(session, subscription_id)
    transactions = [_expense(session, number) for number in dict.fromkeys(transaction_ids)]
    for transaction in transactions:
        for link in session.exec(
            select(SubscriptionLink).where(SubscriptionLink.transaction_id == transaction.id, SubscriptionLink.subscription_id == record.id)
        ).all():
            session.delete(link)
        session.add(SubscriptionLink(subscription_id=record.id, transaction_id=transaction.id, attached=False))
    session.commit()


def forget_name(session: Session, subscription_id: int, name_id: int) -> None:
    """Drop a learned name, with the operations attached under it: they are read again as if nothing was said."""
    record = _get(session, subscription_id)
    name = session.get(SubscriptionName, name_id)
    if name is None or name.subscription_id != record.id:
        raise NotFoundError("Name not found", f"Nom introuvable (id {name_id}).")
    for link in session.exec(
        select(SubscriptionLink).where(SubscriptionLink.subscription_id == record.id, SubscriptionLink.attached.is_(True))
    ).all():
        if _named(recurring_key(session.get(Transaction, link.transaction_id).payee), name.payee_key):
            session.delete(link)
    session.delete(name)
    session.commit()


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
    """Drop a decision, its names and its links: its payments, if still regular, are proposed again.

    The operations are not touched.
    """
    record = _get(session, subscription_id)
    for table in (SubscriptionLink, SubscriptionName):
        for row in session.exec(select(table).where(table.subscription_id == record.id)).all():
            session.delete(row)
    session.flush()
    session.delete(record)
    session.commit()
