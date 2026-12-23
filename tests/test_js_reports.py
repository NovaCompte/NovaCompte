"""Favorites of the reports tab (frontend/js/reports.js), run with Node."""

from tests.jsdom_mini import run


def test_favorite_just_sent_to_the_dashboard_asks_before_being_changed():
    """The warning "its dashboard block will change too" was skipped until the favorite was reloaded."""
    questions = run(r"""
    const questions = [];
    const env = makeEnv({
        api: { updatePivotFavorite: async () => ({ id: 1, config: {} }), addDashboardBlock: async () => ({}) },
        ui: { confirm: async (ask) => { questions.push(ask.title); return true; } },
        charts: { compatibleDisplays: () => ["table"] },
    });
    env.add("input", "pivot-favorite-name").value = "Courses";
    env.add("input", "pivot-show-dashboard-reports").checked = true;
    env.load(js("reports.js"));
    env.run(`collectPivotParams = () => ({}); renderFavoritesList = async () => {};
        pivotVisualChoice = () => ({ display: "table", options: {} });
        pivotLastParams = {}; loadedFavorite = { id: 1, name: "Courses", onDashboard: false };`);
    await env.run("sendToDashboard()");
    const beforeAdd = questions.length;
    await env.run("saveCurrentFavorite()");
    return [beforeAdd, questions.length];
    """)
    assert questions == [0, 1]
