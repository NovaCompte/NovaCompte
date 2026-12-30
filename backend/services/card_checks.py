"""What can go wrong on the account of a deferred debit card, seen from its figures.

The mistakes (opening balance forgotten, settlement counted twice, purchases read as incomes) come
from the way each bank writes its statements, which NovaCompte cannot know in advance. They leave two
traces that depend on no bank: a card that owes money to nobody, and a statement full of incomes.
"""

from datetime import date

from sqlmodel import Session, select

from backend.models import Account, Setting, Transaction
from backend.services.account_types import is_card
from backend.services.balances import compute_all_balances

# Setting that lists the card accounts whose positive balance is normal (a prepaid card), as ids
# separated by commas. Written by the dashboard ("C'est normal").
ACCEPTED_KEY = "ui.positive_cards_accepted"
_CENT = 0.005


def _accepted_ids(session: Session) -> set[int]:
    """Ids of the cards the user declared normal; an unreadable entry is ignored."""
    setting = session.get(Setting, ACCEPTED_KEY)
    return {int(part) for part in (setting.value if setting else "").split(",") if part.strip().isdecimal()}


def positive_cards(session: Session, today: date | None = None, balances: dict[int, float] | None = None) -> list[dict]:
    """Card accounts settled by a transfer whose balance is above zero today: {account_id, account_name, balance}.

    A deferred debit card owes money, or nothing just after its settlement. Above zero, a purchase is
    missing (opening balance, statement not imported yet, signs reversed) or a settlement is too many.
    Left out: a card that never received a transfer (nothing was settled), closed accounts, those
    tracked separately, and the cards the user declared normal. balances: those of today, when the
    caller has them already.
    """
    today = today or date.today()
    cards = [
        account
        for account in session.exec(
            select(Account)
            .where(Account.is_closed.is_(False), Account.tracked_separately.is_(False))
            .order_by(Account.sort_order, Account.id)
        ).all()
        if is_card(account.type)
    ]
    if not cards:
        return []
    settled = set(
        session.exec(
            select(Transaction.account_id).where(
                Transaction.account_id.in_([account.id for account in cards]),
                Transaction.is_transfer.is_(True),
                Transaction.amount > 0,
                Transaction.date <= today,
            )
        ).all()
    )
    settled -= _accepted_ids(session)
    if not settled:
        return []
    if balances is None:
        balances = compute_all_balances(session, today)
    return [
        {"account_id": account.id, "account_name": account.name, "balance": round(balances[account.id], 2)}
        for account in cards
        if account.id in settled and balances[account.id] > _CENT
    ]


def sign_notice(session: Session, account_id: int, lines: list[dict], is_csv: bool) -> str | None:
    """French notice when the statement of a card seems to write its purchases without a minus sign.

    None for any other account. The settlement and the lines already imported say nothing about the
    signs, so they are left out; at least two incomes, and more incomes than expenses, are needed: a
    single refund is an ordinary statement.
    """
    account = session.get(Account, account_id)
    if account is None or not is_card(account.type):
        return None
    amounts = [
        line["amount"]
        for line in lines
        if not (line["is_duplicate"] or line.get("mirror_of") or line["is_transfer"])
    ]
    incomes = sum(1 for amount in amounts if amount > 0)
    if incomes < 2 or incomes <= sum(1 for amount in amounts if amount < 0):
        return None
    if is_csv:
        return (
            "Ce relevé de carte contient surtout des recettes. Si ce sont vos achats, ouvrez « Lecture du "
            "fichier CSV », changez la case « Inverser les signes », puis « Relire le fichier »."
        )
    return (
        "Ce relevé de carte contient surtout des recettes. Si ce sont vos achats, ne l'importez pas : ils "
        "compteraient comme de l'argent reçu. Prenez le fichier CSV de la banque, dont les signes "
        "peuvent être inversés."
    )
