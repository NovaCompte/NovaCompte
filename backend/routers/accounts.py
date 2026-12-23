"""REST routes for accounts (/accounts): CRUD, balance, the paginated transaction list and bank reconciliation."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Response
from sqlmodel import Session

from backend.database import get_db_session
from backend.models import Account
from backend.schemas import (
    AccountBalanceRead,
    AccountCreate,
    AccountFreshnessRead,
    AccountRead,
    AccountUncategorizedCountRead,
    AccountUpdate,
    ReconcileFinishRead,
    ReconcileFinishRequest,
    ReconcileStateRead,
    TransactionRead,
)
from backend.services import accounts_service, reconciliation, transactions_service, uncategorized

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountRead])
def list_accounts(session: Session = Depends(get_db_session)) -> list[Account]:
    return accounts_service.list_accounts(session)


@router.get("/balances", response_model=list[AccountBalanceRead])
def list_account_balances(session: Session = Depends(get_db_session)) -> list[dict]:
    """Current balance of every account (closed ones included), in a single query."""
    return [{"account_id": account_id, "balance": balance} for account_id, balance in accounts_service.list_balances(session).items()]


@router.get("/freshness", response_model=list[AccountFreshnessRead])
def list_account_freshness(session: Session = Depends(get_db_session)) -> list[dict]:
    """Date of the last operation (up to today) and of the last import of every account."""
    return accounts_service.list_freshness(session)


@router.get("/uncategorized-counts",response_model=list[AccountUncategorizedCountRead])
def list_uncategorized_counts(session: Session = Depends(get_db_session)) -> list[dict]:
    """Uncategorized transactions per account (every account, 0 included) with its exclusion flag."""
    return uncategorized.account_counts(session)


@router.post("", response_model=AccountRead, status_code=201)
def create_account(payload: AccountCreate, session: Session = Depends(get_db_session)) -> Account:
    return accounts_service.create_account(session, payload)


@router.put("/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int, payload: AccountUpdate, session: Session = Depends(get_db_session)
) -> Account:
    return accounts_service.update_account(session, account_id, payload)


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: int, session: Session = Depends(get_db_session)) -> None:
    accounts_service.delete_account(session, account_id)


@router.get("/{account_id}/balance", response_model=AccountBalanceRead)
def get_account_balance(account_id: int, session: Session = Depends(get_db_session)) -> dict:
    """Current balance of the account (opening balance plus all its transactions)."""
    balance = accounts_service.get_account_balance(session, account_id)
    return {"account_id": account_id, "balance": balance}


@router.get("/{account_id}/transactions", response_model=list[TransactionRead])
def list_account_transactions(
    account_id: int,
    response: Response,
    category_id: int | None = None,
    uncategorized_only: bool = False,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    sort: Literal["date", "payee", "amount", "category"] = "date",
    order: Literal["asc", "desc"] = "desc",
    import_batch_id: int | None = None,
    flagged_only: bool = False,
    pending_only: bool = False,
    session: Session = Depends(get_db_session),
) -> list[TransactionRead]:
    """Transactions of an account, filtered, sorted and paginated.

    uncategorized_only keeps the transactions without category that are neither split nor
    transfers. import_batch_id keeps the lines of one import, flagged_only the lines marked "!",
    pending_only the transfers waiting for their other side. sort/order choose the column (date by default, newest first). Each row carries
    running_balance, the account balance right after it. The total number of matches, before
    limit/offset, is returned in the X-Total-Count header.
    """
    transactions, total = transactions_service.list_account_transactions(
        session, account_id, category_id, q, date_from, date_to, limit, offset,
        uncategorized_only=uncategorized_only, sort=sort, order=order, import_batch_id=import_batch_id,
        flagged_only=flagged_only, pending_only=pending_only,
    )
    response.headers["X-Total-Count"] = str(total)
    balances = transactions_service.running_balances(session, account_id, [t.id for t in transactions])
    return transactions_service.to_read_models(session, transactions, balances)


@router.get("/{account_id}/reconcile", response_model=ReconcileStateRead)
def get_reconcile_state(
    account_id: int, statement_date: date, session: Session = Depends(get_db_session)
) -> dict:
    """Reconciliation state of an account for a statement date (pending transactions up to that date)."""
    return reconciliation.reconcile_state(session, account_id, statement_date)


@router.post("/{account_id}/reconcile", response_model=ReconcileFinishRead)
def finish_reconcile(
    account_id: int,
    payload: ReconcileFinishRequest,
    session: Session = Depends(get_db_session),
) -> dict:
    """Mark the selected transactions reconciled when they match the statement balance (within half a cent)."""
    return reconciliation.finish_reconciliation(
        session,
        account_id,
        payload.statement_date,
        payload.statement_balance,
        payload.transaction_ids,
    )
