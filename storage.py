"""Постоянное хранилище истории сессий игрока (SQLite)."""

import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from i18n import DEFAULT_LANG, bot_language, report_section_headers, t

DB_PATH = Path(__file__).parent / "data" / "rally.db"
MAX_HISTORY_SESSIONS = 5  # без фильтра по удару
HISTORY_SAME_STROKE = 3
HISTORY_OTHER = 2
CHRONIC_WINDOW = 10
CHRONIC_MIN_COUNT = 2
PRACTICE_PROMPT_LIMIT = 3
NOTE_PROMPT_LIMIT = 5
NOTE_MAX_CHARS = 500
ACTIVE_SESSION_TTL_DAYS = 7

PROVIDER_TELEGRAM = "telegram"
PROVIDER_APPLE = "apple"
PROVIDER_GUEST = "guest"
_GUEST_SUBJECT = re.compile(r"^[A-Za-z0-9-]{16,80}$")
CHANNEL_TELEGRAM = "telegram"
CHANNEL_IOS = "ios"
LINK_TG_TO_IOS = "tg_to_ios"
LINK_IOS_TO_TG = "ios_to_tg"

# ---------------------------------------------------------------------------
# Подключение / инициализация
# ---------------------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS players (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at    TEXT    NOT NULL,
            display_name  TEXT,
            ntrp          REAL,
            ntrp_seed     REAL,
            ntrp_locked   INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS identities (
            player_id   INTEGER NOT NULL,
            provider    TEXT    NOT NULL,
            subject     TEXT    NOT NULL,
            created_at  TEXT    NOT NULL,
            PRIMARY KEY (provider, subject),
            UNIQUE (player_id, provider)
        );
        CREATE INDEX IF NOT EXISTS idx_identities_player
            ON identities (player_id);

        CREATE TABLE IF NOT EXISTS api_sessions (
            token       TEXT PRIMARY KEY,
            player_id   INTEGER NOT NULL,
            created_at  TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_api_sessions_player
            ON api_sessions (player_id);

        CREATE TABLE IF NOT EXISTS link_codes (
            code        TEXT PRIMARY KEY,
            player_id   INTEGER NOT NULL,
            direction   TEXT    NOT NULL,
            expires_at  TEXT    NOT NULL,
            created_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS device_tokens (
            token       TEXT PRIMARY KEY,
            player_id   INTEGER NOT NULL,
            created_at  TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_device_tokens_player
            ON device_tokens (player_id);

        CREATE TABLE IF NOT EXISTS player_sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            created_at  TEXT    NOT NULL,
            summary     TEXT    NOT NULL,
            top3        TEXT    NOT NULL DEFAULT '',
            next_video  TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_user
            ON player_sessions (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS player_notes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            created_at  TEXT    NOT NULL,
            source      TEXT    NOT NULL DEFAULT 'chat',
            text        TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_notes_user
            ON player_notes (user_id, id DESC);

        CREATE TABLE IF NOT EXISTS app_flags (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS player_profiles (
            user_id     INTEGER PRIMARY KEY,
            level       TEXT,
            hand        TEXT,
            backhand    TEXT,
            frequency   TEXT,
            experience  TEXT,
            coaching    TEXT,
            focus       TEXT,
            age_band    TEXT,
            age_recorded_on TEXT,
            injuries    TEXT    NOT NULL DEFAULT '',
            skipped     INTEGER NOT NULL DEFAULT 0,
            updated_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            user_id         INTEGER PRIMARY KEY,
            username        TEXT,
            first_name      TEXT,
            last_name       TEXT,
            language_code   TEXT,
            first_seen_at   TEXT    NOT NULL,
            last_seen_at    TEXT    NOT NULL,
            last_analysis_at TEXT,
            reminder_sent_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_users_last_seen
            ON users (last_seen_at DESC);

        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            event_type  TEXT    NOT NULL,
            created_at  TEXT    NOT NULL,
            payload     TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_events_type
            ON events (event_type, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_events_user
            ON events (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS usage_log (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id         INTEGER NOT NULL,
            kind            TEXT    NOT NULL,
            model           TEXT    NOT NULL,
            input_tokens    INTEGER NOT NULL DEFAULT 0,
            output_tokens   INTEGER NOT NULL DEFAULT 0,
            thinking_tokens INTEGER NOT NULL DEFAULT 0,
            video_seconds   REAL,
            cost_usd        REAL    NOT NULL DEFAULT 0,
            created_at      TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_usage_created
            ON usage_log (created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_usage_user
            ON usage_log (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS active_sessions (
            user_id    INTEGER PRIMARY KEY,
            payload    TEXT    NOT NULL,
            updated_at TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS subscriptions (
            user_id         INTEGER PRIMARY KEY,
            plan            TEXT    NOT NULL DEFAULT 'free',
            status          TEXT    NOT NULL DEFAULT 'active',
            started_at      TEXT    NOT NULL,
            expires_at      TEXT,
            provider        TEXT,
            last_payment_id TEXT,
            reminder_sent_at TEXT
        );

        CREATE TABLE IF NOT EXISTS payments (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id             INTEGER NOT NULL,
            provider            TEXT    NOT NULL,
            provider_payment_id TEXT    UNIQUE,
            amount              INTEGER NOT NULL,
            currency            TEXT    NOT NULL,
            status              TEXT    NOT NULL,
            created_at          TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_payments_user
            ON payments (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS drills (
            id                TEXT PRIMARY KEY,
            title             TEXT NOT NULL,
            description       TEXT NOT NULL DEFAULT '',
            tags              TEXT NOT NULL DEFAULT '[]',
            telegram_file_id  TEXT,
            language          TEXT NOT NULL DEFAULT 'ru',
            url               TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS player_focus (
            user_id     INTEGER NOT NULL,
            stroke      TEXT    NOT NULL,
            focus       TEXT    NOT NULL,
            set_at      TEXT    NOT NULL,
            expires_at  TEXT,
            previous_focus TEXT,
            previous_set_at TEXT,
            PRIMARY KEY (user_id, stroke)
        );

        CREATE TABLE IF NOT EXISTS practice_plans (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id           INTEGER NOT NULL,
            created_at        TEXT    NOT NULL,
            focus_text        TEXT    NOT NULL DEFAULT '',
            drill_text        TEXT    NOT NULL DEFAULT '',
            drill_id          TEXT,
            next_practice_on  TEXT,
            pre_sent_at       TEXT,
            post_sent_at      TEXT,
            post_answer       TEXT,
            status            TEXT    NOT NULL DEFAULT 'awaiting_date',
            mute_until        TEXT,
            skip_pre          INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_practice_user_status
            ON practice_plans (user_id, status);
        CREATE INDEX IF NOT EXISTS idx_practice_due
            ON practice_plans (status, next_practice_on);

        CREATE TABLE IF NOT EXISTS player_forum_topics (
            user_id            INTEGER PRIMARY KEY,
            forum_chat_id      INTEGER NOT NULL,
            message_thread_id  INTEGER NOT NULL,
            title              TEXT    NOT NULL DEFAULT '',
            created_at         TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS trainer_grants (
            telegram_user_id   INTEGER PRIMARY KEY,
            active             INTEGER NOT NULL DEFAULT 1,
            instruction_pending INTEGER NOT NULL DEFAULT 1,
            active_player_id   INTEGER,
            created_at         TEXT    NOT NULL,
            updated_at         TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS trainer_cards (
            player_id            INTEGER PRIMARY KEY,
            trainer_telegram_id  INTEGER NOT NULL,
            name                 TEXT    NOT NULL,
            archived             INTEGER NOT NULL DEFAULT 0,
            created_at           TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_trainer_cards_owner
            ON trainer_cards (trainer_telegram_id, archived);

        CREATE TABLE IF NOT EXISTS review_jobs (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id              INTEGER NOT NULL,
            reviewer_id          INTEGER,
            created_at           TEXT    NOT NULL,
            status               TEXT    NOT NULL DEFAULT 'queued',
            video_file_id        TEXT    NOT NULL,
            video_mime           TEXT    NOT NULL DEFAULT 'video/mp4',
            language_code        TEXT    NOT NULL DEFAULT 'ru',
            draft_text           TEXT    NOT NULL DEFAULT '',
            final_text           TEXT    NOT NULL DEFAULT '',
            coach_notes          TEXT    NOT NULL DEFAULT '',
            focus_text           TEXT    NOT NULL DEFAULT '',
            drill_text           TEXT    NOT NULL DEFAULT '',
            drill_id             TEXT,
            scores_json          TEXT    NOT NULL DEFAULT '',
            stroke               TEXT    NOT NULL DEFAULT '',
            forum_chat_id        INTEGER,
            message_thread_id    INTEGER,
            pending_coach_action TEXT,
            sent_at              TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_review_user_status
            ON review_jobs (user_id, status);
        CREATE INDEX IF NOT EXISTS idx_review_status_created
            ON review_jobs (status, created_at);

        CREATE TABLE IF NOT EXISTS job_elaborations (
            job_id     INTEGER NOT NULL,
            lane       TEXT    NOT NULL,
            item_key   TEXT    NOT NULL,
            body       TEXT    NOT NULL,
            created_at TEXT    NOT NULL,
            PRIMARY KEY (job_id, lane, item_key)
        );

        CREATE TABLE IF NOT EXISTS job_messages (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id              INTEGER NOT NULL,
            role                TEXT    NOT NULL,
            body                TEXT    NOT NULL,
            created_at          TEXT    NOT NULL,
            target              TEXT    NOT NULL DEFAULT 'ai',
            kind                TEXT    NOT NULL DEFAULT 'text',
            media_path          TEXT    NOT NULL DEFAULT '',
            media_mime          TEXT    NOT NULL DEFAULT '',
            duration_sec        INTEGER NOT NULL DEFAULT 0,
            waveform_json       TEXT    NOT NULL DEFAULT '',
            telegram_message_id INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_job_messages_job
            ON job_messages (job_id, id);

        CREATE TABLE IF NOT EXISTS forum_job_messages (
            forum_chat_id INTEGER NOT NULL,
            message_id    INTEGER NOT NULL,
            job_id        INTEGER NOT NULL,
            PRIMARY KEY (forum_chat_id, message_id)
        );
        CREATE INDEX IF NOT EXISTS idx_forum_job_messages_job
            ON forum_job_messages (job_id);

        CREATE TABLE IF NOT EXISTS coverage_contributions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id   INTEGER NOT NULL,
            job_id      INTEGER NOT NULL,
            segment     TEXT    NOT NULL,
            slot        TEXT    NOT NULL,
            status      TEXT    NOT NULL DEFAULT 'pending',
            created_at  TEXT    NOT NULL,
            UNIQUE(job_id, segment, slot)
        );
        CREATE INDEX IF NOT EXISTS idx_coverage_player
            ON coverage_contributions (player_id, segment);

        CREATE TABLE IF NOT EXISTS survey_responses (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            survey_type TEXT    NOT NULL,
            selected    TEXT    NOT NULL,
            other_text  TEXT    NOT NULL DEFAULT '',
            source      TEXT    NOT NULL DEFAULT 'auto',
            created_at  TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_survey_user
            ON survey_responses (user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS coach_evaluations (
            job_id         INTEGER PRIMARY KEY,
            player_id      INTEGER NOT NULL,
            coach_user_id  INTEGER NOT NULL,
            rating         TEXT    NOT NULL DEFAULT '',
            tags_json      TEXT    NOT NULL DEFAULT '[]',
            delta_text     TEXT    NOT NULL DEFAULT '',
            created_at     TEXT    NOT NULL,
            updated_at     TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_coach_eval_rating
            ON coach_evaluations (rating, updated_at DESC);

        CREATE TABLE IF NOT EXISTS broadcasts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id      INTEGER NOT NULL,
            body          TEXT    NOT NULL,
            audience      TEXT    NOT NULL,
            sent_count    INTEGER NOT NULL,
            blocked_count INTEGER NOT NULL,
            failed_count  INTEGER NOT NULL,
            created_at    TEXT    NOT NULL
        );
    """
    )
    _migrate_schema(conn)
    conn.commit()


def _migrate_schema(conn: sqlite3.Connection) -> None:
    migrations = (
        ("player_sessions", "next_video", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "scores", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "focus", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "stroke", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "focus_checks", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "drill_ids", "TEXT NOT NULL DEFAULT ''"),
        ("player_sessions", "issue_tags", "TEXT NOT NULL DEFAULT ''"),
        ("users", "last_analysis_at", "TEXT"),
        ("users", "reminder_sent_at", "TEXT"),
        ("users", "digest_sent_at", "TEXT"),
        ("users", "streak_weeks", "INTEGER NOT NULL DEFAULT 0"),
        ("subscriptions", "reminder_sent_at", "TEXT"),
        ("users", "no_video_survey_sent_at", "TEXT"),
        ("users", "no_onboarding_survey_sent_at", "TEXT"),
        ("player_profiles", "frequency", "TEXT"),
        ("player_profiles", "experience", "TEXT"),
        ("player_profiles", "coaching", "TEXT"),
        ("player_profiles", "age_band", "TEXT"),
        ("player_profiles", "age_recorded_on", "TEXT"),
        ("review_jobs", "source_channel", "TEXT NOT NULL DEFAULT 'telegram'"),
        ("players", "display_name", "TEXT"),
        ("review_jobs", "accent_mismatch", "INTEGER NOT NULL DEFAULT 0"),
        ("review_jobs", "detected_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("review_jobs", "intake_strokes_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("review_jobs", "phase_breakdown_json", "TEXT NOT NULL DEFAULT ''"),
        ("players", "ntrp", "REAL"),
        ("players", "ntrp_seed", "REAL"),
        ("players", "ntrp_locked", "INTEGER NOT NULL DEFAULT 0"),
        ("players", "acquisition_source", "TEXT"),
        ("drills", "url", "TEXT NOT NULL DEFAULT ''"),
        ("users", "preferred_language", "TEXT"),
        ("job_messages", "target", "TEXT NOT NULL DEFAULT 'ai'"),
        ("job_messages", "kind", "TEXT NOT NULL DEFAULT 'text'"),
        ("job_messages", "media_path", "TEXT NOT NULL DEFAULT ''"),
        ("job_messages", "media_mime", "TEXT NOT NULL DEFAULT ''"),
        ("job_messages", "duration_sec", "INTEGER NOT NULL DEFAULT 0"),
        ("job_messages", "waveform_json", "TEXT NOT NULL DEFAULT ''"),
        ("job_messages", "telegram_message_id", "INTEGER"),
        ("subscriptions", "coach_reviews_used", "INTEGER NOT NULL DEFAULT 0"),
        ("subscriptions", "coach_review_credits", "INTEGER NOT NULL DEFAULT 0"),
        ("review_jobs", "coach_review", "INTEGER NOT NULL DEFAULT 0"),
        ("review_jobs", "coach_review_source", "TEXT NOT NULL DEFAULT ''"),
        ("payments", "sku", "TEXT NOT NULL DEFAULT ''"),
        ("users", "paywall_reminder_sent_at", "TEXT"),
        ("users", "first_coach_offer_at", "TEXT"),
    )
    for table, column, typedef in migrations:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if table not in tables:
            continue
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typedef}")
    _migrate_profile_full_eval(conn)
    _migrate_player_focus_per_segment(conn)
    for table, column, typedef in (
        ("player_focus", "previous_focus", "TEXT"),
        ("player_focus", "previous_set_at", "TEXT"),
    ):
        if table not in _table_names(conn):
            continue
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typedef}")
    _backfill_telegram_identities(conn)
    _drop_synthetic_trainer_telegram_identities(conn)


def _table_names(conn: sqlite3.Connection) -> set:
    return {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _migrate_profile_full_eval(conn: sqlite3.Connection) -> None:
    if "player_profiles" not in _table_names(conn):
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(player_profiles)")}
    if "backhand" in cols:
        return
    conn.execute("ALTER TABLE player_profiles ADD COLUMN backhand TEXT")
    conn.execute(
        """
        UPDATE player_profiles
        SET focus = 'all'
        WHERE focus IS NOT NULL AND focus != 'all'
        """
    )


def _migrate_player_focus_per_segment(conn: sqlite3.Connection) -> None:
    if "player_focus" not in _table_names(conn):
        return
    info = list(conn.execute("PRAGMA table_info(player_focus)"))
    pk_cols = [row[1] for row in info if row[5] > 0]
    if set(pk_cols) == {"user_id", "stroke"}:
        return
    conn.execute(
        """
        CREATE TABLE player_focus_segment (
            user_id     INTEGER NOT NULL,
            stroke      TEXT    NOT NULL,
            focus       TEXT    NOT NULL,
            set_at      TEXT    NOT NULL,
            expires_at  TEXT,
            previous_focus TEXT,
            previous_set_at TEXT,
            PRIMARY KEY (user_id, stroke)
        )
        """
    )
    conn.execute(
        """
        INSERT INTO player_focus_segment
            (user_id, stroke, focus, set_at, expires_at)
        SELECT user_id, stroke, focus, set_at, expires_at
        FROM player_focus
        WHERE stroke IS NOT NULL AND trim(stroke) != ''
        """
    )
    conn.execute("DROP TABLE player_focus")
    conn.execute("ALTER TABLE player_focus_segment RENAME TO player_focus")


def _telegram_identities_need_backfill(conn: sqlite3.Connection) -> bool:
    if "users" not in _table_names(conn) or "identities" not in _table_names(conn):
        return False
    row = conn.execute(
        """
        SELECT 1 FROM users u
        WHERE u.user_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM identities i
            WHERE i.player_id = u.user_id AND i.provider = ?
          )
        LIMIT 1
        """,
        (PROVIDER_TELEGRAM,),
    ).fetchone()
    return row is not None


def _backfill_telegram_identities(conn: sqlite3.Connection) -> None:
    """Реальные пользователи бота: users.user_id — это telegram id."""
    if not _telegram_identities_need_backfill(conn):
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for row in conn.execute("SELECT user_id FROM users WHERE user_id IS NOT NULL"):
        uid = int(row[0])
        conn.execute(
            "INSERT OR IGNORE INTO players (id, created_at) VALUES (?, ?)",
            (uid, now),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO identities
                (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (uid, PROVIDER_TELEGRAM, str(uid), now),
        )


def _drop_synthetic_trainer_telegram_identities(conn: sqlite3.Connection) -> None:
    """Карточка ученика без Telegram не является чатом с id = player_id."""
    tables = _table_names(conn)
    if "trainer_cards" not in tables or "identities" not in tables:
        return
    exists = conn.execute(
        """
        SELECT 1 FROM identities
        WHERE provider = ?
          AND subject = CAST(player_id AS TEXT)
          AND player_id IN (SELECT player_id FROM trainer_cards)
          AND player_id NOT IN (SELECT user_id FROM users)
        LIMIT 1
        """,
        (PROVIDER_TELEGRAM,),
    ).fetchone()
    if not exists:
        return
    conn.execute(
        """
        DELETE FROM identities
        WHERE provider = ?
          AND subject = CAST(player_id AS TEXT)
          AND player_id IN (SELECT player_id FROM trainer_cards)
          AND player_id NOT IN (SELECT user_id FROM users)
        """,
        (PROVIDER_TELEGRAM,),
    )


def get_or_create_telegram_player(telegram_user_id: int) -> int:
    """Telegram-origin: player_id совпадает с telegram id (см. PRODUCT_IOS.md)."""
    telegram_user_id = int(telegram_user_id)
    subject = str(telegram_user_id)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT player_id FROM identities
            WHERE provider = ? AND subject = ?
            """,
            (PROVIDER_TELEGRAM, subject),
        ).fetchone()
        if row:
            return int(row["player_id"])
        conn.execute(
            "INSERT OR IGNORE INTO players (id, created_at) VALUES (?, ?)",
            (telegram_user_id, now),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO identities
                (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (telegram_user_id, PROVIDER_TELEGRAM, subject, now),
        )
        row = conn.execute(
            """
            SELECT player_id FROM identities
            WHERE provider = ? AND subject = ?
            """,
            (PROVIDER_TELEGRAM, subject),
        ).fetchone()
        conn.commit()
    if not row:
        raise RuntimeError(f"не удалось создать identity telegram={telegram_user_id}")
    return int(row["player_id"])


def player_id_for_telegram(telegram_user_id: int) -> Optional[int]:
    subject = str(int(telegram_user_id))
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT player_id FROM identities
            WHERE provider = ? AND subject = ?
            """,
            (PROVIDER_TELEGRAM, subject),
        ).fetchone()
    if not row:
        return None
    return int(row["player_id"])


def telegram_id_for(player_id: int) -> Optional[int]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT subject FROM identities
            WHERE player_id = ? AND provider = ?
            """,
            (int(player_id), PROVIDER_TELEGRAM),
        ).fetchone()
        if not row:
            return None
        try:
            telegram_id = int(row["subject"])
        except (TypeError, ValueError):
            return None
        if telegram_id != int(player_id):
            return telegram_id
        has_user = conn.execute(
            "SELECT 1 FROM users WHERE user_id = ?",
            (int(player_id),),
        ).fetchone()
        if has_user:
            return telegram_id
        if "trainer_cards" in _table_names(conn):
            card = conn.execute(
                "SELECT 1 FROM trainer_cards WHERE player_id = ?",
                (int(player_id),),
            ).fetchone()
            if card:
                return None
        return telegram_id


def _now_sql() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


DISPLAY_NAME_MAX = 80


def _compose_person_name(given: str = "", family: str = "") -> str:
    parts = [p.strip() for p in (given or "", family or "") if (p or "").strip()]
    return " ".join(parts)


def _telegram_users_name(conn: sqlite3.Connection, player_id: int) -> str:
    tables = _table_names(conn)
    if "users" not in tables:
        return ""
    row = conn.execute(
        "SELECT first_name, last_name FROM users WHERE user_id = ?",
        (int(player_id),),
    ).fetchone()
    if not row:
        return ""
    return _compose_person_name(row["first_name"] or "", row["last_name"] or "")


def get_stored_display_name(player_id: int) -> Optional[str]:
    """None — не задавали. '' — игрок стёр имя."""
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT display_name FROM players WHERE id = ?",
            (int(player_id),),
        ).fetchone()
    if not row:
        return None
    value = row["display_name"]
    if value is None:
        return None
    return str(value)


def public_display_name(player_id: int) -> Optional[str]:
    stored = get_stored_display_name(player_id)
    if stored is not None:
        stripped = stored.strip()
        return stripped or None
    with _connect() as conn:
        _init_db(conn)
        name = _telegram_users_name(conn, player_id)
    return name or None


def set_player_display_name(player_id: int, name: str) -> str:
    """Пустая строка — явное очищение (клиент покажет плейсхолдер)."""
    cleaned = (name or "").strip()
    if len(cleaned) > DISPLAY_NAME_MAX:
        cleaned = cleaned[:DISPLAY_NAME_MAX].rstrip()
    stored = cleaned
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        exists = conn.execute(
            "SELECT 1 FROM players WHERE id = ?",
            (int(player_id),),
        ).fetchone()
        if exists:
            conn.execute(
                "UPDATE players SET display_name = ? WHERE id = ?",
                (stored, int(player_id)),
            )
        else:
            conn.execute(
                "INSERT INTO players (id, created_at, display_name) VALUES (?, ?, ?)",
                (int(player_id), now, stored),
            )
        conn.commit()
    return stored


def get_acquisition_source(player_id: int) -> Optional[str]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT acquisition_source FROM players WHERE id = ?",
            (int(player_id),),
        ).fetchone()
    if not row:
        return None
    value = (row["acquisition_source"] or "").strip()
    return value or None


def set_acquisition_source_if_empty(player_id: int, code: str) -> Optional[str]:
    """Первый непустой код остаётся. Возвращает сохранённый источник."""
    code = (code or "").strip()
    if not code:
        return get_acquisition_source(player_id)
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT acquisition_source FROM players WHERE id = ?",
            (int(player_id),),
        ).fetchone()
        if not row:
            return None
        current = (row["acquisition_source"] or "").strip()
        if current:
            return current
        conn.execute(
            "UPDATE players SET acquisition_source = ? WHERE id = ?",
            (code, int(player_id)),
        )
        conn.commit()
    return code


def guest_placeholder_name(player_id: int, language_code: str = "") -> str:
    word = "Игрок" if (language_code or "").lower().startswith("ru") else "Player"
    return f"{word} {int(player_id)}"


def is_guest_placeholder_name(player_id: int, name: str) -> bool:
    cleaned = (name or "").strip()
    pid = str(int(player_id))
    return cleaned == f"Игрок {pid}" or cleaned == f"Player {pid}"


def seed_guest_display_name_if_unset(player_id: int, language_code: str = "") -> None:
    if get_stored_display_name(player_id) is not None:
        return
    set_player_display_name(player_id, guest_placeholder_name(player_id, language_code))


def seed_display_name_if_unset(
    player_id: int, given: str = "", family: str = ""
) -> None:
    composed = _compose_person_name(given, family)
    if not composed:
        return
    if get_stored_display_name(player_id) is not None:
        return
    set_player_display_name(player_id, composed)


def carry_display_name_on_telegram_link(from_player_id: int, to_player_id: int) -> None:
    if int(from_player_id) == int(to_player_id):
        return
    source = get_stored_display_name(from_player_id)
    if source is None or not source.strip():
        return
    if is_guest_placeholder_name(from_player_id, source):
        return
    set_player_display_name(to_player_id, source.strip())


def list_scale_jobs(player_id: int) -> list:
    """Заявки, которые входят в шкалы: уже опубликованный разбор."""
    pid = int(player_id)
    statuses = ("ai_sent", "sent_coach", "sent_fallback")
    placeholders = ",".join("?" * len(statuses))
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT id, stroke, status, scores_json, focus_text
            FROM review_jobs
            WHERE user_id = ? AND status IN ({placeholders})
            ORDER BY id DESC
            """,
            (pid, *statuses),
        ).fetchall()
    return [dict(r) for r in rows]


def voided_job_ids(player_id: int) -> set:
    pid = int(player_id)
    with _connect() as conn:
        _init_db(conn)
        tables = _table_names(conn)
        if "coverage_contributions" not in tables:
            return set()
        rows = conn.execute(
            """
            SELECT job_id
            FROM coverage_contributions
            WHERE player_id = ?
            GROUP BY job_id
            HAVING SUM(CASE WHEN status != 'voided' THEN 1 ELSE 0 END) = 0
            """,
            (pid,),
        ).fetchall()
    return {int(r["job_id"]) for r in rows}


def get_player_ntrp_row(player_id: int) -> dict:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT ntrp, ntrp_seed, ntrp_locked
            FROM players
            WHERE id = ?
            """,
            (int(player_id),),
        ).fetchone()
    if not row:
        return {"ntrp": None, "ntrp_seed": None, "ntrp_locked": 0}
    return {
        "ntrp": row["ntrp"],
        "ntrp_seed": row["ntrp_seed"],
        "ntrp_locked": int(row["ntrp_locked"] or 0),
    }


def set_player_ntrp(
    player_id: int,
    ntrp: Optional[float],
    *,
    seed: Optional[float] = None,
    locked: Optional[bool] = None,
) -> None:
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        exists = conn.execute(
            "SELECT 1 FROM players WHERE id = ?",
            (int(player_id),),
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO players (id, created_at) VALUES (?, ?)",
                (int(player_id), now),
            )
        assignments = ["ntrp = ?"]
        values: list = [ntrp]
        if seed is not None:
            assignments.append("ntrp_seed = ?")
            values.append(seed)
        if locked is not None:
            assignments.append("ntrp_locked = ?")
            values.append(1 if locked else 0)
        values.append(int(player_id))
        conn.execute(
            f"UPDATE players SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        conn.commit()


def get_or_create_guest_player(subject: str) -> int:
    key = (subject or "").strip()
    if not _GUEST_SUBJECT.fullmatch(key):
        raise ValueError("invalid guest subject")
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT player_id FROM identities
            WHERE provider = ? AND subject = ?
            """,
            (PROVIDER_GUEST, key),
        ).fetchone()
        if row:
            return int(row["player_id"])
        cur = conn.execute(
            "INSERT INTO players (created_at) VALUES (?)",
            (now,),
        )
        player_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (player_id, PROVIDER_GUEST, key, now),
        )
        conn.commit()
    return player_id


def get_or_create_apple_player(apple_sub: str) -> int:
    subject = (apple_sub or "").strip()
    if not subject:
        raise ValueError("empty apple subject")
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT player_id FROM identities
            WHERE provider = ? AND subject = ?
            """,
            (PROVIDER_APPLE, subject),
        ).fetchone()
        if row:
            return int(row["player_id"])
        cur = conn.execute(
            "INSERT INTO players (created_at) VALUES (?)",
            (now,),
        )
        player_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (player_id, PROVIDER_APPLE, subject, now),
        )
        conn.commit()
    return player_id


def player_has_telegram(player_id: int) -> bool:
    return telegram_id_for(player_id) is not None


def _bot_language_sql(alias: str = "u") -> str:
    return (
        f"CASE WHEN {alias}.preferred_language IN ('ru', 'en') "
        f"THEN {alias}.preferred_language ELSE 'ru' END"
    )


def player_language_code(player_id: int) -> str:
    code = get_user_language_code(player_id)
    return code or ""


def has_player_history(player_id: int) -> bool:
    with _connect() as conn:
        _init_db(conn)
        jobs = conn.execute(
            "SELECT 1 FROM review_jobs WHERE user_id = ? LIMIT 1",
            (int(player_id),),
        ).fetchone()
        if jobs:
            return True
        sessions = conn.execute(
            "SELECT 1 FROM player_sessions WHERE user_id = ? LIMIT 1",
            (int(player_id),),
        ).fetchone()
    return bool(sessions)


def create_api_session(player_id: int) -> str:
    import secrets

    token = secrets.token_urlsafe(32)
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "INSERT INTO api_sessions (token, player_id, created_at) VALUES (?, ?, ?)",
            (token, int(player_id), now),
        )
        conn.commit()
    return token


def player_id_for_session(token: str) -> Optional[int]:
    if not token:
        return None
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT player_id FROM api_sessions WHERE token = ?",
            (token,),
        ).fetchone()
    if not row:
        return None
    return int(row["player_id"])


def delete_api_session(token: str) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute("DELETE FROM api_sessions WHERE token = ?", (token,))
        conn.commit()


def delete_player_account(player_id: int) -> None:
    import shutil

    pid = int(player_id)
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            DELETE FROM job_messages
            WHERE job_id IN (SELECT id FROM review_jobs WHERE user_id = ?)
            """,
            (pid,),
        )
        conn.execute(
            """
            DELETE FROM forum_job_messages
            WHERE job_id IN (SELECT id FROM review_jobs WHERE user_id = ?)
            """,
            (pid,),
        )
        conn.execute("DELETE FROM api_sessions WHERE player_id = ?", (pid,))
        conn.execute("DELETE FROM link_codes WHERE player_id = ?", (pid,))
        conn.execute("DELETE FROM device_tokens WHERE player_id = ?", (pid,))
        conn.execute("DELETE FROM identities WHERE player_id = ?", (pid,))
        conn.execute("DELETE FROM coverage_contributions WHERE player_id = ?", (pid,))
        conn.execute("DELETE FROM players WHERE id = ?", (pid,))
        conn.commit()
    media_dir = DB_PATH.parent / "coach_media" / str(pid)
    if media_dir.is_dir():
        shutil.rmtree(media_dir, ignore_errors=True)


def create_link_code(player_id: int, direction: str, ttl_seconds: int = 600) -> str:
    import secrets
    import string

    alphabet = string.ascii_uppercase + string.digits
    code = "".join(secrets.choice(alphabet) for _ in range(8))
    now = datetime.now()
    expires = (now + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO link_codes (code, player_id, direction, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                code,
                int(player_id),
                direction,
                expires,
                now.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
    return code


def consume_link_code(code: str, direction: str) -> Optional[int]:
    raw = (code or "").strip().upper()
    if not raw:
        return None
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT player_id, expires_at FROM link_codes
            WHERE code = ? AND direction = ?
            """,
            (raw, direction),
        ).fetchone()
        if not row:
            return None
        if str(row["expires_at"]) < now:
            conn.execute("DELETE FROM link_codes WHERE code = ?", (raw,))
            conn.commit()
            return None
        player_id = int(row["player_id"])
        conn.execute("DELETE FROM link_codes WHERE code = ?", (raw,))
        conn.commit()
    return player_id


def save_device_token(player_id: int, token: str) -> None:
    value = (token or "").strip()
    if not value:
        return
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO device_tokens (token, player_id, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(token) DO UPDATE SET player_id = excluded.player_id
            """,
            (value, int(player_id), now),
        )
        conn.commit()


def attach_apple_identity(player_id: int, apple_sub: str) -> None:
    subject = (apple_sub or "").strip()
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(provider, subject) DO UPDATE SET player_id = excluded.player_id
            """,
            (int(player_id), PROVIDER_APPLE, subject, now),
        )
        conn.commit()


def guest_subject_for(player_id: int) -> Optional[str]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT subject FROM identities
            WHERE player_id = ? AND provider = ?
            """,
            (int(player_id), PROVIDER_GUEST),
        ).fetchone()
    if not row:
        return None
    return str(row["subject"])


def apple_subject_for(player_id: int) -> Optional[str]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT subject FROM identities
            WHERE player_id = ? AND provider = ?
            """,
            (int(player_id), PROVIDER_APPLE),
        ).fetchone()
    if not row:
        return None
    return str(row["subject"])


def move_guest_identity(from_player_id: int, to_player_id: int) -> None:
    """Пустой гость принимает историю Telegram: ключ устройства едет на telegram player_id."""
    subject = guest_subject_for(from_player_id)
    if not subject:
        raise ValueError("no guest identity")
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "DELETE FROM identities WHERE player_id = ? AND provider = ?",
            (int(from_player_id), PROVIDER_GUEST),
        )
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (int(to_player_id), PROVIDER_GUEST, subject, now),
        )
        conn.execute(
            "DELETE FROM api_sessions WHERE player_id = ?", (int(from_player_id),)
        )
        conn.execute("DELETE FROM players WHERE id = ?", (int(from_player_id),))
        conn.commit()


def move_apple_identity(from_player_id: int, to_player_id: int) -> None:
    """Пустой iOS (Apple) принимает историю Telegram: apple identity едет на telegram player_id."""
    sub = apple_subject_for(from_player_id)
    if not sub:
        raise ValueError("no apple identity")
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "DELETE FROM identities WHERE player_id = ? AND provider = ?",
            (int(from_player_id), PROVIDER_APPLE),
        )
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (int(to_player_id), PROVIDER_APPLE, sub, now),
        )
        conn.execute(
            "DELETE FROM api_sessions WHERE player_id = ?", (int(from_player_id),)
        )
        conn.execute("DELETE FROM players WHERE id = ?", (int(from_player_id),))
        conn.commit()


def attach_telegram_identity(player_id: int, telegram_user_id: int) -> None:
    subject = str(int(telegram_user_id))
    now = _now_sql()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO identities (player_id, provider, subject, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(provider, subject) DO UPDATE SET player_id = excluded.player_id
            """,
            (int(player_id), PROVIDER_TELEGRAM, subject, now),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Извлечение секций из отчёта
# ---------------------------------------------------------------------------


def _extract_section(report: str, header: str) -> str:
    pattern = rf"##\s*{re.escape(header)}\s*\n(.*?)(?=\n##\s|\Z)"
    m = re.search(pattern, report, re.DOTALL)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------------------
# Публичный API
# ---------------------------------------------------------------------------


def _extract_report_sections(report: str, language_code: str) -> tuple[str, str, str]:
    headers = report_section_headers(language_code)
    summary = _extract_section(report, headers["summary"])
    top3 = _extract_section(report, headers["top3"])
    next_video = extract_next_video(report, language_code)
    if summary:
        return summary, top3, next_video

    for alt in ("ru", "en"):
        alt_headers = report_section_headers(alt)
        summary = _extract_section(report, alt_headers["summary"])
        if summary:
            top3 = _extract_section(report, alt_headers["top3"])
            next_video = extract_next_video(report, language_code)
            return summary, top3, next_video

    return report[:400], top3, next_video


def get_latest_next_video(user_id: int) -> str:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT next_video FROM player_sessions
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    return ((row["next_video"] if row else "") or "").strip()


def extract_next_video(report: str, language_code: str) -> str:
    headers = report_section_headers(language_code)
    text = _extract_section(report, headers["next_video"])
    if text:
        return text

    for alt in ("ru", "en"):
        alt_headers = report_section_headers(alt)
        text = _extract_section(report, alt_headers["next_video"])
        if text:
            return text
    return ""


def strip_next_video_section(report: str, language_code: str) -> str:
    """Убирает секцию «Следующее видео» из текста для отправки в Telegram."""
    result = report
    checked: set[str] = set()
    for lang in (language_code, "ru", "en"):
        base = lang if lang in ("ru", "en") else "en"
        if base in checked:
            continue
        checked.add(base)
        header = report_section_headers(base)["next_video"]
        pattern = rf"\n?##\s*{re.escape(header)}\s*\n.*?(?=\n##\s|\Z)"
        result = re.sub(pattern, "", result, flags=re.DOTALL)
    return result.strip()


def save_session(
    user_id: int,
    report: str,
    language_code: str = DEFAULT_LANG,
    scores: Optional[dict] = None,
    focus: str = "",
    stroke: str = "",
    focus_checks: Optional[list] = None,
    drill_ids: Optional[list] = None,
    issue_tags: Optional[list] = None,
) -> None:
    """Сохраняет краткое резюме, топ-3 и задание на следующее видео."""
    summary, top3, next_video = _extract_report_sections(report, language_code)
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    scores_json = json.dumps(scores or {}, ensure_ascii=False)

    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO player_sessions
                (user_id, created_at, summary, top3, next_video, scores, focus,
                 stroke, focus_checks, drill_ids, issue_tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                created_at,
                summary,
                top3,
                next_video,
                scores_json,
                focus or "",
                stroke or "",
                json.dumps(focus_checks or [], ensure_ascii=False),
                json.dumps(drill_ids or [], ensure_ascii=False),
                json.dumps(issue_tags or [], ensure_ascii=False),
            ),
        )
        conn.commit()


def _loads_obj(raw: str, fallback):
    if not raw:
        return fallback
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return fallback
    return data


def _session_from_row(row) -> dict:
    item = dict(row)
    item.pop("id", None)
    scores = _loads_obj(item.get("scores") or "", {})
    item["scores"] = scores if isinstance(scores, dict) else {}
    checks = _loads_obj(item.get("focus_checks") or "", [])
    item["focus_checks"] = checks if isinstance(checks, list) else []
    drills = _loads_obj(item.get("drill_ids") or "", [])
    item["drill_ids"] = drills if isinstance(drills, list) else []
    tags = _loads_obj(item.get("issue_tags") or "", [])
    item["issue_tags"] = tags if isinstance(tags, list) else []
    return item


_SESSION_COLUMNS = (
    "id, created_at, summary, top3, scores, focus, stroke, "
    "focus_checks, drill_ids, issue_tags"
)


def get_player_history(user_id: int, stroke: Optional[str] = None) -> list[dict]:
    """Последние сессии от старой к новой.

    Без удара — MAX_HISTORY_SESSIONS последних.
    С ударом — HISTORY_SAME_STROKE этого удара и HISTORY_OTHER любых других, без дублей.
    """
    key = (stroke or "").strip()
    with _connect() as conn:
        _init_db(conn)
        if not key:
            rows = conn.execute(
                f"""
                SELECT {_SESSION_COLUMNS}
                FROM player_sessions
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, MAX_HISTORY_SESSIONS),
            ).fetchall()
            return [_session_from_row(row) for row in reversed(rows)]

        same = conn.execute(
            f"""
            SELECT {_SESSION_COLUMNS}
            FROM player_sessions
            WHERE user_id = ? AND stroke = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, key, HISTORY_SAME_STROKE),
        ).fetchall()
        same_ids = [int(row["id"]) for row in same]
        if same_ids:
            placeholders = ",".join("?" * len(same_ids))
            others = conn.execute(
                f"""
                SELECT {_SESSION_COLUMNS}
                FROM player_sessions
                WHERE user_id = ? AND id NOT IN ({placeholders})
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, *same_ids, HISTORY_OTHER),
            ).fetchall()
        else:
            others = conn.execute(
                f"""
                SELECT {_SESSION_COLUMNS}
                FROM player_sessions
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, HISTORY_OTHER),
            ).fetchall()
    merged = list(same) + list(others)
    merged.sort(key=lambda row: int(row["id"]))
    return [_session_from_row(row) for row in merged]


def get_session_count(user_id: int) -> int:
    """Общее число сессий игрока."""
    with _connect() as conn:
        _init_db(conn)
        return conn.execute(
            "SELECT COUNT(*) FROM player_sessions WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]


def player_memory(user_id: int) -> dict:
    """Сводка пути игрока для промпта: стаж, удары, закрытые фокусы, хронические теги."""
    with _connect() as conn:
        _init_db(conn)
        totals = conn.execute(
            """
            SELECT COUNT(*) AS n, MIN(created_at) AS first_at
            FROM player_sessions
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        stroke_rows = conn.execute(
            """
            SELECT stroke, COUNT(*) AS n
            FROM player_sessions
            WHERE user_id = ? AND TRIM(stroke) != ''
            GROUP BY stroke
            ORDER BY n DESC, stroke
            """,
            (user_id,),
        ).fetchall()
        check_rows = conn.execute(
            """
            SELECT focus_checks FROM player_sessions
            WHERE user_id = ? AND TRIM(focus_checks) != ''
            """,
            (user_id,),
        ).fetchall()
        recent = conn.execute(
            """
            SELECT stroke, issue_tags, created_at
            FROM player_sessions
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, CHRONIC_WINDOW),
        ).fetchall()
    closed = 0
    for row in check_rows:
        checks = _loads_obj(row["focus_checks"] or "", [])
        if not isinstance(checks, list):
            continue
        closed += sum(
            1
            for item in checks
            if isinstance(item, dict) and item.get("status") == "improved"
        )
    counts: dict = {}
    last_at: dict = {}
    for row in recent:
        tags = _loads_obj(row["issue_tags"] or "", [])
        if not isinstance(tags, list):
            continue
        stroke = (row["stroke"] or "").strip() or "?"
        for tag in tags:
            slug = str(tag).strip()
            if not slug:
                continue
            key = (stroke, slug)
            counts[key] = counts.get(key, 0) + 1
            last_at.setdefault(key, row["created_at"])
    chronic = [
        {
            "stroke": stroke,
            "tag": tag,
            "count": count,
            "last_at": last_at.get((stroke, tag), ""),
        }
        for (stroke, tag), count in counts.items()
        if count >= CHRONIC_MIN_COUNT
    ]
    chronic.sort(key=lambda item: (-item["count"], item["tag"]))
    return {
        "session_count": int(totals["n"] or 0),
        "first_at": totals["first_at"] or "",
        "stroke_counts": {row["stroke"]: int(row["n"]) for row in stroke_rows},
        "closed_focuses": closed,
        "chronic": chronic,
    }


def recent_practice_answers(user_id: int, limit: int = PRACTICE_PROMPT_LIMIT) -> list:
    """Последние ответы «как прошла тренировка»."""
    n = max(1, min(int(limit), 5))
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT focus_text, drill_text, drill_id, post_answer, created_at
            FROM practice_plans
            WHERE user_id = ? AND TRIM(COALESCE(post_answer, '')) != ''
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, n),
        ).fetchall()
    return [dict(row) for row in rows]


FOLLOWUP_SCOPE_FLAG = "followup_scope"


def get_app_flag(key: str) -> str:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT value FROM app_flags WHERE key = ?", (key,)
        ).fetchone()
    return row[0] if row else ""


def set_app_flag(key: str, value: str) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO app_flags (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        conn.commit()


def followup_scope_enabled() -> bool:
    return get_app_flag(FOLLOWUP_SCOPE_FLAG) == "1"


def set_followup_scope(enabled: bool) -> None:
    set_app_flag(FOLLOWUP_SCOPE_FLAG, "1" if enabled else "0")


def add_player_note(user_id: int, text: str, source: str = "chat") -> None:
    body = (text or "").strip()
    if not body:
        return
    if len(body) > NOTE_MAX_CHARS:
        body = body[: NOTE_MAX_CHARS - 1] + "…"
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO player_notes (user_id, created_at, source, text)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, created_at, source or "chat", body),
        )
        conn.commit()


def recent_player_notes(user_id: int, limit: int = NOTE_PROMPT_LIMIT) -> list:
    n = max(1, min(int(limit), 10))
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT created_at, source, text
            FROM player_notes
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, n),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def has_profile_record(user_id: int) -> bool:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT 1 FROM player_profiles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return row is not None


def is_profile_complete(user_id: int) -> bool:
    profile = get_player_profile(user_id)
    return bool(profile and not profile.get("skipped") and profile.get("level"))


def get_player_profile(user_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT level, hand, backhand, frequency, experience, coaching, focus,
                   age_band, age_recorded_on, injuries, skipped, updated_at
            FROM player_profiles
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "level": row["level"],
        "hand": row["hand"],
        "backhand": row["backhand"],
        "frequency": row["frequency"],
        "experience": row["experience"],
        "coaching": row["coaching"],
        "focus": row["focus"],
        "age_band": row["age_band"],
        "age_recorded_on": row["age_recorded_on"],
        "injuries": row["injuries"] or "",
        "skipped": bool(row["skipped"]),
        "updated_at": row["updated_at"],
    }


def save_player_profile(user_id: int, profile: dict) -> None:
    if "age_band" not in profile:
        current = get_player_profile(user_id) or {}
        profile = dict(profile)
        profile["age_band"] = current.get("age_band")
        profile["age_recorded_on"] = current.get("age_recorded_on")
    updated_at = datetime.now().strftime("%d %b %Y %H:%M")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO player_profiles
                (user_id, level, hand, backhand, frequency, experience, coaching,
                 focus, age_band, age_recorded_on, injuries, skipped, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                level = excluded.level,
                hand = excluded.hand,
                backhand = excluded.backhand,
                frequency = excluded.frequency,
                experience = excluded.experience,
                coaching = excluded.coaching,
                focus = excluded.focus,
                age_band = excluded.age_band,
                age_recorded_on = excluded.age_recorded_on,
                injuries = excluded.injuries,
                skipped = excluded.skipped,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                profile.get("level"),
                profile.get("hand"),
                profile.get("backhand"),
                profile.get("frequency"),
                profile.get("experience"),
                profile.get("coaching"),
                profile.get("focus"),
                profile.get("age_band"),
                profile.get("age_recorded_on"),
                profile.get("injuries", ""),
                1 if profile.get("skipped") else 0,
                updated_at,
            ),
        )
        conn.commit()


def mark_profile_skipped(user_id: int) -> None:
    save_player_profile(
        user_id,
        {
            "level": None,
            "hand": None,
            "backhand": None,
            "frequency": None,
            "experience": None,
            "coaching": None,
            "focus": None,
            "age_band": None,
            "age_recorded_on": None,
            "injuries": "",
            "skipped": True,
        },
    )


def delete_player_profile(user_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute("DELETE FROM player_profiles WHERE user_id = ?", (int(user_id),))
        conn.commit()


def carry_profile_on_telegram_link(from_player_id: int, to_player_id: int) -> None:
    """iOS filled побеждает; анкета Telegram — только если iOS skip или пусто."""
    if int(from_player_id) == int(to_player_id):
        return
    source = get_player_profile(from_player_id)
    dest = get_player_profile(to_player_id)
    if source and not source.get("skipped") and source.get("level"):
        save_player_profile(
            to_player_id,
            {
                "level": source.get("level"),
                "hand": source.get("hand"),
                "backhand": source.get("backhand"),
                "frequency": source.get("frequency"),
                "experience": source.get("experience"),
                "coaching": source.get("coaching"),
                "focus": source.get("focus"),
                "age_band": source.get("age_band"),
                "age_recorded_on": source.get("age_recorded_on"),
                "injuries": source.get("injuries") or "",
                "skipped": False,
            },
        )
    elif source and source.get("skipped") and not dest:
        mark_profile_skipped(to_player_id)
    carry_display_name_on_telegram_link(from_player_id, to_player_id)
    delete_player_profile(from_player_id)


def reset_player_data(user_id: int) -> None:
    """Удаляет профиль и историю разборов — как для нового пользователя."""
    cancel_active_practice_plans(user_id)
    with _connect() as conn:
        _init_db(conn)
        conn.execute("DELETE FROM player_profiles WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM player_sessions WHERE user_id = ?", (user_id,))
        conn.execute(
            """
            UPDATE users SET
                reminder_sent_at = NULL,
                last_analysis_at = NULL
            WHERE user_id = ?
            """,
            (user_id,),
        )
        conn.commit()


def upsert_user(
    user_id: int,
    username: Optional[str],
    first_name: Optional[str],
    last_name: Optional[str],
    language_code: Optional[str],
) -> int:
    """user_id здесь — Telegram id. Возвращает player_id."""
    player_id = get_or_create_telegram_player(user_id)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        existing = conn.execute(
            "SELECT user_id FROM users WHERE user_id = ?",
            (player_id,),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE users SET
                    username = ?,
                    first_name = ?,
                    last_name = ?,
                    language_code = CASE
                        WHEN preferred_language IN ('ru', 'en')
                        THEN preferred_language
                        ELSE ?
                    END,
                    last_seen_at = ?,
                    reminder_sent_at = NULL
                WHERE user_id = ?
                """,
                (username, first_name, last_name, language_code, now, player_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO users
                    (user_id, username, first_name, last_name, language_code,
                     first_seen_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    player_id,
                    username,
                    first_name,
                    last_name,
                    language_code,
                    now,
                    now,
                ),
            )
        conn.commit()
    return player_id


def log_event(user_id: int, event_type: str, payload: str = "") -> None:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "INSERT INTO events (user_id, event_type, created_at, payload)"
            " VALUES (?, ?, ?, ?)",
            (user_id, event_type, created_at, payload[:500]),
        )
        conn.commit()


def get_analytics_summary(recent_limit: int = 10) -> dict:
    from analytics import ALL_EVENT_TYPES

    with _connect() as conn:
        _init_db(conn)
        users_total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        profiles_complete = conn.execute(
            """
            SELECT COUNT(*) FROM player_profiles
            WHERE skipped = 0 AND level IS NOT NULL
            """
        ).fetchone()[0]
        profiles_skipped = conn.execute(
            "SELECT COUNT(*) FROM player_profiles WHERE skipped = 1"
        ).fetchone()[0]
        users_with_videos = conn.execute(
            "SELECT COUNT(DISTINCT user_id) FROM player_sessions"
        ).fetchone()[0]
        analyses_total = conn.execute(
            "SELECT COUNT(*) FROM player_sessions"
        ).fetchone()[0]
        users_active_7d = conn.execute(
            """
            SELECT COUNT(*) FROM users
            WHERE datetime(last_seen_at) >= datetime('now', '-7 days')
            """
        ).fetchone()[0]

        events: dict[str, int] = {}
        for event_type in ALL_EVENT_TYPES:
            events[event_type] = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = ?",
                (event_type,),
            ).fetchone()[0]

        rows = conn.execute(
            """
            SELECT
                u.user_id,
                u.username,
                u.first_name,
                u.last_name,
                u.language_code,
                u.first_seen_at,
                u.last_seen_at,
                COALESCE(s.videos, 0) AS videos,
                p.level,
                p.skipped AS profile_skipped
            FROM users u
            LEFT JOIN (
                SELECT user_id, COUNT(*) AS videos
                FROM player_sessions
                GROUP BY user_id
            ) s ON s.user_id = u.user_id
            LEFT JOIN player_profiles p ON p.user_id = u.user_id
            ORDER BY u.last_seen_at DESC
            LIMIT ?
            """,
            (recent_limit,),
        ).fetchall()

    recent_users = []
    for row in rows:
        profile_status = "—"
        if row["profile_skipped"]:
            profile_status = "пропущен"
        elif row["level"]:
            profile_status = row["level"]
        parts = [row["first_name"] or "", row["last_name"] or ""]
        display_name = " ".join(p for p in parts if p).strip()
        recent_users.append(
            {
                "user_id": row["user_id"],
                "username": row["username"],
                "display_name": display_name,
                "language_code": row["language_code"],
                "first_seen_at": row["first_seen_at"],
                "last_seen_at": row["last_seen_at"],
                "videos": row["videos"],
                "profile_status": profile_status,
            }
        )

    return {
        "users_total": users_total,
        "profiles_complete": profiles_complete,
        "profiles_skipped": profiles_skipped,
        "users_with_videos": users_with_videos,
        "users_active_7d": users_active_7d,
        "analyses_total": analyses_total,
        "events": events,
        "recent_users": recent_users,
        "usage": get_usage_summary(30),
        "retention": get_retention_cohorts(8),
        "coach_evals": get_coach_eval_stats(),
    }


def get_daly_summary() -> dict:
    """Короткая ежедневная сводка: разборы, активность, возвраты."""
    from analytics import EVENT_VIDEO_SENT

    def _count(conn, sql, params=()):
        return int(conn.execute(sql, params).fetchone()[0])

    with _connect() as conn:
        _init_db(conn)
        users_with_analysis = _count(
            conn, "SELECT COUNT(DISTINCT user_id) FROM player_sessions"
        )
        users_2plus = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT user_id FROM player_sessions
                GROUP BY user_id
                HAVING COUNT(*) >= 2
            )
            """,
        )
        new_analyzers_today = _count(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT user_id, MIN(created_at) AS first_at
                FROM player_sessions
                GROUP BY user_id
                HAVING date(first_at) = date('now')
            )
            """,
        )
        active_7d = _count(
            conn,
            """
            SELECT COUNT(*) FROM users
            WHERE datetime(last_seen_at) >= datetime('now', '-7 days')
            """,
        )
        active_30d = _count(
            conn,
            """
            SELECT COUNT(*) FROM users
            WHERE datetime(last_seen_at) >= datetime('now', '-30 days')
            """,
        )

        def _events(window_sql: str, params=()) -> int:
            return _count(
                conn,
                f"""
                SELECT COUNT(*) FROM events
                WHERE event_type = ?
                  AND {window_sql}
                """,
                (EVENT_VIDEO_SENT, *params),
            )

        def _sessions(window_sql: str, params=()) -> int:
            return _count(
                conn,
                f"SELECT COUNT(*) FROM player_sessions WHERE {window_sql}",
                params,
            )

        def _returned(days: int) -> int:
            bound = f"-{days} days"
            return _count(
                conn,
                """
                SELECT COUNT(DISTINCT s.user_id)
                FROM player_sessions s
                WHERE datetime(s.created_at) >= datetime('now', ?)
                  AND EXISTS (
                    SELECT 1 FROM player_sessions prev
                    WHERE prev.user_id = s.user_id
                      AND datetime(prev.created_at) < datetime('now', ?)
                  )
                """,
                (bound, bound),
            )

        videos_today = _events("date(created_at) = date('now')")
        videos_7d = _events("datetime(created_at) >= datetime('now', '-7 days')")
        videos_total = _events("1=1")
        analyses_today = _sessions("date(created_at) = date('now')")
        analyses_7d = _sessions("datetime(created_at) >= datetime('now', '-7 days')")
        analyses_total = _sessions("1=1")
        returned_7d = _returned(7)
        returned_30d = _returned(30)

    return {
        "users_with_analysis": users_with_analysis,
        "new_analyzers_today": new_analyzers_today,
        "users_2plus": users_2plus,
        "active_7d": active_7d,
        "active_30d": active_30d,
        "videos_today": videos_today,
        "videos_7d": videos_7d,
        "videos_total": videos_total,
        "analyses_today": analyses_today,
        "analyses_7d": analyses_7d,
        "analyses_total": analyses_total,
        "returned_7d": returned_7d,
        "returned_30d": returned_30d,
    }


def format_profile_for_user(user_id: int, lang: str) -> str:
    from onboarding import profile_value_label

    ui_lang = lang if lang in ("ru", "en") else DEFAULT_LANG
    language = _profile_language_label(user_id, ui_lang)
    profile = get_player_profile(user_id)
    if not profile:
        return t(ui_lang, "profile_not_set", language=language)

    if profile.get("skipped"):
        return t(ui_lang, "profile_skipped", language=language)

    injuries = profile.get("injuries") or ""
    injuries_text = (
        t(ui_lang, "ob_injuries_none") if not injuries.strip() else injuries.strip()
    )
    age_line = ""
    if profile.get("age_band"):
        recorded = profile.get("age_recorded_on") or ""
        age = profile_value_label(ui_lang, "age", profile.get("age_band"))
        if recorded:
            age_line = t(ui_lang, "profile_age_line", age=age, recorded=recorded)
        else:
            age_line = t(ui_lang, "profile_age_line_nodate", age=age)
    return t(
        ui_lang,
        "profile_view",
        level=profile_value_label(ui_lang, "level", profile.get("level")),
        hand=profile_value_label(ui_lang, "hand", profile.get("hand")),
        backhand=profile_value_label(ui_lang, "backhand", profile.get("backhand")),
        frequency=profile_value_label(ui_lang, "frequency", profile.get("frequency")),
        experience=profile_value_label(
            ui_lang, "experience", profile.get("experience")
        ),
        coaching=profile_value_label(ui_lang, "coaching", profile.get("coaching")),
        age_line=age_line,
        injuries=injuries_text,
        updated_at=profile.get("updated_at", "—"),
        language=language,
    )


def format_history_for_user(
    user_id: int,
    lang: str = DEFAULT_LANG,
    limit: Optional[int] = None,
) -> Optional[str]:
    """Возвращает историю в удобочитаемом виде для команды /history.
    Возвращает None, если сессий нет. limit обрезает список для Free."""
    sessions = get_player_history(user_id)
    count = get_session_count(user_id)
    if not sessions:
        return None

    ui_lang = lang if lang in ("ru", "en") else DEFAULT_LANG
    lines = [t(ui_lang, "history_header", count=count)]
    if limit is None:
        shown = sessions[-MAX_HISTORY_SESSIONS:]
    else:
        shown = sessions[-int(limit) :]
    for i, s in enumerate(shown, max(1, count - len(shown) + 1)):
        lines.append(f"*{i}. {s['created_at']}*")
        lines.append(s["summary"])
        if s["top3"]:
            lines.append(t(ui_lang, "history_priorities", top3=s["top3"]))
        lines.append("")
    if limit is not None:
        lines.append(t(ui_lang, "history_pro_note"))
    return "\n".join(lines).strip()


def get_users_for_reminder(days: int = 7) -> list[dict]:
    """Пользователи для напоминания: N дней без взаимодействия с ботом.

    Пропускает тех, у кого активна цепочка practice_plans или недавно
    ответили на post check-in (чтобы не дублировать 7-дневный remind).
    """
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT
                u.user_id,
                {_bot_language_sql()} AS language_code,
                (
                    SELECT ps.next_video
                    FROM player_sessions ps
                    WHERE ps.user_id = u.user_id
                    ORDER BY ps.id DESC
                    LIMIT 1
                ) AS next_video
            FROM users u
            WHERE u.last_seen_at IS NOT NULL
              AND date(u.last_seen_at) = date('now', ?)
              AND (
                  u.reminder_sent_at IS NULL
                  OR datetime(u.reminder_sent_at) < datetime(u.last_seen_at)
              )
              AND NOT EXISTS (
                  SELECT 1 FROM practice_plans pp
                  WHERE pp.user_id = u.user_id
                    AND (
                        pp.status IN (
                            'awaiting_date', 'scheduled', 'pre_done', 'snoozed'
                        )
                        OR (
                            pp.status = 'checked_in'
                            AND datetime(pp.post_sent_at) >= datetime('now', '-7 days')
                        )
                    )
              )
            """,
            (f"-{days} days",),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_reminder_sent(user_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "UPDATE users SET reminder_sent_at = ? WHERE user_id = ?",
            (now, user_id),
        )
        conn.commit()


def get_users_for_no_video_survey(hours: int = 24) -> list[dict]:
    """Онбординг завершён ≥N часов назад, видео не отправляли, опрос ещё не слали."""
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT u.user_id, {_bot_language_sql()} AS language_code
            FROM users u
            INNER JOIN player_profiles pp ON pp.user_id = u.user_id
            WHERE u.no_video_survey_sent_at IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM events ev
                  WHERE ev.user_id = u.user_id
                    AND ev.event_type = 'video_sent'
              )
              AND (
                  SELECT MAX(datetime(e.created_at))
                  FROM events e
                  WHERE e.user_id = u.user_id
                    AND e.event_type IN (
                        'onboarding_completed', 'onboarding_skipped'
                    )
              ) <= datetime('now', ?)
            """,
            (f"-{hours} hours",),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_no_video_survey_sent(user_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "UPDATE users SET no_video_survey_sent_at = ? WHERE user_id = ?",
            (now, user_id),
        )
        conn.commit()


def get_users_for_no_onboarding_survey(hours: int = 24) -> list[dict]:
    """/start и onboarding_started ≥N часов назад, онбординг не завершён."""
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT u.user_id, {_bot_language_sql()} AS language_code
            FROM users u
            WHERE u.no_onboarding_survey_sent_at IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM player_profiles pp
                  WHERE pp.user_id = u.user_id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM events e
                  WHERE e.user_id = u.user_id
                    AND e.event_type IN (
                        'onboarding_completed', 'onboarding_skipped'
                    )
              )
              AND (
                  SELECT MAX(datetime(e.created_at))
                  FROM events e
                  WHERE e.user_id = u.user_id
                    AND e.event_type = 'onboarding_started'
              ) <= datetime('now', ?)
            """,
            (f"-{hours} hours",),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_no_onboarding_survey_sent(user_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "UPDATE users SET no_onboarding_survey_sent_at = ? WHERE user_id = ?",
            (now, user_id),
        )
        conn.commit()


def save_survey_response(
    user_id: int,
    survey_type: str,
    selected: list[str],
    *,
    other_text: str = "",
    source: str = "auto",
) -> None:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO survey_responses
                (user_id, survey_type, selected, other_text, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                survey_type,
                json.dumps(selected, ensure_ascii=False),
                other_text or "",
                source,
                created_at,
            ),
        )
        conn.commit()


def resolve_survey_recipient(raw_id: int) -> Optional[dict]:
    """Личный получатель опроса по telegram_id или player_id."""
    raw_id = int(raw_id)
    player_id = player_id_for_telegram(raw_id)
    if player_id is not None:
        chat_id = raw_id
    else:
        chat_id = telegram_id_for(raw_id)
        if chat_id is None:
            return None
        player_id = player_id_for_telegram(chat_id) or raw_id
    return {
        "player_id": int(player_id),
        "chat_id": int(chat_id),
        "label": trainer_label(int(player_id)),
        "lang": get_user_language_code(int(player_id)) or "ru",
    }


def list_feedback_survey_targets(*, active_only: bool = False) -> list[dict]:
    """Пользователи с Telegram, кому ещё не отправляли product_feedback."""
    active_clause = (
        "AND EXISTS (SELECT 1 FROM player_sessions ps WHERE ps.user_id = u.user_id)"
        if active_only
        else ""
    )
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT u.user_id, i.subject AS chat_id, u.preferred_language
            FROM identities i
            JOIN users u ON u.user_id = i.player_id
            WHERE i.provider = ?
              {active_clause}
              AND NOT EXISTS (
                  SELECT 1 FROM survey_responses sr
                  WHERE sr.user_id = u.user_id
                    AND sr.survey_type = 'product_feedback'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM events e
                  WHERE e.user_id = u.user_id
                    AND e.event_type = 'survey_sent'
                    AND e.payload LIKE 'product_feedback:%'
              )
            ORDER BY u.user_id
            """,
            (PROVIDER_TELEGRAM,),
        ).fetchall()
    targets: list[dict] = []
    for row in rows:
        try:
            chat_id = int(row["chat_id"])
        except (TypeError, ValueError):
            continue
        targets.append(
            {
                "player_id": int(row["user_id"]),
                "chat_id": chat_id,
                "lang": bot_language(row["preferred_language"] or ""),
            }
        )
    return targets


def get_feedback_survey_stats(recent_limit: int = 8) -> dict:
    """Сводка по опросу product_feedback (берём последний ответ каждого юзера)."""
    with _connect() as conn:
        _init_db(conn)
        sent_row = conn.execute(
            """
            SELECT COUNT(DISTINCT user_id) AS n
            FROM events
            WHERE event_type = 'survey_sent'
              AND payload LIKE 'product_feedback:%'
            """
        ).fetchone()
        rows = conn.execute(
            """
            SELECT sr.user_id, sr.selected, sr.other_text, sr.created_at,
                   u.first_name, u.username
            FROM survey_responses sr
            LEFT JOIN users u ON u.user_id = sr.user_id
            WHERE sr.survey_type = 'product_feedback'
              AND sr.id IN (
                  SELECT MAX(id)
                  FROM survey_responses
                  WHERE survey_type = 'product_feedback'
                  GROUP BY user_id
              )
            ORDER BY sr.id DESC
            """
        ).fetchall()

    ratings: dict[str, int] = {}
    subs: dict[str, int] = {}
    recent_comments: list[dict] = []

    for row in rows:
        try:
            selected = json.loads(row["selected"] or "[]")
        except (TypeError, ValueError):
            selected = []
        for item in selected:
            if not isinstance(item, str):
                continue
            if item.startswith("rating:"):
                key = item.removeprefix("rating:")
                ratings[key] = ratings.get(key, 0) + 1
            elif item.startswith("sub:"):
                key = item.removeprefix("sub:")
                subs[key] = subs.get(key, 0) + 1
        comment = (row["other_text"] or "").strip()
        if comment and len(recent_comments) < recent_limit:
            first = (row["first_name"] or "").strip()
            uname = (row["username"] or "").strip()
            if uname:
                label = f"{first} (@{uname})" if first else f"@{uname}"
            else:
                label = first or f"id {row['user_id']}"
            recent_comments.append(
                {
                    "user_id": int(row["user_id"]),
                    "label": label,
                    "text": comment,
                }
            )

    return {
        "sent_count": int(sent_row["n"] or 0) if sent_row else 0,
        "completed_count": len(rows),
        "ratings": ratings,
        "subs": subs,
        "recent_comments": recent_comments,
    }


# ---------------------------------------------------------------------------
# Usage / cost telemetry
# ---------------------------------------------------------------------------


def log_usage(
    user_id: int,
    kind: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    thinking_tokens: int = 0,
    video_seconds: Optional[float] = None,
    cost_usd: float = 0.0,
) -> None:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO usage_log
                (user_id, kind, model, input_tokens, output_tokens,
                 thinking_tokens, video_seconds, cost_usd, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                kind,
                model,
                int(input_tokens or 0),
                int(output_tokens or 0),
                int(thinking_tokens or 0),
                video_seconds,
                float(cost_usd or 0.0),
                created_at,
            ),
        )
        conn.commit()


