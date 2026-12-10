from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import create_app


@pytest.fixture
def wallet(tmp_path):
    database = tmp_path / "wallet.sqlite3"
    with TestClient(create_app(database)) as client:
        yield client, database


def create_account(client):
    response = client.post("/accounts", json={})
    assert response.status_code == 201
    assert response.json()["balance_paise"] == 0
    return response.json()["account_id"]


def transfer_body(client, amount):
    source, destination = (create_account(client) for _ in range(2))
    response = client.post(f"/accounts/{source}/deposits", json={"amount_paise": 500})
    assert response.status_code == 200
    assert response.json()["balance_paise"] == 500
    return {"from_account_id": source, "to_account_id": destination, "amount_paise": amount}


def assert_balances(client, body, source_balance, destination_balance):
    for role, expected in (("from", source_balance), ("to", destination_balance)):
        account = body[f"{role}_account_id"]
        response = client.get(f"/accounts/{account}/balance")
        assert response.status_code == 200
        assert response.json() == {"account_id": account, "balance_paise": expected}


def test_successful_transfer(wallet):
    client, database = wallet
    body = transfer_body(client, 200)
    response = client.post("/transfers", json=body)
    assert response.status_code == 200
    transfer_id = response.json()["transfer_id"]
    assert response.json() == {
        **body, "transfer_id": transfer_id, "from_balance_paise": 300, "to_balance_paise": 200
    }
    assert_balances(client, body, 300, 200)
    with closing(connect(database)) as connection:
        assert connection.execute(
            "SELECT id, from_account_id, to_account_id, amount_paise FROM transfers"
        ).fetchall() == [(transfer_id, body["from_account_id"], body["to_account_id"], 200)]


def test_refused_transfer(wallet):
    client, database = wallet
    body = transfer_body(client, 501)
    response = client.post("/transfers", json=body)
    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "INSUFFICIENT_FUNDS",
            "message": "The source account has insufficient funds.",
        }
    }
    assert_balances(client, body, 500, 0)
    with closing(connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transfers").fetchone() == (0,)


@pytest.mark.parametrize("amount", ["100", 1.0, True, False, 0, 1_000_000_001])
def test_invalid_amounts(wallet, amount):
    client, _ = wallet
    body = transfer_body(client, amount)
    source = body["from_account_id"]
    for response in (
        client.post(f"/accounts/{source}/deposits", json={"amount_paise": amount}),
        client.post("/transfers", json=body),
    ):
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert_balances(client, body, 500, 0)


def test_maximum_amount(wallet):
    client, _ = wallet
    body = transfer_body(client, 1_000_000_000)
    source = body["from_account_id"]
    response = client.post(f"/accounts/{source}/deposits", json={"amount_paise": body["amount_paise"]})
    assert response.status_code == 200
    assert client.post("/transfers", json=body).status_code == 200
    assert_balances(client, body, 500, 1_000_000_000)


def test_missing_destination_leaves_source_untouched(wallet):
    client, database = wallet
    body = transfer_body(client, 200)
    body["to_account_id"] = "00000000-0000-0000-0000-000000000000"
    response = client.post("/transfers", json=body)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"
    source = body["from_account_id"]
    assert client.get(f"/accounts/{source}/balance").json()["balance_paise"] == 500
    with closing(connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transfers").fetchone() == (0,)
