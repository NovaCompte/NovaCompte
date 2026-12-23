"""The Summary dashboard: an ordered list of blocks, built-in or fed by a saved report.

Shared by the REST routes (/dashboard) and the MCP tools. A block never stores figures:
a report block points to a saved report, which is recomputed when the block is shown.
"""

import json
from typing import Optional

from sqlmodel import Session, select

from backend.models import DashboardBlock, SavedReport, Setting
from backend.schemas import DashboardBlockCreate, DashboardBlockUpdate, PivotParams
from backend.services import saved_reports_service
from backend.services.errors import ConflictError, NotFoundError, ValidationError

DASHBOARD_ID = 1
WIDTHS = ("third", "half", "full")
DISPLAYS = ("table", "bars", "line", "area", "donut", "kpi", "sankey")
TIME_COLUMNS = ("month", "quarter", "year")
SECTIONS = ("expense", "income")
# Displays that can draw income and expenses together (section "both"); see charts.js.
BOTH_DISPLAYS = ("bars", "line")
SANKEY_DIRECTIONS = ("expense", "income", "flow")
SEEDED_KEY = "dashboard_seeded"

# Built-in blocks, in the order and widths of the Summary tab before it became a dashboard.
BUILTIN_BLOCKS: dict[str, dict[str, str]] = {
    "net_worth": {"label": "Patrimoine", "width": "full"},
    "alerts": {"label": "À faire", "width": "full"},
    "balance_history": {"label": "Évolution du solde", "width": "half"},
    "top_categories": {"label": "Top catégories du mois", "width": "half"},
    "by_account": {"label": "Par compte", "width": "half"},
    "by_person": {"label": "Par personne", "width": "half"},
}


def compatible_displays(params: PivotParams) -> list[str]:
    """Displays that make sense for these report parameters.

    Curves and areas need time columns; a Sankey follows the category hierarchy, so it is
    offered only when the rows are the category tree (table and diagram then show the
    same thing).
    """
    displays = ["table", "bars"]
    if params.columns in TIME_COLUMNS:
        displays += ["line", "area"]
    displays += ["donut", "kpi"]
    if params.rows == "category_tree":
        displays.append("sankey")
    return displays


def sankey_directions(params: PivotParams) -> list[str]:
    """Sankey shapes allowed for a report: the full flow needs both income and expenses."""
    if params.direction == "all":
        return list(SANKEY_DIRECTIONS)
    return [params.direction]


def normalize_options(display: Optional[str], options: Optional[dict], params: PivotParams) -> dict:
    """Validated display options: only the known keys, with their defaults.

    section: which part of the report a chart draws (expense by default, income, balance
    for the key figure only, and both for bars and line: income and expenses on the same
    chart with the balance as a line). For a Sankey: direction and depth. show_period_total (every display,
    False by default): the block head shows the balance of the whole period under the dates,
    for a chart drawn month by month that gives no total by itself; kept only when true.
    """
    options = options or {}
    show_period_total = options.get("show_period_total", False)
    if not isinstance(show_period_total, bool):
        raise ValidationError(
            f"show_period_total must be a boolean: {show_period_total!r}",
            "show_period_total vaut true ou false.",
        )
    section = options.get("section", "income" if params.direction == "income" else "expense")
    allowed_sections = (
        SECTIONS + (("balance",) if display == "kpi" else ()) + (("both",) if display in BOTH_DISPLAYS else ())
    )
    if section not in allowed_sections:
        raise ValidationError(
            f"Unknown section: {section}",
            f"Section inconnue : {section} (attendu : {', '.join(allowed_sections)}).",
        )
    normalized: dict = {"section": section}
    if show_period_total:
        # Stored only when on: a block without the key shows no total, as before the option.
        normalized["show_period_total"] = True
    if display == "sankey":
        allowed = sankey_directions(params)
        direction = options.get("direction", allowed[0])
        if direction not in allowed:
            raise ValidationError(
                f"Sankey direction not allowed for this report: {direction}",
                f"Sens du Sankey impossible pour cet état : {direction} "
                f"(possible : {', '.join(allowed)}).",
            )
        depth = options.get("depth", 2)
        if depth not in (1, 2):
            raise ValidationError(
                f"Sankey depth must be 1 or 2: {depth}", "La profondeur du Sankey vaut 1 ou 2."
            )
        normalized.update(direction=direction, depth=depth)
    return normalized


def _check_width(width: str) -> None:
    if width not in WIDTHS:
        raise ValidationError(
            f"Unknown width: {width}", f"Largeur inconnue : {width} (third, half ou full)."
        )


def _check_display(display: str, params: PivotParams) -> None:
    if display not in DISPLAYS:
        raise ValidationError(
            f"Unknown display: {display}",
            f"Affichage inconnu : {display} (attendu : {', '.join(DISPLAYS)}).",
        )
    allowed = compatible_displays(params)
    if display not in allowed:
        raise ValidationError(
            f"Display {display} is not compatible with this report",
            f"L'affichage {display} ne convient pas à cet état (possible : {', '.join(allowed)}).",
        )


