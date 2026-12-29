"""End-to-end tests of the announcement of a new version (GitHub is replaced by serve_offline: 99.0.0 is out)."""

import json

import pytest

from tests.e2e.conftest import open_tab, toast

RELEASE = "https://github.com/NovaCompte/NovaCompte/releases/tag/v99.0.0"


@pytest.fixture
def unanswered(page, server):
    """The page of someone who never answered ("off" is put back at the end).

    A setting cannot be deleted by the API: a value that is neither "on" nor "off" counts as no answer.
    """
    server["client"].put("/settings/update_notice", json={"value": "none"})
    page.reload()
    page.locator("#update-question").wait_for()
    yield page
    server["client"].put("/settings/update_notice", json={"value": "off"})


@pytest.fixture
def agreed(page, server):
    """The page of someone who agreed, with the version announced."""
    server["client"].put("/settings/update_notice", json={"value": "on"})
    page.reload()
    page.locator("#update-notice-link").wait_for()
    yield page
    server["client"].put("/settings/update_notice", json={"value": "off"})


def test_yes_announces_the_version_and_the_question_never_comes_back(unanswered):
    page = unanswered
    assert not page.locator("#update-notice-link").is_visible()
    page.click("#update-question-yes")
    link = page.locator("#update-notice-link")
    link.wait_for()
    assert link.inner_text().strip() == "Version 99.0.0 disponible"
    assert link.get_attribute("href") == RELEASE
    assert "en bas du menu" in toast(page)
    page.reload()
    link.wait_for()
    assert not page.locator("#update-question").is_visible()
    open_tab(page, "options")
    assert page.locator("#update-notice-toggle").is_checked()


def test_no_closes_the_question_for_good(unanswered):
    page = unanswered
    page.click("#update-question-no")
    page.locator("#update-question").wait_for(state="hidden")
    with page.expect_response("**/updates/notice") as reply:
        page.reload()
    assert reply.value.json() == {"choice": "off", "latest": None, "newer": False, "url": None}
    page.wait_for_function("!document.getElementById('update-notice-toggle').disabled")
    assert not page.locator("#update-question").is_visible()
    assert not page.locator("#update-notice-link").is_visible()


def test_an_answer_that_cannot_be_saved_leaves_the_question(unanswered):
    page = unanswered
    page.route("**/settings/update_notice", lambda route: route.fulfill(status=409, json={"detail": "Disque plein"}))
    page.click("#update-question-yes")
    assert "Disque plein" in toast(page)
    assert page.locator("#update-question").is_visible()
    assert page.locator("#update-question-yes").is_enabled()
    assert not page.locator("#update-notice-toggle").is_checked()


def test_the_switch_of_the_options_removes_and_brings_back_the_announcement(agreed):
    page = agreed
    open_tab(page, "options")
    page.click("#update-notice-toggle")
    page.locator("#update-notice-link").wait_for(state="hidden")
    page.click("#update-notice-toggle")
    page.locator("#update-notice-link").wait_for()


def test_a_late_reply_does_not_undo_a_refusal(agreed):
    """GitHub is slow, the user turns the announcement off meanwhile: the reply must not bring it back."""
    page = agreed
    held = []
    page.route("**/updates/notice", lambda route: held.append(route))
    open_tab(page, "options")
    page.click("#update-notice-toggle")
    page.click("#update-notice-toggle")
    page.wait_for_function("document.getElementById('update-notice-toggle').checked")
    page.wait_for_timeout(200)
    assert len(held) == 1
    page.click("#update-notice-toggle")
    page.wait_for_function("!document.getElementById('update-notice-toggle').checked && !document.getElementById('update-notice-toggle').disabled")
    held[0].fulfill(content_type="application/json", body=json.dumps({"choice": "on", "latest": "99.0.0", "newer": True, "url": RELEASE}))
    page.wait_for_timeout(300)
    assert not page.locator("#update-notice-link").is_visible()
    assert not page.locator("#update-notice-toggle").is_checked()


def test_the_collapsed_menu_keeps_the_icon_and_says_the_version(agreed):
    page = agreed
    page.click("#sidebar-toggle")
    link = page.locator("#update-notice-link")
    assert link.is_visible() and not page.locator("#update-notice-text").is_visible()
    assert link.get_attribute("title") == "Version 99.0.0 disponible"
    page.click("#sidebar-toggle")


def test_no_repository_no_question(page):
    """A copy of NovaCompte without a public repository says nothing about new versions."""
    asked = []
    page.route("**/updates/notice", lambda route: (asked.append(1), route.continue_()))
    page.route("**/health", lambda route: route.fulfill(json={"status": "ok", "version": "1.0.0", "update_check": False}))
    page.reload()
    page.wait_for_load_state("networkidle")
    assert asked == [] and not page.locator("#update-question").is_visible()
