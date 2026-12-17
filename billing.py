"""Тарифы, квоты и подписки (Telegram Stars).

Option B: free / ai_pro / coach_pro и разовый кредит coach_one.
Пока MONETIZATION_ENABLED выключен, квоты и гейты не применяются.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import storage

PLAN_FREE = "free"
PLAN_PRO = "pro"  # legacy, в рантайме считается как ai_pro
PLAN_AI_PRO = "ai_pro"
PLAN_COACH_PRO = "coach_pro"

SKU_AI_PRO = PLAN_AI_PRO
SKU_COACH_PRO = PLAN_COACH_PRO
SKU_COACH_ONE = "coach_one"

STATUS_ACTIVE = "active"
STATUS_EXPIRED = "expired"
STATUS_CANCELED = "canceled"

PROVIDER_STARS = "stars"
PROVIDER_WEB = "web"
PROVIDER_ADMIN = "admin"

PAID_PLANS = (PLAN_PRO, PLAN_AI_PRO, PLAN_COACH_PRO)
SUBSCRIPTION_SKUS = (SKU_AI_PRO, SKU_COACH_PRO)
ALL_SKUS = (SKU_AI_PRO, SKU_COACH_PRO, SKU_COACH_ONE)

FREE_ANALYSES_PER_MONTH = 2
PRO_ANALYSES_PER_MONTH = 30
AI_PRO_ANALYSES_PER_MONTH = PRO_ANALYSES_PER_MONTH
COACH_PRO_ANALYSES_PER_MONTH = PRO_ANALYSES_PER_MONTH
COACH_PRO_REVIEWS_PER_PERIOD = 4
FREE_HISTORY_LIMIT = 3
FREE_MAX_VIDEO_SECONDS = 20
PRO_MAX_VIDEO_SECONDS = 20
GRACE_DAYS = 3
PRO_MONTHS_DEFAULT = 1


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


MONETIZATION_ENABLED = _env_flag("MONETIZATION_ENABLED", default=False)
OPEN_BETA_ANALYSES_PER_MONTH = 10_000
OPEN_BETA_MAX_VIDEO_SECONDS = PRO_MAX_VIDEO_SECONDS

STARS_PRICES = {
    SKU_AI_PRO: 300,
    SKU_COACH_PRO: 850,
    SKU_COACH_ONE: 250,
}
DEFAULT_STARS_PRICE = STARS_PRICES[SKU_COACH_ONE]
STARS_CURRENCY = "XTR"
STARS_PAYLOAD_PREFIX = "advantace:"
LEGACY_STARS_PAYLOAD_PREFIX = "rally_pro_month:"

_TIER_LABELS = {
    "ru": {
        PLAN_FREE: "Free",
        PLAN_AI_PRO: "AI Pro",
        PLAN_COACH_PRO: "Pro + Тренер",
    },
    "en": {
        PLAN_FREE: "Free",
        PLAN_AI_PRO: "AI Pro",
        PLAN_COACH_PRO: "Pro + Coach",
    },
}


@dataclass(frozen=True)
class PlanInfo:
    plan: str
    status: str
    is_pro: bool
    analyses_limit: int
    analyses_used: int
    analyses_left: int
    max_video_seconds: int
    expires_at: Optional[str]
    period_start: datetime
    reset_at: datetime
    tier: str = PLAN_FREE
    coach_reviews_limit: int = 0
    coach_reviews_used: int = 0
    coach_reviews_left: int = 0
    coach_credits: int = 0
    deep_enabled: bool = True
    history_limit: Optional[int] = None
    monetization_enabled: bool = False


@dataclass(frozen=True)
class StarsInvoice:
    sku: str
    player_id: int


def _now() -> datetime:
    return datetime.now()


def _month_start(dt: Optional[datetime] = None) -> datetime:
    d = dt or _now()
    return d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _next_month(dt: datetime) -> datetime:
    if dt.month == 12:
        return dt.replace(year=dt.year + 1, month=1)
    return dt.replace(month=dt.month + 1)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _now_sql(now: Optional[datetime] = None) -> str:
    return (now or _now()).strftime("%Y-%m-%d %H:%M:%S")


def stars_price(sku: str) -> int:
    return STARS_PRICES[sku]


def tier_label(lang: str, tier: str) -> str:
    table = _TIER_LABELS.get(lang) or _TIER_LABELS["en"]
    return table.get(tier, tier)


def renewal_sku(plan: Optional[str]) -> str:
    if plan == PLAN_COACH_PRO:
        return SKU_COACH_PRO
    return SKU_AI_PRO


def normalize_plan(plan: Optional[str]) -> str:
    if plan == PLAN_PRO:
        return PLAN_AI_PRO
    if plan in (PLAN_AI_PRO, PLAN_COACH_PRO, PLAN_FREE):
        return plan or PLAN_FREE
    return PLAN_FREE


def store_plan(plan: str) -> str:
    normalized = normalize_plan(plan)
    if normalized not in (PLAN_AI_PRO, PLAN_COACH_PRO):
        raise ValueError(f"unsupported plan: {plan}")
    return normalized


def get_subscription(user_id: int) -> dict:
    with storage._connect() as conn:
        storage._init_db(conn)
        row = conn.execute(
            "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,)
        ).fetchone()
    if not row:
        return {
            "user_id": user_id,
            "plan": PLAN_FREE,
            "status": STATUS_ACTIVE,
            "started_at": None,
            "expires_at": None,
            "provider": None,
            "last_payment_id": None,
            "coach_reviews_used": 0,
            "coach_review_credits": 0,
        }
    return dict(row)


def _subscription_current(sub: dict, now: Optional[datetime] = None) -> bool:
    if sub.get("plan") not in PAID_PLANS or sub.get("status") != STATUS_ACTIVE:
        return False
    expires = _parse_dt(sub.get("expires_at"))
    if expires is None:
        return True
    current = now or _now()
    return current <= expires + timedelta(days=GRACE_DAYS)


def effective_tier(sub: dict, now: Optional[datetime] = None) -> str:
    if not _subscription_current(sub, now):
        return PLAN_FREE
    return normalize_plan(sub.get("plan"))


def is_pro(user_id: int) -> bool:
    return effective_tier(get_subscription(user_id)) != PLAN_FREE


def _coach_period_left(sub: dict, tier: str) -> tuple[int, int, int]:
    if tier != PLAN_COACH_PRO:
        return 0, 0, 0
    used = int(sub.get("coach_reviews_used") or 0)
    limit = COACH_PRO_REVIEWS_PER_PERIOD
    return limit, used, max(0, limit - used)


def get_plan(user_id: int) -> PlanInfo:
    now = _now()
    period_start = _month_start(now)
    reset_at = _next_month(period_start)
    sub = get_subscription(user_id)
    credits = int(sub.get("coach_review_credits") or 0)

    if not MONETIZATION_ENABLED:
        used = storage.count_analyses_in_period(user_id, period_start)
        left = max(0, OPEN_BETA_ANALYSES_PER_MONTH - used)
        return PlanInfo(
            plan=PLAN_FREE,
            status=STATUS_ACTIVE,
            is_pro=False,
            analyses_limit=OPEN_BETA_ANALYSES_PER_MONTH,
            analyses_used=used,
            analyses_left=left,
            max_video_seconds=OPEN_BETA_MAX_VIDEO_SECONDS,
            expires_at=None,
            period_start=period_start,
            reset_at=reset_at,
            tier=PLAN_FREE,
            coach_credits=credits,
            deep_enabled=True,
            history_limit=None,
            monetization_enabled=False,
        )

    tier = effective_tier(sub, now)
    paid = tier != PLAN_FREE
    if paid:
        used = storage.count_analyses_in_period(user_id, period_start)
        limit = (
            COACH_PRO_ANALYSES_PER_MONTH
            if tier == PLAN_COACH_PRO
            else AI_PRO_ANALYSES_PER_MONTH
        )
    else:
        used = storage.count_billable_analyses(user_id, period_start)
        limit = FREE_ANALYSES_PER_MONTH
    coach_limit, coach_used, coach_left = _coach_period_left(sub, tier)
    return PlanInfo(
        plan=tier,
        status=sub.get("status") or STATUS_ACTIVE,
        is_pro=paid,
        analyses_limit=limit,
        analyses_used=used,
        analyses_left=max(0, limit - used),
        max_video_seconds=(PRO_MAX_VIDEO_SECONDS if paid else FREE_MAX_VIDEO_SECONDS),
        expires_at=sub.get("expires_at") if paid else None,
        period_start=period_start,
        reset_at=reset_at,
        tier=tier,
        coach_reviews_limit=coach_limit,
        coach_reviews_used=coach_used,
        coach_reviews_left=coach_left,
        coach_credits=credits,
        deep_enabled=paid,
        history_limit=None if paid else FREE_HISTORY_LIMIT,
        monetization_enabled=True,
    )


def has_quota(user_id: int) -> bool:
    if not MONETIZATION_ENABLED:
        return True
    return get_plan(user_id).analyses_left > 0


def deep_enabled(user_id: int) -> bool:
    return get_plan(user_id).deep_enabled


def peek_coach_review(user_id: int) -> Optional[str]:
    """Источник разбора тренера без списания: open/first/period/credit или None."""
    if not MONETIZATION_ENABLED:
        return "open"
    sessions = storage.get_session_count(user_id)
    if sessions <= 1 and not storage.has_coach_reviewed_job(user_id):
        return "first"
    sub = get_subscription(user_id)
    tier = effective_tier(sub)
    if tier == PLAN_COACH_PRO:
        used = int(sub.get("coach_reviews_used") or 0)
        if used < COACH_PRO_REVIEWS_PER_PERIOD:
            return "period"
    if int(sub.get("coach_review_credits") or 0) > 0:
        return "credit"
    return None


def coach_message_allowed(user_id: int, job: Optional[dict]) -> bool:
    if not MONETIZATION_ENABLED:
        return True
    if job and int(job.get("coach_review") or 0) == 1:
        return True
    return peek_coach_review(user_id) not in (None, "open")


def commit_coach_review(user_id: int, source: str) -> bool:
    """Списывает квоту. first только помечается вызывающим, open — нет."""
    if source == "first":
        return True
    if source not in ("period", "credit"):
        return False
    with storage._connect() as conn:
        storage._init_db(conn)
        row = conn.execute(
            """
            SELECT coach_reviews_used, coach_review_credits
            FROM subscriptions WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if not row:
            return False
        if source == "period":
            used = int(row["coach_reviews_used"] or 0)
            if used >= COACH_PRO_REVIEWS_PER_PERIOD:
                return False
            conn.execute(
                """
                UPDATE subscriptions
                SET coach_reviews_used = ?
                WHERE user_id = ?
                """,
                (used + 1, user_id),
            )
        else:
            credits = int(row["coach_review_credits"] or 0)
            if credits <= 0:
                return False
            conn.execute(
                """
                UPDATE subscriptions
                SET coach_review_credits = ?
                WHERE user_id = ?
                """,
                (credits - 1, user_id),
            )
        conn.commit()
    return True


