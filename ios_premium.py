"""Entitlements and usage isolated from Telegram billing."""

import calendar
import json
import os
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import storage


def enabled():
    return os.getenv("IOS_PREMIUM_ENABLED") == "1"


@lru_cache(maxsize=1)
def verifier():
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

    environment = {
        "Production": Environment.PRODUCTION,
        "Sandbox": Environment.SANDBOX,
    }[os.environ["IOS_STORE_ENVIRONMENT"]]
    roots = [
        Path(p).read_bytes() for p in os.environ["IOS_APPLE_ROOTS"].split(os.pathsep)
    ]
    return SignedDataVerifier(
        roots,
        True,
        environment,
        os.environ["APPLE_BUNDLE_ID"],
        int(os.environ["IOS_APP_APPLE_ID"]),
    )


def products():
    return {
        os.environ[f"IOS_PRODUCT_{plan.upper()}"]: plan
        for plan in ("monthly", "yearly")
    }


def initialize():
    if not enabled():
        return
    if len(products()) != 2 or not all(products()):
        raise ValueError("Configure both iOS products")
    verifier()
    with storage._connect() as db:
        db.executescript(
            """
        CREATE TABLE IF NOT EXISTS ios_accounts (
          player INTEGER PRIMARY KEY REFERENCES players(id) ON DELETE CASCADE,
          token TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ios_transactions (
          tx TEXT PRIMARY KEY, original TEXT NOT NULL, player INTEGER NOT NULL
          REFERENCES ios_accounts(player) ON DELETE CASCADE,
          plan TEXT NOT NULL, started INTEGER NOT NULL, expires INTEGER NOT NULL,
          signed INTEGER NOT NULL, revoked INTEGER NOT NULL, trial INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ios_tx_owner ON ios_transactions(original);
        CREATE INDEX IF NOT EXISTS ios_tx_player ON ios_transactions(player,started DESC);
        CREATE TABLE IF NOT EXISTS ios_usage (
          id TEXT PRIMARY KEY, player INTEGER NOT NULL REFERENCES ios_accounts(player) ON DELETE CASCADE,
          period TEXT NOT NULL, kind TEXT NOT NULL, reserved INTEGER NOT NULL, done INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ios_period ON ios_usage(player, period, kind);
        """
        )


def _account(db, player):
    row = db.execute(
        "SELECT token FROM ios_accounts WHERE player=?", (player,)
    ).fetchone()
    if row:
        return row[0]
    db.execute(
        "INSERT OR IGNORE INTO ios_accounts VALUES (?,?)", (player, str(uuid4()))
    )
    return db.execute(
        "SELECT token FROM ios_accounts WHERE player=?", (player,)
    ).fetchone()[0]


def month_window(started, now):
    start = datetime.fromtimestamp(started, timezone.utc)
    today = datetime.fromtimestamp(now, timezone.utc)

    def anchor(index):
        year, month = divmod(index, 12)
        month += 1
        day = min(start.day, calendar.monthrange(year, month)[1])
        return int(start.replace(year=year, month=month, day=day).timestamp())

    i = today.year * 12 + today.month - 1
    if anchor(i) > now:
        i -= 1
    return anchor(i), anchor(i + 1)


def _status(db, player, now):
    token = _account(db, player)
    tx = db.execute(
        "SELECT * FROM ios_transactions WHERE player=? AND started<=? ORDER BY started DESC,signed DESC LIMIT 1",
        (player, now),
    ).fetchone()
    plan = expires = reset = None
    period = "free"
    if tx and not tx["revoked"] and tx["expires"] > now:
        plan, expires = tx["plan"], tx["expires"]
        start, end = month_window(tx["started"], now)
        period = f"{tx['tx']}/{start}"
        reset = min(end, expires)
    used = dict(
        db.execute(
            "SELECT kind,count(*) FROM ios_usage WHERE player=? AND period=? AND (done=1 OR reserved>?) GROUP BY kind",
            (player, period, now - 1800),
        )
    )
    return period, dict(
        enabled=True,
        accountToken=token,
        plan=plan,
        expiresAt=expires,
        resetsAt=reset,
        videosLeft=max(0, (12 if plan else 1) - used.get("video", 0)),
        questionsLeft=None if plan else max(0, 2 - used.get("ai", 0)),
    )


def status(player):
    if not enabled():
        return {"enabled": False}
    with storage._connect() as db:
        return _status(db, player, int(time.time()))[1]


def reserve(player, kind):
    if not enabled():
        return ""
    with storage._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        period, state = _status(db, player, now)
        key = "videosLeft" if kind == "video" else "questionsLeft"
        if state[key] == 0:
            _event(
                db,
                player,
                "quota_reached",
                {
                    "source": "video" if kind == "video" else "chat",
                    "plan": state["plan"],
                },
            )
            return None
        if kind == "video":
            _event(
                db,
                player,
                "analysis_requested",
                {"source": "video", "plan": state["plan"]},
            )
        ticket = str(uuid4())
        db.execute(
            "INSERT INTO ios_usage VALUES (?,?,?,?,?,0)",
            (ticket, player, period, kind, now),
        )
        return ticket


