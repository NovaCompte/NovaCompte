"""Tests of the bank answer to OFX conversion (no database, no network)."""

import itertools
from datetime import date

from backend.services.bank_statement import (
    build_statement,
    skipped_notice,
    statement_to_ofx,
)
from backend.services.ofx_parser import is_ofx, parse_ofx

TODAY = date(2026, 12, 10)
_counter = itertools.count(1)


def tx(label=("LIBELLE",), reference="auto", status="BOOK", booking="2026-12-09", value=None,
       amount="10.00", indicator="DBIT", currency="EUR"):
    """Build a bank transaction; reference="auto" gives each call a distinct one."""
    if reference == "auto":
        reference = f"REF{next(_counter):08d}"
    out = {
        "status": status,
        "transaction_amount": {"amount": amount, "currency": currency},
        "credit_debit_indicator": indicator,
        "remittance_information": list(label),
    }
    if reference is not None:
        out["entry_reference"] = reference
    if booking:
        out["booking_date"] = booking
    if value:
        out["value_date"] = value
    return out


DEBIT = tx(label=["CARTE 07/12/26 LIDL            2 CB*4372"], reference="12345678901", amount="32.38")
CREDIT = tx(label=["VIR SEPA MLE", "MARGOT LAMBERT"], reference="12345678902", booking="2026-12-02",
            amount="750.00", indicator="CRDT")
PENDING_NEGATIVE_DBIT = tx(status="OTHR", booking=None, amount="-5.00")
USD_LINE = tx(currency="USD")
BOOK_WITHOUT_DATE = tx(booking=None)
CLBD = {"name": "Solde", "balance_type": "CLBD", "reference_date": "2026-12-10",
        "balance_amount": {"amount": "558.18", "currency": "EUR"}}
XPCD = {"name": "Prevu", "balance_type": "XPCD", "reference_date": "2026-12-11",
        "balance_amount": {"amount": "500.00", "currency": "EUR"}}


def test_booked_lines_become_ofx_lines_that_parse_ofx_reads_back():
    statement = build_statement([DEBIT, CREDIT], [XPCD, CLBD], "EUR", date(2026, 12, 10))
    raw = statement_to_ofx(statement)
    parsed = parse_ofx(raw.decode("cp1252"))
    assert is_ofx(raw)
    assert [(t["date"], t["amount"], t["fitid"], t["name"]) for t in parsed["transactions"]] == [
        (date(2026, 12, 9), -32.38, "12345678901", "CARTE 07/12/26 LIDL 2 CB*4372"),
        (date(2026, 12, 2), 750.0, "12345678902", "VIR SEPA MLE"),
    ]
    assert [t["memo"] for t in parsed["transactions"]] == [None, "MARGOT LAMBERT"]
    assert parsed["ledger_balance"] == 558.18 and parsed["ledger_balance_date"] == date(2026, 12, 10)


def test_pending_foreign_and_undated_lines_are_skipped_and_counted():
    statement = build_statement([DEBIT, PENDING_NEGATIVE_DBIT, USD_LINE, BOOK_WITHOUT_DATE], [], "EUR", TODAY)
    assert len(statement.lines) == 1 and statement.skipped == {"pending": 1, "currency": 1, "undated": 1, "unreadable": 0}
    assert skipped_notice(statement.skipped) == (
        "Lignes écartées : 1 opération en attente, 1 en devise étrangère, 1 sans date."
    )
    assert skipped_notice({"pending": 0, "currency": 0, "undated": 0, "unreadable": 0}) is None
    assert skipped_notice({"pending": 2, "currency": 1, "undated": 0}) == (
        "Lignes écartées : 2 opérations en attente, 1 en devise étrangère."
    )
    assert skipped_notice({"pending": 0, "currency": 1, "undated": 0}) == "Lignes écartées : 1 en devise étrangère."


def test_value_date_is_used_when_booking_date_is_missing_and_balance_defaults():
    statement = build_statement([tx(booking=None, value="2026-12-08")], [XPCD], "EUR", TODAY)
    assert statement.lines[0]["date"] == date(2026, 12, 8)
    assert statement.ledger_balance is not None and statement.ledger_date == date(2026, 12, 11)
    undated_balance = dict(CLBD)
    undated_balance.pop("reference_date")
    assert build_statement([], [undated_balance], "EUR", TODAY).ledger_date == TODAY


def test_awkward_labels_and_references_still_give_a_readable_file():
    odd = [tx(label=["<b>A</b>\r\nB"]), tx(label=[]), tx(label=["Œuvre 漢"]), tx(reference=None), tx(reference=None)]
    statement = build_statement(odd, [], "EUR", TODAY)
    parsed = parse_ofx(statement_to_ofx(statement).decode("cp1252"))["transactions"]
    assert [t["name"] for t in parsed][:3] == ["bA/b B", "(sans libellé)", "Œuvre ?"]
    fitids = [t["fitid"] for t in parsed]
    assert len(set(fitids)) == 5 and all(fitids)


def test_computed_ids_are_stable_from_one_read_to_the_next():
    first = build_statement([tx(reference=None), tx(reference=None)], [], "EUR", TODAY)
    again = build_statement([tx(reference=None), tx(reference=None)], [], "EUR", TODAY)
    assert [l["fitid"] for l in first.lines] == [l["fitid"] for l in again.lines]
    assert first.lines[0]["fitid"] != first.lines[1]["fitid"]


def test_repeated_reference_keeps_the_first_and_computes_the_others():
    statement = build_statement([tx(reference="R1"), tx(reference="R1")], [], "EUR", TODAY)
    assert statement.lines[0]["fitid"] == "R1" and statement.lines[1]["fitid"].startswith("nm-")


