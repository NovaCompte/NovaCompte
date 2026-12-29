"""Pydantic request and response models of the REST API."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.security.state import MAX_IDLE_MINUTES, MIN_IDLE_MINUTES
from backend.services.periods import Period


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _check_category_color(value: Optional[str]) -> Optional[str]:
    """Accept "#rrggbb" (stored in lowercase) or empty (no color, stored as None).

    The same format is enforced by the category import (categories_transfer), so every way of
    setting a color (screen, REST, MCP, file import) yields a value a chart can use directly.
    """
    if value is None or not value.strip():
        return None
    text = value.strip()
    if not _HEX_COLOR_RE.match(text):
        raise ValueError(f"couleur invalide '{text}' (attendu : #rrggbb)")
    return text.lower()


MAX_MONEY = 1_000_000_000_000.0
"""Largest amount accepted: far above any household figure, far below what would overflow a sum."""

# Every amount that gets stored: one NaN or infinity makes a balance infinite, which no screen
# can then encode as JSON (HTTP 500 everywhere until the row is found and removed).
Money = Annotated[float, Field(allow_inf_nan=False, ge=-MAX_MONEY, le=MAX_MONEY)]


def _check_name(value: Optional[str]) -> Optional[str]:
    """Refuse a blank name: a nameless line cannot be picked from any list (None: not sent)."""
    if value is not None and not value.strip():
        raise ValueError("le nom est obligatoire")
    return value


class CategoryCreate(BaseModel):
    name: str
    kind: str
    parent_id: Optional[int] = None
    report_group: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None

    _validate_color = field_validator("color")(_check_category_color)
    _validate_name = field_validator("name")(_check_name)


class CategoryUpdate(BaseModel):
    name: str
    kind: str
    parent_id: Optional[int] = None
    report_group: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None

    _validate_color = field_validator("color")(_check_category_color)
    _validate_name = field_validator("name")(_check_name)


class CategoryArchiveUpdate(BaseModel):
    is_archived: bool


class CategoryImportApply(BaseModel):
    """Body of POST /categories/import/apply: the entries returned by the analysis, sent back
    as they are, and the replacement chosen for each lost category (id -> entry key, or null
    for "no category")."""

    entries: list[dict]
    replacements: dict[str, Optional[str]] = {}


class CategoryRead(BaseModel):
    id: int
    name: str
    kind: str
    parent_id: Optional[int]
    report_group: Optional[str]
    color: Optional[str]
    icon: Optional[str]
    is_archived: bool

    model_config = ConfigDict(from_attributes=True)


class PersonCreate(BaseModel):
    name: str
    color: Optional[str] = None
    sort_order: int = 0

    _validate_name = field_validator("name")(_check_name)


class PersonUpdate(BaseModel):
    name: str
    color: Optional[str] = None
    sort_order: int = 0

    _validate_name = field_validator("name")(_check_name)


class PersonRead(BaseModel):
    id: int
    name: str
    color: Optional[str]
    sort_order: int

    model_config = ConfigDict(from_attributes=True)


AccountAvailability = Literal["daily", "immediate", "locked", "invested", "debt"]
# In a report filter, "none" stands for the accounts whose availability is not filled in.
AvailabilityFilter = Literal["daily", "immediate", "locked", "invested", "debt", "none"]


class AccountCreate(BaseModel):
    name: str
    person_id: Optional[int] = None
    type: str
    institution: Optional[str] = None
    currency: str = "EUR"
    opening_balance: Money = 0.0
    opening_date: date
    is_closed: bool = False
    notes: Optional[str] = None
    sort_order: int = 0
    availability: Optional[AccountAvailability] = None
    exclude_from_uncategorized: bool = False
    tracked_separately: bool = False
    is_favorite: bool = False
    has_portfolio: bool = False

    _validate_name = field_validator("name")(_check_name)


class AccountUpdate(BaseModel):
    name: str
    person_id: Optional[int] = None
    type: str
    institution: Optional[str] = None
    currency: str = "EUR"
    opening_balance: Money = 0.0
    opening_date: date
    is_closed: bool = False
    notes: Optional[str] = None
    sort_order: int = 0
    availability: Optional[AccountAvailability] = None
    exclude_from_uncategorized: bool = False
    tracked_separately: bool = False
    # None keeps the current star: a client that does not know the field must not clear it
    # (PUT /accounts is a full update and every other field has a default).
    is_favorite: Optional[bool] = None
    # Same rule: None keeps the current value.
    has_portfolio: Optional[bool] = None

    _validate_name = field_validator("name")(_check_name)


class AccountRead(BaseModel):
    id: int
    name: str
    person_id: Optional[int]
    type: str
    institution: Optional[str]
    currency: str
    opening_balance: float
    opening_date: date
    is_closed: bool
    notes: Optional[str]
    sort_order: int
    availability: Optional[AccountAvailability] = None
    exclude_from_uncategorized: bool = False
    tracked_separately: bool = False
    is_favorite: bool = False
    has_portfolio: bool = False

    model_config = ConfigDict(from_attributes=True)


class AccountBalanceRead(BaseModel):
    account_id: int
    balance: float


class AccountFreshnessRead(BaseModel):
    """How up to date an account is: last operation up to today, and last import (None when none)."""

    account_id: int
    last_operation_date: Optional[date] = None
    last_import_at: Optional[datetime] = None


class AccountUncategorizedCountRead(BaseModel):
    """Uncategorized transactions of one account; excluded mirrors exclude_from_uncategorized."""

    account_id: int
    count: int
    excluded: bool


class TransactionCreate(BaseModel):
    account_id: int
    date: date
    amount: Money
    payee: str
    memo: Optional[str] = None
    category_id: Optional[int] = None
    instrument_id: Optional[int] = None


class TransactionUpdate(BaseModel):
    date: date
    amount: Money
    payee: str
    memo: Optional[str] = None
    category_id: Optional[int] = None
    # Left out: unchanged (clients that ignore it must not unlink it); None: removed.
    instrument_id: Optional[int] = None


class TransactionRead(BaseModel):
    id: int
    account_id: int
    date: date
    amount: float
    payee: str
    memo: Optional[str]
    category_id: Optional[int]
    category_source: Optional[str] = None
    cleared_status: Optional[str] = None
    flagged: bool = False
    flag_note: Optional[str] = None
    is_split: bool
    is_transfer: bool
    linked_transaction_id: Optional[int]
    transfer_target_name: Optional[str]
    # Other side of the transfer (linked) or its target (pending); see transfer_matcher.transfer_fields.
    transfer_account_id: Optional[int] = None
    transfer_state: str = "none"  # none | linked | pending
    # Account balance right after this transaction (account lists only, see running_balances).
    running_balance: Optional[float] = None
    # Security an income comes from (portfolio accounts).
    instrument_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class TransactionFlagUpdate(BaseModel):
    """Body of PUT /transactions/{id}/flag: set or remove the "!" marker, with an optional note."""

    flagged: bool
    note: Optional[str] = None


class TransactionClearedUpdate(BaseModel):
    """Body of PUT /transactions/{id}/cleared; confirm_reconciled is required to un-clear a reconciled transaction."""

    cleared: bool
    confirm_reconciled: bool = False


class ReconcileItemRead(BaseModel):
    """A transaction not yet reconciled, listed in the reconciliation panel."""

    id: int
    date: date
    payee: str
    memo: Optional[str]
    amount: float
    cleared_status: Optional[str]


class LastReconciliationRead(BaseModel):
    """Date and balance of the previous reconciliation of the account."""

    statement_date: date
    statement_balance: float


class ReconcileStateRead(BaseModel):
    """State of GET /accounts/{id}/reconcile: reconciled balance, last reconciliation and pending items."""

    account_id: int
    statement_date: date
    reconciled_balance: float
    last_reconciliation: Optional[LastReconciliationRead]
    items: list[ReconcileItemRead]


class ReconcileFinishRequest(BaseModel):
    """Body of POST /accounts/{id}/reconcile; NaN and inf balances are rejected by validation."""

    statement_date: date
    statement_balance: float = Field(allow_inf_nan=False)
    transaction_ids: list[int]


class ReconcileFinishRead(BaseModel):
    """Result of a finished reconciliation: number of transactions marked and the new reconciliation id."""

    reconciled: int
    reconciliation_id: int


class CategoryMergeRequest(BaseModel):
    """Body of POST /categories/{id}/merge: the category that takes over every use of {id}."""

    target_id: int


class TransactionSplitCreate(BaseModel):
    """One part of a split sent by PUT /transactions/{id}/splits: an existing category, an amount, a memo."""

    category_id: int
    amount: Money
    memo: Optional[str] = None


class TransactionSplitRead(BaseModel):
    """One stored part of a split operation (category_id None: a part without category)."""

    id: int
    transaction_id: int
    category_id: Optional[int]
    amount: float
    memo: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class TransactionSplitsUpdate(BaseModel):
    """Body of PUT /transactions/{id}/splits: the full new list of parts (empty removes the split)."""

    splits: list[TransactionSplitCreate]


class ImportLineEdit(BaseModel):
    """Correction typed in the import preview for one line, by its position.

    Only the fields actually sent are applied: category_id null means "sans categorie",
    an absent category_id keeps the automatic category. Same for memo. transfer_account_id
    makes the line a transfer to that account (linked or pending) and wins over category_id.
    """

    position: int
    category_id: Optional[int] = None
    transfer_account_id: Optional[int] = None
    memo: Optional[str] = Field(default=None, max_length=1000)


class ImportCommitRequest(BaseModel):
    """Commit of an analyzed file; include_lines = preview positions of probable duplicates to
    import anyway, edits = category and memo corrections typed in the preview."""

    token: str
    include_lines: list[int] = []
    edits: list[ImportLineEdit] = []


class MoneyImportAvailability(BaseModel):
    """Whether the database is empty enough for the Money import (no account, no transaction), and whether Java is here to read the file.

    running: a Money import is under way (available is then false, the database not being read).
    """

    available: bool
    java: bool
    running: bool = False


class MoneyImportBalance(BaseModel):
    """The balance of one imported account, to compare with Money."""

    name: str
    balance: float
    is_closed: bool


class MoneyImportReason(BaseModel):
    """How many rows were left out for one reason."""

    reason: str
    count: int


class MoneyImportRows(BaseModel):
    """Fate of the rows of the Money file: read = imported + merged + set_aside."""

    read: int
    imported: int
    merged: int
    set_aside: int
    reasons: list[MoneyImportReason]


class MoneyImportIssue(BaseModel):
    """Something the import had to decide about the securities, for the user to check."""

    account: str
    date: Optional[date]
    security: Optional[str]
    message: str


class MoneyImportCheck(BaseModel):
    """Figures of one securities account: imported, and recomputed from Money apart from the import.

    status partial: cash and units agree, the value could not be compared (no recent price in Money).
    """

    account: str
    cash: Decimal
    cash_money: Decimal
    total: Decimal
    total_money: Optional[Decimal]
    ok: bool
    status: Literal["same", "partial", "different"]
    differences: list[str]


class MoneyImportPortfolio(BaseModel):
    """Securities of a Money import; status: none (no such account), absent (older export) or included."""

    status: Literal["none", "absent", "included"]
    accounts: int
    instruments: int
    operations: int
    incomes: int
    prices: int
    prices_aside: list[MoneyImportReason]
    issues: list[MoneyImportIssue]
    issues_total: int
    checks: list[MoneyImportCheck]


class MoneyImportResult(BaseModel):
    """What a Money import created, with the balance of every account."""

    accounts: int
    categories: int
    transactions: int
    splits: int
    transfers_linked: int
    uncategorized: int
    skipped: int
    rows: MoneyImportRows
    portfolio: MoneyImportPortfolio
    backup: str | None = None
    balances: list[MoneyImportBalance]


class RuleCondition(BaseModel):
    field: Literal["payee", "memo", "raw_payee"]
    match_type: Literal["contient", "exact", "regex", "commence"]
    pattern: str

    @field_validator("pattern")
    @classmethod
    def _pattern_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("pattern must not be blank")
        return value


class RuleCreate(BaseModel):
    field: Literal["payee", "memo", "raw_payee"]
    match_type: Literal["contient", "exact", "regex", "commence"]
    pattern: str
    # Exactly one of category_id / transfer_account_id (checked by rules_service._validate).
    category_id: Optional[int] = None
    transfer_account_id: Optional[int] = None
    priority: int = 0
    scope_account_id: Optional[int] = None
    enabled: bool = True
    name: Optional[str] = None
    note: Optional[str] = None
    extra_conditions: list[RuleCondition] = []
    direction: Literal["any", "expense", "income"] = "any"
    amount_min: Optional[Money] = None
    amount_max: Optional[Money] = None
    # None: derived from `enabled`. Otherwise `enabled` is recomputed from it.
    status: Optional[Literal["active", "disabled", "proposed"]] = None


class RuleUpdate(RuleCreate):
    pass


class RuleRead(BaseModel):
    id: int
    field: str
    match_type: str
    pattern: str
    category_id: Optional[int]
    transfer_account_id: Optional[int]
    priority: int
    scope_account_id: Optional[int]
    enabled: bool
    name: Optional[str]
    note: Optional[str]
    extra_conditions: list[RuleCondition]
    direction: str
    amount_min: Optional[float]
    amount_max: Optional[float]
    status: str
    source: str
    created_at: Optional[datetime]
    # Why the rule is never applied (a regex too costly to evaluate), else None.
    problem: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class RuleReadWithCounts(RuleRead):
    # Only present when requested (GET /rules?with_counts=true).
    match_count: Optional[int] = None


class RuleApplyRequest(BaseModel):
    include_categorized: bool = False


class TransferLinkRequest(BaseModel):
    transaction_id: int
    linked_transaction_id: int


class TransferDismissRequest(BaseModel):
    """Body of POST /transfers/dismiss: a probable pair that is not a transfer."""

    transaction_id: int
    other_transaction_id: int


class TransferUnlinkRequest(BaseModel):
    transaction_id: int


class TransferAssignRequest(BaseModel):
    """Body of POST /transfers/assign: make a transaction a transfer to an account."""

    transaction_id: int
    target_account_id: int
    create_mirror: bool = False


class TransferAssignRead(BaseModel):
    """Result of POST /transfers/assign: the state reached and the other side, if any."""

    state: str  # linked | pending | mirror_created
    linked_transaction_id: Optional[int]


class TransferSuggestionSide(BaseModel):
    """One side of a probable transfer pair (GET /transfers/suggestions)."""

    id: int
    account_id: int
    account_name: Optional[str] = None
    date: str
    amount: float
    payee: str


class TransferSuggestionRead(BaseModel):
    """A probable transfer pair: two operations of opposite amounts in two accounts, a few days apart."""

    transaction_a: TransferSuggestionSide
    transaction_b: TransferSuggestionSide
    date_diff_days: int


class ReportParams(BaseModel):
    period: str
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    scope: str = "all"
    scope_id: Optional[int] = None
    group_by: str
    exclude_transfers: bool = True


class PivotParams(BaseModel):
    period: Period = "year"
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    account_ids: Optional[list[int]] = None
    person_ids: Optional[list[int]] = None
    # Account filters by kind: they intersect with account_ids and person_ids. Types are the
    # free text of accounts.type, compared without case; None means no filter, as above.
    account_types: Optional[list[str]] = None
    availabilities: Optional[list[AvailabilityFilter]] = None
    category_ids: Optional[list[int]] = None
    exclude_category_ids: Optional[list[int]] = None
    direction: Literal["all", "expense", "income"] = "all"
    text: Optional[str] = None
    amount_min: Optional[Money] = None
    amount_max: Optional[Money] = None
    exclude_transfers: bool = True
    include_closed_accounts: bool = True
    rows: Literal[
        "category_tree", "category", "subcategory", "report_group", "account", "person",
        "account_type", "availability", "payee",
    ] = "category_tree"
    columns: Literal[
        "none", "month", "quarter", "year", "account", "person", "account_type", "availability"
    ] = "month"
    compare: Literal["none", "previous_period", "previous_year"] = "none"
    # Level 0 rows weighing less than this share (in %) of their section total are folded
    # into one "Petite somme" row, smallest first, while that row stays under the same
    # share; 0 disables folding.
    small_threshold_pct: float = Field(1.0, ge=0, le=100)
    # Adds two computed rows, gains and losses of securities, from the prices (portfolio_gains).
    # Off by default so that saved reports and dashboard blocks stay as they were.
    include_securities_gains: bool = False
    # Adds the capital part of the loan payments made from the report's accounts (loan_capital,
    # I-252); interest and insurance then follow the paying account. Off by default so that saved
    # reports and dashboard blocks stay as they were; no effect when transfers are kept.
    include_loan_principal: bool = False


class ReportRow(BaseModel):
    label: str
    total: float
    count: int


class ReportResult(BaseModel):
    rows: list[ReportRow]
    total: float
    # Amounts are never converted: one currency per report, the ones left out are named.
    currency: str
    other_currencies: list[str]


class SavedReportCreate(BaseModel):
    name: str
    config: ReportParams
    is_favorite: bool = True


class SavedReportUpdate(BaseModel):
    name: str
    config: ReportParams
    is_favorite: bool = True


class SavedReportRead(BaseModel):
    id: int
    name: str
    config: ReportParams
    is_favorite: bool
    sort_order: int


class SavedPivotCreate(BaseModel):
    name: str
    config: PivotParams


class SavedPivotRead(BaseModel):
    id: int
    name: str
    config: PivotParams
    engine: str
    sort_order: int
    # True when at least one dashboard block draws this report.
    on_dashboard: bool = False


class DashboardBlockCreate(BaseModel):
    """A new dashboard block. Exactly one source: builtin_key, saved_report_id or report
    (a report to create together with the block)."""

    builtin_key: Optional[str] = None
    saved_report_id: Optional[int] = None
    report: Optional[SavedPivotCreate] = None
    display: Optional[str] = None
    width: Optional[str] = None
    title: Optional[str] = None
    options: dict = Field(default_factory=dict)
    # Rank to insert at (0 = first); None appends at the end.
    position: Optional[int] = None


class DashboardBlockUpdate(BaseModel):
    """Changes to a block; a field left out is kept. An empty title resets it."""

    width: Optional[str] = None
    display: Optional[str] = None
    title: Optional[str] = None
    options: Optional[dict] = None
    position: Optional[int] = None


class DashboardOrder(BaseModel):
    block_ids: list[int]


class SankeyRequest(BaseModel):
    params: PivotParams
    direction: Literal["expense", "income", "flow"] = "expense"
    depth: Literal[1, 2] = 2


class PivotCellRequest(BaseModel):
    params: PivotParams
    row_key: Optional[str] = None
    column_key: Optional[str] = None
    # "income" or "expense" restricts the drill-down to one section; None means both.
    section: Optional[Literal["income", "expense"]] = None


class SettingRead(BaseModel):
    key: str
    value: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class SettingUpdate(BaseModel):
    value: str


class BackupLabelWrite(BaseModel):
    """Name to give a backup; cleaned for a file name by the service, empty means no name."""

    label: str = ""


class BackupCreateRead(BaseModel):
    filename: str
    created_at: str
    label: str | None = None


class BackupListItem(BaseModel):
    filename: str
    label: str | None = None
    created_at: str
    size_bytes: int


class BackupPruneWrite(BaseModel):
    """How many automatic backups to keep (the newest ones); dry_run only counts what would go."""

    keep: int = Field(ge=1, le=1000)
    dry_run: bool = False


class BackupPruneRead(BaseModel):
    """Result of a cleanup: automatic backups kept, file names removed (or to remove) and their size."""

    kept: int
    deleted: list[str]
    deleted_bytes: int


class RestoreResult(BaseModel):
    """Answer of a restore: the file restored, the safety backup taken first, and how NovaCompte restarts.

    The data is read again by a new server process only. Under the launcher it restarts by
    itself once the answer is sent (restart true, no message); under start.bat it stops and
    message (French) says to relaunch it.
    """

    restored_from: str
    safety_backup: str
    restart_required: bool = True
    restart: bool = True
    message: Optional[str] = None


class SuggestionAcceptRequest(BaseModel):
    category_id: Optional[int] = None


class PayeeRenamePreviewRequest(BaseModel):
    """Payee names to rename or merge (POST /payees/rename-preview)."""

    from_names: list[str]


class PayeeRenameRequest(PayeeRenamePreviewRequest):
    """Payee names to rename and the target name (POST /payees/rename); several names merge into one."""

    to_name: str


class SecurityStatusRead(BaseModel):
    """Lock state; idle_minutes is only given to a browser holding a valid session.

    The data folder details are only sent to the computer running NovaCompte: in state
    choose_folder default_data_dir and legacy_data (legacy_path when it is true, the full path
    of the code folder whose data can be moved), in state data_dir_missing data_dir (the
    absent folder). In server mode, state setup, setup_token_required is true: the first run needs
    the one-time token shown in the server log; server_mode is true in every state of the server
    mode. The route leaves the fields that do not apply out of the answer.
    On this computer only, outside server mode: folder_count (the number of listed account
    folders) in every state, and folder_id / folder_name (the listed folder in use) when it is
    listed, and language, the one chosen on this computer ("fr" or "en"), when there is one.
    backup_warning (French) is given to a browser with a session when the startup
    backup could not be written.
    """

    status: Literal[
        "choose_folder", "data_dir_missing", "setup", "convert", "locked", "unlocked", "keyfile_missing", "database_missing"
    ]
    idle_minutes: Optional[int] = None
    backup_warning: str | None = None
    folder_id: Optional[str] = None
    folder_name: Optional[str] = None
    folder_count: Optional[int] = None
    default_data_dir: Optional[str] = None
    legacy_data: Optional[bool] = None
    legacy_path: Optional[str] = None
    data_dir: Optional[str] = None
    setup_token_required: Optional[bool] = None
    server_mode: Optional[bool] = None
    language: Optional[str] = None


class DataDirRequest(BaseModel):
    """Data folder chosen at first launch (POST /security/data-dir).

    migrate_legacy moves data/, backups/ and imports/ of the code folder there (ignored when
    the folder already holds a database); confirm_network accepts a network folder after the warning.
    """

    path: str
    migrate_legacy: bool = False
    confirm_network: bool = False


class FolderPickRequest(BaseModel):
    """Ask the server to open the Windows folder dialog (POST /security/pick-folder), starting at initial."""

    initial: Optional[str] = Field(default=None, max_length=4096)


class FolderPickRead(BaseModel):
    """The folder the user picked in the dialog, or None when the dialog was cancelled."""

    path: Optional[str] = None


class DataDirResult(BaseModel):
    """Answer of a data folder change: the server restarts (launcher) or stops, message telling to relaunch it.

    notice (French, optional) tells what was not done: the move skipped because the chosen
    folder already holds a base, or originals that could not be deleted from the code folder;
    after a move it also lists the files in clear that the new folder holds (Money extraction,
    bank statements, plaintext backups), which the user may delete once the base is checked.
    old_root is the folder the data was moved away from (a move from Options only): it is kept
    and can be deleted on request. folder_id and folder_name name the folder that opens at the
    restart (the routes of /security/folders only).
    """

    restart: bool = True
    message: Optional[str] = None
    notice: Optional[str] = None
    old_root: Optional[str] = None
    folder_id: Optional[str] = None
    folder_name: Optional[str] = None


class FolderRead(BaseModel):
    """One listed account folder with its state on disk; current is true for the folder in use."""

    id: str
    name: str
    path: str
    last_opened: Optional[str] = None
    exists: bool
    has_database: bool
    current: bool


class FoldersRead(BaseModel):
    """The listed account folders, most recently opened first (GET /security/folders).

    new_folder_base is the default data folder path: the page proposes "<new_folder_base> - <name>"
    for a new folder. Another device of the network gets an empty list and no base.
    """

    folders: list[FolderRead]
    new_folder_base: Optional[str] = None


class FolderCreateRequest(BaseModel):
    """Create a new folder (mode "new", name required) or list an existing one (mode "existing", name optional).

    confirm_network accepts a folder on a network share after the warning.
    """

    mode: Literal["new", "existing"]
    path: str
    name: Optional[str] = None
    confirm_network: bool = False


class FolderOpenRequest(BaseModel):
    """Open a listed folder (POST /security/folders/open); the id is in the body because the guard knows exact paths only."""

    id: str


class FolderUpdateRequest(BaseModel):
    """Rename and/or relocate a listed folder (PATCH /security/folders/{id}); at least one field is required.

    path points a folder whose disk is missing at the place where its data now are.
    """

    name: Optional[str] = None
    path: Optional[str] = None

    @model_validator(mode="after")
    def _needs_a_field(self) -> "FolderUpdateRequest":
        """Refuse (422) a request that changes nothing."""
        if self.name is None and self.path is None:
            raise ValueError("Indiquez un nouveau nom ou un nouveau chemin.")
        return self


class FolderContentsRead(BaseModel):
    """What deleting a listed folder for good would erase (GET /security/folders/{id}/contents).

    database and keyfile tell whether the base and its key file are there; backups, imports and
    logs count the files of those folders. foreign lists what is not NovaCompte's own (the
    deletion is then refused), network is true for a folder on a network share (a trash of the
    file server may keep a copy), others names the other listed folders, which are not touched.
    confirmation tells the dialog what the deletion asks for: "open" (the open folder: its
    password, then a restart), "password" (another folder: its own password, checked against
    its own key file), "name" (another folder never initialised, with neither key file nor base:
    the name alone) or "impossible" (another folder whose password cannot be checked: key file
    missing beside a base, or unreadable); refusal then carries the French reason.
    """

    name: str
    path: str
    database: bool
    keyfile: bool
    backups: int
    imports: int
    logs: int
    foreign: list[str]
    network: bool
    others: list[str]
    confirmation: Literal["open", "password", "name", "impossible"]
    refusal: Optional[str] = None


class FolderDeleteForeverRequest(BaseModel):
    """Confirm the deletion for good of a listed folder: its name typed again (exact) and that folder's own password.

    The password is ignored for a folder never initialised (no key file, no base); it defaults to
    empty so that the page may leave it out then.
    """

    name: str
    password: str = ""


class DataDirMoveRequest(BaseModel):
    """Move of the data folder from Options (POST /security/data-dir/move); confirm_network accepts a network folder."""

    path: str
    confirm_network: bool = False


class DataDirInfo(BaseModel):
    """The data folder in use and, after a move, the previous one that can still be deleted (None when none)."""

    data_dir: str
    previous_data_dir: Optional[str] = None


class DataDirDeleteRequest(BaseModel):
    """Deletion of the old data folder (POST /security/data-dir/delete-old): only the remembered previous one is accepted."""

    path: str


class DataDirDeleteResult(BaseModel):
    """Answer of the deletion of the old data folder."""

    deleted: bool = True


class McpTokenRead(BaseModel):
    """A freshly created MCP access token: the only time it is ever returned."""

    token: str


McpClient = Literal["claude_code", "claude_desktop", "other_assistant"]
"""Names of the MCP clients that have a token (backend.security.mcp_token.MCP_CLIENTS)."""


class McpTokenRequest(BaseModel):
    """Which client the token is for (POST /security/mcp-token); the other clients' tokens are kept."""

    client: McpClient = "claude_desktop"


