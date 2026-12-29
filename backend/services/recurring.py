"""Finds the payments that come back at a regular pace: subscriptions, bills, insurance (pure functions, no database).

A bank label is not stable (reference numbers, dates, city) and one merchant can be both a shop and
a subscription (a marketplace and its monthly membership). So payments are grouped by the words of
their label (recurring_key), and a group gives streams in two passes:

1. payments of the same amount at a regular pace: the subscription inside a busy merchant. The
   stream is then continued across a price change (extend), which is how an increase is seen. Payments of one
   price that have no pace together are told apart by their account, then by their day of the month (_runs);
2. what is left of the group, when all of it is regular: a bill whose amount changes each time.

Nothing here decides for the user: a stream is only proposed (subscriptions_service).
"""

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import lru_cache
from statistics import median


@dataclass(frozen=True)
class Rhythm:
    """A pace: its length in days, how far a payment may stray, and how many payments prove it."""

    code: str
    days: float
    tolerance: int
    proofs: int
    """Payments needed before proposing: chance makes two payments a month apart, not three."""
    per_year: float


RHYTHMS = {
    rhythm.code: rhythm
    for rhythm in (
        Rhythm("weekly", 7, 2, 6, 52),
        Rhythm("monthly", 30.44, 6, 3, 12),
        Rhythm("bimonthly", 60.88, 8, 3, 6),
        Rhythm("quarterly", 91.31, 10, 3, 4),
        Rhythm("semiannual", 182.62, 14, 3, 2),
        Rhythm("yearly", 365.25, 20, 2, 1),
    )
}

SIMILAR = 1.5
"""Largest ratio between two prices of the same subscription, up or down."""
JUMP = 3
"""The same, when several payments prove each of the two prices (end of a promotion)."""
SKIPS = 3
"""Periods a stream may skip once in a while: a bill paid in ten months stops for two."""
SAME_DATE = 4
"""Days a payment may move around its usual date (a weekend and a holiday), to tell two equal payments of a month apart."""
EQUAL_PAYMENTS = 3
"""Payments of one price that one account may have side by side; more of them is a shop seen often."""

# Words a bank adds around the name of the payee, and words that tell nothing about it.
_NOISE = frozenset(
    "ACHAT AVIS CARTE CB CLIENT COM COMPTE CONTRAT DATE DE DES DU ECH ECHEANCE EUR EUROPE FACT FACTURE FR FRANCE "
    "ID LA LE LES MANDAT NO NON NUM NUMERO PAIEMENT PAR POUR PRELEVEMENT PRLV PRLVT REF REFERENCE RUM SA SARL SAS SASU "
    "SEPA SUR THE TRANSMISE VERS VIR VIREMENT VOTRE WEB WWW HTTPS INST INSTANTANE PERMANENT "
    "JANVIER FEVRIER MARS AVRIL MAI JUIN JUILLET AOUT SEPTEMBRE OCTOBRE NOVEMBRE DECEMBRE "
    "JANV FEVR AVR JUIL SEPT OCT NOV DEC".split()
)
KEY_WORDS = 4


@lru_cache(maxsize=20000)
def recurring_key(payee: str) -> str:
    """The words that name a payee, without what changes from one payment to the next.

    Accents, words with a digit (reference, phone number, card), one-letter words and the noise of
    the banks are dropped, a repeated word counts once ("ALMA VIE ALMA VIE PREL" and "ALMA VIE PREL ALMA L105" are the
    same payee, written by two imports); the first KEY_WORDS words are kept. "" when nothing is left.
    """
    text = unicodedata.normalize("NFKD", payee).encode("ascii", "ignore").decode("ascii").upper()
    words = [word for word in re.split(r"[^A-Z0-9]+", text) if len(word) > 1 and not re.search(r"\d", word)]
    useful = [word for word in words if word not in _NOISE]
    return " ".join(list(dict.fromkeys(useful or words))[:KEY_WORDS])


