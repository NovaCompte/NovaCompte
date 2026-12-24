"""Where an address goes: the window of the Mac application, the browser, or nowhere."""

import pytest

from launcher.mac_navigation import HAND_OVER, REFUSE, SHOW, verdict

HOME = "http://127.0.0.1:8000/"
WAITING = "file:///Applications/NovaCompte.app/Contents/Resources/launcher/assets/splash.html?port=8000"


@pytest.mark.parametrize("url, expected", [
    (HOME, SHOW),
    (HOME + "retour-banque?code=1", SHOW),
    ("blob:http://127.0.0.1:8000/0b1c", SHOW),
    ("about:blank", SHOW),
    (WAITING, SHOW),
    ("file:///Applications/NovaCompte.app/Contents/Resources/launcher/assets/splash.html", SHOW),
    ("https://banque.example.test/autoriser", HAND_OVER),
    ("mailto:aide@example.test", HAND_OVER),
    ("http://127.0.0.1:80001/", HAND_OVER),  # another port that starts the same way
    ("http://127.0.0.1:8000.example.test/", HAND_OVER),
    ("file:///Users/claire/secret.html", REFUSE),
    ("x-apple.systempreferences:com.apple.preference", REFUSE),
    ("javascript:alert(1)", REFUSE),
    ("", REFUSE),
])
def test_where_an_address_goes(url, expected):
    assert verdict(url, HOME, WAITING) == expected


def test_nothing_is_home_before_the_server_answers():
    assert verdict("http://127.0.0.1:8000/", "", WAITING) == HAND_OVER
