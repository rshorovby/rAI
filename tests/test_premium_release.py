"""Release routes using deterministic Apple verifier doubles and no model calls."""

import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from appstoreserverlibrary.signed_data_verifier import (
    VerificationException,
    VerificationStatus,
)
from starlette.testclient import TestClient

import billing
import http_api
import ios_premium as premium
import storage
from ios_premium import PRODUCTION, SANDBOX

ROOT = "/v1/premium"
SESSION = ROOT + "/session"
TX = ROOT + "/transactions"
EVENT = ROOT + "/events"
JOBS = "/v1/jobs"
VIDEO = {"video": ("test.mp4", b"sample", "video/mp4")}
CHAT = {"text": "help", "language_code": "en"}
BUNDLE = "app.advantace.ios"


def _apple(environment):
    def proof(value):
        if value == "offline":
            raise VerificationException(
                VerificationStatus.RETRYABLE_VERIFICATION_FAILURE
            )
        if value == "invalid":
            raise VerificationException(VerificationStatus.VERIFICATION_FAILURE)
        if value != environment:
            raise VerificationException(VerificationStatus.INVALID_ENVIRONMENT)
        return SimpleNamespace(
            receiptType=environment,
            appAppleId=123 if environment == PRODUCTION else None,
            bundleId=BUNDLE,
        )

    check = Mock()
    check.verify_and_decode_app_transaction.side_effect = proof
    return check


def _login(client, user="player"):
    result = client.post("/v1/auth/apple", json={"identity_token": user}).json()
    return {"Authorization": "Bearer " + result["token"]}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "rally.db")
    for flag in (
        "IOS_PREMIUM_ENABLED",
        "IOS_PREMIUM_FREE_LIMITS_ENABLED",
        "IOS_PREMIUM_SANDBOX_ENABLED",
        "IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED",
    ):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv("IOS_APP_APPLE_ID", "123")
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    monkeypatch.setenv("IOS_PRODUCT_MONTHLY", "M")
    monkeypatch.setenv("IOS_PRODUCT_YEARLY", "Y")
    checks = {name: _apple(name) for name in (PRODUCTION, SANDBOX)}
    monkeypatch.setattr(premium, "verifier", checks.__getitem__)

    def open_store(*environments):
        if PRODUCTION in environments:
            monkeypatch.setenv("IOS_PREMIUM_ENABLED", "1")
        if SANDBOX in environments:
            monkeypatch.setenv("IOS_PREMIUM_SANDBOX_ENABLED", "1")
        client = TestClient(
            http_api.create_app(
                verify_apple=lambda key: key, chat=lambda *args: "test answer"
            )
        )
        client.headers.update(_login(client))
        return client, checks

    return open_store


def _session(client, env, headers=None):
    return client.post(
        SESSION,
        json={"signedAppTransaction": env, "environment": "untrusted"},
        headers=headers,
    )


def _payment(state, txid="101"):
    now = int(time.time() * 1000)
    return SimpleNamespace(
        appAccountToken=UUID(state["accountToken"]),
        transactionId=txid,
        originalTransactionId="100",
        purchaseDate=now - 20000,
        expiresDate=now + 3600000,
        signedDate=now,
        productId="M",
        revocationDate=None,
        isUpgraded=False,
        rawOfferDiscountType=None,
    )


def _message(kind):
    return SimpleNamespace(
        version="2.0",
        notificationUUID=str(uuid4()),
        rawNotificationType=kind,
        rawSubtype=None,
        signedDate=123,
        data=SimpleNamespace(
            appAppleId=123,
            signedTransactionInfo="transaction",
            signedRenewalInfo="renewal",
        ),
    )


def test_default_off(stores):
    client, checks = stores()
    assert _session(client, SANDBOX).json() == {"enabled": False}
    assert client.get(ROOT).json() == {"enabled": False}
    assert client.post(TX, json={}).status_code == 404
    assert (
        client.post(SESSION, json={}, headers={"Authorization": ""}).status_code == 401
    )
    for check in checks.values():
        check.verify_and_decode_app_transaction.assert_not_called()


