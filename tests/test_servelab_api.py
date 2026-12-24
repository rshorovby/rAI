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

_FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xc0\x00\x0b\x08\x02\x80\x01\x68\x01\x01\x11\x00\xff\xd9"


def _make_fake_jpeg(width: int = 360, height: int = 640) -> bytes:
    header = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = (
        b"\xff\xc0\x00\x0b\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x01\x01\x11\x00"
    )
    return header + sof0 + b"\xff\xd9"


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
        "service_tier": "default",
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


def _build_client(
    tmp_path: Path,
    provider_call,
    *,
    token="",
    max_frames=48,
    max_run_usd="0.50",
    daily_budget_usd="3.00",
    model="gpt-6.3-astra",
    max_output_tokens=9000,
    review_max_run_usd="0.30",
    review_max_output_tokens=4500,
    count_tokens=None,
):
    cfg = servelab_api.ServeLabConfig(
        enabled=True,
        token=token,
        openai_api_key="test-key-never-used",
        model=model,
        max_frames=max_frames,
        max_run_usd=Decimal(max_run_usd),
        daily_budget_usd=Decimal(daily_budget_usd),
        max_output_tokens=max_output_tokens,
        retention_hours=168,
        db_path=tmp_path / "servelab.db",
        review_max_run_usd=Decimal(review_max_run_usd),
        review_max_output_tokens=review_max_output_tokens,
    )
    async def fake_count(_key, payload):
        return 10000 if payload["text"]["format"]["name"] == "servelab_review" else 19376

    routes = servelab_api.build_routes(
        count_tokens=count_tokens or fake_count,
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
    for details in [
        {"input_tokens_details": {"cache_write_tokens": 26001}},
        {"input_tokens_details": {"cached_tokens": 26000, "cache_write_tokens": 1}},
        {"input_tokens_details": {"cached_tokens": -1}},
        {"output_tokens_details": {"reasoning_tokens": 6001}},
        {"output_tokens_details": "invalid"},
    ]:
        invalid = servelab_schema.calculate_usage_cost(
            "gpt-6.3-astra", {"input_tokens": 26000, "output_tokens": 6000, **details}
        )
        assert invalid["priceStatus"] == "unknown_usage" and invalid["usd"] is None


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
        client = _build_client(tmp_path, fake_provider, token="t2", max_frames=3, max_run_usd="0.50", daily_budget_usd="0.50")
        headers = {"X-ServeLab-Token": "t2", "Idempotency-Key": "bad-jpeg"}
        data, files = _make_files(_make_manifest([0, 10]), jpeg_bytes=b"NOTAJPEG")
        assert client.post("/lab/v1/runs", headers=headers, data=data, files=files).status_code == 400

        data4, files4 = _make_files(_make_manifest([0, 1, 2, 3]))
        headers4 = {"X-ServeLab-Token": "t2", "Idempotency-Key": "too-many"}
        assert client.post("/lab/v1/runs", headers=headers4, data=data4, files=files4).status_code == 400

        # Valid 3 frames reserves input + full max_output_tokens (~0.391 USD <= 0.50 daily -> ok once, second rejected).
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


def _make_review_files(
    parent_run_id: str,
    frame_ids: list[int],
    parent_result_sha: str,
    parent_motion_sha: str = "a" * 64,
    jpeg_bytes: bytes = _FAKE_JPEG,
):
    manifest = {
        "schemaVersion": 1,
        "parentRunID": parent_run_id,
        "parentResultSHA256": parent_result_sha,
        "parentMotionSHA256": parent_motion_sha,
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
        auto_snap = _wait_terminal(client, auto_id, headers)
        assert auto_snap["resultSHA256"]

        # Now run S4 Review on that Auto run.
        data_r, files_r = _make_review_files(auto_id, [10, 20], auto_snap["resultSHA256"])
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
        data_r2, files_r2 = _make_review_files(rev_id, [10, 20], snap["resultSHA256"])
        r_loop = client.post(
            f"/lab/v1/runs/{rev_id}/review",
            headers={**headers, "Idempotency-Key": "rev-loop"},
            data=data_r2,
            files=files_r2,
        )
        assert r_loop.status_code == 400
        assert r_loop.json()["errorCode"] == "review_loop_forbidden"


def test_42_frames_fits_default_run_cap_and_caps_provider_output_tokens(tmp_path):
    captured = []

    async def fake_provider(_key, payload):
        captured.append(payload)
        out_cap = payload["max_output_tokens"]
        return _provider_resp(
            _make_valid_output(list(range(42))),
            input_tokens=20900,
            write_tokens=20900,
            output_tokens=out_cap,
        )

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        async def count(_key, payload):
            return 20900

        client = _build_client(tmp_path, fake_provider, token="t-42", count_tokens=count)
        headers = {"X-ServeLab-Token": "t-42"}
        data, files = _make_files(_make_manifest(list(range(42))), jpeg_bytes=_make_fake_jpeg(360, 640))
        r = client.post("/lab/v1/runs", headers={**headers, "Idempotency-Key": "auto-42"}, data=data, files=files)
        assert r.status_code == 202
        reserved = Decimal(r.json()["reservedUSD"])
        assert reserved <= Decimal("0.50")
        snap = _wait_terminal(client, r.json()["runID"], headers)
        assert snap["status"] == "completed"
        assert len(captured) == 1
        sent_cap = captured[0]["max_output_tokens"]
        assert 4000 <= sent_cap < 9000
        assert Decimal(snap["costUSD"]) <= Decimal("0.50")


def test_input_dimension_and_nonstandard_output_cap_budget_enforcement(tmp_path):
    captured = []

    async def fake_provider(_key, payload):
        captured.append(payload)
        schema_name = payload.get("text", {}).get("format", {}).get("name")
        if schema_name == "servelab_review":
            return _provider_resp({
                "schemaVersion": 1,
                "parentRunID": "p",
                "noChangesNeeded": True,
                "summary": "ok",
                "patches": [],
            })
        return _provider_resp(_make_valid_output([0, 10, 20]))

    # 1. Oversized JPEGs (> max side / budget) rejected before provider call.
    with patch.object(storage, "DB_PATH", tmp_path / "d1.db"):
        async def oversized_count(_key, payload):
            return 90000

        client = _build_client(tmp_path, fake_provider, token="tb", count_tokens=oversized_count)
        data_bad_dim, files_bad_dim = _make_files(_make_manifest([0, 10]), jpeg_bytes=_make_fake_jpeg(1600, 1600))
        r_dim = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "tb", "Idempotency-Key": "dim-1"}, data=data_bad_dim, files=files_bad_dim)
        assert r_dim.status_code == 400
        assert r_dim.json()["errorCode"] == "invalid_frame_dimensions"

        # 42 frames at 1024x1024 exceeds $0.50 cap before provider call.
        data_big, files_big = _make_files(_make_manifest(list(range(42))), jpeg_bytes=_make_fake_jpeg(1024, 1024))
        r_big = client.post("/lab/v1/runs", headers={"X-ServeLab-Token": "tb", "Idempotency-Key": "big-42"}, data=data_big, files=files_big)
        assert r_big.status_code == 402
        assert r_big.json()["errorCode"] == "budget_exceeded"
        assert len(captured) == 0

    # 2. Non-standard max_output_tokens=12000 with $1.00 reserves full 12000 without silent 6000 truncation.
    with patch.object(storage, "DB_PATH", tmp_path / "d2.db"):
        client2 = _build_client(
            tmp_path / "d2",
            fake_provider,
            token="tb2",
            max_output_tokens=12000,
            max_run_usd="1.00",
            review_max_output_tokens=8000,
            review_max_run_usd="0.60",
        )
        headers2 = {"X-ServeLab-Token": "tb2"}
        data_ok, files_ok = _make_files(_make_manifest([0, 10, 20]))
        r_auto = client2.post("/lab/v1/runs", headers={**headers2, "Idempotency-Key": "ns-auto"}, data=data_ok, files=files_ok)
        assert r_auto.status_code == 202
        assert Decimal(r_auto.json()["reservedUSD"]) > Decimal("0.48")
        auto_snap = _wait_terminal(client2, r_auto.json()["runID"], headers2)
        assert captured[-1]["max_output_tokens"] == 12000

        # Review with review_max_output_tokens=8000 and $0.60 reserves full 8000 (not truncated at 4500).
        data_rev, files_rev = _make_review_files(auto_snap["runID"], [10, 20], auto_snap["resultSHA256"])
        r_rev = client2.post(
            f"/lab/v1/runs/{auto_snap['runID']}/review",
            headers={**headers2, "Idempotency-Key": "ns-rev"},
            data=data_rev,
            files=files_rev,
        )
        assert r_rev.status_code == 202
        assert Decimal(r_rev.json()["reservedUSD"]) > Decimal("0.32")
        _wait_terminal(client2, r_rev.json()["runID"], headers2)
        assert captured[-1]["max_output_tokens"] == 8000

    # 3. Review with review_max_output_tokens=8000 and $0.30 caps provider payload below 8000.
    with patch.object(storage, "DB_PATH", tmp_path / "d3.db"):
        client3 = _build_client(
            tmp_path / "d3",
            fake_provider,
            token="tb3",
            review_max_output_tokens=8000,
            review_max_run_usd="0.30",
        )
        headers3 = {"X-ServeLab-Token": "tb3"}
        data_ok3, files_ok3 = _make_files(_make_manifest([0, 10, 20]))
        r_auto3 = client3.post("/lab/v1/runs", headers={**headers3, "Idempotency-Key": "ns-auto3"}, data=data_ok3, files=files_ok3)
        auto_snap3 = _wait_terminal(client3, r_auto3.json()["runID"], headers3)
        data_rev3, files_rev3 = _make_review_files(auto_snap3["runID"], [10, 20], auto_snap3["resultSHA256"])
        r_rev3 = client3.post(
            f"/lab/v1/runs/{auto_snap3['runID']}/review",
            headers={**headers3, "Idempotency-Key": "ns-rev3"},
            data=data_rev3,
            files=files_rev3,
        )
        assert r_rev3.status_code == 202
        assert Decimal(r_rev3.json()["reservedUSD"]) <= Decimal("0.30")
        _wait_terminal(client3, r_rev3.json()["runID"], headers3)
        assert captured[-1]["max_output_tokens"] < 8000