def get_usage_summary(days: int = 30) -> dict:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS calls,
                COALESCE(SUM(CASE WHEN kind = 'analyze' THEN 1 ELSE 0 END), 0)
                    AS analyses,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens,
                COALESCE(SUM(cost_usd), 0) AS cost_usd,
                COUNT(DISTINCT user_id) AS active_users
            FROM usage_log
            WHERE datetime(created_at) >= datetime('now', ?)
            """,
            (f"-{days} days",),
        ).fetchone()
    analyses = int(row["analyses"] or 0)
    cost = float(row["cost_usd"] or 0.0)
    users = int(row["active_users"] or 0)
    return {
        "days": days,
        "calls": int(row["calls"] or 0),
        "analyses": analyses,
        "input_tokens": int(row["input_tokens"] or 0),
        "output_tokens": int(row["output_tokens"] or 0),
        "thinking_tokens": int(row["thinking_tokens"] or 0),
        "cost_usd": cost,
        "active_users": users,
        "avg_cost_per_analysis": (cost / analyses) if analyses else 0.0,
        "cost_per_active_user": (cost / users) if users else 0.0,
        "avg_input_tokens": (
            int(row["input_tokens"] or 0) / analyses if analyses else 0
        ),
        "avg_output_tokens": (
            (int(row["output_tokens"] or 0) + int(row["thinking_tokens"] or 0))
            / analyses
            if analyses
            else 0
        ),
    }


# ---------------------------------------------------------------------------
# Active dialog sessions (survives process restart)
# ---------------------------------------------------------------------------


def save_active_session(user_id: int, payload: dict) -> None:
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO active_sessions (user_id, payload, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                payload = excluded.payload,
                updated_at = excluded.updated_at
            """,
            (user_id, json.dumps(payload, ensure_ascii=False), updated_at),
        )
        conn.commit()


