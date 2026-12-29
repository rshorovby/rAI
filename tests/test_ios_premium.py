import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from appstoreserverlibrary.signed_data_verifier import (
    VerificationException,
    VerificationStatus,
)
from starlette.testclient import TestClient

import http_api
import ios_premium as premium
import storage


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "players.db")
    monkeypatch.setenv("IOS_PREMIUM_ENABLED", "1")
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    monkeypatch.setenv("IOS_PRODUCT_MONTHLY", "M")
    monkeypatch.setenv("IOS_PRODUCT_YEARLY", "Y")
    monkeypatch.setenv("IOS_APP_APPLE_ID", "123")
    monkeypatch.setenv("APPLE_BUNDLE_ID", "app.advantace.ios")
    monkeypatch.delenv("IOS_PREMIUM_SANDBOX_ENABLED", raising=False)
    mock = Mock()
    sandbox = Mock()
    sandbox.verify_and_decode_app_transaction.side_effect = VerificationException(
        VerificationStatus.INVALID_ENVIRONMENT
    )
    mock.verify_and_decode_app_transaction.return_value = SimpleNamespace(
        receiptType="Production", appAppleId=123, bundleId="app.advantace.ios"
    )
    monkeypatch.setattr(
        premium, "verifier", lambda env: mock if env == "Production" else sandbox
    )

    async def coach(*args):
        return 10

    client = TestClient(
        http_api.create_app(
            verify_apple=lambda s: s, chat=lambda *args: "reply", forward_to_coach=coach
        )
    )
    user = client.post("/v1/auth/apple", json={"identity_token": "player"}).json()
    client.headers["Authorization"] = "Bearer " + user["token"]
    player = user["player_id"]
    state = client.post(
        "/v1/premium/session", json={"signedAppTransaction": "app"}
    ).json()
    assert state["environment"] == "Production"
    now = int(time.time() * 1000)
    tx = SimpleNamespace(
        appAccountToken=state["accountToken"],
        transactionId="100",
        originalTransactionId="100",
        purchaseDate=now - 10000,
        expiresDate=now + 31536000000,
        signedDate=now,
        productId="Y",
        revocationDate=None,
        isUpgraded=False,
        rawOfferDiscountType="FREE_TRIAL",
    )
    mock.verify_and_decode_transaction.return_value = tx
    mock.verify_and_decode_notification.return_value = SimpleNamespace(
        data=SimpleNamespace(signedTransactionInfo="updated")
    )
    return client, player, tx


def test_free_video_and_disabled(setup, monkeypatch):
    client, player, _ = setup
    files = {"video": ("clip.mp4", b"data", "video/mp4")}
    assert client.post("/v1/jobs", files=files).status_code == 201
    response = client.post("/v1/jobs", files=files)
    assert response.status_code == 403 and response.json() == {"error": "quota"}
    assert client.get("/v1/me").status_code == 200
    assert client.get("/v1/jobs").status_code == 200
    monkeypatch.delenv("IOS_PREMIUM_ENABLED")
    assert client.get("/v1/premium").json() == {"enabled": False}
    assert client.post("/v1/jobs", files=files).status_code == 201


def test_concurrent_reservations_release_and_replay(setup):
    _, player, _ = setup
    with ThreadPoolExecutor(4) as pool:
        tickets = list(pool.map(lambda _: premium.reserve(player, "video"), range(4)))
    assert tickets.count(None) == 3
    premium.settle(next(t for t in tickets if t), False)
    ticket = premium.reserve(player, "video")
    assert ticket
    premium.settle(ticket, True)
    premium.settle(ticket, True)
    premium.settle(ticket, False)
    assert premium.status(player)["videosLeft"] == 0


def test_chat_does_not_limit_coach(setup):
    client, player, _ = setup
    job = storage.create_review_job(player, video_file_id="i", draft_text="test")
    url = f"/v1/jobs/{job}/messages"
    body = dict(language_code="en", text="help")
    assert [client.post(url, json=body).status_code for _ in range(3)] == [
        200,
        200,
        403,
    ]
    assert client.post(url, json=dict(body, target="coach")).status_code == 200
    assert client.get(url).status_code == 200


def test_verified_transaction_replay_refund_and_ownership(setup):
    client, player, tx = setup
    path = "/v1/premium/transactions"
    data = {"signedTransaction": "value"}
    for _ in range(2):
        state = client.post(path, json=data).json()
        assert state["plan"] == "yearly" and state["videosLeft"] is None
    with storage._connect() as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM events WHERE event_type='ios_trial_started'"
            ).fetchone()[0]
            == 1
        )
    other = client.post("/v1/auth/apple", json={"identity_token": "other"}).json()
    headers = {"Authorization": "Bearer " + other["token"]}
    assert (
        client.post(
            "/v1/premium/session", json={"signedAppTransaction": "app"}, headers=headers
        ).status_code
        == 200
    )
    assert client.post(path, json=data, headers=headers).status_code == 409
    tx.signedDate += 100
    tx.revocationDate = tx.signedDate
    assert (
        client.post(
            "/v1/premium/notifications", json={"signedPayload": "test"}
        ).status_code
        == 204
    )
    tx.signedDate -= 100
    tx.revocationDate = None
    state = client.post(path, json=data).json()
    assert state["plan"] is None and state["videosLeft"] == 1
    tx.productId = "unknown"
    assert client.post(path, json=data).status_code == 400


