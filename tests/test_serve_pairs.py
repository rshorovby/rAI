import asyncio
import json
import time
from uuid import uuid4

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

import serve_pairs as pairs
from tests.test_servelab_api import (
    _make_files,
    _make_manifest,
    _make_valid_output,
    _provider_resp,
)


@pytest.fixture
def pilot(monkeypatch, tmp_path):
    for k, v in {
        "SERVE_PAIR_PLAYER_ID": "42",
        "SERVELAB_DB_PATH": str(tmp_path / "lab.db"),
        "OPENAI_API_KEY": "fake",
        "GEMINI_API_KEY": "fake",
        "SERVE_PAIR_GEMINI_MODEL": "gemini-4-neon",
        "SERVELAB_MODEL": "gpt-6.3-astra",
        "SERVE_PAIR_MAX_USD": "3",
        "SERVE_PAIR_SERIES_USD": "6",
    }.items():
        monkeypatch.setenv(k, v)
    calls = {}

    monkeypatch.setattr(pairs.storage, "DB_PATH", tmp_path / "players.db")
    pairs.storage.set_player_focus(42, "balance", "serve")
    with pairs.storage._connect() as db:
        db.execute(
            "INSERT INTO player_profiles(user_id, hand, focus, injuries,updated_at) VALUES (42,'right','goal','SECRET','now')"
        )
        db.executemany(
            "INSERT INTO player_sessions(user_id,created_at,stroke,summary) VALUES (?,'now',?,?)",
            [
                (42, "serve", "prev"),
                (42, "forehand", "SECRET"),
                (41, "serve", "SECRET"),
            ],
        )
        db.execute(
            "INSERT INTO player_notes(user_id,created_at,text) VALUES(42,'now','SECRET')"
        )
    original = pairs.snapshot

    def context(owner, comment):
        calls["reads"] = calls.get("reads", 0) + 1
        return original(owner, comment)

    monkeypatch.setattr(pairs, "snapshot", context)

    async def generate(provider, model, body, cfg):
        calls[provider] = body
        if calls.get("fail") == provider:
            raise asyncio.TimeoutError()
        while "astra" not in calls or "gemini" not in calls:
            await asyncio.sleep(0.001)
        out = _make_valid_output([0, 10, 20])
        out["nextVideo"] = "Next"
        out["assessment"]["phaseCues"] = [
            dict(
                kind=k,
                status="unavailable",
                text="нет",
                observation="",
                frameID=None,
                landing=None,
                target="none",
                evidence=[],
            )
            for k in pairs.coaching.TARGETS
        ]
        if calls.get("bad") == provider:
            out["assessment"].pop("phaseCues")
        if provider == "astra":
            return _provider_resp(out)
        return {
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 1000},
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": json.dumps(out)}]},
                }
            ],
        }

    monkeypatch.setattr(pairs, "generate", generate)

    def auth(r):
        return int(r.headers["authorization"])

    app = Starlette(routes=pairs.routes(auth))
    with TestClient(app, headers={"Authorization": "42"}) as client:
        yield client, calls, pairs.PATH + "/" + str(uuid4())


def submit(client, path, **options):
    m = _make_manifest()
    m["frames"][0]["flags"] = ["event_contact"]
    m.update(comment="question")
    m.update(options)
    data, files = _make_files(m)
    return client.post(path, data=data, files=files)


def wait(client, path):
    for _ in range(150):
        r = client.get(path)
        if r.status_code == 200:
            return r.json()
        time.sleep(0.01)
    pytest.fail("pair timed out")


def test_blind(pilot):
    c, calls, path = pilot
    assert c.get(pairs.PATH + "/config").status_code == 200
    assert submit(c, path).status_code == 202
    blind = wait(c, path)
    assert [v["status"] for v in blind["variants"]] == ["completed", "completed"]
    assert all(
        x not in str(blind)
        for x in ("astra", "gemini", "elapsed", "usd", "SECRET", "metrics")
    )
    assert submit(c, path).json() == blind
    assert submit(c, path, comment="different").status_code == 409
    assert calls["reads"] == 1
    assert pairs.verify_inputs(calls["astra"], calls["gemini"])
    prompt = str(calls["gemini"]["contents"])
    assert all(x in prompt for x in ("question", "prev", "goal", "balance"))
    assert "SECRET" not in prompt and "event_contact" not in prompt
    calls["gemini"]["contents"][0]["parts"][2]["inlineData"]["data"] = "other"
    with pytest.raises(ValueError):
        pairs.verify_inputs(calls["astra"], calls["gemini"])
    vote = path + "/vote"
    assert c.post(vote, json={"choice": "incomplete"}).status_code == 400
    result = c.post(vote, json={"choice": "A"}).json()
    assert result == c.get(path).json()
    assert result["variants"] == blind["variants"]
    assert all(float(m["usd"]) > 0 for m in result["metrics"])
    assert c.post(vote, json={"choice": "B"}).status_code == 409
    c.headers["authorization"] = "43"
    assert c.get(path).status_code == 404
    assert submit(c, path).status_code == 404
    assert c.post(vote, json={"choice": "A"}).status_code == 404
    del c.headers["authorization"]
    assert c.get(path).status_code == 401