def load_active_session(user_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT payload, updated_at FROM active_sessions WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    try:
        updated = datetime.strptime(row["updated_at"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        updated = datetime.now()
    if datetime.now() - updated > timedelta(days=ACTIVE_SESSION_TTL_DAYS):
        clear_active_session(user_id)
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


def clear_active_session(user_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute("DELETE FROM active_sessions WHERE user_id = ?", (user_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Focus of the week
# ---------------------------------------------------------------------------


def _normalize_focus_stroke(stroke: Optional[str]) -> str:
    return (stroke or "").strip()


def _focus_expired(expires_at: Optional[str]) -> bool:
    if not expires_at:
        return False
    try:
        return datetime.strptime(expires_at, "%Y-%m-%d %H:%M:%S") < datetime.now()
    except ValueError:
        return False


def set_player_focus(
    user_id: int,
    focus: str,
    stroke: Optional[str] = None,
    days: int = 7,
) -> None:
    stroke_key = _normalize_focus_stroke(stroke)
    if not stroke_key:
        return
    set_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    expires_at = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO player_focus (user_id, stroke, focus, set_at, expires_at, previous_focus, previous_set_at)
            VALUES (?, ?, ?, ?, ?, NULL, NULL)
            ON CONFLICT(user_id, stroke) DO UPDATE SET
                previous_focus = CASE
                    WHEN player_focus.focus != excluded.focus THEN player_focus.focus
                    ELSE player_focus.previous_focus
                END,
                previous_set_at = CASE
                    WHEN player_focus.focus != excluded.focus THEN player_focus.set_at
                    ELSE player_focus.previous_set_at
                END,
                focus = excluded.focus,
                set_at = excluded.set_at,
                expires_at = excluded.expires_at
            """,
            (user_id, stroke_key, focus, set_at, expires_at),
        )
        conn.commit()


def get_player_focus(user_id: int, stroke: Optional[str] = None) -> Optional[dict]:
    stroke_key = _normalize_focus_stroke(stroke)
    if not stroke_key:
        return None
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT focus, stroke, set_at, expires_at
            FROM player_focus
            WHERE user_id = ? AND stroke = ?
            """,
            (user_id, stroke_key),
        ).fetchone()
    if not row:
        return None
    if _focus_expired(row["expires_at"]):
        clear_player_focus(user_id, stroke_key)
        return None
    return dict(row)


def list_player_foci(user_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT focus, stroke, set_at, expires_at
            FROM player_focus
            WHERE user_id = ?
            ORDER BY set_at DESC
            """,
            (user_id,),
        ).fetchall()
    result = []
    expired = []
    for row in rows:
        if _focus_expired(row["expires_at"]):
            expired.append(row["stroke"])
            continue
        result.append(dict(row))
    for stroke_key in expired:
        clear_player_focus(user_id, stroke_key)
    return result


def restore_player_focus(user_id: int, stroke: Optional[str] = None) -> None:
    """Void: откат к предыдущему фокусу сегмента (lock #81)."""
    stroke_key = _normalize_focus_stroke(stroke)
    if not stroke_key:
        return
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT previous_focus, previous_set_at, expires_at
            FROM player_focus
            WHERE user_id = ? AND stroke = ?
            """,
            (int(user_id), stroke_key),
        ).fetchone()
        if not row:
            return
        previous = (row["previous_focus"] or "").strip()
        if previous:
            conn.execute(
                """
                UPDATE player_focus
                SET focus = ?, set_at = ?, previous_focus = NULL, previous_set_at = NULL
                WHERE user_id = ? AND stroke = ?
                """,
                (
                    previous,
                    row["previous_set_at"] or _now_sql(),
                    int(user_id),
                    stroke_key,
                ),
            )
        else:
            conn.execute(
                "DELETE FROM player_focus WHERE user_id = ? AND stroke = ?",
                (int(user_id), stroke_key),
            )
        conn.commit()


def clear_player_focus(user_id: int, stroke: Optional[str] = None) -> None:
    stroke_key = _normalize_focus_stroke(stroke)
    with _connect() as conn:
        _init_db(conn)
        if stroke_key:
            conn.execute(
                "DELETE FROM player_focus WHERE user_id = ? AND stroke = ?",
                (user_id, stroke_key),
            )
        else:
            conn.execute("DELETE FROM player_focus WHERE user_id = ?", (user_id,))
        conn.commit()


def get_progress_scores(user_id: int, days: int = 90) -> list[dict]:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT created_at, scores, focus, stroke
            FROM player_sessions
            WHERE user_id = ?
              AND datetime(created_at) >= datetime('now', ?)
              AND scores != ''
            ORDER BY id ASC
            """,
            (user_id, f"-{days} days"),
        ).fetchall()
    result = []
    for row in rows:
        try:
            scores = json.loads(row["scores"] or "{}")
        except json.JSONDecodeError:
            scores = {}
        if not scores:
            continue
        result.append(
            {
                "created_at": row["created_at"],
                "scores": scores,
                "focus": row["focus"] or "",
                "stroke": row["stroke"] or "",
            }
        )
    return result


# ---------------------------------------------------------------------------
# Drills catalog
# ---------------------------------------------------------------------------


def upsert_drill(
    drill_id: str,
    title: str,
    description: str = "",
    tags: Optional[list] = None,
    telegram_file_id: Optional[str] = None,
    language: str = "ru",
    url: Optional[str] = None,
) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO drills (id, title, description, tags, telegram_file_id, language, url)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                description = excluded.description,
                tags = excluded.tags,
                telegram_file_id = COALESCE(excluded.telegram_file_id, drills.telegram_file_id),
                language = excluded.language,
                url = COALESCE(NULLIF(excluded.url, ''), drills.url)
            """,
            (
                drill_id,
                title,
                description,
                json.dumps(tags or [], ensure_ascii=False),
                telegram_file_id,
                language,
                (url or "").strip(),
            ),
        )
        conn.commit()


def list_drills(language: Optional[str] = None) -> list[dict]:
    with _connect() as conn:
        _init_db(conn)
        if language:
            rows = conn.execute(
                "SELECT * FROM drills WHERE language = ? ORDER BY id",
                (language,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM drills ORDER BY id").fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["tags"] = json.loads(item.get("tags") or "[]")
        except json.JSONDecodeError:
            item["tags"] = []
        result.append(item)
    return result


def get_drill(drill_id: str) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute("SELECT * FROM drills WHERE id = ?", (drill_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["tags"] = json.loads(item.get("tags") or "[]")
    except json.JSONDecodeError:
        item["tags"] = []
    return item


def count_analyses_in_period(user_id: int, since: datetime) -> int:
    since_s = since.strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        return conn.execute(
            """
            SELECT COUNT(*) FROM player_sessions
            WHERE user_id = ? AND datetime(created_at) >= datetime(?)
            """,
            (user_id, since_s),
        ).fetchone()[0]


def count_billable_analyses(user_id: int, since: datetime) -> int:
    """Сессии периода без самого первого разбора игрока (он вне месячной квоты)."""
    since_s = since.strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        return conn.execute(
            """
            SELECT COUNT(*) FROM player_sessions
            WHERE user_id = ?
              AND datetime(created_at) >= datetime(?)
              AND id != (
                  SELECT MIN(id) FROM player_sessions WHERE user_id = ?
              )
            """,
            (user_id, since_s, user_id),
        ).fetchone()[0]


def list_session_stamps(user_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT id, created_at FROM player_sessions
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [(int(row["id"]), row["created_at"]) for row in rows]


def player_ids_with_sessions_since(since: datetime) -> list:
    since_s = since.strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT DISTINCT user_id FROM player_sessions
            WHERE datetime(created_at) >= datetime(?)
            """,
            (since_s,),
        ).fetchall()
    return [int(row["user_id"]) for row in rows]


def has_coach_reviewed_job(user_id: int) -> bool:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT 1 FROM review_jobs
            WHERE user_id = ? AND coach_review = 1
            LIMIT 1
            """,
            (int(user_id),),
        ).fetchone()
    return row is not None


def earliest_review_job_id(user_id: int) -> Optional[int]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT MIN(id) AS id FROM review_jobs
            WHERE user_id = ? AND status != 'cancelled'
            """,
            (int(user_id),),
        ).fetchone()
    if not row or row["id"] is None:
        return None
    return int(row["id"])


def paywall_reminder_at(user_id: int) -> Optional[str]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT paywall_reminder_sent_at FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
    if not row:
        return None
    return row["paywall_reminder_sent_at"]


def mark_paywall_reminder(user_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "UPDATE users SET paywall_reminder_sent_at = ? WHERE user_id = ?",
            (now, int(user_id)),
        )
        conn.commit()


def claim_first_coach_offer(user_id: int) -> bool:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        cur = conn.execute(
            """
            UPDATE users
            SET first_coach_offer_at = ?
            WHERE user_id = ? AND first_coach_offer_at IS NULL
            """,
            (now, int(user_id)),
        )
        conn.commit()
    return cur.rowcount == 1


def get_retention_cohorts(max_cohorts: int = 8) -> list[dict]:
    """D1/D7/D30 по когортам first_seen (неделя)."""
    with _connect() as conn:
        _init_db(conn)
        cohorts = conn.execute(
            """
            SELECT strftime('%Y-%W', first_seen_at) AS cohort,
                   COUNT(*) AS size
            FROM users
            WHERE first_seen_at IS NOT NULL
            GROUP BY cohort
            ORDER BY cohort DESC
            LIMIT ?
            """,
            (max_cohorts,),
        ).fetchall()
        result = []
        for c in cohorts:
            cohort = c["cohort"]
            size = int(c["size"])
            if size == 0:
                continue

            def _retained(days: int, cohort_key: str = cohort) -> int:
                return conn.execute(
                    """
                    SELECT COUNT(DISTINCT u.user_id)
                    FROM users u
                    JOIN events e ON e.user_id = u.user_id
                    WHERE strftime('%Y-%W', u.first_seen_at) = ?
                      AND e.event_type IN ('video_sent', 'analysis_success')
                      AND julianday(e.created_at) - julianday(u.first_seen_at)
                          BETWEEN ? AND ?
                    """,
                    (cohort_key, days - 0.5, days + 1.5),
                ).fetchone()[0]

            d1 = _retained(1)
            d7 = _retained(7)
            d30 = _retained(30)
            result.append(
                {
                    "cohort": cohort,
                    "size": size,
                    "d1": d1,
                    "d7": d7,
                    "d30": d30,
                    "d1_pct": round(100 * d1 / size) if size else 0,
                    "d7_pct": round(100 * d7 / size) if size else 0,
                    "d30_pct": round(100 * d30 / size) if size else 0,
                }
            )
    return list(reversed(result))


def get_users_for_digest() -> list[dict]:
    """Пользователи с активностью за 14 дней, без дайджеста за последние 6 дней."""
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT
                u.user_id,
                {_bot_language_sql()} AS language_code,
                COALESCE(u.streak_weeks, 0) AS streak_weeks,
                (
                    SELECT COUNT(*) FROM player_sessions s
                    WHERE s.user_id = u.user_id
                      AND datetime(s.created_at) >= datetime('now', '-7 days')
                ) AS analyses_week
            FROM users u
            WHERE datetime(u.last_seen_at) >= datetime('now', '-14 days')
              AND (
                  u.digest_sent_at IS NULL
                  OR datetime(u.digest_sent_at) < datetime('now', '-6 days')
              )
            """
        ).fetchall()
    return [dict(r) for r in rows]


def resolve_broadcast_recipient(raw_id: int) -> Optional[dict]:
    """Личный адресат: telegram id или player_id. None — Telegram нет."""
    raw_id = int(raw_id)
    player_id = player_id_for_telegram(raw_id)
    if player_id is not None:
        chat_id = raw_id
    else:
        chat_id = telegram_id_for(raw_id)
        if chat_id is None:
            return None
        player_id = player_id_for_telegram(chat_id) or raw_id
    return {"chat_id": int(chat_id), "label": trainer_label(int(player_id))}


def list_broadcast_chat_ids() -> list[int]:
    """Telegram chat id всех пользователей с привязкой Telegram."""
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT i.subject
            FROM identities i
            JOIN users u ON u.user_id = i.player_id
            WHERE i.provider = ?
            ORDER BY u.user_id
            """,
            (PROVIDER_TELEGRAM,),
        ).fetchall()
    chat_ids = []
    for row in rows:
        try:
            chat_ids.append(int(row["subject"]))
        except (TypeError, ValueError):
            continue
    return chat_ids


def record_broadcast(
    admin_id: int,
    body: str,
    sent: int,
    blocked: int,
    failed: int,
    audience: str = "all_telegram",
) -> int:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        cursor = conn.execute(
            """
            INSERT INTO broadcasts
                (admin_id, body, audience, sent_count, blocked_count,
                 failed_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (admin_id, body, audience, sent, blocked, failed, created_at),
        )
        conn.commit()
        return int(cursor.lastrowid)


def mark_digest_sent(user_id: int, had_analysis: bool) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        if had_analysis:
            conn.execute(
                """
                UPDATE users
                SET digest_sent_at = ?,
                    streak_weeks = COALESCE(streak_weeks, 0) + 1
                WHERE user_id = ?
                """,
                (now, user_id),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET digest_sent_at = ?, streak_weeks = 0
                WHERE user_id = ?
                """,
                (now, user_id),
            )
        conn.commit()


# ---------------------------------------------------------------------------
# Practice plans (возврат вокруг следующей тренировки)
# ---------------------------------------------------------------------------

_ACTIVE_PRACTICE_STATUSES = (
    "awaiting_date",
    "scheduled",
    "pre_done",
    "snoozed",
)


def cancel_active_practice_plans(user_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        placeholders = ",".join("?" * len(_ACTIVE_PRACTICE_STATUSES))
        conn.execute(
            f"""
            UPDATE practice_plans
            SET status = 'cancelled'
            WHERE user_id = ? AND status IN ({placeholders})
            """,
            (user_id, *_ACTIVE_PRACTICE_STATUSES),
        )
        conn.commit()


def create_practice_plan(
    user_id: int,
    focus_text: str = "",
    drill_text: str = "",
    drill_id: Optional[str] = None,
) -> int:
    """Создаёт новую цепочку; предыдущие активные закрывает."""
    cancel_active_practice_plans(user_id)
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        cur = conn.execute(
            """
            INSERT INTO practice_plans
                (user_id, created_at, focus_text, drill_text, drill_id, status)
            VALUES (?, ?, ?, ?, ?, 'awaiting_date')
            """,
            (
                user_id,
                created_at,
                (focus_text or "").strip(),
                (drill_text or "").strip(),
                drill_id,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_active_practice_plan(user_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        placeholders = ",".join("?" * len(_ACTIVE_PRACTICE_STATUSES))
        row = conn.execute(
            f"""
            SELECT * FROM practice_plans
            WHERE user_id = ? AND status IN ({placeholders})
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id, *_ACTIVE_PRACTICE_STATUSES),
        ).fetchone()
    return dict(row) if row else None


def get_practice_plan(plan_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT * FROM practice_plans WHERE id = ?", (plan_id,)
        ).fetchone()
    return dict(row) if row else None


def set_practice_date(
    plan_id: int,
    practice_on: Optional[str],
    *,
    skip_pre: bool = False,
) -> None:
    """practice_on — YYYY-MM-DD или None (не должно вызываться для unknown без даты)."""
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE practice_plans
            SET next_practice_on = ?,
                status = 'scheduled',
                skip_pre = ?,
                pre_sent_at = NULL,
                post_sent_at = NULL,
                post_answer = NULL
            WHERE id = ?
            """,
            (practice_on, 1 if skip_pre else 0, plan_id),
        )
        conn.commit()


def mark_practice_pre_sent(plan_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE practice_plans
            SET pre_sent_at = ?, status = 'pre_done'
            WHERE id = ?
            """,
            (now, plan_id),
        )
        conn.commit()


def mark_practice_post_sent(plan_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE practice_plans
            SET post_sent_at = ?
            WHERE id = ?
            """,
            (now, plan_id),
        )
        conn.commit()


def set_practice_post_answer(plan_id: int, answer: str) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE practice_plans
            SET post_answer = ?, status = 'checked_in'
            WHERE id = ?
            """,
            (answer, plan_id),
        )
        conn.commit()


def snooze_practice_plan(user_id: int, days: int = 7) -> None:
    mute_until = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    plan = get_active_practice_plan(user_id)
    if not plan:
        return
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE practice_plans
            SET status = 'snoozed', mute_until = ?
            WHERE id = ?
            """,
            (mute_until, plan["id"]),
        )
        conn.commit()


def auto_schedule_stale_practice_plans(today: str) -> int:
    """Если юзер не ответил на «когда тренировка?» >1 дня — fallback на сегодня, без pre."""
    with _connect() as conn:
        _init_db(conn)
        cur = conn.execute(
            """
            UPDATE practice_plans
            SET next_practice_on = ?,
                status = 'scheduled',
                skip_pre = 1
            WHERE status = 'awaiting_date'
              AND date(created_at) < date(?)
            """,
            (today, today),
        )
        conn.commit()
        return int(cur.rowcount or 0)


def list_due_practice_pre(practice_on: str) -> list[dict]:
    """Планы, которым пора отправить pre-nudge (дата тренировки = practice_on)."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT pp.*, {_bot_language_sql()} AS language_code
            FROM practice_plans pp
            LEFT JOIN users u ON u.user_id = pp.user_id
            WHERE pp.status = 'scheduled'
              AND pp.skip_pre = 0
              AND pp.next_practice_on = ?
              AND pp.pre_sent_at IS NULL
              AND (pp.mute_until IS NULL OR datetime(pp.mute_until) <= datetime(?))
            """,
            (practice_on, now),
        ).fetchall()
    return [dict(r) for r in rows]


def list_due_practice_post(practice_on: str) -> list[dict]:
    """Планы, которым пора отправить post check-in."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            f"""
            SELECT pp.*, {_bot_language_sql()} AS language_code
            FROM practice_plans pp
            LEFT JOIN users u ON u.user_id = pp.user_id
            WHERE pp.status IN ('scheduled', 'pre_done')
              AND pp.next_practice_on = ?
              AND pp.post_sent_at IS NULL
              AND (pp.mute_until IS NULL OR datetime(pp.mute_until) <= datetime(?))
            """,
            (practice_on, now),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Coach review jobs (Product V2)
# ---------------------------------------------------------------------------

_OPEN_REVIEW_STATUSES = ("queued", "in_review")
# Списки канала игрока. Не для cancel: новый клип в боте не должен
# снимать уже отданный игроку AI-разбор.
_PLAYER_OPEN_STATUSES = ("queued", "in_review", "ai_sent")
_PLAYER_HISTORY_STATUSES = ("ai_sent", "sent_coach", "sent_fallback")


def get_player_forum_topic(user_id: int, forum_chat_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT * FROM player_forum_topics
            WHERE user_id = ? AND forum_chat_id = ?
            """,
            (user_id, forum_chat_id),
        ).fetchone()
    return dict(row) if row else None


def get_player_by_forum_thread(
    forum_chat_id: int, message_thread_id: int
) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT * FROM player_forum_topics
            WHERE forum_chat_id = ? AND message_thread_id = ?
            """,
            (forum_chat_id, message_thread_id),
        ).fetchone()
    return dict(row) if row else None


def get_preferred_language(user_id: int) -> str:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT preferred_language FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    code = (row["preferred_language"] if row else "") or ""
    return code if code in ("ru", "en") else ""


def set_preferred_language(user_id: int, lang: str) -> None:
    if lang not in ("ru", "en"):
        raise ValueError(f"unsupported language: {lang}")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE users
            SET preferred_language = ?, language_code = ?
            WHERE user_id = ?
            """,
            (lang, lang, user_id),
        )
        conn.commit()


def _profile_language_label(user_id: int, ui_lang: str) -> str:
    if get_preferred_language(user_id) == "en":
        return t(ui_lang, "profile_lang_name_en")
    return t(ui_lang, "profile_lang_name_ru")


def get_user_language_code(user_id: int) -> str:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT preferred_language, language_code
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return ""
    return bot_language(row["preferred_language"] or "")


def save_player_forum_topic(
    user_id: int,
    forum_chat_id: int,
    message_thread_id: int,
    title: str = "",
) -> None:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO player_forum_topics
                (user_id, forum_chat_id, message_thread_id, title, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                forum_chat_id = excluded.forum_chat_id,
                message_thread_id = excluded.message_thread_id,
                title = excluded.title
            """,
            (user_id, forum_chat_id, message_thread_id, title, created_at),
        )
        conn.commit()


def cancel_open_review_jobs(
    user_id: int, source_channel: str = CHANNEL_TELEGRAM
) -> None:
    with _connect() as conn:
        _init_db(conn)
        placeholders = ",".join("?" * len(_OPEN_REVIEW_STATUSES))
        conn.execute(
            f"""
            UPDATE review_jobs
            SET status = 'cancelled'
            WHERE user_id = ?
              AND status IN ({placeholders})
              AND COALESCE(source_channel, ?) = ?
            """,
            (
                user_id,
                *_OPEN_REVIEW_STATUSES,
                CHANNEL_TELEGRAM,
                source_channel,
            ),
        )
        conn.commit()


def create_review_job(
    user_id: int,
    *,
    video_file_id: str,
    video_mime: str = "video/mp4",
    language_code: str = "ru",
    draft_text: str = "",
    focus_text: str = "",
    drill_text: str = "",
    drill_id: Optional[str] = None,
    scores: Optional[dict] = None,
    stroke: str = "",
    reviewer_id: Optional[int] = None,
    source_channel: str = CHANNEL_TELEGRAM,
    accent_mismatch: bool = False,
    detected_json: str = "[]",
    intake_strokes_json: str = "[]",
    phase_breakdown_json: str = "",
) -> int:
    if source_channel == CHANNEL_TELEGRAM:
        cancel_open_review_jobs(user_id, CHANNEL_TELEGRAM)
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    scores_json = json.dumps(scores or {}, ensure_ascii=False)
    with _connect() as conn:
        _init_db(conn)
        cur = conn.execute(
            """
            INSERT INTO review_jobs (
                user_id, reviewer_id, created_at, status,
                video_file_id, video_mime, language_code, draft_text,
                focus_text, drill_text, drill_id, scores_json, stroke,
                source_channel, accent_mismatch, detected_json, intake_strokes_json,
                phase_breakdown_json
            ) VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                reviewer_id,
                created_at,
                video_file_id,
                video_mime,
                language_code,
                draft_text,
                (focus_text or "").strip(),
                (drill_text or "").strip(),
                drill_id,
                scores_json,
                stroke or "",
                source_channel,
                1 if accent_mismatch else 0,
                detected_json or "[]",
                intake_strokes_json or "[]",
                phase_breakdown_json or "",
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_job_elaboration(job_id: int, lane: str, item_key: str) -> Optional[str]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT body FROM job_elaborations
            WHERE job_id = ? AND lane = ? AND item_key = ?
            """,
            (int(job_id), lane, item_key),
        ).fetchone()
    if not row:
        return None
    return str(row["body"])


def save_job_elaboration(job_id: int, lane: str, item_key: str, body: str) -> str:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO job_elaborations (job_id, lane, item_key, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(job_id, lane, item_key) DO UPDATE SET
                body = excluded.body,
                created_at = excluded.created_at
            """,
            (int(job_id), lane, item_key, body, created_at),
        )
        row = conn.execute(
            """
            SELECT body FROM job_elaborations
            WHERE job_id = ? AND lane = ? AND item_key = ?
            """,
            (int(job_id), lane, item_key),
        ).fetchone()
        conn.commit()
    return str(row["body"]) if row else body


JOB_CHAT_TURNS = 10


def _serialize_job_message(row) -> dict:
    role = row["role"]
    target = (row["target"] or "").strip() or ("coach" if role == "coach" else "ai")
    kind = (row["kind"] or "").strip() or "text"
    item = {
        "id": int(row["id"]),
        "role": role,
        "target": target,
        "kind": kind,
        "text": row["body"] or "",
        "created_at": row["created_at"] or "",
    }
    if kind == "voice" and (row["media_path"] or ""):
        waveform = []
        raw_wf = row["waveform_json"] or ""
        if raw_wf:
            try:
                parsed = json.loads(raw_wf)
                if isinstance(parsed, list):
                    waveform = [round(float(x), 3) for x in parsed]
            except (ValueError, TypeError):
                waveform = []
        item["audio"] = {
            "duration_sec": int(row["duration_sec"] or 0),
            "waveform": waveform,
        }
    return item


def list_job_messages(job_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT id, role, body, created_at, target, kind,
                   media_path, media_mime, duration_sec, waveform_json
            FROM job_messages
            WHERE job_id = ?
            ORDER BY id ASC
            """,
            (int(job_id),),
        ).fetchall()
    return [_serialize_job_message(row) for row in rows]


def get_job_message(job_id: int, message_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT * FROM job_messages
            WHERE job_id = ? AND id = ?
            """,
            (int(job_id), int(message_id)),
        ).fetchone()
    return dict(row) if row else None


def job_chat_history(job_id: int) -> list:
    """Пары для `analyzer.chat`: последние десять AI-ходов (сообщения тренера не входят)."""
    pairs = []
    user = None
    for item in list_job_messages(job_id):
        if item.get("target") != "ai":
            continue
        if item["role"] == "user":
            user = item["text"]
        elif item["role"] == "assistant" and user is not None:
            pairs.append({"user": user, "assistant": item["text"]})
            user = None
    return pairs[-JOB_CHAT_TURNS:]


def append_job_chat_turn(job_id: int, user_text: str, assistant_text: str) -> list:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    keep = JOB_CHAT_TURNS * 2
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO job_messages (job_id, role, body, created_at, target, kind)
            VALUES (?, 'user', ?, ?, 'ai', 'text')
            """,
            (int(job_id), user_text, created_at),
        )
        conn.execute(
            """
            INSERT INTO job_messages (job_id, role, body, created_at, target, kind)
            VALUES (?, 'assistant', ?, ?, 'ai', 'text')
            """,
            (int(job_id), assistant_text, created_at),
        )
        conn.execute(
            """
            DELETE FROM job_messages
            WHERE job_id = ?
              AND target = 'ai'
              AND role IN ('user', 'assistant')
              AND id NOT IN (
                SELECT id FROM job_messages
                WHERE job_id = ?
                  AND target = 'ai'
                  AND role IN ('user', 'assistant')
                ORDER BY id DESC
                LIMIT ?
              )
            """,
            (int(job_id), int(job_id), keep),
        )
        conn.commit()
    return list_job_messages(job_id)


def append_coach_message(
    job_id: int,
    *,
    kind: str = "text",
    text: str = "",
    media_path: str = "",
    media_mime: str = "",
    duration_sec: int = 0,
    waveform: Optional[list] = None,
    telegram_message_id: Optional[int] = None,
) -> int:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    wf_json = json.dumps(waveform) if waveform else ""
    with _connect() as conn:
        _init_db(conn)
        if telegram_message_id is not None:
            existing = conn.execute(
                """
                SELECT id FROM job_messages
                WHERE job_id = ? AND role = 'coach' AND telegram_message_id = ?
                """,
                (int(job_id), int(telegram_message_id)),
            ).fetchone()
            if existing:
                return int(existing["id"])
        cur = conn.execute(
            """
            INSERT INTO job_messages (
                job_id, role, body, created_at, target, kind,
                media_path, media_mime, duration_sec, waveform_json,
                telegram_message_id
            )
            VALUES (?, 'coach', ?, ?, 'coach', ?, ?, ?, ?, ?, ?)
            """,
            (
                int(job_id),
                text or "",
                created_at,
                kind or "text",
                media_path or "",
                media_mime or "",
                int(duration_sec or 0),
                wf_json,
                int(telegram_message_id) if telegram_message_id is not None else None,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def append_player_coach_message(
    job_id: int,
    text: str,
    *,
    telegram_message_id: Optional[int] = None,
) -> list:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO job_messages (
                job_id, role, body, created_at, target, kind, telegram_message_id
            )
            VALUES (?, 'user', ?, ?, 'coach', 'text', ?)
            """,
            (
                int(job_id),
                text,
                created_at,
                int(telegram_message_id) if telegram_message_id is not None else None,
            ),
        )
        conn.commit()
    return list_job_messages(job_id)


def job_coach_summary(job_id: int) -> dict:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt, MAX(id) AS last_id
            FROM job_messages
            WHERE job_id = ? AND role = 'coach'
            """,
            (int(job_id),),
        ).fetchone()
    if not row:
        return {"count": 0, "last_id": None}
    return {
        "count": int(row["cnt"] or 0),
        "last_id": int(row["last_id"]) if row["last_id"] is not None else None,
    }


def save_forum_job_message(forum_chat_id: int, message_id: int, job_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO forum_job_messages (forum_chat_id, message_id, job_id)
            VALUES (?, ?, ?)
            """,
            (int(forum_chat_id), int(message_id), int(job_id)),
        )
        conn.commit()


def get_job_id_by_forum_message(forum_chat_id: int, message_id: int) -> Optional[int]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT job_id FROM forum_job_messages
            WHERE forum_chat_id = ? AND message_id = ?
            """,
            (int(forum_chat_id), int(message_id)),
        ).fetchone()
    return int(row["job_id"]) if row else None


def list_job_elaborations(job_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT lane, item_key, body FROM job_elaborations
            WHERE job_id = ?
            ORDER BY created_at, item_key
            """,
            (int(job_id),),
        ).fetchall()
    return [
        {"lane": row["lane"], "key": row["item_key"], "text": row["body"]}
        for row in rows
    ]


