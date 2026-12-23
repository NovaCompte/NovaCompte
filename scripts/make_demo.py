"""Build the NovaCompte demonstration base and ship it as a full export zip.

Everything in it is invented (fixed random seed, so two runs on the same "today" give the same
operations): a household of two people, 9 accounts of varied kinds holding about 360 000 EUR
and two loans (Credits tab), from 1 November 2024 to "today", with categories, linked
transfers, rules, saved reports, dashboard blocks and a Bourse watchlist, plus a few things
left to do (uncategorized lines, a "!" marker, probable and pending transfers) so that every
screen has something to show. Nothing is read from a real base.

"today" is the day the base stops, the real date by default: the demo always looks current,
and the loans have every installment due so far paid (the application generates the interest
of each installment as it falls due, on the real date).

Three of the accounts hold securities (Placements tab): Camille's PEA (an ETF and shares,
bought every quarter, a partial sale, a share sold in full, dividends), Camille's PER (a
retirement fund bought every month) and Julien's life insurance (a euro fund and units bought
every month, an arbitrage, profit sharing). Every security is invented and has a weekly price
from the first day, so the statements, the returns and the history curves have two years to
show. No security has a symbol: refreshing the prices online leaves these invented prices
alone. The Bourse watchlist holds four real public symbols (quotes read from Yahoo on screen).

The two loans are a home loan followed from midway (paid from the joint account, installment
plus borrower insurance) and a car loan taken in March 2025 (paid from Julien's account). Each
monthly debit is linked to the loan as a transfer, as the user would do from the Credits tab.

The zip is a full export (see backend/services/full_export.py): restore it from Options >
Sauvegardes or from the first-launch wizard, with the password "demo" by default.

Usage:
    python scripts/make_demo.py                       writes dist/NovaCompte-demo.zip, stops today
    python scripts/make_demo.py --out C:/path/demo.zip --password demo --today 2026-12-05
"""

import argparse
import math
import random
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlmodel import Session, select  # noqa: E402

from backend import database  # noqa: E402
from backend.models import (  # noqa: E402
    Account,
    Category,
    Instrument,
    InstrumentPrice,
    Loan,
    LoanInstallment,
    Person,
    PortfolioOperation,
    Rule,
    Transaction,
    WatchlistItem,
)
from backend.schemas import DashboardBlockCreate, LoanCreate, PivotParams, SavedPivotCreate  # noqa: E402
from backend.security import keys  # noqa: E402
from backend.services import dashboard, full_export, loans_service, transfer_matcher  # noqa: E402
from backend.services.balances import compute_account_balance  # noqa: E402
from backend.services.dedup import compute_dedup_hash  # noqa: E402
from backend.services.loan_schedule import compute_schedule, monthly_payment  # noqa: E402
from backend.services.payee_normalize import normalize_payee  # noqa: E402
from backend.services.portfolio_engine import line_value, round_cents  # noqa: E402
from backend.services.seed_categories import seed_categories_from_csv  # noqa: E402

DEFAULT_OUT = ROOT / "dist" / "NovaCompte-demo.zip"
DEFAULT_PASSWORD = "demo"
SEED = 20261118
START = date(2024, 11, 1)
OPENING = START - timedelta(days=1)


@dataclass
class DemoAccount:
    """One demo account: its name, kind, availability, owner key and opening balance."""

    key: str
    name: str
    type: str
    availability: str
    owner: str | None
    opening: float
    institution: str
    portfolio: bool = False


ACCOUNTS = [
    DemoAccount("courant_c", "Banque Azur - Courant Camille", "courant", "daily", "camille", 2400.0, "Banque Azur"),
    DemoAccount("courant_j", "Banque Azur - Courant Julien", "courant", "daily", "julien", 1700.0, "Banque Azur"),
    DemoAccount("joint", "Banque Azur - Compte joint", "courant", "daily", "camille", 1500.0, "Banque Azur"),
    DemoAccount("carte", "Banque Azur - Carte différée", "carte", "daily", "camille", 0.0, "Banque Azur"),
    DemoAccount("livret", "Livret A Camille", "epargne", "immediate", "camille", 17500.0, "Banque Azur"),
    DemoAccount("pel", "Plan épargne logement", "epargne_bloquee", "locked", "julien", 28500.0, "Banque Azur"),
    # Opening balances of the two portfolio accounts are their cash only: the units come from
    # the opening statement (OPENING_STATEMENTS), worth about 135 000 and 82 000 EUR.
    DemoAccount("av", "Assurance vie Horizon", "assurance_vie", "invested", "julien", 500.0, "Horizon Vie", True),
    DemoAccount("pea", "PEA Bourse Plus", "pea", "invested", "camille", 1500.0, "Bourse Plus", True),
    # A PER is locked until retirement: its type gives the "locked" availability (types precis).
    DemoAccount("per", "PER Horizon Retraite", "per", "locked", "camille", 100.0, "Horizon Vie", True),
]


