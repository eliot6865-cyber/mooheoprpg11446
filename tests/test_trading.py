from decimal import Decimal

import pytest

from app.domain.models import CharacterRecord, CombatEncounterRecord, EventRecord, GameState, InjuryRecord, ItemRecord
from app.domain.npc_models import NpcTravelRecord, PlayerTravelRecord, TravelRouteRecord, TravelSegmentRecord
from app.services.trading import settle_item_trade


def trade_state(*, buyer_balance=1000, holder="seller", item_location="market"):
    buyer = CharacterRecord(
        character_id="buyer", name="구매자", currency_wen=buyer_balance, location="market",
    )
    seller = CharacterRecord(
        character_id="seller", name="판매자", currency_wen=100, location="market",
    )
    acquisition = EventRecord(
        event_id="event-acquire",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["seller", "item-trade"],
        event_type="물품 취득",
        result="취득",
    )
    item = ItemRecord(
        item_id="item-trade",
        category="잡화",
        name="교역용 물품",
        quantity=2,
        weight="미확인",
        owner_id="seller",
        holder_id=holder,
        current_location=item_location,
        acquisition_event_id="event-acquire",
    )
    return GameState(
        player=buyer,
        npcs=[seller],
        items=[item],
        events=[acquisition],
        world_tick_shijin=2,
    )


def settle(state, **overrides):
    args = {
        "trade_id": "trade-1",
        "buyer_id": "buyer",
        "seller_id": "seller",
        "item_id": "item-trade",
        "amount_wen": 500,
        "trade_location_id": "market",
        "buyer_agreed": True,
        "seller_agreed": True,
        "currency_transaction_id": "tx-trade",
        "currency_event_id": "event-money",
        "item_event_id": "event-item",
        "occurred_at": "서기 900년 1월 1일 축시",
        "current_shijin": 2,
    }
    args.update(overrides)
    return settle_item_trade(state, **args)