def get_review_job(job_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT * FROM review_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    return dict(row) if row else None


def list_player_jobs(player_id: int, *, open_only: bool = False) -> list:
    pid = int(player_id)
    with _connect() as conn:
        _init_db(conn)
        if open_only:
            statuses = _PLAYER_OPEN_STATUSES
        else:
            statuses = _PLAYER_HISTORY_STATUSES
        placeholders = ",".join("?" * len(statuses))
        rows = conn.execute(
            f"""
            SELECT * FROM review_jobs
            WHERE user_id = ? AND status IN ({placeholders})
            ORDER BY id DESC
            """,
            (pid, *statuses),
        ).fetchall()
    return [dict(r) for r in rows]


def add_coverage_contribution(
    player_id: int,
    job_id: int,
    segment: str,
    slot: str,
    status: str = "pending",
) -> None:
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO coverage_contributions
                (player_id, job_id, segment, slot, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(player_id), int(job_id), segment, slot, status, created_at),
        )
        conn.commit()


def list_coverage_contributions(player_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT * FROM coverage_contributions
            WHERE player_id = ?
            ORDER BY id ASC
            """,
            (int(player_id),),
        ).fetchall()
    return [dict(r) for r in rows]


def list_coverage_for_job(job_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT * FROM coverage_contributions
            WHERE job_id = ?
            ORDER BY id ASC
            """,
            (int(job_id),),
        ).fetchall()
    return [dict(r) for r in rows]


