"""Saved pivot reports (the favorites of the Etats tab), shared by the REST routes and MCP.

A saved report keeps its parameters, never its figures: it is recomputed each time it is
run, so a relative period (current year, last 12 months) follows the calendar.
"""

import json
from typing import Optional

from sqlmodel import Session, select

from backend.models import DashboardBlock, SavedReport
from backend.schemas import PivotParams, ReportParams
from backend.services.errors import ConflictError, NotFoundError
from backend.services.pivot import pivot_params_from_simple


# Stands in a category filter for a deleted category: no category ever has this id.
DELETED_CATEGORY_ID = -1


def forget_category(session: Session, category_id: int, target_id: Optional[int] = None) -> None:
    """Take a category about to be deleted or merged out of the saved reports' filters.

    Kept there, its id would be given by SQLite to the next category created, and the
    favorite would silently show that unrelated one. A merge (target_id given) rewrites the
    filters to the target, where the operations go; a target the filter includes is never
    excluded at the same time. A deletion drops an exclusion and turns an inclusion into
    DELETED_CATEGORY_ID, which matches nothing as the deleted id did: removing it could empty
    the filter, which means "every category". Does not commit: the caller's transaction does.
    """
    for saved_report in session.exec(select(SavedReport).where(SavedReport.engine == "pivot")).all():
        config = json.loads(saved_report.config_json)
        changed = False
        included = DELETED_CATEGORY_ID if target_id is None else target_id
        for key, replacement in (("category_ids", included), ("exclude_category_ids", target_id)):
            ids = config.get(key)
            if not ids or category_id not in ids:
                continue
            if key == "exclude_category_ids" and target_id in (config.get("category_ids") or []):
                replacement = None
            replaced = [replacement if value == category_id else value for value in ids]
            config[key] = list(dict.fromkeys(v for v in replaced if v is not None)) or None
            changed = True
        if changed:
            saved_report.config_json = json.dumps(config)
            session.add(saved_report)


def pivot_params_of(saved_report: SavedReport) -> PivotParams:
    """Pivot parameters of a saved report, converting the old "simple" engine format."""
    config = json.loads(saved_report.config_json)
    if saved_report.engine == "simple":
        return pivot_params_from_simple(ReportParams(**config))
    return PivotParams(**config)


def _dashboard_report_ids(session: Session) -> set[int]:
    """Ids of the saved reports drawn by at least one dashboard block."""
    rows = session.exec(
        select(DashboardBlock.saved_report_id).where(DashboardBlock.saved_report_id.is_not(None))
    ).all()
    return set(rows)


def to_dict(saved_report: SavedReport, on_dashboard: bool = False) -> dict:
    """Serialize a saved report as pivot parameters."""
    return {
        "id": saved_report.id,
        "name": saved_report.name,
        "config": pivot_params_of(saved_report),
        "engine": saved_report.engine,
        "sort_order": saved_report.sort_order,
        "on_dashboard": on_dashboard,
    }


def get_saved_report(session: Session, saved_report_id: int) -> SavedReport:
    """The saved report with this id; NotFoundError when it does not exist."""
    saved_report = session.get(SavedReport, saved_report_id)
    if saved_report is None:
        raise NotFoundError("Saved report not found", f"État sauvegardé {saved_report_id} introuvable.")
    return saved_report


def list_saved_pivots(session: Session) -> list[dict]:
    """Every saved report as pivot parameters, in display order, with on_dashboard."""
    used = _dashboard_report_ids(session)
    saved_reports = session.exec(
        select(SavedReport).order_by(SavedReport.sort_order, SavedReport.id)
    ).all()
    return [to_dict(report, report.id in used) for report in saved_reports]


def get_saved_pivot(session: Session, saved_report_id: int) -> dict:
    """One saved report as pivot parameters, with on_dashboard."""
    saved_report = get_saved_report(session, saved_report_id)
    return to_dict(saved_report, saved_report.id in _dashboard_report_ids(session))


def create_saved_pivot(
    session: Session, name: str, config: PivotParams, commit: bool = True
) -> SavedReport:
    """Create a saved pivot report.

    commit=False only flushes, so a caller can create the report and something else (a
    dashboard block) in one transaction.
    """
    saved_report = SavedReport(
        name=name, config_json=config.model_dump_json(), is_favorite=True, engine="pivot"
    )
    session.add(saved_report)
    if commit:
        session.commit()
        session.refresh(saved_report)
    else:
        session.flush()
    return saved_report


def update_saved_pivot(
    session: Session, saved_report_id: int, name: str, config: PivotParams
) -> SavedReport:
    """Rename a saved report and replace its parameters (it becomes a pivot report)."""
    saved_report = get_saved_report(session, saved_report_id)
    saved_report.name = name
    saved_report.config_json = config.model_dump_json()
    saved_report.engine = "pivot"
    session.add(saved_report)
    session.commit()
    session.refresh(saved_report)
    return saved_report


def delete_saved_report(session: Session, saved_report_id: int, force: bool = False) -> None:
    """Delete a saved report.

    A report drawn by a dashboard block is protected: ConflictError unless force is true,
    in which case its blocks are removed with it.
    """
    saved_report = get_saved_report(session, saved_report_id)
    blocks = session.exec(
        select(DashboardBlock).where(DashboardBlock.saved_report_id == saved_report_id)
    ).all()
    if blocks and not force:
        raise ConflictError(
            "Saved report is used by the dashboard",
            f"L'état « {saved_report.name} » alimente {len(blocks)} bloc(s) du tableau de bord : "
            "retirez d'abord ces blocs (remove_dashboard_block).",
        )
    for block in blocks:
        session.delete(block)
    session.flush()
    session.delete(saved_report)
    session.commit()