def _trade_state_with_unavailable_party(reason):
    state = trade_state()
    data = state.model_dump()
    if reason in {"buyer_traveling", "seller_traveling"}:
        segment = TravelSegmentRecord(
            origin_location_id="market",
            destination_location_id="away",
            distance_li=Decimal("10"),
            travel_time_shijin=2,
            travel_mode="육로",
        )
        route = TravelRouteRecord(
            route_id="market-away",
            origin_location_id="market",
            destination_location_id="away",
            segments=[segment],
        )
        data["travel_routes"] = [route.model_dump()]
        if reason == "buyer_traveling":
            data["player_travels"] = [PlayerTravelRecord(
                travel_id="buyer-trip",
                player_id="buyer",
                route_ids=["market-away"],
                origin_location_id="market",
                destination_location_id="away",
                segments=[segment],
                started_at_shijin=2,
                elapsed_shijin=0,
                current_location_id="market",
                distance_traveled_li=Decimal("0"),
                speed_multiplier=Decimal("1"),
                status="이동중",
            ).model_dump()]
        else:
            data["npc_travels"] = [NpcTravelRecord(
                travel_id="seller-trip",
                npc_id="seller",
                route_id="market-away",
                started_at_shijin=2,
                elapsed_shijin=0,
                current_location_id="market",
                distance_traveled_li=Decimal("0"),
                status="이동중",
            ).model_dump()]
    elif reason == "combat":
        stats = {"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40}
        data["player"] = state.player.model_copy(update={
            "realm": "삼류", "realm_stage": "초입",
            "hp": 100, "max_hp": 100, "mp": 100, "max_mp": 100,
            "core_stats": stats,
        }).model_dump()
        data["npcs"] = [state.npcs[0].model_copy(update={
            "realm": "삼류", "realm_stage": "초입",
            "hp": 100, "max_hp": 100, "mp": 100, "max_mp": 100,
            "core_stats": stats,
        }).model_dump()]
        encounter = CombatEncounterRecord(
            encounter_id="trade-combat",
            participant_ids=["buyer", "seller"],
            turn_order=["buyer", "seller"],
            ap_per_round={"buyer": 2, "seller": 2},
            ap_remaining={"buyer": 2, "seller": 2},
            current_actor_id="buyer",
            location_id="market",
            started_at_shijin=2,
            status="진행중",
        )
        data["combat_encounters"] = [encounter.model_dump()]
    else:
        injury = InjuryRecord(
            injury_id="trade-incapacitating-injury",
            name="행동 불능 부상",
            severity="중증",
            incapacitated=True,
        )
        data["player"] = state.player.model_copy(update={"injuries": [injury]}).model_dump()
    return GameState.model_validate(data)


def _create_offer_for_test(state):
    from app.services.trading import create_trade_offer
    return create_trade_offer(
        state,
        offer_id="trade-offer-unavailable",
        buyer_id="buyer",
        seller_id="seller",
        item_id="item-trade",
        amount_wen=500,
        location_id="market",
        buyer_agreed=True,
        seller_agreed=True,
        offer_event_id="event-offer-unavailable",
        currency_transaction_id="tx-offer-unavailable",
        currency_event_id="event-offer-money-unavailable",
        item_event_id="event-offer-item-unavailable",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
    )


@pytest.mark.parametrize("reason", ["buyer_traveling", "seller_traveling", "combat", "incapacitated"])
@pytest.mark.parametrize("operation", ["settle", "offer"])
def test_trade_rejects_participants_who_are_traveling_fighting_or_incapacitated(reason, operation):
    state = _trade_state_with_unavailable_party(reason)
    before = state.model_dump()

    with pytest.raises(ValueError, match="participants must be present and able to act"):
        settle(state) if operation == "settle" else _create_offer_for_test(state)

    assert state.model_dump() == before


def test_trade_settlement_moves_full_stack_and_money_atomically():
    state = trade_state()
    updated = settle(state)
    assert updated.player.currency_wen == 500
    assert updated.npcs[0].currency_wen == 600
    item = updated.items[0]
    assert item.owner_id == "buyer"
    assert item.holder_id == "buyer"
    assert item.current_location == "market"
    assert item.quantity == 2
    assert updated.trades[0].quantity == 2
    assert updated.trades[0].amount_wen == 500
    assert updated.currency_transactions[0].transaction_type == "거래"
    assert len(updated.events) == 3
    assert state.player.currency_wen == 1000
    assert state.items[0].owner_id == "seller"


def test_trade_settlement_rejects_insufficient_funds_without_partial_transfer():
    state = trade_state(buyer_balance=1)
    with pytest.raises(ValueError, match="insufficient currency"):
        settle(state)
    assert state.player.currency_wen == 1
    assert state.npcs[0].currency_wen == 100
    assert state.items[0].owner_id == "seller"
    assert state.trades == []


def test_trade_requires_explicit_agreement_from_both_parties():
    with pytest.raises(ValueError, match="both buyer and seller"):
        settle(trade_state(), buyer_agreed=True, seller_agreed=False)


def test_trade_requires_seller_to_own_and_hold_the_stack():
    with pytest.raises(ValueError, match="own and currently hold"):
        settle(trade_state(holder="carrier"))


def test_trade_requires_buyer_seller_and_item_at_same_location():
    with pytest.raises(ValueError, match="same trade location"):
        settle(trade_state(item_location="other-market"))


def test_trade_rejects_duplicate_trade_id_and_boolean_price():
    updated = settle(trade_state())
    with pytest.raises(ValueError, match="trade ID already exists"):
        settle(updated, currency_transaction_id="tx-two", currency_event_id="money-two", item_event_id="item-two")
    with pytest.raises(ValueError, match="positive integer"):
        settle(trade_state(), amount_wen=True)


def test_trade_rejects_stale_clock_and_unknown_item_without_state_change():
    state = trade_state()
    with pytest.raises(ValueError, match="current world clock"):
        settle(state, current_shijin=1)
    with pytest.raises(ValueError, match="unknown item"):
        settle(state, item_id="missing")
    assert state.player.currency_wen == 1000
    assert state.trades == []


def test_npc_trade_schedule_settles_mutually_agreed_offer_atomically():
    from app.domain.models import NpcScheduleRecord
    from app.services.world_clock import advance_world_time_on_canonical_calendar
    from app.services.trading import create_trade_offer

    state = trade_state()
    offered = create_trade_offer(
        state,
        offer_id="trade-npc-1",
        buyer_id="buyer",
        seller_id="seller",
        item_id="item-trade",
        amount_wen=500,
        location_id="market",
        buyer_agreed=True,
        seller_agreed=True,
        offer_event_id="event-offer",
        currency_transaction_id="tx-npc",
        currency_event_id="event-npc-money",
        item_event_id="event-npc-item",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-npc-trade",
        npc_id="seller",
        due_at_shijin=3,
        action_type="trade",
        target_id="trade-npc-1",
        precondition_key="trade_ready",
        execution_id="execution-npc-trade",
        event_id="event-schedule-trade",
    )
    offered = GameState.model_validate({
        **offered.model_dump(),
        "npc_schedules": [schedule.model_dump()],
    })
    updated = advance_world_time_on_canonical_calendar(
        offered, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.trade_offers[0].status == "체결"
    assert updated.trades[0].trade_id == "trade-npc-1"
    assert updated.player.currency_wen == 500
    assert updated.npcs[0].currency_wen == 600
    assert updated.items[0].owner_id == "buyer"
    assert updated.npc_schedules[0].status == "executed"


@pytest.mark.parametrize("reason", ["buyer_traveling", "seller_traveling", "buyer_fighting", "buyer_incapacitated"])
def test_npc_trade_schedule_waits_when_either_party_cannot_act(reason):
    from app.domain.npc_models import NpcScheduleRecord
    from app.services.trading import create_trade_offer
    from app.services.world_clock import advance_world_time_on_canonical_calendar

    base = trade_state()
    offered = _create_offer_for_test(base)
    if reason in {"buyer_traveling", "seller_traveling", "buyer_incapacitated"}:
        unavailable = _trade_state_with_unavailable_party(
            "buyer_traveling" if reason == "buyer_traveling"
            else "seller_traveling" if reason == "seller_traveling"
            else "incapacitated"
        )
        offered = GameState.model_validate({
            **offered.model_dump(),
            "player": unavailable.player.model_dump(),
            "npcs": [item.model_dump() for item in unavailable.npcs],
            "travel_routes": [item.model_dump() for item in unavailable.travel_routes],
            "player_travels": [item.model_dump() for item in unavailable.player_travels],
            "npc_travels": [item.model_dump() for item in unavailable.npc_travels],
        })
    else:
        stats = {"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40}
        buyer = offered.player.model_copy(update={
            "realm": "삼류", "realm_stage": "초입",
            "hp": 100, "max_hp": 100, "mp": 100, "max_mp": 100,
            "core_stats": stats,
        })
        opponent = buyer.model_copy(update={"character_id": "opponent", "name": "상대"})
        encounter = CombatEncounterRecord(
            encounter_id="buyer-combat",
            participant_ids=["buyer", "opponent"],
            turn_order=["buyer", "opponent"],
            ap_per_round={"buyer": 2, "opponent": 2},
            ap_remaining={"buyer": 2, "opponent": 2},
            current_actor_id="buyer",
            location_id="market",
            started_at_shijin=2,
            status="진행중",
        )
        offered = GameState.model_validate({
            **offered.model_dump(),
            "player": buyer.model_dump(),
            "npcs": [*offered.npcs, opponent.model_dump()],
            "combat_encounters": [encounter.model_dump()],
        })

    schedule = NpcScheduleRecord(
        schedule_id="schedule-unavailable-trade",
        npc_id="seller",
        due_at_shijin=3,
        action_type="trade",
        target_id="trade-offer-unavailable",
        precondition_key="trade_ready",
        execution_id="execution-unavailable-trade",
        event_id="event-schedule-unavailable-trade",
    )
    offered = GameState.model_validate({
        **offered.model_dump(),
        "npc_schedules": [schedule.model_dump()],
    })

    updated = advance_world_time_on_canonical_calendar(
        offered, elapsed_shijin=1,
        world_preconditions_by_tick={3: {"trade_ready": True}},
    )

    assert updated.trade_offers[0].status == "대기"
    assert updated.npc_schedules[0].status == "pending"
    assert updated.trades == []
    assert updated.player.currency_wen == 1000
    assert updated.npcs[0].currency_wen == 100


def test_npc_trade_schedule_waits_when_buyer_cannot_pay():
    from app.domain.models import NpcScheduleRecord
    from app.services.world_clock import advance_world_time_on_canonical_calendar
    from app.services.trading import create_trade_offer

    state = trade_state(buyer_balance=1)
    offered = create_trade_offer(
        state, offer_id="trade-poor", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=500, location_id="market",
        buyer_agreed=True, seller_agreed=True, offer_event_id="event-offer-poor",
        currency_transaction_id="tx-poor", currency_event_id="event-money-poor",
        item_event_id="event-item-poor", occurred_at="시각", current_shijin=2,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-poor", npc_id="seller", due_at_shijin=3,
        action_type="trade", target_id="trade-poor", precondition_key="trade_ready",
        execution_id="execution-poor", event_id="event-money-poor",
    )
    offered = GameState.model_validate({**offered.model_dump(), "npc_schedules": [schedule.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        offered, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.trade_offers[0].status == "대기"
    assert updated.npc_schedules[0].status == "pending"
    assert updated.player.currency_wen == 1
    assert updated.trades == []


def test_trade_offer_rejects_reserved_settlement_ids_that_are_already_in_use():
    state = trade_state()
    with pytest.raises(ValueError, match="settlement event ID is already in use"):
        from app.services.trading import create_trade_offer
        create_trade_offer(
            state, offer_id="trade-reserved", buyer_id="buyer", seller_id="seller",
            item_id="item-trade", amount_wen=100, location_id="market",
            buyer_agreed=True, seller_agreed=True, offer_event_id="event-new",
            currency_transaction_id="tx-new", currency_event_id="event-acquire",
            item_event_id="event-item-new", occurred_at="시각", current_shijin=2,
        )


def test_npc_goal_plans_and_completes_a_mutually_agreed_trade():
    from app.domain.npc_models import NpcGoalRecord
    from app.services.npc_autonomy import create_npc_goal
    from app.services.world_clock import advance_world_time_on_canonical_calendar
    from app.services.trading import create_trade_offer

    state = trade_state()
    offered = create_trade_offer(
        state,
        offer_id="trade-goal-1",
        buyer_id="buyer",
        seller_id="seller",
        item_id="item-trade",
        amount_wen=500,
        location_id="market",
        buyer_agreed=True,
        seller_agreed=True,
        offer_event_id="event-goal-offer",
        currency_transaction_id="tx-goal-trade",
        currency_event_id="event-goal-money",
        item_event_id="event-goal-item",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
    )
    goal = NpcGoalRecord(
        goal_id="goal-trade",
        npc_id="seller",
        goal_type="거래",
        description="합의된 물품을 판매한다",
        priority=70,
        urgency=60,
        created_at_shijin=2,
        action_type="trade",
        target_id="trade-goal-1",
        precondition_key="trade_ready",
        source_event_id="event-goal-offer",
    )
    offered = GameState.model_validate({**offered.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        offered, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.trade_offers[0].status == "체결"
    assert updated.npc_goals[0].status == "완료"
    assert updated.npc_schedules[0].status == "executed"
    assert updated.trades[0].trade_id == "trade-goal-1"
    assert updated.items[0].owner_id == "buyer"


def test_direct_trade_cannot_bypass_an_existing_pending_trade_offer():
    from app.services.trading import create_trade_offer

    state = trade_state()
    offered = create_trade_offer(
        state, offer_id="reserved-offer", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=400, location_id="market",
        buyer_agreed=True, seller_agreed=True, offer_event_id="event-offer",
        currency_transaction_id="tx-reserved", currency_event_id="event-reserved-money",
        item_event_id="event-reserved-item", occurred_at="시각", current_shijin=2,
    )
    with pytest.raises(ValueError, match="reserved by a pending trade offer"):
        settle(
            offered, trade_id="unrelated-direct-trade",
            currency_transaction_id="tx-direct", currency_event_id="event-direct-money",
            item_event_id="event-direct-item",
        )
    assert offered.player.currency_wen == 1000
    assert offered.items[0].owner_id == "seller"
    assert offered.trade_offers[0].status == "대기"
    assert offered.trades == []
    assert len(offered.currency_transactions) == 0


def test_game_state_rejects_multiple_pending_trade_offers_for_same_item():
    from app.domain.models import TradeOfferRecord
    from app.services.trading import create_trade_offer

    state = trade_state()
    first = create_trade_offer(
        state, offer_id="offer-first", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=100, location_id="market",
        buyer_agreed=True, seller_agreed=True, offer_event_id="event-first",
        currency_transaction_id="tx-first", currency_event_id="event-first-money",
        item_event_id="event-first-item", occurred_at="시각", current_shijin=2,
    )
    second_event = EventRecord(
        event_id="event-second-offer", occurred_at="시각", location="market",
        related_entities=["offer-second", "item-trade", "buyer", "seller"],
        event_type="거래 제안", result="200문 합의",
    )
    second = TradeOfferRecord(
        offer_id="offer-second", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=200, location_id="market",
        created_at_shijin=2, buyer_agreed=True, seller_agreed=True,
        status="대기", offer_event_id="event-second-offer",
        currency_transaction_id="tx-second", currency_event_id="event-second-money",
        item_event_id="event-second-item",
    )
    with pytest.raises(ValueError, match="duplicate pending_trade_offer_item_id"):
        GameState.model_validate({
            **first.model_dump(),
            "trade_offers": [*first.trade_offers, second.model_dump()],
            "events": [*first.events, second_event.model_dump()],
        })



def test_game_state_rejects_trade_event_result_and_location_tampering():
    state = settle(trade_state())
    with pytest.raises(ValueError, match="invalid payment event"):
        GameState.model_validate({**state.model_dump(), "events": [
            event.model_copy(update={"result": "1문 지급"}).model_dump()
            if event.event_id == "event-money" else event.model_dump()
            for event in state.events
        ]})
    with pytest.raises(ValueError, match="invalid item transfer event"):
        GameState.model_validate({**state.model_dump(), "events": [
            event.model_copy(update={"location": "other-market"}).model_dump()
            if event.event_id == "event-item" else event.model_dump()
            for event in state.events
        ]})


def test_game_state_rejects_trade_offer_and_npc_execution_event_tampering():
    from app.domain.models import NpcScheduleRecord
    from app.services.trading import create_trade_offer
    from app.services.world_clock import advance_world_time_on_canonical_calendar

    state = trade_state()
    offered = create_trade_offer(
        state, offer_id="offer-ledger", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=500, location_id="market",
        buyer_agreed=True, seller_agreed=True, offer_event_id="event-offer-ledger",
        currency_transaction_id="tx-ledger", currency_event_id="event-money-ledger",
        item_event_id="event-item-ledger", occurred_at="시각", current_shijin=2,
    )
    with pytest.raises(ValueError, match="invalid proposal event"):
        GameState.model_validate({**offered.model_dump(), "events": [
            event.model_copy(update={"result": "다른 금액"})
            .model_dump() if event.event_id == "event-offer-ledger" else event.model_dump()
            for event in offered.events
        ]})

    schedule = NpcScheduleRecord(
        schedule_id="schedule-ledger", npc_id="seller", due_at_shijin=3,
        action_type="trade", target_id="offer-ledger", precondition_key="trade_ready",
        execution_id="execution-ledger", event_id="event-schedule-ledger",
    )
    scheduled = GameState.model_validate({
        **offered.model_dump(), "npc_schedules": [schedule.model_dump()],
    })
    completed = advance_world_time_on_canonical_calendar(
        scheduled, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    with pytest.raises(ValueError, match="invalid execution record or event"):
        GameState.model_validate({**completed.model_dump(), "events": [
            event.model_copy(update={"location": "other-market"}).model_dump()
            if event.event_id == "event-schedule-ledger" else event.model_dump()
            for event in completed.events
        ]})


def test_cancelled_trade_offer_rejects_orphaned_settlement_records():
    from app.domain.models import CurrencyTransactionRecord, EventRecord
    from app.services.trading import create_trade_offer

    state = trade_state()
    offered = create_trade_offer(
        state, offer_id="cancelled-offer", buyer_id="buyer", seller_id="seller",
        item_id="item-trade", amount_wen=100, location_id="market",
        buyer_agreed=True, seller_agreed=True, offer_event_id="event-cancelled-offer",
        currency_transaction_id="tx-cancelled", currency_event_id="event-cancelled-money",
        item_event_id="event-cancelled-item", occurred_at="시각", current_shijin=2,
    )
    cancelled = offered.trade_offers[0].model_copy(update={"status": "취소"})
    valid_cancelled_state = GameState.model_validate({
        **offered.model_dump(),
        "trade_offers": [cancelled.model_dump()],
    })
    assert valid_cancelled_state.trade_offers[0].status == "취소"

    payment = EventRecord(
        event_id="event-cancelled-money", occurred_at="시각",
        related_entities=["cancelled-offer", "buyer", "seller"],
        event_type="화폐 이동", result="100문 지급",
    )
    transaction = CurrencyTransactionRecord(
        transaction_id="tx-cancelled", from_character_id="buyer",
        to_character_id="seller", amount_wen=100, transaction_type="거래",
        occurred_at_shijin=2, event_id="event-cancelled-money",
    )
    with pytest.raises(ValueError, match="already has a currency transaction"):
        GameState.model_validate({
            **valid_cancelled_state.model_dump(),
            "currency_transactions": [transaction.model_dump()],
            "events": [*valid_cancelled_state.events, payment.model_dump()],
        })

    item_event = EventRecord(
        event_id="event-cancelled-item", occurred_at="시각", location="market",
        related_entities=["cancelled-offer", "item-trade", "buyer", "seller"],
        event_type="물품 소유·보유 상태 변경",
        result="거래로 소유권 및 보유권 이전",
    )
    with pytest.raises(ValueError, match="already has settlement events"):
        GameState.model_validate({
            **valid_cancelled_state.model_dump(),
            "events": [*valid_cancelled_state.events, item_event.model_dump()],
        })
