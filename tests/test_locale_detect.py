from datetime import date

import pytest

from backend.services.locale_detect import (
    DAY_FIRST,
    MONTH_FIRST,
    detect_encoding,
    detect_qif_date_order,
    parse_qif_date,
)


def test_detect_encoding_returns_utf8_for_valid_utf8_bytes():
    assert detect_encoding("café".encode("utf-8")) == "utf-8"


def test_detect_encoding_returns_utf8_for_pure_ascii_bytes():
    assert detect_encoding(b"Carrefour 12.50") == "utf-8"


def test_detect_encoding_falls_back_to_cp1252_for_non_utf8_bytes():
    assert detect_encoding("café".encode("cp1252")) == "cp1252"


def test_parse_qif_date_handles_money_apostrophe_format():
    assert parse_qif_date("20/03'2019") == date(2019, 3, 20)


def test_parse_qif_date_handles_slash_four_digit_year():
    assert parse_qif_date("20/03/2019") == date(2019, 3, 20)


def test_parse_qif_date_handles_slash_two_digit_year():
    assert parse_qif_date("03/06/26") == date(2026, 6, 3)


def test_parse_qif_date_rejects_unrecognized_format():
    with pytest.raises(ValueError, match="date non reconnue"):
        parse_qif_date("2026-06-03")


def test_parse_qif_date_month_first_order():
    assert parse_qif_date("11/14/2026", MONTH_FIRST) == date(2026, 11, 14)


def test_parse_qif_date_accepts_quicken_padding_and_single_digits():
    assert parse_qif_date(" 1/15'26", MONTH_FIRST) == date(2026, 1, 15)


def test_parse_qif_date_rejects_impossible_date():
    with pytest.raises(ValueError, match="date impossible"):
        parse_qif_date("31/02/2026")


def test_detect_order_day_first_proof():
    assert detect_qif_date_order(["03/04/2026", "25/04/2026"]) == (DAY_FIRST, False)


def test_detect_order_month_first_proof():
    assert detect_qif_date_order(["03/04/2026", "11/14/2026"]) == (MONTH_FIRST, False)


def test_detect_order_ambiguous_when_nothing_settles_it():
    assert detect_qif_date_order(["03/04/2026", "01/02/2026"]) == (DAY_FIRST, True)


def test_detect_order_same_day_and_month_is_not_ambiguous():
    """05/05 reads the same both ways: no reason to warn."""
    assert detect_qif_date_order(["05/05/2026"]) == (DAY_FIRST, False)


def test_detect_order_refuses_mixed_formats():
    with pytest.raises(ValueError, match="deux formats"):
        detect_qif_date_order(["13/11/2026", "11/14/2026"])


@pytest.mark.parametrize(
    "raw,year",
    [("31/12/99", 1999), ("31/12/37", 1937), ("31/12/36", 2036), ("31/12/26", 2026), ("31/12/00", 2000)],
)
def test_a_two_digit_year_is_never_read_far_in_the_future(raw, year):
    """C-272: "99" is 1999, not 2099; up to ten years ahead (scheduled operations) stays 20YY."""
    assert parse_qif_date(raw, today=date(2026, 12, 22)).year == year


def test_the_quicken_apostrophe_always_means_the_2000s():
    assert parse_qif_date("31/12'99", today=date(2026, 12, 22)) == date(2099, 12, 31)


def test_a_century_is_chosen_before_the_date_is_checked():
    """29/02/00 exists in 2000 but the same text must be refused when its century has no 29 February."""
    assert parse_qif_date("29/02/00", today=date(2026, 1, 1)) == date(2000, 2, 29)
