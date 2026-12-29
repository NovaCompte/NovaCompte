"""Finding regular payments among the expenses (backend/services/recurring.py)."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from backend.services import recurring
from backend.services.recurring import RHYTHMS, Payment, add_period, find_streams, recurring_key, stream_facts

_ids = iter(range(1, 10**6))


def pay(day: date, amount: float, payee: str, account: int = 1) -> Payment:
    """One expense."""
    return Payment(day, round(amount * 100), recurring_key(payee), payee, account, None, (next(_ids),))


def monthly(payee, amounts, start=date(2026, 1, 5), rhythm="monthly"):
    """One payment a period, each with its amount."""
    return [pay(add_period(start, RHYTHMS[rhythm], index), amount, payee) for index, amount in enumerate(amounts)]


def only(payments):
    """The single stream found."""
    streams = find_streams(payments)
    assert len(streams) == 1, [(stream.key, len(stream.payments)) for stream in streams]
    return streams[0]


@pytest.mark.parametrize(("payee", "key"), [
    ("CARTE 12/03/26 NETFLIX.COM CB*1234", "NETFLIX"), ("PRLV SEPA FREE MOBILE 0612345678 REF X12", "FREE MOBILE"),
    ("Électricité de France", "ELECTRICITE"), ("PAYPAL *SPOTIFY P1A2B3", "PAYPAL SPOTIFY"), ("PRLV SEPA", "PRLV SEPA"), ("123 456", "")])
def test_key_keeps_the_words_that_name_the_payee(payee, key):
    assert recurring_key(payee) == key


def test_two_payments_are_not_enough_and_three_are():
    assert find_streams(monthly("NETFLIX", [13.49] * 2)) == []
    stream = only(monthly("NETFLIX", [13.49] * 3))
    assert (stream.rhythm.code, stream.steady) == ("monthly", True)
    assert recurring.next_payment(stream) == date(2026, 4, 5)


@pytest.mark.parametrize(("rhythm", "count"), [("bimonthly", 4), ("quarterly", 4), ("semiannual", 4), ("yearly", 2), ("yearly", 4), ("weekly", 8)])
def test_every_rhythm_is_recognized(rhythm, count):
    stream = only(monthly("SALLE DE SPORT", [30.0] * count, date(2022, 1, 15), rhythm))
    assert stream.rhythm.code == rhythm and len(stream.payments) == count


def test_an_increase_is_seen_at_its_first_payment():
    stream = only(monthly("NETFLIX", [11.99] * 5 + [13.49]))
    facts = stream_facts(stream)
    assert [(change.day, change.before, change.after) for change in facts.changes] == [(date(2026, 6, 5), 1199, 1349)]
    assert (facts.amount, facts.yearly) == (1349, 13.49 * 1200)


def test_prices_over_the_years_are_one_stream_even_when_the_label_changes():
    payments = monthly("NETFLIX", [9.99] * 12, date(2024, 1, 5)) + monthly("NETFLIX.COM AMSTERDAM", [11.99] * 12, date(2025, 1, 5))
    stream = only(payments)
    assert len(stream.payments) == 24 and [change.after for change in stream_facts(stream).changes] == [1199]


def test_one_odd_payment_is_not_a_new_price():
    assert stream_facts(only(monthly("SPOTIFY", [10, 10, 10, 8, 10, 10]))).changes == []


def test_a_subscription_is_found_inside_a_busy_shop():
    shopping = [pay(date(2026, 1, 1) + timedelta(days=step * 5 % 170), 7 + step * 3.37, "AMAZON EU") for step in range(30)]
    streams = find_streams(shopping + monthly("AMAZON EU", [6.99] * 6, date(2026, 1, 20)))
    assert [(stream.steady, stream.last.cents, len(stream.payments)) for stream in streams] == [(True, 699, 6)]


def test_two_subscriptions_of_one_merchant_stay_apart_after_an_increase():
    storage = monthly("APPLE BILL", [2.99] * 12, date(2025, 7, 3))
    music = monthly("APPLE BILL", [9.99] * 6 + [10.99] * 6, date(2025, 7, 5))
    found = sorted((stream.last.cents, len(stream.payments)) for stream in find_streams(storage + music))
    assert found == [(299, 12), (1099, 12)]


def test_two_running_prices_close_to_each_other_do_not_steal_payments():
    old = monthly("APPLE BILL", [9.99] * 12, date(2025, 7, 3))
    new = monthly("APPLE BILL", [11.99] * 5, date(2026, 2, 4))
    found = sorted((stream.last.cents, len(stream.payments)) for stream in find_streams(old + new))
    assert found == [(999, 12), (1199, 5)]


def test_two_lines_paid_the_same_day_are_added_up():
    payments = monthly("FREE MOBILE", [2.0] * 4) + monthly("FREE MOBILE", [2.0] * 4)
    stream = only(payments)
    assert stream.last.cents == 400 and len(stream.last.ids) == 2


def test_a_bill_changes_every_time_and_adds_up_its_real_year():
    ten_months = [day for day in monthly("EDF CLIENTS", [80 + step for step in range(14)], date(2025, 1, 10)) if day.day.month not in (11, 12)]
    stream = only(ten_months)
    facts = stream_facts(stream)
    assert not stream.steady and facts.changes == []
    year = [item.cents for item in stream.payments if (stream.last.day - item.day).days < 360]
    assert facts.yearly == sum(year) and len(year) == 10


def test_a_monthly_bill_whose_amounts_come_back_is_not_cut_into_quarterly_ones():
    stream = only(monthly("EDF CLIENTS", [80 + step % 3 for step in range(12)]))
    assert (stream.rhythm.code, stream.steady, len(stream.payments)) == ("monthly", False, 12)


def test_christmas_presents_are_not_a_yearly_bill_but_a_tax_is():
    assert find_streams(monthly("BOUTIQUE JOUET", [210.0, 455.0, 320.0], date(2024, 12, 15), "yearly")) == []
    assert only(monthly("TAXE FONCIERE", [1090.0, 1120.0, 1140.0], date(2024, 10, 15), "yearly")).steady is False


def test_ordinary_shopping_is_not_a_subscription():
    weekly_shop = [pay(date(2026, 1, 3) + timedelta(days=7 * step), 60 + step * 7.13, "LECLERC") for step in range(20)]
    random_shop = [pay(date(2026, 1, 1) + timedelta(days=day), 20 + day, "FNAC") for day in (3, 19, 24, 70, 81, 130)]
    one_off = [pay(date(2026, 1, 1) + timedelta(days=30 * step), amount, "PLOMBIER") for step, amount in enumerate((10, 900, 45))]
    assert find_streams(weekly_shop + random_shop + one_off) == []


def test_a_weekend_and_a_missed_month_do_not_break_the_pace():
    days = [date(2026, 1, 5), date(2026, 2, 5), date(2026, 3, 7), date(2026, 4, 5), date(2026, 5, 4), date(2026, 7, 6), date(2026, 8, 5)]
    stream = only([pay(day, 20, "CANAL") for day in days])
    assert len(stream.payments) == 7 and recurring.next_payment(stream) == date(2026, 9, 5)


def test_payments_a_quarter_apart_are_not_monthly_with_holes():
    assert only(monthly("EAU", [55.0] * 5, rhythm="quarterly")).rhythm.code == "quarterly"


def test_end_of_month_and_next_dates():
    monthly_rhythm = RHYTHMS["monthly"]
    assert add_period(date(2026, 1, 31), monthly_rhythm) == date(2026, 2, 28)
    assert add_period(date(2024, 2, 29), RHYTHMS["yearly"]) == date(2025, 2, 28)
    assert add_period(date(2026, 11, 30), RHYTHMS["quarterly"]) == date(2027, 2, 28)
    stream = only([pay(day, 9, "GAN") for day in (date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31))])
    assert recurring.next_payment(stream) == date(2026, 4, 30)


def test_stopped_only_after_several_missed_periods():
    assert not recurring.is_stopped(date(2026, 1, 1), RHYTHMS["monthly"], date(2026, 4, 1))
    assert recurring.is_stopped(date(2026, 1, 1), RHYTHMS["monthly"], date(2026, 4, 20))
    assert not recurring.is_stopped(date(2025, 1, 1), RHYTHMS["yearly"], date(2026, 3, 1))
    assert recurring.is_stopped(date(2025, 1, 1), RHYTHMS["yearly"], date(2026, 4, 15))


def test_currencies_are_never_mixed():
    euros = monthly("OPENAI", [20.0] * 2)
    dollars = [Payment(item.day + timedelta(days=30 * 2), item.cents, item.key, item.payee, 2, None, item.ids, "USD") for item in monthly("OPENAI", [20.0] * 2)]
    assert find_streams(euros + dollars) == []


def test_a_long_history_is_read_quickly():
    import time

    payments = [pay(date(2022, 1, 1) + timedelta(days=step % 1700), 5 + step % 97, f"MAGASIN {chr(65 + step % 26)}{chr(65 + step % 23)}X") for step in range(20000)]
    start = time.perf_counter()
    find_streams(payments)
    assert time.perf_counter() - start < 5


def test_the_end_of_a_promotion_is_an_increase_once_the_new_price_is_proven():
    payments = monthly("PRLV FREE", [19.99] * 12 + [39.99] * 3, date(2025, 1, 5))
    stream = only(payments)
    facts = stream_facts(stream)
    assert len(stream.payments) == 15 and facts.amount == 3999
    assert [(change.before, change.after) for change in facts.changes] == [(1999, 3999)]
    # Another price that starts long after is another subscription.
    later = monthly("PRLV FREE", [19.99] * 6, date(2025, 1, 5)) + monthly("PRLV FREE", [39.99] * 4, date(2025, 11, 5))
    assert len(find_streams(later)) == 2


def test_labels_cut_at_different_lengths_name_the_same_payee():
    from backend.services.recurring import related

    assert related("ALMA ASSURANCES VIE MUT", "ALMA ASSURANCES VIE MUTUELLE") and related("ABC", "ABC ASSURANCES")
    assert not related("ALMA ASSURANCES VIE MUTUELLE", "ALMA ASSURANCES IARD MUTUELLE")
    assert not related("CARREFOUR MAR", "CARREFOUR MARKET"), "one whole word before a cut one proves nothing"


def on(account, payments):
    """The same payments, from another account."""
    return [replace(item, account_id=account) for item in payments]


def shape(payments):
    """Account, day of the month, price and length of each stream."""
    return sorted((stream.last.account_id, stream.last.day.day, stream.last.cents, len(stream.payments)) for stream in find_streams(payments))


@pytest.mark.parametrize("day", [5, 6, 19])
def test_the_same_price_on_two_accounts_makes_two_streams(day):
    """The fee of a bank on two accounts, the same day or not, before and after a new price."""
    fee = [2.20] * 6 + [2.25]
    payments = monthly("F TENUE DE COMPTE", fee) + on(2, monthly("F TENUE DE COMPTE", fee, date(2026, 1, day)))
    assert shape(payments) == [(1, 5, 225, 7), (2, day, 225, 7)]


def test_bills_of_two_accounts_make_two_streams():
    payments = monthly("ENERGIE SUD", [80, 95, 70, 88, 91]) + on(2, monthly("ENERGIE SUD", [140, 120, 155, 131, 149]))
    assert shape(payments) == [(1, 5, 9100, 5), (2, 5, 14900, 5)]


def test_a_payment_that_moves_or_alternates_between_accounts_is_one_stream():
    moved = monthly("NETFLIX", [13.49] * 4) + on(2, monthly("NETFLIX", [13.49] * 3, date(2026, 5, 5)))
    assert shape(moved) == [(2, 5, 1349, 7)]
    alternated = [replace(item, account_id=1 + index % 2) for index, item in enumerate(monthly("NETFLIX", [13.49] * 8))]
    assert [len(stream.payments) for stream in find_streams(alternated)] == [8]


def test_two_payments_of_the_same_price_in_one_account_are_told_by_their_day():
    first = monthly("FORFAIT MOBILE", [10] * 8 + [11] * 2, date(2025, 3, 5))
    second = monthly("FORFAIT MOBILE", [10] * 8 + [11] * 2, date(2025, 3, 19))
    assert shape(first + second) == [(1, 5, 1100, 10), (1, 19, 1100, 10)]
    # The second one is recent, a weekend moves a date, and one more purchase has the same price.
    recent = monthly("FORFAIT MOBILE", [10] * 9, date(2025, 3, 5)) + monthly("FORFAIT MOBILE", [10] * 4, date(2025, 8, 19))
    recent[3] = replace(recent[3], day=date(2025, 6, 7))
    assert shape(recent + [pay(date(2025, 4, 27), 10, "FORFAIT MOBILE")]) == [(1, 5, 1000, 9), (1, 19, 1000, 4)]


def test_purchases_of_one_price_are_not_read_as_several_subscriptions():
    ticket = [pay(date(2026, 1, 1) + timedelta(days=day), 1.9, "PARKING") for day in (2, 9, 13, 30, 44, 51, 66, 71, 88, 103, 121, 128)]
    coffee = [pay(date(2026, 1, 1) + timedelta(days=step), 1.2, "CAFE DU COIN") for step in range(0, 180, 2) if step % 14 < 9]
    assert find_streams(ticket + coffee) == []