def begins(key: str, name: str) -> bool:
    """Whether a key starts with all the words of a name.

    The last word may be cut ("ALMA ASSURANCES VIE MUT" for "MUTUELLE"): banks and imports shorten long labels at
    different lengths. Two whole words must come before it, since a short beginning alone proves nothing.
    """
    words, start = key.split(), name.split()
    if not start or len(words) < len(start) or words[: len(start) - 1] != start[:-1]:
        return False
    whole, last = words[len(start) - 1], start[-1]
    return whole == last or (len(start) >= 3 and whole.startswith(last))


def related(left: str, right: str) -> bool:
    """Whether two keys can name the same payee: equal, or one starts with the words of the other (see begins)."""
    if left == right:
        return True
    short, long = sorted((left, right), key=len)
    return len(short) >= 3 and begins(long, short)


@dataclass(frozen=True)
class Payment:
    """One expense, its amount positive. ids: operations behind it, several when taken the same day."""

    day: date
    cents: int
    key: str
    payee: str
    account_id: int
    category_id: int | None
    ids: tuple[int, ...]
    currency: str = "EUR"


@dataclass
class Stream:
    """Regular payments, oldest first."""

    rhythm: Rhythm
    payments: list[Payment]
    steady: bool
    """True when the price is fixed between two changes, False when each payment has its own amount."""

    @property
    def last(self) -> Payment:
        """The most recent payment."""
        return self.payments[-1]

    @property
    def key(self) -> str:
        """Key of the latest label, the one the next payment will most likely carry."""
        return self.last.key


# ---- Pace ----


def _periods(gap: int, rhythm: Rhythm) -> int:
    """How many periods a gap in days makes (1 to SKIPS), 0 when it does not fit the pace."""
    for count in range(1, SKIPS + 1):
        if abs(gap - count * rhythm.days) <= rhythm.tolerance:
            return count
    return 0


def fits(rhythm: Rhythm, gap: int) -> bool:
    """Whether a payment so many days after another one keeps the pace."""
    return _periods(gap, rhythm) > 0


def _regular_tail(payments: list[Payment], rhythm: Rhythm) -> list[Payment]:
    """The longest run of payments at this pace that ends at the last one.

    Skipped periods are allowed for one gap in four: a run made of holes is not a pace.
    """
    tail = [payments[-1]]
    best = 1
    skipped = 0
    for payment in reversed(payments[:-1]):
        count = _periods((tail[-1].day - payment.day).days, rhythm)
        if count == 0:
            break
        skipped += count > 1
        tail.append(payment)
        if skipped * 4 <= len(tail) - 1:
            best = len(tail)
    return tail[:best][::-1]


def _best_tail(payments: list[Payment]) -> tuple[Rhythm, list[Payment]] | None:
    """The pace that explains the most payments, with enough of them to prove it; None without one."""
    found = None
    for rhythm in RHYTHMS.values():
        tail = _regular_tail(payments, rhythm)
        if len(tail) >= rhythm.proofs and (found is None or len(tail) > len(found[1])):
            found = (rhythm, tail)
    return found


def same_day(payments: list[Payment]) -> list[Payment]:
    """Add up the payments of one day and one account: two phone lines of the same price are one bill of two parts.

    Those of two accounts are not: a bank takes its fee on each.
    """
    days: dict[tuple[date, int], Payment] = {}
    for payment in payments:
        place = (payment.day, payment.account_id)
        known = days.get(place)
        if known is None:
            days[place] = payment
        else:
            days[place] = replace(known, cents=known.cents + payment.cents, ids=known.ids + payment.ids)
    return [days[place] for place in sorted(days)]


def _by_account(payments: list[Payment]) -> list[list[Payment]]:
    """The payments of each account."""
    accounts: dict[int, list[Payment]] = defaultdict(list)
    for payment in payments:
        accounts[payment.account_id].append(payment)
    return list(accounts.values())