def test_missing_usage_keeps_unknown_cost_and_retains_ledger_reservation(tmp_path):
    async def no_usage_provider(_key, _payload):
        return {
            "model": "gpt-6.3-astra",
            "service_tier": "default",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(_make_valid_output([0, 10, 20]))}],
                }
            ],
        }

    unknown = servelab_schema.calculate_usage_cost("gpt-6.3-astra", None)
    assert unknown["usd"] is None
    assert unknown["priceStatus"] == "unknown_usage"

    zero_usage = servelab_schema.calculate_usage_cost("gpt-6.3-astra", {"input_tokens": 0, "output_tokens": 0})
    assert zero_usage["usd"] is None
    assert zero_usage["priceStatus"] == "unknown_usage"

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, no_usage_provider, token="t-unk")
        headers = {"X-ServeLab-Token": "t-unk"}
        data, files = _make_files(_make_manifest([0, 10, 20]))
        r = client.post("/lab/v1/runs", headers={**headers, "Idempotency-Key": "unk-1"}, data=data, files=files)
        assert r.status_code == 202
        reserved = Decimal(r.json()["reservedUSD"])
        snap = _wait_terminal(client, r.json()["runID"], headers)
        assert snap["status"] == "completed"
        assert snap["costUSD"] is None
        assert snap["priceStatus"] == "unknown_usage"
        assert snap["billingMayStillApply"] is True
        cfg_resp = client.get("/lab/v1/config", headers=headers)
        assert Decimal(cfg_resp.json()["dailySpentUSD"]) == reserved


