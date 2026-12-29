import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from appstoreserverlibrary.signed_data_verifier import (
    VerificationException,
    VerificationStatus,
)
from starlette.testclient import TestClient

import ios_premium as premium
import storage
import store_v2

PROD = "/v1/premium/notifications/production"
SANDBOX = "/v1/premium/notifications/sandbox"
REVIEW = "/sandbox/v1/premium"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "unused")
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", "Sandbox")
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("IOS_APP_APPLE_ID", "123")
    monkeypatch.setenv("APPLE_BUNDLE_ID", "app.advantace.ios")
    monkeypatch.setenv("IOS_PRODUCT_MONTHLY", "M")
    monkeypatch.setenv("IOS_PRODUCT_YEARLY", "Y")
    monkeypatch.delenv("IOS_PREMIUM_ENABLED", raising=False)
    monkeypatch.delenv("IOS_STORE_FORWARD_V2", raising=False)
    check = Mock()
    monkeypatch.setattr(premium, "verifier", lambda: check)
    check.verify_and_decode_notification.return_value = SimpleNamespace(
        version="2.0",
        notificationUUID=str(uuid4()),
        rawNotificationType="TEST",
        rawSubtype=None,
        signedDate=123,
        data=None,
    )
    check.verify_and_decode_app_transaction.return_value = SimpleNamespace(
        appAppleId=123
    )
    actor = Mock(status_code=200)
    actor.json.return_value = {"player_id": 42}
    monkeypatch.setattr(store_v2.requests, "get", Mock(return_value=actor))
    return check, actor


@pytest.mark.parametrize(
    "env,path,wrong", [("Production", PROD, SANDBOX), ("Sandbox", SANDBOX, PROD)]
)
def test_verified_test_and_replay(isolated, monkeypatch, env, path, wrong):
    check, _ = isolated
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", env)
    client = TestClient(store_v2.create_app())
    assert storage.DB_PATH.name == env + ".sqlite3"
    payload = {"signedPayload": "test"}
    assert client.post(wrong, json=payload).status_code == 404
    assert client.post(path, json={}).status_code == 400
    for _ in range(2):
        assert client.post(path, json=payload).status_code == 204
    with storage._connect() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM notifications WHERE kind='TEST'"
            ).fetchone()[0]
            == 1
        )
    assert client.get(REVIEW).status_code == (404 if env == "Production" else 401)
    for reason, status in [
        (VerificationStatus.INVALID_ENVIRONMENT, 400),
        (VerificationStatus.INVALID_APP_IDENTIFIER, 400),
        (VerificationStatus.RETRYABLE_VERIFICATION_FAILURE, 503),
    ]:
        check.verify_and_decode_notification.side_effect = VerificationException(reason)
        assert client.post(path, json=payload).status_code == status


