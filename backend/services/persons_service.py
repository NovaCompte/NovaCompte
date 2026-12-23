"""Person (account owner) business rules, shared by the REST API and the MCP tools."""

from sqlmodel import Session, select

from backend.models import Account, Person
from backend.schemas import PersonCreate, PersonUpdate
from backend.services.errors import NotFoundError


def _get_person(session: Session, person_id: int) -> Person:
    """Load a person or raise NotFoundError."""
    person = session.get(Person, person_id)
    if person is None:
        raise NotFoundError("Person not found", "Personne introuvable")
    return person


def list_persons(session: Session) -> list[Person]:
    """Every person."""
    return list(session.exec(select(Person)).all())


def create_person(session: Session, payload: PersonCreate) -> Person:
    """Create a person."""
    person = Person(**payload.model_dump())
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def update_person(session: Session, person_id: int, payload: PersonUpdate) -> Person:
    """Replace every editable field of a person (full update)."""
    person = _get_person(session, person_id)
    for field, value in payload.model_dump().items():
        setattr(person, field, value)
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def patch_person(session: Session, person_id: int, **changes) -> Person:
    """Change only the given fields of a person, through update_person."""
    person = _get_person(session, person_id)
    merged = {field: getattr(person, field) for field in PersonUpdate.model_fields}
    merged.update(changes)
    return update_person(session, person_id, PersonUpdate(**merged))


def delete_person(session: Session, person_id: int) -> None:
    """Delete a person; their accounts stay, without owner.

    Foreign keys are not enforced: a kept id would block every later edit of the account
    ("Personne introuvable") and hand it to the next person created with the same id.
    """
    person = _get_person(session, person_id)
    for account in session.exec(select(Account).where(Account.person_id == person_id)).all():
        account.person_id = None
        session.add(account)
    session.delete(person)
    session.commit()
