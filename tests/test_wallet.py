from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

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


def test_create_account_replays_same_account(wallet):
    client, database = wallet
    headers = {"Idempotency-Key": "create-account"}
    original = client.post("/accounts", json={}, headers=headers)
    replay = client.post("/accounts", json={}, headers=headers)
    assert original.status_code == replay.status_code == 201
    assert original.json() == replay.json()
    with closing(connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone() == (1,)


def test_deposit_replays_snapshot_and_rejects_different_request(wallet):
    client, _ = wallet
    source, other = (create_account(client) for _ in range(2))
    url = f"/accounts/{source}/deposits"
    headers = {"Idempotency-Key": "deposit"}
    original = client.post(url, json={"amount_paise": 500}, headers=headers)
    assert original.status_code == 200
    assert client.post(url, json={"amount_paise": 100}).status_code == 200
    replay = client.post(url, json={"amount_paise": 500}, headers=headers)
    assert replay.status_code == 200
    assert replay.json() == original.json() == {"account_id": source, "balance_paise": 500}

    conflicts = (
        client.post(url, json={"amount_paise": 501}, headers=headers),
        client.post(f"/accounts/{other}/deposits", json={"amount_paise": 500}, headers=headers),
        client.post("/accounts", json={}, headers=headers),
    )
    for response in conflicts:
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert client.get(f"/accounts/{source}/balance").json()["balance_paise"] == 600
    assert client.get(f"/accounts/{other}/balance").json()["balance_paise"] == 0


def test_invalid_requests_do_not_reserve_keys(wallet):
    client, _ = wallet
    body = transfer_body(client, 200)
    headers = {"Idempotency-Key": "transfer"}
    invalid_bodies = (
        {**body, "amount_paise": "200"},
        {**body, "to_account_id": body["from_account_id"]},
    )
    for invalid_body in invalid_bodies:
        assert client.post("/transfers", json=invalid_body, headers=headers).status_code == 400
    assert client.post("/transfers", json=body, headers=headers).status_code == 200
    assert client.post("/transfers", json=invalid_bodies[0], headers=headers).status_code == 400
    assert_balances(client, body, 300, 200)


@pytest.mark.parametrize("key", ["", "two words", "x" * 129])
def test_invalid_idempotency_key(wallet, key):
    client, database = wallet
    response = client.post("/accounts", json={}, headers={"Idempotency-Key": key})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    with closing(connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM idempotency_requests").fetchone() == (0,)


def test_transfer_refusal_replays_after_deposit(wallet):
    client, _ = wallet
    body = transfer_body(client, 600)
    headers = {"Idempotency-Key": "refused"}
    original = client.post("/transfers", json=body, headers=headers)
    assert original.status_code == 409
    assert original.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    source = body["from_account_id"]
    assert client.post(f"/accounts/{source}/deposits", json={"amount_paise": 100}).status_code == 200
    replay = client.post("/transfers", json=body, headers=headers)
    assert replay.status_code == original.status_code
    assert replay.json() == original.json()
    assert client.post(
        "/transfers", json=body, headers={"Idempotency-Key": "new-transfer"}
    ).status_code == 200
    assert_balances(client, body, 0, 600)


def test_simultaneous_transfers_with_same_key_apply_once(wallet):
    client, database = wallet
    body = transfer_body(client, 200)
    headers = {"Idempotency-Key": "simultaneous-transfer"}
    ready = Barrier(2)

    def send_transfer(payload):
        ready.wait(timeout=5)
        return client.post("/transfers", json=payload, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(send_transfer, body)
        second = pool.submit(send_transfer, dict(reversed(list(body.items()))))
        original, replay = first.result(timeout=15), second.result(timeout=15)

    assert original.status_code == replay.status_code == 200
    assert original.json() == replay.json()
    assert_balances(client, body, 300, 200)
    with closing(connect(database)) as connection:
        assert connection.execute("SELECT id FROM transfers").fetchall() == [
            (original.json()["transfer_id"],)
        ]
        assert connection.execute("SELECT COUNT(*) FROM idempotency_requests").fetchone() == (1,)

    source = body["from_account_id"]
    assert client.post(f"/accounts/{source}/deposits", json={"amount_paise": 50}).status_code == 200
    later_replay = client.post("/transfers", json=body, headers=headers)
    assert later_replay.status_code == 200
    assert later_replay.json() == original.json()
    assert_balances(client, body, 350, 200)


def test_key_storage_failure_rolls_back_transfer(wallet):
    client, database = wallet
    body = transfer_body(client, 200)
    headers = {"Idempotency-Key": "retry-after-failure"}
    with closing(connect(database)) as connection, connection:
        connection.execute(
            "CREATE TRIGGER fail_key_insert BEFORE INSERT ON idempotency_requests "
            "BEGIN SELECT RAISE(ABORT, 'test key storage failure'); END"
        )

    response = client.post("/transfers", json=body, headers=headers)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert_balances(client, body, 500, 0)
    with closing(connect(database)) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM transfers").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM idempotency_requests").fetchone() == (0,)
        connection.execute("DROP TRIGGER fail_key_insert")

    assert client.post("/transfers", json=body, headers=headers).status_code == 200
    assert_balances(client, body, 300, 200)


def test_concurrent_transfers_conserve_balances(wallet):
    client, database = wallet
    source = create_account(client)
    destinations = [create_account(client) for _ in range(8)]
    amount = 200
    initial_balance = 500
    deposit = client.post(
        f"/accounts/{source}/deposits", json={"amount_paise": initial_balance}
    )
    assert deposit.status_code == 200
    ready = Barrier(len(destinations))

    def transfer(destination):
        ready.wait(timeout=10)
        return client.post(
            "/transfers",
            json={"from_account_id": source, "to_account_id": destination, "amount_paise": amount},
        )

    with ThreadPoolExecutor(max_workers=len(destinations)) as pool:
        responses = list(pool.map(transfer, destinations, timeout=20))

    outcomes = Counter(
        (response.status_code, response.json().get("error", {}).get("code"))
        for response in responses
    )
    expected_successes = initial_balance // amount
    assert outcomes == {
        (200, None): expected_successes,
        (409, "INSUFFICIENT_FUNDS"): len(destinations) - expected_successes,
    }

    def balance(account_id):
        response = client.get(f"/accounts/{account_id}/balance")
        assert response.status_code == 200
        return response.json()["balance_paise"]

    source_balance = balance(source)
    assert source_balance == initial_balance % amount
    total_balance = source_balance
    expected_records = set()
    for destination, response in zip(destinations, responses, strict=True):
        destination_balance = balance(destination)
        total_balance += destination_balance
        if response.status_code == 200:
            assert destination_balance == amount
            expected_records.add((response.json()["transfer_id"], source, destination, amount))
        else:
            assert destination_balance == 0

    assert total_balance == initial_balance
    with closing(connect(database)) as connection:
        records = connection.execute(
            "SELECT id, from_account_id, to_account_id, amount_paise FROM transfers"
        ).fetchall()
    assert len(records) == expected_successes
    assert set(records) == expected_records


def test_wallet_and_idempotency_survive_app_restart(tmp_path):
    database = tmp_path / "wallet.sqlite3"
    headers = {"Idempotency-Key": "transfer-before-restart"}
    with TestClient(create_app(database)) as client:
        body = transfer_body(client, 200)
        original = client.post("/transfers", json=body, headers=headers)
        assert original.status_code == 200
        saved_response = original.json()

    expected_records = [
        (saved_response["transfer_id"], body["from_account_id"], body["to_account_id"], 200)
    ]
    read_records = "SELECT id, from_account_id, to_account_id, amount_paise FROM transfers"
    with TestClient(create_app(database)) as restarted_client:
        assert_balances(restarted_client, body, 300, 200)
        with closing(connect(database)) as connection:
            assert connection.execute(read_records).fetchall() == expected_records

        replay = restarted_client.post("/transfers", json=body, headers=headers)
        assert replay.status_code == 200
        assert replay.json() == saved_response
        assert_balances(restarted_client, body, 300, 200)
        with closing(connect(database)) as connection:
            assert connection.execute(read_records).fetchall() == expected_records


def test_validation_errors_identify_the_wrong_field(wallet):
    client, _ = wallet
    account = create_account(client)
    invalid_amount = client.post(f"/accounts/{account}/deposits", json={"amount_paise": "100"})
    assert invalid_amount.status_code == 400
    assert invalid_amount.json() == {
        "error": {
            "code": "INVALID_REQUEST",
            "message": "amount_paise must be a whole number between 1 and 1000000000.",
        }
    }

    invalid_account = client.get("/accounts/invalid/balance")
    assert invalid_account.status_code == 400
    assert invalid_account.json()["error"]["message"] == "account_id must be a valid UUID."

    missing_amount = client.post(f"/accounts/{account}/deposits", json={})
    assert missing_amount.status_code == 400
    assert missing_amount.json()["error"]["message"] == "amount_paise is required."