@dataclass
class DemoLoan:
    """One demo loan: its terms, the account that pays it and the label of its monthly debit.

    start (optional) follows the loan from midway: the installments due up to that day are
    outside the base, the remaining capital then comes from the computed schedule.
    """

    key: str
    name: str
    kind: str
    owner: str | None
    paying: str
    payee: str
    principal: str
    rate: str
    first_due: date
    term: int
    installment: str | None  # None = computed from principal, rate and term
    insurance: str
    start: date | None = None


LOANS = [
    # Debit of about 1 180 a month (computed installment + 41.19 of insurance), as the joint account
    # always paid; signed in 2019, followed from the first day of the base.
    DemoLoan("immo", "Prêt immobilier Banque Azur", "immobilier", None, "joint", "PRLV SEPA PRET IMMO BANQUE AZUR",
             "236000", "1.50", date(2019, 6, 5), 240, None, "41.19", start=OPENING),
    DemoLoan("auto", "Crédit auto Financo", "vehicule", "julien", "courant_j", "PRLV SEPA CREDIT AUTO FINANCO",
             "12000", "3.90", date(2025, 4, 15), 48, None, "0"),
]


@dataclass
class DemoSecurity:
    """One invented security and the shape of its weekly prices, from first_day to last_day.

    The prices are a seeded random walk pinned to first_price and last_price (a Brownian bridge
    in log scale), so the curves look real while the end figures stay chosen.
    """

    key: str
    name: str
    kind: str
    payee: str
    first_price: float
    last_price: float
    weekly_volatility: float
    first_day: date = OPENING
    last_day: date | None = None  # None = the last day of the base ("today")


SECURITIES = [
    DemoSecurity("monde", "ETF Monde Horizon", "etf", "ETF MONDE HORIZON", 430.0, 528.0, 0.018),
    DemoSecurity("ventoux", "Ventoux Industries", "action", "VENTOUX INDUSTRIES", 104.0, 131.0, 0.035),
    DemoSecurity("calanque", "Calanque Santé", "action", "CALANQUE SANTE", 118.0, 102.0, 0.03),
    DemoSecurity("pleiade", "Pléiade Télécom", "action", "PLEIADE TELECOM", 19.0, 23.6, 0.03, last_day=date(2026, 3, 16)),
    DemoSecurity("brise", "Brise Énergies", "action", "BRISE ENERGIES", 42.0, 55.0, 0.04, first_day=date(2025, 5, 12)),
    DemoSecurity("europe", "Horizon Actions Europe", "fonds", "HORIZON ACTIONS EUROPE", 108.0, 126.0, 0.02),
    DemoSecurity("oblig", "Horizon Obligations", "fonds", "HORIZON OBLIGATIONS", 101.0, 104.5, 0.006),
    DemoSecurity("euros", "Fonds euros Horizon", "fonds_euros", "FONDS EUROS HORIZON", 1.0, 1.0, 0.0),
    # Appended last: its prices are drawn after the others, which stay as they were.
    DemoSecurity("retraite", "Horizon Retraite 2050", "fonds", "HORIZON RETRAITE 2050", 84.0, 97.0, 0.016),
]

# account -> [(security, units, total cost)] held the day before the first operation.
OPENING_STATEMENTS = {
    "pea": [("monde", "120", "48000"), ("ventoux", "150", "13500"), ("calanque", "80", "9600"), ("pleiade", "300", "6000")],
    "av": [("euros", "70000", "70000"), ("monde", "60", "22800"), ("europe", "250", "25000"), ("oblig", "120", "12000")],
    "per": [("retraite", "110", "8800")],
}

# Bourse tab: real public symbols, followed only (quotes are read from Yahoo when shown).
WATCHLIST = [
    ("^FCHI", "CAC 40", "INDEX", "Paris"),
    ("AI.PA", "Air Liquide", "EQUITY", "Paris"),
    ("MC.PA", "LVMH", "EQUITY", "Paris"),
    ("BTC-EUR", "Bitcoin EUR", "CRYPTOCURRENCY", "CCC"),
]


