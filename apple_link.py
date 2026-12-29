"""Добровольная привязка Sign in with Apple без переключения игрока."""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import sqlite3
import time

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

import apple_auth
import storage

_BUNDLE = "app.advantace.ios"
_TTL = 300
_HEADERS = {"Cache-Control": "no-store"}


def _reply(status: str, code: int = 200, **extra) -> JSONResponse:
    return JSONResponse({"status": status, **extra}, status_code=code, headers=_HEADERS)


def _status(conn, token: str, player: int) -> str:
    row = conn.execute(
        """SELECT
               EXISTS(SELECT 1 FROM identities WHERE player_id=s.player_id AND provider=?) AS guest,
               EXISTS(SELECT 1 FROM identities WHERE player_id=s.player_id AND provider=?) AS apple
           FROM api_sessions s JOIN players p ON p.id=s.player_id
           WHERE s.token=? AND s.player_id=?""",
        (storage.PROVIDER_GUEST, storage.PROVIDER_APPLE, token, player),
    ).fetchone()
    if not row:
        return "unauthorized"
    if row["apple"]:
        return "linked"
    return "available" if row["guest"] else "unavailable"


def _step(token: str, player: int, step: str, nonce: str = "", subject: str = ""):
    # The Apple request runs outside the transaction. Recheck the session and
    # guest before both claiming the proof and committing a new identity.
    with storage._connect() as conn:
        if step != "status":
            conn.execute("BEGIN IMMEDIATE")
        state = _status(conn, token, player)
        if state == "unauthorized":
            return _reply(state, 401)
        if step == "status":
            return _reply(state)
        if state != "available":
            return _reply("conflict", 409)
        session_key = hashlib.sha256(token.encode()).digest()
        now = int(time.time())
        conn.execute(
            """CREATE TABLE IF NOT EXISTS apple_link_challenges(
                   session_key BLOB PRIMARY KEY, player_id INTEGER NOT NULL
                       REFERENCES players(id) ON DELETE CASCADE,
                   nonce TEXT NOT NULL, expires_at INTEGER NOT NULL, claimed INTEGER NOT NULL
               )"""
        )
        if step == "challenge":
            conn.execute(
                "DELETE FROM apple_link_challenges WHERE expires_at<=?", (now,)
            )
            nonce = apple_auth.LINK_NONCE_PREFIX + secrets.token_hex(32)
            conn.execute(
                """INSERT OR REPLACE INTO apple_link_challenges
                   (session_key, player_id, nonce, expires_at, claimed) VALUES (?, ?, ?, ?, 0)""",
                (session_key, player, nonce, now + _TTL),
            )
            return _reply("available", nonce=nonce)
        args = (session_key, player, nonce, now)
        if step == "claim":
            claimed = conn.execute(
                """UPDATE apple_link_challenges SET claimed=1
                   WHERE session_key=? AND player_id=? AND nonce=? AND expires_at>? AND claimed=0""",
                args,
            )
            return None if claimed.rowcount == 1 else _reply("expired", 410)
        if step != "attach" or not subject:
            return _reply("invalid", 422)
        spent = conn.execute(
            """DELETE FROM apple_link_challenges
               WHERE session_key=? AND player_id=? AND nonce=? AND expires_at>? AND claimed=1""",
            args,
        )
        if spent.rowcount != 1:
            return _reply("expired", 410)
        # Both identities constraints must hold. Never reassign an existing subject.
        try:
            conn.execute(
                """INSERT INTO identities(player_id, provider, subject, created_at)
                   VALUES (?, ?, ?, ?)""",
                (player, storage.PROVIDER_APPLE, subject, storage._now_sql()),
            )
        except sqlite3.IntegrityError:
            return _reply("conflict", 409)
        return _reply("linked")


def build_routes(bearer_player, auth_error) -> list:
    async def handle(request: Request) -> JSONResponse:
        try:
            player = bearer_player(request)
        except auth_error:
            return _reply("unauthorized", 401)
        token = request.state.token
        if os.getenv("APPLE_BUNDLE_ID", "").strip() != _BUNDLE:
            return _reply("unavailable", 503)
        if request.method in ("GET", "HEAD"):
            return await asyncio.to_thread(_step, token, player, "status")
        if request.url.path.endswith("/challenge"):
            return await asyncio.to_thread(_step, token, player, "challenge")
        try:
            body = await request.json()
        except ValueError:
            return _reply("invalid", 400)
        if not isinstance(body, dict):
            return _reply("invalid", 400)
        proof, nonce = body.get("identity_token"), body.get("nonce")
        if not (
            isinstance(proof, str)
            and 0 < len(proof) <= 16384
            and isinstance(nonce, str)
            and nonce.isascii()
            and len(nonce) <= 100
        ):
            return _reply("invalid", 400)
        issue = await asyncio.to_thread(_step, token, player, "claim", nonce)
        if issue is not None:
            return issue
        try:
            subject = await asyncio.to_thread(
                apple_auth.verify_apple_identity_token,
                proof,
                audience=_BUNDLE,
                expected_nonce=nonce,
            )
        except Exception:
            return _reply("invalid", 422)
        return await asyncio.to_thread(_step, token, player, "attach", nonce, subject)

    return [
        Route("/v1/me/apple", handle, methods=["GET", "POST"]),
        Route("/v1/me/apple/challenge", handle, methods=["POST"]),
    ]
