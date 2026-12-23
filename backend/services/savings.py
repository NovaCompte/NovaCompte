"""Savings broken down by availability (how fast the money can be used)."""

from datetime import date

from sqlmodel import Session, select

from backend.models import Account
from backend.services.balances import compute_all_balances
from backend.services.currencies import MAIN_CURRENCY, account_currency, leading_currency

AVAILABILITY_GROUPS = ("immediate", "locked", "invested", "daily")


def available_savings(session: Session) -> dict:
    """Total and accounts per availability group (immediate, locked, invested, daily).

    Only the user's own open accounts are counted: accounts flagged tracked_separately (joint
    account, a child's account) are not the user's savings. Accounts with no availability set are listed in
    unspecified_accounts, without balance, so the user can fill the field.

    Balances are those of today, like the net worth (an operation dated later does not count
    yet). A group total only adds accounts in one currency (euros, see
    currencies.leading_currency; a "currency" key names it when it is not the euro): an
    account in another currency carries a "currency" key and goes to the group's other_totals
    ({currency: total}).
    """
    accounts = session.exec(
        select(Account)
        .where(Account.is_closed.is_(False), Account.tracked_separately.is_(False))
        .order_by(Account.sort_order, Account.id)
    ).all()

    main_currency = leading_currency(accounts)
    balances = compute_all_balances(session, date.today())
    raw_totals = {group: 0.0 for group in AVAILABILITY_GROUPS}
    other_totals: dict[str, dict[str, float]] = {group: {} for group in AVAILABILITY_GROUPS}
    entries: dict[str, list[dict]] = {group: [] for group in AVAILABILITY_GROUPS}
    unspecified_accounts: list[dict] = []

    for account in accounts:
        if account.availability == "debt":
            # A loan is not savings, and its availability is filled in: neither a group nor "unspecified".
            continue
        if account.availability not in AVAILABILITY_GROUPS:
            unspecified_accounts.append(
                {"id": account.id, "name": account.name, "type": account.type}
            )
            continue
        balance = balances[account.id]
        entry = {"id": account.id, "name": account.name, "balance": round(balance, 2)}
        currency = account_currency(account)
        if currency == main_currency:
            raw_totals[account.availability] += balance
        else:
            entry["currency"] = currency
            others = other_totals[account.availability]
            others[currency] = others.get(currency, 0.0) + balance
        entries[account.availability].append(entry)

    result: dict = {
        group: {"total": round(raw_totals[group], 2), "accounts": entries[group]}
        for group in AVAILABILITY_GROUPS
    }
    for group, others in other_totals.items():
        if others:
            result[group]["other_totals"] = {code: round(total, 2) for code, total in sorted(others.items())}
    if main_currency != MAIN_CURRENCY:
        result["currency"] = main_currency
    result["unspecified_accounts"] = unspecified_accounts
    return result
