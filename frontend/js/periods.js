/**
 * Named periods turned into date ranges in the browser, exposed as window.periods.
 *
 * Mirrors resolve_period() of backend/services/periods.py, so a period means the same days
 * in the Transactions filters as in the Etats tab: "current" periods end today, "previous"
 * ones are complete, "last_12_months" covers the 12 complete months before the current one.
 * tests/test_periods_js.py runs this file with Node and compares it with the Python function.
 */
(function (root) {
    /** Period key -> French label, in the order of the Etats form. */
    const LABELS = {
        current_month: window.t("Mois en cours"),
        previous_month: window.t("Mois précédent"),
        current_quarter: window.t("Trimestre en cours"),
        previous_quarter: window.t("Trimestre précédent"),
        year: window.t("Année en cours"),
        previous_year: window.t("Année précédente"),
        last_12_months: window.t("12 derniers mois"),
    };

    /** YYYY-MM-DD of a local date (toISOString would shift the day with the time zone). */
    function iso(date) {
        const month = String(date.getMonth() + 1).padStart(2, "0");
        const day = String(date.getDate()).padStart(2, "0");
        return `${date.getFullYear()}-${month}-${day}`;
    }

    /** First day of the month `delta` months away from (year, monthIndex). */
    const monthStart = (year, monthIndex, delta = 0) => new Date(year, monthIndex + delta, 1);
    /** Last day of the month `delta` months away: day 0 of the month after it. */
    const monthEnd = (year, monthIndex, delta = 0) => new Date(year, monthIndex + delta + 1, 0);

    /**
     * Date range of a named period.
     * @param {string} period one of the keys of LABELS
     * @param {Date} [today] reference day, now by default
     * @returns {{from: string, to: string}|null} inclusive ISO dates, null for an unknown period
     */
    function range(period, today = new Date()) {
        const year = today.getFullYear();
        const month = today.getMonth();
        const quarterStart = month - (month % 3);
        let from;
        let to = today;
        switch (period) {
            case "current_month":
                from = monthStart(year, month);
                break;
            case "previous_month":
                from = monthStart(year, month, -1);
                to = monthEnd(year, month, -1);
                break;
            case "current_quarter":
                from = monthStart(year, quarterStart);
                break;
            case "previous_quarter":
                from = monthStart(year, quarterStart, -3);
                to = monthEnd(year, quarterStart, -1);
                break;
            case "year":
                from = new Date(year, 0, 1);
                break;
            case "previous_year":
                from = new Date(year - 1, 0, 1);
                to = new Date(year - 1, 11, 31);
                break;
            case "last_12_months":
                from = monthStart(year, month, -12);
                to = monthEnd(year, month, -1);
                break;
            default:
                return null;
        }
        return { from: iso(from), to: iso(to) };
    }

    const api = { LABELS, range };
    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    } else {
        root.periods = api;
    }
})(typeof window !== "undefined" ? window : globalThis);