def _event(db, player, name, payload):
    db.execute(
        "INSERT INTO events(user_id,event_type,created_at,payload) VALUES(?,?,datetime('now'),?)",
        (player, "ios_" + name, json.dumps(payload)),
    )


def settle(ticket, success):
    if not ticket:
        return
    with storage._connect() as db:
        if not success:
            db.execute("DELETE FROM ios_usage WHERE id=? AND done=0", (ticket,))
            return
        if db.execute(
            "UPDATE ios_usage SET done=1 WHERE id=? AND done=0", (ticket,)
        ).rowcount:
            row = db.execute("SELECT * FROM ios_usage WHERE id=?", (ticket,)).fetchone()
            _event(
                db,
                row["player"],
                "analysis_completed" if row["kind"] == "video" else "ai_answered",
                {"access": "free" if row["period"] == "free" else "premium"},
            )


class WrongOwner(Exception):
    pass


def accept(tx, player=None):
    plan = products().get(tx.productId)
    if not plan or not all(
        (
            tx.appAccountToken,
            tx.originalTransactionId,
            tx.transactionId,
            tx.purchaseDate,
            tx.expiresDate,
            tx.signedDate,
        )
    ):
        raise ValueError("Invalid transaction")
    revoked = bool(tx.revocationDate or tx.isUpgraded)
    trial = tx.rawOfferDiscountType == "FREE_TRIAL"
    with storage._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT player FROM ios_accounts WHERE token=?", (str(tx.appAccountToken),)
        ).fetchone()
        if not row or (player is not None and row[0] != player):
            raise WrongOwner()
        owner = row[0]
        if db.execute(
            "SELECT 1 FROM ios_transactions WHERE original=? AND player<>?",
            (tx.originalTransactionId, owner),
        ).fetchone():
            raise WrongOwner()
        old = db.execute(
            "SELECT * FROM ios_transactions WHERE tx=?", (tx.transactionId,)
        ).fetchone()
        if old and (
            old["player"] != owner or old["original"] != tx.originalTransactionId
        ):
            raise WrongOwner()
        if old and old["signed"] >= tx.signedDate:
            return
        db.execute(
            "INSERT OR REPLACE INTO ios_transactions VALUES(?,?,?,?,?,?,?,?,?)",
            (
                tx.transactionId,
                tx.originalTransactionId,
                owner,
                plan,
                tx.purchaseDate // 1000,
                tx.expiresDate // 1000,
                tx.signedDate,
                revoked,
                trial,
            ),
        )
        if revoked and (not old or not old["revoked"]):
            _event(db, owner, "subscription_revoked", {"plan": plan})
        elif not old and not revoked:
            name = "trial_started" if trial else "subscription_paid"
            if (
                not trial
                and db.execute(
                    "SELECT 1 FROM ios_transactions WHERE original=? AND started<? AND trial=0",
                    (tx.originalTransactionId, tx.purchaseDate // 1000),
                ).fetchone()
            ):
                name = "subscription_renewed"
            _event(db, owner, name, {"plan": plan})


def ingest(data, notification, player):
    from appstoreserverlibrary.signed_data_verifier import VerificationException

    signed = data.get("signedPayload" if notification else "signedTransaction")
    if not isinstance(signed, str) or not signed or len(signed) > 100000:
        raise ValueError()
    check = verifier()
    try:
        if notification:
            message = check.verify_and_decode_notification(signed)
            signed = message.data.signedTransactionInfo if message.data else None
            if not signed:
                return
        tx = check.verify_and_decode_transaction(signed)
    except VerificationException as exc:
        raise ValueError() from exc
    if notification and tx.productId not in products():
        return
    accept(tx, player)


def track(player, data):
    name = data.get("name")
    source = data.get("source")
    plan = data.get("plan")
    if name not in (
        "paywall_viewed",
        "paywall_ready",
        "paywall_load_failed",
        "free_analysis_selected",
        "plan_selected",
        "purchase_started",
        "purchase_cancelled",
        "purchase_failed",
        "purchase_pending",
        "restored",
        "restore_empty",
        "restore_failed",
        "report_viewed",
        "onboarding_completed",
        "paywall_closed",
    ):
        raise ValueError()
    variants = {
        "onboarding": ("a1",),
        "report": ("a2", "standard"),
        "video": ("a2", "standard"),
        "chat": ("standard",),
        "account": ("standard",),
    }
    if not isinstance(source, str) or source not in variants:
        raise ValueError()
    if plan not in ("monthly", "yearly", ""):
        raise ValueError()
    payload = {"source": source, "plan": plan}
    # Older clients omit the variant. Never infer one from the entry point.
    if "variant" in data:
        if name in ("report_viewed", "onboarding_completed"):
            raise ValueError()
        if data["variant"] not in variants[source]:
            raise ValueError()
        payload["variant"] = data["variant"]
    if name == "free_analysis_selected" and payload.get("variant") != "a1":
        raise ValueError()
    if "trialOffered" in data:
        if "variant" not in payload or data["trialOffered"] not in ("yes", "no"):
            raise ValueError()
        payload["trialOffered"] = data["trialOffered"]
    with storage._connect() as db:
        _event(db, player, name, payload)
