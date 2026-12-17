from pathlib import Path
from unittest.mock import patch

import services
import storage
from analyzer import AnalysisResult
from pricing import Usage


def _tmp_db(tmp_path: Path):
    return patch.object(storage, "DB_PATH", tmp_path / "t.db")


def test_progress_scores_via_services(tmp_path):
    with _tmp_db(tmp_path):
        storage.save_session(
            1,
            "## Краткое резюме\na\n",
            scores={"footwork": 5, "contact": 4},
            focus="x",
            stroke="forehand",
        )
        rows = services.progress_scores(1, 90)
        assert len(rows) == 1
        assert rows[0]["scores"]["footwork"] == 5


def test_report_payload_parses_scores():
    text = (
        "## Краткое резюме\nok\n\n"
        "## Следующее видео\nfilm\n\n"
        '```json\n{"scores": {"footwork": 6, "contact": 7}, "findings": [{"problem": "P", "recommendation": "R"}]}\n```\n'
    )
    payload = services.report_payload(text)
    assert payload["scores"]["footwork"] == 6
    assert payload["markdown"]
    assert payload["summary"] == "ok"
    assert payload["next_video"] == "film"
    assert payload["findings"][0]["recommendation"] == "R"


def test_memory_drill_ids_union_top_level_and_findings():
    result = AnalysisResult(
        text=(
            "## Краткое резюме\nok\n```json\n"
            '{"drills":["count-for-more-time"],"findings":[{"problem":"поздно",'
            '"recommendation":"раньше","drill_ids":["unit-turn-shadow",'
            '"count-for-more-time"]}]}\n```'
        ),
        usage=Usage(),
        model="m",
    )
    prepared = services.prepare_report(result, {"stroke": "forehand"})
    assert prepared.memory_drill_ids == ["count-for-more-time", "unit-turn-shadow"]


def test_prepare_and_enqueue_review(tmp_path):
    with _tmp_db(tmp_path):
        result = AnalysisResult(
            text="## Краткое резюме\nhello\n",
            usage=Usage(),
            model="m",
        )
        prepared = services.prepare_report(result, {"stroke": "serve"})
        assert prepared.stroke == "serve"
        services.save_analysis_session(3, prepared, "ru")
        job_id = services.enqueue_review(
            3,
            prepared,
            language_code="ru",
            video_file_id="fid",
            video_mime="video/mp4",
        )
        job = storage.get_review_job(job_id)
        assert job["user_id"] == 3
        assert job["stroke"] == "serve"
        assert job["video_file_id"] == "fid"


def _phase_breakdown(phases: tuple) -> dict:
    return {
        "overall_score": 7.4,
        "level_label": "Club",
        "fix_first": "Turn earlier",
        "phases": [
            {
                "phase": name,
                "score": 7.0,
                "verdict": "Good",
                "cue": f"{name} cue.",
            }
            for name in phases
        ],
    }


def test_prepare_report_keeps_phase_breakdown_for_drive_and_serve():
    ground = _phase_breakdown(
        (
            "ready",
            "unit_turn",
            "backswing",
            "forward_swing",
            "contact",
            "follow_through",
        )
    )
    serve = _phase_breakdown(
        ("ready", "toss", "trophy", "racket_drop", "contact", "follow_through")
    )
    for stroke, breakdown in (
        ("forehand", ground),
        ("backhand", ground),
        ("serve", serve),
    ):
        prepared = services.prepare_report(
            AnalysisResult(
                text="## Краткое резюме\nok\n",
                usage=Usage(),
                model="m",
                raw_json={"phase_breakdown": breakdown},
            ),
            {"stroke": stroke},
        )
        assert prepared.phase_breakdown == breakdown

    volley = services.prepare_report(
        AnalysisResult(
            text="## Краткое резюме\nok\n",
            usage=Usage(),
            model="m",
            raw_json={"phase_breakdown": ground},
        ),
        {"stroke": "volley"},
    )
    assert volley.phase_breakdown is None


def test_get_plan_delegates(tmp_path):
    with _tmp_db(tmp_path):
        plan = services.get_plan(1)
        assert plan.analyses_left >= 0
