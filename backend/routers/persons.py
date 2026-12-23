"""REST routes for persons, the owners of accounts (/persons)."""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.models import Person
from backend.schemas import PersonCreate, PersonRead, PersonUpdate
from backend.services import persons_service

router = APIRouter(prefix="/persons", tags=["persons"])


@router.get("", response_model=list[PersonRead])
def list_persons(session: Session = Depends(get_db_session)) -> list[Person]:
    return persons_service.list_persons(session)


@router.post("", response_model=PersonRead, status_code=201)
def create_person(payload: PersonCreate, session: Session = Depends(get_db_session)) -> Person:
    return persons_service.create_person(session, payload)


@router.put("/{person_id}", response_model=PersonRead)
def update_person(
    person_id: int, payload: PersonUpdate, session: Session = Depends(get_db_session)
) -> Person:
    return persons_service.update_person(session, person_id, payload)


@router.delete("/{person_id}", status_code=204)
def delete_person(person_id: int, session: Session = Depends(get_db_session)) -> None:
    persons_service.delete_person(session, person_id)
