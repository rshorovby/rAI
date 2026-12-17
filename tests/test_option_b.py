"""Option B: free / ai_pro / coach_pro / coach_one, только при MONETIZATION_ENABLED."""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.testclient import TestClient

import billing
import expire_subscriptions
import http_api
import identity
import remind
import review
import storage
from bot import (
    focus_command,
    handle_pay_callback,
    handle_precheckout,
    handle_successful_payment,
    post_ios_review_to_forum,
    progress_command,
)
from config import Settings
from i18n import t

OFFER_RU = (
    "Тренер посмотрел твоё первое видео и оставил комментарий — надеемся, он помог.\n\n"
    "Дальше можно продолжать так:\n\n"
    "🎾 AI Pro — 300 Stars в месяц\n"
    "До 30 AI-разборов, «копнуть глубже» по каждому замечанию, вопросы по разбору, "
    "фокус недели, прогресс и полная история.\n\n"
    "🏆 Pro + Тренер — 850 Stars в месяц\n"
    "Всё из AI Pro и 4 разбора с комментариями тренера каждый месяц.\n\n"
    "Бесплатно остаётся 2 AI-разбора в месяц. Выбирай, когда будешь готов."
)
PAYWALL_COACH_RU = (
    "Это видео разобрал AI — разбор уже у тебя выше.\n\n"
    "Комментарии тренера к следующим видео входят в Pro + Тренер: "
    "850 Stars в месяц, 4 разбора с тренером, плюс всё из AI Pro.\n\n"
    "Если подписка пока не нужна, можно заказать один разбор тренера за 250 Stars."
)
PAYWALL_DEEP_RU = (
    "«Копнуть глубже», вопросы по разбору, фокус недели и прогресс входят в "
    "AI Pro — 300 Stars в месяц.\n\n"
    "В AI Pro также до 30 AI-разборов в месяц и полная история. Если хочешь ещё "
    "и комментарии тренера, есть Pro + Тренер за 850 Stars в месяц."
)
PAYWALL_TEXT_RU = (
    "Бесплатные разборы в этом месяце закончились: использовано {used} из {limit}. "
    "Новые бесплатные разборы откроются {reset}.\n\n"
    "🎾 AI Pro — 300 Stars в месяц: до 30 AI-разборов, «копнуть глубже», "
    "фокус недели, прогресс и полная история.\n"
    "🏆 Pro + Тренер — 850 Stars в месяц: всё из AI Pro и 4 разбора "
    "с комментариями тренера."
)


def _tmp_db(tmp_path: Path):
    return patch.object(storage, "DB_PATH", tmp_path / "t.db")


def _on():
    return patch.object(billing, "MONETIZATION_ENABLED", True)


def _off():
    return patch.object(billing, "MONETIZATION_ENABLED", False)


def _sessions(user_id: int, n: int, stamp: str = None) -> None:
    for i in range(n):
        storage.save_session(user_id, f"## Краткое резюме\nсессия {i}\n")
    if stamp:
        with storage._connect() as conn:
            storage._init_db(conn)
            conn.execute(
                "UPDATE player_sessions SET created_at = ? WHERE user_id = ?",
                (stamp, user_id),
            )
            conn.commit()


def _history_job(user_id: int, text: str) -> int:
    job_id = storage.create_review_job(user_id, video_file_id="v-" + text)
    storage.mark_review_sent(job_id, status="ai_sent", final_text=text)
    return job_id


def _client():
    return TestClient(http_api.create_app(verify_apple=lambda token: token))


def _auth(client: TestClient, subject: str):
    res = client.post("/v1/auth/apple", json={"identity_token": subject})
    assert res.status_code == 200
    token = res.json()["token"]
    return res.json()["player_id"], {"Authorization": "Bearer " + token}