def get_open_review_job(user_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        placeholders = ",".join("?" * len(_OPEN_REVIEW_STATUSES))
        row = conn.execute(
            f"""
            SELECT * FROM review_jobs
            WHERE user_id = ? AND status IN ({placeholders})
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id, *_OPEN_REVIEW_STATUSES),
        ).fetchone()
    return dict(row) if row else None


def get_open_review_by_thread(
    forum_chat_id: int, message_thread_id: int
) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        placeholders = ",".join("?" * len(_OPEN_REVIEW_STATUSES))
        row = conn.execute(
            f"""
            SELECT * FROM review_jobs
            WHERE forum_chat_id = ?
              AND message_thread_id = ?
              AND status IN ({placeholders})
            ORDER BY id DESC
            LIMIT 1
            """,
            (forum_chat_id, message_thread_id, *_OPEN_REVIEW_STATUSES),
        ).fetchone()
    return dict(row) if row else None


def update_review_job(job_id: int, **fields) -> None:
    if not fields:
        return
    allowed = {
        "status",
        "reviewer_id",
        "final_text",
        "coach_notes",
        "forum_chat_id",
        "message_thread_id",
        "pending_coach_action",
        "sent_at",
        "draft_text",
        "coach_review",
        "coach_review_source",
    }
    cols = []
    values = []
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"unsupported review_jobs field: {key}")
        cols.append(f"{key} = ?")
        values.append(value)
    values.append(job_id)
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            f"UPDATE review_jobs SET {', '.join(cols)} WHERE id = ?",
            values,
        )
        conn.commit()


def list_review_jobs_for_fallback(hours: int = 24) -> list[dict]:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT * FROM review_jobs
            WHERE status IN ('queued', 'in_review')
              AND datetime(created_at) <= datetime('now', ?)
            ORDER BY id ASC
            """,
            (f"-{hours} hours",),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_review_sent(
    job_id: int,
    *,
    status: str,
    final_text: str,
    coach_notes: str = "",
) -> None:
    sent_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    update_review_job(
        job_id,
        status=status,
        final_text=final_text,
        coach_notes=coach_notes or "",
        pending_coach_action=None,
        sent_at=sent_at,
    )


_MAX_COACH_DELTA_CHARS = 8000


def _parse_eval_tags(raw: str) -> list:
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if item]


def _eval_from_row(row) -> dict:
    item = dict(row)
    item["tags"] = _parse_eval_tags(item.get("tags_json") or "[]")
    return item


def get_latest_review_job_for_thread(
    forum_chat_id: int, message_thread_id: int
) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT * FROM review_jobs
            WHERE forum_chat_id = ?
              AND message_thread_id = ?
              AND status != 'cancelled'
            ORDER BY id DESC
            LIMIT 1
            """,
            (forum_chat_id, message_thread_id),
        ).fetchone()
    return dict(row) if row else None


def get_pending_review_job_for_thread(
    forum_chat_id: int, message_thread_id: int
) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT * FROM review_jobs
            WHERE forum_chat_id = ?
              AND message_thread_id = ?
              AND status != 'cancelled'
              AND pending_coach_action IS NOT NULL
              AND TRIM(pending_coach_action) != ''
            ORDER BY id DESC
            LIMIT 1
            """,
            (forum_chat_id, message_thread_id),
        ).fetchone()
    return dict(row) if row else None


