"""Tests for isolated /lab/v1/* ServeLab Auto endpoints (no paid calls)."""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

import http_api
import servelab_api
import servelab_schema
import storage

_FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _make_manifest(frame_ids=None, side="right", locale="ru"):
    ids = frame_ids if frame_ids is not None else [0, 10, 20]
    return {
        "schemaVersion": 1,
        "coordinates": {"width": 360, "height": 640, "origin": "topLeft", "z": "towardCameraPx"},
        "side": side,
        "locale": locale,
        "frames": [
            {
                "frameID": fid,
                "timeSeconds": round(fid / 60.0, 3),
                "mpSubset": [[180, 200, 0]] * 19,
                "ballHintXY": None,
                "flags": [],
            }
            for fid in ids
        ],
    }


def _make_files(manifest, jpeg_bytes=_FAKE_JPEG):
    data = {"manifest": json.dumps(manifest)}
    files = [
        (f"frame_{f['frameID']}", (f"f{f['frameID']}.jpg", jpeg_bytes, "image/jpeg"))
        for f in manifest["frames"]
    ]
    return data, files


def _make_valid_output(frame_ids, side="right"):
    return {
        "schemaVersion": 1,
        "coordinates": {"width": 360, "height": 640, "origin": "topLeft", "z": "towardCameraPx"},
        "side": side,
        "keyframes": [
            {
                "frameID": fid,
                "gripXY": [200.0, 220.0],
                "elbowXYZ": [190.0, 250.0, -4.0],
                "hoopXY": [210.0, 180.0],
                "hoopDeltaZ": -6.0,
                "twistDeg": 45.0,
                "ballXY": None,
                "confidence": {"grip": 0.9, "hoop": 0.8, "twist": 0.6},
                "flags": [],
            }
            for fid in frame_ids
        ],
        "events": [
            {"kind": "preparation", "frameID": frame_ids[0], "confidence": 1.0, "range": None},
            {"kind": "contact", "frameID": frame_ids[-1], "confidence": 0.82, "range": [frame_ids[-1], frame_ids[-1]]},
        ],
        "assessment": {
            "summary": "Одна попытка подачи.",
            "strengths": [{"text": "Высокая точка.", "frameIDs": [frame_ids[-1]]}],
            "improvements": [{"text": "Сравнить ритм.", "frameIDs": [frame_ids[0]]}],
            "focus": "Сохранить баланс.",
            "drills": [{"title": "Серия из 5", "steps": ["Снять сбоку"], "reps": "5", "criterion": "Стабильный контакт"}],
            "phaseCues": [{"kind": "contact", "frameID": frame_ids[-1], "text": "Проверьте соседей."}],
            "limitations": ["Струны размыты."],
        },
    }


def _provider_resp(payload_obj, model="gpt-6.3-astra", input_tokens=19376, write_tokens=19373, cached=0, output_tokens=2464, status="completed"):
    return {
        "model": model,
        "service_tier": "standard",
        "status": status,
        "usage": {
            "input_tokens": input_tokens,
            "input_tokens_details": {
                "cached_tokens": cached,
                "cache_write_tokens": write_tokens,
            },
            "output_tokens": output_tokens,
            "output_tokens_details": {"reasoning_tokens": 500},
        },
        "output": [
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": json.dumps(payload_obj, ensure_ascii=False)}
                ],
            }
        ],
    }


def _build_client(tmp_path: Path, provider_call, *, token="", max_frames=48, max_run_usd="0.50", daily_budget_usd="3.00", model="gpt-6.3-astra"):
    cfg = servelab_api.ServeLabConfig(
        enabled=True,
        token=token,
        openai_api_key="test-key-never-used",
        model=model,
        max_frames=max_frames,
        max_run_usd=Decimal(max_run_usd),
        daily_budget_usd=Decimal(daily_budget_usd),
        max_output_tokens=9000,
        retention_hours=168,
        db_path=tmp_path / "servelab.db",
    )
    routes = servelab_api.build_routes(
        bearer_player=http_api._bearer_player,
        provider_call=provider_call,
        config_override=cfg,
        db_path=tmp_path / "servelab.db",
    )
    app = http_api.create_app(verify_apple=lambda t: t, servelab_routes=routes)
    return TestClient(app)