def _payment_exists(conn, payment_id: str) -> bool:
    return (
        conn.execute(
            "SELECT id FROM payments WHERE provider_payment_id = ?",
            (payment_id,),
        ).fetchone()
        is not None
    )


def _insert_payment(
    conn,
    user_id: int,
    provider: str,
    payment_id: str,
    amount: int,
    sku: str,
    now: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO payments
            (user_id, provider, provider_payment_id, amount, currency, status,
             created_at, sku)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            provider,
            payment_id,
            int(amount),
            STARS_CURRENCY,
            "paid",
            _now_sql(now),
            sku,
        ),
    )


def _subscription_row(conn, user_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,)
    ).fetchone()
    return dict(row) if row else get_subscription(user_id)


def grant_pro(
    user_id: int,
    months: int = PRO_MONTHS_DEFAULT,
    provider: str = PROVIDER_STARS,
    payment_id: Optional[str] = None,
    plan: str = PLAN_AI_PRO,
    amount: Optional[int] = None,
) -> dict:
    """Выдаёт или продлевает ai_pro / coach_pro. Идемпотентно по payment_id."""
    months = max(1, int(months))
    stored = store_plan(plan)
    now = _now()
    price = STARS_PRICES[stored] if amount is None else int(amount)
    with storage._connect() as conn:
        storage._init_db(conn)
        if payment_id and _payment_exists(conn, payment_id):
            return _subscription_row(conn, user_id)

        current = conn.execute(
            "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,)
        ).fetchone()
        base = now
        if current and current["plan"] in PAID_PLANS and current["expires_at"]:
            cur_exp = _parse_dt(current["expires_at"])
            if cur_exp and cur_exp > now:
                base = cur_exp
        expires = base + timedelta(days=30 * months)
        started = (
            current["started_at"]
            if current and current["plan"] in PAID_PLANS and current["started_at"]
            else _now_sql(now)
        )
        conn.execute(
            """
            INSERT INTO subscriptions
                (user_id, plan, status, started_at, expires_at, provider,
                 last_payment_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                plan = excluded.plan,
                status = excluded.status,
                started_at = COALESCE(subscriptions.started_at, excluded.started_at),
                expires_at = excluded.expires_at,
                provider = excluded.provider,
                last_payment_id = excluded.last_payment_id,
                reminder_sent_at = NULL,
                coach_reviews_used = CASE
                    WHEN excluded.plan = 'coach_pro' THEN 0
                    ELSE subscriptions.coach_reviews_used
                END
            """,
            (
                user_id,
                stored,
                STATUS_ACTIVE,
                started,
                expires.strftime("%Y-%m-%d %H:%M:%S"),
                provider,
                payment_id,
            ),
        )
        if payment_id:
            _insert_payment(conn, user_id, provider, payment_id, price, stored, now)
        conn.commit()
        return _subscription_row(conn, user_id)