def test_concurrent_runs_enforce_daily_budget_atomically(tmp_path):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    calls = []

    async def slow_provider(_key, _payload):
        calls.append(1)
        await asyncio.sleep(0.1)
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, slow_provider, token="t-conc", daily_budget_usd="0.50")
        data, files = _make_files(_make_manifest([0, 10, 20]))

        def submit(key: str):
            return client.post(
                "/lab/v1/runs",
                headers={"X-ServeLab-Token": "t-conc", "Idempotency-Key": key},
                data=data,
                files=files,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(submit, "conc-1")
            f2 = pool.submit(submit, "conc-2")
            r1, r2 = f1.result(), f2.result()

        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [202, 402]
        winner = r1 if r1.status_code == 202 else r2
        _wait_terminal(client, winner.json()["runID"], {"X-ServeLab-Token": "t-conc"})
        assert len(calls) == 1


def test_fetch_run_by_idempotency_key_recovers_auto_and_review_without_recomputing(tmp_path):
    calls = []

    async def fake_provider(_key, payload):
        calls.append(payload)
        schema_name = payload.get("text", {}).get("format", {}).get("name")
        if schema_name == "servelab_review":
            return _provider_resp({
                "schemaVersion": 1,
                "parentRunID": "p",
                "noChangesNeeded": True,
                "summary": "ok",
                "patches": [],
            })
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, fake_provider, token="")
        auth1 = client.post("/v1/auth/apple", json={"identity_token": "owner-a"}).json()["token"]
        auth2 = client.post("/v1/auth/apple", json={"identity_token": "owner-b"}).json()["token"]
        h1 = {"Authorization": f"Bearer {auth1}"}
        h2 = {"Authorization": f"Bearer {auth2}"}

        data_a, files_a = _make_files(_make_manifest([0, 10, 20]))
        r_auto = client.post("/lab/v1/runs", headers={**h1, "Idempotency-Key": "key-auto-1"}, data=data_a, files=files_a)
        assert r_auto.status_code == 202
        auto_snap = _wait_terminal(client, r_auto.json()["runID"], h1)

        by_key = client.get("/lab/v1/runs/by-key/key-auto-1", headers=h1)
        assert by_key.status_code == 200
        assert by_key.json()["runID"] == auto_snap["runID"]
        assert client.get("/lab/v1/runs/by-key/key-auto-1", headers=h2).status_code == 404
        assert client.get("/lab/v1/runs/by-key/unknown-key", headers=h1).status_code == 404

        data_r, files_r = _make_review_files(auto_snap["runID"], [10, 20], auto_snap["resultSHA256"])
        r_rev = client.post(
            f"/lab/v1/runs/{auto_snap['runID']}/review",
            headers={**h1, "Idempotency-Key": "key-rev-1"},
            data=data_r,
            files=files_r,
        )
        assert r_rev.status_code == 202
        rev_snap = _wait_terminal(client, r_rev.json()["runID"], h1)

        rev_by_key = client.get("/lab/v1/runs/by-key/key-rev-1", headers=h1)
        assert rev_by_key.status_code == 200
        assert rev_by_key.json()["runID"] == rev_snap["runID"]
        assert rev_by_key.json()["mode"] == "auto_review"
        assert len(calls) == 2


