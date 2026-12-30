"""Data for the Summary tab: balances, 12-month history, top categories and to-do counters."""

from calendar import monthrange
from datetime import date

from sqlmodel import Session, select

from backend.models import Account, Person, Transaction
from backend.services.balances import compute_all_balances
from backend.services.card_checks import positive_cards
from backend.services.currencies import MAIN_CURRENCY, account_currency, leading_currency
from backend.services import subscriptions_service, uncategorized
from backend.services.loans_service import share_by_account, sync_once_a_day
from backend.services.net_worth import net_worth_series
from backend.services.reporting import top_expense_categories
from backend.services.transfer_matcher import suggest_heuristic_transfers


def _last_day_of_month(year: int, month: int) -> date:
    """Last day of the given month as a date."""
    return date(year, month, monthrange(year, month)[1])


def _twelve_month_ends(today: date) -> list[date]:
    """Month-end dates of the 12 months ending with the current one, oldest first."""
    ends = []
    year, month = today.year, today.month
    for _ in range(12):
        ends.append(_last_day_of_month(year, month))
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    ends.reverse()
    return ends


def build_summary(session: Session) -> dict:
    """Build the Summary tab payload over the user's own open accounts.

    Accounts flagged tracked_separately (joint account, a child's account) are left out of
    every figure except uncategorized_count: they are followed but are not the user's money.

    Balances are those of today: an operation dated in the future does not weigh yet.
    total_net_worth, balance_history and top_categories only add accounts in one currency,
    named in "currency": euros, or the currency of most accounts when none is in euros. The
    others are never converted nor mixed in: other_currency_totals gives one subtotal each
    ({currency, total}). A by_account or by_person row that is not in euros carries a
    "currency" key.

    Returns total_net_worth, other_currency_totals, by_person, by_account (account_id,
    account_name, account_type, balance), balance_history (net worth at each of the last 12 month ends, from
    net_worth_series: accounts closed since still count in the months they were used),
    top_categories (5 largest expenses of the current month on the accounts in that currency:
    expense lines only, so a salary never tops the list; transfers excluded), uncategorized_count (transfers and accounts flagged exclude_from_uncategorized
    left out), transfer_suggestions_count and
    pending_transfers_count (transfers still waiting for their other side), positive_cards (card accounts above
    zero after their settlement, see card_checks), subscriptions (alerts of the
    followed payments, and number of regular payments to review).

    The loans' generated operations are brought up to date first (once a day), so an
    installment due since the last visit already weighs on the balances.
    """
    sync_once_a_day(session)
    accounts = session.exec(
        select(Account).where(Account.is_closed.is_(False), Account.tracked_separately.is_(False))
    ).all()
    persons_by_id = {p.id: p for p in session.exec(select(Person)).all()}

    today = date.today()
    all_balances = compute_all_balances(session, today)
    account_balances = {account.id: all_balances[account.id] for account in accounts}
    # A loan taken for a share only weighs that share in net-worth figures; by_account keeps the full balance.
    shares = share_by_account(session)
    weighted_balances = {
        account_id: balance * shares.get(account_id, 1.0) for account_id, balance in account_balances.items()
    }
    main_currency = leading_currency(accounts)
    totals_by_currency: dict[str, float] = {main_currency: 0.0}
    balances_by_person: dict[tuple[str, str], float] = {}
    for account in accounts:
        person_name = (
            persons_by_id[account.person_id].name if account.person_id in persons_by_id else "(sans personne)"
        )
        currency = account_currency(account)
        totals_by_currency[currency] = totals_by_currency.get(currency, 0.0) + weighted_balances[account.id]
        key = (person_name, currency)
        balances_by_person[key] = balances_by_person.get(key, 0.0) + weighted_balances[account.id]
    total_net_worth = totals_by_currency.pop(main_currency)

    def currency_key(currency: str) -> dict:
        """The "currency" entry of a row, only when it is not the euro (what the screen assumes)."""
        return {} if currency == MAIN_CURRENCY else {"currency": currency}

    by_account = [
        {
            "account_id": account.id,
            "account_name": account.name,
            # Raw type (courant, epargne, PEA...): the "Par compte" block shows it and sorts on it.
            "account_type": account.type,
            "balance": account_balances[account.id],
            **currency_key(account_currency(account)),
        }
        for account in accounts
    ]
    by_person = [
        {"person_name": name, "total_balance": total, **currency_key(currency)}
        for (name, currency), total in balances_by_person.items()
    ]

    # Same rule as the Etats net worth view: a closed account keeps its past (its money did not
    # appear out of nowhere in the others), an account weighs nothing before its opening date.
    month_ends = _twelve_month_ends(date.today())
    points = net_worth_series(session, month_ends[0], month_ends[-1], "total")["points"]
    balance_history = [{"month": point["date"][:7], "balance": point["total"]} for point in points]

    top_categories = top_expense_categories(
        session,
        today.replace(day=1),
        today,
        [account.id for account in accounts if account_currency(account) == main_currency],
    )

    # A transfer has no category by design (linked or pending), so it is never "uncategorized".
    uncategorized_count = uncategorized.counted_total(session)
    pending_transfers_count = len(
        session.exec(select(Transaction).where(*uncategorized.pending_transfer_conditions())).all()
    )
    transfer_suggestions_count = len(suggest_heuristic_transfers(session))

    return {
        "currency": main_currency,
        "total_net_worth": total_net_worth,
        "other_currency_totals": [
            {"currency": currency, "total": total} for currency, total in sorted(totals_by_currency.items())
        ],
        "by_person": by_person,
        "by_account": by_account,
        "balance_history": balance_history,
        "top_categories": top_categories,
        "uncategorized_count": uncategorized_count,
        "transfer_suggestions_count": transfer_suggestions_count,
        "pending_transfers_count": pending_transfers_count,
        "positive_cards": positive_cards(session, today, all_balances),
        "subscriptions": subscriptions_service.dashboard_alerts(session),
    }