class PasswordRequest(BaseModel):
    """A password typed by the user (never logged, never echoed)."""

    password: str


class SetupRead(BaseModel):
    """Answer of the first-launch setup: the recovery key (shown once), the plaintext copies left in backups, and
    the name of the key file found next to a converted plaintext database and kept aside (null when there was none)."""

    recovery_key: str
    plaintext_backups: list[str]
    previous_keyfile: str | None = None


class RecoverRequest(BaseModel):
    """Recovery key typed by the user and the new password that replaces the forgotten one (never logged)."""

    recovery_key: str
    new_password: str


class PasswordChangeRequest(BaseModel):
    """Current and new password of the password change (never logged, never echoed)."""

    current_password: str
    new_password: str


class IdleSettingsRequest(BaseModel):
    """Idle lock delay in minutes (5 to 120)."""

    idle_minutes: int = Field(ge=MIN_IDLE_MINUTES, le=MAX_IDLE_MINUTES)


class IdleSettingsRead(BaseModel):
    """The idle lock delay now in force, in minutes."""

    idle_minutes: int


class PlaintextBackupsRead(BaseModel):
    """Copies still in clear: backup file names, then "imports/..." statement copies."""

    filenames: list[str]


class PurgePlaintextRequest(BaseModel):
    """Names, as listed, of the copies in clear to delete."""

    filenames: list[str]