def test_review_rejects_missing_foreign_expired_unready_and_mismatched_parent(tmp_path):
    calls = []

    async def fake_provider(_key, _payload):
        calls.append(1)
        return _provider_resp(_make_valid_output([0, 10, 20]))

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        db_path = tmp_path / "servelab.db"
        client = _build_client(tmp_path, fake_provider, token="")
        auth1 = client.post("/v1/auth/apple", json={"identity_token": "parent-owner"}).json()["token"]
        auth2 = client.post("/v1/auth/apple", json={"identity_token": "other-owner"}).json()["token"]
        h1 = {"Authorization": f"Bearer {auth1}"}
        h2 = {"Authorization": f"Bearer {auth2}"}

        # Missing parent -> 404 before provider
        d_miss, f_miss = _make_review_files("missing-parent", [10], "b" * 64)
        r_miss = client.post("/lab/v1/runs/missing-parent/review", headers={**h1, "Idempotency-Key": "rm1"}, data=d_miss, files=f_miss)
        assert r_miss.status_code == 404
        assert r_miss.json()["errorCode"] == "parent_not_found"

        # Seed valid auto parent for owner 1
        data_a, files_a = _make_files(_make_manifest([0, 10, 20]))
        r_auto = client.post("/lab/v1/runs", headers={**h1, "Idempotency-Key": "pa-1"}, data=data_a, files=files_a)
        auto_snap = _wait_terminal(client, r_auto.json()["runID"], h1)
        assert len(calls) == 1

        # Foreign owner -> 404
        d_for, f_for = _make_review_files(auto_snap["runID"], [10], auto_snap["resultSHA256"])
        r_for = client.post(f"/lab/v1/runs/{auto_snap['runID']}/review", headers={**h2, "Idempotency-Key": "rf1"}, data=d_for, files=f_for)
        assert r_for.status_code == 404
        assert r_for.json()["errorCode"] == "parent_not_found"

        # Wrong parentResultSHA256 -> 409 parent_version_mismatch
        d_bad_sha, f_bad_sha = _make_review_files(auto_snap["runID"], [10], "0" * 64)
        r_bad_sha = client.post(f"/lab/v1/runs/{auto_snap['runID']}/review", headers={**h1, "Idempotency-Key": "rbs1"}, data=d_bad_sha, files=f_bad_sha)
        assert r_bad_sha.status_code == 409
        assert r_bad_sha.json()["errorCode"] == "parent_version_mismatch"

        # Invalid parentMotionSHA256 -> 400
        d_bad_m, f_bad_m = _make_review_files(auto_snap["runID"], [10], auto_snap["resultSHA256"], parent_motion_sha="not-hex")
        r_bad_m = client.post(f"/lab/v1/runs/{auto_snap['runID']}/review", headers={**h1, "Idempotency-Key": "rbm1"}, data=d_bad_m, files=f_bad_m)
        assert r_bad_m.status_code == 400

        # Unready parent (processing) -> 409 parent_not_ready
        import sqlite3
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            """INSERT INTO servelab_runs (
                run_id, owner_scope, idempotency_key, request_hash, status, stage, model,
                tariff_date, reserved_usd, created_at, updated_at, expires_at, mode
            ) VALUES (?, ?, ?, ?, 'processing', 'queued', 'gpt-6.3-astra', '2026-12-23', '0.1', ?, ?, ?, 'auto')""",
            ("lab-proc", auto_snap_owner(db_path, auto_snap["runID"]), "k-proc", "h-proc", time.time(), time.time(), time.time() + 3600),
        )
        # Expired parent -> 410 parent_expired
        conn.execute(
            """INSERT INTO servelab_runs (
                run_id, owner_scope, idempotency_key, request_hash, status, stage, model,
                tariff_date, reserved_usd, result_json, result_sha256, created_at, updated_at, expires_at, mode
            ) VALUES (?, ?, ?, ?, 'completed', 'done', 'gpt-6.3-astra', '2026-12-23', '0.1', '{}', ?, ?, ?, ?, 'auto')""",
            ("lab-exp", auto_snap_owner(db_path, auto_snap["runID"]), "k-exp", "h-exp", "c" * 64, time.time() - 7200, time.time() - 7200, time.time() - 60),
        )
        conn.commit()
        conn.close()

        d_proc, f_proc = _make_review_files("lab-proc", [10], "c" * 64)
        r_proc = client.post("/lab/v1/runs/lab-proc/review", headers={**h1, "Idempotency-Key": "rp1"}, data=d_proc, files=f_proc)
        assert r_proc.status_code == 409
        assert r_proc.json()["errorCode"] == "parent_not_ready"

        d_exp, f_exp = _make_review_files("lab-exp", [10], "c" * 64)
        r_exp = client.post("/lab/v1/runs/lab-exp/review", headers={**h1, "Idempotency-Key": "re1"}, data=d_exp, files=f_exp)
        assert r_exp.status_code == 410
        assert r_exp.json()["errorCode"] == "parent_expired"

        assert len(calls) == 1