@pytest.mark.parametrize("failure", ["fail", "bad"])
def test_failed(pilot, failure):
    c, calls, path = pilot
    calls[failure] = "gemini"
    submit(c, path)
    result = wait(c, path)
    assert sorted(v["status"] for v in result["variants"]) == ["completed", "failed"]
    assert c.post(path + "/vote", json={"choice": "B"}).status_code == 400
    assert c.post(path + "/vote", json={"choice": "incomplete"}).status_code == 200


def test_limits(pilot, monkeypatch):
    c, calls, path = pilot
    assert (
        submit(c, path, frames=_make_manifest(range(47))["frames"]).status_code == 400
    )
    monkeypatch.setenv("SERVE_PAIR_SERIES_USD", "0")
    assert submit(c, path).status_code == 429
    assert calls == {"reads": 1}


def test_snapshot_leaves_expired_focus_untouched(pilot):
    with pairs.storage._connect() as db:
        db.execute("UPDATE player_focus SET expires_at='2001-01-01 01:01:01'")
        assert pairs.snapshot(42, "")["focus"] == "balance"
    assert pairs.snapshot(42, "")["focus"] is None
    with pairs.storage._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM player_focus").fetchone()[0] == 1


def test_summary_hides_unrated_names_and_counts_failed(pilot, monkeypatch):
    c, calls, path = pilot
    monkeypatch.setenv("SERVE_PAIR_SERIES", "test")
    calls["fail"] = "astra"
    submit(c, path)
    wait(c, path)
    cfg = pairs.lab.load_config()
    assert pairs.series_report(cfg, 42, "test")["models"] == []
    c.post(path + "/vote", json={"choice": "incomplete"})
    stats = pairs.series_report(cfg, 42, "test")
    assert stats["outcomes"] == {"incomplete": 1}
    failed = next(m for m in stats["models"] if m["failed"])
    assert failed["totalUSD"] is None and failed["unknownPrices"] == 1
    assert pairs.series_report(cfg, 43, "test")["assigned"] == 0


def test_http_owner_only_and_real_history_unchanged(pilot, monkeypatch):
    import http_api

    client = TestClient(http_api.create_app(verify_apple=lambda token: token))
    auth = client.post("/v1/auth/apple", json={"identity_token": "owner"}).json()
    token = {"Authorization": "Bearer " + auth["token"]}
    assert client.get(pairs.PATH + "/config", headers=token).status_code == 404
    monkeypatch.setenv("SERVE_PAIR_PLAYER_ID", str(auth["player_id"]))
    with TestClient(
        http_api.create_app(verify_apple=lambda token: token), headers=token
    ) as c:
        assert c.get(pairs.PATH + "/config").json() == {"enabled": True}
        before = pairs.snapshot(auth["player_id"], "")
        path = pairs.PATH + "/" + str(uuid4())
        assert submit(c, path).status_code == 202
        wait(c, path)
        assert pairs.snapshot(auth["player_id"], "") == before
        with pairs.storage._connect() as db:
            assert db.execute("SELECT COUNT(*) FROM review_jobs").fetchone()[0] == 0


def test_full_frame_set_uses_identical_pts_and_no_phase_flags():
    cfg = pairs.lab.load_config()
    m = _make_manifest(range(46))
    for f in m["frames"]:
        f["timeSeconds"] = f["frameID"] / 60
        f["flags"] = ["event_trophy", "dense_drop", "landing_sequence"]
    images = {i: bytes([i]) for i in range(46)}
    a, g, _, _ = pairs.payloads(cfg, m, images, {"comment": "question"})
    parts = g["contents"][0]["parts"]
    assert len(parts) == 93
    assert "event_trophy" not in str(a) and "dense_drop" not in str(g)
    assert [json.loads(p["text"])["timeSeconds"] for p in parts[1::2]] == [
        i / 60 for i in range(46)
    ]
    assert pairs.verify_inputs(a, g)