class PurgePlaintextRead(BaseModel):
    """File names of the plaintext backups that were deleted."""

    deleted: list[str]


class WatchlistAdd(BaseModel):
    """A security to follow in the Bourse tab, as chosen in the search results (POST /market/watchlist)."""
    symbol: str = Field(min_length=1, max_length=40)
    name: str = Field(default="", max_length=200)
    quote_type: Optional[str] = None
    exchange: Optional[str] = None


class WatchlistOrder(BaseModel):
    """New order of the followed securities: every id, once (PUT /market/watchlist/order)."""
    item_ids: list[int]


class BankConfigWrite(BaseModel):
    """The Enable Banking application: its id and its private key in PEM (PUT /bank-sync/config)."""
    application_id: str = Field(max_length=100)
    private_key_pem: str = Field(max_length=20000)


class BankSessionStart(BaseModel):
    """A bank to connect and the return address to use, one of those registered (POST /bank-sync/sessions)."""
    bank: str = Field(min_length=1, max_length=200)
    country: str = Field(max_length=10)
    redirect_url: Optional[str] = Field(default=None, max_length=500)


class BankSessionComplete(BaseModel):
    """The address the bank sent the user back to, pasted as is (POST /bank-sync/sessions/complete)."""
    returned_url: str = Field(max_length=4000)


