"""REST routes of the Summary dashboard (/dashboard): its blocks, their order and settings."""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.database import get_db_session
from backend.schemas import DashboardBlockCreate, DashboardBlockUpdate, DashboardOrder
from backend.services import dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/blocks")
def list_blocks(session: Session = Depends(get_db_session)) -> list[dict]:
    """Blocks in reading order, each with its report and its compatible displays."""
    return dashboard.list_blocks(session)


@router.post("/blocks", status_code=201)
def add_block(payload: DashboardBlockCreate, session: Session = Depends(get_db_session)) -> dict:
    """Add a built-in block, a block on a saved report, or a block with a new report."""
    return dashboard.add_block(session, payload)


# Declared before /blocks/{block_id} so "order" is not read as a block id.
@router.put("/blocks/order")
def reorder_blocks(payload: DashboardOrder, session: Session = Depends(get_db_session)) -> list[dict]:
    """Set the reading order from the complete list of block ids."""
    return dashboard.reorder_blocks(session, payload.block_ids)


@router.patch("/blocks/{block_id}")
def update_block(
    block_id: int, payload: DashboardBlockUpdate, session: Session = Depends(get_db_session)
) -> dict:
    """Change the width, display, title, options or rank of a block."""
    return dashboard.update_block(session, block_id, payload)


@router.delete("/blocks/{block_id}", status_code=204)
def remove_block(
    block_id: int, delete_report: bool = False, session: Session = Depends(get_db_session)
) -> None:
    """Remove a block; delete_report also deletes its report when nothing else draws it."""
    dashboard.remove_block(session, block_id, delete_report)
