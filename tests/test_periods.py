from datetime import date

import pytest

from backend.services.errors import ValidationError
from backend.services.periods import (
    column_key,
    column_label,
    months_spanned,
    resolve_period,
    shift_range,
    time_column_keys,
)

TODAY = date(2026, 11, 14)


def test_current_month():
    assert resolve_period("current_month", None, None, TODAY, None) == (
        date(2026, 11, 1),
        date(2026, 11, 14),
    )


def test_previous_month():
    assert resolve_period("previous_month", None, None, TODAY, None) == (
        date(2026, 10, 1),
        date(2026, 10, 31),
    )


def test_previous_month_in_january_crosses_year():
    assert resolve_period("previous_month", None, None, date(2026, 1, 10), None) == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )


def test_year_is_year_to_date():
    assert resolve_period("year", None, None, TODAY, None) == (date(2026, 1, 1), TODAY)


def test_previous_year():
    assert resolve_period("previous_year", None, None, TODAY, None) == (
        date(2025, 1, 1),
        date(2025, 12, 31),
    )


def test_last_12_months():
    assert resolve_period("last_12_months", None, None, TODAY, None) == (
        date(2025, 11, 1),
        date(2026, 10, 31),
    )


def test_current_quarter():
    assert resolve_period("current_quarter", None, None, TODAY, None) == (
        date(2026, 10, 1),
        date(2026, 11, 14),
    )


def test_previous_quarter():
    assert resolve_period("previous_quarter", None, None, TODAY, None) == (
        date(2026, 7, 1),
        date(2026, 9, 30),
    )


def test_previous_quarter_in_first_quarter_crosses_year():
    assert resolve_period("previous_quarter", None, None, date(2026, 2, 10), None) == (
        date(2025, 10, 1),
        date(2025, 12, 31),
    )


def test_all_uses_earliest():
    assert resolve_period("all", None, None, TODAY, date(2019, 5, 17)) == (
        date(2019, 5, 17),
        TODAY,
    )


def test_all_without_transactions_is_today():
    assert resolve_period("all", None, None, TODAY, None) == (TODAY, TODAY)


def test_all_with_future_earliest_is_today():
    assert resolve_period("all", None, None, TODAY, date(2027, 1, 5)) == (TODAY, TODAY)


def test_custom_returns_given_dates():
    assert resolve_period("custom", date(2026, 1, 5), date(2026, 2, 6), TODAY, None) == (
        date(2026, 1, 5),
        date(2026, 2, 6),
    )


def test_custom_missing_dates_raises():
    with pytest.raises(ValidationError) as exc:
        resolve_period("custom", None, date(2026, 2, 6), TODAY, None)
    assert exc.value.message == "date_from and date_to are required for a custom period"
    assert exc.value.message_fr
    with pytest.raises(ValidationError):
        resolve_period("custom", date(2026, 2, 6), None, TODAY, None)


def test_custom_reversed_raises():
    with pytest.raises(ValidationError) as exc:
        resolve_period("custom", date(2026, 3, 1), date(2026, 2, 1), TODAY, None)
    assert exc.value.message == "date_from must be before date_to"
    assert exc.value.message_fr


def test_shift_previous_year_feb_29():
    assert shift_range(date(2024, 2, 1), date(2024, 2, 29), "previous_year") == (
        date(2023, 2, 1),
        date(2023, 2, 28),
    )


def test_shift_previous_period_partial_month():
    assert shift_range(date(2026, 11, 1), date(2026, 11, 14), "previous_period") == (
        date(2026, 10, 1),
        date(2026, 10, 14),
    )


def test_shift_previous_period_three_full_months():
    assert shift_range(date(2026, 7, 1), date(2026, 9, 30), "previous_period") == (
        date(2026, 4, 1),
        date(2026, 6, 30),
    )


def test_shift_previous_period_clamps_end_to_target_month():
    assert shift_range(date(2026, 3, 1), date(2026, 3, 31), "previous_period") == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )


def test_shift_previous_period_month_end_extends_to_target_month_end():
    assert shift_range(date(2026, 2, 1), date(2026, 2, 28), "previous_period") == (
        date(2026, 1, 1),
        date(2026, 1, 31),
    )


def test_shift_previous_period_month_end_leap_february():
    assert shift_range(date(2024, 3, 1), date(2024, 3, 31), "previous_period") == (
        date(2024, 2, 1),
        date(2024, 2, 29),
    )


def test_shift_previous_period_crosses_year():
    assert shift_range(date(2026, 1, 1), date(2026, 1, 31), "previous_period") == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )


def test_shift_previous_period_days():
    assert shift_range(date(2026, 11, 3), date(2026, 11, 9), "previous_period") == (
        date(2026, 10, 27),
        date(2026, 11, 2),
    )


def test_column_key_and_label():
    d = date(2025, 2, 14)
    assert column_key(d, "month") == "2025-02"
    assert column_key(d, "quarter") == "2025-T1"
    assert column_key(d, "year") == "2025"
    assert column_label("2025-02", "month") == "02/2025"
    assert column_label("2025-T1", "quarter") == "T1 2025"
    assert column_label("2025", "year") == "2025"


def test_time_column_keys_quarter():
    assert time_column_keys(date(2025, 12, 15), date(2026, 2, 1), "quarter") == [
        "2025-T4",
        "2026-T1",
    ]


def test_time_column_keys_month_and_year():
    assert time_column_keys(date(2025, 11, 20), date(2026, 2, 1), "month") == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
    ]
    assert time_column_keys(date(2024, 6, 1), date(2026, 1, 1), "year") == ["2024", "2025", "2026"]


def test_months_spanned():
    assert months_spanned(date(2026, 1, 31), date(2026, 3, 1)) == 3
    assert months_spanned(date(2026, 11, 1), date(2026, 11, 14)) == 1
    assert months_spanned(date(2025, 11, 1), date(2026, 10, 31)) == 12


def test_column_range_is_the_inverse_of_column_key():
    from backend.services.periods import column_range

    assert column_range("2026-04", "month") == (date(2026, 4, 1), date(2026, 4, 30))
    assert column_range("2026-02", "month") == (date(2026, 2, 1), date(2026, 2, 28))
    assert column_range("2026-T2", "quarter") == (date(2026, 4, 1), date(2026, 6, 30))
    assert column_range("2026", "year") == (date(2026, 1, 1), date(2026, 12, 31))


def test_shift_previous_year_keeps_month_ends():
    """February 2025 compares with the whole February 2024: the 29th was left out, so its
    operations counted in neither period of the comparison."""
    assert shift_range(date(2025, 2, 1), date(2025, 2, 28), "previous_year") == (
        date(2024, 2, 1),
        date(2024, 2, 29),
    )
    # A range starting the day after February keeps starting on the 1st of March.
    assert shift_range(date(2025, 3, 1), date(2025, 3, 31), "previous_year") == (
        date(2024, 3, 1),
        date(2024, 3, 31),
    )
    # A day that is no month end is kept as is.
    assert shift_range(date(2025, 2, 1), date(2025, 2, 27), "previous_year") == (
        date(2024, 2, 1),
        date(2024, 2, 27),
    )