class BankLinkWrite(BaseModel):
    """The NovaCompte account a bank account feeds, or null for none (PUT /bank-sync/links/{id})."""
    account_id: Optional[int] = None


class BankFetch(BaseModel):
    """Optional start of the period to read at the bank (POST /bank-sync/links/{id}/fetch)."""
    date_from: Optional[date] = None


# Bounds far above any real holding: they keep absurd input (1e30) out of the exact arithmetic.
Amount = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000000"), decimal_places=10)]


Cents = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000000"), decimal_places=2)]


class InstrumentWrite(BaseModel):
    """A security to create or replace (POST and PUT /portfolio/instruments)."""
    name: str = Field(min_length=1, max_length=200)
    isin: Optional[str] = Field(default=None, max_length=30)
    # None: "autre" for a new security, unchanged for an existing one.
    kind: Optional[Literal["action", "etf", "fonds", "obligation", "fonds_euros", "autre"]] = None
    symbol: Optional[str] = Field(default=None, max_length=40)
    # None: False for a new security, unchanged for an existing one.
    quoted_in_percent: Optional[bool] = None


class InstrumentRead(BaseModel):
    id: int
    name: str
    isin: Optional[str]
    kind: str
    symbol: Optional[str]
    quoted_in_percent: bool = False

    model_config = ConfigDict(from_attributes=True)


