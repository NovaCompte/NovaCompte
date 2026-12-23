"""Tests for the pure loan schedule module (no database)."""
from datetime import date
from decimal import Decimal

import pytest

from backend.services.loan_schedule import (
    Installment,
    ScheduleError,
    add_months,
    compute_schedule,
    monthly_payment,
    parse_schedule_text,
    present_value,
    validate_schedule,
)

D = Decimal


def test_payment_matches_real_loans():
    assert monthly_payment(D("14000"), D("3.445"), 48) == D("312.64")   # prêt piscine
    assert monthly_payment(D("17000"), D("4.6"), 48) == D("388.43")     # crédit Tesla
    assert monthly_payment(D("123786"), D("2.25"), 264) == D("594.90")  # immobilier CIC
    assert monthly_payment(D("1200"), D("0"), 12) == D("100.00")


def test_present_value_matches_bank_figures():
    assert present_value(D("388.43"), D("4.6"), 13) == D("4916.65")    # AXA au centime
    assert present_value(D("312.64"), D("3.445"), 24) == D("7240.67")  # BoursoBank : 7240.75


def test_present_value_zero_rate():
    assert present_value(D("100"), D("0"), 12) == D("1200.00")


def test_schedule_settles_exactly():
    rows = compute_schedule(D("14000"), D("3.445"), date(2024, 11, 7), 48, D("312.64"), D("5.72"))
    assert len(rows) == 48 and rows[-1].remaining == D("0.00")
    assert sum(r.principal for r in rows) == D("14000")
    assert rows[0].interest == D("40.19")            # 14000 * 3.445 / 1200, arrondi
    assert rows[0].principal == D("312.64") - D("40.19")
    assert all(r.insurance == D("5.72") for r in rows)
    assert rows[-1].payment == rows[-1].principal + rows[-1].interest   # dernière ajustée


def test_first_number_offset():
    rows = compute_schedule(D("300"), D("0"), date(2027, 1, 5), 3, D("100"), D("0"), first_number=10)
    assert [r.number for r in rows] == [10, 11, 12]


def test_payment_too_small_raises():
    with pytest.raises(ScheduleError):
        compute_schedule(D("14000"), D("3.445"), date(2024, 11, 7), 48, D("40.00"), D("0"))


def test_month_end_anchor_does_not_drift():
    rows = compute_schedule(D("300"), D("0"), date(2027, 1, 31), 3, D("100"), D("0"))
    assert [r.due_date for r in rows] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]


def test_add_months_clamps_and_wraps_year():
    assert add_months(date(2027, 1, 31), 1, 31) == date(2027, 2, 28)
    assert add_months(date(2027, 1, 31), 2, 31) == date(2027, 3, 31)
    assert add_months(date(2027, 11, 15), 3, 15) == date(2028, 2, 15)
    assert add_months(date(2027, 3, 15), -4, 15) == date(2026, 11, 15)


def test_parse_excel_paste_with_header_and_french_numbers():
    text = ("Date\tEcheance\tCapital\tInterets\tAssurance\tCapital restant\n"
            "07/11/2024\t312,64\t272,45\t40,19\t5,72\t13 727,55\n"
            "07/12/2024\t312,64\t273,23\t39,41\t5,72\t13 454,32\n")
    rows = parse_schedule_text(text)
    assert [r.number for r in rows] == [1, 2]
    assert rows[1].remaining == D("13454.32") and rows[0].insurance == D("5.72")


def test_parse_nbsp_euro_and_iso_dates():
    text = "2024-11-07\t312,64 €\t272,45\t40,19\t5,72\t13 727,55 €"
    rows = parse_schedule_text(text)
    assert rows[0].due_date == date(2024, 11, 7)
    assert rows[0].remaining == D("13727.55") and rows[0].payment == D("312.64")


def test_parse_multiple_spaces_separator():
    rows = parse_schedule_text("07/11/2024  312,64  272,45  40,19  5,72  13727,55")
    assert rows[0].principal == D("272.45")


def test_parse_five_columns_means_no_insurance():
    rows = parse_schedule_text("2024-11-07;312,64;272,45;40,19;13727,55")
    assert rows[0].insurance == D("0")


def test_parse_errors_report_line():
    with pytest.raises(ScheduleError) as error:
        parse_schedule_text("07/11/2024\t312,64\t272,45\t40,19\t0\t13727,55\n"
                            "07/12/2024\tabc\t273,23\t39,41\t0\t13000,00\n")
    assert error.value.line == 2
    with pytest.raises(ScheduleError):
        parse_schedule_text("07/11/2024\t312,64")
    with pytest.raises(ScheduleError):
        parse_schedule_text("")