def test_expired_and_renewed(setup):
    _, player, tx = setup
    tx.expiresDate = tx.purchaseDate + 1000
    premium.accept(tx, player)
    assert premium.status(player)["plan"] is None
    tx.transactionId = "101"
    tx.purchaseDate += 2000
    tx.expiresDate += 86400000
    tx.rawOfferDiscountType = None
    tx.productId = "M"
    premium.accept(tx, player)
    assert premium.status(player)["plan"] == "monthly"


@pytest.mark.parametrize(
    "product,plan,offer",
    [("M", "monthly", None), ("Y", "yearly", None), ("Y", "yearly", "FREE_TRIAL")],
)
def test_unlimited_video_jobs_after_legacy_quota(setup, product, plan, offer):
    client, player, tx = setup
    tx.productId = product
    tx.rawOfferDiscountType = offer
    started = tx.purchaseDate // 1000
    premium.accept(tx, player)
    with storage._connect() as db:
        db.executemany(
            "INSERT INTO ios_usage VALUES (?,?,?,'video',?,1)",
            [
                (str(i), player, f"{tx.transactionId}/{started}", started)
                for i in range(12)
            ],
        )
    state = client.post(
        "/v1/premium/transactions", json={"signedTransaction": "value"}
    ).json()
    assert state["plan"] == plan and state["expiresAt"] == tx.expiresDate // 1000
    assert state["videosLeft"] is state["questionsLeft"] is state["resetsAt"] is None
    files = {"video": ("clip.mp4", b"data", "video/mp4")}
    for _ in range(14):
        assert client.post("/v1/jobs", files=files).status_code == 201
    assert client.get("/v1/premium").json() == state
    with storage._connect() as db:
        counts = dict(
            db.execute(
                "SELECT event_type,count(*) FROM events WHERE user_id=? GROUP BY event_type",
                (player,),
            )
        )
    assert counts["ios_analysis_completed"] == 14
    assert "ios_quota_reached" not in counts


def test_exhausted_free_to_trial_and_back_at_expiry(setup, monkeypatch):
    client, player, tx = setup
    files = {"video": ("clip.mp4", b"data", "video/mp4")}
    assert client.post("/v1/jobs", files=files).status_code == 201
    assert client.post("/v1/jobs", files=files).status_code == 403
    premium.accept(tx, player)
    expires = tx.expiresDate // 1000
    monkeypatch.setattr(premium, "time", SimpleNamespace(time=lambda: expires - 1))
    assert client.post("/v1/jobs", files=files).status_code == 201
    monkeypatch.setattr(premium, "time", SimpleNamespace(time=lambda: expires))
    state = client.get("/v1/premium").json()
    assert state["plan"] is state["expiresAt"] is state["resetsAt"] is None
    assert (state["videosLeft"], state["questionsLeft"]) == (0, 2)
    response = client.post("/v1/jobs", files=files)
    assert response.status_code == 403 and response.json() == {"error": "quota"}


def test_analytics_allowlist(setup):
    client, player, _ = setup
    data = dict(name="subscription_paid", plan="yearly", source="account")
    assert client.post("/v1/premium/events", json=data).status_code == 400
    data.update(name="paywall_viewed", comment="secret")
    assert client.post("/v1/premium/events", json=data).status_code == 204
    with storage._connect() as db:
        payload = db.execute(
            "SELECT payload FROM events WHERE user_id=? AND event_type='ios_paywall_viewed'",
            (player,),
        ).fetchone()[0]
        assert "secret" not in payload


def test_rejected_video_and_chat_do_not_spend_quota(setup):
    client, player, _ = setup

    def fail(*args, **kwargs):
        raise RuntimeError("unavailable")

    broken = TestClient(
        http_api.create_app(enqueue_ios_job=fail, chat=fail),
        raise_server_exceptions=False,
    )
    broken.headers.update(client.headers)
    assert (
        broken.post(
            "/v1/jobs", files={"video": ("clip.mp4", b"clip", "video/mp4")}
        ).status_code
        == 500
    )
    job = storage.create_review_job(player, video_file_id="i", draft_text="test")
    assert (
        broken.post(
            f"/v1/jobs/{job}/messages", json=dict(language_code="ru", text="help")
        ).status_code
        == 502
    )
    state = premium.status(player)
    assert (state["videosLeft"], state["questionsLeft"]) == (1, 2)


