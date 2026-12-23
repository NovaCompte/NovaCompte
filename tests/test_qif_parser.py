from datetime import date
from pathlib import Path

import pytest

from backend.services.locale_detect import detect_encoding
from backend.services.qif_parser import parse_qif_amount, parse_qif_money

SAMPLE = (
    "!Type:Bank\r\n"
    "D01/01'2024\r\n"
    "T0.00\r\n"
    "CX\r\n"
    "PSolde initial\r\n"
    "L[Compte courant exemple]\r\n"
    "^\r\n"
    "D05/01'2024\r\n"
    "T-30.00\r\n"
    "PCARTE 03/01/24 Restaurant Le Test\r\n"
    "MDejeuner\r\n"
    "LAlimentation:Restaurant\r\n"
    "^\r\n"
    "D06/01'2024\r\n"
    "T-50.00\r\n"
    "PVIR SEPA Vers Compte Epargne\r\n"
    "L[Compte Epargne]\r\n"
    "^\r\n"
    "D07/01'2024\r\n"
    "T-100.00\r\n"
    "PCARTE Multi Achat\r\n"
    "LAlimentation\r\n"
    "SAlimentation:Restaurant\r\n"
    "$-60.00\r\n"
    "SAlimentation\r\n"
    "$-40.00\r\n"
    "^\r\n"
)

MONEY_FILE = Path(__file__).resolve().parent / "fixtures" / "money_export.qif"


def test_parse_qif_money_parses_plain_transaction():
    records = parse_qif_money(SAMPLE)
    plain = records[1]
    assert plain["date"] == date(2024, 1, 5)
    assert plain["amount"] == -30.0
    assert plain["raw_payee"] == "CARTE 03/01/24 Restaurant Le Test"
    assert plain["memo"] == "Dejeuner"
    assert plain["category_path"] == "Alimentation:Restaurant"
    assert plain["transfer_target"] is None
    assert plain["splits"] == []
    assert plain["is_opening_balance"] is False


def test_parse_qif_money_flags_opening_balance_record():
    records = parse_qif_money(SAMPLE)
    assert records[0]["is_opening_balance"] is True
    assert records[0]["raw_payee"] == "Solde initial"


def test_parse_qif_money_parses_bracketed_transfer():
    records = parse_qif_money(SAMPLE)
    transfer = records[2]
    assert transfer["transfer_target"] == "Compte Epargne"
    assert transfer["category_path"] is None


def test_parse_qif_money_parses_splits():
    records = parse_qif_money(SAMPLE)
    split_record = records[3]
    assert split_record["splits"] == [
        {"category_path": "Alimentation:Restaurant", "amount": -60.0},
        {"category_path": "Alimentation", "amount": -40.0},
    ]


def test_parse_qif_money_on_sample_file_matches_verified_counts():
    raw_bytes = MONEY_FILE.read_bytes()
    text = raw_bytes.decode(detect_encoding(raw_bytes))
    records = parse_qif_money(text)

    assert len(records) == 28
    assert sum(1 for r in records if r["is_opening_balance"]) == 1
    assert sum(1 for r in records if r["transfer_target"] is not None) == 5
    assert sum(1 for r in records if r["splits"]) == 2
    assert sum(len(r["splits"]) for r in records) == 5


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("-30.00", -30.0),
        ("-1,234.56", -1234.56),  # Money: comma thousands, dot decimal
        ("1,234", 1234.0),  # three digits after a lone comma: thousands
        ("-139,20", -139.20),  # French bank: decimal comma (C-142)
        ("-0,5", -0.5),
        ("1.234,56", 1234.56),  # dot thousands, comma decimal
        ("1 234,56", 1234.56),  # space thousands
        ("1 234,56", 1234.56),  # narrow no-break space thousands
        ("1.234.567", 1234567.0),
        ("+12,40", 12.40),
    ],
)
def test_parse_qif_amount_reads_both_decimal_separators(raw, expected):
    assert parse_qif_amount(raw) == pytest.approx(expected)


def test_parse_qif_amount_rejects_garbage():
    with pytest.raises(ValueError):
        parse_qif_amount("douze")


def test_parse_qif_money_reads_decimal_comma_amounts_and_splits():
    text = (
        "!Type:Bank\r\n"
        "D14/11/2026\r\n"
        "T-139,20\r\n"
        "PCB SUPERMARCHE DU PARC\r\n"
        "SAlimentation\r\n"
        "$-100,20\r\n"
        "SMaison\r\n"
        "$-39,00\r\n"
        "^\r\n"
    )
    record = parse_qif_money(text)[0]
    assert record["amount"] == pytest.approx(-139.20)
    assert [s["amount"] for s in record["splits"]] == pytest.approx([-100.20, -39.00])
