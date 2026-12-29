"""CSV statements: finding the table, guessing the columns, proving them with the balance (csv_statement).

Every statement here is invented; the layouts are those of real exports.
"""

from datetime import date

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.models import Account, Transaction
from backend.services import csv_statement, import_dispatch
from backend.services.csv_statement import CsvMapping, canonical_date, check_balance, decimal_mark, parse_number
from backend.services.errors import ValidationError

# The amount is called "Solde", like the balance at the end; the balance is the one at the end of the
# value date, so the late operation of 03/06 carries another balance than the rest of its day.
TWO_SOLDE = (
    '\ufeff"Date Opération";"Date Valeur";Libellé;"Libellé Suggéré";Catégorie;"Catégorie Parente";Solde;Commentaire;'
    '"Numéro Compte";"Libellé Compte";Solde;Pointage\n'
    '2026-06-05;2026-06-05;"CARTE 04/06/26 BOULANGERIE CB*0000";Boulangerie;Alimentation;"Vie quotidienne";-4,20;;00012345678;Banque;1070.8;Non\n'
    '2026-06-04;2026-06-04;"VIR SALAIRE";Salaire;Salaires;Revenus;"1 100,00";;00012345678;Banque;1075;Non\n'
    '2026-06-03;2026-06-03;"CARTE 02/06/26 LIBRAIRIE CB*0000";Librairie;Livres;"Vie quotidienne";-20,00;;00012345678;Banque;-25;Non\n'
    '2026-06-03;2026-06-01;"PRLV ASSURANCE";Assurance;Assurances;"Vie quotidienne";-30,00;;00012345678;Banque;25;Non\n'
    '2026-06-02;2026-06-02;"CARTE 01/06/26 CAFE CB*0000";Cafe;Alimentation;"Vie quotidienne";-5,00;;00012345678;Banque;25;Non\n'
    '2026-06-01;2026-06-01;"RETRAIT";Retrait;Retraits;"Vie quotidienne";-70,00;;00012345678;Banque;30;Non\n'
).encode("utf-8")

SIGNED_DEBIT = (
    "Date;Date de valeur;Débit;Crédit;Libellé;Solde\r\n"
    "05/01/2026;05/01/2026;;5,00;VIR UN;105,00\r\n"
    "16/01/2026;16/01/2026;-1 000,50;;PRLV DEUX;-895,50\r\n"
    "20/01/2026;20/01/2026;;1 200,00;VIR TROIS;304,50\r\n"
).encode("cp1252")


def _read(raw: bytes, mapping: CsvMapping | None = None):
    table = csv_statement.read_table(raw)
    if mapping is None:
        mapping, sure = csv_statement.guess_mapping(table)
    else:
        sure = True
    return mapping, sure, csv_statement.read_operations(table, mapping) if mapping else None


def _amounts(reading):
    return [record["amount"] for record in reading.records]


def test_amount_named_like_the_balance_is_found_by_the_balance_itself():
    mapping, sure, reading = _read(TWO_SOLDE)
    assert (mapping.amount, mapping.balance, mapping.date, mapping.label, mapping.account) == (6, 10, 0, 2, 8)
    assert sure and reading.balance_check["matched"] == reading.balance_check["steps"] == 4
    assert _amounts(reading) == [-4.2, 1100, -20, -30, -5, -70]
    assert (reading.closing_balance, reading.closing_date) == (1070.8, date(2026, 6, 5))


def test_debit_and_credit_columns_already_signed():
    mapping, sure, reading = _read(SIGNED_DEBIT)
    assert (mapping.debit, mapping.credit, mapping.balance) == (2, 3, 5) and sure
    assert _amounts(reading) == [5, -1000.5, 1200]
    assert reading.closing_balance == 304.5 and reading.records[0]["raw_payee"] == "VIR UN"


