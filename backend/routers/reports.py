"""REST routes of the Etats tab (/reports): pivot, drill-down, CSV export, net worth, favorites.

Favorites (saved reports) keep the engine they were created with: "simple" for the old
report format, converted to pivot parameters when listed as pivots.
"""

import json
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import Session, select

from backend.database import get_db_session
from backend.models import SavedReport
from backend.schemas import (
    PivotCellRequest,
    PivotParams,
    ReportParams,
    ReportResult,
    SavedPivotCreate,
    SavedPivotRead,
    SavedReportCreate,
    SavedReportRead,
    SavedReportUpdate,
    SankeyRequest,
)
from backend.services import net_worth_daily, saved_reports_service
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from backend.services.net_worth import AccountChoice, GroupBy, Tracked
from backend.services.reporting import run_report
from backend.services.review import build_review
from backend.services.sankey import run_sankey

router = APIRouter(prefix="/reports", tags=["reports"])


def account_choice(
    account_ids: Optional[list[int]] = Query(None),
    person_ids: Optional[list[int]] = Query(None),
    account_types: Optional[list[str]] = Query(None),
    availabilities: Optional[list[str]] = Query(None),
    tracked: Tracked = "without",
) -> AccountChoice:
    """Query parameters that choose the accounts, common to the net worth routes."""
    return AccountChoice(account_ids, person_ids, account_types, availabilities, tracked)


@router.get("/net-worth")
def net_worth_endpoint(
    date_from: date,
    date_to: date,
    group_by: GroupBy = "total",
    step: Literal["month", "day"] = "month",
    choice: AccountChoice = Depends(account_choice),
    session: Session = Depends(get_db_session),
) -> dict:
    """Net worth series between two dates, in total or by account, person, account type or availability.

    step "month" gives the month ends, "day" the days where the value changes. start is the
    balance of the evening before the period, change what the period added to it.
    """
    return net_worth_daily.period_series(session, date_from, date_to, step, group_by, choice)


@router.get("/review")
def review_endpoint(
    date_from: date,
    date_to: date,
    reference_id: Optional[int] = None,
    choice: AccountChoice = Depends(account_choice),
    session: Session = Depends(get_db_session),
) -> dict:
    """Printable review of a period: key figures, net worth, income and expenses, largest expenses,
    followed payments, securities and loans (Etats tab, Bilan view). reference_id: the security the
    others are compared with, their average without it."""
    return build_review(session, date_from, date_to, choice, reference_id=reference_id)


@router.get("/net-worth/operations")
def net_worth_operations_endpoint(
    date_from: date,
    date_to: date,
    choice: AccountChoice = Depends(account_choice),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    day: Optional[date] = None,
    session: Session = Depends(get_db_session),
) -> dict:
    """Operations that explain the daily net worth curve, each with the balance after it, by page.

    day gives the page of the first operation on or after that day, instead of offset.
    """
    return net_worth_daily.operations_page(
        session, date_from, date_to, choice, offset, limit, day
    )


@router.get("/net-worth/export")
def net_worth_export_endpoint(
    date_from: date,
    date_to: date,
    group_by: GroupBy = "total",
    step: Literal["month", "day"] = "month",
    choice: AccountChoice = Depends(account_choice),
    session: Session = Depends(get_db_session),
) -> Response:
    """The net worth view as a CSV file for Excel: the operations (step "day") or the month ends."""
    content = net_worth_daily.export_csv(
        session, date_from, date_to, step, group_by, choice
    )
    name = f"patrimoine_{date_from.isoformat()}_{date_to.isoformat()}.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/run", response_model=ReportResult)
def run_report_endpoint(payload: ReportParams, session: Session = Depends(get_db_session)) -> dict:
    """Simple report (legacy format, still used by the Summary tab and Claude)."""
    return run_report(session, payload)


@router.post("/pivot")
def run_pivot_endpoint(payload: PivotParams, session: Session = Depends(get_db_session)) -> dict:
    """Pivot report (rows, columns, totals, optional comparison)."""
    return run_pivot(session, payload)


