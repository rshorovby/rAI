import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.error import Forbidden

import bot
import storage
import survey
from i18n import t


def test_build_survey_keyboard_marks_selected():
    kb = survey.build_survey_keyboard(
        "ru", survey.SURVEY_TYPE_NO_VIDEO, {"record", "forgot"}
    )
    labels = [row[0].text for row in kb.inline_keyboard[:-1]]
    assert any("✅" in label and "корте" in label for label in labels)
    assert kb.inline_keyboard[-1][0].callback_data == "sv:done"


def test_build_onboarding_survey_keyboard():
    kb = survey.build_survey_keyboard("ru", survey.SURVEY_TYPE_NO_ONBOARDING, set())
    assert "долго" in kb.inline_keyboard[0][0].text.lower()


def test_is_coach_survey_command():
    assert survey.is_coach_survey_command("/опрос")
    assert survey.is_coach_survey_command("опрос")
    assert not survey.is_coach_survey_command("Привет")


def test_format_selected_summary_no_video():
    text = survey.format_selected_summary(
        "ru", survey.SURVEY_TYPE_NO_VIDEO, ["tech", "forgot"], "нет корта"
    )
    assert "Технические" in text
    assert "нет корта" in text


def test_format_selected_summary_no_onboarding():
    text = survey.format_selected_summary(
        "ru", survey.SURVEY_TYPE_NO_ONBOARDING, ["long", "privacy"]
    )
    assert "долго" in text.lower()
    assert "личной" in text.lower()


def test_survey_state_helpers():
    session = {}
    assert not survey.is_survey_active(session)
    survey.set_survey_state(
        session,
        {
            "type": survey.SURVEY_TYPE_NO_ONBOARDING,
            "step": survey.STEP_OTHER_TEXT,
        },
    )
    assert survey.is_survey_active(session)
    assert survey.is_survey_other_pending(session)


def test_i18n_survey_intros():
    assert "видео" in t("ru", "survey_no_video_intro").lower()
    assert "start" in t("ru", "survey_no_onboarding_intro").lower()
    assert "1/3" in t("ru", "survey_fb_intro")
    assert "1/3" in t("en", "survey_fb_intro")


def test_toggle_feedback_sub_free_only_exclusive():
    sel = survey.toggle_feedback_sub(set(), "more_analyses")
    sel = survey.toggle_feedback_sub(sel, "coach_review")
    assert sel == {"more_analyses", "coach_review"}

    sel = survey.toggle_feedback_sub(sel, survey.FEEDBACK_FREE_ONLY_KEY)
    assert sel == {survey.FEEDBACK_FREE_ONLY_KEY}

    sel = survey.toggle_feedback_sub(sel, "deep_analysis")
    assert sel == {"deep_analysis"}


def test_encode_decode_feedback_selected():
    encoded = survey.encode_feedback_selected(
        "great", ["coach_review", "more_analyses"]
    )
    assert encoded == ["rating:great", "sub:more_analyses", "sub:coach_review"]
    rating, subs = survey.decode_feedback_selected(encoded)
    assert rating == "great"
    assert subs == ["more_analyses", "coach_review"]


def test_feedback_keyboards_and_summary():
    rating_kb = survey.build_survey_keyboard("ru", survey.SURVEY_TYPE_FEEDBACK, set())
    assert [r[0].callback_data for r in rating_kb.inline_keyboard] == [
        "sv:r:great",
        "sv:r:ok",
        "sv:r:bad",
    ]
    sub_kb = survey.build_feedback_sub_keyboard("ru", {"coach_review"})
    assert "✅" in sub_kb.inline_keyboard[1][0].text
    assert sub_kb.inline_keyboard[-1][0].callback_data == "sv:done"

    open_kb = survey.build_feedback_open_keyboard("ru")
    assert open_kb.inline_keyboard[0][0].callback_data == "sv:skip"

    summary = survey.format_selected_summary(
        "ru",
        survey.SURVEY_TYPE_FEEDBACK,
        ["rating:ok", "sub:coach_review"],
        "Хочется замедление видео",
    )
    assert "Нормально" in summary
    assert "тренера" in summary
    assert "Хочется замедление видео" in summary


