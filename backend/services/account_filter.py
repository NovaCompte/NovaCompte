"""Choice of accounts by type and availability, the same in the pivot report and in the net worth view."""

from collections.abc import Collection, Iterable
from typing import Optional

from backend.models import Account
from backend.services.account_types import normalize_type

NO_AVAILABILITY = "none"
"""Value of the availability filter, and key suffix, of an account without availability."""


def account_type_key(account: Account) -> str:
    """Type of an account as compared by the reports: trimmed, without case."""
    return normalize_type(account.type)


def availability_key(account: Account) -> str:
    """Availability of an account, NO_AVAILABILITY when it is not filled in."""
    return account.availability or NO_AVAILABILITY


def of_kind(
    accounts: Iterable[Account],
    account_types: Optional[Collection[str]] = None,
    availabilities: Optional[Collection[str]] = None,
) -> list[Account]:
    """The accounts of one of these types and one of these availabilities; None asks for any.

    Compared in Python: SQLite lower() only folds ASCII, and there are few accounts.
    """
    types = None if account_types is None else {normalize_type(value) for value in account_types}
    return [
        account for account in accounts
        if (types is None or account_type_key(account) in types)
        and (availabilities is None or availability_key(account) in availabilities)
    ]
