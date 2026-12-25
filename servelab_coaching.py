"""Frame-bound coaching for the Debug ServeLab Auto response."""

from __future__ import annotations

import math
from typing import Any

TARGETS = {
    "preparation": ("stance",),
    "toss_release": ("toss_arm", "ball"),
    "leg_load": ("knees", "hips"),
    "trophy": ("shoulders", "elbow", "toss_arm"),
    "racket_drop": ("hoop", "wrist", "elbow"),
    "contact": ("arm", "hoop", "ball"),
    "follow_through": ("wrist_path",),
    "landing": ("support", "depth", "hips"),
}
FOOT = ["left", "right", "both", "no_takeoff", "cropped", "unknown"]
DEPTH = ["behind", "on_line", "inside", "unknown"]
BALANCE = ["stable", "falls_left", "falls_right", "unknown"]
STATUS = ["keep", "improve", "unavailable"]


def _object(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": props,
        "required": list(props),
    }


def _coords(size: int) -> dict[str, Any]:
    return {
        "type": ["array", "null"],
        "items": {"type": "number"},
        "minItems": size,
        "maxItems": size,
    }


CUE_SCHEMA = _object(
    {
        "kind": {"type": "string", "enum": list(TARGETS)},
        "frameID": {"type": ["integer", "null"]},
        "text": {"type": "string"},
        "status": {"type": "string", "enum": STATUS},
        "observation": {"type": "string"},
        "target": {"type": "string", "enum": sorted({"none"}.union(*TARGETS.values()))},
        "evidence": {"type": "array", "items": {"type": "integer"}},
        "landing": {
            "anyOf": [
                {"type": "null"},
                _object(
                    {
                        "foot": {"type": "string", "enum": FOOT},
                        "depth": {"type": "string", "enum": DEPTH},
                        "balance": {"type": "string", "enum": BALANCE},
                        "soleXY": _coords(2),
                        "baselineXY": _coords(4),
                    }
                ),
            ]
        },
    }
)

PROMPT = (
    """
Add flag hoop_visible ONLY for a directly visible string bed of this server.
Never extend the forearm to invent the racket. Check against adjacent frames.
Return one phaseCue per kind, in this order. Allowed target after each kind:
"""
    + "\n".join(f"{k}: {', '.join(v)}" for k, v in TARGETS.items())
    + """
For each use the corresponding event frameID from supplied images and 1-5
distinct evidence frameIDs including that frame. For leg_load use peak knee
flexion from toss through trophy (may coincide). Use status keep or improve,
one short visible observation (what worked or went wrong), text = one specific
action to repeat or change, and one matching target. No forced criticism.
If unclear, use unavailable, target none, text explaining why, observation empty.
If missing, use null frameID and empty evidence. Use null landing except for the landing cue.
Distinguish position from change. For movement compare the same reference
across distinct images. Check elbow against the extended tilted shoulder line.
Being below one shoulder alone does not establish a fault. Do not infer
pauses, braking or smoothness across gaps. Check contrary evidence before
choosing improve. Keep summary, focus and drill grounded in supported cues.
Preserve uncertainty throughout. Without a clear fault reinforce a strength.
Check stance stability (platform or pinpoint), toss drift and chasing,
knee reload or early drive, tossing arm collapse, reversal in the drop,
reach and wrist travel. Do not prescribe a fixed knee angle or jump.
Do not judge grip or string angle. With hidden or estimated hoop, avoid claims
about racket head position. For racket_drop use wrist or elbow, for contact
use arm or visible ball. If none are visible use unavailable.
Landing: compare both heels, toes and ankles before and after first floor
contact. Identify anatomical foot from images, never from handedness. soleXY
is the first contact point, baselineXY two visible baseline endpoints [x,y,x,y].
Report depth only if the court side is clear, never in cm. Assess lateral
balance only with a suitable view and evidence of recovery 0.3-0.5s later.
A fall requires torso lean and a corrective step, not displacement alone.
Left/right for falls is screen direction. Use unknown independently per field.
If feet cropped or no takeoff, use unavailable and no invented touchdown.
Limit text and observation to 12 words each.
"""
)


def _landing(raw: Any, evidence: list[int], fid: int, width: float, height: float):
    if not isinstance(raw, dict):
        return None

    def coords(key: str, size: int):
        values = raw.get(key)
        if (
            isinstance(values, list)
            and len(values) == size
            and all(
                type(x) in (float, int)
                and 0 <= x <= (width, height)[i % 2]
                and math.isfinite(x)
                for i, x in enumerate(values)
            )
        ):
            return values
        return None

    def category(key: str, choices: list[str]):
        value = raw.get(key)
        return value if value in choices else "unknown"

    foot = category("foot", FOOT)
    sole = coords("soleXY", 2)
    line = coords("baselineXY", 4)
    if line and math.dist(line[:2], line[2:]) < width * 0.1:
        line = None
    sequence = min(evidence) < fid < max(evidence)
    if not sequence or foot in ("cropped", "no_takeoff"):
        return None
    return {
        "foot": foot,
        "depth": category("depth", DEPTH) if sole and line else "unknown",
        "balance": category("balance", BALANCE),
        "soleXY": sole,
        "baselineXY": line,
    }


def check_recovery(cues: list[dict[str, Any]], times: dict[int, float]) -> None:
    for cue in cues:
        info = cue.get("landing")
        if not info or info["balance"] == "unknown":
            continue
        start = times.get(cue["frameID"])
        if start is None or not any(
            i in times and 0.28 <= times[i] - start <= 0.55 for i in cue["evidence"]
        ):
            info["balance"] = "unknown"
            # Mark unverified free text separately so the client can retain foot/depth.
            cue["unverifiedAdvice"] = True


def validate_cues(raw: Any, expected: set[int], width: float, height: float):
    if not isinstance(raw, list):
        return []
    cues = []
    used = set()
    for c in raw[:12]:
        if not isinstance(c, dict) or not isinstance(c.get("text"), str):
            continue
        kind = str(c.get("kind", "")).strip()[:64]
        text = c["text"].strip()[:500]
        fid = c.get("frameID")
        if not text or (
            fid is not None and (type(fid) is not int or fid not in expected)
        ):
            continue
        cue = {"kind": kind, "frameID": fid, "text": text}
        if "status" not in c:  # Existing v1 responses.
            cues.append(cue)
            continue
        status = c["status"]
        if kind not in TARGETS or kind in used or status not in STATUS:
            continue
        ids = c.get("evidence")
        if (
            not isinstance(ids, list)
            or len(ids) > 5
            or any(type(i) is not int or i not in expected for i in ids)
        ):
            continue
        observation = c.get("observation")
        if status != "unavailable" and (
            fid not in ids
            or not isinstance(observation, str)
            or not observation.strip()
        ):
            continue
        target = c.get("target")
        landing = None
        if status == "unavailable":
            target, observation = "none", ""
        elif kind == "landing":
            landing = _landing(c.get("landing"), ids, fid, width, height)
            if not landing:
                continue
            if c["landing"].get("depth", "unknown") != landing["depth"]:
                cue["unverifiedAdvice"] = True
        cue.update(
            status=status,
            observation=observation.strip()[:240],
            target=target if target in TARGETS[kind] else "none",
            evidence=ids,
            landing=landing,
        )
        cues.append(cue)
        used.add(kind)
    return cues
