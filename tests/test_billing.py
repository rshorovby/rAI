from pathlib import Path
from unittest.mock import patch

import billing
import storage


def _tmp_db(tmp_path: Path):
    return patch.object(storage, "DB_PATH", tmp_path / "t.db")


def test_open_beta_unlimited_by_default(tmp_path):
    with _tmp_db(tmp_path), patch.object(billing, "MONETIZATION_ENABLED", False):
        plan = billing.get_plan(1)
        assert plan.plan == billing.PLAN_FREE
        assert plan.analyses_left == billing.OPEN_BETA_ANALYSES_PER_MONTH
        assert plan.max_video_seconds == billing.OPEN_BETA_MAX_VIDEO_SECONDS
        assert billing.has_quota(1)
        storage.save_session(1, "## Краткое резюме\nx\n")
        storage.save_session(1, "## Краткое резюме\ny\n")
        assert billing.has_quota(1)


def test_default_free_quota(tmp_path):
    with _tmp_db(tmp_path), patch.object(billing, "MONETIZATION_ENABLED", True):
        plan = billing.get_plan(1)
        assert plan.plan == billing.PLAN_FREE
        assert plan.analyses_left == billing.FREE_ANALYSES_PER_MONTH
        assert billing.has_quota(1)


def test_grant_pro_and_idempotent(tmp_path):
    with _tmp_db(tmp_path), patch.object(billing, "MONETIZATION_ENABLED", True):
        first = billing.grant_pro(7, months=1, payment_id="pay-1")
        assert first["plan"] == billing.PLAN_AI_PRO
        second = billing.grant_pro(7, months=1, payment_id="pay-1")
        assert second["expires_at"] == first["expires_at"]
        assert billing.is_pro(7)
        plan = billing.get_plan(7)
        assert plan.is_pro
        assert plan.analyses_limit == billing.PRO_ANALYSES_PER_MONTH


def test_admin_grant_pro_without_payment(tmp_path):
    with _tmp_db(tmp_path), patch.object(billing, "MONETIZATION_ENABLED", True):
        sub = billing.grant_pro(
            42, months=2, provider=billing.PROVIDER_ADMIN, payment_id=None
        )
        assert sub["plan"] == billing.PLAN_AI_PRO
        assert sub["provider"] == billing.PROVIDER_ADMIN
        assert sub["last_payment_id"] is None
        assert billing.is_pro(42)
        with storage._connect() as conn:
            storage._init_db(conn)
            n = conn.execute("SELECT COUNT(*) AS c FROM payments").fetchone()["c"]
        assert n == 0


def test_quota_decreases_with_sessions(tmp_path):
    # Первый разбор не входит в месячные 2. Три сессии = подарок + 2 учтённых.
    with _tmp_db(tmp_path), patch.object(billing, "MONETIZATION_ENABLED", True):
        storage.save_session(3, "## Краткое резюме\nx\n")
        storage.save_session(3, "## Краткое резюме\ny\n")
        storage.save_session(3, "## Краткое резюме\nz\n")
        plan = billing.get_plan(3)
        assert plan.analyses_used == 2
        assert plan.analyses_left == 0
        assert not billing.has_quota(3)


def test_parse_stars_payload():
    payload = billing.stars_payload(42)
    parsed = billing.parse_stars_payload(payload)
    assert parsed is not None
    assert parsed.player_id == 42
    assert parsed.sku == billing.SKU_AI_PRO
    assert billing.parse_stars_payload("junk") is None
