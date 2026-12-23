"""Securities added to the demo base for the end-to-end tests, through the REST API.

The demo base (scripts/make_demo.py) has two years of invented household operations and two
portfolio accounts of its own (PEA, life insurance). This adds two more, fixed and small, that
the tests read by name and that cover the remaining cases: shares and an ETF with prices over two years (periods, annual return), a
dividend, a partial sale, a security sold in full ("Titres vendus"), a fund at unknown cost
(partial totals), a bond quoted in percent and a euro fund. Every figure is invented.
"""

import httpx

PEA = "PEA essai"
CT = "Compte-titres essai"

# name -> instrument body
INSTRUMENTS = {
    "Air Liquide": {"name": "Air Liquide", "isin": "FR0000120073", "kind": "action", "symbol": "AI.PA"},
    "ETF Monde": {"name": "ETF Monde", "isin": "LU1681043599", "kind": "etf", "symbol": "CW8.PA"},
    "FCPE Avenir": {"name": "FCPE Avenir", "kind": "fonds"},
    "Obligation 2030": {"name": "Obligation 2030", "kind": "obligation", "quoted_in_percent": True},
    "Fonds euros Sérénité": {"name": "Fonds euros Sérénité", "kind": "fonds_euros"},
    "Société Vendue": {"name": "Société Vendue", "kind": "action"},
}

# (account, instrument, body) in date order
OPERATIONS = [
    (PEA, "Air Liquide", {"date": "2024-03-15", "kind": "buy", "quantity": "20", "unit_price": "150", "fees": "5"}),
    (PEA, "ETF Monde", {"date": "2024-06-10", "kind": "buy", "quantity": "10", "unit_price": "400", "fees": "3"}),
    (PEA, "FCPE Avenir", {"date": "2025-01-02", "kind": "statement", "quantity": "100"}),
    (PEA, "Air Liquide", {"date": "2025-09-01", "kind": "sell", "quantity": "5", "unit_price": "180", "fees": "2"}),
    (CT, "Obligation 2030", {"date": "2025-02-03", "kind": "buy", "quantity": "1000", "unit_price": "1.02", "fees": "4"}),
    (CT, "Fonds euros Sérénité", {"date": "2024-01-05", "kind": "statement", "quantity": "3000", "cost": "3000"}),
    (CT, "Société Vendue", {"date": "2024-04-02", "kind": "buy", "quantity": "30", "unit_price": "50", "fees": "2"}),
    (CT, "Société Vendue", {"date": "2025-10-06", "kind": "sell", "quantity": "30", "unit_price": "62", "fees": "2"}),
]

# instrument -> [(date, price)]
PRICES = {
    "Air Liquide": [("2024-11-27", "158"), ("2025-11-26", "171"), ("2026-08-27", "176"), ("2026-10-30", "179"),
                    ("2026-11-20", "180.5"), ("2026-11-26", "182")],
    "ETF Monde": [("2024-11-27", "430"), ("2025-11-26", "470"), ("2026-08-27", "505"), ("2026-11-26", "520")],
    "FCPE Avenir": [("2025-11-26", "26.4"), ("2026-10-30", "28.5")],
    "Obligation 2030": [("2026-11-02", "1.035")],
    "Fonds euros Sérénité": [("2026-11-26", "1")],
}


def seed_placements(client: httpx.Client) -> dict:
    """Create the two portfolio accounts and their securities; return {"accounts": {...}, "instruments": {...}} ids."""
    accounts = {}
    for name, cash in ((PEA, 12000), (CT, 8000)):
        response = client.post("/accounts", json={
            "name": name, "type": "investment", "opening_date": "2024-01-01",
            "opening_balance": cash, "has_portfolio": True,
        })
        response.raise_for_status()
        accounts[name] = response.json()["id"]
    instruments = {}
    for name, body in INSTRUMENTS.items():
        response = client.post("/portfolio/instruments", json=body)
        response.raise_for_status()
        instruments[name] = response.json()["id"]
    for account, instrument, body in OPERATIONS:
        response = client.post(f"/portfolio/accounts/{accounts[account]}/operations",
                               json={**body, "instrument_id": instruments[instrument]})
        response.raise_for_status()
    prices = [{"instrument_id": instruments[name], "date": day, "price": price}
              for name, rows in PRICES.items() for day, price in rows]
    client.put("/portfolio/prices/dated", json={"prices": prices}).raise_for_status()
    for account, instrument, day, amount, payee in (
        (PEA, "Air Liquide", "2025-05-20", 58.0, "Dividende Air Liquide"),
        (PEA, "ETF Monde", "2026-03-02", 12.5, "Distribution ETF Monde"),
        (CT, "Obligation 2030", "2026-02-03", 35.0, "Coupon Obligation 2030"),
        (CT, "Société Vendue", "2025-06-12", 21.0, "Dividende Société Vendue"),
    ):
        client.post("/transactions", json={
            "account_id": accounts[account], "date": day, "amount": amount, "payee": payee,
            "instrument_id": instruments[instrument],
        }).raise_for_status()
    return {"accounts": accounts, "instruments": instruments}