def test_sandbox_session_and_refund(isolated):
    check, actor = isolated
    client = TestClient(store_v2.create_app())
    session = REVIEW + "/session"
    proof = {"signedAppTransaction": "test"}
    assert client.post(session, json=proof).status_code == 401
    client.headers["Authorization"] = "Bearer mock"
    assert client.get(REVIEW).status_code == 403
    check.verify_and_decode_app_transaction.side_effect = VerificationException(
        VerificationStatus.INVALID_ENVIRONMENT
    )
    assert client.post(session, json=proof).status_code == 400
    assert client.get(REVIEW).status_code == 403
    check.verify_and_decode_app_transaction.side_effect = None
    state = client.post(session, json=proof).json()
    assert state["videosLeft"] == 1 and not premium.enabled()
    assert client.get(REVIEW).json() == state
    now = int(time.time() * 1000)
    tx = SimpleNamespace(
        appAccountToken=UUID(state["accountToken"]),
        originalTransactionId="1",
        transactionId="1",
        productId="Y",
        purchaseDate=now - 10000,
        expiresDate=now + 86400000,
        signedDate=now,
        revocationDate=None,
        isUpgraded=False,
        rawOfferDiscountType="FREE_TRIAL",
    )
    check.verify_and_decode_transaction.return_value = tx
    result = client.post(
        REVIEW + "/transactions", json={"signedTransaction": "value"}
    ).json()
    assert result["plan"] == "yearly" and result["videosLeft"] is None
    message = check.verify_and_decode_notification.return_value
    message.rawNotificationType = "REFUND"
    message.data = SimpleNamespace(
        appAppleId=123, signedTransactionInfo="tx", signedRenewalInfo="renewal"
    )
    check.verify_and_decode_renewal_info.return_value = SimpleNamespace(
        originalTransactionId="1"
    )
    tx.revocationDate = now
    tx.signedDate += 100
    payload = {"signedPayload": "refund"}
    for method in (
        check.verify_and_decode_transaction,
        check.verify_and_decode_renewal_info,
    ):
        method.side_effect = VerificationException(
            VerificationStatus.INVALID_ENVIRONMENT
        )
        assert client.post(SANDBOX, json=payload).status_code == 400
        assert client.get(REVIEW).json()["plan"] == "yearly"
        method.side_effect = None
    assert client.post(SANDBOX, json=payload).status_code == 204
    assert client.get(REVIEW).json() == state
    actor.status_code = 401
    assert client.get(REVIEW).status_code == 401
    actor.status_code = 200
    with storage._connect() as db:
        db.execute("UPDATE grants SET expires=0")
    assert client.get(REVIEW).status_code == 403


def test_production_receipt_does_not_grant_access(isolated, monkeypatch):
    check, _ = isolated
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", "Production")
    client = TestClient(store_v2.create_app())
    message = check.verify_and_decode_notification.return_value
    message.rawNotificationType = "SUBSCRIBED"
    message.data = SimpleNamespace(
        appAppleId=123, signedTransactionInfo="tx", signedRenewalInfo=None
    )
    check.verify_and_decode_transaction.return_value = SimpleNamespace(
        originalTransactionId="1",
        transactionId="2",
        productId="M",
        expiresDate=456,
        revocationDate=None,
        appAccountToken=uuid4(),
    )
    assert client.post(PROD, json={"signedPayload": "test"}).status_code == 204
    with storage._connect() as db:
        assert tuple(
            db.execute("SELECT kind,tx,outcome FROM notifications").fetchone()
        ) == ("SUBSCRIBED", "2", "recorded")
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='ios_transactions'"
        ).fetchone()


def test_v2_fails_closed_outside_dedicated_environment(isolated, monkeypatch):
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", "Xcode")
    with pytest.raises(RuntimeError):
        store_v2.create_app()
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", "Production")
    monkeypatch.setenv("IOS_PREMIUM_ENABLED", "1")
    with pytest.raises(RuntimeError):
        store_v2.create_app()


ACCESS = REVIEW + "/analysis-access"