def test_only_testing_enabled(stores):
    client, _ = stores(SANDBOX)
    assert client.get(ROOT).json() == {"enabled": False}
    assert _session(client, PRODUCTION).json() == {"enabled": False}
    assert client.post(TX, json={"signedTransaction": "no"}).status_code == 404
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.post(JOBS, files=VIDEO).status_code == 201
    second = _login(client)
    state = _session(client, SANDBOX, second).json()
    assert state["environment"] == SANDBOX
    assert client.get(ROOT, headers=second).json() == state
    assert client.get(ROOT).json() == {"enabled": False}
    with storage._connect() as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='ios_accounts'"
        ).fetchone()


def test_invalid_proofs_do_not_bind(stores):
    client, checks = stores(PRODUCTION, SANDBOX)
    assert client.get(ROOT).json() == {"enabled": False}
    for proof, code in [
        ("Xcode", 400),
        ("invalid", 400),
        ("offline", 503),
        ("", 400),
        (None, 400),
    ]:
        assert _session(client, proof).status_code == code
        assert client.get(ROOT).json() == {"enabled": False}
    for app_id, bundle in [(111, BUNDLE), (123, "another.bundle")]:
        checks[SANDBOX].verify_and_decode_app_transaction.side_effect = None
        checks[SANDBOX].verify_and_decode_app_transaction.return_value = (
            SimpleNamespace(appAppleId=app_id, receiptType=SANDBOX, bundleId=bundle)
        )
        assert _session(client, SANDBOX).status_code == 400
    assert client.get(ROOT).json() == {"enabled": False}
    assert client.post(EVENT, json={"environment": "Production"}).status_code == 403
    assert (
        client.post(TX, json={"signedTransaction": "without-proof"}).status_code == 403
    )


def test_atomic_session_environment_and_logout(stores):
    client, _ = stores(SANDBOX, PRODUCTION)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda name: _session(client, name), [PRODUCTION, SANDBOX])
        )
    assert sorted(result.status_code for result in results) == [200, 409]
    state = next(r.json() for r in results if r.status_code == 200)
    assert _session(client, state["environment"]).json() == state
    assert client.get(ROOT).json() == state
    assert client.post("/v1/me/logout").is_success
    assert client.get(ROOT).status_code == 401
    with storage._connect() as db:
        assert (
            db.execute("SELECT count(*) FROM ios_premium_sessions").fetchone()[0] == 0
        )


@pytest.mark.parametrize("env,other", [(PRODUCTION, SANDBOX), (SANDBOX, PRODUCTION)])
def test_same_player_two_stores_events_transactions_and_v2(stores, env, other):
    client, checks = stores(SANDBOX, PRODUCTION)
    state = _session(client, env).json()
    second = _login(client)
    untouched = _session(client, other, second).json()
    assert state["environment"] == env and untouched["environment"] == other
    assert untouched["accountToken"] != state["accountToken"]
    assert _session(client, other).status_code == 409
    assert client.get(ROOT).json() == state
    event = {
        "name": "paywall_ready",
        "source": "account",
        "plan": "monthly",
        "environment": other,
    }
    assert client.post(EVENT, json=event).status_code == 204
    tx = _payment(state)
    checks[env].verify_and_decode_transaction.return_value = tx
    submitted = {"signedTransaction": "tx", "environment": other}
    assert client.post(TX, json=submitted).json()["plan"] == "monthly"
    checks[other].verify_and_decode_transaction.side_effect = VerificationException(
        VerificationStatus.INVALID_ENVIRONMENT
    )
    assert client.post(TX, json=submitted, headers=second).status_code == 400
    checks[other].verify_and_decode_transaction.side_effect = None
    checks[other].verify_and_decode_transaction.return_value = tx
    assert client.post(TX, json=submitted, headers=second).status_code == 409
    assert client.get(ROOT, headers=second).json() == untouched
    client.headers.update(_login(client, "other-player"))
    assert _session(client, env).json()["plan"] is None
    assert client.post(TX, json=submitted).status_code == 409
    client.headers.update(_login(client))
    assert _session(client, env).json()["plan"] == "monthly"
    check = checks[env]
    path = ROOT + "/notifications/" + env.lower()
    payload = {"signedPayload": "notification"}
    message = _message("DID_RENEW")
    check.verify_and_decode_notification.return_value = message
    check.verify_and_decode_renewal_info.return_value = SimpleNamespace(
        originalTransactionId="100"
    )
    previous = tx.expiresDate
    tx.expiresDate += 3600000
    tx.signedDate += 1000
    tx.purchaseDate += 1000
    tx.transactionId = "102"
    for _ in range(2):
        assert client.post(path, json=payload).status_code == 204
    assert (
        client.get(ROOT).json()["expiresAt"]
        == tx.expiresDate // 1000
        > previous // 1000
    )
    assert client.get(ROOT, headers=second).json() == untouched
    for name in (env, other):
        with premium.connect(name) as db:
            total = db.execute(
                "SELECT count(*) FROM events WHERE event_type='ios_paywall_ready'"
            ).fetchone()[0]
            assert total == int(name == env)
            renewals = db.execute(
                "SELECT count(*) FROM events WHERE event_type='ios_subscription_renewed'"
            ).fetchone()[0]
            assert renewals == int(name == env)
    check.verify_and_decode_notification.return_value = _message("REFUND")
    tx.revocationDate = tx.signedDate + 5000
    tx.signedDate += 5000
    tx.appAccountToken = None
    assert client.post(path, json=payload).status_code == 204
    assert client.get(ROOT).json() == state
    assert client.get(ROOT, headers=second).json() == untouched
    tx.revocationDate = None
    tx.appAccountToken = UUID(state["accountToken"])
    tx.signedDate -= 5000
    assert client.post(TX, json=submitted).json() == state


