"""One isolated App Store environment per process. No production player DB."""

import asyncio
import hashlib
import os
import sqlite3
import time
from pathlib import Path
from uuid import UUID

import requests
from appstoreserverlibrary.signed_data_verifier import (
    VerificationException,
    VerificationStatus,
)
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

import ios_premium as premium
import storage


def _signed(body, key):
    value = body.get(key) if isinstance(body, dict) else None
    if not isinstance(value, str) or not 1 <= len(value) <= 100_000:
        raise ValueError()
    return value


def verified_notification(body, check):
    message = check.verify_and_decode_notification(_signed(body, "signedPayload"))
    if (
        message.version != "2.0"
        or not message.rawNotificationType
        or not message.signedDate
    ):
        raise ValueError()
    uid = str(UUID(message.notificationUUID or ""))
    data = message.data
    tx = None
    if data:
        if data.appAppleId is not None and data.appAppleId != int(
            os.environ["IOS_APP_APPLE_ID"]
        ):
            raise ValueError()
        if data.signedTransactionInfo:
            tx = check.verify_and_decode_transaction(data.signedTransactionInfo)
        if data.signedRenewalInfo:
            renewal = check.verify_and_decode_renewal_info(data.signedRenewalInfo)
            if tx and tx.originalTransactionId != renewal.originalTransactionId:
                raise ValueError()
    return uid, message, tx


def _receive(body, sandbox):
    uid, message, tx = verified_notification(body, premium.verifier())
    with storage._connect() as db:
        if db.execute("SELECT 1 FROM notifications WHERE uuid=?", (uid,)).fetchone():
            return
    if os.getenv("IOS_STORE_FORWARD_V2") == "1":
        # Only the signed envelope crosses the service boundary. The release API
        # validates it independently and deduplicates before we acknowledge Apple.
        suffix = "sandbox" if sandbox else "production"
        response = requests.post(
            "http://127.0.0.1:8080/v1/premium/notifications/" + suffix,
            json={"signedPayload": body["signedPayload"]},
            timeout=15,
            allow_redirects=False,
        )
        if response.status_code != 204:
            raise requests.RequestException()
    outcome = "recorded"
    if sandbox and tx and tx.productId in premium.products() and tx.appAccountToken:
        try:
            premium.accept(tx)
            outcome = "matched"
        except premium.WrongOwner:
            outcome = "unmatched"
    with storage._connect() as db:
        db.execute(
            """INSERT INTO notifications
            (uuid,kind,subtype,signed,tx,original,product,expires,revoked,outcome)
            VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(uuid) DO NOTHING""",
            (
                uid,
                message.rawNotificationType,
                message.rawSubtype,
                message.signedDate,
                tx.transactionId if tx else None,
                tx.originalTransactionId if tx else None,
                tx.productId if tx else None,
                tx.expiresDate if tx else None,
                tx.revocationDate if tx else None,
                outcome,
            ),
        )


def _player(auth):
    if not auth.lower().startswith("bearer ") or not auth[7:].strip():
        raise PermissionError()
    response = requests.get(
        "http://127.0.0.1:8080/v1/me",
        headers={"Authorization": auth},
        timeout=5,
        allow_redirects=False,
    )
    if response.status_code == 401:
        raise PermissionError()
    if response.status_code != 200:
        raise requests.RequestException()
    return int(response.json()["player_id"])


def _analysis_access(db, player, now):
    _, state = premium._status(db, player, now)
    plan = state["plan"]
    return {
        "wouldAllowWithExhaustedQuota": plan in ("monthly", "yearly"),
        "executionEnabled": False,
        "plan": plan,
        "expiresAt": state["expiresAt"],
    }


