"""Daily net worth in the page: days without a change, zone zoom, dates of the axis (Node)."""

from tests.js_runner import run_scenario

LOAD = """
const page = makePage();
page.load(`${JS}/networth-daily.js`);
const daily = page.window.networthDaily;
const ms = (iso) => Date.parse(`${iso}T00:00:00Z`);
"""


def test_a_day_without_a_change_has_the_values_of_the_day_before():
    points = run_scenario(LOAD + """
        const result = { points: [
            { date: "2026-02-27", values: { a: 1 }, total: 1 },
            { date: "2026-03-02", values: { a: 5 }, total: 5 }] };
        return daily.everyDay(result).points.map((p) => [p.date, p.values.a, p.total]);
    """)
    assert points == [["2026-02-27", 1, 1], ["2026-02-28", 1, 1], ["2026-03-01", 1, 1], ["2026-03-02", 5, 5]]


def test_a_zone_becomes_the_whole_days_it_holds():
    zones = run_scenario(LOAD + """
        const period = { date_from: "2026-01-01", date_to: "2026-01-31" };
        const hour = 3600000;
        return [
            daily.wholeDays(ms("2026-01-04") + 5 * hour, ms("2026-01-09") + 20 * hour, period),
            daily.wholeDays(ms("2025-12-01"), ms("2026-03-01"), period),
            daily.wholeDays(ms("2026-01-04") + 5 * hour, ms("2026-01-04") + 9 * hour, period),
        ];
    """)
    assert zones == [
        {"from": "2026-01-05", "to": "2026-01-09"},
        {"from": "2026-01-01", "to": "2026-01-31"},
        {"from": "2026-01-05", "to": "2026-01-05"},
    ]


def test_the_dates_of_the_axis_follow_the_zoom():
    labels = run_scenario(LOAD + """
        const at = (from, to, count) => daily.dateTicks(ms(from), ms(to), count).map((t) => t.label);
        return {
            week: at("2026-01-28", "2026-02-02", 10),
            months: at("2025-11-10", "2026-03-20", 6),
            years: at("2015-05-01", "2026-03-20", 6),
            narrow: at("2025-11-10", "2026-03-20", 0).length,
        };
    """)
    assert labels["week"] == ["28/01", "29/01", "30/01", "31/01", "01/02", "02/02"]
    assert labels["months"] == ["12/2025", "01/2026", "02/2026", "03/2026"]
    assert labels["years"] == ["2017", "2019", "2021", "2023", "2025"]
    assert labels["narrow"] >= 1


def test_the_share_of_a_loan_is_written_without_float_noise():
    assert run_scenario(LOAD + "return [0.57, 0.29, 0.335, 0.5].map(daily.sharePercent);") == [
        "57 %", "29 %", "33,5 %", "50 %"]


def test_the_highest_and_lowest_are_those_of_the_visible_zone():
    found = run_scenario(LOAD + """
        const data = [1, 9, 4, null, 2, 7].map((y, x) => ({ x, y }));
        return [daily.extremes(data, 0, 5), daily.extremes(data, 2, 4), daily.extremes(data, 3, 3),
                daily.extremes([{ x: 0, y: 3 }, { x: 1, y: 3 }], 0, 1)];
    """)
    assert found == [{"high": {"x": 1, "y": 9}, "low": {"x": 0, "y": 1}},
                     {"high": {"x": 2, "y": 4}, "low": {"x": 4, "y": 2}}, None, None]