def test_invalid_signature_rejected(setup, monkeypatch):
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

    client, player, _ = setup
    check = SignedDataVerifier([], False, Environment.SANDBOX, "app.advantace.ios")
    monkeypatch.setattr(premium, "verifier", lambda env: check)
    assert (
        client.post(
            "/v1/premium/transactions", json={"signedTransaction": "invalid"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/premium/notifications", json={"signedPayload": "invalid"}
        ).status_code
        == 400
    )
    assert premium.status(player)["plan"] is None


def test_metrics_compare_paid_and_free_viewers(setup):
    from pathlib import Path

    _, player, tx = setup
    premium.track(player, dict(name="paywall_viewed", source="report", plan="yearly"))
    premium.track(player, dict(name="paywall_viewed", source="account", plan="monthly"))
    tx.purchaseDate -= 14 * 86400000
    tx.rawOfferDiscountType = None
    premium.accept(tx, player)
    sql = Path(premium.__file__).with_name("premium_metrics.sql").read_text()
    events, cohorts = sql.strip().rstrip(";").split(";\n")
    with storage._connect() as db:
        assert len(db.execute(events).fetchall()) == 3
        assert not db.execute(cohorts).fetchall()
        db.execute(
            "UPDATE events SET created_at=datetime('now','-15 days') WHERE event_type='ios_paywall_viewed'"
        )
        assert [tuple(row) for row in db.execute(cohorts)] == [
            ("first", "legacy", "report", 1, 0, 1, 0, 100.0),
            ("last", "legacy", "account", 1, 0, 1, 0, 100.0),
        ]


def test_paywall_variant_allowlist(setup):
    import json

    client, player, _ = setup
    endpoint = "/v1/premium/events"
    event = dict(
        name="free_analysis_selected",
        variant="a1",
        source="onboarding",
        plan="monthly",
        trialOffered="yes",
    )
    assert (
        client.post(
            endpoint, json={**event, "report": "private", "frequency": "2"}
        ).status_code
        == 204
    )
    with storage._connect() as db:
        raw = db.execute(
            "SELECT payload FROM events WHERE user_id=? AND event_type='ios_free_analysis_selected'",
            (player,),
        ).fetchone()[0]
        assert json.loads(raw) == {k: v for k, v in event.items() if k != "name"}
    for change in (
        dict(variant="a2", source="report"),
        dict(variant="unknown"),
        dict(source="account"),
        dict(trialOffered="secret"),
        dict(name="trial_started"),
        dict(name="onboarding_completed"),
    ):
        assert client.post(endpoint, json={**event, **change}).status_code == 400
    for variant in ("a2", "standard"):
        for name in (
            "paywall_ready",
            "paywall_load_failed",
            "restore_empty",
            "restore_failed",
        ):
            assert (
                client.post(
                    endpoint,
                    json=dict(name=name, variant=variant, source="video", plan=""),
                ).status_code
                == 204
            )


def test_first_and_last_variant_follow_verified_access(setup):
    from pathlib import Path

    _, player, tx = setup
    for variant, source in [
        ("a1", "onboarding"),
        ("a2", "video"),
        ("standard", "account"),
    ]:
        premium.track(
            player, dict(name="paywall_viewed", variant=variant, source=source, plan="")
        )
    tx.purchaseDate -= 13 * 86400000
    premium.accept(tx, player)
    tx.transactionId = "101"
    tx.purchaseDate += 7 * 86400000
    tx.rawOfferDiscountType = None
    premium.accept(tx, player)
    sql = Path(premium.__file__).with_name("premium_metrics.sql").read_text()
    events, cohorts = sql.strip().rstrip(";").split(";\n")
    with storage._connect() as db:
        db.execute(
            """UPDATE events SET created_at=datetime('now', CASE json_extract(payload,'$.variant')
        WHEN 'a1' THEN '-15 days' WHEN 'a2' THEN '-14 days' ELSE '-11 days' END)
        WHERE event_type='ios_paywall_viewed'"""
        )
        assert ("ios_paywall_viewed", "a2", "video", "", "-", 1, 1) in [
            tuple(row) for row in db.execute(events)
        ]
        assert [tuple(row) for row in db.execute(cohorts)] == [
            ("first", "a1", "onboarding", 1, 1, 1, 0, 100.0),
            ("last", "a2", "video", 1, 1, 1, 0, 100.0),
        ]
        db.execute("DELETE FROM ios_transactions")
        assert [tuple(row) for row in db.execute(cohorts)] == [
            ("first", "a1", "onboarding", 1, 0, 0, 0, 0.0),
            ("last", "standard", "account", 1, 0, 0, 0, 0.0),
        ]