def test_russian_paywall_copy():
    assert t("ru", "offer_after_first_coach") == OFFER_RU
    assert t("ru", "paywall_coach") == PAYWALL_COACH_RU
    assert t("ru", "paywall_deep") == PAYWALL_DEEP_RU
    assert t("ru", "paywall_text") == PAYWALL_TEXT_RU
    assert t("ru", "btn_buy_ai_pro") == "🎾 AI Pro — 300 Stars"
    assert t("ru", "btn_buy_coach_pro") == "🏆 Pro + Тренер — 850 Stars"
    assert t("ru", "btn_buy_coach_one") == "Разобрать с тренером — 250 Stars"
    for key in (
        "offer_after_first_coach",
        "paywall_coach",
        "paywall_deep",
        "paywall_text",
        "btn_buy_ai_pro",
        "btn_buy_coach_pro",
        "btn_buy_coach_one",
        "coach_credit_added",
        "beta_gift_granted",
        "history_pro_note",
    ):
        assert t("en", key)


def test_monetization_off_stays_open(tmp_path):
    with _tmp_db(tmp_path), _off():
        for _ in range(5):
            storage.save_session(1, "## Краткое резюме\nx\n")
        plan = billing.get_plan(1)
        assert plan.monetization_enabled is False
        assert plan.deep_enabled is True
        assert plan.history_limit is None
        assert billing.has_quota(1)
        assert billing.peek_coach_review(1) == "open"
        assert billing.deep_enabled(1)
        text = storage.format_history_for_user(1, "ru", plan.history_limit)
        assert text is not None
        assert "AI Pro" not in text


def test_first_analysis_is_not_counted_then_two_then_block(tmp_path):
    """Видео 1 — подарок и не ест 2/мес. Видео 2 и 3 — учтённые. Видео 4 — блок."""
    with _tmp_db(tmp_path), _on():
        _sessions(4, 1)
        plan = billing.get_plan(4)
        assert plan.analyses_used == 0
        assert plan.analyses_left == 2
        assert billing.has_quota(4)
        assert billing.peek_coach_review(4) == "first"

        _sessions(4, 1)
        plan = billing.get_plan(4)
        assert plan.analyses_used == 1
        assert plan.analyses_left == 1
        assert billing.peek_coach_review(4) is None

        _sessions(4, 1)
        plan = billing.get_plan(4)
        assert plan.analyses_used == 2
        assert plan.analyses_left == 0
        assert not billing.has_quota(4)


def test_free_gates_and_history_note(tmp_path):
    with _tmp_db(tmp_path), _on():
        assert billing.deep_enabled(8) is False
        assert billing.get_plan(8).history_limit == 3
        for i in range(5):
            storage.save_session(8, f"## Краткое резюме\nномер {i}\n")
        text = storage.format_history_for_user(8, "ru", 3)
        assert "номер 0" not in text
        assert "номер 4" in text
        assert "Полная история разборов — в AI Pro." in text


