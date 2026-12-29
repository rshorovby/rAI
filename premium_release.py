"""Authenticated StoreKit sessions for the public iOS API."""

import asyncio
import os
import sqlite3

from appstoreserverlibrary.signed_data_verifier import (
    VerificationException,
    VerificationStatus,
)
from starlette.responses import JSONResponse, Response

import ios_premium as premium
import storage
from ios_premium import PRODUCTION, SANDBOX
from store_v2 import verified_notification


def _status(state):
    return JSONResponse(state, headers={"Cache-Control": "no-store"})


def _environment(body):
    signed = body.get("signedAppTransaction")
    if not isinstance(signed, str) or not 1 <= len(signed) <= 100_000:
        raise ValueError()
    # Sandbox permits a missing appAppleId, so check that environment first.
    # Only the library's verified wrong-environment result warrants a second try.
    try:
        app = premium.verifier(SANDBOX).verify_and_decode_app_transaction(signed)
        environment = SANDBOX
    except VerificationException as exc:
        if exc.status != VerificationStatus.INVALID_ENVIRONMENT:
            raise
        app = premium.verifier(PRODUCTION).verify_and_decode_app_transaction(signed)
        environment = PRODUCTION
    if app.receiptType != environment or app.bundleId != os.environ["APPLE_BUNDLE_ID"]:
        raise ValueError()
    if (
        environment == PRODUCTION or app.appAppleId is not None
    ) and app.appAppleId != int(os.environ["IOS_APP_APPLE_ID"]):
        raise ValueError()
    return environment


def _bind(player, token, body):
    environment = _environment(body)
    with storage._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM api_sessions WHERE player_id=? AND token=?", (player, token)
        ).fetchone():
            return Response(status_code=401)
        db.execute(
            "INSERT OR IGNORE INTO ios_premium_sessions(session,player,environment) VALUES(?,?,?)",
            (token, player, environment),
        )
        if not db.execute(
            "SELECT 1 FROM ios_premium_sessions WHERE session=? AND player=? AND environment=?",
            (token, player, environment),
        ).fetchone():
            return JSONResponse(
                {"error": "premium_environment_conflict"}, status_code=409
            )
    return _status(premium.status(player, environment))


def _bound(player, token):
    with storage._connect() as db:
        # A rollout can be paused while a Sandbox bearer is still active.
        # Do not silently convert its next upload to Production.
        if (
            not premium.configured()
            and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ios_premium_sessions'"
            ).fetchone()
        ):
            return None
        row = db.execute(
            "SELECT environment FROM ios_premium_sessions WHERE session=? AND player=?",
            (token, player),
        ).fetchone()
        return row[0] if row else None


def execution_environment(player, token):
    # Older builds do not negotiate a store environment. They retain the
    # normal server-side allowance and cannot present a Sandbox entitlement.
    environment = _bound(player, token) or PRODUCTION
    if not premium.execution_enabled(environment):
        raise PermissionError()
    return environment


def _receive(body, environment):
    if not premium.enabled(environment):
        return Response(status_code=503)
    uid, _, tx = verified_notification(body, premium.verifier(environment))
    with premium.connect(environment) as db:
        if db.execute(
            "SELECT 1 FROM ios_notifications WHERE uuid=?", (uid,)
        ).fetchone():
            return Response(status_code=204)
        if tx and tx.productId in premium.products():
            try:
                premium.accept(tx, environment=environment)
            except premium.WrongOwner:
                # The same URL also receives isolated diagnostic transactions.
                # Never create or reassign a player based on a notification.
                return Response(status_code=204)
        db.execute("INSERT OR IGNORE INTO ios_notifications(uuid) VALUES (?)", (uid,))
    return Response(status_code=204)


def _dispatch(action, player, token, body):
    if action in ("sandbox", "production"):
        return _receive(body, SANDBOX if action == "sandbox" else PRODUCTION)
    if not premium.configured():
        return (
            _status({"enabled": False})
            if action in ("premium", "session")
            else Response(status_code=404)
        )
    if action == "session":
        return _bind(player, token, body)
    if action == "notifications":
        # Compatibility with the original Production-only webhook.
        if not premium.enabled():
            return Response(status_code=404)
        premium.ingest(body, True, None, PRODUCTION)
        return Response(status_code=204)
    environment = _bound(player, token)
    if environment is None:
        if action == "premium":
            return _status({"enabled": False})
        return JSONResponse({"error": "premium_session_required"}, status_code=403)
    if action == "premium":
        return _status(premium.status(player, environment))
    if not premium.enabled(environment):
        return Response(status_code=404)
    if action == "events":
        premium.track(player, body, environment)
        return Response(status_code=204)
    premium.ingest(body, False, player, environment)
    return _status(premium.status(player, environment))


async def handle(request, player=None):
    action = request.scope["path"].rsplit("/", 1)[-1]
    try:
        body = await request.json() if request.method == "POST" else {}
        if not isinstance(body, dict):
            raise ValueError()
        return await asyncio.to_thread(
            _dispatch, action, player, getattr(request.state, "token", None), body
        )
    except premium.WrongOwner:
        return Response(status_code=204 if action == "notifications" else 409)
    except VerificationException as exc:
        if exc.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
            return Response(status_code=503)
        return JSONResponse({"error": "invalid_signature"}, status_code=400)
    except (ValueError, RecursionError):
        return JSONResponse({"error": "invalid_payload"}, status_code=400)
    except sqlite3.Error:
        return Response(status_code=503)
