from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.database import get_db_session
from backend.main import app
from backend.models import Account, Transaction
from backend.schemas import PivotParams
from backend.services.pivot import pivot_to_csv, run_pivot


def _result(compare: bool = False, label: str = "Alimentation", level: int = 0) -> dict:
    row = {
        "key": "cat:1",
        "label": label,
        "level": level,
        "parent_key": None,
        "values": {"2024-01": -10.5, "2024-02": -20.0},
        "total": -30.5,
        "count": 2,
        "monthly_average": -15.25,
        "compare_total": None,
        "delta": None,
        "delta_pct": None,
    }
    result = {
        "currency": "EUR",
        "start": "2024-01-01",
        "end": "2024-02-29",
        "columns": [
            {"key": "2024-01", "label": "janv. 2024"},
            {"key": "2024-02", "label": "fevr. 2024"},
        ],
        "sections": [
            {
                "key": "expense",
                "label": "Dépenses",
                "sign": -1,
                "rows": [row],
                "column_totals": {"2024-01": -10.5, "2024-02": -20.0},
                "total": -30.5,
                "count": 2,
                "monthly_average": -15.25,
                "compare_total": None,
                "delta": None,
                "delta_pct": None,
            }
        ],
        "column_totals": {"2024-01": -10.5, "2024-02": -20.0},
        "grand_total": -30.5,
        "grand_count": 2,
        "compare": None,
    }
    if compare:
        row.update({"compare_total": -40.0, "delta": 9.5, "delta_pct": 23.8})
        result["sections"][0].update({"compare_total": -40.0, "delta": 9.5, "delta_pct": 23.8})
        result["compare"] = {"start": "2023-11-01", "end": "2023-12-31", "grand_total": -40.0}
    return result


def test_csv_header_and_bom():
    text = pivot_to_csv(_result())

    assert text.startswith(chr(0xFEFF))
    lines = text[1:].split("\r\n")
    assert lines[0] == "Libellé;janv. 2024;fevr. 2024;Total;Moyenne mensuelle"
    assert text.endswith("\r\n")


def test_csv_decimal_comma_and_indent():
    text = pivot_to_csv(_result(label="Courses", level=2))

    lines = text[1:].split("\r\n")
    assert lines[2] == "    Courses;-10,50;-20,00;-30,50;-15,25"
    assert lines[4] == "Solde;-10,50;-20,00;-30,50;"


def test_csv_quotes_semicolon_in_label():
    text = pivot_to_csv(_result(label="A;B"))

    assert '"A;B";-10,50' in text
    quoted = pivot_to_csv(_result(label='Dit "oui"'))
    assert '"Dit ""oui""";-10,50' in quoted


def test_csv_compare_columns():
    text = pivot_to_csv(_result(compare=True))

    lines = text[1:].split("\r\n")
    assert lines[0].endswith(";Total;Moyenne mensuelle;Période comparée;Écart;Écart %")
    assert lines[2] == "Alimentation;-10,50;-20,00;-30,50;-15,25;-40,00;9,50;23,80"
    assert lines[4] == "Solde;-10,50;-20,00;-30,50;;-40,00;9,50;23,80"


def test_csv_compare_total_row_without_percent_when_compare_zero():
    result = _result(compare=True)
    result["compare"]["grand_total"] = 0.0
    result["sections"][0]["rows"][0]["delta_pct"] = None

    lines = pivot_to_csv(result)[1:].split("\r\n")

    assert lines[2].endswith(";9,50;")
    assert lines[4] == "Solde;-10,50;-20,00;-30,50;;0,00;-30,50;"


def test_csv_neutralizes_formula_labels():
    for label in ("=HYPERLINK(1)", "+1", "-x", "@a"):
        lines = pivot_to_csv(_result(label=label))[1:].split("\r\n")
        assert lines[2].startswith(f"'{label};-10,50;")

    nested = pivot_to_csv(_result(label="=x", level=1))[1:].split("\r\n")
    assert nested[2].startswith("  '=x;-10,50;")

    for label in ("\tx", "\rx"):
        text = pivot_to_csv(_result(label=label))
        assert f"'{label}" in text


def test_csv_neutralizes_formula_column_labels():
    result = _result()
    result["columns"][0]["label"] = "=SUM(A1)"
    result["columns"][1]["label"] = "@Compte"

    header = pivot_to_csv(result)[1:].split("\r\n")[0]

    assert header == "Libellé;'=SUM(A1);'@Compte;Total;Moyenne mensuelle"


def test_csv_keeps_negative_amounts_unchanged():
    lines = pivot_to_csv(_result(label="Courses", level=0))[1:].split("\r\n")

    assert lines[2] == "Courses;-10,50;-20,00;-30,50;-15,25"
    assert lines[4] == "Solde;-10,50;-20,00;-30,50;"
    assert "'-" not in "\r\n".join(lines)


@pytest.fixture
def client(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_export_route_headers(client: TestClient):
    response = client.post(
        "/reports/pivot/export",
        json={"period": "custom", "date_from": "2024-01-01", "date_to": "2024-12-31"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == 'attachment; filename="etat.csv"'
    assert response.content.startswith("\ufeffLibellé;".encode())


def test_csv_section_title_and_total_lines():
    lines = pivot_to_csv(_result(compare=True))[1:].split("\r\n")

    assert lines[1] == "Dépenses"
    assert lines[3] == "Total Dépenses;-10,50;-20,00;-30,50;-15,25;-40,00;9,50;23,80"
    assert lines[4] == "Solde;-10,50;-20,00;-30,50;;-40,00;9,50;23,80"


def test_csv_never_writes_a_negative_zero(tmp_path: Path):
    """An expense column without any line is an empty sum: its display sign must not make it
    "-0,00", which Excel shows as such."""
    engine = create_engine(f"sqlite:///{tmp_path / 'zero.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        account = Account(name="A", type="courant", opening_date=date(2024, 1, 1))
        session.add(account)
        session.commit()
        for day, amount in ((date(2024, 1, 5), -10.1), (date(2024, 3, 5), -0.2), (date(2024, 3, 6), 0.2)):
            session.add(Transaction(account_id=account.id, date=day, amount=amount, raw_payee="X", payee="X"))
        session.commit()
        params = PivotParams(
            period="custom", date_from=date(2024, 1, 1), date_to=date(2024, 3, 31), compare="previous_year"
        )
        result = run_pivot(session, params)

    assert "-0,00" not in pivot_to_csv(result)
    for section in result["sections"]:
        for value in [*section["column_totals"].values(), section["total"], section["monthly_average"]]:
            assert str(value) != "-0.0"