class InstrumentOverviewRead(BaseModel):
    """A security with what uses it (GET /portfolio/instruments/overview), for the list of securities.

    accounts: names of the accounts whose journal or incomes name it; deletable is True when
    nothing uses it (no operation, no income), the only case the server accepts a deletion.
    """
    instrument: InstrumentRead
    accounts: list[str]
    operation_count: int
    income_count: int
    price_count: int
    deletable: bool


class InstrumentPriceRead(BaseModel):
    date: date
    price: Decimal
    source: str

    model_config = ConfigDict(from_attributes=True)


class PortfolioOperationWrite(BaseModel):
    """A line of the securities journal: buy, sell, or statement (units counted, optional cost)."""
    instrument_id: int
    date: date
    kind: Literal["buy", "sell", "statement"]
    quantity: Amount
    unit_price: Optional[Amount] = None
    fees: Cents = Decimal("0")
    cost: Optional[Cents] = None
    note: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def check_fields_of_kind(self):
        """A trade needs units and a price and has no cost; a statement only has units and a cost."""
        if self.kind == "statement":
            if self.unit_price is not None or self.fees:
                raise ValueError("Un relevé n'a ni cours ni frais.")
        elif not self.quantity or self.unit_price is None or self.cost is not None:
            raise ValueError("Un achat ou une vente demande un nombre de parts et un cours, sans coût.")
        return self