def set_pending_coach_action(job_id: int, action: Optional[str]) -> None:
    job = get_review_job(job_id)
    if not job:
        return
    forum_chat_id = job.get("forum_chat_id")
    thread_id = job.get("message_thread_id")
    with _connect() as conn:
        _init_db(conn)
        if forum_chat_id and thread_id:
            conn.execute(
                """
                UPDATE review_jobs
                SET pending_coach_action = NULL
                WHERE forum_chat_id = ? AND message_thread_id = ?
                """,
                (forum_chat_id, thread_id),
            )
        conn.execute(
            "UPDATE review_jobs SET pending_coach_action = ? WHERE id = ?",
            (action, job_id),
        )
        conn.commit()


def get_coach_evaluation(job_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT * FROM coach_evaluations WHERE job_id = ?",
            (job_id,),
        ).fetchone()
    return _eval_from_row(row) if row else None


def upsert_coach_evaluation(
    job_id: int,
    *,
    player_id: int,
    coach_user_id: int,
    rating: Optional[str] = None,
    tags: Optional[list] = None,
    delta_text: Optional[str] = None,
) -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = get_coach_evaluation(job_id)
    next_rating = (
        rating if rating is not None else (existing["rating"] if existing else "")
    )
    next_tags = tags if tags is not None else (existing["tags"] if existing else [])
    next_delta = (
        delta_text
        if delta_text is not None
        else (existing["delta_text"] if existing else "")
    )
    tags_json = json.dumps(next_tags, ensure_ascii=False)
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO coach_evaluations (
                job_id, player_id, coach_user_id, rating, tags_json,
                delta_text, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                player_id = excluded.player_id,
                coach_user_id = excluded.coach_user_id,
                rating = excluded.rating,
                tags_json = excluded.tags_json,
                delta_text = excluded.delta_text,
                updated_at = excluded.updated_at
            """,
            (
                job_id,
                player_id,
                coach_user_id,
                next_rating or "",
                tags_json,
                next_delta or "",
                existing["created_at"] if existing else now,
                now,
            ),
        )
        conn.commit()
    saved = get_coach_evaluation(job_id)
    assert saved is not None
    return saved


def append_coach_eval_delta(
    job_id: int,
    text: str,
    *,
    player_id: int,
    coach_user_id: int,
) -> Optional[dict]:
    chunk = (text or "").strip()
    if not chunk:
        return get_coach_evaluation(job_id)
    existing = get_coach_evaluation(job_id)
    previous = (existing["delta_text"] if existing else "") or ""
    merged = f"{previous}\n\n{chunk}".strip() if previous else chunk
    if len(merged) > _MAX_COACH_DELTA_CHARS:
        merged = merged[-_MAX_COACH_DELTA_CHARS:]
    return upsert_coach_evaluation(
        job_id,
        player_id=player_id,
        coach_user_id=coach_user_id,
        delta_text=merged,
    )


def save_coach_correction(
    job_id: int,
    text: str,
    *,
    player_id: int,
    coach_user_id: int,
    append: bool = False,
) -> Optional[dict]:
    chunk = (text or "").strip()
    if not chunk:
        return get_coach_evaluation(job_id)
    if append:
        return append_coach_eval_delta(
            job_id,
            chunk,
            player_id=player_id,
            coach_user_id=coach_user_id,
        )
    if len(chunk) > _MAX_COACH_DELTA_CHARS:
        chunk = chunk[-_MAX_COACH_DELTA_CHARS:]
    return upsert_coach_evaluation(
        job_id,
        player_id=player_id,
        coach_user_id=coach_user_id,
        delta_text=chunk,
    )


def get_coach_corrections_for_player(player_id: int, limit: int = 2) -> list[dict]:
    """Последние эталоны тренера для игрока: черновик ИИ + исправленный текст."""
    n = max(1, min(int(limit), 5))
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT
                e.job_id,
                e.delta_text,
                e.updated_at,
                j.draft_text
            FROM coach_evaluations e
            JOIN review_jobs j ON j.id = e.job_id
            WHERE e.player_id = ?
              AND TRIM(e.delta_text) != ''
            ORDER BY e.updated_at DESC, e.job_id DESC
            LIMIT ?
            """,
            (player_id, n),
        ).fetchall()
    return [dict(row) for row in rows]


