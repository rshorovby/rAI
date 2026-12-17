"""Опросы с multi-select inline-кнопками."""

from __future__ import annotations

from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from i18n import t

SURVEY_TYPE_NO_VIDEO = "no_video"
SURVEY_TYPE_NO_ONBOARDING = "no_onboarding"
SURVEY_TYPE_FEEDBACK = "product_feedback"
SURVEY_STATE_KEY = "survey"
STEP_SELECT = "select"
STEP_OTHER_TEXT = "other_text"
STEP_RATING = "rating"
STEP_SUBSCRIPTION = "sub"
STEP_FEEDBACK_OPEN = "open"

NO_VIDEO_OPTION_KEYS = (
    "record",
    "tech",
    "forgot",
    "doubt",
    "howto",
    "shy",
    "other",
)

NO_ONBOARDING_OPTION_KEYS = (
    "long",
    "unclear",
    "forgot",
    "doubt",
    "tech",
    "privacy",
    "other",
)

FEEDBACK_RATING_KEYS = (
    "great",
    "ok",
    "bad",
)

FEEDBACK_SUB_KEYS = (
    "more_analyses",
    "coach_review",
    "deep_analysis",
    "plan_progress",
    "free_only",
)
FEEDBACK_FREE_ONLY_KEY = "free_only"

COACH_SURVEY_COMMANDS = frozenset(
    {
        "/survey",
        "/опрос",
        "опрос",
        "survey",
    }
)


def is_feedback_survey(survey_type: str) -> bool:
    return survey_type == SURVEY_TYPE_FEEDBACK


def initial_step_for(survey_type: str) -> str:
    if is_feedback_survey(survey_type):
        return STEP_RATING
    return STEP_SELECT


def option_keys_for(survey_type: str) -> tuple[str, ...]:
    if survey_type == SURVEY_TYPE_NO_ONBOARDING:
        return NO_ONBOARDING_OPTION_KEYS
    if is_feedback_survey(survey_type):
        return FEEDBACK_SUB_KEYS
    return NO_VIDEO_OPTION_KEYS


def intro_key_for(survey_type: str) -> str:
    if survey_type == SURVEY_TYPE_NO_ONBOARDING:
        return "survey_no_onboarding_intro"
    if is_feedback_survey(survey_type):
        return "survey_fb_intro"
    return "survey_no_video_intro"


def thanks_key_for(survey_type: str) -> str:
    if survey_type == SURVEY_TYPE_NO_ONBOARDING:
        return "survey_no_onboarding_thanks"
    if is_feedback_survey(survey_type):
        return "survey_fb_thanks"
    return "survey_thanks"


def option_label(lang: str, survey_type: str, key: str) -> str:
    if survey_type == SURVEY_TYPE_NO_ONBOARDING:
        return t(lang, f"survey_ob_opt_{key}")
    if is_feedback_survey(survey_type):
        return t(lang, f"survey_fb_sub_{key}")
    return t(lang, f"survey_opt_{key}")


def feedback_rating_label(lang: str, key: str) -> str:
    return t(lang, f"survey_fb_rating_{key}")


def is_coach_survey_command(text: str) -> bool:
    normalized = (text or "").strip().lower()
    if not normalized:
        return False
    first = normalized.split()[0]
    return first in COACH_SURVEY_COMMANDS


