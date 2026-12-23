"""REST routes of the Etats tab (/reports): pivot, drill-down, CSV export, net worth, favorites.

Favorites (saved reports) keep the engine they were created with: "simple" for the old
report format, converted to pivot parameters when listed as pivots.
"""

import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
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
from backend.services import saved_reports_service
from backend.services.pivot import pivot_cell, pivot_to_csv, run_pivot
from backend.services.net_worth import net_worth_series
from backend.services.reporting import run_report
from backend.services.sankey import run_sankey

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/net-worth")
def net_worth_endpoint(
    date_from: date,
    date_to: date,
    group_by: Literal["total", "account", "person", "availability"] = "total",
    include_tracked: bool = False,
    session: Session = Depends(get_db_session),
) -> dict:
    """Net worth series between two dates, in total or by account, person or availability.

    include_tracked adds the accounts tracked separately, left out by default like in the Summary.
    """
    return net_worth_series(session, date_from, date_to, group_by, include_tracked)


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
