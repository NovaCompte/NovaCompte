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


def test_quick_saves_of_one_setting_reach_the_server_in_order():
    """Two quick clicks on the eye: sent together, the first could be written last and the amounts change alone."""
    out = run_scenario(r"""
    const sent = [];
    const page = makePage({
        fetch: (path, options) => {
            const answer = deferred();
            sent.push({ name: `${path.split("/").pop()}=${JSON.parse(options.body).value}`, answer });
            return answer.promise;
        },
    });
    page.load(`${JS}/api.js`);
    const save = page.window.api.setSetting;
    const names = () => sent.map((one) => one.name);
    const ok = { ok: true, status: 200, json: async () => ({}) };

    const refused = save("privacy", "on").catch((error) => error.message);
    save("privacy", "off");
    save("theme", "dark");
    const atOnce = names();
    sent[0].answer.reject(new Error("offline"));
    await flush();
    const afterFailure = names();
    sent.forEach((one) => one.answer.resolve(ok));
    await flush();
    save("privacy", "on");
    return { atOnce, afterFailure, refused: await refused, last: names().at(-1), count: sent.length };
    """)
    assert out["atOnce"] == ["privacy=on", "theme=dark"], "another setting does not wait, nor does a first save"
    assert out["afterFailure"] == ["privacy=on", "theme=dark", "privacy=off"], "a failed save does not block the next one"
    assert "ne répond pas" in out["refused"]
    assert (out["last"], out["count"]) == ("privacy=on", 4), "nothing pending: sent at once"
