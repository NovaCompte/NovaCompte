"""SQLModel tables of the application (one class per SQLite table)."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel


class DecimalText(TypeDecorator):
    """A Decimal stored as plain text: SQLite has no decimal type and floats lose fund units."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        """Plain notation, never an exponent, so the raw value stays readable."""
        return None if value is None else format(Decimal(value), "f")

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class Person(SQLModel, table=True):
    """A person who can own accounts (a member of the household)."""
    __tablename__ = "persons"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    color: Optional[str] = None
    sort_order: int = 0


class Account(SQLModel, table=True):
    """A bank, savings, card, cash or securities account; balances are computed from its opening balance and operations."""
    __tablename__ = "accounts"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    person_id: Optional[int] = Field(default=None, foreign_key="persons.id")
    type: str  # courant | epargne | carte | PEA | especes | ...
    institution: Optional[str] = None
    currency: str = "EUR"
    opening_balance: float = 0.0
    opening_date: date
    is_closed: bool = False
    notes: Optional[str] = None
    sort_order: int = 0
    availability: Optional[str] = None  # daily | immediate | locked | invested | debt
    # Left out of the global uncategorized totals (e.g. a joint account kept by someone else).
    # The SQL default matches the migrated column, so a raw INSERT without it still works.
    exclude_from_uncategorized: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    # Followed here but not the user's own money (joint account, a child's account): a payment
    # to it is an expense, so it never enters probable transfers, net worth or savings.
    tracked_separately: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    # Starred by the user: listed first in its group of the Comptes page and in every account list.
    is_favorite: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    # Holds securities: its balance is its cash plus the value of its units (portfolio_engine).
    has_portfolio: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})


class Category(SQLModel, table=True):
    """A category or sub-category (one level of nesting through parent_id); kind tells expense, income or transfer."""
    __tablename__ = "categories"

    id: Optional[int] = Field(default=None, primary_key=True)
    parent_id: Optional[int] = Field(default=None, foreign_key="categories.id")
    name: str
    kind: str  # depense | revenu | transfert
    report_group: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    is_archived: bool = False


# Values of Transaction.loan_part for an installment without bank operation, held by an operation
# of the credit account alone: paid from an account NovaCompte does not know ("outside"), or
# statement missing, its payment still to be found ("unfound"). They move the debt and nothing else.
HELD_LOAN_PARTS = ("outside", "unfound")


class Transaction(SQLModel, table=True):
    """One operation of an account. A positive amount is income, a negative one an expense.

    It has a category, or is split into parts (is_split, TransactionSplit), or is a transfer
    (is_transfer: linked to its other side, or pending toward transfer_target_account_id).
    """
    __tablename__ = "transactions"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id")
    date: date
    amount: float
    raw_payee: str
    payee: str
    normalized_payee: Optional[str] = None
    memo: Optional[str] = None
    category_id: Optional[int] = Field(default=None, foreign_key="categories.id")
    # rule | memory | classifier | manual | import | suggestion; None = unknown
    category_source: Optional[str] = None
    is_split: bool = False
    is_transfer: bool = False
    linked_transaction_id: Optional[int] = Field(default=None, foreign_key="transactions.id")
    transfer_target_name: Optional[str] = None
    # Account a pending transfer is meant for (by id, so a renamed account keeps the link).
    transfer_target_account_id: Optional[int] = Field(default=None, foreign_key="accounts.id")
    cleared_status: Optional[str] = None
    # "!" marker: the user keeps the line aside to check it later (unknown purchase, possible
    # error, someone to ask), with an optional short note. See transactions_service.set_flag.
    # server_default: a raw INSERT that does not name the column (tests, tools) still works,
    # like exclude_from_uncategorized on accounts.
    flagged: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    flag_note: Optional[str] = None
    import_batch_id: Optional[int] = Field(default=None, foreign_key="import_batches.id")
    external_id: Optional[str] = None
    dedup_hash: Optional[str] = None
    # Instrument that paid this income (dividend, interest), when there is one.
    instrument_id: Optional[int] = Field(default=None, foreign_key="instruments.id")
    # Loan operations written by the Credits module: interest | insurance | adjustment, or one of
    # HELD_LOAN_PARTS, else NULL.
    loan_part: Optional[str] = None
    # Installment this generated operation belongs to (NULL for an adjustment).
    loan_installment_id: Optional[int] = Field(default=None, foreign_key="loan_installments.id")
    # Category the operation had when it was linked as a loan payment, given back by the unlinking
    # (linking turns it into a transfer, which has no category). NULL otherwise.
    category_before_link: Optional[int] = Field(default=None, foreign_key="categories.id")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TransactionSplit(SQLModel, table=True):
    """One part of a split operation: a category and an amount; the parts add up to the operation amount."""
    __tablename__ = "transaction_splits"

    id: Optional[int] = Field(default=None, primary_key=True)
    transaction_id: int = Field(foreign_key="transactions.id")
    category_id: Optional[int] = Field(default=None, foreign_key="categories.id")
    amount: float
    memo: Optional[str] = None


class Rule(SQLModel, table=True):
    """A categorization rule: text conditions, optional amount bounds and account scope, and a target category or transfer account."""
    __tablename__ = "rules"

    id: Optional[int] = Field(default=None, primary_key=True)
    field: str  # payee | memo | raw_payee
    match_type: str  # contient | exact | regex | commence
    pattern: str
    # Exactly one of category_id / transfer_account_id is set (checked by the rules service).
    category_id: Optional[int] = Field(default=None, foreign_key="categories.id")
    transfer_account_id: Optional[int] = Field(default=None, foreign_key="accounts.id")
    priority: int = 0
    scope_account_id: Optional[int] = Field(default=None, foreign_key="accounts.id")
    enabled: bool = True  # always equals (status == "active")
    name: Optional[str] = None
    note: Optional[str] = None
    extra_conditions: str = "[]"  # JSON list of {field, match_type, pattern}
    direction: str = "any"  # any | expense | income
    amount_min: Optional[float] = None
    amount_max: Optional[float] = None
    status: str = "active"  # active | disabled | proposed
    source: str = "user"  # user | claude
    created_at: Optional[datetime] = None


class PayeeMemory(SQLModel, table=True):
    """How many times the user gave a category to a normalized payee: the memory step of the categorization."""
    __tablename__ = "payee_memory"

    id: Optional[int] = Field(default=None, primary_key=True)
    normalized_payee: str
    category_id: int = Field(foreign_key="categories.id")
    hit_count: int = 0
    last_used: Optional[datetime] = None


class CategorySuggestion(SQLModel, table=True):
    """A category proposed for an operation (by Claude or the classifier), applied only once the user accepts it."""
    __tablename__ = "category_suggestions"

    id: Optional[int] = Field(default=None, primary_key=True)
    transaction_id: int = Field(foreign_key="transactions.id", index=True)
    category_id: int = Field(foreign_key="categories.id", index=True)
    reason: Optional[str] = None
    source: str = "claude"
    status: str = "pending"  # pending | accepted | rejected
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: Optional[datetime] = None


class TransferDismissal(SQLModel, table=True):
    """A probable transfer pair the user said is not a transfer, so it is no longer suggested.

    The pair is stored with its smaller id first (first_id < second_id): one row per pair,
    whichever side was shown first. Rows go when either operation is deleted.
    """
    __tablename__ = "transfer_dismissals"

    id: Optional[int] = Field(default=None, primary_key=True)
    first_id: int = Field(foreign_key="transactions.id", index=True)
    second_id: int = Field(foreign_key="transactions.id", index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ImportBatch(SQLModel, table=True):
    """One import of a file into an account, with its counters; its operations point to it so the import can be undone."""
    __tablename__ = "import_batches"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id")
    filename: str
    format: str  # QIF | OFX | MNY (full Money file rebuild)
    detected_locale: Optional[str] = None
    detected_encoding: Optional[str] = None
    imported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    count_total: int = 0
    count_new: int = 0
    count_duplicates: int = 0
    count_uncategorized: int = 0


class Reconciliation(SQLModel, table=True):
    """A finished bank reconciliation: the statement date and balance an account was matched against.

    The last one is shown when a new reconciliation starts; the transactions themselves
    carry cleared_status = "reconciled".
    """

    __tablename__ = "reconciliations"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id")
    statement_date: date
    statement_balance: float
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SavedReport(SQLModel, table=True):
    """A saved report of the Etats tab: its parameters in config_json, engine naming the report engine they are for."""
    __tablename__ = "saved_reports"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    config_json: str
    is_favorite: bool = False
    sort_order: int = 0
    engine: str = "simple"


class DashboardBlock(SQLModel, table=True):
    """One block of the Summary dashboard.

    A block is either a built-in (kind "builtin", builtin_key set, data from GET /summary)
    or a saved report drawn with a chosen display (kind "report", saved_report_id set).
    position is the rank in reading order (left to right, then next row), not a row
    number: the place on screen follows from the order and the widths. dashboard_id is
    always 1 for now; it exists so several dashboards need no migration later.
    """

    __tablename__ = "dashboard_blocks"

    id: Optional[int] = Field(default=None, primary_key=True)
    dashboard_id: int = 1
    position: int = 0
    width: str = "half"  # third | half | full
    kind: str  # builtin | report
    builtin_key: Optional[str] = None
    saved_report_id: Optional[int] = Field(default=None, foreign_key="saved_reports.id")
    display: Optional[str] = None  # table | bars | line | area | donut | kpi | sankey
    title: Optional[str] = None
    options_json: str = "{}"


class Setting(SQLModel, table=True):
    """A key-value setting of the application (theme, classifier thresholds...), stored as text."""
    __tablename__ = "settings"

    key: str = Field(primary_key=True)
    value: str


class WatchlistItem(SQLModel, table=True):
    """A security followed in the Bourse tab (watch only: no quantity, no link to any account).

    Quotes are never stored here: they are read from Yahoo by market_data when the tab is shown.
    """
    __tablename__ = "watchlist_items"

    id: Optional[int] = Field(default=None, primary_key=True)
    symbol: str = Field(index=True, unique=True)
    name: str
    quote_type: Optional[str] = None
    exchange: Optional[str] = None
    currency: Optional[str] = None
    sort_order: int = 0
    added_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Instrument(SQLModel, table=True):
    """A security the user holds or held. Named instrument because security means encryption here."""
    __tablename__ = "instruments"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    isin: Optional[str] = Field(default=None, unique=True)
    kind: str = "autre"  # action | etf | fonds | obligation | fonds_euros | autre
    symbol: Optional[str] = None
    # Quoted in % of its nominal (a bond): an online price of 103.85 is stored as 1.0385.
    quoted_in_percent: bool = False


class PortfolioOperation(SQLModel, table=True):
    """One line of the securities journal of an account: buy, sell, or statement (units counted)."""
    __tablename__ = "portfolio_operations"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id", index=True)
    instrument_id: int = Field(foreign_key="instruments.id", index=True)
    date: date
    kind: str  # buy | sell | statement
    quantity: Decimal = Field(sa_type=DecimalText)
    unit_price: Optional[Decimal] = Field(default=None, sa_type=DecimalText)
    fees: Decimal = Field(default=Decimal("0"), sa_type=DecimalText)
    # Statement only: total cost of the units, when known (starting position).
    cost: Optional[Decimal] = Field(default=None, sa_type=DecimalText)
    note: Optional[str] = None


class InstrumentPrice(SQLModel, table=True):
    """Price of an instrument on one day, shared by every account that holds it."""
    __tablename__ = "instrument_prices"
    __table_args__ = (UniqueConstraint("instrument_id", "date"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    instrument_id: int = Field(foreign_key="instruments.id", index=True)
    date: date
    price: Decimal = Field(sa_type=DecimalText)
    source: str = "manual"  # manual | yahoo | money


class Subscription(SQLModel, table=True):
    """What the user decided about a regular payment (Abonnements tab): followed, cancelled or dismissed.

    payee_key and amount recognize its payments; everything else shown is computed from the operations
    (subscriptions_service).
    """
    __tablename__ = "subscriptions"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    payee_key: str = Field(index=True)  # words of the bank label, see recurring.recurring_key
    amount: float  # price when it was decided, positive: tells two subscriptions of one merchant apart
    kind: str  # subscription | bill | insurance | loan | other, or a name given by the user
    rhythm: str  # weekly | monthly | bimonthly | quarterly | semiannual | yearly
    status: str  # active | ended | dismissed
    ended_on: Optional[date] = None  # day of the cancellation, when ended
    seen_until: Optional[date] = None  # alerts up to this day were seen by the user
    note: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SubscriptionName(SQLModel, table=True):
    """Another name under which the payments of a subscription come, learned when an operation is attached by hand."""
    __tablename__ = "subscription_names"

    id: Optional[int] = Field(default=None, primary_key=True)
    subscription_id: int = Field(foreign_key="subscriptions.id", index=True)
    payee_key: str  # words of the bank label, see recurring.recurring_key


class SubscriptionLink(SQLModel, table=True):
    """What the user said about one operation: it is a payment of this subscription, or it is not.

    It wins over the detection. An operation is attached to one subscription at most.
    """
    __tablename__ = "subscription_links"

    id: Optional[int] = Field(default=None, primary_key=True)
    subscription_id: int = Field(foreign_key="subscriptions.id", index=True)
    transaction_id: int = Field(foreign_key="transactions.id", index=True)
    attached: bool  # False: detached, never put back by the detection


class Loan(SQLModel, table=True):
    """Terms of one loan, attached to its own credit account (one loan per account)."""
    __tablename__ = "loans"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id", unique=True, index=True)
    # Account the installments are debited from, when known.
    paying_account_id: Optional[int] = Field(default=None, foreign_key="accounts.id")
    kind: str  # immobilier | consommation | vehicule | autre
    principal: Decimal = Field(sa_type=DecimalText)
    nominal_rate: Decimal = Field(sa_type=DecimalText)  # annual, in percent
    apr: Optional[Decimal] = Field(default=None, sa_type=DecimalText)  # TAEG, in percent
    first_due_date: date
    term_months: int
    installment: Decimal = Field(sa_type=DecimalText)
    insurance_monthly: Decimal = Field(default=Decimal("0"), sa_type=DecimalText)
    # Share of the loan borne by the user (1 = all of it).
    share: Decimal = Field(default=Decimal("1"), sa_type=DecimalText)
    start_date: Optional[date] = None  # set when tracked from mid-course
    start_balance: Optional[Decimal] = Field(default=None, sa_type=DecimalText)
    schedule_source: str  # calcul | banque
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    # Last recalibration of a computed schedule (date, remaining capital given by the bank).
    # Kept so a later rebuild of the schedule (edit of the terms) re-applies it: term_months
    # stays the contract's and an early repayment is not lost. None on a bank schedule.
    recalibrated_on: Optional[date] = None
    recalibrated_capital: Optional[Decimal] = Field(default=None, sa_type=DecimalText)


class LoanInstallment(SQLModel, table=True):
    """One line of the amortization schedule of a loan."""
    __tablename__ = "loan_installments"

    id: Optional[int] = Field(default=None, primary_key=True)
    loan_id: int = Field(foreign_key="loans.id", index=True)
    number: int
    due_date: date
    payment: Decimal = Field(sa_type=DecimalText)
    principal: Decimal = Field(sa_type=DecimalText)
    interest: Decimal = Field(sa_type=DecimalText)
    insurance: Decimal = Field(sa_type=DecimalText)
    remaining: Decimal = Field(sa_type=DecimalText)


class BankSyncConfig(SQLModel, table=True):
    """The Enable Banking application NovaCompte reads the banks with (one row, id always 1).

    A table of its own rather than a row of `settings`: the generic route /settings/{key}
    would hand the private key to anyone who asks for it. The key is stored in the encrypted
    database, like everything else, and is never returned by a service. It is left out of the
    repr (`repr=False`), so a debug print or a logged object never shows it.
    """
    __tablename__ = "bank_sync_config"

    id: Optional[int] = Field(default=None, primary_key=True)
    application_id: str
    private_key_pem: str = Field(repr=False)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BankSession(SQLModel, table=True):
    """A connection to one bank: a consent being asked for (pending) or granted (authorized).

    A pending row keeps the `state` of its authorization request, so the address the bank
    redirects to can be matched with it; `session_id` and the real `valid_until` arrive with
    the authorization. Datetimes are UTC.
    """
    __tablename__ = "bank_sessions"

    id: Optional[int] = Field(default=None, primary_key=True)
    bank_name: str
    country: str
    status: str  # pending | authorized
    state: Optional[str] = Field(default=None, index=True)
    redirect_url: Optional[str] = None
    session_id: Optional[str] = None
    valid_until: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BankAccountLink(SQLModel, table=True):
    """One account of a bank connection, and the NovaCompte account it feeds (None: not imported).

    `identification_hash` identifies the account across sessions, `uid` only within its
    session. `account_id` has no foreign key on purpose: deleting or closing a NovaCompte
    account must keep working as before, and a link whose account vanished or is closed
    simply counts as not imported.
    """
    __tablename__ = "bank_account_links"

    id: Optional[int] = Field(default=None, primary_key=True)
    bank_session_id: int = Field(foreign_key="bank_sessions.id", index=True)
    identification_hash: str
    uid: Optional[str] = None
    name: str
    account_type: str  # cash_account_type of the bank: CACC, CARD...
    iban_masked: Optional[str] = None
    account_id: Optional[int] = None


class BankLogo(SQLModel, table=True):
    """Logo of a bank for its tile in the Banques tab, downloaded once and then served locally.

    One row per bank and country, keyed like a connection (`bank_name`, `country`) but not
    tied to one: disconnecting a bank keeps its logo for the reconnection, only "Tout
    effacer" deletes the logos. `source_url` is the address Enable Banking's bank list gives
    (kept when a connection starts); `data` and `media_type` arrive once the download at the
    end of a connection succeeded (None until then, the tile shows the name). A table of its
    own, rather than columns of bank_sessions, because databases of the beta already have
    that table and create_all() adds new tables only. `data` is left out of the repr.
    """
    __tablename__ = "bank_logos"
    __table_args__ = (UniqueConstraint("bank_name", "country"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    bank_name: str
    country: str
    source_url: Optional[str] = None
    data: Optional[bytes] = Field(default=None, repr=False)
    media_type: Optional[str] = None
    fetched_at: Optional[datetime] = None