def _make_user(user_id: int, username: str = "player", first_name: str = "Иван"):
    user = MagicMock()
    user.id = user_id
    user.username = username
    user.first_name = first_name
    user.last_name = None
    user.language_code = "ru"
    return user


def _make_context(admin_ids=(1,), forum_chat_id=None):
    context = MagicMock()
    context.user_data = {}
    context.args = []
    settings = MagicMock()
    settings.coach_forum_chat_id = forum_chat_id
    context.application.bot_data = {
        "admin_user_ids": admin_ids,
        "settings": settings if forum_chat_id else None,
    }
    sent_msg = MagicMock()
    sent_msg.message_id = 100
    sent_msg.chat_id = 7
    context.bot.send_message = AsyncMock(return_value=sent_msg)
    context.bot.copy_message = AsyncMock()
    context.bot.edit_message_reply_markup = AsyncMock()
    return context


def _make_message(
    user_id: int,
    *,
    text=None,
    voice=None,
    audio=None,
    caption=None,
    message_id: int = 55,
    username: str = "player",
    first_name: str = "Иван",
):
    user = _make_user(user_id, username=username, first_name=first_name)
    msg = MagicMock()
    msg.message_id = message_id
    msg.text = text
    msg.caption = caption
    msg.from_user = user
    msg.chat.id = user_id
    msg.chat.type = "private"
    msg.chat_id = user_id
    msg.voice = voice
    msg.audio = audio
    msg.entities = ()
    msg.message_thread_id = None
    msg.reply_text = AsyncMock()
    return msg


def _make_text_update(user_id: int, text: str, username: str = "player"):
    msg = _make_message(user_id, text=text, username=username)
    update = MagicMock()
    update.effective_user = msg.from_user
    update.message = msg
    update.callback_query = None
    return update


def _make_voice_update(user_id: int, *, message_id: int = 77, caption=None):
    voice = MagicMock()
    voice.file_id = "voice-file-id"
    msg = _make_message(user_id, voice=voice, caption=caption, message_id=message_id)
    update = MagicMock()
    update.effective_user = msg.from_user
    update.message = msg
    update.callback_query = None
    return update


def _make_callback_update(user_id: int, data: str, username: str = "player"):
    user = _make_user(user_id, username=username)
    update = MagicMock()
    update.effective_user = user
    query = MagicMock()
    query.data = data
    query.from_user = user
    query.answer = AsyncMock()
    edited = MagicMock()
    edited.message_id = 100
    edited.chat_id = user_id
    query.edit_message_text = AsyncMock(return_value=edited)
    query.edit_message_reply_markup = AsyncMock()
    query.message.chat_id = user_id
    query.message.reply_text = AsyncMock()
    update.callback_query = query
    update.message = None
    return update


