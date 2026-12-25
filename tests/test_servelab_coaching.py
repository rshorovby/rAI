from servelab_coaching import CUE_SCHEMA, TARGETS, validate_cues
from servelab_schema import (
    SERVELAB_RESPONSE_JSON_SCHEMA,
    build_servelab_prompt,
    validate_analysis_result,
)


def cue(**changes):
    base = dict(
        kind="landing",
        frameID=15,
        text="Удержи опору до шага возврата.",
        status="improve",
        observation="После касания потребовался шаг в сторону.",
        target="depth",
        evidence=[13, 15, 20],
        landing=dict(
            foot="left",
            depth="inside",
            balance="falls_left",
            soleXY=[90, 300],
            baselineXY=[100, 0, 100, 640],
        ),
    )
    return {**base, **changes}


def clean(*items):
    return validate_cues(list(items), {13, 15, 20}, 360, 640)


def test_coaching_schema_and_prompt_agree():
    schema = SERVELAB_RESPONSE_JSON_SCHEMA["properties"]["assessment"]["properties"]
    assert schema["phaseCues"]["items"] == CUE_SCHEMA
    prompt = build_servelab_prompt(
        dict(side="left", coordinates=dict(width=360, height=640)), "ru"
    )
    assert len(TARGETS) == 8
    assert all(kind in prompt for kind in TARGETS)
    assert "hoop_visible" in prompt
    assert "Russian" in prompt
    assert "estimatedDepth" in prompt
    assert "tilted shoulder line" in prompt
    assert "distinct images" in prompt
    assert "event_leg_load" not in prompt
    assert "ball/audio hints" not in prompt


def test_landing_validated_in_partial_response():
    result, status, _ = validate_analysis_result(
        {"assessment": {"phaseCues": [cue()]}},
        expected_frame_ids=[13, 15, 20],
        width=360,
        height=640,
        run_id="auto",
        side="left",
    )
    assert status == "partial"
    assert result["assessment"]["phaseCues"] == [cue()]
    assert not clean(cue(evidence=[15, 20]))
    assert not clean(cue(evidence=[True, 15, 20]))
    assert not clean(cue(frameID=19))
    assert not clean(cue(observation=" "))
    assert not clean(cue(kind="unrelated"))
    assert not clean(cue(landing=None))
    assert clean(cue(), cue()) == [cue()]


def test_uncertain_depth_preserves_foot_and_hides_bad_geometry():
    raw = cue()
    raw["landing"]["baselineXY"] = [0, 0, 999, 200]
    info = clean(raw)[0]["landing"]
    assert info["foot"] == "left"
    assert info["depth"] == "unknown"
    assert info["baselineXY"] is None
    assert clean(raw)[0]["unverifiedAdvice"]
    assert clean(cue(kind="trophy"))[0]["target"] == "none"


def test_unavailable_and_legacy():
    legacy = dict(kind="contact", frameID=20, text="Проверь вынос.")
    assert clean(legacy) == [legacy]
    missing = cue(status="unavailable", evidence=[], frameID=None)
    item = clean(missing)[0]
    assert item["target"] == "none"
    assert item["observation"] == ""
    assert item["landing"] is None


def test_recovery_requires_later_frame():
    import servelab_coaching

    items = clean(cue())
    servelab_coaching.check_recovery(items, {13: 0.4, 15: 0.5, 20: 0.6})
    assert items[0]["landing"]["balance"] == "unknown"
    assert items[0]["landing"]["foot"] == "left"
    assert items[0]["unverifiedAdvice"]
    items = clean(cue())
    servelab_coaching.check_recovery(items, {13: 0.4, 15: 0.5, 20: 0.9})
    assert items[0]["landing"]["balance"] == "falls_left"