def _blocks(session: Session) -> list[DashboardBlock]:
    """Blocks of the dashboard in reading order."""
    return list(
        session.exec(
            select(DashboardBlock)
            .where(DashboardBlock.dashboard_id == DASHBOARD_ID)
            .order_by(DashboardBlock.position, DashboardBlock.id)
        ).all()
    )


def _get_block(session: Session, block_id: int) -> DashboardBlock:
    block = session.get(DashboardBlock, block_id)
    if block is None:
        raise NotFoundError("Dashboard block not found", f"Bloc {block_id} introuvable.")
    return block


def _renumber(session: Session, blocks: list[DashboardBlock]) -> None:
    """Give the blocks the positions 0..n-1 in the order of the list."""
    for position, block in enumerate(blocks):
        if block.position != position:
            block.position = position
            session.add(block)


def _place(blocks: list[DashboardBlock], block: DashboardBlock, position: Optional[int]) -> None:
    """Insert block in the list at the rank asked (clamped), or at the end."""
    if block in blocks:
        blocks.remove(block)
    if position is None:
        blocks.append(block)
    else:
        blocks.insert(max(0, min(position, len(blocks))), block)


def _current_options(options: dict, params: PivotParams) -> dict:
    """Stored options adjusted to the report as it is now: the report can change after the
    block was set up, and a Sankey direction or a section it no longer holds would leave the
    block in error or empty."""
    options = dict(options)
    if "direction" in options and options["direction"] not in sankey_directions(params):
        options["direction"] = sankey_directions(params)[0]
    if params.direction != "all" and options.get("section") in SECTIONS:
        options["section"] = params.direction
    return options


def block_to_dict(block: DashboardBlock, saved_report: Optional[SavedReport]) -> dict:
    """Serialize a block with its report, its label and what it could be displayed as."""
    result = {
        "id": block.id,
        "position": block.position,
        "width": block.width,
        "kind": block.kind,
        "builtin_key": block.builtin_key,
        "saved_report_id": block.saved_report_id,
        "display": block.display,
        "title": block.title,
        "options": json.loads(block.options_json or "{}"),
        "report": None,
        "compatible_displays": [],
        "sankey_directions": [],
    }
    if block.kind == "builtin":
        result["label"] = block.title or BUILTIN_BLOCKS.get(block.builtin_key, {}).get(
            "label", block.builtin_key
        )
        return result
    if saved_report is None:
        # Cannot happen through the services (a used report is protected); kept readable
        # rather than failing the whole dashboard if the database was edited by hand.
        result["label"] = block.title or "(état supprimé)"
        return result
    params = saved_reports_service.pivot_params_of(saved_report)
    result["label"] = block.title or saved_report.name
    result["options"] = _current_options(result["options"], params)
    result["report"] = {"id": saved_report.id, "name": saved_report.name, "config": params}
    result["compatible_displays"] = compatible_displays(params)
    result["sankey_directions"] = sankey_directions(params)
    return result


def _dict_of(session: Session, block: DashboardBlock) -> dict:
    saved_report = (
        session.get(SavedReport, block.saved_report_id) if block.saved_report_id is not None else None
    )
    return block_to_dict(block, saved_report)


def list_blocks(session: Session) -> list[dict]:
    """The dashboard blocks in reading order."""
    blocks = _blocks(session)
    report_ids = {block.saved_report_id for block in blocks if block.saved_report_id is not None}
    reports = {
        report.id: report
        for report in session.exec(select(SavedReport).where(SavedReport.id.in_(report_ids))).all()
    } if report_ids else {}
    return [block_to_dict(block, reports.get(block.saved_report_id)) for block in blocks]


def get_block(session: Session, block_id: int) -> dict:
    """One block, serialized like list_blocks."""
    return _dict_of(session, _get_block(session, block_id))