@pytest.mark.parametrize("flag", [None, "0"])
def test_production_free_before_publication(stores, monkeypatch, flag):
    if flag is not None:
        monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", flag)
    monkeypatch.setattr(billing, "MONETIZATION_ENABLED", True)
    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    client, _ = stores(PRODUCTION, SANDBOX)
    player = client.get("/v1/me").json()["player_id"]
    job = storage.create_review_job(player, video_file_id="i", draft_text="test")
    messages = f"/v1/jobs/{job}/messages"
    legacy = _login(client)
    sandbox = _login(client)
    assert client.get(ROOT, headers=legacy).json() == {"enabled": False}
    state = _session(client, PRODUCTION).json()
    assert state["videosLeft"] == 2 and state["questionsLeft"] is None
    assert state == client.get(ROOT).json()
    # TestClient queues a stub job. The live analyzer also writes player_sessions.
    for headers, left in [(legacy, 1), (client.headers, 0)]:
        assert client.post(JOBS, files=VIDEO, headers=headers).status_code == 201
        storage.save_session(player, "analysis")
        assert client.get(ROOT).json()["videosLeft"] == left
    for headers in (legacy, client.headers):
        assert client.post(JOBS, files=VIDEO, headers=headers).status_code == 403
        for _ in range(3):
            assert client.post(messages, json=CHAT, headers=headers).status_code == 200
    with premium.connect(PRODUCTION) as db:
        assert not db.execute("SELECT 1 FROM ios_usage").fetchone()
    test = _session(client, SANDBOX, sandbox).json()
    assert (test["videosLeft"], test["questionsLeft"]) == (1, 2)
    assert client.post(JOBS, files=VIDEO, headers=sandbox).status_code == 201
    assert client.post(JOBS, files=VIDEO, headers=sandbox).status_code == 403
    assert [
        client.post(messages, json=CHAT, headers=sandbox).status_code for _ in range(3)
    ] == [200, 200, 403]
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    released = client.get(ROOT).json()
    assert (released["videosLeft"], released["questionsLeft"]) == (1, 2)
    assert released["accountToken"] == state["accountToken"]
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.post(JOBS, files=VIDEO, headers=legacy).status_code == 403
    assert [client.post(messages, json=CHAT).status_code for _ in range(3)] == [
        200,
        200,
        403,
    ]
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "0")
    assert client.get(ROOT).json()["questionsLeft"] is None
    assert client.post(messages, json=CHAT).status_code == 200
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    assert client.get(ROOT).json()["questionsLeft"] == 0


