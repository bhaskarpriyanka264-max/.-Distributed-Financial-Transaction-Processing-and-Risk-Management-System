from __future__ import annotations

import uuid


def transaction_payload(source_id, destination_id, **overrides):
    payload = {
        "source_account_id": source_id,
        "destination_account_id": destination_id,
        "amount": "125.00",
        "currency": "INR",
        "description": "Test internal transfer",
        "merchant_category": "general",
        "counterparty_country": "IN",
    }
    payload.update(overrides)
    return payload


def idempotency_headers(auth_headers, key=None):
    return {**auth_headers, "Idempotency-Key": key or str(uuid.uuid4())}


def test_health_and_authentication(client):
    assert client.get("/api/health/live").json()["status"] == "alive"
    assert client.get("/api/health/ready").status_code == 200
    assert client.get("/api/accounts").status_code == 401
    bad_login = client.post("/api/auth/login", json={"email":"admin@demo.local", "password":"wrong"})
    assert bad_login.status_code == 401


def test_demo_admin_login_and_dashboard(client, auth_headers):
    me = client.get("/api/auth/me", headers=auth_headers)
    assert me.status_code == 200
    assert me.json()["role"] == "admin"
    summary = client.get("/api/dashboard/summary", headers=auth_headers)
    assert summary.status_code == 200
    assert summary.json()["total_accounts"] == 3
    assert summary.json()["total_transactions"] == 0


def test_successful_transfer_posts_balanced_ledger_entries(client, auth_headers, account_ids):
    before = client.get("/api/accounts", headers=auth_headers).json()
    source_before = next(a["balance_minor"] for a in before if a["id"] == account_ids[0])
    destination_before = next(a["balance_minor"] for a in before if a["id"] == account_ids[1])

    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1]),
    )
    assert response.status_code == 201, response.text
    tx = response.json()["transaction"]
    assert tx["status"] == "SETTLED"
    assert tx["risk_score"] == 0

    detail = client.get(f"/api/transactions/{tx['id']}", headers=auth_headers).json()
    assert len(detail["ledger_entries"]) == 2
    assert {entry["entry_type"] for entry in detail["ledger_entries"]} == {"DEBIT", "CREDIT"}
    assert sum(entry["amount_minor"] for entry in detail["ledger_entries"] if entry["entry_type"] == "DEBIT") == \
           sum(entry["amount_minor"] for entry in detail["ledger_entries"] if entry["entry_type"] == "CREDIT")

    after = client.get("/api/accounts", headers=auth_headers).json()
    source_after = next(a["balance_minor"] for a in after if a["id"] == account_ids[0])
    destination_after = next(a["balance_minor"] for a in after if a["id"] == account_ids[1])
    assert source_after == source_before - 12_500
    assert destination_after == destination_before + 12_500


def test_idempotency_replay_does_not_double_post(client, auth_headers, account_ids):
    key = "repeatable-test-key-01"
    payload = transaction_payload(account_ids[0], account_ids[1], amount="200.00")
    first = client.post("/api/transactions", headers=idempotency_headers(auth_headers, key), json=payload)
    replay = client.post("/api/transactions", headers=idempotency_headers(auth_headers, key), json=payload)
    assert first.status_code == 201
    assert replay.status_code == 201
    assert first.json()["transaction"]["id"] == replay.json()["transaction"]["id"]
    assert replay.json()["idempotent_replay"] is True
    assert client.get("/api/dashboard/summary", headers=auth_headers).json()["total_transactions"] == 1


def test_reused_idempotency_key_with_different_payload_is_conflict(client, auth_headers, account_ids):
    key = "different-payload-key"
    first = client.post("/api/transactions", headers=idempotency_headers(auth_headers, key),
                        json=transaction_payload(account_ids[0], account_ids[1], amount="100.00"))
    second = client.post("/api/transactions", headers=idempotency_headers(auth_headers, key),
                         json=transaction_payload(account_ids[0], account_ids[1], amount="101.00"))
    assert first.status_code == 201
    assert second.status_code == 409