def _wait_terminal(client: TestClient, run_id: str, headers: dict, timeout=3.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        r = client.get(f"/lab/v1/runs/{run_id}", headers=headers)
        assert r.status_code == 200
        last = r.json()
        if last["status"] in ("completed", "partial", "failed", "cancelled", "unknown"):
            return last
        time.sleep(0.02)
    return last


def test_pricing_matches_spec_section_9():
    a = servelab_schema.calculate_usage_cost(
        "gpt-6.3-astra",
        {
            "input_tokens": 14088,
            "input_tokens_details": {"cache_write_tokens": 14085, "cached_tokens": 0},
            "output_tokens": 7088,
            "output_tokens_details": {"reasoning_tokens": 1000},
        },
    )
    b = servelab_schema.calculate_usage_cost(
        "gpt-6.3-astra",
        {
            "input_tokens": 19376,
            "input_tokens_details": {"cache_write_tokens": 19373, "cached_tokens": 0},
            "output_tokens": 2464,
        },
    )
    c = servelab_schema.calculate_usage_cost(
        "gpt-6.3-astra",
        {
            "input_tokens": 10489,
            "input_tokens_details": {"cache_write_tokens": 10486, "cached_tokens": 0},
            "output_tokens": 2141,
        },
    )
    assert a["usd"] == "0.424394"
    assert b["usd"] == "0.292314"
    assert c["usd"] == "0.190524"

    unknown = servelab_schema.calculate_usage_cost("gpt-unknown-model", {"input_tokens": 100, "output_tokens": 10})
    assert unknown["usd"] is None
    assert unknown["priceStatus"] == "unknown_tariff"

    long_ctx = servelab_schema.calculate_usage_cost(
        "gpt-6.3-astra",
        {
            "input_tokens": 300_000,
            "input_tokens_details": {"cached_tokens": 100_000, "cache_write_tokens": 0},
            "output_tokens": 1_000,
        },
    )
    assert long_ctx["tier"] == "standard:long"
    # 200k * 16 + 100k * 0.8 + 1k * 60 = 3_200_000 + 80_000 + 60_000 = 3_340_000 / 1e6 = 3.340000
    assert long_ctx["usd"] == "3.340000"


def test_routes_not_mounted_when_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("SERVELAB_ENABLED", raising=False)
    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        app = http_api.create_app(verify_apple=lambda t: t)
        client = TestClient(app)
        assert client.get("/lab/v1/config").status_code == 404
        assert client.post("/lab/v1/runs").status_code == 404


def test_auth_modes_and_config(tmp_path):
    async def unused(_key, _payload):
        raise AssertionError("should not call provider")

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client_token = _build_client(tmp_path, unused, token="secret-lab")
        assert client_token.get("/lab/v1/config").status_code == 401
        ok = client_token.get("/lab/v1/config", headers={"X-ServeLab-Token": "secret-lab"})
        assert ok.status_code == 200
        assert ok.json()["authMode"] == "lab_token"

        client_bearer = _build_client(tmp_path, unused, token="")
        assert client_bearer.get("/lab/v1/config").status_code == 401
        auth = client_bearer.post("/v1/auth/apple", json={"identity_token": "sub-lab-1"})
        bearer = {"Authorization": "Bearer " + auth.json()["token"]}
        ok2 = client_bearer.get("/lab/v1/config", headers=bearer)
        assert ok2.status_code == 200
        assert ok2.json()["authMode"] == "session_bearer"


def test_run_lifecycle_idempotency_and_conflict(tmp_path):
    calls = []

    async def fake_provider(_key, payload):
        calls.append(payload)
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, fake_provider, token="t1")
        headers = {"X-ServeLab-Token": "t1", "Idempotency-Key": "idem-1"}
        manifest = _make_manifest([0, 10, 20])
        data, files = _make_files(manifest)

        r1 = client.post("/lab/v1/runs", headers=headers, data=data, files=files)
        assert r1.status_code == 202
        run_id = r1.json()["runID"]

        snap = _wait_terminal(client, run_id, {"X-ServeLab-Token": "t1"})
        assert snap["status"] == "completed"
        assert snap["costUSD"] == "0.292314"
        assert snap["priceStatus"] == "estimated_from_usage"
        assert len(snap["result"]["keyframes"]) == 3
        assert len(calls) == 1

        # Exact replay -> 200, no extra provider call
        r2 = client.post("/lab/v1/runs", headers=headers, data=data, files=files)
        assert r2.status_code == 200
        assert r2.json()["runID"] == run_id
        assert len(calls) == 1

        # Same key, different payload -> 409 conflict
        data_diff, files_diff = _make_files(_make_manifest([0, 10, 21]))
        r3 = client.post("/lab/v1/runs", headers=headers, data=data_diff, files=files_diff)
        assert r3.status_code == 409