@router.post("/sankey")
def run_sankey_endpoint(payload: SankeyRequest, session: Session = Depends(get_db_session)) -> dict:
    """Nodes and links of a Sankey diagram for these report filters."""
    return run_sankey(session, payload.params, payload.direction, payload.depth)


@router.post("/pivot/cell")
def pivot_cell_endpoint(payload: PivotCellRequest, session: Session = Depends(get_db_session)) -> dict:
    """Report lines behind one pivot cell (drill-down)."""
    return pivot_cell(
        session, payload.params, payload.row_key, payload.column_key, section=payload.section
    )


@router.post("/pivot/export")
def export_pivot_endpoint(payload: PivotParams, session: Session = Depends(get_db_session)) -> Response:
    """Pivot report as a CSV file for Excel (etat.csv)."""
    return Response(
        content=pivot_to_csv(run_pivot(session, payload)),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="etat.csv"'},
    )


@router.get("/pivot/saved", response_model=list[SavedPivotRead])
def list_saved_pivots(session: Session = Depends(get_db_session)) -> list[dict]:
    return saved_reports_service.list_saved_pivots(session)


@router.post("/pivot/saved", response_model=SavedPivotRead, status_code=201)
def create_saved_pivot(payload: SavedPivotCreate, session: Session = Depends(get_db_session)) -> dict:
    saved_report = saved_reports_service.create_saved_pivot(session, payload.name, payload.config)
    return saved_reports_service.to_dict(saved_report)


@router.put("/pivot/saved/{saved_report_id}", response_model=SavedPivotRead)
def update_saved_pivot(
    saved_report_id: int, payload: SavedPivotCreate, session: Session = Depends(get_db_session)
) -> dict:
    saved_reports_service.update_saved_pivot(session, saved_report_id, payload.name, payload.config)
    return saved_reports_service.get_saved_pivot(session, saved_report_id)


def _saved_report_to_dict(saved_report: SavedReport) -> dict:
    """Serialize a favorite in its stored format."""
    return {
        "id": saved_report.id,
        "name": saved_report.name,
        "config": json.loads(saved_report.config_json),
        "is_favorite": saved_report.is_favorite,
        "sort_order": saved_report.sort_order,
    }


@router.get("/saved", response_model=list[SavedReportRead])
def list_saved_reports(session: Session = Depends(get_db_session)) -> list[dict]:
    saved_reports = session.exec(select(SavedReport).where(SavedReport.engine == "simple")).all()
    return [_saved_report_to_dict(r) for r in saved_reports]


@router.post("/saved", response_model=SavedReportRead, status_code=201)
def create_saved_report(payload: SavedReportCreate, session: Session = Depends(get_db_session)) -> dict:
    saved_report = SavedReport(
        name=payload.name,
        config_json=payload.config.model_dump_json(),
        is_favorite=payload.is_favorite,
    )
    session.add(saved_report)
    session.commit()
    session.refresh(saved_report)
    return _saved_report_to_dict(saved_report)


@router.put("/saved/{saved_report_id}", response_model=SavedReportRead)
def update_saved_report(
    saved_report_id: int, payload: SavedReportUpdate, session: Session = Depends(get_db_session)
) -> dict:
    saved_report = session.get(SavedReport, saved_report_id)
    if saved_report is None:
        raise HTTPException(status_code=404, detail="Saved report not found")
    saved_report.name = payload.name
    saved_report.config_json = payload.config.model_dump_json()
    saved_report.is_favorite = payload.is_favorite
    session.add(saved_report)
    session.commit()
    session.refresh(saved_report)
    return _saved_report_to_dict(saved_report)


@router.delete("/saved/{saved_report_id}", status_code=204)
def delete_saved_report(
    saved_report_id: int, force: bool = False, session: Session = Depends(get_db_session)
) -> None:
    """Delete a saved report; 409 when a dashboard block draws it, unless force is true
    (its blocks are then removed with it)."""
    saved_reports_service.delete_saved_report(session, saved_report_id, force)