def test_unsigned_debits_become_expenses_and_the_lines_above_the_table_are_left_out():
    raw = (
        "Téléchargement du 12/06/2026;\r\n\r\nM. DUPONT JEAN\r\nCompte de Dépôt n° 12345678901;\r\n"
        "Solde au 11/06/2026 1 234,56 €\r\n\r\n"
        "Date;Libellé;Débit euros;Crédit euros;\r\n"
        '10/06/2026;"PAIEMENT PAR CARTE    \nX0000 EPICERIE 09/06   ";12,30;;\r\n'
        '09/06/2026;"VIREMENT EN VOTRE FAVEUR";;250,00;\r\n'
    ).encode("cp1252")
    mapping, sure, reading = _read(raw)
    assert sure and _amounts(reading) == [-12.3, 250]
    assert reading.records[0]["raw_payee"] == "PAIEMENT PAR CARTE X0000 EPICERIE 09/06"


def test_a_file_without_a_header():
    raw = b"01/06/2026;-12,00;Carte;;CB CAFE DES ARTS\n02/06/2026;50,00;Virement;;VIR SEPA MARTIN\n13/06/2026;-8,00;Carte;;CB KIOSQUE DE LA GARE\n"
    table = csv_statement.read_table(raw)
    assert table.header is None and table.names()[0] == "Colonne 1"
    mapping, sure, reading = _read(raw)
    assert (mapping.date, mapping.amount, mapping.label) == (0, 1, 4) and sure
    assert _amounts(reading) == [-12, 50, -8]


def test_comma_delimiter_dots_and_english_names():
    raw = (
        "Booking Date,Value Date,Partner Name,Type,Payment Reference,Amount (EUR)\n"
        '2026-06-01,2026-06-01,"Shop, The",Card,,-1234.50\n2026-06-13,2026-06-14,ACME,Income,June,"2,000.00"\n'
    ).encode()
    mapping, _, reading = _read(raw)
    assert (mapping.date, mapping.label, mapping.amount) == (0, 2, 5)
    assert _amounts(reading) == [-1234.5, 2000] and reading.records[0]["raw_payee"] == "Shop, The"


def test_american_dates_are_read_month_first_and_unclear_ones_are_reported():
    _, _, reading = _read(b"Date;Libelle;Montant\n06/25/2026;A B;-1,00\n06/02/2026;C D;-2,00\n")
    assert [str(record["date"]) for record in reading.records] == ["2026-06-25", "2026-06-02"]
    unclear = b"Date;Libelle;Montant\n05/06/2026;A B;-1,00\n06/06/2026;C D;-2,00\n"
    mapping, _, reading = _read(unclear)
    assert reading.dates_ambiguous and str(reading.records[0]["date"]) == "2026-06-05"
    _, _, reading = _read(unclear, mapping.model_copy(update={"date_order": "mdy"}))
    assert not reading.dates_ambiguous and str(reading.records[0]["date"]) == "2026-05-06"


def test_a_card_statement_with_positive_purchases_can_be_inverted():
    mapping, _, _ = _read(b"Date;Libelle;Montant\n14/06/2026;CAFE;3,00\n15/06/2026;AVOIR;-9,00\n")
    _, _, reading = _read(b"Date;Libelle;Montant\n14/06/2026;CAFE;3,00\n15/06/2026;AVOIR;-9,00\n", mapping.model_copy(update={"invert": True}))
    assert _amounts(reading) == [-3, 9]


def test_a_row_that_cannot_be_read_is_reported_and_a_total_is_not():
    raw = (
        "Date;Libelle;Montant\n14/06/2026;CAFE;-3,00\n15/06/2026;BAR; THE;-5,00\n"
        "16/06/2026;THE;-2,00\nmontant inconnu;ECLAIR;-1,00\nTotal des operations;;\nDocument sans valeur;;\n"
    ).encode()
    _, _, reading = _read(raw)
    assert _amounts(reading) == [-3, -2]
    assert [row["line"] for row in reading.unread] == [3, 5]


def test_a_missing_operation_shows_where_the_balance_stops_following():
    rows = [f"{day:02d}/06/2026;OPERATION {day};-1,00;{100 - day},00" for day in range(1, 29) if day != 14]
    _, sure, reading = _read(("Date;Libelle;Montant;Solde\n" + "\n".join(rows) + "\n").encode())
    assert sure and reading.balance_check["gaps"] == [date(2026, 6, 15)]


def test_without_any_amount_column_the_user_must_choose():
    assert _read(b"Date;Libelle;Solde\n14/06/2026;CAFE;97,00\n15/06/2026;THE;98,50\n")[:2] == (None, False)


