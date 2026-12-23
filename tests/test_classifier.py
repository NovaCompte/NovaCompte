from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import backend.database as db_module
from backend.main import app
from backend.models import Account, Category, Transaction
from backend.services import classifier
from backend.services.classifier import MIN_TRAINING, NaiveBayes, classify, evaluate, tokenize


@pytest.fixture(autouse=True)
def fresh_cache():
    classifier.reset_cache()
    yield
    classifier.reset_cache()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db(client):
    with Session(db_module.engine) as session:
        yield session


def add(session, obj):
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


@pytest.fixture
def account(db) -> Account:
    return add(db, Account(name="Courant", type="courant", opening_date=date(2026, 1, 1)))


def make_category(db, name, **kwargs) -> Category:
    return add(db, Category(name=name, kind="depense", **kwargs))


def make_tx(db, account, payee, category, day=0, **kwargs) -> Transaction:
    return add(
        db,
        Transaction(
            account_id=account.id,
            date=date(2026, 1, 1) + timedelta(days=day),
            amount=-10.0,
            raw_payee=payee,
            payee=payee,
            normalized_payee=payee,
            category_id=category.id if category else None,
            **kwargs,
        ),
    )


def seed_families(db, account, courses, train, n=30):
    for i in range(n):
        make_tx(db, account, f"CARREFOUR MARKET {i:03d} PARIS", courses, day=i)
        make_tx(db, account, f"SNCF {i:03d} BILLET", train, day=i)


def test_tokenize_drops_digits_and_short_words():
    assert tokenize("PRLV FREE MOBILE 0612", "Forfait") == [
        "PRLV", "FREE", "MOBILE", "PRLV_FREE", "FREE_MOBILE", "m:FORFAIT",
    ]


def test_predict_unknown_tokens_empty():
    model = NaiveBayes()
    model.fit([(["A", "B"], 1), (["C"], 2)])
    assert model.predict(["ZZZ"]) == []
    assert model.predict([]) == []


def test_predict_probabilities_sum_to_one():
    model = NaiveBayes()
    model.fit([(["A", "B"], 1), (["A", "C"], 2), (["D"], 3)])
    result = model.predict(["A", "B"])
    assert sum(p for _, p in result) == pytest.approx(1.0)
    assert [p for _, p in result] == sorted((p for _, p in result), reverse=True)
    assert result[0][0] == 1


def test_classify_learns_payee_family(db, account):
    courses = make_category(db, "Courses")
    train = make_category(db, "Train")
    seed_families(db, account, courses, train)
    category_id, confidence = classify(db, "CARREFOUR CITY", None)
    assert category_id == courses.id
    assert 0.5 < confidence <= 1.0
    assert classify(db, "SNCF BILLET", None)[0] == train.id


def test_classifier_inactive_below_20(db, account):
    courses = make_category(db, "Courses")
    for i in range(MIN_TRAINING - 1):
        make_tx(db, account, f"CARREFOUR MARKET {i}", courses, day=i)
    assert classify(db, "CARREFOUR MARKET", None) is None


def test_classify_returns_none_for_unseen_tokens(db, account):
    courses = make_category(db, "Courses")
    for i in range(MIN_TRAINING):
        make_tx(db, account, f"CARREFOUR MARKET {i}", courses, day=i)
    assert classify(db, "ZZZZ QQQQ", None) is None


def test_cache_retrains_after_recategorization(db, account):
    courses = make_category(db, "Courses")
    train = make_category(db, "Train")
    seed_families(db, account, courses, train)
    assert classify(db, "SNCF BILLET", None)[0] == train.id
    for tx in db.exec(select(Transaction).where(Transaction.payee.like("SNCF%"))).all():
        tx.category_id = courses.id
    db.commit()
    assert classify(db, "SNCF BILLET", None)[0] == courses.id


def test_archived_category_not_learned(db, account):
    courses = make_category(db, "Courses")
    old = make_category(db, "Ancienne", is_archived=True)
    for i in range(MIN_TRAINING):
        make_tx(db, account, f"CARREFOUR MARKET {i}", courses, day=i)
    for i in range(MIN_TRAINING):
        make_tx(db, account, f"BOULANGERIE DUPONT {i}", old, day=i)
    assert classify(db, "BOULANGERIE DUPONT", None) is None
    assert classify(db, "CARREFOUR MARKET", None)[0] == courses.id


def test_split_and_transfer_not_learned(db, account):
    courses = make_category(db, "Courses")
    for i in range(MIN_TRAINING - 1):
        make_tx(db, account, f"CARREFOUR MARKET {i}", courses, day=i)
    make_tx(db, account, "CARREFOUR SPLIT", courses, is_split=True)
    make_tx(db, account, "CARREFOUR VIR", courses, is_transfer=True)
    assert classify(db, "CARREFOUR MARKET", None) is None


def test_evaluate_chronological_split(db, account):
    courses = make_category(db, "Courses")
    train = make_category(db, "Train")
    seed_families(db, account, courses, train, n=20)
    result = evaluate(db)
    assert result["train_size"] == 36
    assert result["test_size"] == 4
    assert [row["threshold"] for row in result["rows"]] == [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]
    first = result["rows"][0]
    assert first["coverage"] == 1.0
    assert first["precision"] == 1.0
    # evaluate never fills the module cache
    assert classifier._CACHE == {}


def test_evaluate_not_enough_data_message(db, account):
    courses = make_category(db, "Courses")
    for i in range(5):
        make_tx(db, account, f"CARREFOUR {i}", courses, day=i)
    assert evaluate(db) == {
        "train_size": 5,
        "test_size": 0,
        "rows": [],
        "message": "Pas assez d'opérations catégorisées (20 minimum).",
    }


def test_evaluate_route(client, db, account):
    courses = make_category(db, "Courses")
    train = make_category(db, "Train")
    seed_families(db, account, courses, train, n=20)
    response = client.get("/classifier/evaluate")
    assert response.status_code == 200
    body = response.json()
    assert body["train_size"] == 36 and body["test_size"] == 4
    assert len(body["rows"]) == 7


def test_classifier_output_not_used_for_training(db, account):
    courses = make_category(db, "Courses")
    for i in range(MIN_TRAINING - 1):
        make_tx(db, account, f"CARREFOUR MARKET {i}", courses, day=i)
    for i in range(10):
        make_tx(db, account, f"CARREFOUR AUTO {i}", courses, day=i, category_source="classifier")
    # 19 trusted rows only: the 10 auto-classified rows do not count.
    assert classifier.get_model(db) is None
    # NULL (legacy) sources still train.
    make_tx(db, account, "CARREFOUR LEGACY", courses, day=40, category_source=None)
    make_tx(db, account, "CARREFOUR RULE", courses, day=41, category_source="rule")
    assert classifier.get_model(db) is not None


def test_evaluate_ignores_classifier_output(db, account):
    courses = make_category(db, "Courses")
    train = make_category(db, "Train")
    seed_families(db, account, courses, train, n=20)
    for i in range(10):
        make_tx(db, account, f"CARREFOUR AUTO {i}", courses, day=100 + i, category_source="classifier")
    result = evaluate(db)
    assert result["train_size"] == 36
    assert result["test_size"] == 4