def auto_snap_owner(db_path: Path, run_id: str) -> str:
    import sqlite3
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("SELECT owner_scope FROM servelab_runs WHERE run_id = ?", (run_id,)).fetchone()
        return row[0]
    finally:
        conn.close()


def test_counted_dense_auto_and_review_consent_and_legacy_hash(tmp_path):
    import sqlite3

    counted, submitted = [], []

    async def counter(_key, payload):
        assert payload["text"]["format"]["schema"]
        counted.append(payload["input"])
        return 26000 if len(counted) == 1 else 18000

    async def provider(_key, payload):
        assert payload["service_tier"] == "default"
        assert counted[-1] == payload["input"]
        submitted.append(payload)
        n = 26000 if len(submitted) == 1 else 18000
        output = _make_valid_output(list(range(42))) if n == 26000 else {
            "schemaVersion": 1, "parentRunID": "p", "noChangesNeeded": True, "summary": "ok", "patches": []
        }
        return _provider_resp(output, input_tokens=n, write_tokens=n, output_tokens=payload["max_output_tokens"])

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, provider, token="dense", count_tokens=counter)
        headers = {"X-ServeLab-Token": "dense"}
        manifest = _make_manifest(list(range(42)))
        manifest["maxChargeUSD"] = "0.49"
        for frame in manifest["frames"]:
            frame["mpSubset"] = [[180.5, 200.3, -24.1]] * 19
        data, files = _make_files(manifest, _make_fake_jpeg(360, 640))
        for expected in [202, 200]:
            resp = client.post("/lab/v1/runs", headers={**headers, "Idempotency-Key": "dense1"}, data=data, files=files)
            assert resp.status_code == expected
            snap = _wait_terminal(client, resp.json()["runID"], headers)
            assert Decimal(snap["costUSD"]) == Decimal(snap["reservedUSD"]) <= Decimal("0.49")
        assert len(counted) == len(submitted) == 1
        with sqlite3.connect(str(tmp_path / "servelab.db")) as db:
            db.execute("UPDATE servelab_runs SET result_sha256=NULL")
        for path in [snap["runID"], "by-key/dense1"]:
            legacy = client.get("/lab/v1/runs/" + path, headers=headers).json()
            assert legacy["resultSHA256"] == snap["resultSHA256"]
        data, files = _make_review_files(snap["runID"], list(range(12)), snap["resultSHA256"])
        data["manifest"] = json.dumps({**json.loads(data["manifest"]), "maxChargeUSD": "0.28"})
        resp = client.post("/lab/v1/runs/" + snap["runID"] + "/review",
                           headers={**headers, "Idempotency-Key": "dense2"}, data=data, files=files)
        assert resp.status_code == 202
        rev = _wait_terminal(client, resp.json()["runID"], headers)
        assert Decimal(rev["costUSD"]) == Decimal(rev["reservedUSD"]) <= Decimal("0.28")
        assert len(counted) == len(submitted) == 2