def add_block(session: Session, payload: DashboardBlockCreate) -> dict:
    """Add a block: a built-in, an existing saved report, or a report created with it.

    The report and the block of an on-the-fly creation are written in one transaction:
    a refused display leaves no orphan report behind.
    """
    sources = [
        payload.builtin_key is not None,
        payload.saved_report_id is not None,
        payload.report is not None,
    ]
    if sum(sources) != 1:
        raise ValidationError(
            "Exactly one of builtin_key, saved_report_id and report is required",
            "Indiquez une seule source : builtin_key, saved_report_id ou report.",
        )
    blocks = _blocks(session)

    if payload.builtin_key is not None:
        if payload.builtin_key not in BUILTIN_BLOCKS:
            raise ValidationError(
                f"Unknown built-in block: {payload.builtin_key}",
                f"Bloc intégré inconnu : {payload.builtin_key} "
                f"(attendu : {', '.join(BUILTIN_BLOCKS)}).",
            )
        if any(block.builtin_key == payload.builtin_key for block in blocks):
            raise ConflictError(
                f"Built-in block already on the dashboard: {payload.builtin_key}",
                f"Le bloc intégré {payload.builtin_key} est déjà sur le tableau de bord.",
            )
        width = payload.width or BUILTIN_BLOCKS[payload.builtin_key]["width"]
        _check_width(width)
        block = DashboardBlock(
            kind="builtin", builtin_key=payload.builtin_key, width=width, title=payload.title or None
        )
    else:
        width = payload.width or "half"
        _check_width(width)
        display = payload.display or "table"
        if payload.report is not None:
            params = payload.report.config
            name = payload.report.name.strip()
            if not name:
                raise ValidationError("Report name is required", "Le nom de l'état est obligatoire.")
        else:
            saved_report = saved_reports_service.get_saved_report(session, payload.saved_report_id)
            params = saved_reports_service.pivot_params_of(saved_report)
        _check_display(display, params)
        options = normalize_options(display, payload.options, params)
        if payload.report is not None:
            saved_report = saved_reports_service.create_saved_pivot(
                session, name, params, commit=False
            )
        block = DashboardBlock(
            kind="report",
            saved_report_id=saved_report.id,
            display=display,
            width=width,
            title=payload.title or None,
            options_json=json.dumps(options),
        )

    session.add(block)
    _place(blocks, block, payload.position)
    _renumber(session, blocks)
    session.commit()
    session.refresh(block)
    return _dict_of(session, block)


def update_block(session: Session, block_id: int, payload: DashboardBlockUpdate) -> dict:
    """Change the width, display, title, options or rank of a block."""
    block = _get_block(session, block_id)
    if payload.width is not None:
        _check_width(payload.width)
        block.width = payload.width
    if payload.title is not None:
        block.title = payload.title.strip() or None
    if block.kind == "report":
        saved_report = saved_reports_service.get_saved_report(session, block.saved_report_id)
        params = saved_reports_service.pivot_params_of(saved_report)
        if payload.display is not None:
            _check_display(payload.display, params)
            block.display = payload.display
        if payload.display is not None or payload.options is not None:
            current = _current_options(json.loads(block.options_json or "{}"), params)
            wanted = {**current, **(payload.options or {})}
            if payload.options is None:
                # The display alone changed: values the new display cannot keep (a kpi
                # "balance" section, a Sankey direction) go back to their defaults.
                try:
                    options = normalize_options(block.display, wanted, params)
                except ValidationError:
                    kept = {"show_period_total": wanted.get("show_period_total", False)}
                    options = normalize_options(block.display, kept, params)
            else:
                options = normalize_options(block.display, wanted, params)
            block.options_json = json.dumps(options)
    elif payload.display is not None or payload.options:
        raise ValidationError(
            "A built-in block has no display or options",
            "Un bloc intégré n'a ni affichage ni options.",
        )
    session.add(block)
    if payload.position is not None:
        blocks = _blocks(session)
        _place(blocks, block, payload.position)
        _renumber(session, blocks)
    session.commit()
    session.refresh(block)
    return _dict_of(session, block)


def reorder_blocks(session: Session, block_ids: list[int]) -> list[dict]:
    """Set the reading order from the complete list of block ids."""
    blocks = _blocks(session)
    by_id = {block.id: block for block in blocks}
    if len(block_ids) != len(set(block_ids)) or set(block_ids) != set(by_id):
        raise ValidationError(
            "block_ids must list every block of the dashboard exactly once",
            "block_ids doit contenir chaque bloc du tableau de bord, une seule fois.",
        )
    _renumber(session, [by_id[block_id] for block_id in block_ids])
    session.commit()
    return list_blocks(session)


def remove_block(session: Session, block_id: int, delete_report: bool = False) -> None:
    """Remove a block; with delete_report, also its report when no other block draws it."""
    block = _get_block(session, block_id)
    saved_report_id = block.saved_report_id
    session.delete(block)
    session.flush()
    _renumber(session, _blocks(session))
    if delete_report and saved_report_id is not None:
        still_used = session.exec(
            select(DashboardBlock).where(DashboardBlock.saved_report_id == saved_report_id)
        ).first()
        saved_report = session.get(SavedReport, saved_report_id)
        if still_used is None and saved_report is not None:
            session.delete(saved_report)
    session.commit()


def seed_default_blocks(session: Session) -> bool:
    """Put the six built-in blocks on a dashboard that was never set up.

    Runs once: a marker row in settings remembers it, so a user who removes every block
    does not see them come back at the next start. Returns True when blocks were added.
    """
    if session.get(Setting, SEEDED_KEY) is not None:
        return False
    session.add(Setting(key=SEEDED_KEY, value="1"))
    added = False
    if not _blocks(session):
        for position, (key, spec) in enumerate(BUILTIN_BLOCKS.items()):
            session.add(
                DashboardBlock(kind="builtin", builtin_key=key, width=spec["width"], position=position)
            )
        added = True
    session.commit()
    return added
