"""REST routes of the Aide tab (/help): document list, one document, full-text search."""

from fastapi import APIRouter, Query

from backend.services import help_docs

router = APIRouter(prefix="/help", tags=["help"])


@router.get("/docs")
def list_help_docs() -> list[dict]:
    """Id and title of every help document."""
    return help_docs.list_docs()


@router.get("/docs/{doc_id}")
def get_help_doc(doc_id: str) -> dict:
    """Markdown of a document and its headings with anchors; 404 for an unknown id."""
    return help_docs.read_doc(doc_id)


@router.get("/search")
def search_help(
    q: str = "",
    limit: int = Query(help_docs.DEFAULT_SEARCH_LIMIT, ge=1, le=help_docs.MAX_SEARCH_LIMIT),
) -> list[dict]:
    """Sections matching every word of q, best first."""
    return help_docs.search(q, limit)