def test_two_unnamed_amounts_are_doubtful():
    raw = b"14/06/2026;CAFE;-3,00;1,10\n15/06/2026;THE;-5,00;1,20\n"
    mapping, sure, _ = _read(raw)
    assert mapping is not None and not sure


@pytest.mark.parametrize("raw", [b"", b"a;b;c\n1;2;3\n", b"Date;Libelle;Montant\n", b"!Type:Bank\nD01/06/2026\nT-3\n^\n", b"\x00\x01;\x02"])
def test_not_a_csv_statement(raw):
    assert not csv_statement.is_csv(raw)


@pytest.mark.parametrize(("text", "expected"), [
    ("2026-06-01", "2026-06-01"), ("2026-06-01 10:11:12", "2026-06-01"), ("20260601", "2026-06-01"),
    ("1/6/26", "1/6/26"), ("01.06.2026", "01/06/2026"), ("01-06-2026 09:00", "01/06/2026"),
    ("1 juin 2026", "2026-06-01"), ("28 déc. 2026", "2026-12-28"), ("28 Dec 2026", "2026-12-28"),
    ("2026-02-31", None), ("45/99/2026", None), ("12,50", None), ("", None), ("00012345678", None), ("3 rue 2026", None)])
def test_date_cells(text, expected):
    assert canonical_date(text) == expected


@pytest.mark.parametrize(("cells", "values"), [
    (["1 234,50", "-3,00"], [1234.5, -3]), (["1,234", "2,000.50"], [1234, 2000.5]), (["1.234", "2,5"], [1234, 2.5]),
    (["1,234", "5"], [1234, 5]), (["(12,50)", "7,00-", "\u22123,10 €", "EUR 4,00"], [-12.5, -7, -3.1, 4]),
    (["1.234.567", "2"], [1234567, 2]), (["+5", ".50"], [5, 0.5])])
def test_numbers_are_read_with_the_mark_of_their_column(cells, values):
    mark = decimal_mark(cells)
    assert [parse_number(cell, mark) for cell in cells] == values


def test_numbers_that_contradict_each_other_are_not_read():
    assert decimal_mark(["12,50", "12.50"]) is None
    assert parse_number("1e999", ".") is None and parse_number("abc", ",") is None
    assert parse_number("9" * 30, ",") is None


def test_balance_going_backward_in_time_and_too_short_to_tell():
    days = [date(2026, 6, 3), date(2026, 6, 2), date(2026, 6, 1)]
    check = check_balance(days, [-1, -2, 5], [102, 103, 105])
    assert (check["matched"], check["closing_balance"]) == (2, 102)
    assert check_balance(days[:1], [1], [1]) is None
    assert check_balance(days, [-1, -2, 5], [102, None, 105]) is None


@pytest.mark.parametrize("values", [
    {"date": 0, "label": 1}, {"date": 0, "label": 1, "amount": 2, "debit": 3}, {"date": 0, "label": 0, "amount": 2},
    {"date": -1, "label": 1, "amount": 2}, {"date": 0, "label": 1, "amount": 2, "other": 3}])
def test_impossible_choice_of_columns_is_refused(values):
    with pytest.raises(ValueError):
        CsvMapping.model_validate(values)


# ---- Through the import ----


@pytest.fixture
def session():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        session.add(Account(id=1, name="Courant", type="courant", opening_date=date(2026, 1, 1)))
        session.commit()
        yield session


def _stored(session):
    return [(str(t.date), t.amount, t.payee) for t in session.exec(select(Transaction).order_by(Transaction.id)).all()]


def test_import_then_import_again_only_finds_duplicates_and_remembers_the_columns(session):
    analysis = import_dispatch.analyze_import(session, 1, "releve.csv", TWO_SOLDE)
    assert analysis["csv"]["origin"] == "guessed" and analysis["csv"]["balance_check"]["proven"]
    assert (analysis["ledger_balance"], analysis["ledger_balance_date"]) == (1070.8, "2026-06-05")
    assert analysis["summary"]["new"] == 6 and analysis["date_notice"] is None

    result = import_dispatch.commit_import(session, analysis["token"])
    assert result["summary"]["new"] == 6
    assert _stored(session)[1] == ("2026-06-04", 1100.0, "VIR SALAIRE")

    again = import_dispatch.analyze_import(session, 1, "releve.csv", TWO_SOLDE)
    assert again["csv"]["origin"] == "remembered"
    assert again["summary"]["duplicates"] == 6 and again["summary"]["new"] == 0


