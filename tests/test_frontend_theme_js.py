"""Display choices (frontend/js/theme.js) run in Node."""

from tests.js_runner import run_scenario


def test_a_saved_setting_that_arrives_late_does_not_undo_the_click():
    """Eye button clicked while the page still reads its settings: the amounts must stay hidden."""
    out = run_scenario(r"""
    const replies = {};
    const eye = new (require(JS + "/../../tests/frontend_dom.js").Element)("button");
    const page = makePage({
        CustomEvent: class { constructor(type) { this.type = type; } },
        ui: { icon: () => "" },
        api: {
            getSetting: (key) => (replies[key] ??= deferred()).promise,
            setSetting: async () => {},
        },
    });
    page.select(".privacy-toggle", [eye]);
    page.load(`${JS}/theme.js`);
    page.start();
    await flush();
    const root = page.document.documentElement;
    eye.click();
    page.byId("theme-toggle-button").click();
    page.byId("density-select").value = "comfortable";
    page.byId("density-select").fire("change");
    // The values saved before the clicks come back now.
    replies.privacy.resolve({ value: "off" });
    replies.theme.resolve({ value: "light" });
    replies.density.resolve({ value: "compact" });
    await flush();
    return ["data-privacy", "data-theme", "data-density"].map((name) => root.getAttribute(name));
    """)
    assert out == ["on", "dark", "comfortable"]
