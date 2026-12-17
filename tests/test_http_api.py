from pathlib import Path
from unittest.mock import patch

from starlette.testclient import TestClient

import http_api
import services
import storage
from analyzer import AnalysisResult
from pricing import Usage


def _tmp_db(tmp_path: Path):
    return patch.object(storage, "DB_PATH", tmp_path / "http.db")


def _client():
    return TestClient(http_api.create_app(verify_apple=lambda token: token))


def test_apple_auth_me_logout(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-1"})
        assert res.status_code == 200
        token = res.json()["token"]
        player_id = res.json()["player_id"]
        assert player_id > 0
        assert res.json()["telegram_linked"] is False
        assert res.json()["display_name"] is None
        assert res.json()["profile"] is None
        me = client.get("/v1/me", headers={"Authorization": "Bearer " + token})
        assert me.status_code == 200
        assert me.json()["player_id"] == player_id
        assert me.json()["profile"] is None
        assert me.json()["ntrp"] is None
        out = client.post("/v1/me/logout", headers={"Authorization": "Bearer " + token})
        assert out.status_code == 204
        me2 = client.get("/v1/me", headers={"Authorization": "Bearer " + token})
        assert me2.status_code == 401


def test_link_telegram_into_empty_ios(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(1001)
        storage.create_review_job(tg, video_file_id="v", draft_text="old")
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-2"})
        token = res.json()["token"]
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert linked.status_code == 200
        assert linked.json()["player_id"] == tg
        assert linked.json()["telegram_linked"] is True


def test_link_telegram_rejects_nonempty_ios(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(1002)
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-3"})
        token = res.json()["token"]
        ios_id = res.json()["player_id"]
        storage.create_review_job(
            ios_id,
            video_file_id="ios:x",
            source_channel=storage.CHANNEL_IOS,
        )
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert linked.status_code == 409
        again = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert again.status_code == 409


def test_ios_jobs_do_not_cancel_each_other_or_telegram(tmp_path):
    with _tmp_db(tmp_path):
        pid = storage.get_or_create_apple_player("sub-4")
        a = storage.create_review_job(
            pid, video_file_id="a", source_channel=storage.CHANNEL_IOS
        )
        b = storage.create_review_job(
            pid, video_file_id="b", source_channel=storage.CHANNEL_IOS
        )
        assert storage.get_review_job(a)["status"] == "queued"
        assert storage.get_review_job(b)["status"] == "queued"
        tg_job = storage.create_review_job(
            pid, video_file_id="tg", source_channel=storage.CHANNEL_TELEGRAM
        )
        assert storage.get_review_job(a)["status"] == "queued"
        assert storage.get_review_job(b)["status"] == "queued"
        assert storage.get_review_job(tg_job)["status"] == "queued"
        storage.create_review_job(
            pid, video_file_id="tg2", source_channel=storage.CHANNEL_TELEGRAM
        )
        assert storage.get_review_job(tg_job)["status"] == "cancelled"
        assert storage.get_review_job(a)["status"] == "queued"


def test_create_job_and_open_list(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-5"})
        token = res.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        files = {"video": ("clip.mp4", b"fake-bytes", "video/mp4")}
        created = client.post(
            "/v1/jobs",
            files=files,
            data={"stroke": "forehand", "look": "technique"},
            headers=headers,
        )
        assert created.status_code == 201
        job_id = created.json()["id"]
        opened = client.get("/v1/jobs?open=1", headers=headers)
        assert opened.status_code == 200
        assert any(j["id"] == job_id for j in opened.json()["jobs"])
        one = client.get(f"/v1/jobs/{job_id}", headers=headers)
        assert one.status_code == 200
        assert one.json()["stroke"] == "forehand"


def test_create_job_invokes_after_ios_job_and_deletes_temp(tmp_path):
    from pathlib import Path

    calls = {}

    async def after(job_id, player_id, path):
        calls["job_id"] = job_id
        calls["player_id"] = player_id
        calls["existed"] = Path(path).exists()
        Path(path).unlink(missing_ok=True)

    with _tmp_db(tmp_path):
        client = TestClient(
            http_api.create_app(
                verify_apple=lambda token: token,
                after_ios_job=after,
            )
        )
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-after"})
        token = res.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        created = client.post(
            "/v1/jobs",
            files={"video": ("clip.mp4", b"fake-bytes", "video/mp4")},
            data={"stroke": "forehand"},
            headers=headers,
        )
        assert created.status_code == 201
        payload = created.json()
        assert payload["id"] == calls["job_id"]
        assert payload["stroke"] == "forehand"
        assert calls["player_id"] == res.json()["player_id"]
        assert calls["existed"] is True


def test_app_code_and_device_token_and_delete(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-6"})
        token = res.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        code_res = client.post("/v1/link/app-code", headers=headers)
        assert code_res.status_code == 200
        assert len(code_res.json()["code"]) == 8
        dt = client.post(
            "/v1/device-tokens", json={"token": "apns-dev"}, headers=headers
        )
        assert dt.status_code == 204
        gone = client.delete("/v1/me", headers=headers)
        assert gone.status_code == 204
        me = client.get("/v1/me", headers=headers)
        assert me.status_code == 401


def test_dossier_endpoint(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-dossier"})
        token = res.json()["token"]
        pid = res.json()["player_id"]
        prepared = services.prepare_report(
            AnalysisResult(text="## Краткое резюме\nok\n", usage=Usage(), model="m"),
            {"stroke": "serve"},
        )
        prepared.scores = {"contact": 9, "footwork": 8}
        job_id = services.enqueue_review(
            pid,
            prepared,
            language_code="ru",
            video_file_id="ios:d",
            video_mime="video/mp4",
        )
        storage.mark_review_sent(job_id, status="ai_sent", final_text="ok")
        dossier = client.get(
            "/v1/dossier", headers={"Authorization": "Bearer " + token}
        )
        assert dossier.status_code == 200
        body = dossier.json()
        assert "player" in body and "segments" in body
        assert len(body["segments"]) == len(services.COVERAGE_SEGMENTS)
        serve = next(s for s in body["segments"] if s["id"] == "serve")
        assert serve["coverage_pending"] > 0
        assert serve["job_count_pending"] == 1
        assert "ntrp" in body["player"]
        assert "focus" in serve


def test_ai_sent_job_listed_in_open_and_history(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-ai-sent"})
        token = res.json()["token"]
        pid = res.json()["player_id"]
        job_id = storage.create_review_job(
            pid,
            video_file_id="ios:clip",
            draft_text="AI draft",
            source_channel=storage.CHANNEL_IOS,
        )
        storage.mark_review_sent(job_id, status="ai_sent", final_text="AI draft")
        headers = {"Authorization": "Bearer " + token}
        opened = client.get("/v1/jobs?open=1", headers=headers)
        history = client.get("/v1/jobs", headers=headers)
        assert opened.status_code == 200
        assert history.status_code == 200
        assert any(j["id"] == job_id and j["markdown"] for j in opened.json()["jobs"])
        assert any(j["id"] == job_id and j["markdown"] for j in history.json()["jobs"])
        assert any(
            j["id"] == job_id and j["status"] == "ai_sent"
            for j in opened.json()["jobs"]
        )


def test_sent_coach_job_in_history_not_open(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-ok-status"})
        token = res.json()["token"]
        pid = res.json()["player_id"]
        job_id = storage.create_review_job(
            pid,
            video_file_id="ios:ok",
            draft_text="AI draft",
            source_channel=storage.CHANNEL_IOS,
        )
        storage.mark_review_sent(job_id, status="sent_coach", final_text="AI draft")
        headers = {"Authorization": "Bearer " + token}
        opened = client.get("/v1/jobs?open=1", headers=headers)
        history = client.get("/v1/jobs", headers=headers)
        assert opened.status_code == 200
        assert history.status_code == 200
        assert all(j["id"] != job_id for j in opened.json()["jobs"])
        assert any(
            j["id"] == job_id and j["status"] == "sent_coach"
            for j in history.json()["jobs"]
        )


def test_job_json_includes_findings(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-findings"})
        token = res.json()["token"]
        pid = res.json()["player_id"]
        draft = (
            "## Краткое резюме\nСильный ритм.\n\n"
            "## Следующее видео\nФорхенд сбоку.\n\n"
            "```json\n"
            '{"scores":{"preparation":7},"focus":"Повернуться",'
            '"findings":[{"problem":"Ракетка опаздывает.","recommendation":"Отведите раньше."}]}'
            "\n```\n"
        )
        job_id = storage.create_review_job(
            pid,
            video_file_id="ios:findings",
            draft_text=draft,
            source_channel=storage.CHANNEL_IOS,
        )
        storage.mark_review_sent(job_id, status="ai_sent", final_text=draft)
        body = client.get(
            f"/v1/jobs/{job_id}",
            headers={"Authorization": "Bearer " + token},
        )
        assert body.status_code == 200
        job = body.json()
        assert job["summary"] == "Сильный ритм."
        assert job["next_video"] == "Форхенд сбоку."
        assert job["findings"][0]["problem"].startswith("Ракетка")
        assert job["findings"][0]["recommendation"].startswith("Отведите")
        assert job["findings"][0]["detail"] == ""
        assert job["findings"][0]["practice"] == ""
        assert job["findings"][0]["drills"] == []


def test_job_json_resolves_drill_cards(tmp_path):
    with _tmp_db(tmp_path):
        import drills

        drills.sync_drills_from_wiki()
        storage.upsert_drill(
            "count-for-more-time",
            title="Счёт",
            description="Описание",
            url="https://example.com/count",
        )
        client = _client()
        res = client.post("/v1/auth/apple", json={"identity_token": "sub-drills"})
        token = res.json()["token"]
        pid = res.json()["player_id"]
        draft = (
            "```json\n"
            '{"findings":[{"problem":"Поздно.","recommendation":"Раньше.",'
            '"detail":"На клипе замах после отскока.","practice":"Три удара.",'
            '"drill_ids":["missing","count-for-more-time"]}]}\n'
            "```\n"
        )
        job_id = storage.create_review_job(
            pid,
            video_file_id="ios:drill-cards",
            draft_text=draft,
            source_channel=storage.CHANNEL_IOS,
            language_code="ru",
        )
        storage.mark_review_sent(job_id, status="ai_sent", final_text=draft)
        body = client.get(
            f"/v1/jobs/{job_id}",
            headers={"Authorization": "Bearer " + token},
        )
        assert body.status_code == 200
        finding = body.json()["findings"][0]
        assert finding["detail"] == "На клипе замах после отскока."
        assert finding["practice"] == "Три удара."
        assert finding["drills"] == [
            {
                "id": "count-for-more-time",
                "title": "Счёт для большего времени",
                "description": (
                    "Считайте вслух от отскока (или контакта соперника) до своего удара — "
                    "так расширяется ощущение времени на том же полёте мяча."
                ),
                "url": "https://example.com/count",
            }
        ]


def test_telegram_new_job_still_cancels_previous_telegram(tmp_path):
    with _tmp_db(tmp_path):
        a = storage.create_review_job(1, video_file_id="a", draft_text="1")
        b = storage.create_review_job(1, video_file_id="b", draft_text="2")
        assert storage.get_review_job(a)["status"] == "cancelled"
        assert storage.get_open_review_job(1)["id"] == b


_VALID_PROFILE = {
    "level": "recreational",
    "hand": "right",
    "frequency": "2",
    "experience": "y1_3",
    "coaching": "none",
    "focus": "technique",
    "injuries": "",
}


def test_put_and_skip_profile(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        token = client.post(
            "/v1/auth/apple", json={"identity_token": "sub-profile"}
        ).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        bad = client.put("/v1/me/profile", json={"level": "god"}, headers=headers)
        assert bad.status_code == 400
        saved = client.put("/v1/me/profile", json=_VALID_PROFILE, headers=headers)
        assert saved.status_code == 200
        profile = saved.json()["profile"]
        assert profile["level"] == "recreational"
        assert profile["skipped"] is False
        assert profile["injuries"] == ""
        assert saved.json()["ntrp"] == 3.0
        none_body = dict(_VALID_PROFILE)
        none_body["injuries"] = "none"
        none_saved = client.put("/v1/me/profile", json=none_body, headers=headers)
        assert none_saved.json()["profile"]["injuries"] == ""
        skipped = client.post("/v1/me/profile/skip", headers=headers)
        assert skipped.status_code == 200
        assert skipped.json()["profile"]["skipped"] is True
        me = client.get("/v1/me", headers=headers)
        assert me.json()["profile"]["skipped"] is True


def test_link_telegram_ios_filled_wins(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2001)
        storage.save_player_profile(
            tg,
            {
                "level": "beginner",
                "hand": "left",
                "frequency": "1",
                "experience": "under_1",
                "coaching": "group",
                "focus": "power",
                "injuries": "",
                "skipped": False,
            },
        )
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        auth = client.post("/v1/auth/apple", json={"identity_token": "sub-filled"})
        token = auth.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        client.put("/v1/me/profile", json=_VALID_PROFILE, headers=headers)
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers=headers,
        )
        assert linked.status_code == 200
        profile = linked.json()["profile"]
        assert profile["level"] == "recreational"
        assert profile["hand"] == "right"
        assert profile["skipped"] is False


def test_link_telegram_imports_when_ios_skipped(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2002)
        storage.save_player_profile(
            tg,
            {
                "level": "advanced",
                "hand": "left",
                "frequency": "3_4",
                "experience": "y3_7",
                "coaching": "individual",
                "focus": "serve",
                "injuries": "плечо",
                "skipped": False,
            },
        )
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        auth = client.post("/v1/auth/apple", json={"identity_token": "sub-skip-link"})
        token = auth.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        client.post("/v1/me/profile/skip", headers=headers)
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers=headers,
        )
        assert linked.status_code == 200
        profile = linked.json()["profile"]
        assert profile["level"] == "advanced"
        assert profile["hand"] == "left"
        assert profile["injuries"] == "плечо"
        assert profile["skipped"] is False


def test_apple_seeds_display_name_once(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        first = client.post(
            "/v1/auth/apple",
            json={
                "identity_token": "sub-name",
                "given_name": "Иван",
                "family_name": "Петров",
            },
        )
        assert first.status_code == 200
        assert first.json()["display_name"] == "Иван Петров"
        token = first.json()["token"]
        second = client.post(
            "/v1/auth/apple",
            json={
                "identity_token": "sub-name",
                "given_name": "Другое",
                "family_name": "Имя",
            },
        )
        assert second.json()["display_name"] == "Иван Петров"
        patched = client.patch(
            "/v1/me/display-name",
            json={"display_name": "Rust"},
            headers={"Authorization": "Bearer " + token},
        )
        assert patched.status_code == 200
        assert patched.json()["display_name"] == "Rust"
        cleared = client.patch(
            "/v1/me/display-name",
            json={"display_name": "  "},
            headers={"Authorization": "Bearer " + token},
        )
        assert cleared.json()["display_name"] is None
        third = client.post(
            "/v1/auth/apple",
            json={
                "identity_token": "sub-name",
                "given_name": "Иван",
                "family_name": "Петров",
            },
        )
        assert third.json()["display_name"] is None


def test_link_telegram_ios_display_name_wins(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2003)
        storage.upsert_user(2003, "ann", "Ann", "Tg", "ru")
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        auth = client.post(
            "/v1/auth/apple",
            json={
                "identity_token": "sub-name-link",
                "given_name": "Ivan",
                "family_name": "Ios",
            },
        )
        token = auth.json()["token"]
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert linked.status_code == 200
        assert linked.json()["display_name"] == "Ivan Ios"


def test_link_telegram_imports_display_name(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2004)
        storage.upsert_user(2004, "ann", "Ann", "Tg", "ru")
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        auth = client.post("/v1/auth/apple", json={"identity_token": "sub-name-empty"})
        token = auth.json()["token"]
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert linked.status_code == 200
        assert linked.json()["display_name"] == "Ann Tg"


def test_guest_auth_keeps_player_and_seeds_name_once(tmp_path):
    with _tmp_db(tmp_path):
        client = _client()
        subject = "11111111-1111-1111-1111-111111111111"
        first = client.post(
            "/v1/auth/guest",
            json={"subject": subject, "language_code": "ru"},
        )
        assert first.status_code == 200
        player_id = first.json()["player_id"]
        assert first.json()["display_name"] == f"Игрок {player_id}"
        assert first.json()["profile"] is None
        second = client.post(
            "/v1/auth/guest",
            json={"subject": subject, "language_code": "en"},
        )
        assert second.json()["player_id"] == player_id
        assert second.json()["display_name"] == f"Игрок {player_id}"
        english = client.post(
            "/v1/auth/guest",
            json={
                "subject": "22222222-2222-2222-2222-222222222222",
                "language_code": "en",
            },
        )
        assert english.json()["display_name"] == f"Player {english.json()['player_id']}"
        bad = client.post("/v1/auth/guest", json={"subject": "short"})
        assert bad.status_code == 400


def test_guest_link_keeps_telegram_name_until_renamed(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2005)
        storage.upsert_user(2005, "ann", "Ann", "Tg", "ru")
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        subject = "33333333-3333-3333-3333-333333333333"
        auth = client.post(
            "/v1/auth/guest",
            json={"subject": subject, "language_code": "ru"},
        )
        token = auth.json()["token"]
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert linked.status_code == 200
        assert linked.json()["player_id"] == tg
        assert linked.json()["display_name"] == "Ann Tg"
        again = client.post(
            "/v1/auth/guest",
            json={"subject": subject, "language_code": "ru"},
        )
        assert again.json()["player_id"] == tg

        renamed_tg = storage.get_or_create_telegram_player(2006)
        storage.upsert_user(2006, "bob", "Bob", "Tg", "ru")
        renamed_code = storage.create_link_code(renamed_tg, storage.LINK_TG_TO_IOS)
        renamed_auth = client.post(
            "/v1/auth/guest",
            json={
                "subject": "44444444-4444-4444-4444-444444444444",
                "language_code": "ru",
            },
        )
        renamed_token = renamed_auth.json()["token"]
        client.patch(
            "/v1/me/display-name",
            json={"display_name": "Маша"},
            headers={"Authorization": "Bearer " + renamed_token},
        )
        renamed = client.post(
            "/v1/link/telegram",
            json={"code": renamed_code},
            headers={"Authorization": "Bearer " + renamed_token},
        )
        assert renamed.status_code == 200
        assert renamed.json()["display_name"] == "Маша"


def test_guest_with_history_does_not_burn_link_code(tmp_path):
    with _tmp_db(tmp_path):
        tg = storage.get_or_create_telegram_player(2007)
        code = storage.create_link_code(tg, storage.LINK_TG_TO_IOS)
        client = _client()
        auth = client.post(
            "/v1/auth/guest",
            json={
                "subject": "55555555-5555-5555-5555-555555555555",
                "language_code": "ru",
            },
        )
        token = auth.json()["token"]
        storage.create_review_job(
            auth.json()["player_id"],
            video_file_id="ios:guest",
            source_channel=storage.CHANNEL_IOS,
        )
        blocked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + token},
        )
        assert blocked.status_code == 409
        apple = client.post(
            "/v1/auth/apple", json={"identity_token": "sub-after-guest"}
        )
        linked = client.post(
            "/v1/link/telegram",
            json={"code": code},
            headers={"Authorization": "Bearer " + apple.json()["token"]},
        )
        assert linked.status_code == 200
        assert linked.json()["player_id"] == tg


def test_elaboration_is_saved_on_the_job(tmp_path):
    calls = []

    def fake(player_id, report, prompt, language_code, stroke):
        calls.append(prompt)
        return (
            '```json\n{"why":"Рука уходит рано.","ideal":"Держать до контакта.",'
            '"steps":[{"title":"Имитация","detail":"Левая рука указывает на мяч."}]}\n```'
        )

    with _tmp_db(tmp_path):
        client = TestClient(
            http_api.create_app(verify_apple=lambda token: token, elaborate=fake)
        )
        auth = client.post("/v1/auth/apple", json={"identity_token": "sub-deep"})
        token = auth.json()["token"]
        headers = {"Authorization": "Bearer " + token}
        player_id = auth.json()["player_id"]
        job_id = storage.create_review_job(
            player_id,
            video_file_id="ios:clip",
            draft_text=(
                "**Наблюдение:** Левая рука слишком рано уходит вниз.\n"
                "**Критичность:** 🟠 Важно\n"
            ),
            source_channel=storage.CHANNEL_IOS,
        )
        body = {"lane": "observation", "key": "Левая рука слишком рано уходит вниз."}
        first = client.post(
            f"/v1/jobs/{job_id}/elaborations", json=body, headers=headers
        )
        assert first.status_code == 200
        assert "```" not in first.json()["text"]
        assert "Рука уходит рано." in first.json()["text"]
        assert len(calls) == 1
        assert "одно замечание" in calls[0]
        assert "JSON" in calls[0]
        second = client.post(
            f"/v1/jobs/{job_id}/elaborations", json=body, headers=headers
        )
        assert second.status_code == 200
        assert second.json()["text"] == first.json()["text"]
        assert len(calls) == 1
        loaded = client.get(f"/v1/jobs/{job_id}", headers=headers)
        assert loaded.json()["elaborations"] == [
            {
                "lane": "observation",
                "key": "Левая рука слишком рано уходит вниз.",
                "text": first.json()["text"],
            }
        ]
        missing = client.post(
            f"/v1/jobs/{job_id}/elaborations",
            json={"lane": "observation", "key": "этого нет в черновике"},
            headers=headers,
        )
        assert missing.status_code == 400


def test_job_returns_phase_breakdown_when_stored(tmp_path):
    import json

    breakdown = {
        "overall_score": 7.5,
        "level_label": "Уверенный любитель",
        "fix_first": "Раньше начинать поворот плеч",
        "phases": [
            {
                "phase": "ready",
                "score": 7.8,
                "verdict": "Отлично",
                "cue": "Лёгкая разножка.",
            },
            {
                "phase": "unit_turn",
                "score": 6.9,
                "verdict": "Улучшить",
                "cue": "Плечи до отскока.",
            },
            {
                "phase": "backswing",
                "score": 7.4,
                "verdict": "Хорошо",
                "cue": "Плавная петля.",
            },
            {
                "phase": "forward_swing",
                "score": 7.5,
                "verdict": "Хорошо",
                "cue": "Разгон от бёдер.",
            },
            {
                "phase": "contact",
                "score": 7.9,
                "verdict": "Отлично",
                "cue": "Контакт перед собой.",
            },
            {
                "phase": "follow_through",
                "score": 7.3,
                "verdict": "Хорошо",
                "cue": "Полное завершение.",
            },
        ],
    }
    with _tmp_db(tmp_path):
        client = TestClient(http_api.create_app(verify_apple=lambda token: token))
        auth = client.post("/v1/auth/apple", json={"identity_token": "sub-pb"})
        headers = {"Authorization": "Bearer " + auth.json()["token"]}
        player_id = auth.json()["player_id"]
        with_pb = storage.create_review_job(
            player_id,
            video_file_id="ios:fh",
            stroke="forehand",
            draft_text="Черновик",
            source_channel=storage.CHANNEL_IOS,
            phase_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
        )
        legacy = storage.create_review_job(
            player_id,
            video_file_id="ios:old",
            stroke="forehand",
            draft_text="Старый черновик",
            source_channel=storage.CHANNEL_IOS,
        )
        got = client.get(f"/v1/jobs/{with_pb}", headers=headers)
        assert got.status_code == 200
        assert got.json()["phase_breakdown"] == breakdown
        got_legacy = client.get(f"/v1/jobs/{legacy}", headers=headers)
        assert got_legacy.status_code == 200
        assert got_legacy.json()["phase_breakdown"] is None

        serve_breakdown = {
            "overall_score": 7.1,
            "level_label": "Стабильный клуб",
            "fix_first": "Выше трофей",
            "phases": [
                {
                    "phase": "ready",
                    "score": 7.4,
                    "verdict": "Хорошо",
                    "cue": "Боком к сетке.",
                },
                {
                    "phase": "toss",
                    "score": 6.8,
                    "verdict": "Улучшить",
                    "cue": "Отпускайте на уровне глаз.",
                },
                {
                    "phase": "trophy",
                    "score": 6.5,
                    "verdict": "Улучшить",
                    "cue": "Наклон плеч.",
                },
                {
                    "phase": "racket_drop",
                    "score": 7.2,
                    "verdict": "Хорошо",
                    "cue": "Сброс за спину.",
                },
                {
                    "phase": "contact",
                    "score": 7.6,
                    "verdict": "Отлично",
                    "cue": "Высокий контакт.",
                },
                {
                    "phase": "follow_through",
                    "score": 7.0,
                    "verdict": "Хорошо",
                    "cue": "В корт.",
                },
            ],
        }
        serve_id = storage.create_review_job(
            player_id,
            video_file_id="ios:sv",
            stroke="serve",
            draft_text="Подача",
            source_channel=storage.CHANNEL_IOS,
            phase_breakdown_json=json.dumps(serve_breakdown, ensure_ascii=False),
        )
        got_serve = client.get(f"/v1/jobs/{serve_id}", headers=headers)
        assert got_serve.status_code == 200
        assert got_serve.json()["phase_breakdown"] == serve_breakdown
