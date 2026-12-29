"""Fresh temporary databases and locally signed fixtures. No Apple network calls."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

import apple_auth
import http_api
import ios_premium
import storage

URL = "/v1/me/apple"
BUNDLE = "app.advantace.ios"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def client(tmp_path, monkeypatch, key):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "guests.sqlite")
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    monkeypatch.delenv("IOS_PREMIUM_ENABLED", raising=False)
    monkeypatch.delenv("IOS_PREMIUM_SANDBOX_ENABLED", raising=False)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda self, token: SimpleNamespace(key=key.public_key()),
    )
    with TestClient(http_api.create_app(servelab_routes=[])) as client:
        yield client


def guest(client):
    response = client.post("/v1/auth/guest", json={"subject": str(uuid4())})
    return response.json()["player_id"], bearer(response.json()["token"])


def bearer(token):
    return {"Authorization": "Bearer " + token}


def proof(key, **overrides):
    now = int(time.time())
    claims = {
        "aud": BUNDLE,
        "iss": "https://appleid.apple.com",
        "sub": "apple-subject",
        "iat": now,
        "exp": now + 300,
        **overrides,
    }
    return jwt.encode(claims, key, algorithm="RS256")


def challenge(client, headers, key, **overrides):
    response = client.post(URL + "/challenge", headers=headers)
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    nonce = response.json()["nonce"]
    return {
        "nonce": nonce,
        "identity_token": proof(key, **{"nonce": nonce, **overrides}),
    }


def test_link_preserves_guest_and_premium_owner_then_apple_sign_in(
    client, key, monkeypatch
):
    player, headers = guest(client)
    monkeypatch.setenv("IOS_PREMIUM_ENABLED", "1")
    ios_premium.initialize_tables()
    original = ios_premium.status(player)
    with storage._connect() as db:
        db.execute(
            """INSERT INTO ios_transactions
                (tx, original, player, plan, started, expires, signed, revoked, trial)
                VALUES ('fixture', 'fixture', ?, 'yearly', 1, ?, 1, 0, 0)""",
            (player, int(time.time()) + 3600),
        )
    before = ios_premium.status(player)
    assert (
        before["plan"] == "yearly"
        and before["accountToken"] == original["accountToken"]
    )
    subject = storage.guest_subject_for(player)
    assert client.get(URL, headers=headers).json() == {"status": "available"}
    payload = challenge(client, headers, key)
    payload.update(player_id=player + 1, sub="untrusted", linked=True)
    response = client.post(URL, headers=headers, json=payload)
    assert storage.apple_subject_for(player) == "apple-subject"
    assert response.json() == {"status": "linked"}
    assert client.get(URL, headers=headers).json() == {"status": "linked"}
    assert client.get("/v1/me", headers=headers).json()["player_id"] == player
    assert storage.get_or_create_guest_player(subject) == player
    assert client.post(URL + "/challenge", headers=headers).status_code == 409
    assert client.post(URL, headers=headers, json=payload).status_code == 409
    # The link proof itself cannot be replayed as a login.
    assert client.post("/v1/auth/apple", json=payload).status_code == 401
    login = client.post("/v1/auth/apple", json={"identity_token": proof(key)})
    assert login.status_code == 200 and login.json()["player_id"] == player
    assert ios_premium.status(login.json()["player_id"]) == before


def test_rejects_another_players_apple_and_existing_apple_login(client, key):
    player, headers = guest(client)
    existing = client.post("/v1/auth/apple", json={"identity_token": proof(key)}).json()
    owner = existing["player_id"]
    assert owner != player
    assert (
        client.post(URL + "/challenge", headers=bearer(existing["token"])).status_code
        == 409
    )
    payload = challenge(client, headers, key)
    assert client.post(URL, headers=headers, json=payload).status_code == 409
    assert storage.apple_subject_for(player) is None
    assert storage.apple_subject_for(owner) == "apple-subject"


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "invalid"},
        {"aud": "other.app"},
        {"exp": 1},
        {"iat": 9999999999},
        {"nonce": "wrong"},
        {"nonce": None},
        {"sub": ""},
        {"sub": " padded "},
    ],
)
def test_bad_proof_consumes_challenge_not_session(client, key, overrides):
    player, headers = guest(client)
    payload = challenge(client, headers, key, **overrides)
    assert client.post(URL, headers=headers, json=payload).status_code == 422
    payload["identity_token"] = proof(key, nonce=payload["nonce"])
    assert client.post(URL, headers=headers, json=payload).status_code == 410
    assert storage.apple_subject_for(player) is None
    assert client.get(URL, headers=headers).status_code == 200


def test_invalid_signature_cannot_link(client):
    player, headers = guest(client)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    payload = challenge(client, headers, other_key)
    assert client.post(URL, headers=headers, json=payload).status_code == 422
    assert storage.apple_subject_for(player) is None


def test_nonce_is_session_bound_superseded_and_expires(client, key):
    player, headers = guest(client)
    payload = challenge(client, headers, key)
    other = bearer(storage.create_api_session(player))
    assert client.post(URL, headers=other, json=payload).status_code == 410
    fresh = challenge(client, headers, key)
    assert client.post(URL, headers=headers, json=payload).status_code == 410
    with storage._connect() as db:
        db.execute("UPDATE apple_link_challenges SET expires_at=1")
    assert client.post(URL, headers=headers, json=fresh).status_code == 410
    assert storage.apple_subject_for(player) is None


def test_refuse_disabled_invalid_and_unauthenticated(client, key, monkeypatch):
    player, headers = guest(client)
    assert client.post(URL + "/challenge").status_code == 401
    assert client.post(URL, json={}).status_code == 401
    assert client.post(URL, headers=headers, json=[]).status_code == 400
    assert client.post(URL, headers=headers, json={"nonce": "x"}).status_code == 400
    monkeypatch.delenv("APPLE_BUNDLE_ID")
    assert client.post(URL + "/challenge", headers=headers).status_code == 503
    assert storage.apple_subject_for(player) is None


def test_logout_while_checking_apple_proof(client, key, monkeypatch):
    player, headers = guest(client)
    payload = challenge(client, headers, key)
    check = apple_auth.verify_apple_identity_token

    def sign_out(*args, **kwargs):
        subject = check(*args, **kwargs)
        storage.delete_api_session(headers["Authorization"].split()[1])
        return subject

    monkeypatch.setattr(apple_auth, "verify_apple_identity_token", sign_out)
    assert client.post(URL, headers=headers, json=payload).status_code == 401
    assert storage.apple_subject_for(player) is None


@pytest.mark.parametrize("same_guest", [True, False])
def test_racing_links_do_not_reassign_either_identity(
    client, key, monkeypatch, same_guest
):
    player, first = guest(client)
    if same_guest:
        second = bearer(storage.create_api_session(player))
    else:
        _, second = guest(client)
    requests = [
        (first, challenge(client, first, key)),
        (
            second,
            challenge(
                client, second, key, sub="second" if same_guest else "apple-subject"
            ),
        ),
    ]
    ready = Barrier(2, timeout=5)
    check = apple_auth.verify_apple_identity_token

    def synchronized(*args, **kwargs):
        subject = check(*args, **kwargs)
        ready.wait()
        return subject

    monkeypatch.setattr(apple_auth, "verify_apple_identity_token", synchronized)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda item: client.post(
                    URL, headers=item[0], json=item[1]
                ).status_code,
                requests,
            )
        )
    assert sorted(results) == [200, 409]
    with storage._connect() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM identities WHERE provider = 'apple'"
        ).fetchone()[0]
        assert count == 1