def test_unavailable_token_count_prevents_inference(tmp_path):
    async def unavailable(_key, _payload):
        return None

    async def forbidden(_key, _payload):
        raise AssertionError("no inference allowed")

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, forbidden, token="stub", count_tokens=unavailable)
        data, files = _make_files(_make_manifest())
        resp = client.post("/lab/v1/runs", data=data, files=files,
                           headers={"X-ServeLab-Token": "stub", "Idempotency-Key": "nocount"})
        assert resp.status_code == 503
        assert resp.json()["errorCode"] == "input_count_unavailable"


def test_review_event_targets_must_be_in_supplied_frame_window():
    raw = {"schemaVersion": 1, "parentRunID": "auto1", "noChangesNeeded": False, "summary": "",
           "patches": [{"frameID": source, "field": "eventFrame", "eventKind": "contact",
                        "eventFrameID": target, "confidence": 0.9} for source, target in [(99, 12), (12, 15), (12, 12)]]}
    result, _, warnings = servelab_schema.validate_review_result(
        raw, expected_frame_ids=[12], width=360, height=640, parent_run_id="auto1"
    )
    assert len(result["patches"]) == 1 and len(warnings) >= 2
    assert result["patches"][0]["frameID"] == result["patches"][0]["eventFrameID"] == 12