def _runs(payments: list[Payment]) -> list[tuple[Rhythm, list[Payment]]]:
    """The regular runs among payments that may be one thing: together, else account by account.

    Together comes first: a subscription may move to another account, or be paid by one then the other. Looking at each
    account gives chance more tries, so a run must then prove more: three payments, and nearly all those of the
    account or twice the usual proof.
    """
    found = _best_tail(same_day(payments)) if payments else None
    if found:
        return [found]
    accounts = [same_day(account) for account in _by_account(payments)]
    if len(accounts) < 2:
        return []
    found = [(_best_tail(account), account) for account in accounts]
    return [
        run for run, account in found
        if run and len(run[1]) >= 3 and (len(run[1]) * 10 >= len(account) * 9 or len(run[1]) >= 2 * run[0].proofs)
    ]


def _by_date(payments: list[Payment]) -> list[tuple[Rhythm, list[Payment]]]:
    """Several payments of one price and one account, told apart by their date: a plan paid on the 5th, another on the 19th.

    Purchases of one price at a shop also fall near the same date now and then. So the dates must be close, no period
    is skipped, and nearly all the payments must be explained (one in ten may stay alone); if not, nothing is found.
    """
    days = same_day(payments)
    for rhythm in RHYTHMS.values():
        if rhythm.code == "weekly":
            continue
        rest, runs, alone = days, [], 0
        while rest and alone * 10 <= len(days) and len(runs) <= EQUAL_PAYMENTS:
            run = [rest[-1]]
            for payment in reversed(rest[:-1]):
                due = add_period(run[-1].day, rhythm, -1)
                if payment.day < due - timedelta(days=SAME_DATE):
                    break
                if payment.day <= due + timedelta(days=SAME_DATE):
                    run.append(payment)
            if len(run) >= 3:
                runs.append((rhythm, run[::-1]))
            else:
                alone += len(run)
            used = {item.ids for item in run}
            rest = [item for item in rest if item.ids not in used]
        if 0 < len(runs) <= EQUAL_PAYMENTS and alone * 10 <= len(days):
            return runs
    return []


# ---- Streams ----


def similar(left: int, right: int) -> bool:
    """Whether two amounts can be two prices of the same thing."""
    low, high = sorted((left, right))
    return low > 0 and high <= low * SIMILAR


def extend(stream: Stream, pool: list[Payment], taken: set[int], forward: bool) -> None:
    """Extend a steady stream across price changes, with payments of related labels at the expected dates.

    Among the payments that fit the date, the closest amount wins, then the same account, then the closest date.
    """
    while True:
        end = stream.payments[-1] if forward else stream.payments[0]
        choices = []
        for payment in pool:
            gap = (payment.day - end.day).days if forward else (end.day - payment.day).days
            if gap <= 0 or taken.intersection(payment.ids) or not similar(payment.cents, end.cents):
                continue
            count = _periods(gap, stream.rhythm)
            if count:
                moved = payment.account_id != end.account_id
                choices.append((count, abs(payment.cents - end.cents), moved, abs(gap - count * stream.rhythm.days), payment))
        if not choices:
            return
        payment = min(choices, key=lambda item: item[:4])[4]
        taken.update(payment.ids)
        if forward:
            stream.payments.append(payment)
        else:
            stream.payments.insert(0, payment)


def find_streams(payments: list[Payment]) -> list[Stream]:
    """Every regular stream among the expenses, in no particular order."""
    by_currency: dict[str, list[Payment]] = defaultdict(list)
    for payment in payments:
        if payment.key:
            by_currency[payment.currency].append(payment)
    return [stream for group in by_currency.values() for stream in _streams_of_currency(group)]


def _streams_of_currency(payments: list[Payment]) -> list[Stream]:
    """find_streams for one currency."""
    groups: dict[str, list[Payment]] = defaultdict(list)
    for payment in sorted(payments, key=lambda item: (item.day, item.ids)):
        groups[payment.key].append(payment)
    # Labels of a same payee share their first word: only those are compared.
    families: dict[str, list[str]] = defaultdict(list)
    for key in groups:
        families[key.split(" ")[0]].append(key)

    streams: list[Stream] = []
    for keys in families.values():
        streams += _streams_of_family({key: groups[key] for key in keys})
    return streams