def build_survey_keyboard(
    lang: str, survey_type: str, selected: set[str]
) -> InlineKeyboardMarkup:
    if is_feedback_survey(survey_type):
        return build_feedback_rating_keyboard(lang)
    rows: list[list[InlineKeyboardButton]] = []
    for key in option_keys_for(survey_type):
        mark = "✅ " if key in selected else ""
        rows.append(
            [
                InlineKeyboardButton(
                    f"{mark}{option_label(lang, survey_type, key)}",
                    callback_data=f"sv:t:{key}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                t(lang, "survey_btn_done"),
                callback_data="sv:done",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def build_feedback_rating_keyboard(lang: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                feedback_rating_label(lang, key),
                callback_data=f"sv:r:{key}",
            )
        ]
        for key in FEEDBACK_RATING_KEYS
    ]
    return InlineKeyboardMarkup(rows)


def build_feedback_sub_keyboard(lang: str, selected: set[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for key in FEEDBACK_SUB_KEYS:
        mark = "✅ " if key in selected else ""
        rows.append(
            [
                InlineKeyboardButton(
                    f"{mark}{option_label(lang, SURVEY_TYPE_FEEDBACK, key)}",
                    callback_data=f"sv:t:{key}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                t(lang, "survey_fb_btn_next"),
                callback_data="sv:done",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def build_feedback_open_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    t(lang, "survey_fb_btn_skip"),
                    callback_data="sv:skip",
                )
            ]
        ]
    )


def toggle_feedback_sub(selected: set[str], key: str) -> set[str]:
    updated = set(selected)
    if key in updated:
        updated.discard(key)
        return updated
    if key == FEEDBACK_FREE_ONLY_KEY:
        return {FEEDBACK_FREE_ONLY_KEY}
    updated.discard(FEEDBACK_FREE_ONLY_KEY)
    updated.add(key)
    return updated


def encode_feedback_selected(rating: str, sub_keys: list[str]) -> list[str]:
    encoded: list[str] = []
    if rating:
        encoded.append(f"rating:{rating}")
    for key in FEEDBACK_SUB_KEYS:
        if key in sub_keys:
            encoded.append(f"sub:{key}")
    return encoded


def decode_feedback_selected(selected: list[str]) -> tuple[str, list[str]]:
    rating = ""
    subs: list[str] = []
    for item in selected:
        if item.startswith("rating:"):
            rating = item.removeprefix("rating:")
        elif item.startswith("sub:"):
            subs.append(item.removeprefix("sub:"))
    return rating, subs


def format_selected_summary(
    lang: str, survey_type: str, selected: list[str], other_text: str = ""
) -> str:
    if is_feedback_survey(survey_type):
        rating, subs = decode_feedback_selected(selected)
        return format_feedback_summary(lang, rating, subs, other_text)
    lines = [
        option_label(lang, survey_type, key)
        for key in option_keys_for(survey_type)
        if key in selected
    ]
    if other_text.strip():
        lines.append(
            f"{option_label(lang, survey_type, 'other')}: {other_text.strip()}"
        )
    return "\n".join(f"• {line}" for line in lines)


def format_feedback_summary(
    lang: str,
    rating: str,
    sub_keys: list[str],
    comment: str = "",
    *,
    has_voice: bool = False,
) -> str:
    lines: list[str] = []
    if rating in FEEDBACK_RATING_KEYS:
        lines.append(f"Оценка: {feedback_rating_label(lang, rating)}")
    sub_labels = [
        option_label(lang, SURVEY_TYPE_FEEDBACK, key)
        for key in FEEDBACK_SUB_KEYS
        if key in sub_keys
    ]
    if sub_labels:
        lines.append("Подписка:")
        lines.extend(f"• {label}" for label in sub_labels)
    cleaned = (comment or "").strip()
    if cleaned:
        lines.append(f"Комментарий:\n{cleaned}")
    elif has_voice:
        lines.append("Комментарий: 🎙 голосовое сообщение")
    return "\n".join(lines)


def format_feedback_stats(stats: dict, lang: str = "ru") -> str:
    sent = int(stats.get("sent_count") or 0)
    completed = int(stats.get("completed_count") or 0)
    rate = f" ({round(completed * 100 / sent)}%)" if sent else ""
    lines = [
        "📊 Опрос обратной связи",
        f"Отправлено: {sent}",
        f"Ответили: {completed}{rate}",
    ]
    ratings = stats.get("ratings") or {}
    if completed:
        lines.append("")
        lines.append("Оценка приложения:")
        for key in FEEDBACK_RATING_KEYS:
            cnt = int(ratings.get(key) or 0)
            lines.append(f"• {feedback_rating_label(lang, key)} — {cnt}")
        subs = stats.get("subs") or {}
        lines.append("")
        lines.append("Интерес к подписке:")
        for key in FEEDBACK_SUB_KEYS:
            cnt = int(subs.get(key) or 0)
            label = option_label(lang, SURVEY_TYPE_FEEDBACK, key)
            lines.append(f"• {label} — {cnt}")
        comments = stats.get("recent_comments") or []
        if comments:
            lines.append("")
            lines.append("Последние комментарии:")
            for item in comments:
                who = item.get("label") or f"id {item.get('user_id')}"
                text = (item.get("text") or "").strip()
                if len(text) > 160:
                    text = text[:159] + "…"
                lines.append(f"• {who}: {text}")
    return "\n".join(lines)


def get_survey_state(session: dict) -> Optional[dict]:
    state = session.get(SURVEY_STATE_KEY)
    return state if isinstance(state, dict) else None


def set_survey_state(session: dict, state: Optional[dict]) -> None:
    if state:
        session[SURVEY_STATE_KEY] = state
    else:
        session.pop(SURVEY_STATE_KEY, None)


def is_survey_active(session: dict) -> bool:
    state = get_survey_state(session)
    return bool(state and state.get("type"))


def is_survey_other_pending(session: dict) -> bool:
    state = get_survey_state(session)
    return bool(state and state.get("type") and state.get("step") == STEP_OTHER_TEXT)


def is_survey_open_pending(session: dict) -> bool:
    state = get_survey_state(session)
    return bool(
        state
        and is_feedback_survey(state.get("type") or "")
        and state.get("step") == STEP_FEEDBACK_OPEN
    )


def is_survey_text_pending(session: dict) -> bool:
    return is_survey_other_pending(session) or is_survey_open_pending(session)
