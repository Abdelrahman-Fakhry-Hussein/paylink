"""Unit tests: pure logic, no database, no network."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.modules.billers.aquaco import build_envelope, parse_envelope
from app.modules.fees.strategies import FeeCalculator, FixedFee, PercentageFee, TieredFee
from app.modules.fraud.rules import FraudContext, build_chain
from app.modules.payments.states import STATES, InvalidTransition, state_of
from app.shared.events import InMemoryEventBus
from app.shared.money import from_piasters, to_money, to_piasters
from app.shared.rules import default_rules

RULES = default_rules()


# ---------- money ----------


def test_money_is_exact_and_rounds_half_up():
    assert to_money("352.5") == Decimal("352.50")
    assert to_money("0.005") == Decimal("0.01")
    assert to_piasters(Decimal("352.50")) == 35250
    assert from_piasters(35250) == Decimal("352.50")
    assert to_money(0.1) + to_money(0.2) == Decimal("0.30")  # the float 0.1 + 0.2 would be 0.30000000000000004


# ---------- fees (Strategy) ----------


@pytest.mark.parametrize(
    ("strategy", "amount", "expected"),
    [
        (FixedFee("2.50"), "350.00", "2.50"),
        (PercentageFee("1.5", "1.00"), "100.00", "1.50"),
        (PercentageFee("1.5", "1.00"), "20.00", "1.00"),  # 0.30 is below the 1.00 minimum
        (TieredFee([{"up_to": "200.00", "fee": "2.00"}, {"up_to": None, "fee": "4.00"}]), "200.00", "2.00"),
        (TieredFee([{"up_to": "200.00", "fee": "2.00"}, {"up_to": None, "fee": "4.00"}]), "200.01", "4.00"),
    ],
)
def test_fee_strategies(strategy, amount, expected):
    assert strategy.fee(Decimal(amount)) == Decimal(expected)


def test_fee_calculator_picks_strategy_by_category():
    calc = FeeCalculator(RULES)
    today = date(2026, 12, 1)
    assert calc.fee_for("ELECTROCO", "electricity", Decimal("350.00"), today) == Decimal("2.50")
    assert calc.fee_for("TOPUPNET", "mobile", Decimal("100.00"), today) == Decimal("1.50")
    assert calc.fee_for("NETCO", "internet", Decimal("250.00"), today) == Decimal("4.00")


def test_promotion_makes_fee_zero_only_for_chosen_biller_and_dates():
    rules = {**RULES, "promotion": {"biller_code": "AQUACO", "start": "2026-12-01", "end": "2026-12-07"}}
    calc = FeeCalculator(rules)
    assert calc.fee_for("AQUACO", "water", Decimal("100"), date(2026, 12, 3)) == Decimal("0.00")
    assert calc.fee_for("AQUACO", "water", Decimal("100"), date(2026, 12, 8)) == Decimal("2.50")
    assert calc.fee_for("ELECTROCO", "electricity", Decimal("100"), date(2026, 12, 3)) == Decimal("2.50")


def test_agent_commission_is_40_percent_of_fee():
    assert FeeCalculator(RULES).commission(Decimal("2.50")) == Decimal("1.00")
    assert FeeCalculator(RULES).commission(Decimal("1.50")) == Decimal("0.60")


# ---------- fraud checks (Chain of Responsibility) ----------


def context(**overrides) -> FraudContext:
    values = dict(
        amount=Decimal("350.00"),
        verification_level="basic",
        blocked=False,
        today_total=Decimal("0"),
        recent_count=0,
        service_min=Decimal("5"),
        service_max=Decimal("10000"),
        rules=RULES,
        now=datetime(2026, 12, 1),
    )
    values.update(overrides)
    return FraudContext(**values)


def test_chain_passes_a_normal_payment():
    assert build_chain().check(context()).ok


@pytest.mark.parametrize(
    ("overrides", "reason_part"),
    [
        ({"blocked": True}, "blocked"),
        ({"amount": Decimal("4.99")}, "below the minimum"),
        ({"amount": Decimal("10000.01")}, "above the maximum"),
        ({"today_total": Decimal("4800"), "amount": Decimal("300")}, "Daily limit of 5000"),
        ({"recent_count": 5}, "Too many payments"),
    ],
)
def test_chain_rejects_with_clear_reason(overrides, reason_part):
    decision = build_chain().check(context(**overrides))
    assert not decision.ok and reason_part in decision.reason


def test_verified_account_has_higher_daily_limit():
    assert build_chain().check(context(verification_level="verified", today_total=Decimal("20000"))).ok


def test_velocity_rule_asks_for_10_minute_block_and_5th_payment_is_still_fine():
    assert build_chain().check(context(recent_count=4)).ok
    assert build_chain().check(context(recent_count=5)).block_minutes == 10


def test_first_failing_rule_stops_the_chain():
    decision = build_chain().check(context(blocked=True, recent_count=99))
    assert decision.reason == "Account is blocked" and decision.block_minutes == 0


# ---------- payment states (State) ----------

ALLOWED = {
    ("Initiated", "funds_held"): "FundsHeld",
    ("Initiated", "rejected"): "Rejected",
    ("FundsHeld", "sent_to_biller"): "SentToBiller",
    ("SentToBiller", "biller_confirmed"): "Completed",
    ("SentToBiller", "biller_refused"): "Failed",
    ("SentToBiller", "timeout"): "Unknown",
    ("Unknown", "biller_confirmed"): "Completed",
    ("Unknown", "biller_refused"): "Failed",
    ("Failed", "hold_released"): "Refunded",
}
EVENTS = {event for _, event in ALLOWED}


def test_every_allowed_transition_of_the_brief():
    for (state, event), target in ALLOWED.items():
        assert state_of(state).next_state(event).name == target


def test_every_other_transition_is_refused():
    for state in STATES:
        for event in EVENTS:
            if (state, event) not in ALLOWED:
                with pytest.raises(InvalidTransition):
                    state_of(state).next_state(event)


def test_final_states_and_unknown_is_never_refunded_directly():
    assert {name for name, s in STATES.items() if s.final} == {"Completed", "Rejected", "Refunded"}
    with pytest.raises(InvalidTransition):
        state_of("Unknown").next_state("hold_released")


# ---------- AquaCo XML translation (Adapter) ----------


def test_aquaco_envelope_round_trip_escapes_xml():
    xml = build_envelope("PayRequest", {"AccountNo": "123456", "TransRef": "PL<1>&"})
    assert "PL&lt;1&gt;&amp;" in xml
    assert parse_envelope(xml) == {"AccountNo": "123456", "TransRef": "PL<1>&"}


# ---------- event bus (Observer) ----------


def test_a_failing_listener_does_not_stop_the_others():
    bus, seen = InMemoryEventBus(), []

    def broken(payload):
        raise RuntimeError("SMS provider exploded")

    bus.subscribe("payment.completed", broken)
    bus.subscribe("payment.completed", lambda payload: seen.append(payload["reference"]))
    bus.publish("payment.completed", {"reference": "PL1"})
    assert seen == ["PL1"]
