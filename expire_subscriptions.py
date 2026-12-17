#!/usr/bin/env python3
"""Истечение Pro-подписок и напоминания за 3 дня до конца."""

import asyncio
import logging

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup

import billing
import identity
import storage
from analytics import EVENT_SUBSCRIPTION_EXPIRED
from config import load_settings
from i18n import normalize_language_code, t

logger = logging.getLogger(__name__)


def _ui_lang(language_code: str) -> str:
    return "ru" if normalize_language_code(language_code or "") == "ru" else "en"


def _renew_keyboard(lang: str, plan: str) -> InlineKeyboardMarkup:
    sku = billing.renewal_sku(plan)
    label_key = (
        "btn_buy_coach_pro" if sku == billing.SKU_COACH_PRO else "btn_buy_ai_pro"
    )
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t(lang, label_key), callback_data=f"pay:{sku}")]]
    )


async def run() -> tuple[int, int]:
    if not billing.MONETIZATION_ENABLED:
        logger.info("Монетизация выключена — напоминания о Pro пропущены")
        return 0, 0
    settings = load_settings()
    bot = Bot(settings.telegram_token)
    reminded = 0
    for row in billing.subscriptions_needing_reminder(3):
        player_id = int(row["user_id"])
        chat_id = identity.telegram_id_for(player_id)
        if chat_id is None:
            logger.warning(
                "expire reminder: нет telegram identity player_id=%s", player_id
            )
            continue
        with storage._connect() as conn:
            storage._init_db(conn)
            u = conn.execute(
                "SELECT language_code FROM users WHERE user_id = ?", (player_id,)
            ).fetchone()
        lang = _ui_lang((u["language_code"] if u else None) or "")
        keyboard = _renew_keyboard(lang, row.get("plan") or "")
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=t(lang, "subscription_expiring", expires=row.get("expires_at")),
                parse_mode="Markdown",
                reply_markup=keyboard,
            )
            billing.mark_subscription_reminded(player_id)
            reminded += 1
        except Exception:
            logger.exception("Не удалось напомнить о подписке user_id=%s", player_id)

    expired_rows = billing.expire_subscriptions()
    for row in expired_rows:
        player_id = int(row["user_id"])
        storage.log_event(player_id, EVENT_SUBSCRIPTION_EXPIRED)
        chat_id = identity.telegram_id_for(player_id)
        if chat_id is None:
            logger.warning("expire: нет telegram identity player_id=%s", player_id)
            continue
        with storage._connect() as conn:
            storage._init_db(conn)
            u = conn.execute(
                "SELECT language_code FROM users WHERE user_id = ?", (player_id,)
            ).fetchone()
        lang = _ui_lang((u["language_code"] if u else None) or "")
        keyboard = _renew_keyboard(lang, row.get("plan") or "")
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=t(lang, "subscription_expired"),
                parse_mode="Markdown",
                reply_markup=keyboard,
            )
        except Exception:
            logger.exception("Не удалось уведомить об истечении user_id=%s", player_id)
    return reminded, len(expired_rows)


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s — %(name)s — %(levelname)s — %(message)s",
        level=logging.INFO,
    )
    reminded, expired = asyncio.run(run())
    print(f"Напоминаний: {reminded}, истекло: {expired}")


if __name__ == "__main__":
    main()
