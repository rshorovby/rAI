"""Entitlements and usage isolated from Telegram billing."""

import json
import os
import sqlite3
import time
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import storage

PRODUCTION = "Production"
SANDBOX = "Sandbox"


def enabled(environment=PRODUCTION):
    key = {PRODUCTION: "IOS_PREMIUM_ENABLED", SANDBOX: "IOS_PREMIUM_SANDBOX_ENABLED"}[
        environment
    ]
    return os.getenv(key) == "1"


def configured():
    return enabled() or enabled(SANDBOX)


def _legacy_free(environment):
    return (
        environment == PRODUCTION
        and os.getenv("IOS_PREMIUM_FREE_LIMITS_ENABLED") != "1"
    )


def execution_enabled(environment):
    if environment == PRODUCTION:
        return True
    return (
        enabled(environment)
        and os.getenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED") == "1"
    )


def _sandbox_path():
    return storage.DB_PATH.with_name(storage.DB_PATH.stem + ".ios-sandbox.sqlite3")


def connect(environment=PRODUCTION):
    if environment == PRODUCTION:
        return storage._connect()
    if environment != SANDBOX:
        raise ValueError("Invalid store environment")
    db = sqlite3.connect(_sandbox_path(), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def delete_sandbox_profile(player):
    # The main player deletion cascades Production rows. Release Sandbox
    # lives in a separate database, including when its flag is paused.
    if not _sandbox_path().is_file():
        return
    with connect(SANDBOX) as db:
        db.execute("DELETE FROM events WHERE user_id=?", (player,))
        db.execute("DELETE FROM players WHERE id=?", (player,))


@lru_cache(maxsize=3)
def verifier(environment=None):
    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

    environment = {
        "Production": Environment.PRODUCTION,
        "Sandbox": Environment.SANDBOX,
    }[environment or os.environ["IOS_STORE_ENVIRONMENT"]]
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
    if not configured():
        return
    if len(products()) != 2 or not all(products()):
        raise ValueError("Configure both iOS products")
    with storage._connect() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS ios_premium_sessions (
           session TEXT PRIMARY KEY REFERENCES api_sessions(token) ON DELETE CASCADE,
           player INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
           environment TEXT NOT NULL CHECK(environment IN ('Production','Sandbox'))
        )"""
        )
    for environment in (PRODUCTION, SANDBOX):
        verifier(environment)
        if enabled(environment):
            initialize_tables(environment)


def initialize_tables(environment=PRODUCTION):
    with connect(environment) as db:
        if environment == SANDBOX:
            db.executescript(
                """
            CREATE TABLE IF NOT EXISTS players (id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                event_type TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL
            );
            """
            )
        db.executescript(
            """
        CREATE TABLE IF NOT EXISTS ios_notifications (
            uuid TEXT PRIMARY KEY, received TEXT DEFAULT CURRENT_TIMESTAMP
        );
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


def _status(db, player, now):
    token = _account(db, player)
    tx = db.execute(
        "SELECT * FROM ios_transactions WHERE player=? AND started<=? ORDER BY started DESC,signed DESC LIMIT 1",
        (player, now),
    ).fetchone()
    if tx and not tx["revoked"] and tx["expires"] > now:
        plan, expires = tx["plan"], tx["expires"]
        period = f"premium/{tx['tx']}"
        videos = questions = None
    else:
        plan = expires = None
        period = "free"
        used = dict(
            db.execute(
                "SELECT kind,count(*) FROM ios_usage WHERE player=? AND period=? AND (done=1 OR reserved>?) GROUP BY kind",
                (player, period, now - 1800),
            )
        )
        videos = max(0, 1 - used.get("video", 0))
        questions = max(0, 2 - used.get("ai", 0))
    return period, dict(
        enabled=True,
        accountToken=token,
        plan=plan,
        expiresAt=expires,
        resetsAt=None,
        videosLeft=videos,
        questionsLeft=questions,
    )


def status(player, environment=PRODUCTION):
    if not enabled(environment):
        return {"enabled": False}
    with connect(environment) as db:
        if environment == SANDBOX:
            db.execute("INSERT OR IGNORE INTO players(id) VALUES (?)", (player,))
        period, state = _status(db, player, int(time.time()))
    if period == "free" and _legacy_free(environment):
        # The monthly allowance uses its own DB connection, after account creation.
        import billing

        state["videosLeft"] = billing.get_plan(player).analyses_left
        state["questionsLeft"] = None
    return dict(
        state,
        environment=environment,
        executionEnabled=execution_enabled(environment),
    )


def reserve(player, kind, environment=PRODUCTION):
    if not execution_enabled(environment):
        return None
    if not enabled(environment):
        return ""
    with connect(environment) as db:
        db.execute("BEGIN IMMEDIATE")
        if environment == SANDBOX:
            db.execute("INSERT OR IGNORE INTO players(id) VALUES (?)", (player,))
        now = int(time.time())
        period, state = _status(db, player, now)
        if period == "free" and _legacy_free(environment):
            # Use the same legacy path as when purchases were disabled.
            return ""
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
        return (environment, ticket)


def _event(db, player, name, payload):
    db.execute(
        "INSERT INTO events(user_id,event_type,created_at,payload) VALUES(?,?,datetime('now'),?)",
        (player, "ios_" + name, json.dumps(payload)),
    )


def settle(ticket, success):
    if not ticket:
        return
    environment, ticket = ticket
    with connect(environment) as db:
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


def accept(tx, player=None, environment=PRODUCTION):
    plan = products().get(tx.productId)
    if not plan or not all(
        (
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
    with connect(environment) as db:
        db.execute("BEGIN IMMEDIATE")
        if tx.appAccountToken:
            row = db.execute(
                "SELECT player FROM ios_accounts WHERE token=?",
                (str(tx.appAccountToken),),
            ).fetchone()
        elif player is None:
            # A signed renewal/refund may omit the appAccountToken. Only an
            # already owned original in this exact environment may be updated.
            row = db.execute(
                "SELECT player FROM ios_transactions WHERE original=? LIMIT 1",
                (tx.originalTransactionId,),
            ).fetchone()
        else:
            raise WrongOwner()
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


def ingest(data, notification, player, environment=PRODUCTION):
    from appstoreserverlibrary.signed_data_verifier import VerificationException

    signed = data.get("signedPayload" if notification else "signedTransaction")
    if not isinstance(signed, str) or not signed or len(signed) > 100000:
        raise ValueError()
    check = verifier(environment)
    try:
        if notification:
            message = check.verify_and_decode_notification(signed)
            signed = message.data.signedTransactionInfo if message.data else None
            if not signed:
                return
        tx = check.verify_and_decode_transaction(signed)
    except VerificationException as exc:
        from appstoreserverlibrary.signed_data_verifier import VerificationStatus

        if exc.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
            raise
        raise ValueError() from exc
    if notification and tx.productId not in products():
        return
    accept(tx, player, environment)


def track(player, data, environment=PRODUCTION):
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
    with connect(environment) as db:
        _event(db, player, name, payload)