class DemoBuilder:
    """Writes the demo operations into a session; every amount and date comes from self.rng.

    today is the last day of the base: no operation, price or installment goes past it.
    """

    def __init__(self, session: Session, rng: random.Random, today: date) -> None:
        self.session = session
        self.rng = rng
        self.today = today
        # Loans: their schedule amounts by due date, and the debits written to pay them,
        # linked to the loan once every operation exists (see link_loans).
        self.loans: dict[str, int] = {}
        self.loan_due: dict[str, dict[date, float]] = {}
        self.loan_debits: dict[str, list[Transaction]] = {}
        self.accounts: dict[str, Account] = {}
        self.categories: dict[tuple[str, str | None], int] = {}
        # Portfolio accounts: their cash and units as written so far, so no buy overdraws the
        # cash and no sale sells more than is held. A separate generator draws the prices, so
        # the household operations do not depend on the securities.
        self.cash: dict[str, Decimal] = {}
        self.units: dict[tuple[str, str], Decimal] = {}
        self.instruments: dict[str, Instrument] = {}
        self.prices: dict[str, list[tuple[date, Decimal]]] = {}
        self.price_rng = random.Random(SEED + 1)

    # ---- setup ----

    def setup(self) -> None:
        """Categories (generic seed), the two persons, the accounts, the securities and the loans."""
        seed_categories_from_csv(self.session)
        by_id = {c.id: c for c in self.session.exec(select(Category)).all()}
        for category in by_id.values():
            parent = by_id.get(category.parent_id) if category.parent_id else None
            key = (parent.name, category.name) if parent else (category.name, None)
            self.categories[key] = category.id
        persons = {
            "camille": Person(name="Camille", color="#2f7d6d", sort_order=0),
            "julien": Person(name="Julien", color="#a8552e", sort_order=1),
        }
        self.session.add_all(persons.values())
        self.session.flush()
        for order, spec in enumerate(ACCOUNTS):
            account = Account(
                name=spec.name,
                person_id=persons[spec.owner].id if spec.owner else None,
                type=spec.type,
                institution=spec.institution,
                opening_balance=spec.opening,
                opening_date=START - timedelta(days=1),
                availability=spec.availability,
                sort_order=order,
                is_favorite=spec.key in ("courant_c", "joint"),
                has_portfolio=spec.portfolio,
            )
            self.session.add(account)
            self.accounts[spec.key] = account
            if spec.portfolio:
                self.cash[spec.key] = Decimal(str(spec.opening))
        self.session.flush()
        self.setup_securities()
        self.setup_loans({key: person.id for key, person in persons.items()})

    def setup_loans(self, persons: dict[str, int]) -> None:
        """Create each loan with its credit account and schedule, as the Credits tab does.

        A loan followed from midway starts from the remaining capital of its own computed
        schedule on the start day. The amount debited at each due date (installment plus
        insurance) is kept in self.loan_due for month() to write the bank debits.
        """
        for order, spec in enumerate(LOANS):
            installment = Decimal(spec.installment) if spec.installment else None
            start_balance = None
            if spec.start is not None:
                full = compute_schedule(Decimal(spec.principal), Decimal(spec.rate), spec.first_due, spec.term,
                                        installment or monthly_payment(Decimal(spec.principal), Decimal(spec.rate),
                                                                       spec.term),
                                        Decimal(spec.insurance))
                start_balance = [row.remaining for row in full if row.due_date <= spec.start][-1]
            loan = loans_service.create_loan(self.session, LoanCreate(
                name=spec.name, institution=spec.name.split()[-1] if spec.key == "auto" else "Banque Azur",
                person_id=persons[spec.owner] if spec.owner else None,
                paying_account_id=self.accounts[spec.paying].id, kind=spec.kind,
                principal=Decimal(spec.principal), nominal_rate=Decimal(spec.rate), first_due_date=spec.first_due,
                term_months=spec.term, installment=installment, insurance_monthly=Decimal(spec.insurance),
                start_date=spec.start, start_balance=start_balance), today=self.today)
            account = self.session.get(Account, loan.account_id)
            account.sort_order = len(ACCOUNTS) + order
            self.session.add(account)
            self.loans[spec.key] = loan.id
            self.loan_due[spec.key] = {
                row.due_date: float(row.payment + row.insurance)
                for row in self.session.exec(select(LoanInstallment).where(LoanInstallment.loan_id == loan.id)).all()
            }
            self.loan_debits[spec.key] = []
        self.session.commit()

    def pay_loan(self, key: str, year: int, month: int) -> None:
        """Write the bank debit of the installment of a loan due in this month, if any."""
        spec = next(spec for spec in LOANS if spec.key == key)
        due = self.day(year, month, spec.first_due.day)
        if due not in self.loan_due[key] or (spec.start is not None and due <= spec.start):
            return
        debit = self.op(spec.paying, due, -self.loan_due[key][due], spec.payee, None)
        if debit is not None:
            self.loan_debits[key].append(debit)

    def link_loans(self) -> None:
        """Link every loan debit to its loan (a transfer to the credit account), then sync the loans.

        Same path as "Rattacher" in the Credits tab: assign_transfer creates the counterpart on
        the credit account. The sync uses the base's today, not the real date.
        """
        self.session.commit()
        for key, loan_id in self.loans.items():
            for debit in self.loan_debits[key]:
                transfer_matcher.assign_transfer(self.session, debit.id, self.session.get(Loan, loan_id).account_id,
                                                 create_mirror=True)
            loans_service.sync_loan(self.session, self.session.get(Loan, loan_id), self.today)

    def cat(self, parent: str, child: str | None = None) -> int:
        """Id of a seeded category by its French names."""
        return self.categories[(parent, child)]

    # ---- writers ----

    def op(self, account: str, day: date, amount: float, payee: str, category: int | None, memo: str | None = None,
           **extra) -> Transaction | None:
        """Add one ordinary operation; days after TODAY are skipped (the base stops today)."""
        if day > self.today:
            return None
        amount = round(amount, 2)
        if account in self.cash:
            self.cash[account] += Decimal(str(amount))
        transaction = Transaction(
            account_id=self.accounts[account].id,
            date=day,
            amount=amount,
            raw_payee=payee,
            payee=payee,
            normalized_payee=normalize_payee(payee),
            memo=memo,
            category_id=category,
            category_source="manual" if category is not None else None,
            cleared_status="reconciled" if day < self.today - timedelta(days=45) else None,
            dedup_hash=compute_dedup_hash(self.accounts[account].id, day, amount, payee),
            **extra,
        )
        self.session.add(transaction)
        return transaction

    def transfer(self, source: str, target: str, day: date, amount: float, payee_out: str, payee_in: str) -> None:
        """Add both sides of a linked transfer of amount (positive) from source to target."""
        if day > self.today:
            return
        out = self.op(source, day, -amount, payee_out, None, is_transfer=True)
        back = self.op(target, day + timedelta(days=self.rng.choice((0, 0, 1))), amount, payee_in, None, is_transfer=True)
        if back is None:
            # The receiving side would be after today: keep the sent side waiting for it.
            out.transfer_target_account_id = self.accounts[target].id
            return
        self.session.flush()
        out.linked_transaction_id = back.id
        back.linked_transaction_id = out.id

    @staticmethod
    def day(year: int, month: int, day: int) -> date:
        """date(year, month, day), the day brought back to the last day of a shorter month."""
        last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
        return date(year, month, min(day, last))

    def around(self, base: float, spread: float) -> float:
        """base give or take spread (uniform), rounded to the cent."""
        return round(base + self.rng.uniform(-spread, spread), 2)

    # ---- the two years ----

    def months(self):
        """First day of each month from START to today."""
        day = START
        while day <= self.today:
            yield day
            day = date(day.year + (day.month == 12), day.month % 12 + 1, 1)

    def build(self) -> None:
        """Every operation of the two years, month by month."""
        for month in self.months():
            # Securities first: a trade of the month only spends the cash received before it.
            self.portfolio_month(month)
            self.month(month)
        self.to_do_items()
        self.link_loans()

    def month(self, first: date) -> None:
        """One month of household life."""
        y, m = first.year, first.month
        r = self.rng
        # Salaries, with a bonus in June and December.
        self.op("courant_c", self.day(y, m, 27), self.around(3250, 40), "VIR SEPA SALAIRE LUMEN CONSEIL", self.cat("Salaires", "Salaire net"))
        self.op("courant_j", self.day(y, m, 28), self.around(2780, 30), "VIR SEPA SALAIRE ATELIERS DU NORD", self.cat("Salaires", "Salaire net"))
        if m in (6, 12):
            self.op("courant_c", self.day(y, m, 27), self.around(1400, 200), "VIR SEPA PRIME LUMEN CONSEIL", self.cat("Salaires", "Primes"))
        if m == 4:
            self.op("courant_j", self.day(y, m, 20), self.around(1100, 150), "VIR SEPA INTERESSEMENT ATELIERS DU NORD", self.cat("Salaires", "Intéressement et participation"))

        # Each one pays the household share into the joint account.
        self.transfer("courant_c", "joint", self.day(y, m, 2), 1350.0, "VIR SEPA VERS COMPTE JOINT", "VIR SEPA DE CAMILLE")
        self.transfer("courant_j", "joint", self.day(y, m, 2), 1350.0, "VIR SEPA VERS COMPTE JOINT", "VIR SEPA DE JULIEN")

        # Joint account: home loan, bills, groceries.
        self.pay_loan("immo", y, m)
        self.op("joint", self.day(y, m, 8), -self.around(92, 25) - (60 if m in (12, 1, 2) else 0), "PRLV SEPA ENERGIES DU SUD", self.cat("Factures", "Électricité"))
        self.op("joint", self.day(y, m, 10), -34.99, "PRLV SEPA FIBRA BOX", self.cat("Factures", "Internet"))
        self.op("joint", self.day(y, m, 12), -31.40, "PRLV SEPA MUTUELLE HABITAT ASSURANCE", self.cat("Assurances", "Habitation"))
        if m % 3 == 0:
            self.op("joint", self.day(y, m, 15), -self.around(118, 20), "PRLV SEPA EAUX DE LA VALLEE", self.cat("Factures", "Eau"))
        for week in range(5):
            day = self.day(y, m, min(2 + week * 6 + r.randint(0, 2), 28))
            store = r.choice(["CB SUPERMARCHE DU PARC", "CB HYPER LES HALLES", "CB MARCHE BIO VERDURE"])
            self.op("joint", day, -self.around(135, 45), store, self.cat("Alimentation", "Épicerie"))
        if m in (2, 5, 9, 11):
            self.op("joint", self.day(y, m, 22), -self.around(340, 120), "CB MAISON ET DECO", self.cat("Logement", "Ameublement et décoration"))
        if m == 4:
            self.op("joint", self.day(y, m, 12), -self.around(480, 80), "CB GARAGE DU MOULIN", self.cat("Automobile", "Entretien et réparations"))
        if m == 10:
            self.op("joint", self.day(y, m, 15), -1140.00, "PRLV SEPA DGFIP TAXE FONCIERE", self.cat("Impôts et taxes", "Taxe foncière"))
        if m == 9:
            self.op("joint", self.day(y, m, 3), -self.around(260, 60), "CB LIBRAIRIE DU CENTRE", self.cat("Enfants", "Fournitures"))
        self.op("joint", self.day(y, m, 18), -self.around(165, 30), "PRLV SEPA CRECHE LES PETITS PAS", self.cat("Enfants", "Garde d'enfants"))

        # Deferred card: restaurants, fuel, shopping; the total is debited from Camille's account.
        card_total = 0.0
        card_lines = [
            ("CB RESTAURANT LE COMPTOIR", ("Alimentation", "Restaurant"), 42, 18, 3),
            ("CB STATION ROUTE BLEUE", ("Automobile", "Carburant"), 64, 12, 3),
            ("CB MODE ET COMPAGNIE", ("Habillement", "Vêtements"), 70, 40, 1),
            ("CB CINEMA LUMIERE", ("Loisirs", "Sorties"), 26, 6, 1),
            ("CB PHARMACIE DES TILLEULS", ("Santé", "Pharmacie"), 22, 12, 1),
        ]
        for payee, (parent, child), base, spread, count in card_lines:
            for _ in range(count):
                amount = self.around(base, spread)
                card_total += amount
                self.op("carte", self.day(y, m, r.randint(1, 26)), -amount, payee, self.cat(parent, child))
        next_month = date(y + (m == 12), m % 12 + 1, 1)
        self.transfer("courant_c", "carte", next_month, round(card_total, 2), "PRLV CARTE DIFFEREE BANQUE AZUR", "REGLEMENT CARTE DIFFEREE")

        # Camille's own spending and savings.
        self.op("courant_c", self.day(y, m, 6), -14.99, "PRLV SEPA OPERATEUR MOBILE", self.cat("Factures", "Téléphone mobile"))
        self.op("courant_c", self.day(y, m, 7), -13.49, "PRLV STREAMFLIX ABONNEMENT", self.cat("Loisirs", "Abonnements numériques"))
        self.op("courant_c", self.day(y, m, 9), -32.00, "PRLV SEPA CLUB SPORTIF ARENA", self.cat("Loisirs", "Sport"))
        self.op("courant_c", self.day(y, m, 11), -46.20, "PRLV SEPA MUTUELLE SANTE PLUS", self.cat("Assurances", "Santé et mutuelle"))
        self.transfer("courant_c", "livret", self.day(y, m, 28), 350.0, "VIR SEPA VERS LIVRET A", "VIR SEPA DE COMPTE COURANT")
        self.transfer("courant_c", "pea", self.day(y, m, 29), 300.0, "VIR SEPA VERS PEA BOURSE PLUS", "VERSEMENT PEA")
        self.transfer("courant_c", "per", self.day(y, m, 20), 120.0, "VIR SEPA VERS PER HORIZON", "VERSEMENT PER")
        for _ in range(2):
            self.op("courant_c", self.day(y, m, r.randint(1, 26)), -self.around(85, 40),
                    r.choice(["CB GRAND MAGASIN", "CB CONCEPT STORE", "CB CHAUSSURES ET CIE"]), self.cat("Habillement", "Vêtements"))
        self.op("courant_c", self.day(y, m, r.randint(1, 26)), -self.around(60, 25), "CB RESTAURANT LA TERRASSE", self.cat("Alimentation", "Restaurant"))
        if r.random() < 0.5:
            self.op("courant_c", self.day(y, m, r.randint(1, 25)), -self.around(38, 10), "CB COIFFURE ATELIER", self.cat("Soins personnels", "Coiffeur"))
        if r.random() < 0.3:
            self.op("courant_c", self.day(y, m, r.randint(1, 25)), -self.around(28, 8), "CB DOCTEUR MARTIN CABINET", self.cat("Santé", "Médecin"))
            self.op("courant_c", self.day(y, m, 28), self.around(18, 4), "VIR CPAM REMBOURSEMENT", self.cat("Prestations sociales", "Remboursements santé"))

        # Julien's own spending and savings.
        self.op("courant_j", self.day(y, m, 4), -19.99, "PRLV SEPA OPERATEUR MOBILE", self.cat("Factures", "Téléphone mobile"))
        self.op("courant_j", self.day(y, m, 6), -52.80, "PRLV SEPA ASSURANCE AUTO PRUDENTIA", self.cat("Assurances", "Automobile"))
        self.op("courant_j", self.day(y, m, 14), -self.around(58, 15), "CB STATION ROUTE BLEUE", self.cat("Automobile", "Carburant"))
        self.op("courant_j", self.day(y, m, 21), -self.around(9, 3), "CB PARKING CENTRE GARE", self.cat("Automobile", "Stationnement"))
        self.transfer("courant_j", "av", self.day(y, m, 30), 500.0, "VIR SEPA VERS ASSURANCE VIE HORIZON", "VERSEMENT PROGRAMME")
        self.op("courant_j", self.day(y, m, r.randint(1, 26)), -self.around(48, 18), "CB BRASSERIE DU PORT", self.cat("Alimentation", "Restaurant"))
        self.op("courant_j", self.day(y, m, r.randint(1, 26)), -self.around(95, 50), "CB BRICOLAGE ET JARDIN", self.cat("Logement", "Travaux"))
        self.op("courant_j", self.day(y, m, 16), -29.90, "PRLV SEPA SALLE DE SPORT FORME", self.cat("Loisirs", "Sport"))
        self.transfer("courant_j", "pel", self.day(y, m, 10), 45.0, "VIR SEPA VERS PEL", "VERSEMENT MENSUEL PEL")
        self.pay_loan("auto", y, m)
        if r.random() < 0.4:
            self.op("courant_j", self.day(y, m, r.randint(1, 25)), -self.around(45, 25), "CB LIBRAIRIE DU CENTRE", self.cat("Loisirs", "Livres et presse"))

        # Holidays, gifts, yearly events.
        if m == 7:
            self.op("courant_c", self.day(y, m, 8), -self.around(1450, 150), "CB LOCATION VACANCES OCEAN", self.cat("Vacances", "Hébergement"))
            self.op("courant_j", self.day(y, m, 8), -self.around(320, 40), "CB TRAINS EXPRESS", self.cat("Vacances", "Transport"))
        if m == 12:
            self.op("courant_c", self.day(y, m, 15), -self.around(380, 60), "CB BOUTIQUE DU JOUET", self.cat("Cadeaux"))
            self.op("courant_j", self.day(y, m, 18), -self.around(240, 50), "CB GALERIE DES ARTS", self.cat("Cadeaux"))
            self.op("livret", self.day(y, m, 31), round(self.balance_hint("livret") * 0.024, 2), "INTERETS ANNUELS LIVRET A", self.cat("Revenus de placements", "Intérêts"))
            self.op("pel", self.day(y, m, 31), round(self.balance_hint("pel") * 0.0225, 2), "INTERETS PEL", self.cat("Revenus de placements", "Intérêts"))
        if m == 1:
            self.op("courant_c", self.day(y, m, 10), -48.00, "COTISATION CARTE BANQUE AZUR", self.cat("Frais bancaires", "Cotisations carte"))

    # ---- securities ----

    def setup_securities(self) -> None:
        """The invented securities, their weekly prices and the opening statement of each portfolio account."""
        for spec in SECURITIES:
            instrument = Instrument(name=spec.name, kind=spec.kind)
            self.session.add(instrument)
            self.instruments[spec.key] = instrument
        self.session.flush()
        for spec in SECURITIES:
            if spec.kind == "fonds_euros":
                continue  # counted in euros: its price is always 1, none is stored
            self.prices[spec.key] = self.price_series(spec)
            for day, price in self.prices[spec.key]:
                self.session.add(InstrumentPrice(instrument_id=self.instruments[spec.key].id, date=day, price=price))
        for account, lines in OPENING_STATEMENTS.items():
            for key, units, cost in lines:
                self.session.add(PortfolioOperation(
                    account_id=self.accounts[account].id, instrument_id=self.instruments[key].id, date=OPENING,
                    kind="statement", quantity=Decimal(units), cost=Decimal(cost), note="Relevé d'ouverture",
                ))
                self.units[(account, key)] = Decimal(units)

    def price_series(self, spec: DemoSecurity) -> list[tuple[date, Decimal]]:
        """Weekly prices of a security (first_day, every Friday, last_day), pinned to its first and last price."""
        last_day = spec.last_day or self.today
        days = [spec.first_day]
        friday = spec.first_day + timedelta(days=(4 - spec.first_day.weekday()) % 7 or 7)
        while friday < last_day:
            days.append(friday)
            friday += timedelta(days=7)
        days.append(last_day)
        steps = len(days) - 1
        walk = [0.0]
        for _ in range(steps):
            walk.append(walk[-1] + self.price_rng.gauss(0, spec.weekly_volatility))
        start, drift = math.log(spec.first_price), math.log(spec.last_price / spec.first_price)
        return [
            (day, Decimal(str(round(math.exp(start + walk[k] + k / steps * (drift - walk[-1])), 2))))
            for k, day in enumerate(days)
        ]

    def price_on(self, key: str, day: date) -> Decimal:
        """Latest price of a security on or before day (1 for the euro fund)."""
        if key not in self.prices:
            return Decimal("1")
        return [price for when, price in self.prices[key] if when <= day][-1]

    def trade(self, account: str, key: str, day: date, kind: str, quantity: Decimal) -> None:
        """Buy or sell units at the price of the day; PEA trades pay 0.5 % of fees (1.99 EUR at least)."""
        if day > self.today or quantity <= 0:
            return
        price = self.price_on(key, day)
        amount = line_value(quantity, price)
        fees = max(Decimal("1.99"), round_cents(amount * Decimal("0.005"))) if account == "pea" else Decimal("0")
        if kind == "sell":
            assert quantity <= self.units[(account, key)], (account, key, day)
        self.session.add(PortfolioOperation(
            account_id=self.accounts[account].id, instrument_id=self.instruments[key].id, date=day, kind=kind,
            quantity=quantity, unit_price=price, fees=fees,
        ))
        sign = 1 if kind == "buy" else -1
        self.units[(account, key)] = self.units.get((account, key), Decimal("0")) + sign * quantity
        self.cash[account] += -amount - fees if kind == "buy" else amount - fees
        assert self.cash[account] >= 0, (account, day, self.cash[account])

    def buy_with(self, account: str, key: str, day: date, budget: Decimal, whole: bool) -> None:
        """Buy as many units as budget pays for, fees included (whole units for shares, 4 decimals for funds)."""
        price = self.price_on(key, day)
        step = Decimal("1") if whole else Decimal("0.0001")
        quantity = (budget / (price * Decimal("1.005" if account == "pea" else "1"))).quantize(step, rounding=ROUND_DOWN)
        self.trade(account, key, day, "buy", quantity)

    def dividend(self, account: str, key: str, day: date, per_unit: str) -> None:
        """Dividend of a security paid into the cash of the account, tied to the security."""
        units = self.units.get((account, key), Decimal("0"))
        if units <= 0:
            return
        spec = next(spec for spec in SECURITIES if spec.key == key)
        self.op(account, day, float(round_cents(units * Decimal(per_unit))), f"DIVIDENDE {spec.payee}",
                self.cat("Revenus de placements", "Dividendes"), instrument_id=self.instruments[key].id)

    def portfolio_month(self, first: date) -> None:
        """Trades and income of the three portfolio accounts for one month.

        PEA: the monthly payments are invested in the ETF every quarter, Ventoux is partly sold to
        buy Brise Energies, Pleiade is sold in full, the shares pay a yearly dividend. Life
        insurance: each payment is invested half in the euro fund, half in the Europe fund; one
        arbitrage moves bonds to the euro fund; the euro fund earns profit sharing on 31 December.
        PER: each monthly payment buys units of the retirement fund.
        """
        y, m = first.year, first.month
        if (y, m) == (2025, 5):
            self.trade("pea", "ventoux", date(2025, 5, 12), "sell", Decimal("50"))
            self.buy_with("pea", "brise", date(2025, 5, 12), self.cash["pea"] - 300, whole=True)
        if (y, m) == (2026, 3):
            self.trade("pea", "pleiade", date(2026, 3, 16), "sell", self.units[("pea", "pleiade")])
        if m in (1, 4, 7, 10):
            self.buy_with("pea", "monde", self.day(y, m, 6), self.cash["pea"] - 150, whole=True)
        if m == 4:
            self.dividend("pea", "pleiade", self.day(y, m, 25), "0.85")
        if m == 5:
            self.dividend("pea", "ventoux", self.day(y, m, 20), "2.40")
        if m == 6:
            self.dividend("pea", "calanque", self.day(y, m, 10), "3.10")
        if m == 11:
            self.dividend("pea", "brise", self.day(y, m, 14), "1.15")

        invest = self.day(y, m, 3)
        if self.cash["per"] >= 100:
            self.buy_with("per", "retraite", invest, self.cash["per"] - Decimal("0.5"), whole=False)
        if self.cash["av"] >= 100:
            half = round_cents(self.cash["av"] / 2)
            self.trade("av", "euros", invest, "buy", half)
            self.buy_with("av", "europe", invest, self.cash["av"] - Decimal("0.5"), whole=False)
        if (y, m) == (2025, 9):
            before = self.cash["av"]
            self.trade("av", "oblig", date(2025, 9, 15), "sell", Decimal("40"))
            self.trade("av", "euros", date(2025, 9, 15), "buy", round_cents(self.cash["av"] - before))
        if m == 12:
            year_end = date(y, 12, 31)
            months_held = 2 if y == START.year else 12
            sharing = round_cents(self.units[("av", "euros")] * Decimal("0.026") * months_held / 12)
            if self.op("av", year_end, float(sharing), "PARTICIPATION AUX BENEFICES FONDS EUROS",
                       self.cat("Revenus de placements", "Intérêts"), instrument_id=self.instruments["euros"].id):
                self.trade("av", "euros", year_end, "buy", sharing)

    def balance_hint(self, account: str) -> float:
        """Balance of an account so far (opening plus the operations already written)."""
        self.session.flush()
        return compute_account_balance(self.session, self.accounts[account])

    def to_do_items(self) -> None:
        """Recent lines that give the screens something to do: to classify, marked, transfers to confirm."""
        recent = self.today - timedelta(days=12)
        for offset, (payee, amount) in enumerate(
            [("CB MARKETPLACE EUROPE", -36.90), ("PRLV SEPA SERVICE EN LIGNE", -9.99), ("CB BRICOLAGE ET JARDIN", -64.30),
             ("VIR INST REMBOURSEMENT AMI", 25.00), ("CB BOULANGERIE DU MARCHE", -7.40), ("CB FLEURISTE DES QUAIS", -29.00)]
        ):
            self.op("courant_c" if offset % 2 == 0 else "courant_j", recent + timedelta(days=offset), amount, payee, None)
        self.op("courant_c", self.today - timedelta(days=5), -2.99, "PRLV PAYPAL MEDIA STORE", None,
                flagged=True, flag_note="Achat inconnu : demander à Julien")
        # Two transfers nobody linked yet: they show in "Virements probables".
        self.op("courant_j", self.today - timedelta(days=4), -500.00, "VIR SEPA EPARGNE EXCEPTIONNELLE", None)
        self.op("livret", self.today - timedelta(days=3), 500.00, "VIREMENT RECU", None)
        self.op("courant_c", self.today - timedelta(days=8), -150.00, "VIR SEPA VERS COMPTE JOINT", None)
        self.op("joint", self.today - timedelta(days=7), 150.00, "VIR SEPA DE CAMILLE", None)

    # ---- rules, reports, dashboard ----

    def extras(self) -> None:
        """A few rules, saved reports, dashboard blocks and the Bourse watchlist, as a user would have set them up."""
        rules = [
            ("payee", "contient", "SUPERMARCHE", self.cat("Alimentation", "Épicerie"), None),
            ("payee", "contient", "HYPER", self.cat("Alimentation", "Épicerie"), None),
            ("payee", "contient", "ENERGIES DU SUD", self.cat("Factures", "Électricité"), None),
            ("payee", "contient", "SALAIRE", self.cat("Salaires", "Salaire net"), None),
            ("payee", "contient", "STATION ROUTE BLEUE", self.cat("Automobile", "Carburant"), None),
            ("payee", "contient", "VERS LIVRET A", None, self.accounts["livret"].id),
        ]
        for priority, (field, match, pattern, category_id, transfer_id) in enumerate(rules):
            self.session.add(Rule(field=field, match_type=match, pattern=pattern, category_id=category_id,
                                  transfer_account_id=transfer_id, priority=priority, name=pattern.title()))
        self.session.commit()
        blocks = [
            ("Dépenses des 12 derniers mois", PivotParams(period="last_12_months", direction="expense", rows="category_tree", columns="month"), "donut", "half"),
            ("Revenus et dépenses par mois", PivotParams(period="last_12_months", direction="all", rows="category_tree", columns="month"), "line", "half"),
            ("Flux de l'année", PivotParams(period="year", direction="all", rows="category_tree", columns="none"), "sankey", "full"),
        ]
        for name, params, display, width in blocks:
            # The income and expense report is drawn as two curves with the balance between them.
            options = {"section": "both"} if display == "line" else {}
            dashboard.add_block(self.session, DashboardBlockCreate(
                report=SavedPivotCreate(name=name, config=params), display=display, width=width, options=options))
        for order, (symbol, name, quote_type, exchange) in enumerate(WATCHLIST):
            # Stored directly: watchlist_service.add_item would ask Yahoo, and the build stays offline.
            self.session.add(WatchlistItem(symbol=symbol, name=name, quote_type=quote_type, exchange=exchange,
                                           currency="EUR", sort_order=order))
        self.session.commit()