def test_a_statement_already_imported_as_qif_is_recognized_in_csv(session):
    qif = b"!Type:Bank\nD16/01/2026\nT-1000.50\nPPRLV DEUX\n^\n"
    import_dispatch.commit_import(session, import_dispatch.analyze_import(session, 1, "a.qif", qif)["token"])
    assert import_dispatch.analyze_import(session, 1, "a.csv", SIGNED_DEBIT)["summary"]["duplicates"] == 1


def test_chosen_columns_are_used_by_the_commit_and_remembered(session):
    raw = b"Date;Libelle;Detail;Montant\n14/06/2026;CB;CAFE DES ARTS;3,00\n15/06/2026;CB;LIBRAIRIE;4,00\n"
    first = import_dispatch.analyze_import(session, 1, "carte.csv", raw)
    chosen = CsvMapping(date=0, label=2, amount=3, invert=True)
    second = import_dispatch.analyze_csv_columns(session, first["token"], chosen)
    assert second["token"] == first["token"] and second["csv"]["origin"] == "chosen"
    import_dispatch.commit_import(session, second["token"])
    assert _stored(session) == [("2026-06-14", -3.0, "CAFE DES ARTS"), ("2026-06-15", -4.0, "LIBRAIRIE")]
    assert import_dispatch.analyze_import(session, 1, "carte.csv", raw)["csv"]["mapping"]["invert"] is True


def test_a_file_with_two_accounts_waits_for_the_choice(session):
    raw = TWO_SOLDE.replace(b"VIR SALAIRE\";Salaire;Salaires;Revenus;\"1 100,00\";;00012345678", b"VIR SALAIRE\";Salaire;Salaires;Revenus;\"1 100,00\";;00099999999")
    # Without the salary the balances of the first account do not follow: the names decide nothing, the user does.
    mapping = CsvMapping(date=0, label=2, amount=6, account=8)
    analysis = import_dispatch.analyze_import(session, 1, "deux.csv", raw, mapping)
    assert analysis["csv"]["accounts"] == ["00012345678", "00099999999"] and analysis["lines"] == []
    with pytest.raises(ValidationError, match="colonnes"):
        import_dispatch.commit_import(session, analysis["token"])
    picked = import_dispatch.analyze_csv_columns(session, analysis["token"], mapping.model_copy(update={"account_value": "00099999999"}))
    assert [line["payee"] for line in picked["lines"]] == ["VIR SALAIRE"]


def test_missing_columns_keep_the_file_waiting_then_a_column_outside_the_file_is_refused(session):
    raw = b"Date;Libelle;Solde\n14/06/2026;CAFE;97,00\n15/06/2026;THE;98,50\n"
    analysis = import_dispatch.analyze_import(session, 1, "x.csv", raw)
    assert analysis["csv"]["origin"] == "missing" and analysis["csv"]["mapping"] is None
    assert analysis["csv"]["columns"][1] == {"index": 1, "name": "Libelle", "samples": ["CAFE", "THE"]}
    with pytest.raises(ValidationError, match="Colonne inconnue"):
        import_dispatch.analyze_csv_columns(session, analysis["token"], CsvMapping(date=0, label=1, amount=9))
    with pytest.raises(FileNotFoundError):
        import_dispatch.analyze_csv_columns(session, "0" * 32, CsvMapping(date=0, label=1, amount=2))


def test_an_excel_workbook_and_an_empty_csv_say_what_to_do(session):
    with pytest.raises(ValidationError, match="classeur Excel"):
        import_dispatch.analyze_import(session, 1, "releve.xlsx", b"PK\x03\x04rest")
    with pytest.raises(ValidationError, match="aucune opération trouvée"):
        import_dispatch.analyze_import(session, 1, "releve.csv", b"Date;Libelle;Montant\n")