class PortfolioOperationRead(BaseModel):
    id: int
    account_id: int
    instrument_id: int
    date: date
    kind: str
    quantity: Decimal
    unit_price: Optional[Decimal]
    fees: Decimal
    cost: Optional[Decimal]
    note: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class StatementLine(BaseModel):
    """What a statement says of one security; None leaves the units, the price or the cost alone."""
    instrument_id: int
    quantity: Optional[Amount] = None
    price: Optional[Amount] = None
    cost: Optional[Cents] = None


class StatementWrite(BaseModel):
    """Statement of an account on one day (PUT /portfolio/accounts/{id}/statement)."""
    date: date
    lines: list[StatementLine]


class PricesWrite(BaseModel):
    """Prices of several securities on one day, by instrument id (PUT /portfolio/prices)."""
    date: date
    prices: dict[int, Amount]


class DatedPrice(BaseModel):
    """Price of one security on its own day."""
    instrument_id: int
    date: date
    price: Amount


class DatedPricesWrite(BaseModel):
    """Prices each with its own day (PUT /portfolio/prices/dated): the online prices kept by the user."""
    prices: list[DatedPrice] = Field(max_length=2000)
    source: Literal["manual", "yahoo"] = "manual"


class PortfolioLineRead(BaseModel):
    """One security held: priced is False when it counts at cost for want of any price."""
    instrument: InstrumentRead
    quantity: Decimal
    price: Optional[Decimal]
    price_date: Optional[date]
    priced: bool
    value: Decimal
    # None when the cost of the units is unknown (first statement without a cost).
    cost: Optional[Decimal]
    gain: Optional[Decimal]
    # Incomes and expenses in cash linked to the security (dividends, interest), in this account.
    income: Decimal = Decimal("0")
    # Gain on price plus income; None when the cost is unknown.
    plus_value: Optional[Decimal] = None
    # Fractions (0.15 = 15 %); None when unknown (see backend/services/portfolio_returns.py).
    rt_total: Optional[Decimal] = None
    rt_annual: Optional[Decimal] = None
    # Price change over week, weeks4, months3, ytd, year1, years3.
    periods: dict[str, Optional[Decimal]] = {}


class PortfolioTotalsRead(BaseModel):
    """Totals of the securities of an account, cash left out; partial when a cost is unknown."""
    invested: Decimal
    value: Decimal
    income: Decimal
    gain: Decimal
    plus_value: Optional[Decimal]
    # Securities sold in full: their income and result, kept in the totals; None when there is none.
    sold_income: Optional[Decimal] = None
    sold_gain: Optional[Decimal] = None
    sold_plus_value: Optional[Decimal] = None
    rt_total: Optional[Decimal]
    rt_annual: Optional[Decimal]
    periods: dict[str, Optional[Decimal]]
    partial: bool


class PortfolioKindGroupRead(BaseModel):
    """Subtotals of the securities of one kind held in an account (securities sold in full left out)."""
    kind: str
    totals: PortfolioTotalsRead


class PortfolioRead(BaseModel):
    account_id: int
    account_name: str
    as_of: Optional[date]
    lines: list[PortfolioLineRead]
    cash: Decimal
    total: Decimal
    totals: PortfolioTotalsRead
    # One entry per kind held, in the order of the screens: the "Grouper par type" option.
    groups: list[PortfolioKindGroupRead] = []


class PortfolioReturnsRowRead(BaseModel):
    """Returns of one open portfolio account, in the Rendements view of the Placements home."""
    account_id: int
    account_name: str
    totals: PortfolioTotalsRead


class PortfolioReturnsRead(BaseModel):
    """Returns of every open portfolio account, and of all of them together (not an average)."""
    accounts: list[PortfolioReturnsRowRead]
    totals: PortfolioTotalsRead