def get_coach_corrections_global(
    limit: int = 4, exclude_job_ids: Optional[set] = None
) -> list[dict]:
    """Последние эталоны тренера по всем игрокам — дом.стиль штатного тренера."""
    n = max(1, min(int(limit), 8))
    excluded = [int(x) for x in (exclude_job_ids or []) if x is not None]
    with _connect() as conn:
        _init_db(conn)
        if excluded:
            placeholders = ",".join("?" * len(excluded))
            rows = conn.execute(
                f"""
                SELECT
                    e.job_id,
                    e.delta_text,
                    e.updated_at,
                    j.draft_text
                FROM coach_evaluations e
                JOIN review_jobs j ON j.id = e.job_id
                WHERE TRIM(e.delta_text) != ''
                  AND e.job_id NOT IN ({placeholders})
                ORDER BY e.updated_at DESC, e.job_id DESC
                LIMIT ?
                """,
                (*excluded, n),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT
                    e.job_id,
                    e.delta_text,
                    e.updated_at,
                    j.draft_text
                FROM coach_evaluations e
                JOIN review_jobs j ON j.id = e.job_id
                WHERE TRIM(e.delta_text) != ''
                ORDER BY e.updated_at DESC, e.job_id DESC
                LIMIT ?
                """,
                (n,),
            ).fetchall()
    return [dict(row) for row in rows]


def get_coach_approved_drafts(
    limit: int = 3, exclude_job_ids: Optional[set] = None
) -> list[dict]:
    """Черновики AI, которые тренер закрепил кнопкой ОК."""
    n = max(1, min(int(limit), 8))
    excluded = [int(x) for x in (exclude_job_ids or []) if x is not None]
    with _connect() as conn:
        _init_db(conn)
        extra = ""
        params = []
        if excluded:
            extra = f" AND e.job_id NOT IN ({','.join('?' * len(excluded))})"
            params.extend(excluded)
        rows = conn.execute(
            f"""
            SELECT
                e.job_id,
                e.delta_text,
                e.updated_at,
                j.draft_text
            FROM coach_evaluations e
            JOIN review_jobs j ON j.id = e.job_id
            WHERE e.rating = 'ok'
              AND TRIM(COALESCE(e.delta_text, '')) = ''
              AND TRIM(j.draft_text) != ''
              {extra}
            ORDER BY e.updated_at DESC, e.job_id DESC
            LIMIT ?
            """,
            (*params, n),
        ).fetchall()
    return [dict(row) for row in rows]


def get_coach_corrections_for_prompt(
    player_id: Optional[int] = None,
    *,
    player_limit: int = 2,
    global_limit: int = 2,
    approved_limit: int = 2,
) -> list[dict]:
    """Глобальный стиль тренера + персональные правки игрока для system prompt."""
    player_rows = []
    if player_id:
        for row in get_coach_corrections_for_player(int(player_id), limit=player_limit):
            item = dict(row)
            item["scope"] = "player"
            player_rows.append(item)
    seen = {int(row["job_id"]) for row in player_rows if row.get("job_id") is not None}
    global_rows = []
    for row in get_coach_corrections_global(limit=global_limit, exclude_job_ids=seen):
        item = dict(row)
        item["scope"] = "global"
        global_rows.append(item)
        if item.get("job_id") is not None:
            seen.add(int(item["job_id"]))
    approved_rows = []
    for row in get_coach_approved_drafts(limit=approved_limit, exclude_job_ids=seen):
        item = dict(row)
        item["scope"] = "approved"
        approved_rows.append(item)
    return approved_rows + global_rows + player_rows


def get_coach_eval_stats() -> dict:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT rating, COUNT(*) AS n
            FROM coach_evaluations
            WHERE rating != ''
            GROUP BY rating
            """
        ).fetchall()
        rated = {row["rating"]: int(row["n"]) for row in rows}
        with_delta = conn.execute(
            """
            SELECT COUNT(*) FROM coach_evaluations
            WHERE TRIM(delta_text) != ''
            """
        ).fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM coach_evaluations").fetchone()[0]
    return {
        "total": int(total),
        "ok": int(rated.get("ok", 0)),
        "added": int(rated.get("added", 0)),
        "miss": int(rated.get("miss", 0)),
        "with_delta": int(with_delta),
    }