def build_demo(out: Path, password: str = DEFAULT_PASSWORD, kdf_params: dict | None = None,
               today: date | None = None) -> dict:
    """Build the demo base in a temporary folder and write the full export zip to out.

    today is the last day of the base (the real date by default); kdf_params lowers the Argon2
    cost (tests only); the shipped zip uses the production cost.
    Returns {"accounts": [(name, balance)], "total": float, "transactions": int, "manifest": dict}.
    """
    work = Path(tempfile.mkdtemp(prefix="newmoney-demo-"))
    try:
        data_dir = work / "data"
        data_dir.mkdir()
        db_path = data_dir / "newmoney.db"
        db_key = keys.generate_db_key()
        engine = database.create_db_engine(db_path, db_key)
        try:
            database.init_db(engine)
            with Session(engine) as session:
                builder = DemoBuilder(session, random.Random(SEED), today or date.today())
                builder.setup()
                builder.build()
                session.commit()
                builder.extras()
                balances = [
                    (account.name, round(compute_account_balance(session, account), 2))
                    for account in session.exec(select(Account).order_by(Account.sort_order)).all()
                ]
                count = len(session.exec(select(Transaction.id)).all())
        finally:
            engine.dispose()
        keyfile = keys.keyfile_path(data_dir)
        keys.write_keyfile(keyfile, db_key, password, kdf_params=kdf_params)
        out.parent.mkdir(parents=True, exist_ok=True)
        manifest = full_export.build_archive(db_path, keyfile, None, 0, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {
        "accounts": balances,
        "total": round(sum(balance for _, balance in balances), 2),
        "transactions": count,
        "manifest": manifest,
    }


def main() -> None:
    """Command line entry point: build the zip and print the balances."""
    parser = argparse.ArgumentParser(description="Construit la base de démonstration NovaCompte (export complet).")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="fichier .zip à écrire")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="mot de passe de l'export (demo par défaut)")
    parser.add_argument("--today", type=date.fromisoformat, default=None,
                        help="dernier jour de la base, AAAA-MM-JJ (aujourd'hui par défaut)")
    args = parser.parse_args()
    summary = build_demo(args.out, args.password, today=args.today)
    for name, balance in summary["accounts"]:
        print(f"{name:40s} {balance:>12,.2f}")
    print(f"{'Total':40s} {summary['total']:>12,.2f}")
    print(f"{summary['transactions']} operations -> {args.out}")


if __name__ == "__main__":
    main()