def test_contradictory_usage_retains_both_reservations(tmp_path):
    async def invalid_usage(_key, payload):
        if payload["text"]["format"]["name"] == "servelab_review":
            output = {"schemaVersion": 1, "parentRunID": "p", "noChangesNeeded": True, "summary": "ok", "patches": []}
            return _provider_resp(output, input_tokens=10000, write_tokens=1, cached=10000)
        return _provider_resp(_make_valid_output([0, 10, 20]), input_tokens=19376, write_tokens=19377)

    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        client = _build_client(tmp_path, invalid_usage, token="stub")
        headers = {"X-ServeLab-Token": "stub"}
        data, files = _make_files(_make_manifest())
        resp = client.post("/lab/v1/runs", data=data, files=files, headers={**headers, "Idempotency-Key": "auto"})
        parent = _wait_terminal(client, resp.json()["runID"], headers)
        data, files = _make_review_files(parent["runID"], [10], parent["resultSHA256"])
        resp = client.post("/lab/v1/runs/" + parent["runID"] + "/review", data=data, files=files,
                           headers={**headers, "Idempotency-Key": "review"})
        rev = _wait_terminal(client, resp.json()["runID"], headers)
        for snap in [parent, rev]:
            assert snap["priceStatus"] == "unknown_usage" and snap["costUSD"] is None
            assert snap["billingMayStillApply"]
        spent = client.get("/lab/v1/config", headers=headers).json()["dailySpentUSD"]
        assert Decimal(spent) == Decimal(parent["reservedUSD"]) + Decimal(rev["reservedUSD"])


def test_auto_trace_is_private_transient_and_separate_from_validation(tmp_path):
    raw = _make_valid_output([0, 10, 20])
    raw["extra"] = "before-validation-only"

    async def provider(_key, payload):
        return _provider_resp(raw)

    trace = "4e4abb08-1fe5-427d-a69e-63b2fb3c1ac9"
    auth = {"X-ServeLab-Token": "lab-only-token"}
    headers = {**auth, "X-ServeLab-Trace": trace}
    with patch.object(storage, "DB_PATH", tmp_path / "http.db"):
        with _build_client(tmp_path, provider, token="lab-only-token") as client:
            data, files = _make_files(_make_manifest())
            post = client.post(
                "/lab/v1/runs", headers={**headers, "Idempotency-Key": "debug-test"},
                data=data, files=files,
            )
            assert post.status_code == 202
            request = post.json()["traceRequest"]
            assert "hoop_visible" in request["prompt"]
            assert len(request["frames"]) == 3
            assert request["promptVersion"] == servelab_schema.SERVELAB_PROMPT_VERSION
            for forbidden in ("base64", "image_url", "lab-only-token", "test-key-never-used", trace):
                assert forbidden not in post.text
            run_id = post.json()["runID"]
            url = f"/lab/v1/runs/{run_id}"
            snap = _wait_terminal(client, run_id, auth)
            assert "traceOutput" not in snap
            assert "extra" not in snap["result"]
            assert client.get(url, headers={"X-ServeLab-Trace": trace}).status_code == 401
            wrong = {**auth, "X-ServeLab-Trace": trace[::-1]}
            assert "traceOutput" not in client.get(url, headers=wrong).json()
            full = client.get(url, headers=headers)
            assert full.headers["cache-control"] == "no-store"
            assert json.loads(full.json()["traceOutput"]) == raw
            assert full.json()["resultSHA256"] == snap["resultSHA256"]
            assert "traceOutput" not in client.get(url, headers=headers).json()