@pytest.mark.parametrize("product,plan", [("M", "monthly"), ("Y", "yearly")])
def test_premium_bypasses_legacy_limit_until_refund(stores, monkeypatch, product, plan):
    monkeypatch.setattr(billing, "MONETIZATION_ENABLED", True)
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "0")
    client, checks = stores(PRODUCTION)
    player = client.get("/v1/me").json()["player_id"]
    for _ in range(2):
        storage.save_session(player, "analysis")
    state = _session(client, PRODUCTION).json()
    assert state["videosLeft"] == 0
    assert client.post(JOBS, files=VIDEO).status_code == 403
    check = checks[PRODUCTION]
    tx = _payment(state)
    tx.productId = product
    tx.rawOfferDiscountType = "FREE_TRIAL"
    check.verify_and_decode_transaction.return_value = tx
    for _ in range(2):
        active = client.post(TX, json={"signedTransaction": "tx"}).json()
        assert active["plan"] == plan and active["videosLeft"] is None
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.post(JOBS, files=VIDEO, headers=_login(client)).status_code == 201
    check.verify_and_decode_notification.return_value = _message("REFUND")
    check.verify_and_decode_renewal_info.return_value = SimpleNamespace(
        originalTransactionId="100"
    )
    tx.signedDate += 1000
    tx.revocationDate = tx.signedDate
    for _ in range(2):
        result = client.post(
            ROOT + "/notifications/production", json={"signedPayload": "test"}
        )
        assert result.status_code == 204
    assert client.get(ROOT).json() == state
    assert client.post(JOBS, files=VIDEO).status_code == 403
    with premium.connect(PRODUCTION) as db:
        assert db.execute("SELECT count(*) FROM ios_notifications").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM ios_usage WHERE period='free'").fetchone()


def test_video_tempfile_failure_returns_reserved_attempt(stores, monkeypatch):
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    client, _ = stores(PRODUCTION)
    state = _session(client, PRODUCTION).json()
    with monkeypatch.context() as files:
        files.setattr(
            http_api.tempfile, "NamedTemporaryFile", Mock(side_effect=OSError)
        )
        with pytest.raises(OSError):
            client.post(JOBS, files=VIDEO)
    assert client.get(ROOT).json() == state
    assert client.post(JOBS, files=VIDEO).status_code == 201


def test_legacy_client_and_sandbox_execution(stores, monkeypatch):
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    client, checks = stores(PRODUCTION, SANDBOX)
    player = client.get("/v1/me").json()["player_id"]
    job = storage.create_review_job(player, video_file_id="i", draft_text="test")
    messages = f"/v1/jobs/{job}/messages"
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.post(JOBS, files=VIDEO).status_code == 403
    assert [client.post(messages, json=CHAT).status_code for _ in range(3)] == [
        200,
        200,
        403,
    ]
    sandbox = _session(client, SANDBOX).json()
    for path, args in [(JOBS, {"files": VIDEO}), (messages, {"json": CHAT})]:
        denial = client.post(path, **args)
        assert denial.status_code == 403 and denial.json() == {
            "error": "sandbox_execution_disabled"
        }
    assert client.get(ROOT).json() == sandbox
    second = _login(client)
    production = _session(client, PRODUCTION, second).json()
    assert production["videosLeft"] == production["questionsLeft"] == 0
    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    assert [client.post(JOBS, files=VIDEO).status_code for _ in range(2)] == [201, 403]
    assert [client.post(messages, json=CHAT).status_code for _ in range(3)] == [
        200,
        200,
        403,
    ]
    checks[SANDBOX].verify_and_decode_transaction.return_value = _payment(sandbox)
    assert client.post(TX, json={"signedTransaction": "tx"}).json()["plan"] == "monthly"
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.post(messages, json=CHAT).status_code == 200
    assert client.get(ROOT, headers=second).json() == production
    assert client.post(JOBS, files=VIDEO, headers=second).status_code == 403
    assert client.post(messages, json=CHAT, headers=second).status_code == 403
    monkeypatch.delenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED")
    assert client.post(JOBS, files=VIDEO).status_code == 403
    assert client.post(messages, json=CHAT).status_code == 403


