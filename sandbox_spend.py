"""One cumulative Gemini budget for the release Sandbox, independent of players."""

import logging
import sqlite3
from contextvars import ContextVar

import ios_premium
from config import gemini_service_tier

logger = logging.getLogger(__name__)
_sandbox = ContextVar("ios_sandbox_generation", default=False)
LIMIT_MICROS = 10_000_000
# Gemini metadata and Standard pricing verified 2026-12-29. Units are half
# microdollars/token. Charge cached input at full price, including failed retries.
_RATES = {"gemini-4-neon": (6, 30), "gemini-4-hydrogen": (3, 15)}
_MAX_INPUT = 1_048_576
_MAX_OUTPUT = 65_536


class BudgetUnavailable(Exception):
    pass


def active():
    return _sandbox.get()


def run(environment, fn, *args, **kwargs):
    token = _sandbox.set(environment == ios_premium.SANDBOX)
    try:
        return fn(*args, **kwargs)
    finally:
        _sandbox.reset(token)


def _cost(model, inputs, outputs):
    incoming, outgoing = _RATES[model]
    return (inputs * incoming + outputs * outgoing + 1) // 2


def _reserve(model):
    maximum = _cost(model, _MAX_INPUT, _MAX_OUTPUT)
    with ios_premium.connect(ios_premium.SANDBOX) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """CREATE TABLE IF NOT EXISTS sandbox_spend (
                id INTEGER PRIMARY KEY, model TEXT NOT NULL,
                micros INTEGER NOT NULL CHECK(micros > 0),
                settled INTEGER NOT NULL DEFAULT 0,
                created INTEGER NOT NULL DEFAULT (unixepoch()))"""
        )
        spent = db.execute(
            "SELECT COALESCE(SUM(micros),0) FROM sandbox_spend"
        ).fetchone()[0]
        if spent + maximum > LIMIT_MICROS:
            raise BudgetUnavailable()
        return db.execute(
            "INSERT INTO sandbox_spend(model, micros) VALUES (?,?)", (model, maximum)
        ).lastrowid


def _settle(ticket, model, response):
    meta = getattr(response, "usage_metadata", None)
    inputs = getattr(meta, "prompt_token_count", None)
    answers = getattr(meta, "candidates_token_count", None)
    thinking = getattr(meta, "thoughts_token_count", None)
    total = getattr(meta, "total_token_count", None)
    if thinking is None:
        thinking = 0
    if not all(type(v) is int and v >= 0 for v in (inputs, answers, thinking, total)):
        return
    if not (0 < inputs <= _MAX_INPUT and 0 < answers + thinking <= _MAX_OUTPUT):
        return
    if total != inputs + answers + thinking:
        return
    with ios_premium.connect(ios_premium.SANDBOX) as db:
        db.execute(
            "UPDATE sandbox_spend SET micros=?, settled=1 WHERE id=? AND settled=0",
            (_cost(model, inputs, answers + thinking), ticket),
        )


def generate(send, model, **kwargs):
    # This path is only for the two standard models without billable tools.
    config = kwargs.get("config")
    if (
        model not in _RATES
        or gemini_service_tier()
        or getattr(config, "tools", None)
        or getattr(config, "service_tier", None)
    ):
        raise BudgetUnavailable()
    try:
        ticket = _reserve(model)
    except sqlite3.Error as exc:
        raise BudgetUnavailable() from exc
    # Timeout, process exit or unknown usage deliberately retain the full hold.
    response = send(model=model, **kwargs)
    try:
        _settle(ticket, model, response)
    except sqlite3.Error:
        logger.warning("Sandbox spend settlement unavailable; full hold retained")
    return response