def test_no_transaction_gives_a_valid_empty_file():
    assert parse_ofx(statement_to_ofx(build_statement([], [], "EUR", TODAY)).decode("cp1252"))["transactions"] == []


def _with_amount(amount_key_value):
    """A BOOK line whose transaction_amount carries the given amount (or none when the value is a sentinel)."""
    line = tx()
    if amount_key_value == "MISSING":
        del line["transaction_amount"]["amount"]
    else:
        line["transaction_amount"]["amount"] = amount_key_value
    return line


def test_lines_with_missing_or_unreadable_amount_are_counted_not_written():
    lines = [_with_amount("MISSING"), _with_amount("abc"), _with_amount(""), _with_amount(None), _with_amount("NaN"), tx()]
    statement = build_statement(lines, [], "EUR", TODAY)
    assert len(statement.lines) == 1 and statement.skipped["unreadable"] == 5
    assert skipped_notice(statement.skipped) == "Lignes écartées : 5 au montant illisible."
    both = {"pending": 1, "currency": 0, "undated": 0, "unreadable": 2}
    assert skipped_notice(both) == "Lignes écartées : 1 opération en attente, 2 au montant illisible."


def test_unreadable_balance_falls_back_to_next_readable_one_or_none():
    bad_clbd = {"balance_type": "CLBD", "balance_amount": {"amount": "abc", "currency": "EUR"}}
    no_amount = {"balance_type": "OTHR", "balance_amount": {"currency": "EUR"}}
    statement = build_statement([], [bad_clbd, no_amount, XPCD], "EUR", TODAY)
    assert str(statement.ledger_balance) == "500.00" and statement.ledger_date == date(2026, 12, 11)
    empty = build_statement([], [bad_clbd, no_amount], "EUR", TODAY)
    assert empty.ledger_balance is None and empty.ledger_date is None
    assert b"LEDGERBAL" not in statement_to_ofx(empty)


def test_unsafe_references_are_replaced_by_computed_ids():
    refs = ["A<B", "line\nbreak", "", " pad ", "ok-1_2.3/4:5"]
    statement = build_statement([tx(reference=r) for r in refs], [], "EUR", TODAY)
    fitids = [l["fitid"] for l in statement.lines]
    assert [f.startswith("nm-") for f in fitids] == [True, True, True, True, False]
    assert fitids[4] == "ok-1_2.3/4:5" and len(set(fitids)) == 5


def test_debit_with_negative_amount_stays_negative():
    statement = build_statement([tx(amount="-12.50", indicator="DBIT")], [], "EUR", TODAY)
    assert str(statement.lines[0]["amount"]) == "-12.50"


def memo_and_name(*lines):
    """Name and memo written for one booked line whose remittance information is `lines`."""
    statement = build_statement([tx(label=lines)], [], "EUR", TODAY)
    parsed = parse_ofx(statement_to_ofx(statement).decode("cp1252"))["transactions"][0]
    return parsed["name"], parsed["memo"]


def test_label_is_the_first_line_and_the_memo_keeps_the_useful_following_lines():
    # Shapes seen at Boursorama on 10/12/2026 (names and numbers invented): the first line is
    # the only one the bank gives for older operations, so it alone makes a stable label.
    assert memo_and_name("VIR SEPA MME DUPONT CLAIRE", "VIR. DE MME DUPONT CLAIRE", "VIR. DE MME DUPONT CLAIRE",
                         "Loyer janvier", "R\u00e9f : SCT406182026120200787012842") == (
        "VIR SEPA MME DUPONT CLAIRE", "Loyer janvier")
    assert memo_and_name("PRLV SEPA ASSUREUR DU SUD", "ASSURANCE HABITATION -ECHEANCE 12/2026",
                         "CACP.332713750.2043", "RUM ++000000000000000000003789737908PCK") == (
        "PRLV SEPA ASSUREUR DU SUD", "ASSURANCE HABITATION -ECHEANCE 12/2026")
    assert memo_and_name("VIR SEPA M. MARTIN PAUL", "M. MARTIN PAUL", "Virement de M. Martin Paul",
                         "Ref AGRIFRPP835C01202612020306025197368") == ("VIR SEPA M. MARTIN PAUL", None)


def test_technical_lines_alone_give_no_memo():
    assert memo_and_name("PRLV SEPA EAUX DE LA VILLE", "RUM:XX405636971SEPA/ICS:FR89ZZZ85BF1B-00",
                         "08810418720260713000002", "03175N2202682318664039", "RUM XX405636971SEPA") == (
        "PRLV SEPA EAUX DE LA VILLE", None)
    assert memo_and_name("CARTE 07/12/26 LIDL 2 CB*4372") == ("CARTE 07/12/26 LIDL 2 CB*4372", None)


def test_memo_is_cleaned_and_capped():
    name, memo = memo_and_name("VIR SEPA X", "<b>motif</b>", "suite " + "y" * 400)
    assert name == "VIR SEPA X"
    assert memo.startswith("bmotif/b suite yyy") and len(memo) == 255


def test_the_label_does_not_depend_on_how_many_lines_the_bank_sends():
    # The long read of 10/12/2026 gave one line, the short one five, for the same operation.
    short = build_statement([tx(label=["PRLV SEPA EAUX", "RUM X1"], reference=None)], [], "EUR", TODAY)
    long = build_statement([tx(label=["PRLV SEPA EAUX"], reference=None)], [], "EUR", TODAY)
    assert short.lines[0]["name"] == long.lines[0]["name"]
    assert short.lines[0]["fitid"] == long.lines[0]["fitid"]
