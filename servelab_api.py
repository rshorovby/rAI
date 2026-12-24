"""Isolated /lab/v1/* endpoints for ServeLab Auto (S3).

Mounted by http_api.create_app ONLY when SERVELAB_ENABLED=1.
Uses its own SQLite database (data/servelab.db) and never touches review_jobs,
bot.py, subscriptions, quotas, Forum, or production /v1/* pipelines.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

import servelab_schema

logger = logging.getLogger(__name__)

_MAX_TOTAL_UPLOAD_BYTES = 20 * 1024 * 1024
_JPEG_MAGIC = b"\xff\xd8\xff"
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SOF_MARKERS = frozenset({
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
})


def _jpeg_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    """Parse JPEG SOF frame dimensions (width, height) without external decoders."""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return None
    pos = 2
    n = len(data)
    while pos < n:
        if data[pos] != 0xFF:
            return None
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return None
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if marker in (0xD9, 0xDA):
            return None
        if pos + 2 > n:
            return None
        seg_len = int.from_bytes(data[pos:pos + 2], "big")
        if seg_len < 2 or pos + seg_len > n:
            return None
        if marker in _SOF_MARKERS:
            if seg_len < 7 or pos + 7 > n:
                return None
            height = int.from_bytes(data[pos + 3:pos + 5], "big")
            width = int.from_bytes(data[pos + 5:pos + 7], "big")
            if width <= 0 or height <= 0:
                return None
            return width, height
        pos += seg_len
    return None


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


class ServeLabAuthError(Exception):
    pass


@dataclass(frozen=True)
class ServeLabConfig:
    enabled: bool
    token: str
    openai_api_key: str
    model: str
    max_frames: int
    max_run_usd: Decimal
    daily_budget_usd: Decimal
    max_output_tokens: int
    retention_hours: int
    db_path: Path
    review_max_frames: int = 12
    review_max_run_usd: Decimal = Decimal("0.30")
    review_max_output_tokens: int = 4500


def _parse_decimal(raw: str, default: Decimal) -> Decimal:
    text = (raw or "").strip()
    if not text:
        return default
    try:
        value = Decimal(text)
    except InvalidOperation:
        return default
    return value if value >= 0 else default


def _parse_int(raw: str, default: int, *, minimum: int, maximum: int) -> int:
    text = (raw or "").strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def is_enabled() -> bool:
    raw = os.getenv("SERVELAB_ENABLED", "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def load_config(db_path_override: Optional[Path] = None) -> ServeLabConfig:
    base_dir = Path(__file__).resolve().parent
    db_raw = os.getenv("SERVELAB_DB_PATH", "").strip()
    db_path = db_path_override or (Path(db_raw) if db_raw else base_dir / "data" / "servelab.db")
    model = (os.getenv("SERVELAB_MODEL", "") or servelab_schema.DEFAULT_MODEL).strip()
    return ServeLabConfig(
        enabled=is_enabled(),
        token=os.getenv("SERVELAB_TOKEN", "").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        model=model,
        max_frames=_parse_int(os.getenv("SERVELAB_MAX_FRAMES", ""), 48, minimum=1, maximum=80),
        max_run_usd=_parse_decimal(os.getenv("SERVELAB_MAX_RUN_USD", ""), Decimal("0.50")),
        daily_budget_usd=_parse_decimal(os.getenv("SERVELAB_DAILY_BUDGET_USD", ""), Decimal("3.00")),
        max_output_tokens=_parse_int(os.getenv("SERVELAB_MAX_OUTPUT_TOKENS", ""), 9000, minimum=1000, maximum=18000),
        retention_hours=_parse_int(os.getenv("SERVELAB_RETENTION_HOURS", ""), 168, minimum=1, maximum=24 * 90),
        db_path=db_path,
        review_max_frames=_parse_int(os.getenv("SERVELAB_REVIEW_MAX_FRAMES", ""), 12, minimum=1, maximum=24),
        review_max_run_usd=_parse_decimal(os.getenv("SERVELAB_REVIEW_MAX_RUN_USD", ""), Decimal("0.30")),
        review_max_output_tokens=_parse_int(os.getenv("SERVELAB_REVIEW_MAX_OUTPUT_TOKENS", ""), 4500, minimum=500, maximum=12000),
    )


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _iso_now(ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc).isoformat()


class ServeLabStore:
    """Isolated SQLite store for ServeLab runs and immutable daily spend ledger."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS servelab_runs (
                    run_id TEXT PRIMARY KEY,
                    owner_scope TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    model TEXT NOT NULL,
                    tariff_date TEXT NOT NULL,
                    reserved_usd TEXT NOT NULL,
                    actual_usd TEXT,
                    price_status TEXT,
                    usage_json TEXT,
                    result_json TEXT,
                    warnings_json TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    billing_may_still_apply INTEGER NOT NULL DEFAULT 0,
                    provider_started INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'auto',
                    parent_run_id TEXT,
                    result_sha256 TEXT,
                    UNIQUE(owner_scope, idempotency_key)
                )
                """
            )
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(servelab_runs)").fetchall()}
            if "mode" not in cols:
                conn.execute("ALTER TABLE servelab_runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'auto'")
            if "parent_run_id" not in cols:
                conn.execute("ALTER TABLE servelab_runs ADD COLUMN parent_run_id TEXT")
            if "result_sha256" not in cols:
                conn.execute("ALTER TABLE servelab_runs ADD COLUMN result_sha256 TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS servelab_spend_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    utc_day TEXT NOT NULL,
                    run_id TEXT NOT NULL UNIQUE,
                    owner_scope TEXT NOT NULL,
                    model TEXT NOT NULL,
                    reserved_usd TEXT NOT NULL,
                    final_usd TEXT,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
        finally:
            conn.close()

    def prune_expired(self) -> None:
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("DELETE FROM servelab_runs WHERE expires_at < ?", (now,))
        finally:
            conn.close()

    def daily_spent_usd(self, utc_day: Optional[str] = None) -> Decimal:
        day = utc_day or _utc_day()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT reserved_usd, final_usd, status FROM servelab_spend_ledger WHERE utc_day = ?",
                (day,),
            ).fetchall()
            total = Decimal("0")
            for row in rows:
                if row["final_usd"] is not None:
                    total += Decimal(str(row["final_usd"]))
                elif row["status"] in ("reserved", "processing", "unknown"):
                    total += Decimal(str(row["reserved_usd"]))
            return total.quantize(Decimal("0.000001"))
        finally:
            conn.close()

    def create_or_get_run(
        self,
        *,
        owner_scope: str,
        idempotency_key: str,
        request_hash: str,
        model: str,
        reserved_usd: Decimal,
        daily_budget_usd: Decimal,
        retention_hours: int,
        mode: str = "auto",
        parent_run_id: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        """Atomically check idempotency and reserve budget.

        Returns ("created" | "replay" | "conflict" | "budget_exceeded", snapshot_or_info).
        """
        now = time.time()
        expires = now + retention_hours * 3600
        day = _utc_day()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM servelab_runs WHERE owner_scope = ? AND idempotency_key = ?",
                (owner_scope, idempotency_key),
            ).fetchone()
            if existing is not None:
                conn.execute("COMMIT")
                if existing["request_hash"] != request_hash:
                    return "conflict", {"runID": existing["run_id"]}
                return "replay", self._row_to_snapshot(existing)

            rows = conn.execute(
                "SELECT reserved_usd, final_usd, status FROM servelab_spend_ledger WHERE utc_day = ?",
                (day,),
            ).fetchall()
            spent = Decimal("0")
            for row in rows:
                if row["final_usd"] is not None:
                    spent += Decimal(str(row["final_usd"]))
                elif row["status"] in ("reserved", "processing", "unknown"):
                    spent += Decimal(str(row["reserved_usd"]))

            if spent + reserved_usd > daily_budget_usd:
                conn.execute("ROLLBACK")
                return "budget_exceeded", {
                    "dailySpentUSD": format(spent.quantize(Decimal("0.000001")), "f"),
                    "dailyBudgetUSD": format(daily_budget_usd.quantize(Decimal("0.000001")), "f"),
                    "estimatedUSD": format(reserved_usd.quantize(Decimal("0.000001")), "f"),
                }

            run_id = f"{'rev' if mode == 'auto_review' else 'lab'}-{uuid.uuid4().hex[:12]}"
            res_str = format(reserved_usd.quantize(Decimal("0.000001")), "f")
            conn.execute(
                """
                INSERT INTO servelab_runs (
                    run_id, owner_scope, idempotency_key, request_hash,
                    status, stage, model, tariff_date, reserved_usd,
                    created_at, updated_at, expires_at, mode, parent_run_id
                ) VALUES (?, ?, ?, ?, 'processing', 'queued', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, owner_scope, idempotency_key, request_hash, model, servelab_schema.TARIFF_DATE, res_str, now, now, expires, mode, parent_run_id),
            )
            conn.execute(
                """
                INSERT INTO servelab_spend_ledger (
                    utc_day, run_id, owner_scope, model, reserved_usd, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'reserved', ?)
                """,
                (day, run_id, owner_scope, model, res_str, now),
            )
            row = conn.execute("SELECT * FROM servelab_runs WHERE run_id = ?", (run_id,)).fetchone()
            conn.execute("COMMIT")
            return "created", self._row_to_snapshot(row)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def mark_provider_started(self, run_id: str) -> None:
        now = time.time()
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE servelab_runs SET stage = 'calling_provider', provider_started = 1, updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )
            conn.execute(
                "UPDATE servelab_spend_ledger SET status = 'processing' WHERE run_id = ?",
                (run_id,),
            )
        finally:
            conn.close()

    def finalize_run(
        self,
        run_id: str,
        *,
        status: str,
        stage: str,
        usage: Optional[dict[str, Any]] = None,
        actual_usd: Optional[str] = None,
        price_status: Optional[str] = None,
        result: Optional[dict[str, Any]] = None,
        result_sha256: Optional[str] = None,
        warnings: Optional[list[str]] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        billing_may_still_apply: bool = False,
        ledger_status: str = "completed",
    ) -> None:
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE servelab_runs SET
                    status = ?,
                    stage = ?,
                    usage_json = ?,
                    actual_usd = ?,
                    price_status = ?,
                    result_json = ?,
                    result_sha256 = ?,
                    warnings_json = ?,
                    error_code = ?,
                    error_message = ?,
                    billing_may_still_apply = ?,
                    updated_at = ?
                WHERE run_id = ?
                """,
                (
                    status,
                    stage,
                    json.dumps(usage) if usage is not None else None,
                    actual_usd,
                    price_status,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    result_sha256,
                    json.dumps(warnings or [], ensure_ascii=False),
                    error_code,
                    error_message,
                    1 if billing_may_still_apply else 0,
                    now,
                    run_id,
                ),
            )
            conn.execute(
                "UPDATE servelab_spend_ledger SET final_usd = ?, status = ? WHERE run_id = ?",
                (actual_usd, ledger_status, run_id),
            )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def mark_cancelled(self, run_id: str, owner_scope: str) -> Optional[dict[str, Any]]:
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM servelab_runs WHERE run_id = ? AND owner_scope = ?",
                (run_id, owner_scope),
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            if row["status"] in ("completed", "partial", "failed", "cancelled"):
                conn.execute("COMMIT")
                return self._row_to_snapshot(row)
            started = bool(row["provider_started"])
            conn.execute(
                """
                UPDATE servelab_runs
                SET status = 'cancelled', stage = 'cancelled', billing_may_still_apply = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (1 if started else 0, now, run_id),
            )
            conn.execute(
                "UPDATE servelab_spend_ledger SET status = ?, final_usd = ? WHERE run_id = ?",
                ("unknown" if started else "released", None if started else "0.000000", run_id),
            )
            updated = conn.execute("SELECT * FROM servelab_runs WHERE run_id = ?", (run_id,)).fetchone()
            conn.execute("COMMIT")
            return self._row_to_snapshot(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_run(self, run_id: str, owner_scope: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM servelab_runs WHERE run_id = ? AND owner_scope = ?",
                (run_id, owner_scope),
            ).fetchone()
            return self._row_to_snapshot(row) if row is not None else None
        finally:
            conn.close()

    def get_run_record(self, run_id: str) -> Optional[sqlite3.Row]:
        conn = self._connect()
        try:
            return conn.execute(
                "SELECT * FROM servelab_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        finally:
            conn.close()

    def get_run_by_idempotency_key(self, idempotency_key: str, owner_scope: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM servelab_runs WHERE owner_scope = ? AND idempotency_key = ?",
                (owner_scope, idempotency_key),
            ).fetchone()
            return self._row_to_snapshot(row) if row is not None else None
        finally:
            conn.close()

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        result = json.loads(row["result_json"]) if row["result_json"] else None
        digest = row["result_sha256"] if "result_sha256" in keys else None
        if not digest and result is not None:
            digest = servelab_schema.canonical_result_sha256(result)
        return {
            "runID": row["run_id"],
            "mode": row["mode"] if "mode" in keys else "auto",
            "parentRunID": row["parent_run_id"] if "parent_run_id" in keys else None,
            "status": row["status"],
            "stage": row["stage"],
            "model": row["model"],
            "tariffDate": row["tariff_date"],
            "reservedUSD": row["reserved_usd"],
            "usage": json.loads(row["usage_json"]) if row["usage_json"] else None,
            "costUSD": row["actual_usd"],
            "priceStatus": row["price_status"],
            "result": result,
            "resultSHA256": digest,
            "warnings": json.loads(row["warnings_json"]) if row["warnings_json"] else [],
            "errorCode": row["error_code"],
            "errorMessage": row["error_message"],
            "billingMayStillApply": bool(row["billing_may_still_apply"]),
            "createdAt": _iso_now(row["created_at"]),
            "updatedAt": _iso_now(row["updated_at"]),
        }


def _extract_output_text(resp: dict[str, Any]) -> Optional[str]:
    for item in resp.get("output") or []:
        if not isinstance(item, dict):
            continue
        for content in item.get("content") or []:
            if isinstance(content, dict) and content.get("type") == "output_text":
                text = content.get("text")
                if isinstance(text, str) and text.strip():
                    return text
    return None


def _build_auto_prompt_and_labels(manifest: dict[str, Any], locale: str) -> tuple[str, list[tuple[int, str]]]:
    prompt = servelab_schema.build_servelab_prompt(manifest, locale=locale)
    labels: list[tuple[int, str]] = []
    for frame in manifest["frames"]:
        fid = int(frame["frameID"])
        t = float(frame["timeSeconds"])
        label = f"frame {fid} t={t:.3f}s"
        mp_subset = frame.get("mpSubset")
        if mp_subset:
            label += " MP " + json.dumps(mp_subset, separators=(",", ":"))
        ball_xy = frame.get("ballHintXY")
        if ball_xy:
            label += " ball " + json.dumps(ball_xy, separators=(",", ":"))
        if frame.get("flags"):
            label += " flags=" + ",".join(str(x) for x in frame["flags"][:6])
        labels.append((fid, label))
    return prompt, labels


def _build_openai_payload(
    *,
    config: ServeLabConfig,
    manifest: dict[str, Any],
    frame_bytes_by_id: dict[int, bytes],
    locale: str,
    use_json_schema: bool,
    max_output_tokens: Optional[int] = None,
    prepared_text: Optional[tuple[str, list[tuple[int, str]]]] = None,
) -> dict[str, Any]:
    prompt, labels = prepared_text or _build_auto_prompt_and_labels(manifest, locale)
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for fid, label in labels:
        b64 = base64.b64encode(frame_bytes_by_id[fid]).decode("ascii")
        content.append({"type": "input_text", "text": label})
        content.append({
            "type": "input_image",
            "detail": "high",
            "image_url": f"data:image/jpeg;base64,{b64}",
        })

    if use_json_schema:
        text_fmt: dict[str, Any] = {
            "type": "json_schema",
            "name": "servelab_analysis",
            "strict": True,
            "schema": servelab_schema.SERVELAB_RESPONSE_JSON_SCHEMA,
        }
    else:
        text_fmt = {"type": "json_object"}

    return {
        "model": config.model,
        "store": False,
        "service_tier": "default",
        "reasoning": {"effort": "medium"},
        "max_output_tokens": max_output_tokens if max_output_tokens is not None else config.max_output_tokens,
        "text": {"format": text_fmt},
        "input": [{"role": "user", "content": content}],
    }


def _build_review_prompt_and_labels(manifest: dict[str, Any], locale: str) -> tuple[str, list[tuple[int, str]]]:
    prompt = servelab_schema.build_servelab_review_prompt(manifest, locale=locale)
    labels: list[tuple[int, str]] = []
    for frame in manifest["frames"]:
        fid = int(frame["frameID"])
        t = float(frame["timeSeconds"])
        current = frame.get("current") or {}
        reasons = frame.get("reasons") or []
        label = (
            f"frame {fid} t={t:.3f}s reasons={','.join(str(r) for r in reasons[:6])} "
            f"current={json.dumps(current, separators=(',', ':'))}"
        )
        labels.append((fid, label))
    return prompt, labels


def _build_openai_review_payload(
    *,
    config: ServeLabConfig,
    manifest: dict[str, Any],
    raw_bytes_by_id: dict[int, bytes],
    overlay_bytes_by_id: dict[int, bytes],
    locale: str,
    use_json_schema: bool,
    max_output_tokens: Optional[int] = None,
    prepared_text: Optional[tuple[str, list[tuple[int, str]]]] = None,
) -> dict[str, Any]:
    prompt, labels = prepared_text or _build_review_prompt_and_labels(manifest, locale)
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for fid, label in labels:
        raw_b64 = base64.b64encode(raw_bytes_by_id[fid]).decode("ascii")
        ov_b64 = base64.b64encode(overlay_bytes_by_id[fid]).decode("ascii")
        content.append({"type": "input_text", "text": label + " [1/2 RAW]"})
        content.append({
            "type": "input_image",
            "detail": "high",
            "image_url": f"data:image/jpeg;base64,{raw_b64}",
        })
        content.append({"type": "input_text", "text": f"frame {fid} [2/2 OVERLAY of current Auto]"})
        content.append({
            "type": "input_image",
            "detail": "high",
            "image_url": f"data:image/jpeg;base64,{ov_b64}",
        })

    if use_json_schema:
        text_fmt: dict[str, Any] = {
            "type": "json_schema",
            "name": "servelab_review",
            "strict": True,
            "schema": servelab_schema.SERVELAB_REVIEW_RESPONSE_JSON_SCHEMA,
        }
    else:
        text_fmt = {"type": "json_object"}

    return {
        "model": config.model,
        "store": False,
        "service_tier": "default",
        "reasoning": {"effort": "medium"},
        "max_output_tokens": max_output_tokens if max_output_tokens is not None else config.review_max_output_tokens,
        "text": {"format": text_fmt},
        "input": [{"role": "user", "content": content}],
    }


async def count_input_tokens_live(api_key: str, payload: dict[str, Any]) -> int:
    """Count the exact multimodal input and schema before reserving money for inference."""
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses/input_tokens",
            json={key: payload[key] for key in ("model", "input", "text")},
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        return response.json()["input_tokens"]


async def call_openai_responses_live(api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Send one Responses API request without logging keys, prompts, or frames."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=240.0, follow_redirects=False) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            json=payload,
            headers=headers,
        )
        if not response.is_success:
            err_code = "provider_error"
            try:
                err_code = str((response.json().get("error") or {}).get("code") or err_code)
            except Exception:
                pass
            raise ProviderHTTPError(response.status_code, err_code)
        return response.json()


class ProviderHTTPError(Exception):
    def __init__(self, status_code: int, code: str) -> None:
        super().__init__(f"provider HTTP {status_code}: {code}")
        self.status_code = status_code
        self.code = code


def _authorize(
    request: Request,
    config: ServeLabConfig,
    bearer_player: Callable[[Request], int],
) -> tuple[str, Optional[int]]:
    if config.token:
        supplied = request.headers.get("x-servelab-token") or ""
        if not supplied or not hmac.compare_digest(supplied, config.token):
            raise ServeLabAuthError("invalid lab token")
        return "lab_token", None
    try:
        player_id = bearer_player(request)
    except Exception:
        raise ServeLabAuthError("unauthorized") from None
    return f"player:{player_id}", player_id


def _validate_manifest(manifest: Any, config: ServeLabConfig) -> tuple[dict[str, Any], list[int]]:
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    if manifest.get("schemaVersion") != servelab_schema.SERVELAB_SCHEMA_VERSION:
        raise ValueError("unsupported schemaVersion")
    side = manifest.get("side")
    if side not in ("right", "left"):
        raise ValueError("invalid side")
    coords = manifest.get("coordinates")
    if not isinstance(coords, dict):
        raise ValueError("missing coordinates")
    width = float(coords.get("width", 0))
    height = float(coords.get("height", 0))
    if not (50 <= width <= 4096 and 50 <= height <= 4096):
        raise ValueError("invalid coordinate bounds")
    frames = manifest.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("frames must be non-empty")
    if len(frames) > config.max_frames:
        raise ValueError(f"too many frames (max {config.max_frames})")

    ids: list[int] = []
    seen: set[int] = set()
    for f in frames:
        if not isinstance(f, dict):
            raise ValueError("invalid frame entry")
        fid = f.get("frameID")
        if not isinstance(fid, int) or isinstance(fid, bool) or fid < 0 or fid in seen:
            raise ValueError("invalid or duplicate frameID")
        mp_subset = f.get("mpSubset")
        if mp_subset is not None:
            if not isinstance(mp_subset, list) or len(mp_subset) > 19:
                raise ValueError("invalid mpSubset")
            for joint in mp_subset:
                if (
                    not isinstance(joint, list)
                    or len(joint) != 3
                    or not all(_is_finite_number(v) for v in joint)
                ):
                    raise ValueError("invalid mpSubset joint")
        flags = f.get("flags")
        if flags is not None:
            if not isinstance(flags, list) or len(flags) > 12:
                raise ValueError("invalid frame flags")
            for fl in flags:
                if not isinstance(fl, str) or len(fl) > 64:
                    raise ValueError("invalid frame flag")
        seen.add(fid)
        ids.append(fid)
    return manifest, ids


def _validate_review_manifest(
    manifest: Any,
    config: ServeLabConfig,
    expected_parent_run_id: str,
) -> tuple[dict[str, Any], list[int]]:
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    if manifest.get("schemaVersion") != servelab_schema.SERVELAB_SCHEMA_VERSION:
        raise ValueError("unsupported schemaVersion")
    parent_id = str(manifest.get("parentRunID") or "").strip()
    if not parent_id or parent_id != expected_parent_run_id:
        raise ValueError("parentRunID mismatch")
    motion_sha = str(manifest.get("parentMotionSHA256") or "").strip()
    if not _HEX64_RE.fullmatch(motion_sha):
        raise ValueError("invalid parentMotionSHA256")
    result_sha = str(manifest.get("parentResultSHA256") or "").strip()
    if not _HEX64_RE.fullmatch(result_sha):
        raise ValueError("invalid parentResultSHA256")
    side = manifest.get("side")
    if side not in ("right", "left"):
        raise ValueError("invalid side")
    coords = manifest.get("coordinates")
    if not isinstance(coords, dict):
        raise ValueError("missing coordinates")
    width = float(coords.get("width", 0))
    height = float(coords.get("height", 0))
    if not (50 <= width <= 4096 and 50 <= height <= 4096):
        raise ValueError("invalid coordinate bounds")
    frames = manifest.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("frames must be non-empty")
    if len(frames) > config.review_max_frames:
        raise ValueError(f"too many review frames (max {config.review_max_frames})")

    ids: list[int] = []
    seen: set[int] = set()
    for f in frames:
        if not isinstance(f, dict):
            raise ValueError("invalid frame entry")
        fid = f.get("frameID")
        if not isinstance(fid, int) or isinstance(fid, bool) or fid < 0 or fid in seen:
            raise ValueError("invalid or duplicate frameID")
        seen.add(fid)
        ids.append(fid)
    return manifest, ids


def _request_hash(manifest_bytes: bytes, frame_bytes_by_id: dict[int, bytes]) -> str:
    h = hashlib.sha256()
    h.update(manifest_bytes)
    for fid in sorted(frame_bytes_by_id):
        h.update(f"|{fid}:".encode("ascii"))
        h.update(hashlib.sha256(frame_bytes_by_id[fid]).digest())
    return h.hexdigest()


ProviderCall = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def build_routes(
    bearer_player: Callable[[Request], int],
    *,
    provider_call: Optional[ProviderCall] = None,
    count_tokens: Optional[Callable[[str, dict[str, Any]], Awaitable[int]]] = None,
    config_override: Optional[ServeLabConfig] = None,
    db_path: Optional[Path] = None,
) -> list[Route]:
    """Create isolated /lab/v1/* Starlette routes."""
    cfg_factory = (lambda: config_override) if config_override is not None else (lambda: load_config(db_path))
    initial_cfg = cfg_factory()
    store = ServeLabStore(db_path or initial_cfg.db_path)
    active_tasks: dict[str, asyncio.Task[None]] = {}
    call_provider: ProviderCall = provider_call or call_openai_responses_live

    # Auto only. The optional diagnostic never enters the database or result hash.
    traces: dict[tuple[str, str, str], str] = {}

    def snapshot_response(request: Request, owner: str, snap: dict[str, Any]) -> Response:
        key = (owner, snap["runID"], request.headers.get("x-servelab-trace", ""))
        output = traces.pop(key, None)
        if output is not None:
            return JSONResponse({**snap, "traceOutput": output}, headers={"Cache-Control": "no-store"})
        return JSONResponse(snap)

    async def get_budget(
        cfg: ServeLabConfig, manifest: dict[str, Any], payload: dict[str, Any],
        owner: str, key: str, req_hash: str, *, review: bool,
    ) -> Any:
        # Do not transmit images again on replay. create_or_get_run also checks inside BEGIN IMMEDIATE.
        existing = store.get_run_by_idempotency_key(key, owner)
        if existing:
            record = store.get_run_record(existing["runID"])
            if record and record["request_hash"] == req_hash:
                return JSONResponse(existing)
            return JSONResponse({"errorCode": "idempotency_conflict"}, status_code=409)
        limit = cfg.review_max_run_usd if review else cfg.max_run_usd
        try:
            consent = Decimal(str(manifest.get("maxChargeUSD", limit)))
            if not consent.is_finite() or consent <= 0:
                raise ValueError
        except (ValueError, InvalidOperation):
            return JSONResponse({"errorCode": "invalid_consent"}, status_code=400)
        limit = min(limit, consent)
        if cfg.model not in servelab_schema._RATES:
            return JSONResponse({"errorCode": "model_unavailable"}, status_code=400)
        try:
            counter = count_tokens or count_input_tokens_live
            if provider_call is not None and count_tokens is None:
                raise ValueError("custom provider requires a counter")
            tokens = await counter(cfg.openai_api_key, payload)
            if type(tokens) is not int or tokens <= 0:
                raise ValueError
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
            return JSONResponse({"errorCode": "input_count_unavailable"}, status_code=503)
        plan = servelab_schema.plan_budget(
            model=cfg.model, est_input_tokens=tokens,
            configured_max_output_tokens=payload["max_output_tokens"],
            max_run_usd=limit,
            min_output_tokens=(servelab_schema.MIN_REVIEW_OUTPUT_TOKENS if review
                               else servelab_schema.MIN_AUTO_OUTPUT_TOKENS),
        )
        if not plan or not plan["withinBudget"]:
            return JSONResponse({"errorCode": "budget_exceeded", "maxRunUSD": format(limit, "f"),
                                 "estimatedInputTokens": tokens}, status_code=402)
        payload["max_output_tokens"] = plan["effectiveMaxOutputTokens"]
        return plan["estimatedUSD"]

    async def get_config(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)
        spent = store.daily_spent_usd()
        remaining = max(Decimal("0"), cfg.daily_budget_usd - spent)
        return JSONResponse({
            "enabled": True,
            "model": cfg.model,
            "maxFrames": cfg.max_frames,
            "maxRunUSD": format(cfg.max_run_usd.quantize(Decimal("0.000001")), "f"),
            "dailyBudgetUSD": format(cfg.daily_budget_usd.quantize(Decimal("0.000001")), "f"),
            "dailySpentUSD": format(spent, "f"),
            "dailyRemainingUSD": format(remaining.quantize(Decimal("0.000001")), "f"),
            "maxOutputTokens": cfg.max_output_tokens,
            "reviewMaxOutputTokens": cfg.review_max_output_tokens,
            "minAutoOutputTokens": servelab_schema.MIN_AUTO_OUTPUT_TOKENS,
            "minReviewOutputTokens": servelab_schema.MIN_REVIEW_OUTPUT_TOKENS,
            "maxImageSidePx": servelab_schema.MAX_IMAGE_SIDE_PX,
            "tariffDate": servelab_schema.TARIFF_DATE,
            "schemaVersion": servelab_schema.SERVELAB_SCHEMA_VERSION,
            "promptVersion": servelab_schema.SERVELAB_PROMPT_VERSION,
            "reviewPromptVersion": servelab_schema.SERVELAB_REVIEW_PROMPT_VERSION,
            "budgetVersion": 2,
            "authMode": "lab_token" if cfg.token else "session_bearer",
            "reviewMaxFrames": cfg.review_max_frames,
            "reviewMaxRunUSD": format(cfg.review_max_run_usd.quantize(Decimal("0.000001")), "f"),
        })

    async def create_run(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            owner_scope, _ = _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)

        if cfg.model not in servelab_schema.ALLOWED_MODELS:
            return JSONResponse({"error": "model unavailable", "errorCode": "model_unavailable"}, status_code=400)
        if not cfg.openai_api_key and provider_call is None:
            return JSONResponse({"error": "provider key missing", "errorCode": "server_misconfigured"}, status_code=503)

        idem_key = (request.headers.get("idempotency-key") or "").strip()
        if not idem_key or len(idem_key) > 128:
            return JSONResponse({"error": "missing idempotency key", "errorCode": "missing_idempotency_key"}, status_code=400)

        store.prune_expired()
        try:
            form = await request.form()
        except Exception:
            return JSONResponse({"error": "invalid multipart form", "errorCode": "invalid_request"}, status_code=400)
        manifest_field = form.get("manifest")
        if manifest_field is None:
            return JSONResponse({"error": "missing manifest", "errorCode": "invalid_request"}, status_code=400)
        manifest_raw = manifest_field if isinstance(manifest_field, str) else (await manifest_field.read()).decode("utf-8", errors="replace")
        manifest_raw_bytes = manifest_raw.encode("utf-8")
        if len(manifest_raw_bytes) > servelab_schema.MAX_AUTO_MANIFEST_BYTES:
            return JSONResponse({"error": "manifest too large", "errorCode": "payload_too_large"}, status_code=413)
        try:
            manifest_obj = json.loads(manifest_raw)
            manifest, frame_ids = _validate_manifest(manifest_obj, cfg)
        except (json.JSONDecodeError, ValueError) as exc:
            return JSONResponse({"error": str(exc), "errorCode": "invalid_manifest"}, status_code=400)

        frame_bytes: dict[int, bytes] = {}
        total_bytes = len(manifest_raw_bytes)
        for fid in frame_ids:
            upload = form.get(f"frame_{fid}")
            if upload is None or isinstance(upload, str):
                return JSONResponse({"error": f"missing frame_{fid}", "errorCode": "missing_frame"}, status_code=400)
            data = await upload.read()
            total_bytes += len(data)
            if total_bytes > _MAX_TOTAL_UPLOAD_BYTES:
                return JSONResponse({"error": "payload too large", "errorCode": "payload_too_large"}, status_code=413)
            if not data.startswith(_JPEG_MAGIC):
                return JSONResponse({"error": f"frame_{fid} is not JPEG", "errorCode": "invalid_frame_type"}, status_code=400)
            dims = _jpeg_dimensions(data)
            if dims is None:
                return JSONResponse({"error": f"frame_{fid} has invalid JPEG headers", "errorCode": "invalid_frame_dimensions"}, status_code=400)
            w_px, h_px = dims
            if max(w_px, h_px) > servelab_schema.MAX_IMAGE_SIDE_PX or (w_px * h_px) > servelab_schema.MAX_IMAGE_AREA_PX:
                return JSONResponse({"error": f"frame_{fid} exceeds image dimension limits", "errorCode": "invalid_frame_dimensions"}, status_code=400)
            frame_bytes[fid] = data

        locale = str(manifest.get("locale") or "ru")
        req_hash = _request_hash(manifest_raw_bytes, frame_bytes)
        api_payload = _build_openai_payload(
            config=cfg,
            manifest=manifest,
            frame_bytes_by_id=frame_bytes,
            locale=locale,
            use_json_schema=True,
        )
        # Drop raw JPEG bytes from closure memory as soon as request payload is prepared.
        frame_bytes.clear()
        est_usd = await get_budget(cfg, manifest, api_payload, owner_scope, idem_key, req_hash, review=False)
        if isinstance(est_usd, Response):
            return est_usd
        outcome, payload_or_snap = store.create_or_get_run(
            owner_scope=owner_scope,
            idempotency_key=idem_key,
            request_hash=req_hash,
            model=cfg.model,
            reserved_usd=est_usd,
            daily_budget_usd=cfg.daily_budget_usd,
            retention_hours=cfg.retention_hours,
        )
        if outcome == "conflict":
            return JSONResponse(
                {"error": "idempotency key reused with different payload", "errorCode": "idempotency_conflict"},
                status_code=409,
            )
        if outcome == "budget_exceeded":
            return JSONResponse(
                {"error": "daily budget exceeded", "errorCode": "budget_exceeded", **payload_or_snap},
                status_code=402,
            )
        if outcome == "replay":
            return JSONResponse(payload_or_snap, status_code=200)

        run_id = payload_or_snap["runID"]
        width = float(manifest["coordinates"]["width"])
        height = float(manifest["coordinates"]["height"])
        side = str(manifest["side"])

        trace_id = request.headers.get("x-servelab-trace", "")
        if re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", trace_id):
            parts = api_payload["input"][0]["content"]
            payload_or_snap["traceRequest"] = {
                "model": api_payload["model"],
                "promptVersion": servelab_schema.SERVELAB_PROMPT_VERSION,
                "maxOutputTokens": api_payload["max_output_tokens"],
                "reasoning": api_payload["reasoning"],
                "prompt": parts[0]["text"],
                "frames": [p["text"] for p in parts[1:] if p["type"] == "input_text"],
                "schema": api_payload["text"]["format"]["schema"],
            }
        else:
            trace_id = ""

        async def _execute_run() -> None:
            started = time.monotonic()
            try:
                store.mark_provider_started(run_id)
                resp = await call_provider(cfg.openai_api_key, api_payload)
                duration_ms = round((time.monotonic() - started) * 1000.0, 1)
                usage_calc = servelab_schema.calculate_usage_cost(
                    str(resp.get("model") or cfg.model),
                    resp.get("usage"),
                    tier=str(resp.get("service_tier") or "standard"),
                    cache_ttl="30m",
                )
                price_unknown = usage_calc["usd"] is None
                text = _extract_output_text(resp)
                if trace_id and text and len(text) <= 262144:
                    key = (owner_scope, run_id, trace_id)
                    if len(traces) >= 16:
                        traces.pop(next(iter(traces)))
                    traces[key] = text
                    asyncio.get_running_loop().call_later(120, traces.pop, key, None)
                resp_status = str(resp.get("status") or "completed")
                if resp_status != "completed":
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="incomplete",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="incomplete_response",
                        error_message="Model response did not complete.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return
                if not text:
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="invalid_output",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="invalid_output",
                        error_message="Empty model output.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return
                try:
                    raw_obj = json.loads(text)
                except json.JSONDecodeError:
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="invalid_json",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="invalid_json",
                        error_message="Model returned malformed JSON.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return

                normalized, status, warnings = servelab_schema.validate_analysis_result(
                    raw_obj,
                    expected_frame_ids=frame_ids,
                    width=width,
                    height=height,
                    run_id=run_id,
                    side=side,
                    frame_times={f["frameID"]: float(f["timeSeconds"]) for f in manifest["frames"]},
                )
                result_sha = servelab_schema.canonical_result_sha256(normalized)
                store.finalize_run(
                    run_id,
                    status=status,
                    stage="done",
                    usage=usage_calc,
                    actual_usd=usage_calc["usd"],
                    price_status=usage_calc["priceStatus"],
                    result=normalized,
                    result_sha256=result_sha,
                    warnings=warnings,
                    billing_may_still_apply=price_unknown,
                    ledger_status="unknown" if price_unknown else "completed",
                )
                logger.info(
                    "servelab run=%s status=%s frames=%d duration_ms=%s usd=%s",
                    run_id, status, len(frame_ids), duration_ms, usage_calc["usd"],
                )
            except asyncio.CancelledError:
                store.mark_cancelled(run_id, owner_scope)
                raise
            except ProviderHTTPError as exc:
                err_code = "rate_limited" if exc.status_code == 429 else ("model_unavailable" if exc.status_code == 404 else "provider_error")
                billing_possible = exc.status_code >= 500
                store.finalize_run(
                    run_id,
                    status="failed",
                    stage="provider_error",
                    actual_usd=None if billing_possible else "0.000000",
                    price_status=None,
                    error_code=err_code,
                    error_message=f"Provider returned status {exc.status_code}.",
                    billing_may_still_apply=billing_possible,
                    ledger_status="unknown" if billing_possible else "released",
                )
                logger.warning("servelab run=%s provider_status=%d code=%s", run_id, exc.status_code, exc.code)
            except httpx.TimeoutException:
                store.finalize_run(
                    run_id,
                    status="unknown",
                    stage="timeout",
                    error_code="timeout",
                    error_message="Provider request timed out; outcome unknown.",
                    billing_may_still_apply=True,
                    ledger_status="unknown",
                )
                logger.warning("servelab run=%s timeout", run_id)
            except Exception as exc:
                store.finalize_run(
                    run_id,
                    status="failed",
                    stage="error",
                    error_code="internal_error",
                    error_message="ServeLab processing error.",
                    billing_may_still_apply=True,
                    ledger_status="unknown",
                )
                logger.warning("servelab run=%s error=%s", run_id, type(exc).__name__)
            finally:
                frame_bytes.clear()
                active_tasks.pop(run_id, None)

        task = asyncio.create_task(_execute_run())
        active_tasks[run_id] = task
        return JSONResponse(payload_or_snap, status_code=202, headers={"Cache-Control": "no-store"})

    async def get_run_by_key(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            owner_scope, _ = _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)
        idem_key = request.path_params["idempotency_key"].strip()
        if not idem_key or len(idem_key) > 128:
            return JSONResponse({"error": "invalid idempotency key", "errorCode": "invalid_request"}, status_code=400)
        snap = store.get_run_by_idempotency_key(idem_key, owner_scope)
        if snap is None:
            return JSONResponse({"error": "not found", "errorCode": "not_found"}, status_code=404)
        return snapshot_response(request, owner_scope, snap)

    async def get_run(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            owner_scope, _ = _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)
        run_id = request.path_params["run_id"]
        snap = store.get_run(run_id, owner_scope)
        if snap is None:
            return JSONResponse({"error": "not found", "errorCode": "not_found"}, status_code=404)
        return snapshot_response(request, owner_scope, snap)

    async def cancel_run(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            owner_scope, _ = _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)
        run_id = request.path_params["run_id"]
        task = active_tasks.get(run_id)
        snap = store.mark_cancelled(run_id, owner_scope)
        if snap is None:
            return JSONResponse({"error": "not found", "errorCode": "not_found"}, status_code=404)
        if task is not None and not task.done():
            task.cancel()
        return JSONResponse(snap)

    async def create_review(request: Request) -> Response:
        cfg = cfg_factory()
        try:
            owner_scope, _ = _authorize(request, cfg, bearer_player)
        except ServeLabAuthError:
            return JSONResponse({"error": "unauthorized", "errorCode": "unauthorized"}, status_code=401)

        if cfg.model not in servelab_schema.ALLOWED_MODELS:
            return JSONResponse({"error": "model unavailable", "errorCode": "model_unavailable"}, status_code=400)
        if not cfg.openai_api_key and provider_call is None:
            return JSONResponse({"error": "provider key missing", "errorCode": "server_misconfigured"}, status_code=503)

        parent_run_id = request.path_params["parent_run_id"]
        parent_row = store.get_run_record(parent_run_id)
        if parent_row is None or parent_row["owner_scope"] != owner_scope:
            return JSONResponse(
                {"error": "parent run not found", "errorCode": "parent_not_found"},
                status_code=404,
            )
        if float(parent_row["expires_at"]) < time.time():
            return JSONResponse(
                {"error": "parent run expired", "errorCode": "parent_expired"},
                status_code=410,
            )
        if parent_row["mode"] == "auto_review":
            return JSONResponse(
                {"error": "cannot run review on a review run", "errorCode": "review_loop_forbidden"},
                status_code=400,
            )
        if parent_row["mode"] != "auto":
            return JSONResponse(
                {"error": "parent run must be auto", "errorCode": "invalid_parent_mode"},
                status_code=400,
            )
        if parent_row["status"] not in ("completed", "partial") or not parent_row["result_json"]:
            return JSONResponse(
                {"error": "parent run is not completed", "errorCode": "parent_not_ready"},
                status_code=409,
            )
        parent_result_sha = parent_row["result_sha256"] if "result_sha256" in set(parent_row.keys()) else None
        if not parent_result_sha:
            try:
                parent_result_sha = servelab_schema.canonical_result_sha256(json.loads(parent_row["result_json"]))
            except Exception:
                return JSONResponse(
                    {"error": "parent result unavailable", "errorCode": "parent_not_ready"},
                    status_code=409,
                )

        idem_key = (request.headers.get("idempotency-key") or "").strip()
        if not idem_key or len(idem_key) > 128:
            return JSONResponse({"error": "missing idempotency key", "errorCode": "missing_idempotency_key"}, status_code=400)

        store.prune_expired()
        try:
            form = await request.form()
        except Exception:
            return JSONResponse({"error": "invalid multipart form", "errorCode": "invalid_request"}, status_code=400)
        manifest_field = form.get("manifest")
        if manifest_field is None:
            return JSONResponse({"error": "missing manifest", "errorCode": "invalid_request"}, status_code=400)
        manifest_raw = manifest_field if isinstance(manifest_field, str) else (await manifest_field.read()).decode("utf-8", errors="replace")
        manifest_raw_bytes = manifest_raw.encode("utf-8")
        if len(manifest_raw_bytes) > servelab_schema.MAX_REVIEW_MANIFEST_BYTES:
            return JSONResponse({"error": "manifest too large", "errorCode": "payload_too_large"}, status_code=413)
        try:
            manifest_obj = json.loads(manifest_raw)
            manifest, frame_ids = _validate_review_manifest(manifest_obj, cfg, parent_run_id)
        except (json.JSONDecodeError, ValueError) as exc:
            return JSONResponse({"error": str(exc), "errorCode": "invalid_manifest"}, status_code=400)

        supplied_result_sha = str(manifest["parentResultSHA256"]).strip().lower()
        if not hmac.compare_digest(supplied_result_sha, str(parent_result_sha).lower()):
            return JSONResponse(
                {"error": "parent result version mismatch", "errorCode": "parent_version_mismatch"},
                status_code=409,
            )

        raw_bytes: dict[int, bytes] = {}
        overlay_bytes: dict[int, bytes] = {}
        total_bytes = len(manifest_raw_bytes)
        for fid in frame_ids:
            for prefix, target in (("raw", raw_bytes), ("overlay", overlay_bytes)):
                upload = form.get(f"{prefix}_{fid}")
                if upload is None or isinstance(upload, str):
                    return JSONResponse({"error": f"missing {prefix}_{fid}", "errorCode": "missing_frame"}, status_code=400)
                data = await upload.read()
                total_bytes += len(data)
                if total_bytes > _MAX_TOTAL_UPLOAD_BYTES:
                    return JSONResponse({"error": "payload too large", "errorCode": "payload_too_large"}, status_code=413)
                if not data.startswith(_JPEG_MAGIC):
                    return JSONResponse({"error": f"{prefix}_{fid} is not JPEG", "errorCode": "invalid_frame_type"}, status_code=400)
                dims = _jpeg_dimensions(data)
                if dims is None:
                    return JSONResponse({"error": f"{prefix}_{fid} has invalid JPEG headers", "errorCode": "invalid_frame_dimensions"}, status_code=400)
                w_px, h_px = dims
                if max(w_px, h_px) > servelab_schema.MAX_IMAGE_SIDE_PX or (w_px * h_px) > servelab_schema.MAX_IMAGE_AREA_PX:
                    return JSONResponse({"error": f"{prefix}_{fid} exceeds image dimension limits", "errorCode": "invalid_frame_dimensions"}, status_code=400)
                target[fid] = data

        locale = str(manifest.get("locale") or "ru")
        combined_hash_input: dict[int, bytes] = {}
        for fid in frame_ids:
            combined_hash_input[fid * 2] = raw_bytes[fid]
            combined_hash_input[fid * 2 + 1] = overlay_bytes[fid]
        req_hash = _request_hash(manifest_raw_bytes, combined_hash_input)
        api_payload = _build_openai_review_payload(
            config=cfg,
            manifest=manifest,
            raw_bytes_by_id=raw_bytes,
            overlay_bytes_by_id=overlay_bytes,
            locale=locale,
            use_json_schema=True,
        )
        raw_bytes.clear()
        overlay_bytes.clear()
        est_usd = await get_budget(cfg, manifest, api_payload, owner_scope, idem_key, req_hash, review=True)
        if isinstance(est_usd, Response):
            return est_usd
        outcome, payload_or_snap = store.create_or_get_run(
            owner_scope=owner_scope,
            idempotency_key=idem_key,
            request_hash=req_hash,
            model=cfg.model,
            reserved_usd=est_usd,
            daily_budget_usd=cfg.daily_budget_usd,
            retention_hours=cfg.retention_hours,
            mode="auto_review",
            parent_run_id=parent_run_id,
        )
        if outcome == "conflict":
            return JSONResponse(
                {"error": "idempotency key reused with different payload", "errorCode": "idempotency_conflict"},
                status_code=409,
            )
        if outcome == "budget_exceeded":
            return JSONResponse(
                {"error": "daily budget exceeded", "errorCode": "budget_exceeded", **payload_or_snap},
                status_code=402,
            )
        if outcome == "replay":
            return JSONResponse(payload_or_snap, status_code=200)

        run_id = payload_or_snap["runID"]
        width = float(manifest["coordinates"]["width"])
        height = float(manifest["coordinates"]["height"])

        async def _execute_review() -> None:
            started = time.monotonic()
            try:
                store.mark_provider_started(run_id)
                resp = await call_provider(cfg.openai_api_key, api_payload)
                duration_ms = round((time.monotonic() - started) * 1000.0, 1)
                usage_calc = servelab_schema.calculate_usage_cost(
                    str(resp.get("model") or cfg.model),
                    resp.get("usage"),
                    tier=str(resp.get("service_tier") or "standard"),
                    cache_ttl="30m",
                )
                price_unknown = usage_calc["usd"] is None
                resp_status = str(resp.get("status") or "completed")
                if resp_status != "completed":
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="incomplete",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="incomplete_response",
                        error_message="Review response did not complete.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return
                text = _extract_output_text(resp)
                if not text:
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="invalid_output",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="invalid_output",
                        error_message="Empty review output.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return
                try:
                    raw_obj = json.loads(text)
                except json.JSONDecodeError:
                    store.finalize_run(
                        run_id,
                        status="failed",
                        stage="invalid_json",
                        usage=usage_calc,
                        actual_usd=usage_calc["usd"],
                        price_status=usage_calc["priceStatus"],
                        error_code="invalid_json",
                        error_message="Review returned malformed JSON.",
                        billing_may_still_apply=True,
                        ledger_status="unknown" if price_unknown else "completed",
                    )
                    return

                normalized, status, warnings = servelab_schema.validate_review_result(
                    raw_obj,
                    expected_frame_ids=frame_ids,
                    width=width,
                    height=height,
                    parent_run_id=parent_run_id,
                )
                result_sha = servelab_schema.canonical_result_sha256(normalized)
                store.finalize_run(
                    run_id,
                    status=status,
                    stage="done",
                    usage=usage_calc,
                    actual_usd=usage_calc["usd"],
                    price_status=usage_calc["priceStatus"],
                    result=normalized,
                    result_sha256=result_sha,
                    warnings=warnings,
                    billing_may_still_apply=price_unknown,
                    ledger_status="unknown" if price_unknown else "completed",
                )
                logger.info(
                    "servelab review=%s parent=%s status=%s pairs=%d patches=%d duration_ms=%s usd=%s",
                    run_id, parent_run_id, status, len(frame_ids), len(normalized["patches"]), duration_ms, usage_calc["usd"],
                )
            except asyncio.CancelledError:
                store.mark_cancelled(run_id, owner_scope)
                raise
            except ProviderHTTPError as exc:
                err_code = "rate_limited" if exc.status_code == 429 else ("model_unavailable" if exc.status_code == 404 else "provider_error")
                billing_possible = exc.status_code >= 500
                store.finalize_run(
                    run_id,
                    status="failed",
                    stage="provider_error",
                    actual_usd=None if billing_possible else "0.000000",
                    price_status=None,
                    error_code=err_code,
                    error_message=f"Provider returned status {exc.status_code}.",
                    billing_may_still_apply=billing_possible,
                    ledger_status="unknown" if billing_possible else "released",
                )
            except httpx.TimeoutException:
                store.finalize_run(
                    run_id,
                    status="unknown",
                    stage="timeout",
                    error_code="timeout",
                    error_message="Review provider request timed out; outcome unknown.",
                    billing_may_still_apply=True,
                    ledger_status="unknown",
                )
            except Exception:
                store.finalize_run(
                    run_id,
                    status="failed",
                    stage="error",
                    error_code="internal_error",
                    error_message="ServeLab review processing error.",
                    billing_may_still_apply=True,
                    ledger_status="unknown",
                )
            finally:
                raw_bytes.clear()
                overlay_bytes.clear()
                active_tasks.pop(run_id, None)

        task = asyncio.create_task(_execute_review())
        active_tasks[run_id] = task
        return JSONResponse(payload_or_snap, status_code=202)

    return [
        Route("/lab/v1/config", get_config, methods=["GET"]),
        Route("/lab/v1/runs", create_run, methods=["POST"]),
        Route("/lab/v1/runs/by-key/{idempotency_key:str}", get_run_by_key, methods=["GET"]),
        Route("/lab/v1/runs/{parent_run_id:str}/review", create_review, methods=["POST"]),
        Route("/lab/v1/runs/{run_id:str}", get_run, methods=["GET"]),
        Route("/lab/v1/runs/{run_id:str}/cancel", cancel_run, methods=["POST"]),
    ]