def test_budget_caps_and_validation(tmp_path):
    async def fake_provider(_key, _payload):
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, fake_provider, token="t2", max_frames=3, max_run_usd="0.50", daily_budget_usd="0.30")
        headers = {"X-ServeLab-Token": "t2", "Idempotency-Key": "bad-jpeg"}
        data, files = _make_files(_make_manifest([0, 10]), jpeg_bytes=b"NOTAJPEG")
        assert client.post("/lab/v1/runs", headers=headers, data=data, files=files).status_code == 400

        data4, files4 = _make_files(_make_manifest([0, 1, 2, 3]))
        headers4 = {"X-ServeLab-Token": "t2", "Idempotency-Key": "too-many"}
        assert client.post("/lab/v1/runs", headers=headers4, data=data4, files=files4).status_code == 400

        # Valid 3 frames exceeds daily budget 0.30 (reservation is ~0.2735 -> ok once, second rejected).
        data_ok, files_ok = _make_files(_make_manifest([0, 10, 20]))
        r_ok = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t2", "Idempotency-Key": "ok-1"}, data=data_ok, files=files_ok)
        assert r_ok.status_code == 202
        _wait_terminal(client, r_ok.json()["runID"], {"X-ServeLab-Token": "t2"})
        r_cap = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t2", "Idempotency-Key": "ok-2"}, data=data_ok, files=files_ok)
        assert r_cap.status_code == 402


def test_corrupted_geometry_marks_partial_and_keeps_text(tmp_path):
    bad = _make_valid_output([0, 10, 20])
    bad["keyframes"][1]["hoopXY"] = [99999.0, -99999.0]

    async def fake_provider(_key, _payload):
        return _provider_resp(bad)

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, fake_provider, token="t3")
        data, files = _make_files(_make_manifest([0, 10, 20]))
        r = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t3", "Idempotency-Key": "partial-1"}, data=data, files=files)
        assert r.status_code == 202
        snap = _wait_terminal(client, r.json()["runID"], {"X-ServeLab-Token": "t3"})
        assert snap["status"] == "partial"
        assert snap["result"]["assessment"]["summary"] == "Одна попытка подачи."
        assert snap["result"]["keyframes"][1]["hoopXY"] is None
        assert any("out_of_bounds" in w for w in snap["warnings"])


def test_provider_timeout_and_5xx_do_not_retry(tmp_path):
    attempts = []

    async def timeout_provider(_key, _payload):
        attempts.append("timeout")
        raise httpx.ReadTimeout("timed out")

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, timeout_provider, token="t4")
        data, files = _make_files(_make_manifest([0, 10, 20]))
        r = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t4", "Idempotency-Key": "to-1"}, data=data, files=files)
        snap = _wait_terminal(client, r.json()["runID"], {"X-ServeLab-Token": "t4"})
        assert snap["status"] == "unknown"
        assert snap["billingMayStillApply"] is True
        assert attempts == ["timeout"]

    attempts2 = []

    async def err500_provider(_key, _payload):
        attempts2.append("500")
        raise servelab_api.ProviderHTTPError(500, "internal")

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, err500_provider, token="t5")
        data, files = _make_files(_make_manifest([0, 10, 20]))
        r = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t5", "Idempotency-Key": "e500"})
        assert r.status_code == 400  # missing data/files sanity check skipped below
        r = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t5", "Idempotency-Key": "e500"}, data=data, files=files)
        snap = _wait_terminal(client, r.json()["runID"], {"X-ServeLab-Token": "t5"})
        assert snap["status"] == "failed"
        assert snap["billingMayStillApply"] is True
        assert attempts2 == ["500"]


def test_cancel_after_provider_start_marks_billing_may_apply(tmp_path):
    import asyncio

    async def slow_provider(_key, _payload):
        await asyncio.sleep(5.0)
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, slow_provider, token="t6")
        data, files = _make_files(_make_manifest([0, 10, 20]))
        r = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "t6", "Idempotency-Key": "c-1"}, data=data, files=files)
        run_id = r.json()["runID"]
        time.sleep(0.05)
        cancel = client.post(f"/lab/v1/runs/{run_id}/cancel", headers={"X-ServeLab-Token": "t6"})
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"
        assert cancel.json()["billingMayStillApply"] is True