def test_list_feedback_survey_targets_filters_active_and_already_sent(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb.db"):
        storage.upsert_user(7, "active1", "Active1", None, "ru")
        storage.upsert_user(8, "inactive", "Inactive", None, "en")
        storage.upsert_user(9, "already", "Already", None, "ru")
        storage.get_or_create_apple_player("apple-only")
        storage.save_session(7, "report", "ru")
        storage.save_session(9, "report", "ru")
        storage.log_event(9, "survey_sent", "product_feedback:admin_active")

        active = storage.list_feedback_survey_targets(active_only=True)
        assert [t_["chat_id"] for t_ in active] == [7]

        all_targets = storage.list_feedback_survey_targets(active_only=False)
        assert [t_["chat_id"] for t_ in all_targets] == [7, 8]


def test_feedback_survey_full_flow_with_text_and_existing_memory_session(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb_flow.db"):
        storage.upsert_user(7, "ivan", "Иван", None, "ru")
        admin_ctx = _make_context(admin_ids=(1,))
        sent_msg = MagicMock()
        sent_msg.message_id = 100
        sent_msg.chat_id = 7
        admin_ctx.bot.send_message = AsyncMock(return_value=sent_msg)

        # Отправляем опрос игроку 7 (от админа)
        outcome = asyncio.run(
            bot._send_survey_outcome(
                admin_ctx.bot,
                7,
                "ru",
                survey.SURVEY_TYPE_FEEDBACK,
                source="admin_single",
                chat_id=7,
            )
        )
        assert outcome == "sent"

        # У игрока уже была старая in-memory сессия без ключа survey
        player_ctx = _make_context(admin_ids=(1,))
        player_ctx.user_data[bot.SESSION_KEY] = {"analysis": "old", "history": []}

        # Шаг 1: оценка
        cb1 = _make_callback_update(7, "sv:r:great", username="ivan")
        asyncio.run(bot.handle_survey(cb1, player_ctx))
        assert "2/3" in cb1.callback_query.edit_message_text.await_args.kwargs["text"]

        # Шаг 2: выбор опций подписки + Далее
        cb2 = _make_callback_update(7, "sv:t:coach_review", username="ivan")
        asyncio.run(bot.handle_survey(cb2, player_ctx))
        cb3 = _make_callback_update(7, "sv:t:more_analyses", username="ivan")
        asyncio.run(bot.handle_survey(cb3, player_ctx))
        cb_done = _make_callback_update(7, "sv:done", username="ivan")
        asyncio.run(bot.handle_survey(cb_done, player_ctx))
        assert (
            "3/3" in cb_done.callback_query.edit_message_text.await_args.kwargs["text"]
        )

        # Шаг 3: текстовый комментарий
        txt = _make_text_update(
            7, "Очень удобный разбор, хочу сравнение ударов", "ivan"
        )
        asyncio.run(bot.handle_text(txt, player_ctx))

        # Ответ сохранён в БД, админу отправлена карточка, игроку — спасибо
        stats = storage.get_feedback_survey_stats()
        assert stats["sent_count"] == 1
        assert stats["completed_count"] == 1
        assert stats["ratings"] == {"great": 1}
        assert stats["subs"] == {"coach_review": 1, "more_analyses": 1}
        assert len(stats["recent_comments"]) == 1
        assert "сравнение ударов" in stats["recent_comments"][0]["text"]

        send_calls = player_ctx.bot.send_message.await_args_list
        admin_msgs = [c.kwargs["text"] for c in send_calls if c.kwargs["chat_id"] == 1]
        player_msgs = [c.kwargs["text"] for c in send_calls if c.kwargs["chat_id"] == 7]
        assert any("сравнение ударов" in m for m in admin_msgs)
        assert any("Спасибо" in m for m in player_msgs)
        assert not survey.is_survey_active(player_ctx.user_data[bot.SESSION_KEY])


def test_feedback_survey_voice_forwards_to_admin_and_cabinet(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb_voice.db"):
        storage.upsert_user(7, "ivan", "Иван", None, "ru")
        ctx = _make_context(admin_ids=(1,), forum_chat_id=-100999)
        session = {
            "analysis": None,
            "history": [],
            survey.SURVEY_STATE_KEY: {
                "type": survey.SURVEY_TYPE_FEEDBACK,
                "step": survey.STEP_FEEDBACK_OPEN,
                "rating": "ok",
                "selected": ["deep_analysis"],
                "source": "admin_single",
                "chat_id": 7,
                "message_id": 100,
            },
        }
        storage.save_active_session(7, session)

        with (
            patch("cabinet.notify", new=AsyncMock(return_value=True)) as mock_notify,
            patch(
                "cabinet.copy_message_to_topic", new=AsyncMock(return_value=True)
            ) as mock_topic_copy,
        ):
            upd = _make_voice_update(7, message_id=77)
            asyncio.run(bot.handle_voice_or_audio(upd, ctx))

        assert mock_notify.await_count == 1
        assert mock_topic_copy.await_count == 1
        assert mock_topic_copy.await_args.args[4] == 77
        ctx.bot.copy_message.assert_awaited_once_with(
            chat_id=1, from_chat_id=7, message_id=77
        )
        stats = storage.get_feedback_survey_stats()
        assert stats["completed_count"] == 1
        assert "Голосовое" in stats["recent_comments"][0]["text"]


def test_feedback_survey_skip_completes_without_comment(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb_skip.db"):
        storage.upsert_user(7, "ivan", "Иван", None, "ru")
        ctx = _make_context(admin_ids=(1,))
        storage.save_active_session(
            7,
            {
                survey.SURVEY_STATE_KEY: {
                    "type": survey.SURVEY_TYPE_FEEDBACK,
                    "step": survey.STEP_FEEDBACK_OPEN,
                    "rating": "bad",
                    "selected": ["free_only"],
                    "source": "admin_all",
                    "chat_id": 7,
                    "message_id": 100,
                }
            },
        )
        cb = _make_callback_update(7, "sv:skip")
        asyncio.run(bot.handle_survey(cb, ctx))
        stats = storage.get_feedback_survey_stats()
        assert stats["completed_count"] == 1
        assert stats["ratings"] == {"bad": 1}
        assert stats["subs"] == {"free_only": 1}
        assert stats["recent_comments"] == []


def test_voice_outside_survey_returns_unsupported(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb_unsup.db"):
        storage.upsert_user(7, "ivan", "Иван", None, "ru")
        ctx = _make_context(admin_ids=(1,))
        upd = _make_voice_update(7)
        asyncio.run(bot.handle_voice_or_audio(upd, ctx))
        reply = upd.message.reply_text.await_args.args[0]
        assert reply == t("ru", "unsupported")


def test_admin_feedback_survey_commands_and_rollout(tmp_path):
    with patch.object(storage, "DB_PATH", tmp_path / "fb_admin.db"):
        storage.upsert_user(1, "admin", "Admin", None, "ru")
        storage.upsert_user(7, "u7", "User7", None, "ru")
        storage.upsert_user(8, "u8", "User8", None, "en")
        storage.save_session(7, "r1", "ru")

        # Не-админ не может запускать команду
        non_admin_ctx = _make_context(admin_ids=(1,))
        non_admin_ctx.args = ["all"]
        denied_upd = _make_text_update(7, "/feedback_survey all")
        asyncio.run(bot.feedback_survey_command(denied_upd, non_admin_ctx))
        assert "администратора" in denied_upd.message.reply_text.await_args.args[0]

        # Точечная отправка одному юзеру (id 7)
        admin_ctx = _make_context(admin_ids=(1,))
        admin_ctx.args = ["7"]
        cmd_single = _make_text_update(1, "/feedback_survey 7", username="admin")
        asyncio.run(bot.feedback_survey_command(cmd_single, admin_ctx))
        prompt = cmd_single.message.reply_text.await_args.args[0]
        assert "User7, id 7" in prompt

        cb_send = _make_callback_update(1, "fs:send", username="admin")
        asyncio.run(bot.handle_feedback_survey_callback(cb_send, admin_ctx))
        report = cb_send.callback_query.edit_message_text.await_args.args[0]
        assert "Отправлено: 1" in report

        # Теперь при /feedback_survey all юзер 7 уже исключён, остаются 1 и 8
        admin_ctx.args = ["all"]
        cmd_all = _make_text_update(1, "/feedback_survey all", username="admin")
        asyncio.run(bot.feedback_survey_command(cmd_all, admin_ctx))
        prompt_all = cmd_all.message.reply_text.await_args.args[0]
        assert "Новых получателей: 2" in prompt_all

        def send_side_effect(**kwargs):
            if kwargs["chat_id"] == 8:
                raise Forbidden("blocked")
            m = MagicMock()
            m.message_id = 200
            m.chat_id = kwargs["chat_id"]
            return m

        admin_ctx.bot.send_message = AsyncMock(side_effect=send_side_effect)
        cb_all = _make_callback_update(1, "fs:send", username="admin")

        async def _run_all():
            with patch("bot.asyncio.sleep", new=AsyncMock()):
                await bot.handle_feedback_survey_callback(cb_all, admin_ctx)

        asyncio.run(_run_all())
        report_all = cb_all.callback_query.edit_message_text.await_args.args[0]
        assert "Отправлено: 1" in report_all
        assert "Заблокировали бота: 1" in report_all

        # /feedback_survey stats
        admin_ctx.args = ["stats"]
        cmd_stats = _make_text_update(1, "/feedback_survey stats", username="admin")
        asyncio.run(bot.feedback_survey_command(cmd_stats, admin_ctx))
        stats_text = cmd_stats.message.reply_text.await_args.args[0]
        assert "Отправлено: 2" in stats_text
