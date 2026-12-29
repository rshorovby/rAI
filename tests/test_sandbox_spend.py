"""Local accounting tests. No SDK client, uploads, credentials, or network."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import ios_premium as premium
import sandbox_spend as spend
import storage
from ios_premium import PRODUCTION, SANDBOX

NEON = "gemini-4-neon"
HYDROGEN = "gemini-4-hydrogen"
NEON_MAX = 4_128_768
HYDROGEN_MAX = 2_064_384


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "rally.db")
    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_ENABLED", "1")
    monkeypatch.setenv("IOS_PREMIUM_SANDBOX_EXECUTION_ENABLED", "1")
    premium.initialize_tables(SANDBOX)
    assert not spend.active()
    yield
    assert not spend.active()


def _rows():
    with premium.connect(SANDBOX) as db:
        return [
            tuple(row)
            for row in db.execute("SELECT model, micros, settled FROM sandbox_spend")
        ]


def _response(**changes):
    usage = dict(
        prompt_token_count=2000,
        candidates_token_count=1000,
        thoughts_token_count=2000,
        total_token_count=5000,
        cached_content_token_count=1000,
    )
    usage.update(changes)
    return SimpleNamespace(usage_metadata=SimpleNamespace(**usage))


def _generate(send, model=NEON):
    return spend.run(SANDBOX, spend.generate, send, model, contents=["test"])


@pytest.mark.parametrize(
    "model,reservation,actual",
    [(NEON, NEON_MAX, 51_000), (HYDROGEN, HYDROGEN_MAX, 25_500)],
)
def test_reserve_before_send_then_charge_input_output_and_thinking(
    model, reservation, actual
):
    response = _response()

    def send(**kwargs):
        assert spend.active()
        assert kwargs["model"] == model
        assert kwargs["contents"] == ["test"]
        assert _rows() == [(model, reservation, 0)]
        return response

    assert _generate(send, model) is response
    assert _rows() == [(model, actual, 1)]
    # Released funds are available across subsequent independent requests.
    for _ in range(5):
        _generate(Mock(return_value=response), model)
    assert _rows() == [(model, actual, 1)] * 6


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(),
        SimpleNamespace(usage_metadata=None),
        _response(total_token_count=None),
        _response(total_token_count=3000),
        _response(thoughts_token_count=None),
        _response(candidates_token_count=None),
        _response(prompt_token_count=None),
        _response(thoughts_token_count=-1, total_token_count=2999),
    ],
)
def test_incomplete_or_inconsistent_usage_keeps_full_reservation(response):
    _generate(Mock(return_value=response))
    assert _rows() == [(NEON, NEON_MAX, 0)]


def test_timeout_and_unknown_usage_share_one_budget_across_models():
    with pytest.raises(TimeoutError):
        _generate(Mock(side_effect=TimeoutError("no response")))
    for _ in range(2):
        _generate(Mock(return_value=SimpleNamespace(usage_metadata=None)), HYDROGEN)
    assert sorted(_rows()) == sorted(
        [(NEON, NEON_MAX, 0), (HYDROGEN, HYDROGEN_MAX, 0), (HYDROGEN, HYDROGEN_MAX, 0)]
    )
    # The next reservation crosses the shared limit, even for the cheaper model.
    blocked = Mock()
    with pytest.raises(spend.BudgetUnavailable):
        _generate(blocked, HYDROGEN)
    blocked.assert_not_called()
    assert len(_rows()) == 3


def test_concurrent_requests_cannot_spend_inflight_reservations_twice():
    # Wait until every caller has either reserved or been denied. Successful
    # calls cannot release any funds while their peers still seek admission.
    decisions = Barrier(4, timeout=10)

    def send(**kwargs):
        decisions.wait()
        return _response()

    def attempt(_):
        try:
            _generate(send)
        except spend.BudgetUnavailable:
            decisions.wait()
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(attempt, range(4))) == 2
    assert _rows() == [(NEON, 51_000, 1)] * 2
    _generate(Mock(return_value=_response()))
    assert len(_rows()) == 3


@pytest.mark.parametrize("headroom,allowed", [(0, True), (-1, False)])
def test_exact_ten_dollar_boundary(headroom, allowed):
    _generate(Mock(return_value=_response()))
    with premium.connect(SANDBOX) as db:
        db.execute(
            "UPDATE sandbox_spend SET micros=?",
            (10_000_000 - HYDROGEN_MAX - headroom,),
        )
    send = Mock(return_value=SimpleNamespace(usage_metadata=None))
    if allowed:
        _generate(send, HYDROGEN)
        assert sum(row[1] for row in _rows()) == 10_000_000
    else:
        with pytest.raises(spend.BudgetUnavailable):
            _generate(send, HYDROGEN)
        send.assert_not_called()


def test_scope_is_local_to_each_call_and_restored_after_exception():
    def inner():
        assert not spend.active()
        assert spend.run(SANDBOX, spend.active)
        assert not spend.active()
        raise RuntimeError("test")

    def outer(value, *, suffix):
        assert spend.active()
        with pytest.raises(RuntimeError, match="test"):
            spend.run(PRODUCTION, inner)
        assert spend.active()
        return value + suffix

    assert spend.run(SANDBOX, outer, "sand", suffix="box") == "sandbox"
    assert not spend.run(PRODUCTION, spend.active)
    assert not spend.active()


def test_call_context_does_not_cross_parallel_environments():
    barrier = Barrier(2, timeout=10)

    def current():
        barrier.wait()
        return spend.active()

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(spend.run, SANDBOX, current)
        two = pool.submit(spend.run, PRODUCTION, current)
        assert one.result() is True
        assert two.result() is False


@pytest.mark.parametrize("model", ["", "unknown", NEON + "-unverified"])
def test_unknown_model_has_no_default_rate_and_never_reaches_provider(model):
    send = Mock()
    with pytest.raises(spend.BudgetUnavailable):
        _generate(send, model)
    send.assert_not_called()