def test_validate_reports_the_faulty_line():
    rows = parse_schedule_text("07/11/2024\t312,64\t272,45\t40,19\t0\t13727,55\n"
                               "07/12/2024\t312,64\t273,23\t39,41\t0\t13000,00\n")
    with pytest.raises(ScheduleError) as error:
        validate_schedule(rows)
    assert error.value.line == 2


def test_validate_accepts_computed_schedule():
    rows = compute_schedule(D("14000"), D("3.445"), date(2024, 11, 7), 48, D("312.64"), D("5.72"))
    validate_schedule(rows)


def test_validate_rejects_payment_mismatch():
    rows = parse_schedule_text("07/11/2024\t312,64\t272,45\t40,19\t0\t13727,55\n"
                               "07/12/2024\t312,64\t273,23\t39,00\t0\t13454,32\n")
    with pytest.raises(ScheduleError) as error:
        validate_schedule(rows)
    assert error.value.line == 2


def test_validate_rejects_non_increasing_dates():
    rows = parse_schedule_text("07/11/2024\t312,64\t272,45\t40,19\t0\t13727,55\n"
                               "07/11/2024\t312,64\t273,23\t39,41\t0\t13454,32\n")
    with pytest.raises(ScheduleError) as error:
        validate_schedule(rows)
    assert error.value.line == 2


def test_validate_rejects_empty():
    with pytest.raises(ScheduleError):
        validate_schedule([])


@pytest.mark.parametrize("bad", ["nan", "NaN", "inf", "Infinity", "-inf"])
def test_parse_rejects_non_finite_cells(bad):
    with pytest.raises(ScheduleError) as error:
        parse_schedule_text(f"07/11/2024\t312,64\t{bad}\t40,19\t5,72\t13727,55")
    assert error.value.line == 1


def test_parse_ignores_trailing_empty_cells():
    rows = parse_schedule_text("07/11/2024\t312,64\t272,45\t40,19\t5,72\t13727,55\t\t\n")
    assert len(rows) == 1 and rows[0].remaining == D("13727.55")
    rows = parse_schedule_text("07/11/2024;312,64;272,45;40,19;13727,55;")
    assert rows[0].insurance == D("0")


def test_parse_first_data_line_with_a_date_typo_is_reported():
    with pytest.raises(ScheduleError) as error:
        parse_schedule_text("07/13/2024\t312,64\t272,45\t40,19\t5,72\t13727,55\n"
                            "07/12/2024\t312,64\t273,23\t39,41\t5,72\t13454,32")
    assert error.value.line == 1


@pytest.mark.parametrize("field", ["payment", "principal", "interest", "insurance", "remaining"])
def test_validate_rejects_a_negative_amount(field):
    """M1: a negative cell is refused with its line, before anything is stored."""
    good = dict(number=2, due_date=date(2025, 2, 1), payment=D("100"), principal=D("90"), interest=D("10"),
                insurance=D("5"), remaining=D("810"))
    first = Installment(1, date(2025, 1, 1), D("100"), D("90"), D("10"), D("5"), D("900"))
    bad = dict(good, **{field: -good[field]})
    if field == "principal":
        bad.update(interest=D("190"), remaining=D("990"))  # keep the other checks satisfied
    if field == "interest":
        bad.update(principal=D("110"), remaining=D("790"))
    if field == "payment":
        bad.update(principal=D("-110"), interest=D("10"), remaining=D("1010"))
    with pytest.raises(ScheduleError, match="ligne 2") as error:
        validate_schedule([first, Installment(**bad)])
    assert "négatif" in str(error.value)


def test_validate_rejects_a_table_with_nothing_to_repay():
    """M1: capital plus remaining of the first line is the principal: it must be positive."""
    rows = [Installment(1, date(2025, 1, 1), D("0"), D("0"), D("0"), D("0"), D("0"))]
    with pytest.raises(ScheduleError, match="ligne 1"):
        validate_schedule(rows)


@pytest.mark.parametrize("principal, term, payment, last", [
    ("1000", 3, "333.33", "333.34"),  # rounded down: the last one takes the missing cent
    ("2000", 3, "666.67", "666.66"),  # rounded up: the last one is a cent lower
])
def test_zero_rate_leaves_the_rounding_on_the_last_installment(principal, term, payment, last):
    installment = monthly_payment(D(principal), D("0"), term)
    rows = compute_schedule(D(principal), D("0"), date(2026, 1, 5), term, installment, D("0"))
    assert [r.payment for r in rows] == [D(payment)] * (term - 1) + [D(last)]
    assert sum(r.principal for r in rows) == D(principal) and rows[-1].remaining == 0
    assert all(r.interest == 0 for r in rows)
