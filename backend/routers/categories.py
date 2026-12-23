"""REST routes for the category tree (/categories)."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Response, UploadFile
from sqlmodel import Session

from backend import database
from backend.database import get_db_session
from backend.models import Category
from backend.schemas import (
    CategoryArchiveUpdate,
    CategoryCreate,
    CategoryImportApply,
    CategoryMergeRequest,
    CategoryRead,
    CategoryUpdate,
)
from backend.services import categories_service, categories_transfer

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryRead])
def list_categories(session: Session = Depends(get_db_session)) -> list[Category]:
    return categories_service.list_categories(session)


@router.post("", response_model=CategoryRead, status_code=201)
def create_category(
    payload: CategoryCreate, session: Session = Depends(get_db_session)
) -> Category:
    return categories_service.create_category(session, payload)


@router.put("/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int, payload: CategoryUpdate, session: Session = Depends(get_db_session)
) -> Category:
    return categories_service.update_category(session, category_id, payload)


@router.patch("/{category_id}/archive", response_model=CategoryRead)
def archive_category(
    category_id: int, payload: CategoryArchiveUpdate, session: Session = Depends(get_db_session)
) -> Category:
    """Archive or unarchive a category: it stays on past transactions but is no longer offered."""
    return categories_service.archive_category(session, category_id, payload.is_archived)


@router.get("/{category_id}/usage")
def category_usage(category_id: int, session: Session = Depends(get_db_session)) -> dict:
    """How many operations, split parts, rules, payee memories and suggestions use a category."""
    categories_service._get_category(session, category_id)
    return categories_transfer.category_usage(session, category_id)


@router.get("/{category_id}/rules")
def category_rules(category_id: int, session: Session = Depends(get_db_session)) -> list[dict]:
    """Rules filing operations under the category or its sub-categories, to confirm a change (I-236)."""
    return categories_service.rules_using_category(session, category_id)


@router.post("/{category_id}/merge", dependencies=[Depends(database.require_data_folder)])
def merge_category(
    category_id: int, payload: CategoryMergeRequest, session: Session = Depends(get_db_session)
) -> dict:
    """Move every use of the category to target_id, then delete it (backup first). 422 when refused."""
    return categories_service.merge_category(session, category_id, payload.target_id)


@router.delete("/{category_id}", status_code=204)
def delete_category(category_id: int, session: Session = Depends(get_db_session)) -> None:
    categories_service.delete_category(session, category_id)


@router.post("/seed")
def seed(session: Session = Depends(get_db_session)) -> dict:
    """Load the default category tree from the seed CSV; existing categories are kept."""
    return categories_service.seed(session)


@router.get("/export")
def export_categories(
    format: Literal["csv", "json"] = "csv", session: Session = Depends(get_db_session)
) -> Response:
    """The category tree as a file to download: CSV for Excel (default) or complete JSON."""
    stamp = date.today().isoformat()
    if format == "json":
        content, media_type = categories_transfer.export_json(session), "application/json; charset=utf-8"
    else:
        content, media_type = categories_transfer.export_csv(session), "text/csv; charset=utf-8"
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="categories-{stamp}.{format}"'},
    )


@router.post("/import/analyze")
async def analyze_categories_import(
    file: UploadFile = File(...), session: Session = Depends(get_db_session)
) -> dict:
    """Parse a CSV or JSON category file and report what importing it would change (nothing is written)."""
    content = await file.read()
    entries = categories_transfer.parse_file(file.filename or "", content)
    return categories_transfer.analyze_import(session, entries)


@router.post("/import/apply", dependencies=[Depends(database.require_data_folder)])
def apply_categories_import(
    payload: CategoryImportApply, session: Session = Depends(get_db_session)
) -> dict:
    """Replace the category tree by the analyzed entries, after a backup of the database."""
    return categories_transfer.apply_import(session, payload.entries, payload.replacements)