def add_coach_credit(
    user_id: int,
    payment_id: Optional[str] = None,
    amount: Optional[int] = None,
    provider: str = PROVIDER_STARS,
) -> dict:
    """+1 несгораемый кредит разбора тренера. Идемпотентно по payment_id."""
    now = _now()
    price = STARS_PRICES[SKU_COACH_ONE] if amount is None else int(amount)
    with storage._connect() as conn:
        storage._init_db(conn)
        if payment_id and _payment_exists(conn, payment_id):
            return _subscription_row(conn, user_id)
        current = conn.execute(
            "SELECT user_id FROM subscriptions WHERE user_id = ?", (user_id,)
        ).fetchone()
        if current:
            conn.execute(
                """
                UPDATE subscriptions
                SET coach_review_credits = coach_review_credits + 1,
                    last_payment_id = COALESCE(?, last_payment_id)
                WHERE user_id = ?
                """,
                (payment_id, user_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO subscriptions
                    (user_id, plan, status, started_at, expires_at, provider,
                     last_payment_id, coach_review_credits, coach_reviews_used)
                VALUES (?, ?, ?, ?, NULL, ?, ?, 1, 0)
                """,
                (
                    user_id,
                    PLAN_FREE,
                    STATUS_ACTIVE,
                    _now_sql(now),
                    provider,
                    payment_id,
                ),
            )
        if payment_id:
            _insert_payment(
                conn, user_id, provider, payment_id, price, SKU_COACH_ONE, now
            )
        conn.commit()
        return _subscription_row(conn, user_id)


def expire_subscriptions() -> list:
    """Помечает просроченные платные тарифы. Возвращает {user_id, plan}."""
    now = _now()
    expired_rows: list = []
    placeholders = ",".join("?" * len(PAID_PLANS))
    with storage._connect() as conn:
        storage._init_db(conn)
        rows = conn.execute(
            f"""
            SELECT user_id, plan, expires_at FROM subscriptions
            WHERE plan IN ({placeholders}) AND status = ? AND expires_at IS NOT NULL
            """,
            (*PAID_PLANS, STATUS_ACTIVE),
        ).fetchall()
        for row in rows:
            exp = _parse_dt(row["expires_at"])
            if exp and now > exp + timedelta(days=GRACE_DAYS):
                conn.execute(
                    """
                    UPDATE subscriptions
                    SET plan = ?, status = ?
                    WHERE user_id = ?
                    """,
                    (PLAN_FREE, STATUS_EXPIRED, row["user_id"]),
                )
                expired_rows.append(
                    {"user_id": int(row["user_id"]), "plan": row["plan"]}
                )
        conn.commit()
    return expired_rows


def subscriptions_needing_reminder(days_before: int = 3) -> list:
    now = _now()
    result = []
    placeholders = ",".join("?" * len(PAID_PLANS))
    with storage._connect() as conn:
        storage._init_db(conn)
        rows = conn.execute(
            f"""
            SELECT * FROM subscriptions
            WHERE plan IN ({placeholders}) AND status = ? AND expires_at IS NOT NULL
            """,
            (*PAID_PLANS, STATUS_ACTIVE),
        ).fetchall()
        for row in rows:
            exp = _parse_dt(row["expires_at"])
            if not exp:
                continue
            days_left = (exp.date() - now.date()).days
            if 0 <= days_left <= days_before:
                reminded = _parse_dt(
                    row["reminder_sent_at"]
                    if "reminder_sent_at" in row.keys()
                    else None
                )
                if reminded and reminded.date() == now.date():
                    continue
                result.append(dict(row))
    return result


def mark_subscription_reminded(user_id: int) -> None:
    now = _now_sql()
    with storage._connect() as conn:
        storage._init_db(conn)
        conn.execute(
            "UPDATE subscriptions SET reminder_sent_at = ? WHERE user_id = ?",
            (now, user_id),
        )
        conn.commit()


def quota_crossed_at(
    user_id: int, period_start: datetime, limit: int
) -> Optional[datetime]:
    """Момент, когда бесплатная месячная квота была исчерпана."""
    stamps = storage.list_session_stamps(user_id)
    if not stamps:
        return None
    first_id = stamps[0][0]
    counted = []
    for session_id, created in stamps:
        if session_id == first_id:
            continue
        moment = _parse_dt(created)
        if moment and moment >= period_start:
            counted.append(moment)
    if len(counted) < limit:
        return None
    return counted[limit - 1]


def free_users_over_quota(days_since: int = 3) -> list:
    """Free, упёршиеся в месячный лимит не меньше days_since дней назад."""
    if not MONETIZATION_ENABLED:
        return []
    now = _now()
    period_start = _month_start(now)
    cutoff = now - timedelta(days=days_since)
    result = []
    for user_id in storage.player_ids_with_sessions_since(period_start):
        info = get_plan(user_id)
        if info.tier != PLAN_FREE or info.analyses_left > 0:
            continue
        crossed = quota_crossed_at(user_id, period_start, FREE_ANALYSES_PER_MONTH)
        if crossed is None or crossed > cutoff:
            continue
        reminded = _parse_dt(storage.paywall_reminder_at(user_id))
        if reminded and reminded >= period_start:
            continue
        result.append(
            {
                "user_id": user_id,
                "language_code": storage.get_user_language_code(user_id) or "ru",
                "used": info.analyses_used,
                "limit": info.analyses_limit,
                "reset_at": info.reset_at,
            }
        )
    return result


def should_send_first_coach_offer(player_id: int, job_id: Optional[int]) -> bool:
    if not MONETIZATION_ENABLED:
        return False
    if effective_tier(get_subscription(player_id)) != PLAN_FREE:
        return False
    if not _is_first_analysis_job(player_id, job_id):
        return False
    return storage.claim_first_coach_offer(player_id)


def _is_first_analysis_job(player_id: int, job_id: Optional[int]) -> bool:
    if job_id is None:
        return storage.get_session_count(player_id) <= 1
    earliest = storage.earliest_review_job_id(player_id)
    return earliest is not None and int(earliest) == int(job_id)


def stars_payload(player_id: int, sku: str = SKU_AI_PRO) -> str:
    if sku not in STARS_PRICES:
        raise ValueError(f"unknown sku: {sku}")
    return f"{STARS_PAYLOAD_PREFIX}{sku}:{int(player_id)}:{int(_now().timestamp())}"


def parse_stars_payload(payload: str) -> Optional[StarsInvoice]:
    if not payload:
        return None
    if payload.startswith(LEGACY_STARS_PAYLOAD_PREFIX):
        rest = payload[len(LEGACY_STARS_PAYLOAD_PREFIX) :]
        try:
            return StarsInvoice(SKU_AI_PRO, int(rest.split(":", 1)[0]))
        except ValueError:
            return None
    if not payload.startswith(STARS_PAYLOAD_PREFIX):
        return None
    parts = payload.split(":")
    if len(parts) < 4:
        return None
    sku = parts[1]
    if sku == PLAN_PRO:
        sku = SKU_AI_PRO
    if sku not in STARS_PRICES:
        return None
    try:
        return StarsInvoice(sku, int(parts[2]))
    except ValueError:
        return None


def validate_stars_precheckout(
    payload: str,
    player_id: Optional[int],
    currency: str,
    total_amount: int,
) -> Optional[str]:
    """None если оплату можно принимать, иначе текст ошибки."""
    if not MONETIZATION_ENABLED:
        return "Payments are temporarily disabled"
    parsed = parse_stars_payload(payload)
    if parsed is None or player_id is None or parsed.player_id != player_id:
        return "Invalid payment payload"
    if currency != STARS_CURRENCY or int(total_amount) != stars_price(parsed.sku):
        return "Invalid payment amount"
    return None


def parse_grant_plan_months(tokens: list) -> tuple:
    """[ai_pro|coach_pro] [months] → (plan, months). Число без тарифа — месяцы ai_pro."""
    plan = PLAN_AI_PRO
    months = PRO_MONTHS_DEFAULT
    if not tokens:
        return plan, months
    head = str(tokens[0]).strip().lower()
    rest = list(tokens[1:])
    if head in (PLAN_AI_PRO, PLAN_COACH_PRO, PLAN_PRO, "pro"):
        plan = PLAN_COACH_PRO if head == PLAN_COACH_PRO else PLAN_AI_PRO
    else:
        rest = list(tokens)
    if not rest:
        return plan, months
    if len(rest) != 1:
        raise ValueError("months")
    try:
        months = int(rest[0])
    except (TypeError, ValueError) as exc:
        raise ValueError("months") from exc
    if months < 1:
        raise ValueError("months")
    return plan, months