def _streams_of_family(groups: dict[str, list[Payment]]) -> list[Stream]:
    """Streams of the labels that share their first word."""
    seeds: list[Stream] = []
    for payments in groups.values():
        amounts: dict[int, list[Payment]] = defaultdict(list)
        for payment in payments:
            amounts[payment.cents].append(payment)
        # A monthly bill that goes 80, 81, 82, 80, 81... also shows 80 every three months: when the
        # whole label has a shorter pace, that pace is the true one.
        whole = _runs(payments) if len(amounts) > 1 else []
        for same in amounts.values():
            if len(same) < 2:
                continue
            found = _runs(same) or [run for account in _by_account(same) for run in _by_date(account)]
            seeds += [Stream(*run, steady=True) for run in found if not any(_is_part(run, other) for other in whole)]

    # Newest first: an old price is then taken by the stream that follows it, not kept apart.
    seeds.sort(key=lambda stream: (stream.last.day, len(stream.payments)), reverse=True)
    taken: set[int] = set()
    owner = {number: index for index, stream in enumerate(seeds) for item in stream.payments for number in item.ids}
    streams: list[Stream] = []
    for index, stream in enumerate(seeds):
        numbers = {number for item in stream.payments for number in item.ids}
        if numbers & taken:
            continue
        taken |= numbers
        pool = []
        for key, payments in groups.items():
            if related(key, stream.key):
                pool += [item for item in payments if _free(item, index, owner, seeds, stream)]
        extend(stream, pool, taken, forward=False)
        extend(stream, pool, taken, forward=True)
        streams.append(stream)
    streams = _join_jumps(streams)

    for payments in groups.values():
        left = [item for item in payments if not taken.intersection(item.ids)]
        streams += [
            Stream(*run, steady=False) for run in _runs(left) if len(run[1]) > 2 and run[0].code != "weekly" and _is_bill(*run)
        ]
    return streams


def _is_part(run: tuple[Rhythm, list[Payment]], whole: tuple[Rhythm, list[Payment]]) -> bool:
    """Whether a run of one amount only repeats, at a longer pace, the run of all the amounts of its label."""
    (rhythm, payments), (short, everything) = run, whole
    accounts = {item.account_id for item in everything}
    return rhythm.days > short.days and payments[-1].day >= everything[0].day and payments[-1].account_id in accounts


def _join_jumps(streams: list[Stream]) -> list[Stream]:
    """Put together a steady stream that stops and the one that takes over at the very next due date.

    extend refuses a new price far from the old one (the end of a promotion: 19.99 then 39.99), since one
    payment could be anything. Here both prices are proven by several payments, so a wider jump is accepted.
    """
    joined: list[Stream] = []
    for stream in sorted(streams, key=lambda item: item.payments[0].day):
        first = stream.payments[0]
        previous = min(
            (
                item for item in joined
                if item.rhythm is stream.rhythm
                and related(item.key, stream.key)
                and _periods((first.day - item.last.day).days, stream.rhythm) == 1
                and max(item.last.cents, first.cents) <= JUMP * min(item.last.cents, first.cents)
            ),
            key=lambda item: (item.last.account_id != first.account_id, abs((first.day - item.last.day).days - stream.rhythm.days)),
            default=None,
        )
        if previous is None:
            joined.append(stream)
        else:
            previous.payments += stream.payments
    return joined


def _free(payment: Payment, index: int, owner: dict[int, int], seeds: list[Stream], stream: Stream) -> bool:
    """Whether a stream may take this payment: not when it belongs to another one running at the same time."""
    other = owner.get(payment.ids[0])
    if other is None or other == index:
        return True
    return seeds[other].last.day < stream.payments[0].day