class HeldQuoteRead(BaseModel):
    """A security held in at least one account, with its latest price."""
    instrument: InstrumentRead
    price: Optional[Decimal]
    price_date: Optional[date]
    accounts: list[str]


class GainEventRead(BaseModel):
    """One change of value of a security in an account (GET /portfolio/gains), computed, never stored.

    effect is the gain (positive) or loss in euros; change_pct the change of price as a fraction,
    None without a previous price; unusual is True above 20 %. entered_price is True for a buy or
    a sale whose day also has an entered price, which values the day instead of the trade's price.
    held_effect, trade_effect and fees_effect add up to effect: the change of the units held
    before the day, the gap on the units traded (or what a statement adds or removes without
    money) and the fees.
    """
    date: date
    account_id: int
    account_name: str
    instrument: InstrumentRead
    cause: Literal["price", "buy", "sell", "statement"]
    operation_id: Optional[int]
    previous_price: Optional[Decimal]
    previous_price_date: Optional[date]
    price: Optional[Decimal]
    price_date: Optional[date]
    price_source: Optional[str]
    entered_price: bool
    quantity: Decimal
    effect: Decimal
    held_effect: Decimal
    trade_effect: Decimal
    fees_effect: Decimal
    change_pct: Optional[Decimal]
    unusual: bool


class OnlineQuoteRead(BaseModel):
    """A price read online for a security held, with its checks (POST /portfolio/online-quotes)."""
    instrument: InstrumentRead
    symbol: str
    price: Optional[Decimal]
    currency: Optional[str]
    date: Optional[date]
    last_price: Optional[Decimal]
    last_date: Optional[date]
    # Change since the last known price, in percent (5.00 = +5 %).
    change_pct: Optional[Decimal]
    # "noplace": held without a symbol, nothing was read (listed for the user to choose a place).
    status: Literal["ok", "check", "same", "error", "noplace"]
    reason: Optional[str]
    # A price read in another currency and converted to euros (price): the price read, its
    # currency and the rate used (euros per unit). None for a price read in euros.
    original_price: Optional[Decimal] = None
    original_currency: Optional[str] = None
    rate: Optional[Decimal] = None


class PortfolioAccountRead(BaseModel):
    """Summary of a portfolio account; last_date is the latest statement or price of what it holds."""
    account_id: int
    account_name: str
    is_closed: bool
    cash: Decimal
    total: Decimal
    instrument_count: int
    last_date: Optional[date]
    plus_value: Optional[Decimal] = None
    rt_total: Optional[Decimal] = None
    rt_annual: Optional[Decimal] = None


LoanKind = Literal["immobilier", "consommation", "vehicule", "autre"]


class LoanCreate(BaseModel):
    """Terms of a new loan. The business checks (signs, ranges) live in loans_service."""

    name: str
    institution: Optional[str] = None
    person_id: Optional[int] = None
    paying_account_id: Optional[int] = None
    kind: LoanKind
    principal: Decimal
    nominal_rate: Decimal
    apr: Optional[Decimal] = None
    first_due_date: date
    term_months: int
    # None = computed from principal, rate and term.
    installment: Optional[Decimal] = None
    insurance_monthly: Decimal = Decimal("0")
    share: Decimal = Decimal("1")
    # Both set = followed from mid-course, from a known balance.
    start_date: Optional[date] = None
    start_balance: Optional[Decimal] = None
    # None = same as the paying account, else False.
    tracked_separately: Optional[bool] = None
    notes: Optional[str] = None

    _validate_name = field_validator("name")(_check_name)


class LoanUpdate(BaseModel):
    """Changes to a loan: every field of LoanCreate is optional, only the ones sent apply.

    ``model_fields_set`` tells what was sent, so a missing ``installment`` (recompute it) is
    not confused with one explicitly kept.
    """

    name: Optional[str] = None
    institution: Optional[str] = None
    person_id: Optional[int] = None
    paying_account_id: Optional[int] = None
    kind: Optional[LoanKind] = None
    principal: Optional[Decimal] = None
    nominal_rate: Optional[Decimal] = None
    apr: Optional[Decimal] = None
    first_due_date: Optional[date] = None
    term_months: Optional[int] = None
    installment: Optional[Decimal] = None
    insurance_monthly: Optional[Decimal] = None
    share: Optional[Decimal] = None
    start_date: Optional[date] = None
    start_balance: Optional[Decimal] = None
    tracked_separately: Optional[bool] = None
    notes: Optional[str] = None

    _validate_name = field_validator("name")(_check_name)


class InstallmentInput(BaseModel):
    """One line of a bank amortization table, as sent by a client. ``payment`` excludes insurance."""

    due_date: date
    payment: Decimal
    principal: Decimal
    interest: Decimal
    insurance: Decimal = Decimal("0")
    remaining: Decimal


class LoanRead(BaseModel):
    """A loan as stored."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    paying_account_id: Optional[int]
    kind: str
    principal: Decimal
    nominal_rate: Decimal
    apr: Optional[Decimal]
    first_due_date: date
    term_months: int
    installment: Decimal
    insurance_monthly: Decimal
    share: Decimal
    start_date: Optional[date]
    start_balance: Optional[Decimal]
    schedule_source: str
    notes: Optional[str]
    # Last recalibration of a computed schedule, re-applied when the terms change.
    recalibrated_on: Optional[date] = None
    recalibrated_capital: Optional[Decimal] = None


class InstallmentRead(BaseModel):
    """One line of a loan schedule."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    number: int
    due_date: date
    payment: Decimal
    principal: Decimal
    interest: Decimal
    insurance: Decimal
    remaining: Decimal


class NextInstallmentRead(BaseModel):
    """The next installment to fall due, insurance included in the amount."""

    number: int
    due_date: date
    amount: Decimal


class LoanCheckRead(BaseModel):
    """One gap between the schedule and the payments (see loans_service.loan_checks).

    ``expected`` and ``actual`` are amounts, or dates for the ``date`` kind; typing them keeps
    the decimals as JSON text instead of letting them become floats.
    """

    kind: str
    installment_number: int
    due_date: date
    expected: Union[date, Decimal]
    actual: Optional[Union[date, Decimal]] = None
    transaction_id: Optional[int] = None


