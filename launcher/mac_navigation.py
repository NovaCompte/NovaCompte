"""What the window of the Mac application may show, and what goes to the user's browser. No macOS call here."""

from urllib.parse import urlsplit

SHOW = "show"
HAND_OVER = "hand over"
REFUSE = "refuse"

BROWSER_SCHEMES = ("http", "https", "mailto")
"""Addresses given to the system. Any other scheme could start a program or open a file: refused."""


def verdict(url: str, home: str, waiting_page: str = "") -> str:
    """Decide what becomes of an address the page wants to go to.

    SHOW for NovaCompte itself (home is its address, "http://127.0.0.1:<port>/"), for what the page
    makes on its own (blob:, about:) and for the waiting page; HAND_OVER for a web address, opened by
    the user's browser; REFUSE for the rest. The window never shows another site: it has no address
    bar to tell the user where they are.
    """
    if home and url.startswith(home):
        return SHOW
    if url.startswith(("blob:", "about:")) or (waiting_page and url.split("?")[0] == waiting_page.split("?")[0]):
        return SHOW
    return HAND_OVER if urlsplit(url).scheme.lower() in BROWSER_SCHEMES else REFUSE