def _make_review_files(parent_run_id: str, frame_ids: list[int], jpeg_bytes: bytes = b"\xff\xd8\xff\xe0TESTJPEG"):
    manifest = {
        "schemaVersion": 1,
        "parentRunID": parent_run_id,
        "parentMotionSHA256": "abc123def456",
        "coordinates": {"width": 360, "height": 640, "origin": "topLeft", "z": "towardCameraPx"},
        "side": "right",
        "locale": "ru",
        "frames": [
            {
                "frameID": fid,
                "timeSeconds": round(fid / 60.0, 4),
                "reasons": ["low_hoop_conf"],
                "current": {"hoopXY": [180.0, 220.0], "twistDeg": 30.0},
            }
            for fid in frame_ids
        ],
    }
    files = {}
    for fid in frame_ids:
        files[f"raw_{fid}"] = (f"raw_{fid}.jpg", jpeg_bytes, "image/jpeg")
        files[f"overlay_{fid}"] = (f"overlay_{fid}.jpg", jpeg_bytes, "image/jpeg")
    return {"manifest": json.dumps(manifest)}, files


def test_review_lifecycle_validation_and_no_second_review_loop(tmp_path):
    calls = []

    async def fake_provider(_key, payload):
        calls.append(payload)
        schema_name = payload.get("text", {}).get("format", {}).get("name")
        if schema_name == "servelab_review":
            return _provider_resp({
                "schemaVersion": 1,
                "parentRunID": "lab-parent-1",
                "noChangesNeeded": False,
                "summary": "Уточнён обод на кадре 20.",
                "patches": [
                    {
                        "frameID": 20,
                        "field": "hoopXY",
                        "xy": [186.0, 212.0],
                        "xyz": None,
                        "scalar": None,
                        "eventKind": None,
                        "eventFrameID": None,
                        "confidence": 0.91,
                        "reason": "Обод выше на 8 px.",
                    },
                    {
                        "frameID": 999,
                        "field": "hoopXY",
                        "xy": [100.0, 100.0],
                        "xyz": None,
                        "scalar": None,
                        "eventKind": None,
                        "eventFrameID": None,
                        "confidence": 0.8,
                        "reason": "Должен быть отфильтрован (вне окна).",
                    },
                ],
            })
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, fake_provider, token="t7")
        headers = {"X-ServeLab-Token": "t7"}

        # First create an Auto run.
        data_a, files_a = _make_files(_make_manifest([0, 10, 20]))
        r_auto = client.post("/lab/v1/runs", headers={**headers, "Idempotency-Key": "auto-for-rev"}, data=data_a, files=files_a)
        assert r_auto.status_code == 202
        auto_id = r_auto.json()["runID"]
        _wait_terminal(client, auto_id, headers)

        # Now run S4 Review on that Auto run.
        data_r, files_r = _make_review_files(auto_id, [10, 20])
        r_rev = client.post(
            f"/lab/v1/runs/{auto_id}/review",
            headers={**headers, "Idempotency-Key": "rev-1"},
            data=data_r,
            files=files_r,
        )
        assert r_rev.status_code == 202
        rev_id = r_rev.json()["runID"]
        assert rev_id.startswith("rev-")
        snap = _wait_terminal(client, rev_id, headers)
        assert snap["status"] == "completed"
        assert snap["mode"] == "auto_review"
        assert snap["parentRunID"] == auto_id
        # Out-of-window frame 999 must be filtered out; frame 20 patch kept.
        assert len(snap["result"]["patches"]) == 1
        assert snap["result"]["patches"][0]["frameID"] == 20
        assert any("out_of_window_frame:999" in w for w in snap["warnings"])

        # Idempotent replay returns 200 without another provider call.
        r_replay = client.post(
            f"/lab/v1/runs/{auto_id}/review",
            headers={**headers, "Idempotency-Key": "rev-1"},
            data=data_r,
            files=files_r,
        )
        assert r_replay.status_code == 200
        assert r_replay.json()["runID"] == rev_id
        assert len(calls) == 2

        # Second Review on a Review run must be forbidden (400 review_loop_forbidden).
        data_r2, files_r2 = _make_review_files(rev_id, [10, 20])
        r_loop = client.post(
            f"/lab/v1/runs/{rev_id}/review",
            headers={**headers, "Idempotency-Key": "rev-loop"},
            data=data_r2,
            files=files_r2,
        )
        assert r_loop.status_code == 400
        assert r_loop.json()["errorCode"] == "review_loop_forbidden"