def _review(action, auth, body):
    player = _player(auth)
    session = hashlib.sha256(auth.encode()).digest()
    now = int(time.time())
    if action == "session":
        app = premium.verifier().verify_and_decode_app_transaction(
            _signed(body, "signedAppTransaction")
        )
        if app.appAppleId is not None and app.appAppleId != int(
            os.environ["IOS_APP_APPLE_ID"]
        ):
            raise ValueError()
        with storage._connect() as db:
            db.execute("DELETE FROM grants WHERE expires<=?", (now,))
            db.execute(
                "INSERT OR IGNORE INTO players(id,created_at) VALUES (?,datetime('now'))",
                (player,),
            )
            db.execute(
                "INSERT OR REPLACE INTO grants VALUES (?,?,?)",
                (session, player, now + 86400),
            )
    else:
        with storage._connect() as db:
            if action == "analysis-access":
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
            if not db.execute(
                "SELECT 1 FROM grants WHERE session=? AND player=? AND expires>?",
                (session, player, now),
            ).fetchone():
                return Response(status_code=403)
            if action == "analysis-access":
                return JSONResponse(
                    _analysis_access(db, player, now),
                    headers={"Cache-Control": "no-store"},
                )
        if action == "transactions":
            tx = premium.verifier().verify_and_decode_transaction(
                _signed(body, "signedTransaction")
            )
            premium.accept(tx, player)
        elif action == "events":
            if not isinstance(body, dict):
                raise ValueError()
            premium.track(player, body)
            return Response(status_code=204)
    with storage._connect() as db:
        state = premium._status(db, player, int(time.time()))[1]
    return JSONResponse(state, headers={"Cache-Control": "no-store"})


def create_app():
    env = os.environ["IOS_STORE_ENVIRONMENT"]
    if env not in ("Production", "Sandbox") or premium.enabled():
        raise RuntimeError("Expected an isolated App Store environment")
    sandbox = env == "Sandbox"
    if len(premium.products()) != 2 or not all(premium.products()):
        raise RuntimeError("Missing products")
    premium.verifier()
    storage.DB_PATH = Path(os.environ["STATE_DIRECTORY"]) / (env + ".sqlite3")
    with storage._connect() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS notifications (
            uuid TEXT PRIMARY KEY, kind TEXT NOT NULL, subtype TEXT, signed INTEGER NOT NULL,
            tx TEXT, original TEXT, product TEXT, expires INTEGER, revoked INTEGER,
            outcome TEXT NOT NULL, received TEXT DEFAULT CURRENT_TIMESTAMP)"""
        )
        if sandbox:
            storage._init_db(db)
            db.execute(
                """CREATE TABLE IF NOT EXISTS grants (
                session BLOB PRIMARY KEY, player INTEGER NOT NULL, expires INTEGER NOT NULL)"""
            )
    if sandbox:
        premium.initialize_tables()

    callback = "/v1/premium/notifications/" + env.lower()

    async def handle(request):
        try:
            body = await request.json() if request.method == "POST" else None
            if request.scope["path"] == callback:
                await asyncio.to_thread(_receive, body, sandbox)
                return Response(status_code=204)
            return await asyncio.to_thread(
                _review,
                request.url.path.rsplit("/", 1)[-1],
                request.headers.get("authorization", ""),
                body,
            )
        except PermissionError:
            return Response(status_code=401)
        except premium.WrongOwner:
            return Response(status_code=409)
        except VerificationException as exc:
            if exc.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
                return Response(status_code=503)
            return JSONResponse({"error": "invalid_signature"}, status_code=400)
        except (ValueError, RecursionError):
            return JSONResponse({"error": "invalid_payload"}, status_code=400)
        except (sqlite3.Error, requests.RequestException):
            return Response(status_code=503)

    routes = [Route(callback, handle, methods=["POST"])]
    if sandbox:
        prefix = "/sandbox/v1/premium"
        routes.append(Route(prefix, handle, methods=["GET"]))
        routes.append(Route(prefix + "/analysis-access", handle, methods=["GET"]))
        for action in ("session", "transactions", "events"):
            routes.append(Route(prefix + "/" + action, handle, methods=["POST"]))
    return Starlette(routes=routes)