def _trainer_now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def grant_trainer(telegram_user_id: int) -> None:
    """Включает режим тренера и помечает, что инструкцию ещё нужно доставить."""
    now = _trainer_now()
    telegram_user_id = int(telegram_user_id)
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            INSERT INTO trainer_grants
                (telegram_user_id, active, instruction_pending,
                 created_at, updated_at)
            VALUES (?, 1, 1, ?, ?)
            ON CONFLICT(telegram_user_id) DO UPDATE SET
                active = 1,
                instruction_pending = 1,
                updated_at = excluded.updated_at
            """,
            (telegram_user_id, now, now),
        )
        conn.commit()


def revoke_trainer(telegram_user_id: int) -> bool:
    """Снимает режим. Карточки не архивирует. False, если права не было."""
    now = _trainer_now()
    telegram_user_id = int(telegram_user_id)
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT active FROM trainer_grants WHERE telegram_user_id = ?",
            (telegram_user_id,),
        ).fetchone()
        if not row or not int(row["active"]):
            return False
        conn.execute(
            """
            UPDATE trainer_grants
            SET active = 0, instruction_pending = 0, updated_at = ?
            WHERE telegram_user_id = ?
            """,
            (now, telegram_user_id),
        )
        conn.commit()
    return True


def is_trainer(telegram_user_id: int) -> bool:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT active FROM trainer_grants
            WHERE telegram_user_id = ?
            """,
            (int(telegram_user_id),),
        ).fetchone()
    return bool(row and int(row["active"]))


def trainer_instruction_pending(telegram_user_id: int) -> bool:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT instruction_pending FROM trainer_grants
            WHERE telegram_user_id = ? AND active = 1
            """,
            (int(telegram_user_id),),
        ).fetchone()
    return bool(row and int(row["instruction_pending"]))


def mark_trainer_instruction_sent(telegram_user_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE trainer_grants
            SET instruction_pending = 0, updated_at = ?
            WHERE telegram_user_id = ?
            """,
            (_trainer_now(), int(telegram_user_id)),
        )
        conn.commit()


def trainer_label(telegram_user_id: int) -> str:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT first_name, username FROM users WHERE user_id = ?
            """,
            (int(telegram_user_id),),
        ).fetchone()
    if not row:
        return str(int(telegram_user_id))
    first = (row["first_name"] or "").strip()
    if first:
        return first
    username = (row["username"] or "").strip()
    if username:
        return f"@{username}"
    return str(int(telegram_user_id))


def trainer_name_taken(
    trainer_telegram_id: int,
    name: str,
    *,
    except_player_id: Optional[int] = None,
) -> bool:
    target = name.casefold()
    for card in list_trainer_cards(trainer_telegram_id):
        if except_player_id is not None and int(card["player_id"]) == int(
            except_player_id
        ):
            continue
        if (card["name"] or "").casefold() == target:
            return True
    return False


def create_trainer_card(trainer_telegram_id: int, name: str) -> Optional[dict]:
    """Новый player без Telegram. None, если имя уже занято."""
    trainer_telegram_id = int(trainer_telegram_id)
    if trainer_name_taken(trainer_telegram_id, name):
        return None
    now = _trainer_now()
    with _connect() as conn:
        _init_db(conn)
        cur = conn.execute(
            "INSERT INTO players (created_at, display_name) VALUES (?, ?)",
            (now, name),
        )
        player_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO trainer_cards
                (player_id, trainer_telegram_id, name, archived, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (player_id, trainer_telegram_id, name, now),
        )
        conn.execute(
            """
            UPDATE trainer_grants
            SET active_player_id = ?, updated_at = ?
            WHERE telegram_user_id = ?
            """,
            (player_id, now, trainer_telegram_id),
        )
        conn.commit()
    return get_trainer_card_by_player(player_id)


def list_trainer_cards(trainer_telegram_id: int) -> list:
    with _connect() as conn:
        _init_db(conn)
        rows = conn.execute(
            """
            SELECT * FROM trainer_cards
            WHERE trainer_telegram_id = ? AND archived = 0
            ORDER BY name COLLATE NOCASE
            """,
            (int(trainer_telegram_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_trainer_card_by_player(player_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            "SELECT * FROM trainer_cards WHERE player_id = ?",
            (int(player_id),),
        ).fetchone()
    return dict(row) if row else None


def get_active_trainer_card(trainer_telegram_id: int) -> Optional[dict]:
    with _connect() as conn:
        _init_db(conn)
        row = conn.execute(
            """
            SELECT c.*
            FROM trainer_grants g
            JOIN trainer_cards c ON c.player_id = g.active_player_id
            WHERE g.telegram_user_id = ?
              AND g.active = 1
              AND c.archived = 0
            """,
            (int(trainer_telegram_id),),
        ).fetchone()
    return dict(row) if row else None


def set_active_trainer_card(trainer_telegram_id: int, player_id: int) -> bool:
    card = get_trainer_card_by_player(player_id)
    if not card or int(card["archived"]):
        return False
    if int(card["trainer_telegram_id"]) != int(trainer_telegram_id):
        return False
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE trainer_grants
            SET active_player_id = ?, updated_at = ?
            WHERE telegram_user_id = ? AND active = 1
            """,
            (int(player_id), _trainer_now(), int(trainer_telegram_id)),
        )
        conn.commit()
    return get_active_trainer_card(trainer_telegram_id) is not None


def clear_active_trainer_card(trainer_telegram_id: int) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE trainer_grants
            SET active_player_id = NULL, updated_at = ?
            WHERE telegram_user_id = ?
            """,
            (_trainer_now(), int(trainer_telegram_id)),
        )
        conn.commit()


def archive_trainer_card(trainer_telegram_id: int, player_id: int) -> bool:
    card = get_trainer_card_by_player(player_id)
    if not card or int(card["archived"]):
        return False
    if int(card["trainer_telegram_id"]) != int(trainer_telegram_id):
        return False
    now = _trainer_now()
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE trainer_cards SET archived = 1 WHERE player_id = ?
            """,
            (int(player_id),),
        )
        conn.execute(
            """
            UPDATE trainer_grants
            SET active_player_id = NULL, updated_at = ?
            WHERE telegram_user_id = ? AND active_player_id = ?
            """,
            (now, int(trainer_telegram_id), int(player_id)),
        )
        conn.commit()
    return True


def rename_trainer_card(
    trainer_telegram_id: int, player_id: int, name: str
) -> Optional[str]:
    """'ok', 'missing' или 'taken'."""
    card = get_trainer_card_by_player(player_id)
    if (
        not card
        or int(card["archived"])
        or int(card["trainer_telegram_id"]) != int(trainer_telegram_id)
    ):
        return "missing"
    if trainer_name_taken(trainer_telegram_id, name, except_player_id=player_id):
        return "taken"
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            "UPDATE trainer_cards SET name = ? WHERE player_id = ?",
            (name, int(player_id)),
        )
        conn.execute(
            "UPDATE players SET display_name = ? WHERE id = ?",
            (name, int(player_id)),
        )
        conn.commit()
    return "ok"


def update_player_forum_title(user_id: int, forum_chat_id: int, title: str) -> None:
    with _connect() as conn:
        _init_db(conn)
        conn.execute(
            """
            UPDATE player_forum_topics
            SET title = ?
            WHERE user_id = ? AND forum_chat_id = ?
            """,
            (title, int(user_id), int(forum_chat_id)),
        )
        conn.commit()