@pytest.mark.parametrize(
    "product,trial,plan",
    [("M", False, "monthly"), ("Y", False, "yearly"), ("Y", True, "yearly")],
)
def test_analysis_access_only_checks_entitlement(
    isolated, monkeypatch, product, trial, plan
):
    check, actor = isolated
    client = TestClient(store_v2.create_app())
    assert client.get(ACCESS).status_code == 401
    client.headers["Authorization"] = "Bearer mock"
    assert client.get(ACCESS).status_code == 403
    state = client.post(
        REVIEW + "/session", json={"signedAppTransaction": "test"}
    ).json()
    assert state["videosLeft"] == 1
    denied = dict(
        wouldAllowWithExhaustedQuota=False,
        executionEnabled=False,
        plan=None,
        expiresAt=None,
    )

    def verify(expected):
        response = client.get(
            ACCESS, params={"player_id": 42, "plan": "yearly", "videosLeft": 100}
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == expected

    verify(denied)
    assert client.get(REVIEW).json() == state
    with storage._connect() as db:
        db.execute("INSERT INTO ios_usage VALUES ('used',42,'free','video',0,1)")
    assert client.get(REVIEW).json()["videosLeft"] == 0
    verify(denied)
    now = int(time.time())
    tx = SimpleNamespace(
        appAccountToken=UUID(state["accountToken"]),
        originalTransactionId="1",
        transactionId="1",
        productId=product,
        purchaseDate=(now - 10) * 1000,
        expiresDate=(now + 3600) * 1000,
        signedDate=now * 1000,
        revocationDate=None,
        isUpgraded=False,
        rawOfferDiscountType="FREE_TRIAL" if trial else None,
    )
    check.verify_and_decode_transaction.return_value = tx
    assert (
        client.post(
            REVIEW + "/transactions", json={"signedTransaction": "value"}
        ).status_code
        == 200
    )
    allowed = dict(
        wouldAllowWithExhaustedQuota=True,
        executionEnabled=False,
        plan=plan,
        expiresAt=now + 3600,
    )
    verify(allowed)
    assert client.post(ACCESS, json={"execute": True}).status_code == 405
    assert client.post("/sandbox/v1/jobs").status_code == 404
    assert client.post("/v1/jobs").status_code == 404
    assert (
        client.get(ACCESS, headers={"Authorization": "Bearer another"}).status_code
        == 403
    )
    actor.json.return_value = {"player_id": 43}
    assert client.get(ACCESS).status_code == 403
    actor.json.return_value = {"player_id": 42}
    actor.status_code = 401
    assert client.get(ACCESS).status_code == 401
    actor.status_code = 200
    with monkeypatch.context() as clock:
        clock.setattr(store_v2, "time", SimpleNamespace(time=lambda: now + 3599))
        verify(allowed)
        clock.setattr(store_v2, "time", SimpleNamespace(time=lambda: now + 3600))
        verify(denied)
    tx.revocationDate = tx.signedDate + 1
    tx.signedDate += 1
    message = check.verify_and_decode_notification.return_value
    message.rawNotificationType = "REFUND"
    message.data = SimpleNamespace(
        appAppleId=123, signedTransactionInfo="tx", signedRenewalInfo=None
    )
    assert client.post(SANDBOX, json={"signedPayload": "refund"}).status_code == 204
    verify(denied)
    with storage._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM ios_usage").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM review_jobs").fetchone()[0] == 0
        assert (
            db.execute(
                "SELECT COUNT(*) FROM events WHERE event_type LIKE 'ios_analysis_%'"
            ).fetchone()[0]
            == 0
        )
        db.execute("UPDATE grants SET expires=0")
    assert client.get(ACCESS).status_code == 403


def test_analysis_access_not_available_in_production(isolated, monkeypatch):
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", "Production")
    client = TestClient(store_v2.create_app())
    assert (
        client.get(ACCESS, headers={"Authorization": "Bearer mock"}).status_code == 404
    )


@pytest.mark.parametrize("env,path", [("Sandbox", SANDBOX), ("Production", PROD)])
def test_verified_forward_retries_before_ack_and_preserves_legacy(
    isolated, monkeypatch, env, path
):
    check, _ = isolated
    monkeypatch.setenv("IOS_STORE_ENVIRONMENT", env)
    monkeypatch.setenv("IOS_STORE_FORWARD_V2", "1")
    send = Mock(side_effect=[Mock(status_code=503), Mock(status_code=204)])
    monkeypatch.setattr(store_v2.requests, "post", send)
    client = TestClient(store_v2.create_app())
    body = {"signedPayload": "test", "untrusted": "ignored"}
    check.verify_and_decode_notification.side_effect = VerificationException(
        VerificationStatus.INVALID_APP_IDENTIFIER
    )
    assert client.post(path, json=body).status_code == 400
    send.assert_not_called()
    check.verify_and_decode_notification.side_effect = None
    for status in (503, 204, 204):
        assert client.post(path, json=body).status_code == status
    assert send.call_count == 2
    send.assert_called_with(
        "http://127.0.0.1:8080" + path,
        json={"signedPayload": "test"},
        timeout=15,
        allow_redirects=False,
    )
    with storage._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1