def test_a_damaged_memory_of_the_columns_is_ignored(session):
    from backend.models import Setting

    table = csv_statement.read_table(SIGNED_DEBIT)
    for value in ("pas du json", "[1]", '{"%s": {"date": 0}}' % csv_statement.signature(table),
                  '{"%s": {"date": 0, "label": 1, "amount": 40}}' % csv_statement.signature(table)):
        session.merge(Setting(key=csv_statement.FORMATS_KEY, value=value))
        session.commit()
        assert csv_statement.remembered_mapping(session, table) is None


def test_the_memory_keeps_the_latest_layouts_only(session, monkeypatch):
    monkeypatch.setattr(csv_statement, "MAX_FORMATS", 2)
    tables = [csv_statement.read_table(f"Date;Libelle{n};Montant\n14/06/2026;CAFE;3,00\n".encode()) for n in "abc"]
    for table in tables:
        csv_statement.remember_mapping(session, table, CsvMapping(date=0, label=1, amount=2))
    session.commit()
    assert [csv_statement.remembered_mapping(session, table) is not None for table in tables] == [False, True, True]


@pytest.mark.parametrize(("text", "amounts", "unread"), [
    # A delimiter inside the label of the very first operation.
    ("Date;Libelle;Montant\n28/12/2026;LOYER; DECEMBRE;-800,00\n20/12/2026;EDF;-60,00\n15/12/2026;SFR;-20,00\n", [-60, -20], 1),
    # The empty last cell is left out on every debit.
    ("Date;Libelle;Debit;Credit\n28/12/2026;LOYER;800,00\n20/12/2026;EDF;60,00\n15/12/2026;PAIE;;2000,00\n10/12/2026;SFR;20,00\n",
     [-800, -60, 2000, -20], 0),
    # Without a header.
    ("28/12/2026;LOYER; DECEMBRE;-800,00\n20/12/2026;EDF;-60,00\n15/12/2026;SFR;-20,00\n", [-60, -20], 1),
])
def test_the_first_operations_are_never_dropped_in_silence(text, amounts, unread):
    _, _, reading = _read(text.encode())
    assert _amounts(reading) == amounts and len(reading.unread) == unread


def test_what_the_bank_writes_above_the_header_stays_out():
    raw = "Compte;00012345678;EUR\nSolde au;28/12/2026;1 234,56\nDate;Libelle;Montant\n28/12/2026;EDF;-60,00\n20/12/2026;SFR;-20,00\n"
    _, sure, reading = _read(raw.encode())
    assert sure and _amounts(reading) == [-60, -20] and reading.unread == []


def test_amounts_without_a_sign_are_read_with_the_direction_or_left_to_the_user():
    rows = "28/12/2026;LOYER;800,00;D\n20/12/2026;EDF;60,00;D\n15/12/2026;PAIE;2000,00;C\n"
    mapping, sure, reading = _read(f"Date;Libelle;Montant;Sens\n{rows}".encode())
    assert mapping.direction == 3 and sure and _amounts(reading) == [-800, -60, 2000]
    # A direction that says nothing: reported.
    table = csv_statement.read_table(f"Date;Libelle;Montant;Sens\n{rows}14/12/2026;SFR;20,00;?\n".encode())
    reading = csv_statement.read_operations(table, mapping)
    assert _amounts(reading) == [-800, -60, 2000] and len(reading.unread) == 1
    # A card statement: nothing says that these are expenses.
    mapping, sure, reading = _read("Date;Libelle;Montant\n28/12/2026;RESTO;30,00\n20/12/2026;LIVRES;12,50\n".encode())
    assert mapping.amount == 2 and not sure
    described = csv_statement.describe(csv_statement.read_table(b"Date;L;M\n28/12/2026;RESTO;30,00\n"), mapping, reading, "doubtful")
    assert described["only_income"] is True


def test_a_date_of_debit_is_not_the_column_of_the_debits():
    raw = (
        "Date operation;Date de debit;Libelle;Montant;Credit restant\n"
        "28/12/2026;31/12/2026;RESTO;-30,00;970,00\n20/12/2026;31/12/2026;LIVRES;-12,50;1000,00\n"
    )
    mapping, _, reading = _read(raw.encode())
    assert mapping.debit is None and _amounts(reading) == [-30, -12.5]