def test_paid_tiers_legacy_pro_and_credits(tmp_path):
    with _tmp_db(tmp_path), _on():
        billing.grant_pro(10, payment_id="ai-1", plan=billing.PLAN_AI_PRO, amount=300)
        ai = billing.get_plan(10)
        assert ai.tier == billing.PLAN_AI_PRO
        assert ai.analyses_limit == 30
        assert ai.deep_enabled is True
        assert ai.history_limit is None
        assert ai.coach_reviews_left == 0
        assert ai.max_video_seconds == 20
        _sessions(10, 2)
        assert billing.get_plan(10).analyses_used == 2

        billing.grant_pro(11, payment_id="c-1", plan=billing.PLAN_COACH_PRO, amount=850)
        coach = billing.get_plan(11)
        assert coach.tier == billing.PLAN_COACH_PRO
        assert coach.coach_reviews_left == 4
        assert coach.analyses_limit == 30
        with storage._connect() as conn:
            storage._init_db(conn)
            conn.execute(
                "UPDATE subscriptions SET coach_reviews_used = 3 WHERE user_id = 11"
            )
            conn.commit()
        billing.grant_pro(11, payment_id="c-1", plan=billing.PLAN_COACH_PRO)
        assert billing.get_plan(11).coach_reviews_used == 3
        billing.grant_pro(11, payment_id="c-2", plan=billing.PLAN_COACH_PRO)
        assert billing.get_plan(11).coach_reviews_used == 0

        future = (datetime.now() + timedelta(days=20)).strftime("%Y-%m-%d %H:%M:%S")
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with storage._connect() as conn:
            storage._init_db(conn)
            conn.execute(
                """
                INSERT INTO subscriptions
                    (user_id, plan, status, started_at, expires_at, provider)
                VALUES (12, 'pro', 'active', ?, ?, 'stars')
                """,
                (started, future),
            )
            conn.commit()
        legacy = billing.get_plan(12)
        assert legacy.tier == billing.PLAN_AI_PRO
        assert legacy.is_pro
        assert legacy.deep_enabled

        billing.add_coach_credit(12, payment_id="one-1", amount=250)
        billing.add_coach_credit(12, payment_id="one-1", amount=250)
        assert billing.get_plan(12).coach_credits == 1
        with storage._connect() as conn:
            storage._init_db(conn)
            row = conn.execute(
                "SELECT amount, sku FROM payments WHERE provider_payment_id = ?",
                ("one-1",),
            ).fetchone()
        assert row["amount"] == 250
        assert row["sku"] == billing.SKU_COACH_ONE
        past = (datetime.now() - timedelta(days=billing.GRACE_DAYS + 2)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with storage._connect() as conn:
            storage._init_db(conn)
            conn.execute(
                "UPDATE subscriptions SET expires_at = ? WHERE user_id = 12",
                (past,),
            )
            conn.commit()
        expired = billing.expire_subscriptions()
        assert {"user_id": 12, "plan": "pro"} in expired
        after = billing.get_plan(12)
        assert after.tier == billing.PLAN_FREE
        assert after.coach_credits == 1
        _sessions(12, 2)
        assert billing.peek_coach_review(12) == "credit"
        assert billing.commit_coach_review(12, "credit")
        assert billing.get_plan(12).coach_credits == 0


def test_coach_quota_priority_and_period(tmp_path):
    with _tmp_db(tmp_path), _on():
        billing.grant_pro(20, payment_id="cp", plan=billing.PLAN_COACH_PRO)
        billing.add_coach_credit(20, payment_id="extra", amount=250)
        assert billing.peek_coach_review(20) == "first"
        assert billing.commit_coach_review(20, "first")
        assert billing.get_plan(20).coach_reviews_used == 0
        assert billing.get_plan(20).coach_credits == 1
        _sessions(20, 2)
        assert billing.peek_coach_review(20) == "period"
        assert billing.commit_coach_review(20, "period")
        assert billing.get_plan(20).coach_reviews_used == 1
        assert billing.get_plan(20).coach_credits == 1


def test_stars_invoice_validation_and_grant_amount(tmp_path):
    with _tmp_db(tmp_path), _on():
        payload = billing.stars_payload(30, billing.SKU_AI_PRO)
        assert billing.validate_stars_precheckout(payload, 30, "XTR", 300) is None
        assert (
            billing.validate_stars_precheckout(payload, 30, "XTR", 250)
            == "Invalid payment amount"
        )
        assert (
            billing.validate_stars_precheckout(payload, 31, "XTR", 300)
            == "Invalid payment payload"
        )
        assert (
            billing.validate_stars_precheckout(payload, 30, "USD", 300)
            == "Invalid payment amount"
        )
        legacy = "rally_pro_month:30:1"
        parsed = billing.parse_stars_payload(legacy)
        assert parsed.sku == billing.SKU_AI_PRO
        assert parsed.player_id == 30
        assert (
            billing.validate_stars_precheckout(legacy, 30, "XTR", 250)
            == "Invalid payment amount"
        )
        assert billing.validate_stars_precheckout(legacy, 30, "XTR", 300) is None

        billing.grant_pro(
            30,
            payment_id="stars-30",
            plan=billing.SKU_AI_PRO,
            amount=300,
            provider=billing.PROVIDER_STARS,
        )
        billing.grant_pro(
            30,
            payment_id="stars-30",
            plan=billing.SKU_AI_PRO,
            amount=300,
            provider=billing.PROVIDER_STARS,
        )
        with storage._connect() as conn:
            storage._init_db(conn)
            rows = conn.execute(
                "SELECT amount, sku FROM payments WHERE provider_payment_id = ?",
                ("stars-30",),
            ).fetchall()
        assert len(rows) == 1
        assert rows[0]["amount"] == 300
        assert rows[0]["sku"] == billing.SKU_AI_PRO
        assert billing.parse_grant_plan_months([]) == (billing.PLAN_AI_PRO, 1)
        assert billing.parse_grant_plan_months(["3"]) == (billing.PLAN_AI_PRO, 3)
        assert billing.parse_grant_plan_months(["pro", "2"]) == (
            billing.PLAN_AI_PRO,
            2,
        )
        assert billing.parse_grant_plan_months(["coach_pro", "1"]) == (
            billing.PLAN_COACH_PRO,
            1,
        )


def test_precheckout_and_successful_payment(tmp_path):
    with _tmp_db(tmp_path), _on():
        identity.get_or_create_telegram_player(40)

        query = MagicMock()
        query.invoice_payload = billing.stars_payload(40, billing.SKU_COACH_PRO)
        query.from_user.id = 40
        query.currency = "XTR"
        query.total_amount = 850
        query.answer = AsyncMock()
        update = MagicMock()
        update.pre_checkout_query = query
        asyncio.run(handle_precheckout(update, MagicMock()))
        query.answer.assert_awaited_with(ok=True)

        query.total_amount = 300
        query.answer = AsyncMock()
        asyncio.run(handle_precheckout(update, MagicMock()))
        assert query.answer.await_args.kwargs["ok"] is False

        payment = MagicMock()
        payment.invoice_payload = billing.stars_payload(40, billing.SKU_AI_PRO)
        payment.total_amount = 300
        payment.telegram_payment_charge_id = "chg-40"
        payment.provider_payment_charge_id = ""
        message = MagicMock()
        message.successful_payment = payment
        message.reply_text = AsyncMock()
        paid = MagicMock()
        paid.message = message
        context = MagicMock()

        async def _pay():
            with (
                patch("bot._touch_user", new=AsyncMock(return_value=40)),
                patch("bot._lang_from_update", return_value="ru"),
                patch("bot._log_event", new=AsyncMock()),
            ):
                await handle_successful_payment(paid, context)
                await handle_successful_payment(paid, context)

        asyncio.run(_pay())
        assert billing.is_pro(40)
        assert billing.get_plan(40).tier == billing.PLAN_AI_PRO
        with storage._connect() as conn:
            storage._init_db(conn)
            n = conn.execute(
                "SELECT COUNT(*) FROM payments WHERE provider_payment_id = ?",
                ("chg-40",),
            ).fetchone()[0]
            amount = conn.execute(
                "SELECT amount FROM payments WHERE provider_payment_id = ?",
                ("chg-40",),
            ).fetchone()[0]
        assert n == 1
        assert amount == 300

        payment.invoice_payload = billing.stars_payload(40, billing.SKU_COACH_ONE)
        payment.total_amount = 250
        payment.telegram_payment_charge_id = "chg-one"
        message.reply_text = AsyncMock()

        async def _credit():
            with (
                patch("bot._touch_user", new=AsyncMock(return_value=40)),
                patch("bot._lang_from_update", return_value="ru"),
                patch("bot._log_event", new=AsyncMock()),
            ):
                await handle_successful_payment(paid, context)

        asyncio.run(_credit())
        assert billing.get_plan(40).coach_credits == 1
        reply = message.reply_text.await_args.args[0]
        assert "Кредит на разбор тренера" in reply


def test_pay_callback_sends_sku_invoice(tmp_path):
    with _tmp_db(tmp_path), _on():
        query = MagicMock()
        query.data = "pay:coach_one"
        query.from_user.id = 41
        query.answer = AsyncMock()
        update = MagicMock()
        update.callback_query = query
        update.effective_chat.id = 41
        context = MagicMock()
        context.user_data = {}
        context.bot.send_invoice = AsyncMock()
        context.bot.send_message = AsyncMock()

        async def _run():
            with (
                patch("bot._touch_user", new=AsyncMock(return_value=41)),
                patch("bot._lang_from_update", return_value="ru"),
                patch("bot._log_event", new=AsyncMock()),
            ):
                await handle_pay_callback(update, context)

        asyncio.run(_run())
        kwargs = context.bot.send_invoice.await_args.kwargs
        assert kwargs["currency"] == "XTR"
        assert kwargs["prices"][0].amount == 250
        assert kwargs["payload"].startswith("advantace:coach_one:41:")


def test_focus_and_progress_paywall_text(tmp_path):
    with _tmp_db(tmp_path), _on():
        update = MagicMock()
        update.message = MagicMock()
        update.message.from_user.id = 51
        update.message.from_user.language_code = "ru"
        update.effective_user = update.message.from_user
        update.message.reply_text = AsyncMock()
        context = MagicMock()
        context.user_data = {}

        async def _run():
            with (
                patch("bot._touch_user", new=AsyncMock()),
                patch("bot._lang_from_update", return_value="ru"),
                patch("storage.is_trainer", return_value=False),
            ):
                await focus_command(update, context)
                await progress_command(update, context)

        asyncio.run(_run())
        assert update.message.reply_text.await_count == 2
        text = update.message.reply_text.await_args.args[0]
        assert "Копнуть глубже" in text
        markup = update.message.reply_text.await_args.kwargs["reply_markup"]
        callbacks = {btn.callback_data for row in markup.inline_keyboard for btn in row}
        assert callbacks == {"pay:ai_pro", "pay:coach_pro"}


def test_first_coach_offer_once(tmp_path):
    with _tmp_db(tmp_path), _on():
        storage.upsert_user(60, None, "A", None, "ru")
        job_id = storage.create_review_job(60, video_file_id="first")
        storage.save_session(60, "## Краткое резюме\nпервый\n")
        assert billing.should_send_first_coach_offer(60, job_id) is True
        assert billing.should_send_first_coach_offer(60, job_id) is False
        billing.grant_pro(61, payment_id="p61", plan=billing.PLAN_AI_PRO)
        storage.upsert_user(61, None, "B", None, "ru")
        paid_job = storage.create_review_job(61, video_file_id="paid")
        assert billing.should_send_first_coach_offer(61, paid_job) is False


def _forum_app():
    settings = Settings(
        telegram_token="t",
        gemini_api_key="g",
        gemini_model_pro="m",
        gemini_model_free="f",
        admin_user_ids=(1,),
        coach_user_ids=(42,),
        coach_forum_chat_id=-100123,
    )
    application = MagicMock()
    application.bot_data = {"settings": settings}
    application.bot.send_message = AsyncMock()
    application.bot.send_video = AsyncMock()
    return application


def test_ios_forum_first_posts_and_second_skips(tmp_path):
    with _tmp_db(tmp_path), _on():
        pid = storage.get_or_create_apple_player("sub-coach-gate")
        video = tmp_path / "clip.mp4"
        video.write_bytes(b"mp4")
        job_id = storage.create_review_job(
            pid,
            video_file_id="ios:first",
            draft_text="## Краткое резюме\nok",
            source_channel=storage.CHANNEL_IOS,
        )
        storage.save_session(pid, "## Краткое резюме\nпервый\n")
        application = _forum_app()

        async def _first():
            with patch(
                "bot.cabinet.ensure_player_topic", new=AsyncMock(return_value=77)
            ):
                await post_ios_review_to_forum(application, job_id, pid, str(video))

        asyncio.run(_first())
        job = storage.get_review_job(job_id)
        assert job["status"] == review.STATUS_AI_SENT
        assert int(job["coach_review"]) == 1
        assert job["coach_review_source"] == "first"
        assert application.bot.send_message.await_count >= 1
        assert not video.exists()

        video2 = tmp_path / "clip2.mp4"
        video2.write_bytes(b"mp4")
        job2 = storage.create_review_job(
            pid,
            video_file_id="ios:second",
            draft_text="## Краткое резюме\nok2",
            source_channel=storage.CHANNEL_IOS,
        )
        storage.save_session(pid, "## Краткое резюме\nвторой\n")
        application.bot.send_message = AsyncMock()
        application.bot.send_video = AsyncMock()

        async def _second():
            with patch(
                "bot.cabinet.ensure_player_topic", new=AsyncMock(return_value=77)
            ):
                await post_ios_review_to_forum(application, job2, pid, str(video2))

        asyncio.run(_second())
        assert application.bot.send_message.await_count == 0
        assert storage.get_review_job(job2)["status"] == review.STATUS_AI_SENT
        assert int(storage.get_review_job(job2)["coach_review"]) == 0
        assert not video2.exists()


def test_http_plan_and_gates(tmp_path):
    with _tmp_db(tmp_path), _on():
        client = _client()
        player_id, headers = _auth(client, "sub-option-b")
        me = client.get("/v1/me", headers=headers)
        assert me.status_code == 200
        plan = me.json()["plan"]
        assert plan["tier"] == "free"
        assert plan["analyses_left"] == 2
        assert plan["coach_reviews_left"] == 0
        assert plan["coach_credits"] == 0
        assert plan["deep_enabled"] is False
        assert plan["history_limit"] == 3
        assert plan["monetization_enabled"] is True
        assert plan["expires_at"] is None
        assert "http" not in str(me.json()).lower()

        ids = [_history_job(player_id, f"report-{i}") for i in range(4)]
        listed = client.get("/v1/jobs", headers=headers)
        assert listed.status_code == 200
        body = listed.json()
        assert body["more_locked"] is True
        assert [j["id"] for j in body["jobs"]] == list(reversed(ids[-3:]))
        opened = client.get("/v1/jobs?open=1", headers=headers)
        assert opened.json()["more_locked"] is False
        assert len(opened.json()["jobs"]) == 4

        progress = client.get("/v1/progress", headers=headers)
        assert progress.json() == {"locked": True, "rows": []}
        dossier = client.get("/v1/dossier", headers=headers)
        assert dossier.json()["locked"] is True
        assert dossier.json()["segments"] == []

        job_id = body["jobs"][0]["id"]
        elaborate = client.post(f"/v1/jobs/{job_id}/elaborations", headers=headers)
        assert elaborate.status_code == 403
        assert elaborate.json()["error"] == "plan_required"
        message = client.post(
            f"/v1/jobs/{job_id}/messages",
            headers=headers,
            json={"text": "почему?", "language_code": "ru", "target": "ai"},
        )
        assert message.status_code == 403
        assert message.json()["error"] == "plan_required"
        _sessions(player_id, 2)
        coach_msg = client.post(
            f"/v1/jobs/{job_id}/messages",
            headers=headers,
            json={"text": "тренеру", "language_code": "ru", "target": "coach"},
        )
        assert coach_msg.status_code == 403
        _sessions(player_id, 1)

        created = client.post(
            "/v1/jobs",
            files={"video": ("clip.mp4", b"fake", "video/mp4")},
            data={"stroke": "forehand"},
            headers=headers,
        )
        assert created.status_code == 403
        assert created.json()["error"] == "quota"
        assert created.json()["reason"] == "monthly_limit"
        assert created.json()["analyses_left"] == 0

        billing.grant_pro(player_id, payment_id="ios-ai", plan=billing.PLAN_AI_PRO)
        me2 = client.get("/v1/me", headers=headers)
        assert me2.json()["plan"]["tier"] == "ai_pro"
        assert me2.json()["plan"]["deep_enabled"] is True
        assert me2.json()["plan"]["history_limit"] is None
        listed2 = client.get("/v1/jobs", headers=headers)
        assert listed2.json()["more_locked"] is False
        assert len(listed2.json()["jobs"]) == 4
        progress2 = client.get("/v1/progress", headers=headers)
        assert progress2.json()["locked"] is False

        def _chat(*_args, **_kwargs):
            return "разбор глубже"

        gated = TestClient(
            http_api.create_app(
                verify_apple=lambda _token: "sub-option-b",
                chat=_chat,
            )
        )
        again = gated.post("/v1/auth/apple", json={"identity_token": "sub-option-b"})
        gated_headers = {"Authorization": "Bearer " + again.json()["token"]}
        ai = gated.post(
            f"/v1/jobs/{job_id}/messages",
            headers=gated_headers,
            json={"text": "почему?", "language_code": "ru", "target": "ai"},
        )
        assert ai.status_code == 200
        assert "разбор глубже" in str(ai.json())


def test_expire_script_renews_by_tier(tmp_path):
    with _tmp_db(tmp_path), _on():
        storage.upsert_user(70, None, "R", None, "ru")
        storage.upsert_user(71, None, "E", None, "ru")
        billing.grant_pro(70, payment_id="rem", plan=billing.PLAN_COACH_PRO)
        billing.grant_pro(71, payment_id="exp", plan=billing.PLAN_AI_PRO)
        soon = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        past = (datetime.now() - timedelta(days=billing.GRACE_DAYS + 2)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with storage._connect() as conn:
            storage._init_db(conn)
            conn.execute(
                "UPDATE subscriptions SET expires_at = ? WHERE user_id = 70",
                (soon,),
            )
            conn.execute(
                "UPDATE subscriptions SET plan = 'pro', expires_at = ? WHERE user_id = 71",
                (past,),
            )
            conn.commit()
        billing.add_coach_credit(71, payment_id="keep", amount=250)
        sent = []

        class FakeBot:
            def __init__(self, token):
                self.token = token

            async def send_message(self, **kwargs):
                sent.append(kwargs)

        settings = SimpleNamespace(telegram_token="t")
        with (
            patch.object(expire_subscriptions, "Bot", FakeBot),
            patch.object(expire_subscriptions, "load_settings", return_value=settings),
        ):
            reminded, expired = asyncio.run(expire_subscriptions.run())
        assert reminded == 1
        assert expired == 1
        callbacks = {
            kwargs["reply_markup"].inline_keyboard[0][0].callback_data
            for kwargs in sent
        }
        assert callbacks == {"pay:coach_pro", "pay:ai_pro"}
        assert billing.get_plan(71).coach_credits == 1
        assert billing.get_plan(71).tier == billing.PLAN_FREE


def test_paywall_reminder_once(tmp_path):
    with _tmp_db(tmp_path), _on():
        frozen = datetime(2026, 6, 20, 12, 0, 0)
        storage.upsert_user(80, None, "F", None, "ru")
        _sessions(80, 3, "2026-06-10 10:00:00")
        sent = []

        class FakeBot:
            def __init__(self, token):
                self.token = token

            async def send_message(self, **kwargs):
                sent.append(kwargs)

        settings = SimpleNamespace(telegram_token="t")
        with (
            patch.object(billing, "_now", return_value=frozen),
            patch.object(remind, "Bot", FakeBot),
            patch.object(remind, "load_settings", return_value=settings),
        ):
            first = asyncio.run(remind.run_paywall_reminders())
            second = asyncio.run(remind.run_paywall_reminders())
        assert first == 1
        assert second == 0
        assert len(sent) == 1
        assert "использовано 2 из 2" in sent[0]["text"]
        callbacks = [
            btn.callback_data
            for row in sent[0]["reply_markup"].inline_keyboard
            for btn in row
        ]
        assert callbacks == ["pay:ai_pro", "pay:coach_pro"]

        recent = datetime(2026, 6, 19, 12, 0, 0)
        storage.upsert_user(81, None, "N", None, "ru")
        _sessions(81, 3, "2026-06-19 09:00:00")
        with (
            patch.object(billing, "_now", return_value=recent),
            patch.object(remind, "Bot", FakeBot),
            patch.object(remind, "load_settings", return_value=settings),
        ):
            assert asyncio.run(remind.run_paywall_reminders()) == 0