def _is_bill(rhythm: Rhythm, payments: list[Payment]) -> bool:
    """Whether amounts that change stay in one range, as for energy or water: most are near the median.

    Twice a year or less, the pace proves little (a toy shop every December): every amount must then be close.
    """
    middle = median(item.cents for item in payments)
    if rhythm.per_year <= 2:
        return all(middle * 0.75 <= item.cents <= middle * 1.25 for item in payments)
    near = sum(middle / 2 <= item.cents <= middle * 2 for item in payments)
    return near >= 0.7 * len(payments)


# ---- What a stream tells ----


def add_period(day: date, rhythm: Rhythm, count: int = 1) -> date:
    """The date count periods later; months keep their day (31 January gives 28 February)."""
    months = {"monthly": 1, "bimonthly": 2, "quarterly": 3, "semiannual": 6, "yearly": 12}.get(rhythm.code)
    if months is None:
        return day + timedelta(days=round(rhythm.days * count))
    total = day.year * 12 + day.month - 1 + months * count
    year, month = divmod(total, 12)
    for number in (day.day, 30, 29, 28):
        try:
            return date(year, month + 1, number)
        except ValueError:
            continue
    raise AssertionError("every month has 28 days")


def next_payment(stream: Stream) -> date:
    """Expected date of the next payment, on the usual day of the month.

    The last payment may have been moved by a weekend: the most frequent day of the last payments
    is used when it is close to it.
    """
    due = add_period(stream.last.day, stream.rhythm)
    if stream.rhythm.code == "weekly":
        return due
    usual, seen = Counter(item.day.day for item in stream.payments[-6:]).most_common(1)[0]
    if seen < 2:
        return due
    for number in (usual, 30, 29, 28):
        try:
            moved = due.replace(day=number)
        except ValueError:
            continue
        return moved if abs((moved - due).days) <= stream.rhythm.tolerance else due
    return due


def grace_days(rhythm: Rhythm) -> int:
    """Days after the expected date before a payment is said to be missing."""
    return rhythm.tolerance + 4


def is_stopped(last_day: date, rhythm: Rhythm, as_of: date) -> bool:
    """Whether the payments have stopped: two periods missed, or a yearly one missed by three months."""
    limit = rhythm.days + 90 if rhythm.code in ("yearly", "semiannual") else rhythm.days * (SKIPS + 0.2)
    return (as_of - last_day).days > limit


@dataclass(frozen=True)
class PriceChange:
    """A new price: the first payment at this price, and the price before."""

    day: date
    before: int
    after: int


@dataclass
class StreamFacts:
    """Figures of a stream, in cents."""

    amount: int
    """Current price; for a bill, the average of its last year."""
    yearly: int
    changes: list[PriceChange] = field(default_factory=list)


def price_changes(stream: Stream) -> list[PriceChange]:
    """Changes of price of a steady stream, oldest first; empty for a bill.

    A single odd payment between two equal ones (a refund, a prorated month) is not a new price. The
    very last payment counts even alone: waiting a month to say it would be too late to react.
    """
    if not stream.steady:
        return []
    changes = []
    price = stream.payments[0].cents
    for index, payment in enumerate(stream.payments[1:], start=1):
        if payment.cents == price:
            continue
        following = stream.payments[index + 1].cents if index + 1 < len(stream.payments) else None
        if following is None or following == payment.cents:
            changes.append(PriceChange(payment.day, price, payment.cents))
            price = payment.cents
    return changes


def stream_facts(stream: Stream) -> StreamFacts:
    """Current amount, cost over a year and price changes.

    A fixed price is multiplied by the payments of a year. A bill adds up its real payments of the
    last twelve months when it has them (a bill paid in ten months is not twelve times its amount).
    """
    if stream.steady:
        price = stream.last.cents
        return StreamFacts(price, round(price * stream.rhythm.per_year), price_changes(stream))
    year = [item for item in stream.payments if (stream.last.day - item.day).days < 360]
    average = round(sum(item.cents for item in year) / len(year))
    covered = (stream.last.day - stream.payments[0].day).days + stream.rhythm.days >= 360
    return StreamFacts(average, sum(item.cents for item in year) if covered else round(average * stream.rhythm.per_year))
