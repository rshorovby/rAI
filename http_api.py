"""HTTP API канала iOS."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Callable, Optional

from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

import apple_link
import coach_media
import drills
import ios_premium as premium
import premium_release
import sandbox_spend
import services
import storage
from i18n import resolve_ui_lang
from onboarding import (
    BACKHAND_KEYS,
    COACHING_KEYS,
    EXPERIENCE_KEYS,
    FOCUS_KEYS,
    FREQUENCY_KEYS,
    HAND_KEYS,
    LEVEL_KEYS,
    build_profile_dict,
)

logger = logging.getLogger(__name__)


def enqueue_ios_job_live(
    player_id,
    path,
    video_context=None,
    comment=None,
    language_code="ru",
):
    from analyzer import VideoAnalyzer
    from config import load_settings

    settings = load_settings()
    analyzer = VideoAnalyzer(settings.gemini_api_key, settings.gemini_model)
    prepared = services.analyze_video(
        analyzer,
        Path(path),
        player_id=player_id,
        user_comment=comment,
        video_context=video_context,
        language_code=language_code,
        model=settings.gemini_model,
    )
    services.save_analysis_session(player_id, prepared, language_code)
    look = ""
    if video_context:
        look = (video_context.get("look") or "") or ""
    return services.enqueue_review(
        player_id,
        prepared,
        language_code=language_code,
        video_file_id="ios:" + path,
        video_mime="video/mp4",
        source_channel=storage.CHANNEL_IOS,
        look=look,
    )


VerifyApple = Callable[[str], str]


class AuthError(Exception):
    pass


class JobChatGate:
    """Один ход Gemini на заявку. Проверка и захват без await, поэтому на event loop это атомарно."""

    def __init__(self) -> None:
        self._busy: set[int] = set()

    def try_enter(self, job_id: int) -> bool:
        if job_id in self._busy:
            return False
        self._busy.add(job_id)
        return True

    def leave(self, job_id: int) -> None:
        self._busy.discard(job_id)


_CHAT_TEXT_LIMIT = 2000


def _bearer_player(request: Request) -> int:
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        raise AuthError("missing token")
    token = header.split(" ", 1)[1].strip()
    player_id = storage.player_id_for_session(token)
    if player_id is None:
        raise AuthError("invalid token")
    request.state.token = token
    request.state.player_id = player_id
    return player_id


def _job_json(job: dict) -> dict:
    scores = {}
    raw = job.get("scores_json") or ""
    if raw:
        try:
            scores = json.loads(raw)
        except json.JSONDecodeError:
            scores = {}
    text = (job.get("final_text") or "").strip() or (job.get("draft_text") or "")
    parsed = (
        services.report_payload(text)
        if text
        else {
            "markdown": "",
            "scores": scores,
            "focus": job.get("focus_text") or "",
            "drills": [],
            "findings": [],
            "summary": "",
            "next_video": "",
            "stroke": job.get("stroke") or "",
        }
    )
    if not parsed.get("stroke"):
        parsed["stroke"] = job.get("stroke") or ""
    if scores and not parsed.get("scores"):
        parsed["scores"] = scores
    lang = resolve_ui_lang(job.get("language_code"))
    findings = []
    for item in parsed.get("findings") or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["drills"] = drills.cards_for_ids(row.get("drill_ids"), lang)
        findings.append(row)
    phase_breakdown = None
    raw_phase = job.get("phase_breakdown_json") or ""
    if raw_phase:
        try:
            loaded = json.loads(raw_phase)
            if isinstance(loaded, dict):
                phase_breakdown = loaded
        except json.JSONDecodeError:
            phase_breakdown = None
    coach_summary = storage.job_coach_summary(job["id"])
    return {
        "id": job["id"],
        "status": job["status"],
        "created_at": job["created_at"],
        "source_channel": job.get("source_channel") or storage.CHANNEL_TELEGRAM,
        "stroke": job.get("stroke") or "",
        "focus": job.get("focus_text") or parsed.get("focus") or "",
        "markdown": parsed.get("markdown") or text,
        "scores": parsed.get("scores") or {},
        "drills": parsed.get("drills") or [],
        "findings": findings,
        "summary": parsed.get("summary") or "",
        "next_video": parsed.get("next_video") or "",
        "coverage": services.job_coverage_payload(job["id"]),
        "elaborations": storage.list_job_elaborations(job["id"]),
        "coach_messages_count": coach_summary["count"],
        "last_coach_message_id": coach_summary["last_id"],
        "phase_breakdown": phase_breakdown,
    }


_PROFILE_ENUMS = {
    "level": LEVEL_KEYS,
    "hand": HAND_KEYS,
    "frequency": FREQUENCY_KEYS,
    "experience": EXPERIENCE_KEYS,
    "coaching": COACHING_KEYS,
    "focus": FOCUS_KEYS,
}


def _profile_public(profile: Optional[dict]) -> Optional[dict]:
    if not profile:
        return None
    return {
        "level": profile.get("level"),
        "hand": profile.get("hand"),
        "backhand": profile.get("backhand"),
        "frequency": profile.get("frequency"),
        "experience": profile.get("experience"),
        "coaching": profile.get("coaching"),
        "focus": profile.get("focus"),
        "injuries": profile.get("injuries") or "",
        "skipped": bool(profile.get("skipped")),
    }


def _me_json(player_id: int, language_code: str = "") -> dict:
    lang = language_code or storage.player_language_code(player_id)
    return {
        "player_id": player_id,
        "telegram_linked": storage.player_has_telegram(player_id),
        "language_code": resolve_ui_lang(lang or None),
        "display_name": storage.public_display_name(player_id),
        "ntrp": services.player_ntrp(player_id),
        "profile": _profile_public(storage.get_player_profile(player_id)),
    }


def _parse_job_intake(form) -> tuple:
    look = str(form.get("look") or "")
    comment = str(form.get("comment") or "")
    language_code = str(form.get("language_code") or "") or "ru"
    stroke_raw = str(form.get("stroke") or "").strip()
    strokes: list = []
    raw = form.get("strokes")
    if raw is not None and raw != "":
        text = raw if isinstance(raw, str) else str(raw)
        parsed = None
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = [p.strip() for p in text.split(",") if p.strip()]
        if isinstance(parsed, list):
            strokes = []
            for item in parsed:
                key = str(item).strip()
                if key in services.COVERAGE_SEGMENTS and key not in strokes:
                    strokes.append(key)
    if not strokes and stroke_raw in services.COVERAGE_SEGMENTS:
        strokes = [stroke_raw]
    compat = services.compatibility_stroke(strokes)
    return compat, strokes, look, comment, language_code


def _parse_profile_body(body: dict) -> Optional[dict]:
    answers: dict = {}
    for field, keys in _PROFILE_ENUMS.items():
        value = body.get(field)
        if value not in keys:
            return None
        answers[field] = value
    injuries = body.get("injuries", "")
    if injuries is None:
        injuries = ""
    if not isinstance(injuries, str):
        return None
    injuries = injuries.strip()
    if injuries.lower() == "none":
        injuries = ""
    answers["injuries"] = injuries
    backhand = body.get("backhand")
    if backhand is not None and backhand not in BACKHAND_KEYS:
        return None
    answers["backhand"] = backhand
    return build_profile_dict(answers)


def create_app(
    *,
    verify_apple: Optional[VerifyApple] = None,
    enqueue_ios_job: Optional[Callable] = None,
    after_ios_job: Optional[Callable] = None,
    elaborate: Optional[Callable] = None,
    chat: Optional[Callable] = None,
    chat_gate: Optional[JobChatGate] = None,
    forward_to_coach: Optional[Callable] = None,
    servelab_routes: Optional[list] = None,
) -> Starlette:
    if verify_apple is None:
        from apple_auth import verify_apple_identity_token

        audience = os.getenv("APPLE_BUNDLE_ID", "").strip() or None

        def _verify_apple(token: str) -> str:
            if not audience:
                raise ValueError("Apple audience is not configured")
            return verify_apple_identity_token(token, audience=audience)

        verify_apple = _verify_apple

    apple_verifier = verify_apple

    async def auth_apple(request: Request) -> Response:
        body = await request.json()
        token = (body.get("identity_token") or "").strip()
        language_code = (body.get("language_code") or "").strip()
        if not token:
            return JSONResponse({"error": "identity_token required"}, status_code=400)
        try:
            sub = apple_verifier(token)
        except Exception:
            logger.warning("apple token verify failed")
            return JSONResponse({"error": "invalid apple token"}, status_code=401)
        player_id = storage.get_or_create_apple_player(sub)
        given = (
            body.get("given_name") if isinstance(body.get("given_name"), str) else ""
        )
        family = (
            body.get("family_name") if isinstance(body.get("family_name"), str) else ""
        )
        storage.seed_display_name_if_unset(player_id, given, family)
        session = storage.create_api_session(player_id)
        payload = _me_json(player_id, language_code)
        payload["token"] = session
        return JSONResponse(payload)

    async def auth_guest(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid json"}, status_code=400)
        subject = body.get("subject") if isinstance(body.get("subject"), str) else ""
        language_code = (
            body.get("language_code")
            if isinstance(body.get("language_code"), str)
            else ""
        )
        try:
            player_id = storage.get_or_create_guest_player(subject)
        except ValueError:
            return JSONResponse({"error": "invalid subject"}, status_code=400)
        storage.seed_guest_display_name_if_unset(player_id, language_code)
        session = storage.create_api_session(player_id)
        payload = _me_json(player_id, language_code)
        payload["token"] = session
        return JSONResponse(payload)

    async def me(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        return JSONResponse(_me_json(player_id))

    async def logout(request: Request) -> Response:
        try:
            _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        storage.delete_api_session(request.state.token)
        return Response(status_code=204)

    async def delete_me(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        await asyncio.to_thread(premium.delete_sandbox_profile, player_id)
        storage.delete_player_account(player_id)
        return Response(status_code=204)

    async def link_telegram(request: Request) -> Response:
        try:
            ios_player = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        body = await request.json()
        code = body.get("code") or ""
        if storage.has_player_history(ios_player):
            return JSONResponse({"error": "ios account not empty"}, status_code=409)
        telegram_player = storage.consume_link_code(code, storage.LINK_TG_TO_IOS)
        if telegram_player is None:
            return JSONResponse({"error": "invalid code"}, status_code=400)
        if ios_player != telegram_player:
            storage.carry_profile_on_telegram_link(ios_player, telegram_player)
            if storage.guest_subject_for(ios_player):
                storage.move_guest_identity(ios_player, telegram_player)
            else:
                storage.move_apple_identity(ios_player, telegram_player)
        session = storage.create_api_session(telegram_player)
        payload = _me_json(telegram_player)
        payload["token"] = session
        return JSONResponse(payload)

    async def put_profile(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid json"}, status_code=400)
        profile = _parse_profile_body(body)
        if profile is None:
            return JSONResponse({"error": "invalid profile"}, status_code=400)
        storage.save_player_profile(player_id, profile)
        services.ensure_ntrp_seed(player_id)
        return JSONResponse(_me_json(player_id))

    async def skip_profile(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        storage.mark_profile_skipped(player_id)
        return JSONResponse(_me_json(player_id))

    async def patch_display_name(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid json"}, status_code=400)
        raw = body.get("display_name")
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            return JSONResponse({"error": "invalid display_name"}, status_code=400)
        if len(raw.strip()) > storage.DISPLAY_NAME_MAX:
            return JSONResponse({"error": "display_name too long"}, status_code=400)
        storage.set_player_display_name(player_id, raw)
        return JSONResponse(_me_json(player_id))

    async def app_code(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        code = storage.create_link_code(player_id, storage.LINK_IOS_TO_TG)
        return JSONResponse({"code": code, "expires_in": 600})

    async def create_job(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        try:
            environment = await asyncio.to_thread(
                premium_release.execution_environment, player_id, request.state.token
            )
        except PermissionError:
            return JSONResponse(
                {"error": "sandbox_execution_disabled"}, status_code=403
            )
        form = await request.form()
        upload = form.get("video")
        if upload is None:
            return JSONResponse({"error": "video required"}, status_code=400)
        stroke, strokes, look, comment, language_code = _parse_job_intake(form)
        suffix = ".mp4"
        filename = getattr(upload, "filename", "") or ""
        if "." in filename:
            suffix = "." + filename.rsplit(".", 1)[-1]
        ticket = await asyncio.to_thread(
            premium.reserve, player_id, "video", environment
        )
        if ticket is None or (
            ticket == "" and not await asyncio.to_thread(services.has_quota, player_id)
        ):
            return JSONResponse({"error": "quota"}, status_code=403)
        path = None
        cleaned = False
        try:
            data = await upload.read()
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                path = tmp.name
                tmp.write(data)
            video_context = {
                "stroke": stroke,
                "strokes": strokes,
            }
            if look:
                video_context["look"] = look
            if enqueue_ios_job is not None:
                job_id = await asyncio.to_thread(
                    sandbox_spend.run,
                    environment,
                    enqueue_ios_job,
                    player_id,
                    path,
                    video_context=video_context or None,
                    comment=comment or None,
                    language_code=language_code,
                )
            else:
                job_id = storage.create_review_job(
                    player_id,
                    video_file_id="ios:" + path,
                    language_code=language_code,
                    draft_text="",
                    stroke=stroke,
                    source_channel=storage.CHANNEL_IOS,
                )
            job = storage.get_review_job(job_id)
            await asyncio.to_thread(premium.settle, ticket, True)
            ticket = None
            background = None
            if after_ios_job is not None:

                async def _after_forum() -> None:
                    try:
                        await after_ios_job(job_id, player_id, path)
                    except Exception:
                        logger.exception("after_ios_job failed job_id=%s", job_id)
                    finally:
                        Path(path).unlink(missing_ok=True)

                background = BackgroundTask(_after_forum)
                cleaned = True
            return JSONResponse(_job_json(job), status_code=201, background=background)
        except sandbox_spend.BudgetUnavailable:
            return JSONResponse(
                {"error": "sandbox_budget_unavailable"}, status_code=503
            )
        finally:
            if not cleaned and path is not None:
                Path(path).unlink(missing_ok=True)
            if ticket:
                await asyncio.to_thread(premium.settle, ticket, False)

    async def list_jobs(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        open_only = request.query_params.get("open") == "1"
        jobs = storage.list_player_jobs(player_id, open_only=open_only)
        return JSONResponse({"jobs": [_job_json(j) for j in jobs]})

    async def get_job(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        job_id = int(request.path_params["job_id"])
        job = storage.get_review_job(job_id)
        if not job or int(job["user_id"]) != player_id:
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse(_job_json(job))

    async def dossier(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        return JSONResponse(services.dossier_payload(player_id))

    async def progress(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        rows = services.progress_scores(player_id, 90)
        return JSONResponse({"rows": rows})

    async def device_tokens(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        body = await request.json()
        token = (body.get("token") or "").strip()
        if not token:
            return JSONResponse({"error": "token required"}, status_code=400)
        storage.save_device_token(player_id, token)
        return Response(status_code=204)

    async def elaborate_job(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        job_id = int(request.path_params["job_id"])
        job = storage.get_review_job(job_id)
        if not job or int(job["user_id"]) != player_id:
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "json required"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "json required"}, status_code=400)
        lane = body.get("lane") or ""
        key = (body.get("key") or "").strip()
        if lane not in ("observation", "priority") or not key or len(key) > 800:
            return JSONResponse({"error": "lane and key required"}, status_code=400)
        report = (job.get("final_text") or "").strip() or (job.get("draft_text") or "")
        if not report or key not in report:
            return JSONResponse({"error": "unknown item"}, status_code=400)
        saved = storage.get_job_elaboration(job_id, lane, key)
        if saved:
            try:
                return JSONResponse({"text": services.normalize_elaboration(saved)})
            except ValueError:
                saved = None
        try:
            environment = await asyncio.to_thread(
                premium_release.execution_environment, player_id, request.state.token
            )
        except PermissionError:
            return JSONResponse(
                {"error": "sandbox_execution_disabled"}, status_code=403
            )
        block = services.elaboration_block(report, key)
        prompt = services.elaboration_prompt(
            lane, block, job.get("language_code") or "ru"
        )
        runner = elaborate or services.elaborate_report
        try:
            text = await asyncio.to_thread(
                sandbox_spend.run,
                environment,
                runner,
                player_id,
                report,
                prompt,
                job.get("language_code") or "ru",
                job.get("stroke") or "",
            )
            text = services.normalize_elaboration(text)
        except sandbox_spend.BudgetUnavailable:
            return JSONResponse(
                {"error": "sandbox_budget_unavailable"}, status_code=503
            )
        except ValueError:
            return JSONResponse({"error": "invalid elaboration"}, status_code=502)
        except Exception:
            logger.exception("elaboration failed job=%s", job_id)
            return JSONResponse({"error": "elaboration failed"}, status_code=502)
        stored = storage.save_job_elaboration(job_id, lane, key, text)
        return JSONResponse({"text": stored})

    gate = chat_gate or JobChatGate()

    def _job_for_player(request: Request, player_id: int):
        job_id = int(request.path_params["job_id"])
        job = storage.get_review_job(job_id)
        if not job or int(job["user_id"]) != player_id:
            return None
        return job

    async def list_job_messages(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        job = _job_for_player(request, player_id)
        if not job:
            return JSONResponse({"error": "not found"}, status_code=404)
        report = (job.get("final_text") or "").strip() or (
            job.get("draft_text") or ""
        ).strip()
        if not report:
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse({"messages": storage.list_job_messages(int(job["id"]))})

    async def post_job_message(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        job = _job_for_player(request, player_id)
        if not job:
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "json required"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "json required"}, status_code=400)
        raw = body.get("text")
        if not isinstance(raw, str):
            return JSONResponse({"error": "text required"}, status_code=400)
        text = raw.strip()
        if not text or len(text) > _CHAT_TEXT_LIMIT:
            return JSONResponse({"error": "text required"}, status_code=400)
        language = (body.get("language_code") or "").strip().lower()
        if language not in ("ru", "en"):
            return JSONResponse({"error": "language_code required"}, status_code=400)
        target = (body.get("target") or "ai").strip().lower()
        if target not in ("ai", "coach"):
            return JSONResponse({"error": "invalid target"}, status_code=400)
        report = (job.get("final_text") or "").strip() or (
            job.get("draft_text") or ""
        ).strip()
        if not report:
            return JSONResponse({"error": "not found"}, status_code=404)
        job_id = int(job["id"])
        if target == "coach":
            if forward_to_coach is None:
                return JSONResponse({"error": "coach unavailable"}, status_code=503)
            try:
                tg_msg_id = await forward_to_coach(player_id, job_id, text)
            except Exception:
                logger.exception("forward to coach failed job=%s", job_id)
                return JSONResponse({"error": "coach delivery failed"}, status_code=502)
            messages = storage.append_player_coach_message(
                job_id,
                text,
                telegram_message_id=tg_msg_id if isinstance(tg_msg_id, int) else None,
            )
            return JSONResponse({"messages": messages})
        try:
            environment = await asyncio.to_thread(
                premium_release.execution_environment, player_id, request.state.token
            )
        except PermissionError:
            return JSONResponse(
                {"error": "sandbox_execution_disabled"}, status_code=403
            )
        if not gate.try_enter(job_id):
            return JSONResponse({"error": "busy"}, status_code=409)
        ticket = None
        try:
            ticket = await asyncio.to_thread(
                premium.reserve, player_id, "ai", environment
            )
            if ticket is None:
                return JSONResponse({"error": "quota"}, status_code=403)
            history = storage.job_chat_history(job_id)
            runner = chat or services.answer_job_followup
            try:
                reply = await asyncio.to_thread(
                    sandbox_spend.run,
                    environment,
                    runner,
                    player_id,
                    report,
                    history,
                    text,
                    language,
                    job.get("stroke") or "",
                )
            except sandbox_spend.BudgetUnavailable:
                return JSONResponse(
                    {"error": "sandbox_budget_unavailable"}, status_code=503
                )
            except Exception:
                logger.exception("job chat failed job=%s", job_id)
                return JSONResponse({"error": "chat failed"}, status_code=502)
            reply = (reply or "").strip()
            if not reply:
                return JSONResponse({"error": "chat failed"}, status_code=502)
            messages = storage.append_job_chat_turn(job_id, text, reply)
            await asyncio.to_thread(premium.settle, ticket, True)
            ticket = None
            return JSONResponse({"messages": messages})
        finally:
            gate.leave(job_id)
            if ticket:
                await asyncio.to_thread(premium.settle, ticket, False)

    async def get_job_media(request: Request) -> Response:
        try:
            player_id = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        job = _job_for_player(request, player_id)
        if not job:
            return JSONResponse({"error": "not found"}, status_code=404)
        message_id = int(request.path_params["message_id"])
        msg = storage.get_job_message(int(job["id"]), message_id)
        if not msg or (msg.get("kind") or "") != "voice":
            return JSONResponse({"error": "not found"}, status_code=404)
        file_path = coach_media.resolve_media_path(msg.get("media_path") or "")
        if file_path is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(
            str(file_path),
            media_type=msg.get("media_mime") or "audio/mp4",
        )

    premium.initialize()

    async def premium_request(request: Request) -> Response:
        try:
            player = _bearer_player(request)
        except AuthError as exc:
            return JSONResponse({"error": str(exc)}, status_code=401)
        return await premium_release.handle(request, player)

    routes = [
        Route("/v1/premium", premium_request, methods=["GET"]),
        Route("/v1/premium/transactions", premium_request, methods=["POST"]),
        Route("/v1/premium/session", premium_request, methods=["POST"]),
        Route("/v1/premium/notifications", premium_release.handle, methods=["POST"]),
        Route(
            "/v1/premium/notifications/production",
            premium_release.handle,
            methods=["POST"],
        ),
        Route(
            "/v1/premium/notifications/sandbox",
            premium_release.handle,
            methods=["POST"],
        ),
        Route("/v1/premium/events", premium_request, methods=["POST"]),
        Route("/v1/auth/apple", auth_apple, methods=["POST"]),
        Route("/v1/auth/guest", auth_guest, methods=["POST"]),
        Route("/v1/me", me, methods=["GET"]),
        Route("/v1/me/logout", logout, methods=["POST"]),
        Route("/v1/me", delete_me, methods=["DELETE"]),
        Route("/v1/me/profile", put_profile, methods=["PUT"]),
        Route("/v1/me/profile/skip", skip_profile, methods=["POST"]),
        Route("/v1/me/display-name", patch_display_name, methods=["PATCH"]),
        Route("/v1/link/telegram", link_telegram, methods=["POST"]),
        Route("/v1/link/app-code", app_code, methods=["POST"]),
        Route("/v1/jobs", create_job, methods=["POST"]),
        Route("/v1/jobs", list_jobs, methods=["GET"]),
        Route("/v1/jobs/{job_id:int}", get_job, methods=["GET"]),
        Route("/v1/jobs/{job_id:int}/elaborations", elaborate_job, methods=["POST"]),
        Route("/v1/jobs/{job_id:int}/messages", list_job_messages, methods=["GET"]),
        Route("/v1/jobs/{job_id:int}/messages", post_job_message, methods=["POST"]),
        Route(
            "/v1/jobs/{job_id:int}/media/{message_id:int}",
            get_job_media,
            methods=["GET"],
        ),
        Route("/v1/dossier", dossier, methods=["GET"]),
        Route("/v1/progress", progress, methods=["GET"]),
        Route("/v1/device-tokens", device_tokens, methods=["POST"]),
    ]
    routes.extend(apple_link.build_routes(_bearer_player, AuthError))
    if servelab_routes is not None:
        routes.extend(servelab_routes)
    else:
        import servelab_api

        if servelab_api.is_enabled():
            routes.extend(servelab_api.build_routes(bearer_player=_bearer_player))
        if os.getenv("SERVE_PAIR_PLAYER_ID", "").strip():
            import serve_pairs

            routes.extend(serve_pairs.routes(_bearer_player))
    return Starlette(routes=routes)