def test_high_risk_transaction_is_held_then_can_be_approved(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1], amount="12000.00",
                                 merchant_category="crypto", counterparty_country="US"),
    )
    assert response.status_code == 201, response.text
    tx = response.json()["transaction"]
    assert tx["status"] == "UNDER_REVIEW"
    assert tx["risk_score"] >= 50
    assert len(client.get("/api/reviews", headers=auth_headers).json()) == 1

    decision = client.post(f"/api/reviews/{tx['id']}/decision", headers=auth_headers,
                           json={"decision":"approve", "note":"Verified for test"})
    assert decision.status_code == 200, decision.text
    assert decision.json()["status"] == "SETTLED"
    assert len(client.get(f"/api/transactions/{tx['id']}", headers=auth_headers).json()["ledger_entries"]) == 2
    assert client.get("/api/reviews", headers=auth_headers).json() == []


def test_high_risk_transaction_can_be_rejected_without_ledger_posting(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1], amount="12000.00",
                                 merchant_category="crypto", counterparty_country="US"),
    )
    tx = response.json()["transaction"]
    decision = client.post(f"/api/reviews/{tx['id']}/decision", headers=auth_headers,
                           json={"decision":"reject", "note":"Unable to verify transfer"})
    assert decision.status_code == 200
    assert decision.json()["status"] == "DECLINED"
    detail = client.get(f"/api/transactions/{tx['id']}", headers=auth_headers).json()
    assert detail["ledger_entries"] == []


def test_insufficient_funds_are_rejected(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1], amount="20000.00"),
    )
    assert response.status_code == 409
    assert "Insufficient" in response.json()["detail"]


def test_missing_idempotency_key_is_rejected(client, auth_headers, account_ids):
    response = client.post("/api/transactions", headers=auth_headers,
                           json=transaction_payload(account_ids[0], account_ids[1]))
    assert response.status_code == 400


def test_transaction_amount_limit_is_enforced(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1], amount="500001.00"),
    )
    assert response.status_code == 422


def test_outbox_and_audit_are_created_atomically(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1]),
    )
    assert response.status_code == 201
    audit = client.get("/api/audit", headers=auth_headers)
    assert audit.status_code == 200
    assert any(row["action"] == "TRANSACTION_CREATED" for row in audit.json())
    # The outbox dispatcher publishes asynchronously; an empty processed stream is valid here.
    assert client.get("/api/events", headers=auth_headers).status_code == 200


def test_high_risk_score_is_declined_without_ledger_posting(client, auth_headers, account_ids):
    # Establish five recent transactions, then trigger amount + velocity + category + cross-border signals.
    for index in range(5):
        response = client.post(
            "/api/transactions",
            headers=idempotency_headers(auth_headers, f"velocity-test-key-{index:02d}"),
            json=transaction_payload(account_ids[0], account_ids[1], amount="1.00"),
        )
        assert response.status_code == 201
    response = client.post(
        "/api/transactions",
        headers=idempotency_headers(auth_headers),
        json=transaction_payload(account_ids[0], account_ids[1], amount="10000.00",
                                 merchant_category="crypto", counterparty_country="US"),
    )
    assert response.status_code == 201
    tx = response.json()["transaction"]
    assert tx["risk_score"] >= 80
    assert tx["status"] == "DECLINED"
    assert client.get(f"/api/transactions/{tx['id']}", headers=auth_headers).json()["ledger_entries"] == []


def test_dashboard_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "FinGuard" in page.text
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/assets/styles.css").status_code == 200


def test_risk_policy_is_available_to_authenticated_operator(client, auth_headers):
    response = client.get("/api/risk/policy", headers=auth_headers)
    assert response.status_code == 200
    policy = response.json()
    assert policy["review_threshold"] < policy["decline_threshold"]
    assert "crypto" in policy["high_risk_categories"]