def test_sandbox_disabled_does_not_promote_live_bearer(stores, monkeypatch):
    client, _ = stores(SANDBOX)
    assert _session(client, SANDBOX).json()["environment"] == SANDBOX
    monkeypatch.delenv("IOS_PREMIUM_SANDBOX_ENABLED")
    assert client.get(ROOT).json() == {"enabled": False}
    assert client.post(JOBS, files=VIDEO).json() == {
        "error": "sandbox_execution_disabled"
    }
    assert client.post(JOBS, files=VIDEO, headers=_login(client)).status_code == 201


@pytest.mark.parametrize("environment", [SANDBOX, PRODUCTION])
def test_bad_notification_unknown_receipt_and_temp_failure(stores, environment):
    client, checks = stores(environment)
    initial = _session(client, environment).json()
    path = ROOT + "/notifications/" + environment.lower()
    payload = {"signedPayload": "notification"}
    check = checks[environment]
    check.verify_and_decode_notification.return_value = _message("SUBSCRIBED")
    check.verify_and_decode_transaction.return_value = _payment(initial)
    check.verify_and_decode_renewal_info.return_value = SimpleNamespace(
        originalTransactionId="unrelated"
    )
    assert client.post(path, json=payload).status_code == 400
    check.verify_and_decode_renewal_info.return_value = SimpleNamespace(
        originalTransactionId="100"
    )
    check.verify_and_decode_transaction.side_effect = VerificationException(
        VerificationStatus.RETRYABLE_VERIFICATION_FAILURE
    )
    assert client.post(path, json=payload).status_code == 503
    assert client.post(TX, json={"signedTransaction": "tx"}).status_code == 503
    check.verify_and_decode_transaction.side_effect = None
    check.verify_and_decode_transaction.return_value.appAccountToken = uuid4()
    assert client.post(path, json=payload).status_code == 204
    assert client.get(ROOT).json() == initial
    assert client.post(TX, json={"signedTransaction": "tx"}).status_code == 409
    check.verify_and_decode_transaction.return_value.appAccountToken = None
    assert client.post(path, json=payload).status_code == 204
    assert client.get(ROOT).json() == initial
    assert client.post(TX, json={"signedTransaction": "tx"}).status_code == 409


@pytest.mark.parametrize(
    "environment,activate,expected",
    [(PRODUCTION, False, True), (SANDBOX, False, False), (SANDBOX, True, True)],
)
def test_execution_contract_for_session_status_and_purchase(
    stores, monkeypatch, environment, activate, expected
):
    if activate:
        monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    client, checks = stores(environment)
    state = _session(client, environment).json()
    checks[environment].verify_and_decode_transaction.return_value = _payment(state)
    purchase = client.post(TX, json={"signedTransaction": "tx"}).json()
    assert purchase["plan"] == "monthly"
    for status in (state, purchase, client.get(ROOT).json()):
        assert status["enabled"] is True
        assert status["environment"] == environment
        assert status["executionEnabled"] is expected
    assert client.post(JOBS, files=VIDEO).status_code == (201 if expected else 403)


@pytest.mark.parametrize("env", [SANDBOX, PRODUCTION])
def test_deleted_owner_reappearing_as_new_guest_has_no_inherited_access(
    stores, env, monkeypatch
):
    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    client, checks = stores(SANDBOX, PRODUCTION)

    def login_guest():
        user = client.post(
            "/v1/auth/guest", json={"subject": "test-guest-release-1234567"}
        ).json()
        client.headers.update({"Authorization": "Bearer " + user["token"]})
        return user["player_id"]

    old_player = login_guest()
    state = _session(client, env).json()
    checks[env].verify_and_decode_transaction.return_value = _payment(state)
    assert client.post(TX, json={"signedTransaction": "tx"}).json()["plan"] == "monthly"
    assert client.delete("/v1/me").status_code == 204
    with premium.connect(env) as db:
        for table in ("ios_accounts", "ios_transactions", "ios_usage"):
            assert (
                db.execute(
                    f"SELECT count(*) FROM {table} WHERE player=?", (old_player,)
                ).fetchone()[0]
                == 0
            )
        if env == SANDBOX:
            assert (
                db.execute(
                    "SELECT count(*) FROM events WHERE user_id=?", (old_player,)
                ).fetchone()[0]
                == 0
            )
    assert client.get(ROOT).status_code == 401
    assert login_guest() != old_player
    fresh = _session(client, env).json()
    assert fresh["accountToken"] != state["accountToken"]
    assert fresh["plan"] is None and fresh["videosLeft"] == 1
    assert client.post(TX, json={"signedTransaction": "tx"}).status_code == 409
    assert client.get(ROOT).json() == fresh


