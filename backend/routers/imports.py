"""REST routes for imports (/imports), in two steps: analyze a file, then commit its token."""

from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlmodel import Session

from backend import database
from backend.database import get_db_session
from backend.models import Account
from backend.schemas import (
    ImportCommitRequest,
    MoneyImportAvailability,
    MoneyImportResult,
)
from backend.security.state import security_state
from backend.services import import_archive, import_dispatch, mny_extract
from backend.services.csv_statement import CsvMapping
from backend.services.import_dispatch import (
    analyze_csv_columns,
    analyze_import,
    commit_import,
    discard_analysis,
)
from backend.services.imports_service import list_batches, undo_import, undo_preview
from backend.services.mny_rebuild import (
    database_is_empty,
    import_money_file,
    import_running,
    take_last_result,
)

router = APIRouter(prefix="/imports", tags=["imports"])


@router.get("")
def list_imports_endpoint(
    account_id: int | None = None, session: Session = Depends(get_db_session)
) -> list[dict]:
    """Import history, newest first, optionally for one account, with the number of transactions remaining per batch."""
    return list_batches(session, account_id)


@router.get("/money/available", response_model=MoneyImportAvailability)
def money_import_available_endpoint() -> dict:
    """Whether the Money import is possible: the database must be empty (available) and this installation must hold Java (java).

    running is true while a Money import runs; the answer then comes without the database, which
    the import takes out for the whole rebuild. The route guard lets this one route through during
    that swap for a browser holding a live session (guard.open_during_money_import), so a page whose
    answer was lost waits for the end instead of reading the swap as a lock. Hence no get_db_session
    dependency: the session is opened only when no import runs.
    """
    java = mny_extract.find_runtime() is not None
    if import_running():
        return {"available": False, "java": java, "running": True}
    with contextmanager(get_db_session)() as session:
        return {"available": database_is_empty(session), "java": java, "running": False}


@router.get("/money/last-result", response_model=MoneyImportResult)
def money_import_last_result_endpoint():
    """The summary of the last successful Money import, given once; 204 without a body when there is none.

    Declared before the /{batch_id} routes so that "money" is never read as a batch id.
    """
    result = take_last_result()
    if result is None:
        return Response(status_code=204)
    return result


@router.post(
    "/money",
    response_model=MoneyImportResult,
    dependencies=[Depends(database.require_data_folder)],
)
def import_money_endpoint(file: UploadFile = File(...), password: str = Form("")) -> dict:
    """Import a Microsoft Money file (.mny, with its password) into the empty database and return the accounts' balances.

    A plain def, so it runs in the thread pool while Java reads the file. 409 when the database
    already holds an account or a transaction, or when a request is still running; 422 when the
    password is wrong or the file is not a Money file; 500 when Java is missing or fails. The file
    is copied to the system temp folder, read by Java and deleted; only the extracted tables stay in
    memory (the password goes to Java through its stdin only). The database is backed up, replaced
    and reopened with the same key.
    """
    return import_money_file(file.file, password)


@router.delete("/analysis/{token}")
def discard_analysis_endpoint(token: str) -> dict:
    """Forget an analysis that will not be committed: its cached file and meta are deleted.

    Always answers 200 with the number of files removed (0 for an unknown or committed token),
    so the page can call it without checking first.
    """
    return {"removed": discard_analysis(token)}


@router.post("/decrypt", response_class=Response)
def decrypt_copy_endpoint(file: UploadFile = File(...)) -> Response:
    """Give back the original file of an encrypted statement copy of the imports folder.

    The copy is uploaded and decrypted with the key of the open base: no path comes from the
    request and nothing is written. The answer is a download named after the copy without its
    .enc suffix. 422 (French message) for a file that is not a copy, is damaged or belongs to
    another base; 413 above the size of the largest file that can be imported.
    """
    limit = import_dispatch.MAX_IMPORT_BYTES + import_archive.OVERHEAD
    blob = file.file.read(limit + 1)
    if len(blob) > limit:
        raise HTTPException(status_code=413, detail=import_dispatch.TOO_LARGE_MESSAGE)
    try:
        data = import_archive.decrypt(blob, security_state.current_key())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = Path(file.filename or "").name.removesuffix(import_archive.SUFFIX) or "releve"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )


@router.get("/{batch_id}/undo-preview")
def undo_preview_endpoint(batch_id: int, session: Session = Depends(get_db_session)) -> dict:
    """What undoing an import would delete or change, without changing anything."""
    return undo_preview(session, batch_id)


@router.delete("/{batch_id}")
def undo_import_endpoint(batch_id: int, session: Session = Depends(get_db_session)) -> dict:
    """Undo an import: back up the database, then delete the batch's transactions, splits and suggestions."""
    return undo_import(session, batch_id)


@router.post("/analyze")
def analyze_import_endpoint(
    account_id: int = Form(...),
    file: UploadFile = File(...),
    session: Session = Depends(get_db_session),
) -> dict:
    """Parse an uploaded QIF, OFX or CSV file for an account and return the preview and its token.

    404 for an unknown account, 413 above import_dispatch.MAX_IMPORT_BYTES. A plain def: parsing
    a large file then runs in the thread pool and leaves the event loop free.
    """
    # Foreign keys are not enforced: a commit into a missing account would leave orphan operations.
    if session.get(Account, account_id) is None:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    raw_bytes = file.file.read(import_dispatch.MAX_IMPORT_BYTES + 1)
    if len(raw_bytes) > import_dispatch.MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail=import_dispatch.TOO_LARGE_MESSAGE)
    return analyze_import(session, account_id, file.filename, raw_bytes)


@router.post("/analysis/{token}/columns")
def csv_columns_endpoint(token: str, payload: CsvMapping, session: Session = Depends(get_db_session)) -> dict:
    """Read an analyzed CSV again with other columns; same answer as /analyze, with the same token.

    404 when the token is unknown, already committed, or not the one of a CSV.
    """
    try:
        return analyze_csv_columns(session, token, payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Analyse introuvable : relancez « Analyser ».") from exc


@router.post("/commit")
def commit_import_endpoint(payload: ImportCommitRequest, session: Session = Depends(get_db_session)) -> dict:
    """Write the transactions of an analyzed file; 404 when the token is unknown.

    Probable duplicates are left out unless their preview position is in include_lines.
    edits carry the category, transfer and memo corrections typed in the preview; only the fields
    sent are applied (exclude_unset), so a missing category_id keeps the automatic one.
    """
    edits = [edit.model_dump(exclude_unset=True) for edit in payload.edits]
    try:
        return commit_import(session, payload.token, payload.include_lines, edits)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