class LoanStatusRead(BaseModel):
    """Computed state of a loan (see loans_service.loan_status)."""

    loan_id: int
    account_id: int
    name: str
    kind: str
    share: Decimal
    remaining: Decimal
    remaining_share: Decimal
    principal: Decimal
    paid_ratio: Decimal
    interest_paid: Decimal
    interest_remaining: Decimal
    insurance_paid: Decimal
    total_cost: Decimal
    end_date: Optional[date]
    next_installment: Optional[NextInstallmentRead]
    installment_gap: Decimal
    checks: list[LoanCheckRead] = []
    elsewhere: list[int] = []
    unfound: list[int] = []


class LoanDetailRead(BaseModel):
    """A loan with its status and its full schedule."""

    loan: LoanRead
    status: LoanStatusRead
    installments: list[InstallmentRead]


class PaymentCandidateRead(BaseModel):
    """A bank debit that could be the payment of an installment."""

    transaction_id: int
    account_id: int
    date: date
    amount: float
    payee: Optional[str] = None


class InstallmentCandidatesRead(BaseModel):
    """A due installment without payment and the debits that could be it."""

    installment_number: int
    due_date: date
    expected: Decimal
    candidates: list[PaymentCandidateRead]


class LoanScheduleWrite(BaseModel):
    """A bank amortization table, either pasted as text or as lines (exactly one of them)."""

    text: Optional[str] = None
    rows: Optional[list[InstallmentInput]] = None


class LoanPaymentLink(BaseModel):
    """A bank operation and the installment it pays (explicit link)."""

    transaction_id: int
    installment_number: int


class LoanPaymentsWrite(BaseModel):
    """Bank operations to turn into payments of a loan.

    Either ``transaction_ids`` (paired with installments by their date), or the validated review
    of the "Rechercher les prélèvements" window: ``links``, ``outside`` (installments paid from
    an account NovaCompte does not know), ``unfound`` (installments whose statement is missing) and ``start_from`` (new first tracked installment).
    """

    transaction_ids: list[int] = []
    links: list[LoanPaymentLink] = []
    outside: list[int] = []
    unfound: list[int] = []
    start_from: Optional[int] = None


class LoanPaymentsRead(BaseModel):
    """Result of linking payments: how many, the outside ones, the start date now, the safety backup."""

    linked: int
    outside: int = 0
    unfound: int = 0
    start_date: Optional[date] = None
    backup: Optional[str] = None


class ReviewCandidateRead(BaseModel):
    """A bank operation that could pay an installment, and why it is doubtful (amount, date, payee)."""

    transaction_id: int
    account_id: int
    date: date
    amount: float
    payee: Optional[str] = None
    category_path: Optional[str] = None
    reasons: list[str] = []


class ReviewLinkedRead(BaseModel):
    """The operation that pays an installment already (bank operation, or the one that holds it: outside, unfound)."""

    transaction_id: int
    account_id: int
    date: date
    amount: float
    payee: Optional[str] = None


class ReviewItemRead(BaseModel):
    """One due installment in the payment review of a loan."""

    installment_number: int
    due_date: date
    expected: Decimal
    status: str
    candidates: list[ReviewCandidateRead]
    linked: Optional[ReviewLinkedRead] = None
    postponed_hint: bool = False


class ReviewShiftRead(BaseModel):
    """Installments in a row paid with the same delay: accepted together."""

    from_number: int
    to_number: int
    days: int
    transaction_ids: list[int]


class PaymentReviewRead(BaseModel):
    """Payment review of a loan, before and since the start of its tracking (loan_payments.review_payments)."""

    history_start: Optional[date] = None
    start_number: Optional[int] = None
    past: list[ReviewItemRead]
    current: list[ReviewItemRead]
    shifts: list[ReviewShiftRead]


class LoanRecalibrateWrite(BaseModel):
    """The bank's remaining capital at a date."""

    date: date
    remaining: Decimal


class LoanRecalibrateRead(BaseModel):
    """Result of a recalibration."""

    difference: Decimal
    adjustment_id: Optional[int] = None
    installments_recomputed: int


class LoanInstallmentHelperRead(BaseModel):
    """The computed monthly installment (insurance excluded)."""

    installment: Decimal


SubscriptionRhythm = Literal["weekly", "monthly", "bimonthly", "quarterly", "semiannual", "yearly"]
# subscription, bill, insurance, loan, other, or a kind named by the user (subscriptions_service checks it).
SubscriptionKind = Annotated[str, Field(max_length=200)]


class SubscriptionDecision(BaseModel):
    """Follow or dismiss a regular payment: a proposal (key and amount, with the transaction_id of one of its payments
    when another has the same ones) or an expense added by hand (transaction_id alone)."""

    model_config = ConfigDict(extra="forbid")

    rhythm: SubscriptionRhythm
    status: Literal["active", "dismissed"]
    key: Optional[str] = Field(default=None, max_length=200)
    amount: Optional[float] = Field(default=None, gt=0, le=MAX_MONEY, allow_inf_nan=False)
    transaction_id: Optional[int] = None
    name: Optional[str] = Field(default=None, max_length=200)
    kind: Optional[SubscriptionKind] = None
    note: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionDecisions(BaseModel):
    """Several decisions at once, all or nothing (POST /subscriptions)."""

    decisions: list[SubscriptionDecision] = Field(min_length=1, max_length=500)


class SubscriptionLinks(BaseModel):
    """Operations to attach to a followed payment, or to take out of it (POST /subscriptions/{id}/links)."""

    model_config = ConfigDict(extra="forbid")

    transaction_ids: list[int] = Field(min_length=1, max_length=500)
    attached: bool


class SubscriptionUpdate(BaseModel):
    """Change of a followed payment; only the fields sent apply (PATCH /subscriptions/{id})."""

    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, max_length=200)
    kind: Optional[SubscriptionKind] = None
    rhythm: Optional[SubscriptionRhythm] = None
    note: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[Literal["active", "ended", "dismissed"]] = None
    ended_on: Optional[date] = None
    seen: bool = False