def test_sandbox_never_falls_through_to_enabled_production(stores):
    client, checks = stores(PRODUCTION)
    state = _session(client, PRODUCTION).json()
    checks[PRODUCTION].verify_and_decode_transaction.return_value = _payment(state)
    assert client.post(TX, json={"signedTransaction": "tx"}).json()["plan"] == "monthly"
    second = _login(client)
    assert _session(client, SANDBOX, second).json() == {"enabled": False}
    assert client.get(ROOT, headers=second).json() == {"enabled": False}
    assert (
        client.post(TX, json={"signedTransaction": "tx"}, headers=second).status_code
        == 404
    )
    assert client.post(JOBS, files=VIDEO, headers=second).json() == {
        "error": "sandbox_execution_disabled"
    }
    assert _session(client, PRODUCTION, second).status_code == 409
    assert client.get(ROOT).json()["plan"] == "monthly"


def test_invalid_app_jws_rejected_by_apple_library(stores, monkeypatch):
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

    client, _ = stores(SANDBOX, PRODUCTION)
    check = SignedDataVerifier([], False, Environment.SANDBOX, BUNDLE)
    monkeypatch.setattr(premium, "verifier", lambda env: check)
    assert _session(client, "malformed").status_code == 400
    assert client.get(ROOT).json() == {"enabled": False}


def test_sandbox_failure_releases_only_its_own_reservation(stores, monkeypatch):
    from pathlib import Path

    monkeypatch.setenv("IOS_PREMIUM_FREE_LIMITS_ENABLED", "1")
    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    client, _ = stores(PRODUCTION, SANDBOX)
    assert client.post(JOBS, files=VIDEO).status_code == 201
    state = _session(client, SANDBOX).json()

    def fail(*args, **kwargs):
        raise RuntimeError("offline test")

    broken = TestClient(
        http_api.create_app(enqueue_ios_job=fail), raise_server_exceptions=False
    )
    broken.headers.update(client.headers)
    assert broken.post(JOBS, files=VIDEO).status_code == 500
    assert client.get(ROOT).json() == state
    assert client.post(JOBS, files=VIDEO).status_code == 201
    assert client.get(ROOT).json()["videosLeft"] == 0
    assert _session(client, PRODUCTION, _login(client)).json()["videosLeft"] == 0
    with premium.connect(SANDBOX) as db:
        assert (
            db.execute("SELECT COUNT(*) FROM ios_usage WHERE done=1").fetchone()[0] == 1
        )
        sql = Path(premium.__file__).with_name("premium_metrics.sql").read_text()
        for statement in sql.strip().rstrip(";").split(";\n"):
            db.execute(statement).fetchall()


def test_sandbox_budget_denial_keeps_free_video_and_ai_allowances(stores, monkeypatch):
    import sandbox_spend

    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    client, _ = stores(PRODUCTION, SANDBOX)
    state = _session(client, SANDBOX).json()
    player = client.get("/v1/me").json()["player_id"]
    job = storage.create_review_job(player, video_file_id="i", draft_text="test")
    attempted = []

    def deny(*args, **kwargs):
        assert sandbox_spend.active()
        attempted.append(True)
        raise sandbox_spend.BudgetUnavailable()

    limited = TestClient(http_api.create_app(enqueue_ios_job=deny, chat=deny))
    limited.headers.update(client.headers)
    for path, data in [
        (JOBS, {"files": VIDEO}),
        (f"/v1/jobs/{job}/messages", {"json": CHAT}),
    ]:
        response = limited.post(path, **data)
        assert response.status_code == 503
        assert response.json()["error"] == "sandbox_budget_unavailable"
        assert limited.get(ROOT).json() == state
    assert len(attempted) == 2
    assert not sandbox_spend.active()
