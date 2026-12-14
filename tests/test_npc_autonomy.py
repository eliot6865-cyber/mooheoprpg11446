from decimal import Decimal
from typing import get_type_hints

import pytest
from pydantic import ValidationError

from app.domain.models import CharacterRecord, CombatEncounterRecord, EventRecord, GameState, ItemRecord, RelationshipRecord, QuestParticipationRecord, QuestRecord, RewardDefinitionRecord, TradeOfferRecord
from app.domain.npc_models import (
    InformationRecord,
    InformationTransmissionPlanRecord,
    NpcGoalRecord,
    OpportunityAcquisitionRecord,
    OpportunityDiscoveryRecord,
    NpcMessageRecord,
    NpcScheduleRecord,
    NpcTravelRecord,
    OpportunityRecord,
    ScheduleExecutionRecord,
    TravelRouteRecord,
    TravelSegmentRecord,
)
from app.services.world_clock import advance_world_time_on_canonical_calendar
from app.services.npc_autonomy import (
    _npc_is_unable_to_act,
    advance_npc_travels,
    advance_world_time,
    deliver_due_npc_messages,
    execute_npc_schedule,
    record_opportunity_acquisition,
    record_opportunity_discovery,
    run_due_npc_schedules,
    plan_npc_goal_schedules,
    generate_npc_opportunity_goals,
    generate_npc_information_goals,
    generate_npc_faction_information_plans,
    generate_npc_quest_goals,
    generate_npc_trade_goals,
    generate_npc_message_goals,
    generate_npc_hostility_encounters,
    generate_npc_training_goals,
    create_npc_goal,
    complete_npc_quests_from_evidence,
    _npc_goal_score,
)


def route_record():
    return TravelRouteRecord(
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[
            TravelSegmentRecord(
                origin_location_id="place-a",
                destination_location_id="place-b",
                distance_li=Decimal("100"),
                travel_time_shijin=2,
                travel_mode="도보",
            )
        ],
    )


def npc_state(*, schedule=None, opportunity=None, message=None, info=None, quest=None, npc_location="place-a", player_location="place-b"):
    npc = CharacterRecord(character_id="npc-a", name="NPC A", location=npc_location, hp=100)
    player = CharacterRecord(character_id="player", name="주인공", location=player_location, hp=100)
    events = [EventRecord(event_id="source-event", occurred_at="서기 900년 1월 1일 자시", event_type="정보 원천")]
    return GameState(
        player=player,
        npcs=[npc],
        events=events,
        travel_routes=[route_record()],
        npc_schedules=[schedule] if schedule else [],
        quests=[quest] if quest else [],
        opportunities=[opportunity] if opportunity else [],
        npc_messages=[message] if message else [],
        information=[info] if info else [],
    )


def test_npc_generates_and_executes_agreed_trade_goal_and_completes_matching_quest():
    player = CharacterRecord(
        character_id="player", name="주인공", location="place-a", hp=100, currency_wen=100,
    )
    npc = CharacterRecord(
        character_id="npc-a", name="甲", location="place-a", hp=100, currency_wen=0,
    )
    item = ItemRecord(
        item_id="item-trade-goal", category="잡화", name="옥패", quantity=1,
        weight="1", owner_id="npc-a", holder_id="npc-a", current_location="place-a",
        acquisition_event_id="event-item-origin",
    )
    offer = TradeOfferRecord(
        offer_id="offer-goal",
        buyer_id="player", seller_id="npc-a", item_id=item.item_id,
        amount_wen=50, location_id="place-a", created_at_shijin=0,
        buyer_agreed=True, seller_agreed=True,
        offer_event_id="event-offer-goal",
        currency_transaction_id="tx-trade-goal",
        currency_event_id="event-payment-goal",
        item_event_id="event-transfer-goal",
    )
    quest = QuestRecord(
        quest_id="quest-trade-goal",
        status="진행중",
        objective={"evidence_requirements": [{
            "event_type": "NPC 거래 실행",
            "related_entity_id": "offer-goal",
            "minimum_count": 1,
            "result_equals": "거래 체결",
            "actor_id": "npc-a",
        }]},
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id, character_id="npc-a",
        accepted_at_shijin=0, status="진행중",
    )
    state = GameState(
        player=player,
        npcs=[npc],
        items=[item],
        trade_offers=[offer],
        quests=[quest],
        quest_participations=[participation],
        events=[
            EventRecord(event_id="event-item-origin", occurred_at="서기 900년 1월 1일 자시", event_type="물품 획득"),
            EventRecord(event_id="event-offer-goal", occurred_at="서기 900년 1월 1일 자시", location="place-a", related_entities=["offer-goal", "item-trade-goal", "player", "npc-a"], event_type="거래 제안", result="50문 합의"),
        ],
        world_tick_shijin=0,
    )
    generated = generate_npc_trade_goals(state, current_shijin=0)
    repeated = generate_npc_trade_goals(generated, current_shijin=0)
    assert len(generated.npc_goals) == 1
    assert repeated.npc_goals == generated.npc_goals
    assert generated.npc_goals[0].action_type == "trade"
    assert generated.npc_goals[0].quest_id == quest.quest_id

    planned = plan_npc_goal_schedules(generated, current_shijin=0)
    executed = run_due_npc_schedules(
        planned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert len(executed.trades) == 1
    assert executed.trade_offers[0].status == "체결"
    assert next(item for item in executed.items if item.item_id == "item-trade-goal").owner_id == "player"
    assert executed.player.currency_wen == 50
    assert executed.npcs[0].currency_wen == 50
    assert executed.quests[0].status == "완료"
    assert executed.quest_participations[0].status == "완료"
    assert executed.quest_participations[0].contribution["negotiation"] == 100
    trade_event = next(item for item in executed.events if item.event_type == "NPC 거래 실행")
    assert trade_event.impact["quest_contribution_units"] == {"negotiation": 1}


def test_npc_trade_goal_is_not_created_when_settlement_preconditions_fail():
    player = CharacterRecord(
        character_id="player", name="주인공", location="place-a", hp=100, currency_wen=1,
    )
    npc = CharacterRecord(character_id="npc-a", name="甲", location="place-a", hp=100)
    item = ItemRecord(
        item_id="item-trade-unaffordable", category="잡화", name="옥패", quantity=1,
        weight="1", owner_id="npc-a", holder_id="npc-a", current_location="place-a",
        acquisition_event_id="event-item-origin",
    )
    offer = TradeOfferRecord(
        offer_id="offer-unaffordable",
        buyer_id="player", seller_id="npc-a", item_id=item.item_id,
        amount_wen=50, location_id="place-a", created_at_shijin=0,
        buyer_agreed=True, seller_agreed=True,
        offer_event_id="event-offer-unaffordable",
        currency_transaction_id="tx-trade-unaffordable",
        currency_event_id="event-payment-unaffordable",
        item_event_id="event-transfer-unaffordable",
    )
    state = GameState(
        player=player, npcs=[npc], items=[item], trade_offers=[offer],
        events=[
            EventRecord(event_id="event-item-origin", occurred_at="서기 900년 1월 1일 자시", event_type="물품 획득"),
            EventRecord(event_id="event-offer-unaffordable", occurred_at="서기 900년 1월 1일 자시", location="place-a", related_entities=["offer-unaffordable", "item-trade-unaffordable", "player", "npc-a"], event_type="거래 제안", result="50문 합의"),
        ],
        world_tick_shijin=0,
    )
    assert generate_npc_trade_goals(state, current_shijin=0).npc_goals == []


def test_npc_generates_and_executes_authored_message_goal_with_matching_quest():
    player = CharacterRecord(character_id="player", name="주인공", location="place-b", hp=100)
    npc = CharacterRecord(character_id="npc-a", name="甲", location="place-a", hp=100)
    info = InformationRecord(
        information_id="info-message-goal",
        subject_id="secret-subject",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="이미 확인한 비공개 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-goal",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=[info.information_id],
        sent_at_shijin=0,
        arrival_at_shijin=2,
    )
    quest = QuestRecord(
        quest_id="quest-message-goal",
        status="진행중",
        objective={"evidence_requirements": [{
            "event_type": "서신 발송",
            "related_entity_id": "message-goal",
            "minimum_count": 1,
            "result_equals": "전달 대기",
            "actor_id": "npc-a",
        }]},
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id, character_id="npc-a",
        accepted_at_shijin=0, status="진행중",
    )
    state = npc_state(message=message, info=info, npc_location="place-a", player_location="place-b")
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest.model_dump()],
        "quest_participations": [participation.model_dump()],
    })
    generated = generate_npc_message_goals(state, current_shijin=0)
    repeated = generate_npc_message_goals(generated, current_shijin=0)
    assert len(generated.npc_goals) == 1
    assert repeated.npc_goals == generated.npc_goals
    assert generated.npc_goals[0].quest_id == quest.quest_id

    planned = plan_npc_goal_schedules(generated, current_shijin=0)
    executed = run_due_npc_schedules(
        planned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert executed.npc_messages[0].sent is True
    assert executed.quests[0].status == "완료"
    assert executed.quest_participations[0].status == "완료"
    assert next(event for event in executed.events if event.event_id.startswith("npc-goal-event:")).event_type == "서신 발송"


def test_travel_route_requires_contiguous_segments():
    with pytest.raises(ValidationError, match="contiguous"):
        TravelRouteRecord(
            route_id="broken",
            origin_location_id="a",
            destination_location_id="c",
            segments=[
                TravelSegmentRecord(
                    origin_location_id="a",
                    destination_location_id="b",
                    distance_li=10,
                    travel_time_shijin=1,
                    travel_mode="도보",
                ),
                TravelSegmentRecord(
                    origin_location_id="x",
                    destination_location_id="c",
                    distance_li=10,
                    travel_time_shijin=1,
                    travel_mode="도보",
                ),
            ],
        )


def test_due_schedule_requires_explicit_true_precondition():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel",
        event_id="event-travel",
        result_id="travel-1",
    )
    state = npc_state(schedule=schedule)
    blocked = execute_npc_schedule(
        state,
        schedule_id="schedule-travel",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": False},
    )
    assert blocked.npc_schedules[0].status == "pending"
    assert blocked.npc_travels == []
    assert blocked.schedule_executions == []
    assert len(blocked.events) == 1


def test_travel_schedule_executes_atomically_and_starts_at_current_tick():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel",
        event_id="event-travel",
        result_id="travel-1",
    )
    state = npc_state(schedule=schedule)
    updated = execute_npc_schedule(
        state,
        schedule_id="schedule-travel",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    assert updated.npc_schedules[0].status == "executed"
    assert updated.npc_travels[0].status == "이동중"
    assert updated.npc_travels[0].started_at_shijin == 0
    assert len(updated.schedule_executions) == 1
    assert len(updated.events) == 2


def test_travel_continues_after_its_schedule_record_is_removed():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel",
        event_id="event-travel",
        result_id="travel-1",
    )
    state = npc_state(schedule=schedule)
    started = execute_npc_schedule(
        state,
        schedule_id="schedule-travel",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    without_schedule = GameState.model_validate(
        {**started.model_dump(), "npc_schedules": []}
    )
    moved = advance_npc_travels(without_schedule, 1)
    assert moved.world_tick_shijin == 1
    assert moved.npc_travels[0].elapsed_shijin == 1
    assert moved.npc_travels[0].distance_traveled_li == Decimal("50")
    assert moved.npc_travels[0].status == "이동중"


def test_world_time_runs_due_npc_schedules_in_npc_id_order():
    npc_a = CharacterRecord(character_id="npc-a", name="A", location="place-b")
    npc_b = CharacterRecord(character_id="npc-b", name="B", location="place-b")
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-1",
        location_id="place-b",
        available_from_shijin=1,
        precondition_key="opportunity_open",
    )
    schedules = [
        NpcScheduleRecord(
            schedule_id="schedule-b",
            npc_id="npc-b",
            due_at_shijin=1,
            action_type="discover",
            target_id="opportunity-1",
            precondition_key="npc_ready",
            execution_id="execution-b",
            event_id="event-b",
            result_id="discovery-b",
        ),
        NpcScheduleRecord(
            schedule_id="schedule-a",
            npc_id="npc-a",
            due_at_shijin=1,
            action_type="discover",
            target_id="opportunity-1",
            precondition_key="npc_ready",
            execution_id="execution-a",
            event_id="event-a",
            result_id="discovery-a",
        ),
    ]
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공", location="place-c"),
        npcs=[npc_b, npc_a],
        events=[EventRecord(event_id="source-event", occurred_at="시작", event_type="기초")],
        opportunities=[opportunity],
        npc_schedules=schedules,
    )
    updated = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={1: "서기 900년 1월 1일 축시"},
        world_preconditions_by_tick={1: {"npc_ready": True, "opportunity_open": True}},
    )
    assert [item.character_id for item in updated.opportunities[0].discoveries] == ["npc-a", "npc-b"]
    assert updated.world_tick_shijin == 1


def test_moving_npc_cannot_discover_opportunity():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-1",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity)
    travel = NpcTravelRecord(
        travel_id="travel-1",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    state = GameState.model_validate({**state.model_dump(), "npc_travels": [travel]})
    with pytest.raises(ValueError, match="moving NPC"):
        record_opportunity_discovery(
            state,
            opportunity_id="opportunity-1",
            character_id="npc-a",
            location_id="place-a",
            current_shijin=0,
            preconditions={"opportunity_open": True},
            discovery_id="discovery-1",
            event_id="event-discovery",
            occurred_at="서기 900년 1월 1일 자시",
        )

    injured = npc_state(opportunity=opportunity)
    injured_npc = injured.npcs[0].model_copy(update={
        "injuries": [{
            "injury_id": "opportunity-incapacitating-injury",
            "name": "행동 불능 부상",
            "severity": "중증",
            "body_part": "왼다리",
            "incapacitated": True,
            "status": "진행중",
        }],
    })
    injured = injured.model_copy(update={"npcs": [injured_npc]})
    with pytest.raises(ValueError, match="incapacitated or fighting NPC cannot discover"):
        record_opportunity_discovery(
            injured,
            opportunity_id="opportunity-1",
            character_id="npc-a",
            location_id="place-a",
            current_shijin=0,
            preconditions={"opportunity_open": True},
            discovery_id="discovery-injured",
            event_id="event-discovery-injured",
            occurred_at="서기 900년 1월 1일 자시",
        )
    with pytest.raises(ValueError, match="incapacitated or fighting NPC cannot acquire"):
        record_opportunity_acquisition(
            injured,
            opportunity_id="opportunity-1",
            character_id="npc-a",
            location_id="place-a",
            current_shijin=0,
            preconditions={"opportunity_open": True},
            acquisition_id="acquisition-injured",
            event_id="event-acquisition-injured",
            occurred_at="서기 900년 1월 1일 자시",
        )


def test_discovery_and_acquisition_are_separate_and_one_time():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-1",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-b", player_location="place-c")
    discovered = record_opportunity_discovery(
        state,
        opportunity_id="opportunity-1",
        character_id="npc-a",
        location_id="place-b",
        current_shijin=0,
        preconditions={"opportunity_open": True},
        discovery_id="discovery-1",
        event_id="event-discovery",
        occurred_at="서기 900년 1월 1일 자시",
    )
    assert discovered.opportunities[0].acquisition is None
    acquired = record_opportunity_acquisition(
        discovered,
        opportunity_id="opportunity-1",
        character_id="npc-a",
        location_id="place-b",
        current_shijin=0,
        preconditions={"opportunity_open": True},
        acquisition_id="acquisition-1",
        event_id="event-acquisition",
        occurred_at="서기 900년 1월 1일 자시",
    )
    assert acquired.opportunities[0].acquisition.character_id == "npc-a"
    with pytest.raises(ValueError, match="already been acquired"):
        record_opportunity_acquisition(
            acquired,
            opportunity_id="opportunity-1",
            character_id="npc-a",
            location_id="place-b",
            current_shijin=0,
            preconditions={"opportunity_open": True},
            acquisition_id="acquisition-2",
            event_id="event-acquisition-2",
            occurred_at="서기 900년 1월 1일 자시",
        )


def test_npc_message_is_delivered_only_after_route_time_and_at_destination():
    info = InformationRecord(
        information_id="info-1",
        subject_id="subject-1",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="확인된 공개 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-1",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-1"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=True,
    )
    state = npc_state(message=message, info=info)
    tick1 = advance_npc_travels(state, 1)
    early = deliver_due_npc_messages(tick1, 1)
    assert early.npc_messages[0].delivered_at_shijin is None
    tick2 = advance_npc_travels(early, 1)
    delivered = deliver_due_npc_messages(tick2, 2)
    assert delivered.npc_messages[0].delivered_at_shijin == 2
    assert "player" in delivered.information[0].known_by
    arrival = next(event for event in delivered.events if event.event_type == "서신 도착")
    assert arrival.event_id == "npc-message-delivered:message-1"
    assert arrival.related_entities == ["npc-a", "player", "message-1", "route-ab"]
    assert arrival.result == "전달 완료"
    assert "info-1" not in arrival.related_entities
    repeated = deliver_due_npc_messages(delivered, 2)
    assert repeated.events == delivered.events


def test_private_information_can_travel_by_direct_message_but_unknown_information_cannot():
    private_info = InformationRecord(
        information_id="private-info",
        subject_id="subject-1",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="비공개 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-private",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["private-info"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=True,
    )
    state = npc_state(message=message, info=private_info)
    tick1 = advance_npc_travels(state, 1)
    tick2 = advance_npc_travels(tick1, 1)
    delivered = deliver_due_npc_messages(tick2, 2)
    assert delivered.information[0].visibility == "비공개"
    assert "player" in delivered.information[0].known_by

    unknown_info = InformationRecord(
        information_id="unknown-info",
        subject_id="subject-2",
        source_event_id="source-event",
        confidence="미검증",
        visibility="공개",
        summary="발신자가 모르는 정보",
        known_by=[],
    )
    unknown_message = NpcMessageRecord(
        message_id="message-unknown",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["unknown-info"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=True,
    )
    with pytest.raises(ValidationError, match="sender does not know"):
        npc_state(message=unknown_message, info=unknown_info)


def test_message_arrival_time_must_match_route_distance_time_record():
    message = NpcMessageRecord(
        message_id="message-tampered",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-1"],
        sent_at_shijin=0,
        arrival_at_shijin=1,
        sent=True,
    )
    info = InformationRecord(
        information_id="info-1",
        subject_id="subject-1",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="공개 정보",
        known_by=["npc-a"],
    )
    with pytest.raises(ValidationError, match="arrival time"):
        GameState.model_validate({
            **npc_state(info=info).model_dump(),
            "npc_messages": [message.model_dump()],
            "world_tick_shijin": 2,
        })


def test_schedule_runner_rejects_a_tick_that_differs_from_world_state():
    state = npc_state()
    with pytest.raises(ValueError, match="current world tick"):
        run_due_npc_schedules(
            state,
            current_shijin=1,
            occurred_at="서기 900년 1월 1일 축시",
            world_preconditions={},
        )


def test_world_time_does_not_require_timestamp_for_incapacitated_npc_schedule():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-incapacitated-discovery",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="discover",
        target_id="opportunity-incapacitated",
        precondition_key="opportunity_open",
        execution_id="execution-incapacitated-discovery",
        event_id="event-incapacitated-discovery",
        result_id="discovery-incapacitated",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-incapacitated",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    base = npc_state(schedule=schedule, opportunity=opportunity, npc_location="place-a")
    incapacitated = base.npcs[0].model_copy(update={"injuries": [{
        "injury_id": "npc-incapacitating-injury",
        "name": "행동 불능 부상",
        "severity": "중증",
        "incapacitated": True,
    }]})
    state = GameState.model_validate({
        **base.model_dump(),
        "npcs": [incapacitated.model_dump()],
    })

    advanced = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={},
        world_preconditions_by_tick={1: {"opportunity_open": True}},
    )

    assert advanced.world_tick_shijin == 1
    assert advanced.npc_schedules[0].status == "pending"
    assert advanced.opportunities[0].discoveries == []
    assert advanced.schedule_executions == []


def test_world_time_does_not_require_timestamp_for_moving_npc_opportunity_action():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-moving-discovery",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="discover",
        target_id="opportunity-moving",
        precondition_key="opportunity_open",
        execution_id="execution-moving-discovery",
        event_id="event-moving-discovery",
        result_id="discovery-moving",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-moving",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    base = npc_state(schedule=schedule, opportunity=opportunity, npc_location="place-a")
    travel = NpcTravelRecord(
        travel_id="npc-moving-discovery-trip",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    state = GameState.model_validate({
        **base.model_dump(),
        "npc_travels": [travel.model_dump()],
    })

    advanced = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={},
        world_preconditions_by_tick={1: {"opportunity_open": True}},
    )

    assert advanced.world_tick_shijin == 1
    assert advanced.npc_schedules[0].status == "pending"
    assert advanced.opportunities[0].discoveries == []
    assert advanced.schedule_executions == []


def test_direct_opportunity_schedule_cannot_override_npc_travel_with_true_precondition():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-direct-moving-discovery",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="discover",
        target_id="opportunity-direct-moving",
        precondition_key="opportunity_open",
        execution_id="execution-direct-moving-discovery",
        event_id="event-direct-moving-discovery",
        result_id="discovery-direct-moving",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-direct-moving",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    base = npc_state(
        schedule=schedule, opportunity=opportunity,
        npc_location="place-a",
    )
    travel = NpcTravelRecord(
        travel_id="npc-direct-moving-trip",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    state = GameState.model_validate({
        **base.model_dump(),
        "npc_travels": [travel.model_dump()],
    })

    deferred = execute_npc_schedule(
        state,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"opportunity_open": True},
    )

    assert deferred.npc_schedules[0].status == "pending"
    assert deferred.opportunities[0].discoveries == []
    assert deferred.schedule_executions == []
    assert deferred.events == state.events


def test_world_time_does_not_reuse_a_stale_calendar_timestamp():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-discover",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="discover",
        target_id="opportunity-1",
        precondition_key="npc_ready",
        execution_id="execution-discover",
        event_id="event-discover",
        result_id="discovery-1",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-1",
        location_id="place-a",
        available_from_shijin=1,
        precondition_key="opportunity_open",
    )
    state = npc_state(schedule=schedule, opportunity=opportunity)
    state = GameState.model_validate(
        {**state.model_dump(), "world_state": {"last_known_datetime": "서기 900년 1월 1일 자시"}}
    )
    with pytest.raises(ValueError, match="calendar timestamp is required"):
        advance_world_time(
            state,
            elapsed_shijin=1,
            occurred_at_by_tick={},
            world_preconditions_by_tick={
                1: {"npc_ready": True, "opportunity_open": True}
            },
        )
    assert state.world_tick_shijin == 0
    assert state.npc_schedules[0].status == "pending"


def test_scheduled_message_can_be_sent_before_recipient_reaches_destination():
    info = InformationRecord(
        information_id="info-scheduled",
        subject_id="subject-scheduled",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="발신자가 알고 있는 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-scheduled",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-scheduled"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-message",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="send_message",
        target_id="message-scheduled",
        precondition_key="send_ready",
        execution_id="execution-message",
        event_id="event-message",
    )
    state = npc_state(
        schedule=schedule,
        message=message,
        info=info,
        player_location="place-c",
    )
    sent = execute_npc_schedule(
        state,
        schedule_id="schedule-message",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"send_ready": True},
    )
    assert sent.npc_messages[0].sent is True
    assert sent.npc_messages[0].delivered_at_shijin is None
    assert sent.npc_schedules[0].status == "executed"

    tick2 = advance_npc_travels(sent, 2)
    returned_player = tick2.player.model_copy(update={"location": "place-b"})
    arrived = GameState.model_validate(
        {**tick2.model_dump(), "player": returned_player.model_dump()}
    )
    delivered = deliver_due_npc_messages(arrived, 2)
    assert delivered.npc_messages[0].delivered_at_shijin == 2
    assert "player" in delivered.information[0].known_by


def test_scheduled_npc_message_waits_while_sender_is_traveling():
    from decimal import Decimal

    info = InformationRecord(
        information_id="info-sender-traveling",
        subject_id="subject-sender-traveling",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="발신자가 알고 있는 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-sender-traveling",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=[info.information_id],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=False,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-message-sender-traveling",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="send_message",
        target_id=message.message_id,
        precondition_key="message_ready",
        execution_id="execution-message-sender-traveling",
        event_id="event-message-sender-traveling",
    )
    base = npc_state(schedule=schedule, message=message, info=info, npc_location="place-a")
    travel = NpcTravelRecord(
        travel_id="sender-active-travel",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    traveling = GameState.model_validate({
        **base.model_dump(),
        "npc_travels": [travel.model_dump()],
    })

    deferred = execute_npc_schedule(
        traveling,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"message_ready": True},
    )

    assert deferred.npc_messages[0].sent is False
    assert deferred.npc_schedules[0].status == "pending"
    assert deferred.schedule_executions == []


def test_message_waits_until_recipient_reaches_route_destination():
    info = InformationRecord(
        information_id="info-1",
        subject_id="subject-1",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="확인된 공개 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-1",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-1"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=True,
    )
    state = npc_state(message=message, info=info, player_location="place-c")
    tick1 = advance_npc_travels(state, 1)
    tick2 = advance_npc_travels(tick1, 1)
    waiting = deliver_due_npc_messages(tick2, 2)
    assert waiting.npc_messages[0].delivered_at_shijin is None
    assert "player" not in waiting.information[0].known_by
    returned_player = waiting.player.model_copy(update={"location": "place-b"})
    arrived = GameState.model_validate(
        {**waiting.model_dump(), "player": returned_player.model_dump()}
    )
    delivered = deliver_due_npc_messages(arrived, 2)
    assert delivered.npc_messages[0].delivered_at_shijin == 2
    assert "player" in delivered.information[0].known_by



@pytest.mark.parametrize(
    ("collection", "records", "expected"),
    [
        (
            "travel_routes",
            [route_record(), route_record()],
            "duplicate route_id",
        ),
        (
            "npc_travels",
            [
                NpcTravelRecord(
                    travel_id="same-travel",
                    npc_id="npc-a",
                    route_id="route-ab",
                    started_at_shijin=0,
                    elapsed_shijin=0,
                    current_location_id="place-a",
                    distance_traveled_li=Decimal("0"),
                    status="이동중",
                ),
                NpcTravelRecord(
                    travel_id="same-travel",
                    npc_id="npc-a",
                    route_id="route-ab",
                    started_at_shijin=0,
                    elapsed_shijin=0,
                    current_location_id="place-a",
                    distance_traveled_li=Decimal("0"),
                    status="이동중",
                ),
            ],
            "duplicate travel_id",
        ),
        (
            "npc_schedules",
            [
                NpcScheduleRecord(
                    schedule_id="same-schedule",
                    npc_id="npc-a",
                    due_at_shijin=0,
                    action_type="travel",
                    target_id="route-ab",
                    precondition_key="ready",
                    execution_id="execution-a",
                    event_id="event-a",
                    result_id="travel-a",
                ),
                NpcScheduleRecord(
                    schedule_id="same-schedule",
                    npc_id="npc-a",
                    due_at_shijin=0,
                    action_type="travel",
                    target_id="route-ab",
                    precondition_key="ready",
                    execution_id="execution-b",
                    event_id="event-b",
                    result_id="travel-b",
                ),
            ],
            "duplicate schedule_id",
        ),
        (
            "schedule_executions",
            [
                ScheduleExecutionRecord(
                    execution_id="same-execution",
                    schedule_id="schedule-a",
                    npc_id="npc-a",
                    executed_at_shijin=0,
                    event_id="event-a",
                    result="완료",
                ),
                ScheduleExecutionRecord(
                    execution_id="same-execution",
                    schedule_id="schedule-b",
                    npc_id="npc-a",
                    executed_at_shijin=0,
                    event_id="event-b",
                    result="완료",
                ),
            ],
            "duplicate execution_id",
        ),
        (
            "information",
            [
                InformationRecord(
                    information_id="same-information",
                    subject_id="subject-a",
                    source_event_id="source-event",
                    confidence="확인",
                    visibility="공개",
                    summary="정보",
                    known_by=["npc-a"],
                ),
                InformationRecord(
                    information_id="same-information",
                    subject_id="subject-b",
                    source_event_id="source-event",
                    confidence="소문",
                    visibility="비공개",
                    summary="다른 정보",
                    known_by=["npc-a"],
                ),
            ],
            "duplicate information_id",
        ),
        (
            "npc_messages",
            [
                NpcMessageRecord(
                    message_id="same-message",
                    sender_id="npc-a",
                    recipient_id="player",
                    route_id="route-ab",
                    origin_location_id="place-a",
                    destination_location_id="place-b",
                    information_ids=["information-a"],
                    sent_at_shijin=0,
                    arrival_at_shijin=2,
                ),
                NpcMessageRecord(
                    message_id="same-message",
                    sender_id="npc-a",
                    recipient_id="player",
                    route_id="route-ab",
                    origin_location_id="place-a",
                    destination_location_id="place-b",
                    information_ids=["information-b"],
                    sent_at_shijin=0,
                    arrival_at_shijin=2,
                ),
            ],
            "duplicate message_id",
        ),
        (
            "opportunities",
            [
                OpportunityRecord(
                    opportunity_id="same-opportunity",
                    location_id="place-a",
                    available_from_shijin=0,
                    precondition_key="open",
                ),
                OpportunityRecord(
                    opportunity_id="same-opportunity",
                    location_id="place-b",
                    available_from_shijin=0,
                    precondition_key="open",
                ),
            ],
            "duplicate opportunity_id",
        ),
    ],
)
def test_game_state_rejects_duplicate_ids_for_existing_npc_record_collections(
    collection, records, expected
):
    state = npc_state()
    with pytest.raises(ValidationError, match=expected):
        GameState.model_validate({**state.model_dump(), collection: records})


def test_game_state_rejects_duplicate_discovery_ids_across_opportunities():
    state = npc_state()
    discovery = OpportunityDiscoveryRecord(
        discovery_id="same-discovery",
        character_id="npc-a",
        discovered_at_shijin=0,
        event_id="source-event",
        source="현장",
    )
    opportunities = [
        OpportunityRecord(
            opportunity_id="opportunity-a",
            location_id="place-a",
            available_from_shijin=0,
            precondition_key="open",
            discoveries=[discovery],
        ),
        OpportunityRecord(
            opportunity_id="opportunity-b",
            location_id="place-b",
            available_from_shijin=0,
            precondition_key="open",
            discoveries=[discovery],
        ),
    ]
    with pytest.raises(ValidationError, match="duplicate discovery_id"):
        GameState.model_validate({**state.model_dump(), "opportunities": opportunities})


def test_game_state_rejects_duplicate_acquisition_ids_across_opportunities():
    state = npc_state()
    acquisition = OpportunityAcquisitionRecord(
        acquisition_id="same-acquisition",
        character_id="npc-a",
        acquired_at_shijin=0,
        event_id="source-event",
    )
    opportunities = [
        OpportunityRecord(
            opportunity_id="opportunity-a",
            location_id="place-a",
            available_from_shijin=0,
            precondition_key="open",
            acquisition=acquisition,
        ),
        OpportunityRecord(
            opportunity_id="opportunity-b",
            location_id="place-b",
            available_from_shijin=0,
            precondition_key="open",
            acquisition=acquisition,
        ),
    ]
    with pytest.raises(ValidationError, match="duplicate acquisition_id"):
        GameState.model_validate({**state.model_dump(), "opportunities": opportunities})



@pytest.mark.parametrize(
    ("second_update", "expected"),
    [
        ({"event_id": "event-a"}, "duplicate scheduled_event_id"),
        ({"execution_id": "execution-a"}, "duplicate scheduled_execution_id"),
        ({"result_id": "result-a"}, "duplicate scheduled_travel_result_id"),
    ],
)
def test_schedule_reference_ids_are_unique_within_their_record_type(second_update, expected):
    state = npc_state()
    first = NpcScheduleRecord(
        schedule_id="schedule-a",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="ready",
        execution_id="execution-a",
        event_id="event-a",
        result_id="result-a",
    )
    second = first.model_copy(
        update={
            "schedule_id": "schedule-b",
            "event_id": "event-b",
            "execution_id": "execution-b",
            "result_id": "result-b",
            **second_update,
        }
    )
    with pytest.raises(ValidationError, match=expected):
        GameState.model_validate(
            {**state.model_dump(), "npc_schedules": [first, second]}
        )



def test_game_state_rejects_multiple_execution_records_for_one_schedule():
    state = npc_state()
    executions = [
        ScheduleExecutionRecord(
            execution_id="execution-one",
            schedule_id="same-schedule",
            npc_id="npc-a",
            executed_at_shijin=0,
            event_id="source-event",
            result="첫 실행",
        ),
        ScheduleExecutionRecord(
            execution_id="execution-two",
            schedule_id="same-schedule",
            npc_id="npc-a",
            executed_at_shijin=0,
            event_id="source-event",
            result="중복 실행",
        ),
    ]
    with pytest.raises(ValidationError, match="duplicate executed_schedule_id"):
        GameState.model_validate(
            {**state.model_dump(), "schedule_executions": executions}
        )



def test_pending_schedule_cannot_reuse_historical_schedule_or_execution_ids():
    state = npc_state()
    history = ScheduleExecutionRecord(
        execution_id="historical-execution",
        schedule_id="historical-schedule",
        npc_id="npc-a",
        executed_at_shijin=0,
        event_id="source-event",
        result="완료",
    )
    state = GameState.model_validate(
        {**state.model_dump(), "schedule_executions": [history]}
    )
    for schedule_id, execution_id, expected in [
        ("historical-schedule", "new-execution", "reuses an executed schedule ID"),
        ("new-schedule", "historical-execution", "reuses an execution ID"),
    ]:
        schedule = NpcScheduleRecord(
            schedule_id=schedule_id,
            npc_id="npc-a",
            due_at_shijin=0,
            action_type="travel",
            target_id="route-ab",
            precondition_key="ready",
            execution_id=execution_id,
            event_id=f"event-{schedule_id}",
            result_id=f"result-{schedule_id}",
        )
        with pytest.raises(ValidationError, match=expected):
            GameState.model_validate(
                {**state.model_dump(), "npc_schedules": [schedule]}
            )


def test_pending_travel_schedule_cannot_reuse_existing_travel_result_id():
    state = npc_state()
    existing_travel = NpcTravelRecord(
        travel_id="already-used-travel-id",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    state = GameState.model_validate(
        {**state.model_dump(), "npc_travels": [existing_travel]}
    )
    schedule = NpcScheduleRecord(
        schedule_id="new-travel-schedule",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="ready",
        execution_id="new-execution",
        event_id="new-event",
        result_id="already-used-travel-id",
    )
    with pytest.raises(ValidationError, match="reuses a travel result ID"):
        GameState.model_validate(
            {**state.model_dump(), "npc_schedules": [schedule]}
        )



def test_public_information_can_enable_acquisition_without_direct_discovery():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-public",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="info-public-opportunity",
        subject_id="opportunity-public",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="기연의 위치에 관한 공개 정보",
        known_by=["npc-a"],
    )
    state = npc_state(opportunity=opportunity, info=public_info, npc_location="place-b", player_location="place-c")
    acquired = record_opportunity_acquisition(
        state,
        opportunity_id="opportunity-public",
        character_id="npc-a",
        location_id="place-b",
        current_shijin=0,
        preconditions={"opportunity_open": True},
        acquisition_id="acquisition-public",
        event_id="event-acquisition-public",
        occurred_at="서기 900년 1월 1일 자시",
    )
    assert acquired.opportunities[0].discoveries == []
    assert acquired.opportunities[0].acquisition.character_id == "npc-a"



def test_historical_arrived_travel_does_not_rewind_npc_location():
    npc = CharacterRecord(character_id="npc-a", name="NPC A", location="place-c")
    completed_travel = NpcTravelRecord(
        travel_id="travel-completed",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=2,
        current_location_id="place-b",
        distance_traveled_li=Decimal("100"),
        status="도착",
    )
    state = GameState(
        npcs=[npc],
        travel_routes=[route_record()],
        npc_travels=[completed_travel],
        world_tick_shijin=2,
    )
    updated = advance_npc_travels(state, 1)
    assert updated.npcs[0].location == "place-c"
    assert updated.npc_travels[0].current_location_id == "place-b"
    assert updated.world_tick_shijin == 3



@pytest.mark.parametrize("discovered_at", [1, 5])
def test_game_state_rejects_opportunity_discovery_outside_availability_window(discovered_at):
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-window",
        location_id="place-a",
        available_from_shijin=2,
        expires_at_shijin=5,
        precondition_key="open",
        discoveries=[
            OpportunityDiscoveryRecord(
                discovery_id="discovery-window",
                character_id="npc-a",
                discovered_at_shijin=discovered_at,
                event_id="event-window",
                source="현장",
            )
        ],
    )
    with pytest.raises(ValidationError, match="before availability|after expiry"):
        GameState(
            npcs=[CharacterRecord(character_id="npc-a", name="NPC A")],
            events=[EventRecord(event_id="event-window", occurred_at="시각", event_type="발견")],
            opportunities=[opportunity],
            world_tick_shijin=5,
        )


def test_game_state_rejects_opportunity_acquisition_at_or_after_expiry():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-expired",
        location_id="place-a",
        available_from_shijin=1,
        expires_at_shijin=5,
        precondition_key="open",
        discoveries=[
            OpportunityDiscoveryRecord(
                discovery_id="discovery-before-expiry",
                character_id="npc-a",
                discovered_at_shijin=2,
                event_id="event-discovery-before-expiry",
                source="현장",
            )
        ],
        acquisition=OpportunityAcquisitionRecord(
            acquisition_id="acquisition-after-expiry",
            character_id="npc-a",
            acquired_at_shijin=5,
            event_id="event-acquisition-after-expiry",
        ),
    )
    with pytest.raises(ValidationError, match="acquisition after expiry"):
        GameState(
            npcs=[CharacterRecord(character_id="npc-a", name="NPC A")],
            events=[
                EventRecord(event_id="event-discovery-before-expiry", occurred_at="시각", event_type="발견"),
                EventRecord(event_id="event-acquisition-after-expiry", occurred_at="시각", event_type="획득"),
            ],
            opportunities=[opportunity],
            world_tick_shijin=5,
        )



@pytest.mark.parametrize("bad_distance", [True, Decimal("Infinity"), Decimal("NaN")])
def test_travel_segment_rejects_boolean_or_non_finite_distance(bad_distance):
    with pytest.raises(ValidationError):
        TravelSegmentRecord(
            origin_location_id="a",
            destination_location_id="b",
            distance_li=bad_distance,
            travel_time_shijin=1,
            travel_mode="도보",
        )


@pytest.mark.parametrize("bad_distance", [True, Decimal("Infinity"), Decimal("NaN")])
def test_npc_travel_rejects_boolean_or_non_finite_distance(bad_distance):
    with pytest.raises(ValidationError):
        NpcTravelRecord(
            travel_id="travel-invalid-distance",
            npc_id="npc-a",
            route_id="route-ab",
            started_at_shijin=0,
            elapsed_shijin=0,
            current_location_id="place-a",
            distance_traveled_li=bad_distance,
            status="이동중",
        )



@pytest.mark.parametrize("bad_boolean", [0, 1, "false", "true"])
def test_npc_message_sent_flag_rejects_coercible_non_boolean_values(bad_boolean):
    with pytest.raises(ValidationError):
        NpcMessageRecord(
            message_id="message-strict-bool",
            sender_id="npc-a",
            recipient_id="player",
            route_id="route-ab",
            origin_location_id="place-a",
            destination_location_id="place-b",
            information_ids=["info-a"],
            sent_at_shijin=0,
            arrival_at_shijin=2,
            sent=bad_boolean,
        )



def test_information_based_discovery_requires_known_information():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-info-discovery",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-b")
    with pytest.raises(ValueError, match="requires information known"):
        record_opportunity_discovery(
            state,
            opportunity_id="opportunity-info-discovery",
            character_id="npc-a",
            location_id="place-b",
            current_shijin=0,
            preconditions={"open": True},
            discovery_id="discovery-without-info",
            event_id="event-discovery-without-info",
            occurred_at="서기 900년 1월 1일 자시",
            source="정보",
        )


def test_information_based_discovery_accepts_known_private_information():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-info-discovery",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="open",
    )
    private_info = InformationRecord(
        information_id="info-private-opportunity",
        subject_id="opportunity-info-discovery",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="기연의 위치에 관한 비공개 정보",
        known_by=["npc-a"],
    )
    state = npc_state(
        opportunity=opportunity,
        info=private_info,
        npc_location="place-b",
    )
    discovered = record_opportunity_discovery(
        state,
        opportunity_id="opportunity-info-discovery",
        character_id="npc-a",
        location_id="place-b",
        current_shijin=0,
        preconditions={"open": True},
        discovery_id="discovery-with-private-info",
        event_id="event-discovery-with-private-info",
        occurred_at="서기 900년 1월 1일 자시",
        source="정보",
    )
    assert discovered.opportunities[0].discoveries[0].source == "정보"



def test_private_information_alone_does_not_enable_opportunity_acquisition():
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-private-only",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="open",
    )
    private_info = InformationRecord(
        information_id="info-private-only",
        subject_id="opportunity-private-only",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="기연에 관한 비공개 정보",
        known_by=["npc-a"],
    )
    state = npc_state(
        opportunity=opportunity,
        info=private_info,
        npc_location="place-b",
    )
    with pytest.raises(ValueError, match="neither discovered nor received public information"):
        record_opportunity_acquisition(
            state,
            opportunity_id="opportunity-private-only",
            character_id="npc-a",
            location_id="place-b",
            current_shijin=0,
            preconditions={"open": True},
            acquisition_id="acquisition-private-only",
            event_id="event-acquisition-private-only",
            occurred_at="서기 900년 1월 1일 자시",
        )



def test_unimplemented_npc_trade_schedule_cannot_be_marked_executed():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-trade",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="trade",
        target_id="trade-target",
        precondition_key="trade_ready",
        execution_id="execution-trade",
        event_id="event-trade",
        status="executed",
    )
    with pytest.raises(ValidationError, match="unknown trade offer"):
        GameState(
            npcs=[CharacterRecord(character_id="npc-a", name="NPC A")],
            events=[EventRecord(event_id="event-trade", occurred_at="시각", event_type="거래")],
            npc_schedules=[schedule],
            schedule_executions=[
                ScheduleExecutionRecord(
                    execution_id="execution-trade",
                    schedule_id="schedule-trade",
                    npc_id="npc-a",
                    executed_at_shijin=0,
                    event_id="event-trade",
                    result="거래 완료",
                )
            ],
        )



def test_npc_trade_schedule_cannot_settle_cancelled_offer():
    offer = TradeOfferRecord(
        offer_id="offer-cancelled",
        buyer_id="player",
        seller_id="npc-a",
        item_id="item-trade",
        amount_wen=1,
        location_id="place-a",
        created_at_shijin=0,
        buyer_agreed=True,
        seller_agreed=True,
        status="취소",
        offer_event_id="event-offer",
        currency_transaction_id="tx-trade",
        currency_event_id="event-payment",
        item_event_id="event-transfer",
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-cancelled-trade",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="trade",
        target_id="offer-cancelled",
        precondition_key="trade_ready",
        execution_id="execution-cancelled-trade",
        event_id="event-schedule-trade",
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="主角", location="place-a"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲", location="place-a")],
        items=[ItemRecord(
            item_id="item-trade", category="잡화", name="물품", quantity=1,
            weight="1", owner_id="npc-a", holder_id="npc-a",
            current_location="place-a", acquisition_event_id="event-origin",
        )],
        events=[
            EventRecord(event_id="event-origin", occurred_at="시각", event_type="물품 획득"),
            EventRecord(
                event_id="event-offer", occurred_at="시각", location="place-a",
                event_type="거래 제안", result="1문 합의",
                related_entities=["offer-cancelled", "item-trade", "player", "npc-a"],
            ),
        ],
        trade_offers=[offer],
        npc_schedules=[schedule],
    )
    updated = execute_npc_schedule(
        state,
        schedule_id="schedule-cancelled-trade",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"trade_ready": True},
    )
    assert updated == state
    assert updated.npc_schedules[0].status == "pending"
    assert updated.trades == []


def test_trade_schedule_actor_must_be_a_trade_party():
    offer = TradeOfferRecord(
        offer_id="offer-other-parties",
        buyer_id="player",
        seller_id="npc-b",
        item_id="item-trade",
        amount_wen=1,
        location_id="place-a",
        created_at_shijin=0,
        buyer_agreed=True,
        seller_agreed=True,
        offer_event_id="event-offer",
        currency_transaction_id="tx-trade",
        currency_event_id="event-payment",
        item_event_id="event-transfer",
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-unrelated-trade",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="trade",
        target_id="offer-other-parties",
        precondition_key="trade_ready",
        execution_id="execution-unrelated-trade",
        event_id="event-schedule-trade",
    )
    with pytest.raises(ValidationError, match="actor is not a trade participant"):
        GameState(
            player=CharacterRecord(character_id="player", name="主角"),
            npcs=[
                CharacterRecord(character_id="npc-a", name="甲"),
                CharacterRecord(character_id="npc-b", name="乙"),
            ],
            items=[ItemRecord(
                item_id="item-trade", category="잡화", name="물품", quantity=1,
                weight="1", owner_id="npc-b", holder_id="npc-b",
                current_location="place-a", acquisition_event_id="event-origin",
            )],
            events=[
                EventRecord(event_id="event-origin", occurred_at="시각", event_type="물품 획득"),
                EventRecord(
                    event_id="event-offer", occurred_at="시각", location="place-a",
                    event_type="거래 제안", result="1문 합의",
                    related_entities=["offer-other-parties", "item-trade", "player", "npc-b"],
                ),
            ],
            trade_offers=[offer],
            npc_schedules=[schedule],
        )


def test_game_state_rejects_active_travel_behind_world_clock():
    npc = CharacterRecord(character_id="npc-a", name="NPC A", location="place-a")
    stale_travel = NpcTravelRecord(
        travel_id="travel-stale",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=1,
        current_location_id="place-a",
        distance_traveled_li=Decimal("50"),
        status="이동중",
    )
    with pytest.raises(ValidationError, match="behind the world clock"):
        GameState(
            npcs=[npc],
            travel_routes=[route_record()],
            npc_travels=[stale_travel],
            world_tick_shijin=2,
        )



def test_game_state_rejects_stopped_travel_after_route_completion():
    stopped_after_arrival = NpcTravelRecord(
        travel_id="travel-stopped-after-arrival",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=2,
        current_location_id="place-b",
        distance_traveled_li=Decimal("100"),
        status="중단",
    )
    with pytest.raises(ValidationError, match="stopped after route completion"):
        GameState(
            npcs=[CharacterRecord(character_id="npc-a", name="NPC A", location="place-b")],
            travel_routes=[route_record()],
            npc_travels=[stopped_after_arrival],
            world_tick_shijin=2,
        )



def test_world_time_failure_does_not_mutate_the_original_state():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-atomic-time",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="travel",
        target_id="route-ab",
        precondition_key="ready",
        execution_id="execution-atomic-time",
        event_id="event-atomic-time",
        result_id="travel-atomic-time",
    )
    original = npc_state(schedule=schedule)
    with pytest.raises(ValueError, match="calendar timestamp is required"):
        advance_world_time(
            original,
            elapsed_shijin=1,
            occurred_at_by_tick={},
            world_preconditions_by_tick={1: {"ready": True}},
        )
    assert original.world_tick_shijin == 0
    assert original.npc_schedules[0].status == "pending"
    assert original.npc_travels == []
    assert len(original.events) == 1



def test_npc_information_message_and_reward_reference_lists_reject_blank_ids():
    with pytest.raises(ValidationError):
        InformationRecord(
            information_id="info-blank-knower",
            subject_id="subject",
            source_event_id="source-event",
            confidence="확인",
            visibility="공개",
            summary="정보",
            known_by=[" "],
        )
    with pytest.raises(ValidationError):
        NpcMessageRecord(
            message_id="message-blank-info",
            sender_id="npc-a",
            recipient_id="player",
            route_id="route-ab",
            origin_location_id="place-a",
            destination_location_id="place-b",
            information_ids=[" "],
            sent_at_shijin=0,
            arrival_at_shijin=2,
        )
    with pytest.raises(ValidationError):
        OpportunityRecord(
            opportunity_id="opportunity-blank-reward",
            location_id="place-a",
            available_from_shijin=0,
            precondition_key="open",
            reward_definition_ids=[" "],
        )



def test_opportunity_rejects_duplicate_reward_definition_ids():
    with pytest.raises(ValidationError, match="reward definition IDs must be unique"):
        OpportunityRecord(
            opportunity_id="opportunity-duplicate-rewards",
            location_id="place-a",
            available_from_shijin=0,
            precondition_key="open",
            reward_definition_ids=["reward-a", "reward-a"],
        )


def test_npc_travel_schedule_runs_from_derived_readiness_without_external_flags():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel-auto",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel-auto",
        event_id="event-travel-auto",
        result_id="travel-auto",
    )
    state = npc_state(schedule=schedule)
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.npc_schedules[0].status == "executed"
    assert updated.npc_travels[0].status == "이동중"
    assert updated.events[-1].occurred_at == "서기 900년 1월 2일 축시"


def test_opportunity_discovery_schedule_runs_from_derived_availability():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-discover-auto",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="discover",
        target_id="opportunity-auto",
        precondition_key="opportunity_open",
        execution_id="execution-discover-auto",
        event_id="event-discover-auto",
        result_id="discovery-auto",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-auto",
        location_id="place-a",
        available_from_shijin=1,
        precondition_key="opportunity_open",
    )
    state = npc_state(schedule=schedule, opportunity=opportunity)
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.opportunities[0].discoveries[0].character_id == "npc-a"
    assert updated.npc_schedules[0].status == "executed"


def test_message_schedule_runs_when_sender_knows_information_and_is_at_route_origin():
    info = InformationRecord(
        information_id="info-auto",
        subject_id="subject-auto",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="발신자가 아는 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-auto",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-auto"],
        sent_at_shijin=1,
        arrival_at_shijin=3,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-message-auto",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="send_message",
        target_id="message-auto",
        precondition_key="message_ready",
        execution_id="execution-message-auto",
        event_id="event-message-auto",
    )
    state = npc_state(schedule=schedule, message=message, info=info, player_location="place-c")
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.npc_messages[0].sent is True
    assert updated.npc_schedules[0].status == "executed"




def test_pending_npc_message_schedule_executes_after_its_due_tick():
    info = InformationRecord(
        information_id="info-late-schedule",
        subject_id="subject-late-schedule",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="예약 시각을 놓친 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-late-schedule",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=[info.information_id],
        sent_at_shijin=0,
        arrival_at_shijin=2,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-late-message",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="send_message",
        target_id=message.message_id,
        precondition_key="message_ready",
        execution_id="execution-late-message",
        event_id="event-late-message",
    )
    base = npc_state(schedule=schedule, message=message, info=info, player_location="place-c")
    state = GameState.model_validate({
        **base.model_dump(),
        "world_tick_shijin": 1,
    })

    updated = execute_npc_schedule(
        state,
        schedule_id=schedule.schedule_id,
        current_shijin=1,
        occurred_at="서기 900년 1월 1일 축시",
        world_preconditions={"message_ready": True},
    )

    dispatched = updated.npc_messages[0]
    assert dispatched.sent is True
    assert dispatched.sent_at_shijin == 1
    assert dispatched.arrival_at_shijin == 3
    assert updated.npc_schedules[0].status == "executed"
    assert updated.schedule_executions[0].executed_at_shijin == 1


def test_executed_npc_message_schedule_requires_matching_send_event():
    info = InformationRecord(
        information_id="info-message-event",
        subject_id="subject-message-event",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="발신자가 알고 있는 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-event-check",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-message-event"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-message-event-check",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="send_message",
        target_id="message-event-check",
        precondition_key="message_ready",
        execution_id="execution-message-event-check",
        event_id="event-message-event-check",
    )
    state = npc_state(schedule=schedule, message=message, info=info, player_location="place-c")
    sent = execute_npc_schedule(
        state, schedule_id=schedule.schedule_id, current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"message_ready": True},
    )
    tampered_events = [
        event.model_copy(update={"result": "이미 전달됨"}).model_dump()
        if event.event_id == schedule.event_id else event.model_dump()
        for event in sent.events
    ]
    with pytest.raises(ValueError, match="invalid send event"):
        GameState.model_validate({**sent.model_dump(), "events": tampered_events})


def test_world_clock_generates_and_executes_quest_goal_only_for_npcs_who_know_it():
    quest = QuestRecord(
        quest_id="quest-known",
        acceptance_mode="협력",
        status="모집중",
    )
    posting = EventRecord(
        event_id="event-quest-known",
        occurred_at="서기 900년 1월 1일 자시",
        location="place-a",
        cause="의뢰 게시",
        related_entities=["quest-known"],
        event_type="퀘스트 게시",
        result="의뢰가 게시되었다",
    )
    information = InformationRecord(
        information_id="info-quest-known",
        subject_id="quest-known",
        source_event_id="event-quest-known",
        confidence="확인",
        visibility="비공개",
        summary="인근에 호위 의뢰가 게시되었다",
        known_by=["npc-a"],
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공", location="place-b"),
        npcs=[
            CharacterRecord(character_id="npc-a", name="甲", location="place-a"),
            CharacterRecord(character_id="npc-b", name="乙", location="place-a"),
        ],
        quests=[quest],
        events=[posting],
        information=[information],
    )
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert [(item.character_id, item.status) for item in updated.quest_participations] == [("npc-a", "수락")]
    assert updated.quests[0].status == "진행중"
    assert any(
        goal.npc_id == "npc-a"
        and goal.action_type == "accept_quest"
        and goal.target_id == "quest-known"
        and goal.status == "완료"
        for goal in updated.npc_goals
    )
    assert not any(goal.npc_id == "npc-b" and goal.target_id == "quest-known" for goal in updated.npc_goals)


def test_npc_quest_goal_generation_is_idempotent_and_requires_known_information():
    quest = QuestRecord(quest_id="quest-known", acceptance_mode="협력", status="모집중")
    event = EventRecord(
        event_id="event-quest-known",
        occurred_at="서기 900년 1월 1일 자시",
        event_type="퀘스트 게시",
        related_entities=["quest-known"],
    )
    info = InformationRecord(
        information_id="info-quest-known",
        subject_id="quest-known",
        source_event_id="event-quest-known",
        confidence="소문",
        visibility="공개",
        summary="의뢰 소문",
        known_by=["npc-a"],
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲")],
        quests=[quest],
        events=[event],
        information=[info],
    )
    generated = generate_npc_quest_goals(state, current_shijin=0)
    repeated = generate_npc_quest_goals(generated, current_shijin=0)
    assert len(generated.npc_goals) == 1
    assert repeated.npc_goals == generated.npc_goals

def test_npc_autonomously_accepts_open_quest_from_its_scheduled_goal():
    quest = QuestRecord(
        quest_id="quest-auto",
        acceptance_mode="협력",
        status="모집중",
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-quest-auto",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="accept_quest",
        target_id="quest-auto",
        precondition_key="quest_open",
        execution_id="execution-quest-auto",
        event_id="event-quest-auto",
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공", location="place-b"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲", location="place-a")],
        quests=[quest],
        npc_schedules=[schedule],
    )
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.quest_participations[0].character_id == "npc-a"
    assert updated.quest_participations[0].status == "수락"
    assert updated.quests[0].status == "진행중"
    assert updated.npc_schedules[0].status == "executed"
    assert updated.events[-1].event_type == "퀘스트 수락"


def test_quest_schedule_restore_requires_existing_quest_and_matching_acceptance():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-quest-integrity",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="accept_quest",
        target_id="quest-integrity",
        precondition_key="quest_open",
        execution_id="execution-quest-integrity",
        event_id="event-quest-integrity",
    )
    with pytest.raises(ValidationError, match="unknown quest"):
        GameState(
            player=CharacterRecord(character_id="player", name="주인공"),
            npcs=[CharacterRecord(character_id="npc-a", name="甲")],
            npc_schedules=[schedule],
        )

    quest = QuestRecord(
        quest_id="quest-integrity",
        acceptance_mode="협력",
        status="모집중",
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲")],
        quests=[quest],
        npc_schedules=[schedule],
    )
    updated = execute_npc_schedule(
        state,
        schedule_id="schedule-quest-integrity",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"quest_open": True},
    )
    assert updated.npc_schedules[0].status == "executed"
    assert updated.quest_participations[0].character_id == "npc-a"

    corrupted = updated.model_dump()
    corrupted["quest_participations"] = []
    with pytest.raises(ValidationError, match="matching participation"):
        GameState.model_validate(corrupted)

    corrupted = updated.model_dump()
    corrupted["events"] = [
        event for event in corrupted["events"]
        if event["event_id"] != "event-quest-integrity"
    ]
    with pytest.raises(ValidationError, match="invalid acceptance event"):
        GameState.model_validate(corrupted)


def test_direct_quest_schedule_cannot_accept_while_npc_is_traveling():
    quest = QuestRecord(
        quest_id="quest-moving-npc",
        grade="B",
        acceptance_mode="협력",
        status="공개",
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-moving-quest",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="accept_quest",
        target_id=quest.quest_id,
        precondition_key="quest_open",
        execution_id="execution-moving-quest",
        event_id="event-moving-quest",
    )
    base = npc_state(schedule=schedule, quest=quest, npc_location="place-a")
    travel = NpcTravelRecord(
        travel_id="npc-moving-quest-trip",
        npc_id="npc-a",
        route_id="route-ab",
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    state = GameState.model_validate({
        **base.model_dump(),
        "quests": [quest.model_dump()],
        "npc_travels": [travel.model_dump()],
    })

    deferred = execute_npc_schedule(
        state,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"quest_open": True},
    )

    assert deferred.npc_schedules[0].status == "pending"
    assert deferred.quest_participations == []
    assert deferred.schedule_executions == []
    assert deferred.events == state.events


def test_npc_exclusive_quest_schedule_waits_for_reopening_window():
    from app.domain.models import QuestParticipationRecord

    quest = QuestRecord(
        quest_id="quest-exclusive-auto",
        grade="B",
        acceptance_mode="선점",
        reserved_by="npc-b",
        reservation_started_at_shijin=0,
        reopen_at_shijin=2,
        status="진행중",
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-exclusive-auto",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="accept_quest",
        target_id="quest-exclusive-auto",
        precondition_key="quest_open",
        execution_id="execution-exclusive-auto",
        event_id="event-exclusive-auto",
    )
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[
            CharacterRecord(character_id="npc-a", name="甲"),
            CharacterRecord(character_id="npc-b", name="乙"),
        ],
        quests=[quest],
        quest_participations=[
            QuestParticipationRecord(
                quest_id="quest-exclusive-auto",
                character_id="npc-b",
                accepted_at_shijin=0,
                status="수락",
            )
        ],
        npc_schedules=[schedule],
    )
    tick1 = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1,
        world_preconditions_by_tick={1: {"quest_open": True}},
    )
    assert tick1.npc_schedules[0].status == "pending"
    assert len(tick1.quest_participations) == 1
    tick2 = advance_world_time_on_canonical_calendar(
        tick1, elapsed_shijin=1,
        world_preconditions_by_tick={2: {"quest_open": True}},
    )
    assert tick2.npc_schedules[0].status == "executed"
    assert {p.character_id for p in tick2.quest_participations} == {"npc-a", "npc-b"}


def test_opportunity_acquisition_grants_defined_items_to_actual_acquirer():
    reward = RewardDefinitionRecord(
        reward_definition_id="reward-manual",
        category="비급",
        name="청풍검결 잔본",
        quantity=1,
        weight="미확인",
        effect={"knowledge": "검법"},
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-rewarded",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-b", player_location="place-c")
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [reward.model_dump()],
        "opportunities": [opportunity.model_copy(update={"reward_definition_ids": ["reward-manual"]}).model_dump()],
    })
    discovered = record_opportunity_discovery(
        state, opportunity_id="opportunity-rewarded", character_id="npc-a",
        location_id="place-b", current_shijin=0,
        preconditions={"opportunity_open": True},
        discovery_id="discovery-rewarded", event_id="event-discovery-rewarded",
        occurred_at="서기 900년 1월 1일 자시",
    )
    acquired = record_opportunity_acquisition(
        discovered, opportunity_id="opportunity-rewarded", character_id="npc-a",
        location_id="place-b", current_shijin=0,
        preconditions={"opportunity_open": True},
        acquisition_id="acquisition-rewarded", event_id="event-acquisition-rewarded",
        occurred_at="서기 900년 1월 1일 자시",
    )
    item = acquired.items[0]
    assert item.name == "청풍검결 잔본"
    assert item.owner_id == "npc-a"
    assert item.holder_id == "npc-a"
    assert item.current_location == "place-b"
    assert item.acquisition_event_id == "event-acquisition-rewarded:reward:reward-manual"
    assert acquired.opportunities[0].acquisition.character_id == "npc-a"


def test_npc_scheduled_opportunity_acquisition_grants_reward_item():
    reward = RewardDefinitionRecord(
        reward_definition_id="reward-scheduled",
        category="영약",
        name="청령단",
        quantity=1,
        weight="미확인",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-scheduled-reward",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
        discoveries=[
            OpportunityDiscoveryRecord(
                discovery_id="discovery-scheduled-reward",
                character_id="npc-a",
                discovered_at_shijin=0,
                event_id="source-event",
                source="현장",
            )
        ],
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-acquire-reward",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="acquire",
        target_id="opportunity-scheduled-reward",
        precondition_key="opportunity_open",
        execution_id="execution-acquire-reward",
        event_id="event-acquire-reward",
        result_id="acquisition-scheduled-reward",
    )
    state = npc_state(schedule=schedule, opportunity=opportunity)
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [reward.model_dump()],
        "opportunities": [opportunity.model_copy(update={"reward_definition_ids": ["reward-scheduled"]}).model_dump()],
    })
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.opportunities[0].acquisition.character_id == "npc-a"
    assert updated.items[0].name == "청령단"
    assert updated.items[0].owner_id == "npc-a"
    assert updated.npc_schedules[0].status == "executed"


def test_npc_goal_planner_selects_highest_weighted_priority_deterministically():
    state = npc_state()
    goals = [
        NpcGoalRecord(
            goal_id="goal-low",
            npc_id="npc-a",
            goal_type="기연 조사",
            description="낮은 우선순위",
            priority=50,
            urgency=20,
            created_at_shijin=0,
            action_type="discover",
            target_id="opportunity-low",
            precondition_key="opportunity_open",
            source_event_id="source-event",
        ),
        NpcGoalRecord(
            goal_id="goal-high",
            npc_id="npc-a",
            goal_type="퀘스트 수락",
            description="높은 우선순위",
            priority=80,
            urgency=50,
            deadline_shijin=6,
            created_at_shijin=0,
            action_type="accept_quest",
            target_id="quest-high",
            precondition_key="quest_open",
            source_event_id="source-event",
        ),
    ]
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [QuestRecord(quest_id="quest-high", acceptance_mode="협력", status="모집중").model_dump()],
        "npc_goals": [g.model_dump() for g in goals],
    })
    planned = plan_npc_goal_schedules(state, current_shijin=0)
    assert len(planned.npc_schedules) == 1
    assert planned.npc_schedules[0].target_id == "quest-high"
    selected = next(goal for goal in planned.npc_goals if goal.goal_id == "goal-high")
    assert selected.status == "계획됨"
    assert selected.schedule_id == planned.npc_schedules[0].schedule_id
    assert next(goal for goal in planned.npc_goals if goal.goal_id == "goal-low").status == "활성"


def test_world_clock_plans_and_executes_npc_goal_from_existing_world_event():
    opportunity = OpportunityRecord(
        opportunity_id="goal-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    goal = NpcGoalRecord(
        goal_id="goal-discover",
        npc_id="npc-a",
        goal_type="기연 발견",
        description="현장 기연을 조사한다",
        priority=80,
        urgency=40,
        created_at_shijin=0,
        action_type="discover",
        target_id="goal-opportunity",
        precondition_key="opportunity_open",
        source_event_id="source-event",
    )
    state = npc_state(opportunity=opportunity)
    state = GameState.model_validate({**state.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.opportunities[0].discoveries[0].character_id == "npc-a"
    assert updated.npc_schedules[0].status == "executed"
    assert updated.npc_goals[0].status == "완료"
    assert updated.npc_goals[0].completed_at_shijin == 1


def test_npc_goal_waits_when_its_scheduled_precondition_is_not_met():
    opportunity = OpportunityRecord(
        opportunity_id="goal-opportunity-blocked",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    goal = NpcGoalRecord(
        goal_id="goal-blocked",
        npc_id="npc-a",
        goal_type="기연 획득",
        description="기연을 획득한다",
        priority=90,
        urgency=50,
        created_at_shijin=0,
        action_type="acquire",
        target_id="goal-opportunity-blocked",
        precondition_key="opportunity_open",
        source_event_id="source-event",
    )
    state = npc_state(opportunity=opportunity)
    state = GameState.model_validate({**state.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.npc_schedules[0].status == "pending"
    assert updated.npc_goals[0].status == "계획됨"
    assert updated.opportunities[0].acquisition is None


def test_npc_goal_acquires_opportunity_and_receives_its_reward_item():
    reward = RewardDefinitionRecord(
        reward_definition_id="goal-reward",
        category="영약",
        name="청령단",
        quantity=1,
        weight="미확인",
    )
    opportunity = OpportunityRecord(
        opportunity_id="goal-acquire-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
        discoveries=[
            OpportunityDiscoveryRecord(
                discovery_id="goal-acquire-discovery",
                character_id="npc-a",
                discovered_at_shijin=0,
                event_id="source-event",
                source="현장",
            )
        ],
    )
    state = npc_state(opportunity=opportunity)
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [reward.model_dump()],
        "opportunities": [opportunity.model_copy(update={"reward_definition_ids": ["goal-reward"]}).model_dump()],
    })
    goal = NpcGoalRecord(
        goal_id="goal-acquire",
        npc_id="npc-a",
        goal_type="기연 획득",
        description="발견한 기연을 선점한다",
        priority=90,
        urgency=70,
        created_at_shijin=0,
        action_type="acquire",
        target_id="goal-acquire-opportunity",
        precondition_key="opportunity_open",
        source_event_id="source-event",
    )
    state = GameState.model_validate({**state.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.opportunities[0].acquisition.character_id == "npc-a"
    assert updated.items[0].name == "청령단"
    assert updated.items[0].owner_id == "npc-a"
    assert updated.npc_goals[0].status == "완료"
    assert updated.npc_schedules[0].status == "executed"


def test_npc_travel_goal_completes_only_after_route_arrival():
    state = npc_state()
    goal = NpcGoalRecord(
        goal_id="goal-travel",
        npc_id="npc-a",
        goal_type="이동",
        description="목적지로 이동한다",
        priority=70,
        urgency=30,
        created_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        source_event_id="source-event",
    )
    state = GameState.model_validate({**state.model_dump(), "npc_goals": [goal.model_dump()]})
    departed = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert departed.npc_travels[0].status == "이동중"
    assert departed.npc_goals[0].status == "계획됨"
    arrived = advance_world_time_on_canonical_calendar(
        departed, elapsed_shijin=2, world_preconditions_by_tick={},
    )
    assert arrived.npc_travels[0].status == "도착"
    assert arrived.npc_goals[0].status == "완료"
    assert arrived.npc_goals[0].completed_at_shijin == 3


def test_world_clock_autonomously_discovers_then_acquires_local_opportunity():
    opportunity = OpportunityRecord(
        opportunity_id="autonomous-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        expires_at_shijin=8,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity)
    discovered = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert len(discovered.opportunities[0].discoveries) == 1
    assert discovered.opportunities[0].discoveries[0].character_id == "npc-a"
    discovery_goal = next(
        goal for goal in discovered.npc_goals
        if goal.action_type == "discover"
    )
    assert discovery_goal.status == "완료"
    assert discovered.npc_schedules[0].status == "executed"

    acquired = advance_world_time_on_canonical_calendar(
        discovered, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert acquired.opportunities[0].acquisition.character_id == "npc-a"
    assert acquired.opportunities[0].acquisition.acquired_at_shijin == 2
    assert any(goal.action_type == "acquire" and goal.status == "완료" for goal in acquired.npc_goals)
    assert any(event.cause == "기연 획득 보상" for event in acquired.events) is False


def test_autonomous_opportunity_goal_generation_is_idempotent_and_location_bound():
    opportunity = OpportunityRecord(
        opportunity_id="autonomous-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-b")
    unchanged = generate_npc_opportunity_goals(state, current_shijin=0, occurred_at="서기 900년 1월 1일 자시")
    assert unchanged.npc_goals == []
    assert unchanged.events == state.events

    local = npc_state(opportunity=opportunity)
    generated = generate_npc_opportunity_goals(local, current_shijin=0, occurred_at="서기 900년 1월 1일 자시")
    repeated = generate_npc_opportunity_goals(generated, current_shijin=0, occurred_at="서기 900년 1월 1일 자시")
    assert len(generated.npc_goals) == 1
    assert repeated.npc_goals == generated.npc_goals
    assert len(repeated.events) == len(generated.events)


def test_active_combat_blocks_direct_and_scheduled_npc_travel():
    from app.domain.models import CombatEncounterRecord

    state = npc_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "player": state.player.model_copy(update={"hp": 100}).model_dump(),
        "npcs": [state.npcs[0].model_copy(update={"hp": 100}).model_dump()],
    })
    encounter = CombatEncounterRecord(
        encounter_id="combat-npc-travel",
        participant_ids=["player", "npc-a"],
        turn_order=["player", "npc-a"],
        ap_per_round={"player": 2, "npc-a": 2},
        ap_remaining={"player": 2, "npc-a": 2},
        current_actor_id="player",
        round_number=1,
        location_id="place-a",
        started_at_shijin=0,
        status="진행중",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [encounter.model_dump()],
    })
    with pytest.raises(ValueError, match="in active combat cannot start travel"):
        from app.services.npc_autonomy import start_npc_travel
        start_npc_travel(
            state, npc_id="npc-a", route_id="route-ab",
            travel_id="travel-blocked", event_id="event-travel-blocked",
            occurred_at="서기 900년 1월 1일 자시", started_at_shijin=0,
        )

    injured_npc = state.npcs[0].model_copy(update={
        "injuries": [{
            "injury_id": "travel-incapacitating-injury",
            "name": "행동 불능 부상",
            "severity": "중증",
            "body_part": "왼다리",
            "incapacitated": True,
            "status": "진행중",
        }],
    })
    incapacitated = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [],
        "npcs": [injured_npc.model_dump()],
    })
    with pytest.raises(ValueError, match="incapacitated NPC cannot start travel"):
        start_npc_travel(
            incapacitated, npc_id="npc-a", route_id="route-ab",
            travel_id="travel-injury-blocked", event_id="event-travel-injury-blocked",
            occurred_at="서기 900년 1월 1일 자시", started_at_shijin=0,
        )

    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel-during-combat",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel-during-combat",
        event_id="event-scheduled-travel-during-combat",
        result_id="travel-during-combat",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npc_schedules": [schedule.model_dump()],
    })
    updated = execute_npc_schedule(
        state, schedule_id=schedule.schedule_id, current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시", world_preconditions={},
    )
    assert updated.npc_schedules[0].status == "pending"
    assert updated.npc_travels == []
    assert updated.combat_encounters[0].status == "진행중"



def test_game_state_rejects_delivered_message_without_recipient_knowledge():
    info = InformationRecord(
        information_id="delivered-info",
        subject_id="subject-delivered",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달되었다고 기록된 비밀",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-delivered-but-unknown",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["delivered-info"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        delivered_at_shijin=2,
        sent=True,
    )
    base_state = npc_state(info=info)
    invalid_state = {
        **base_state.model_dump(),
        "npc_messages": [message.model_dump()],
        "world_tick_shijin": 2,
    }
    with pytest.raises(ValidationError, match="recipient does not know information"):
        GameState.model_validate(invalid_state)



def test_information_ledger_rejects_unknown_knowledge_holder():
    info = InformationRecord(
        information_id="info-unknown-knower",
        subject_id="subject-unknown-knower",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="잘못된 지식 보유자",
        known_by=["npc-a", "missing-character"],
    )
    with pytest.raises(ValidationError, match="unknown knower"):
        npc_state(info=info)


def test_information_ledger_rejects_missing_source_event():
    info = InformationRecord(
        information_id="info-missing-source",
        subject_id="subject-missing-source",
        source_event_id="missing-event",
        confidence="확인",
        visibility="공개",
        summary="출처가 없는 정보",
        known_by=["npc-a"],
    )
    with pytest.raises(ValidationError, match="unknown source event"):
        npc_state(info=info)



@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"sender_id": "player"}, "sender and recipient must differ"),
        ({"arrival_at_shijin": -1}, "greater than or equal to 0"),
        ({"arrival_at_shijin": 0, "sent_at_shijin": 1}, "arrival cannot precede its send time"),
        ({"delivered_at_shijin": 2}, "unsent message cannot be marked delivered"),
        ({"sent": True, "delivered_at_shijin": 1}, "delivery cannot precede its route arrival"),
    ],
)
def test_message_record_rejects_invalid_participants_and_timeline(overrides, match):
    values = {
        "message_id": "message-invalid",
        "sender_id": "npc-a",
        "recipient_id": "player",
        "route_id": "route-ab",
        "origin_location_id": "place-a",
        "destination_location_id": "place-b",
        "information_ids": ["info-1"],
        "sent_at_shijin": 0,
        "arrival_at_shijin": 2,
    }
    values.update(overrides)
    with pytest.raises(ValidationError, match=match):
        NpcMessageRecord(**values)



def test_due_npc_schedule_remains_pending_while_npc_is_in_active_combat():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel-combat",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel-combat",
        event_id="event-travel-combat",
        result_id="travel-combat",
    )
    state = npc_state(schedule=schedule)
    state = GameState.model_validate({
        **state.model_dump(),
        "player": state.player.model_copy(update={"hp": 100}).model_dump(),
        "npcs": [state.npcs[0].model_copy(update={"hp": 100}).model_dump()],
    })
    encounter = CombatEncounterRecord(
        encounter_id="combat-npc-a",
        participant_ids=["npc-a", "player"],
        turn_order=["npc-a", "player"],
        ap_per_round={"npc-a": 2, "player": 2},
        ap_remaining={"npc-a": 2, "player": 2},
        current_actor_id="npc-a",
        location_id="place-a",
        started_at_shijin=0,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [encounter.model_dump()],
    })
    deferred = execute_npc_schedule(
        state,
        schedule_id="schedule-travel-combat",
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    assert deferred.npc_schedules[0].status == "pending"
    assert deferred.npc_travels == []
    assert deferred.schedule_executions == []


@pytest.mark.parametrize("operation", ["discovery", "acquisition", "travel", "schedule"])
def test_npc_autonomy_rejects_boolean_world_tick(operation):
    from app.services.npc_autonomy import start_npc_travel

    opportunity = OpportunityRecord(
        opportunity_id="opportunity-bool-tick",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
        discoveries=[
            OpportunityDiscoveryRecord(
                discovery_id="discovery-existing",
                character_id="npc-a",
                discovered_at_shijin=0,
                event_id="source-event",
                source="현장",
            )
        ] if operation == "acquisition" else [],
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-bool-tick",
        npc_id="npc-a",
        due_at_shijin=1,
        action_type="discover",
        target_id=opportunity.opportunity_id,
        precondition_key="npc_ready",
        execution_id="execution-bool-tick",
        event_id="event-bool-tick",
        result_id="discovery-bool-tick",
    )
    state = npc_state(
        schedule=schedule if operation == "schedule" else None,
        opportunity=opportunity if operation in {"discovery", "acquisition", "schedule"} else None,
    )
    state = GameState.model_validate({**state.model_dump(), "world_tick_shijin": 1})
    with pytest.raises(ValueError, match="current world tick"):
        if operation == "discovery":
            record_opportunity_discovery(
                state, opportunity_id=opportunity.opportunity_id,
                character_id="npc-a", location_id="place-a",
                current_shijin=True, preconditions={"opportunity_open": True},
                discovery_id="discovery-bool", event_id="event-discovery-bool",
                occurred_at="서기 900년 1월 1일 축시",
            )
        elif operation == "acquisition":
            record_opportunity_acquisition(
                state, opportunity_id=opportunity.opportunity_id,
                character_id="npc-a", location_id="place-a",
                current_shijin=True, preconditions={"opportunity_open": True},
                acquisition_id="acquisition-bool", event_id="event-acquisition-bool",
                occurred_at="서기 900년 1월 1일 축시",
            )
        elif operation == "travel":
            start_npc_travel(
                state, npc_id="npc-a", route_id="route-ab",
                travel_id="travel-bool", event_id="event-travel-bool",
                occurred_at="서기 900년 1월 1일 축시", started_at_shijin=True,
            )
        else:
            execute_npc_schedule(
                state, schedule_id=schedule.schedule_id, current_shijin=True,
                occurred_at="서기 900년 1월 1일 축시",
                world_preconditions={"npc_ready": True, "opportunity_open": True},
            )



def test_npc_autonomy_does_not_create_opportunity_goals_during_combat_or_at_zero_hp():
    from app.domain.models import CombatEncounterRecord

    opportunity = OpportunityRecord(
        opportunity_id="autonomous-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        expires_at_shijin=8,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity)
    encounter = CombatEncounterRecord(
        encounter_id="combat-autonomy-block",
        participant_ids=["player", "npc-a"],
        turn_order=["player", "npc-a"],
        ap_per_round={"player": 2, "npc-a": 2},
        ap_remaining={"player": 2, "npc-a": 2},
        current_actor_id="player",
        round_number=1,
        location_id="place-a",
        started_at_shijin=0,
        status="진행중",
    )
    fighting = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [encounter.model_dump()],
    })
    blocked = generate_npc_opportunity_goals(
        fighting, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    assert blocked.npc_goals == []
    assert blocked.events == fighting.events

    incapacitated = GameState.model_validate({
        **state.model_dump(),
        "npcs": [state.npcs[0].model_copy(update={"hp": 0}).model_dump()],
    })
    blocked = generate_npc_opportunity_goals(
        incapacitated, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    assert blocked.npc_goals == []
    assert blocked.events == incapacitated.events

    injured_npc = state.npcs[0].model_copy(update={
        "hp": 50,
        "injuries": [{
            "injury_id": "incapacitating-injury",
            "name": "행동 불능 부상",
            "severity": "중증",
            "body_part": "왼다리",
            "incapacitated": True,
            "status": "진행중",
        }],
    })
    injured = GameState.model_validate({
        **state.model_dump(),
        "npcs": [injured_npc.model_dump()],
    })
    assert _npc_is_unable_to_act(injured, injured.npcs[0]) is True
    blocked = generate_npc_opportunity_goals(
        injured, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    assert blocked.npc_goals == []
    assert blocked.events == injured.events


def test_npc_information_goal_generation_waits_until_sender_can_act():
    from app.domain.models import CombatEncounterRecord

    info = InformationRecord(
        information_id="info-source",
        subject_id="subject-secret",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="NPC가 보유한 비밀",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-during-combat",
        transmission_id="trans-during-combat",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id="info-source",
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id="event-plan-during-combat",
        transmission_event_id="event-send-during-combat",
    )
    plan_event = EventRecord(
        event_id="event-plan-during-combat",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["plan-during-combat", "npc-a", "player", "info-source"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    state = npc_state(info=info)
    state = GameState.model_validate({
        **state.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "events": [*state.events, plan_event.model_dump()],
    })
    encounter = CombatEncounterRecord(
        encounter_id="combat-information-block",
        participant_ids=["player", "npc-a"],
        turn_order=["player", "npc-a"],
        ap_per_round={"player": 2, "npc-a": 2},
        ap_remaining={"player": 2, "npc-a": 2},
        current_actor_id="player",
        round_number=1,
        location_id="place-a",
        started_at_shijin=0,
        status="진행중",
    )
    fighting = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [encounter.model_dump()],
    })
    blocked = generate_npc_information_goals(fighting, current_shijin=0)
    assert blocked.npc_goals == []

    available = GameState.model_validate({
        **state.model_dump(),
        "npcs": [state.npcs[0].model_copy(update={"hp": 0}).model_dump()],
    })
    blocked = generate_npc_information_goals(available, current_shijin=0)
    assert blocked.npc_goals == []

    injured_npc = state.npcs[0].model_copy(update={
        "hp": 50,
        "injuries": [{
            "injury_id": "information-incapacitating-injury",
            "name": "행동 불능 부상",
            "severity": "중증",
            "body_part": "오른팔",
            "incapacitated": True,
            "status": "진행중",
        }],
    })
    injured = GameState.model_validate({
        **state.model_dump(),
        "npcs": [injured_npc.model_dump()],
    })
    blocked = generate_npc_information_goals(injured, current_shijin=0)
    assert blocked.npc_goals == []


def test_npc_information_goal_executes_and_completes_matching_personal_quest():
    info = InformationRecord(
        information_id="info-quest-source",
        subject_id="subject-quest",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달할 비공개 사실",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-info-quest",
        transmission_id="trans-info-quest",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id="info-quest-source",
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id="event-plan-info-quest",
        transmission_event_id="event-trans-info-quest",
    )
    plan_event = EventRecord(
        event_id="event-plan-info-quest",
        occurred_at="서기 900년 1월 1일 자시",
        location="place-a",
        related_entities=["plan-info-quest", "npc-a", "player", "info-quest-source"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    quest = QuestRecord(
        quest_id="quest-info-quest",
        status="진행중",
        objective={"evidence_requirements": [{
            "event_type": "NPC 정보 전달 실행",
            "related_entity_id": "plan-info-quest",
            "minimum_count": 1,
            "result_equals": "정확전달",
            "actor_id": "npc-a",
        }]},
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="진행중",
    )
    state = npc_state(
        info=info,
        npc_location="place-a",
        player_location="place-a",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "quests": [quest.model_dump()],
        "quest_participations": [participation.model_dump()],
        "events": [*state.events, plan_event.model_dump()],
    })

    generated = generate_npc_information_goals(state, current_shijin=0)
    repeated = generate_npc_information_goals(generated, current_shijin=0)
    assert len(generated.npc_goals) == 1
    assert repeated.npc_goals == generated.npc_goals
    assert generated.npc_goals[0].quest_id == quest.quest_id

    planned = plan_npc_goal_schedules(generated, current_shijin=0)
    schedule = next(item for item in planned.npc_schedules if item.action_type == "share_information")
    assert schedule.quest_id == quest.quest_id

    injured_npc = next(
        item for item in planned.npcs if item.character_id == "npc-a"
    ).model_copy(update={
        "injuries": [{
            "injury_id": "information-incapacitating-injury",
            "name": "행동 불능 부상",
            "severity": "중증",
            "body_part": "오른팔",
            "incapacitated": True,
            "status": "진행중",
        }]
    })
    incapacitated = GameState.model_validate({
        **planned.model_dump(),
        "npcs": [injured_npc.model_dump() if item.character_id == "npc-a" else item.model_dump() for item in planned.npcs],
    })
    blocked_execution = run_due_npc_schedules(
        incapacitated,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert blocked_execution.information_transmission_plans[0].status == "대기"
    assert blocked_execution.information_transmissions == []
    assert next(
        item for item in blocked_execution.npc_schedules
        if item.schedule_id == schedule.schedule_id
    ).status == "pending"

    executed = run_due_npc_schedules(
        planned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert executed.information_transmission_plans[0].status == "전달"
    assert executed.quests[0].status == "완료"
    assert executed.quest_participations[0].status == "완료"
    event = next(item for item in executed.events if item.event_type == "NPC 정보 전달 실행")
    assert event.quest_id == quest.quest_id
    assert event.actor_id == "npc-a"
    assert event.impact["quest_contribution_units"] == {"intelligence": 1}
    assert executed.quest_participations[0].contribution["intelligence"] == 100


def test_pending_npc_information_goal_attaches_later_accepted_personal_quest():
    info = InformationRecord(
        information_id="info-late-quest",
        subject_id="subject-late-quest",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="기존 계획의 비공개 정보",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-late-quest",
        transmission_id="trans-late-quest",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id="info-late-quest",
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id="event-plan-late-quest",
        transmission_event_id="event-send-late-quest",
    )
    plan_event = EventRecord(
        event_id="event-plan-late-quest",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["plan-late-quest", "npc-a", "player", "info-late-quest"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    state = npc_state(info=info, npc_location="place-a", player_location="place-a")
    state = GameState.model_validate({
        **state.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "events": [*state.events, plan_event.model_dump()],
    })
    generated = generate_npc_information_goals(state, current_shijin=0)
    planned = plan_npc_goal_schedules(generated, current_shijin=0)
    assert planned.npc_goals[0].quest_id is None
    assert planned.npc_schedules[0].quest_id is None

    quest = QuestRecord(
        quest_id="quest-late-info",
        status="진행중",
        objective={"evidence_requirements": [{
            "event_type": "NPC 정보 전달 실행",
            "related_entity_id": "plan-late-quest",
            "minimum_count": 1,
            "result_equals": "정확전달",
            "actor_id": "npc-a",
        }]},
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="진행중",
    )
    with_quest = GameState.model_validate({
        **planned.model_dump(),
        "quests": [quest.model_dump()],
        "quest_participations": [participation.model_dump()],
    })
    linked = generate_npc_information_goals(with_quest, current_shijin=0)
    assert linked.npc_goals[0].quest_id == quest.quest_id
    assert linked.npc_schedules[0].quest_id == quest.quest_id


def test_game_state_rejects_tampered_npc_travel_schedule_event():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel-ledger",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel-ledger",
        event_id="event-travel-ledger",
        result_id="travel-ledger",
    )
    started = execute_npc_schedule(
        npc_state(schedule=schedule), schedule_id=schedule.schedule_id,
        current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    tampered_events = [
        event.model_copy(update={"location": "place-b"}).model_dump()
        if event.event_id == schedule.event_id else event.model_dump()
        for event in started.events
    ]
    with pytest.raises(ValueError, match="invalid travel event or record"):
        GameState.model_validate({**started.model_dump(), "events": tampered_events})


def test_game_state_rejects_npc_travel_record_detached_from_schedule():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-travel-record-ledger",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-travel-record-ledger",
        event_id="event-travel-record-ledger",
        result_id="travel-record-ledger",
    )
    started = execute_npc_schedule(
        npc_state(schedule=schedule), schedule_id=schedule.schedule_id,
        current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    tampered_travels = [
        travel.model_copy(update={"route_id": "other-route"}).model_dump()
        for travel in started.npc_travels
    ]
    other_route = route_record().model_copy(update={"route_id": "other-route"})
    with pytest.raises(ValueError, match="invalid travel event or record"):
        GameState.model_validate({
            **started.model_dump(),
            "travel_routes": [*started.travel_routes, other_route.model_dump()],
            "npc_travels": tampered_travels,
        })


def test_game_state_rejects_tampered_npc_discovery_schedule_event():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-discover-ledger", npc_id="npc-a",
        due_at_shijin=1, action_type="discover", target_id="opportunity-ledger",
        precondition_key="opportunity_open", execution_id="execution-discover-ledger",
        event_id="event-discover-ledger", result_id="discovery-ledger",
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-ledger", location_id="place-a",
        available_from_shijin=1, precondition_key="opportunity_open",
    )
    started = advance_world_time_on_canonical_calendar(
        npc_state(schedule=schedule, opportunity=opportunity),
        elapsed_shijin=1, world_preconditions_by_tick={},
    )
    tampered_events = [
        event.model_copy(update={"result": "다른 결과"}).model_dump()
        if event.event_id == schedule.event_id else event.model_dump()
        for event in started.events
    ]
    with pytest.raises(ValueError, match="invalid discovery event or record"):
        GameState.model_validate({**started.model_dump(), "events": tampered_events})


def test_game_state_rejects_npc_acquisition_schedule_detached_from_acquisition_record():
    from app.domain.npc_models import OpportunityDiscoveryRecord

    opportunity = OpportunityRecord(
        opportunity_id="opportunity-acquire-ledger", location_id="place-a",
        available_from_shijin=0, precondition_key="opportunity_open",
        discoveries=[OpportunityDiscoveryRecord(
            discovery_id="discovery-acquire-ledger", character_id="npc-a",
            discovered_at_shijin=0, event_id="source-event", source="현장",
        )],
    )
    schedule = NpcScheduleRecord(
        schedule_id="schedule-acquire-ledger", npc_id="npc-a",
        due_at_shijin=1, action_type="acquire", target_id=opportunity.opportunity_id,
        precondition_key="opportunity_open", execution_id="execution-acquire-ledger",
        event_id="event-acquire-ledger", result_id="acquisition-ledger",
    )
    started = advance_world_time_on_canonical_calendar(
        npc_state(schedule=schedule, opportunity=opportunity),
        elapsed_shijin=1, world_preconditions_by_tick={},
    )
    tampered_opportunities = [
        item.model_copy(update={"acquisition": item.acquisition.model_copy(
            update={"character_id": "player"}
        )}).model_dump()
        for item in started.opportunities
    ]
    with pytest.raises(ValueError, match="invalid acquisition event or record"):
        GameState.model_validate({
            **started.model_dump(), "opportunities": tampered_opportunities,
        })


def test_canonical_clock_processes_message_delivery_information_sharing_and_opportunity_discovery_in_order():
    """All existing NPC knowledge and opportunity transitions share one clock loop."""
    from app.services.information import create_information_transmission_plan

    info = InformationRecord(
        information_id="info-clock-loop",
        subject_id="subject-clock-loop",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="NPC가 알고 있는 비밀 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-clock-loop",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=["info-clock-loop"],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=True,
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-clock-loop",
        location_id="place-a",
        available_from_shijin=0,
        expires_at_shijin=8,
        precondition_key="opportunity_open",
    )
    state = npc_state(
        message=message,
        info=info,
        opportunity=opportunity,
        npc_location="place-a",
        player_location="place-b",
    )
    npc_b = CharacterRecord(
        character_id="npc-b",
        name="NPC B",
        location="place-a",
        hp=100,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [*state.npcs, npc_b.model_dump()],
    })
    state = create_information_transmission_plan(
        state,
        plan_id="plan-clock-loop",
        transmission_id="transmission-clock-loop",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-clock-loop",
        mode="정확전달",
        plan_event_id="event-plan-clock-loop",
        transmission_event_id="event-transmission-clock-loop",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )

    first_tick = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert first_tick.npc_messages[0].delivered_at_shijin is None
    assert first_tick.information_transmission_plans[0].status == "전달"
    assert "npc-b" in next(
        item for item in first_tick.information
        if item.information_id == "info-clock-loop"
    ).known_by
    information_schedule = next(
        item for item in first_tick.npc_schedules
        if item.action_type == "share_information"
    )
    information_execution = next(
        item for item in first_tick.schedule_executions
        if item.schedule_id == information_schedule.schedule_id
    )
    assert information_execution.result == "정보 전달"
    assert information_execution.executed_at_shijin == first_tick.information_transmissions[0].occurred_at_shijin

    tampered_executions = [
        item.model_copy(update={"result": "다른 실행"}).model_dump()
        if item.schedule_id == information_schedule.schedule_id else item.model_dump()
        for item in first_tick.schedule_executions
    ]
    with pytest.raises(ValueError, match="invalid execution event"):
        GameState.model_validate({
            **first_tick.model_dump(),
            "schedule_executions": tampered_executions,
        })
    assert len(first_tick.opportunities[0].discoveries) == 1
    assert first_tick.opportunities[0].discoveries[0].discovered_at_shijin == 1
    assert first_tick.opportunities[0].acquisition is None

    second_tick = advance_world_time_on_canonical_calendar(
        first_tick, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert second_tick.npc_messages[0].delivered_at_shijin == 2
    assert "player" in next(
        item for item in second_tick.information
        if item.information_id == "info-clock-loop"
    ).known_by
    assert second_tick.opportunities[0].acquisition is not None
    assert second_tick.opportunities[0].acquisition.acquired_at_shijin == 2
    assert second_tick.world_tick_shijin == 2


def test_reprocessing_the_same_due_tick_does_not_duplicate_npc_schedule_execution():
    schedule = NpcScheduleRecord(
        schedule_id="schedule-idempotent",
        npc_id="npc-a",
        due_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        precondition_key="npc_ready",
        execution_id="execution-idempotent",
        event_id="event-idempotent",
        result_id="travel-idempotent",
    )
    state = npc_state(schedule=schedule)
    first = run_due_npc_schedules(
        state,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    repeated = run_due_npc_schedules(
        first,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )

    assert first.npc_schedules[0].status == "executed"
    assert len(first.schedule_executions) == 1
    assert len(first.npc_travels) == 1
    assert len(first.events) == 2
    assert repeated == first



def test_game_state_rejects_delivered_information_plan_without_matching_transmission():
    from app.services.information import create_information_transmission_plan, transmit_information

    info = InformationRecord(
        information_id="info-ledger-delivery",
        subject_id="subject-ledger-delivery",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달할 비밀",
        known_by=["npc-a"],
    )
    state = npc_state(info=info)
    npc_b = CharacterRecord(
        character_id="npc-b",
        name="NPC B",
        location="place-a",
        hp=100,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [*state.npcs, npc_b.model_dump()],
    })
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-ledger-delivery",
        transmission_id="transmission-ledger-delivery",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id=info.information_id,
        mode="정확전달",
        plan_event_id="event-plan-ledger-delivery",
        transmission_event_id="event-send-ledger-delivery",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    delivered = transmit_information(
        planned,
        transmission_id="transmission-ledger-delivery",
        source_information_id=info.information_id,
        sender_id="npc-a",
        recipient_id="npc-b",
        mode="정확전달",
        event_id="event-send-ledger-delivery",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    tampered_plans = [
        plan.model_copy(update={"status": "대기"}).model_dump()
        for plan in delivered.information_transmission_plans
    ]

    with pytest.raises(ValueError, match="already has a transmission"):
        GameState.model_validate({
            **delivered.model_dump(),
            "information_transmission_plans": tampered_plans,
        })


def test_game_state_rejects_information_transmission_with_tampered_event_link():
    from app.services.information import create_information_transmission_plan, transmit_information

    info = InformationRecord(
        information_id="info-ledger-event",
        subject_id="subject-ledger-event",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달할 비밀",
        known_by=["npc-a"],
    )
    state = npc_state(info=info)
    npc_b = CharacterRecord(
        character_id="npc-b",
        name="NPC B",
        location="place-a",
        hp=100,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [*state.npcs, npc_b.model_dump()],
    })
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-ledger-event",
        transmission_id="transmission-ledger-event",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id=info.information_id,
        mode="정확전달",
        plan_event_id="event-plan-ledger-event",
        transmission_event_id="event-send-ledger-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    delivered = transmit_information(
        planned,
        transmission_id="transmission-ledger-event",
        source_information_id=info.information_id,
        sender_id="npc-a",
        recipient_id="npc-b",
        mode="정확전달",
        event_id="event-send-ledger-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    tampered_events = [
        event.model_copy(update={"result": "다른 전달"}).model_dump()
        if event.event_id == "event-send-ledger-event" else event.model_dump()
        for event in delivered.events
    ]

    with pytest.raises(ValueError, match="invalid event"):
        GameState.model_validate({
            **delivered.model_dump(),
            "events": tampered_events,
        })



def test_information_goal_planner_is_part_of_public_npc_autonomy_api():
    from app.services.npc_autonomy import __all__, generate_npc_information_goals

    assert callable(generate_npc_information_goals)
    assert "generate_npc_information_goals" in __all__



def test_npc_goal_planners_are_available_from_service_package():
    from app.services import (
        generate_npc_information_goals,
        generate_npc_opportunity_goals,
        plan_npc_goal_schedules,
    )

    assert all(callable(planner) for planner in (
        generate_npc_information_goals,
        generate_npc_opportunity_goals,
        plan_npc_goal_schedules,
    ))



def test_create_npc_goal_is_available_from_service_package():
    from app.services import create_npc_goal

    assert callable(create_npc_goal)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("npc_id", "npc-other"),
        ("action_type", "travel"),
        ("target_id", "different-target"),
        ("precondition_key", "different-condition"),
    ],
)
def test_game_state_rejects_npc_schedule_that_diverges_from_its_goal(field, value):
    state = npc_state()
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-a",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "opportunities": [opportunity.model_dump()],
        "travel_routes": [route_record().model_copy(update={"route_id": "opportunity-a"}).model_dump()],
    })
    goal = NpcGoalRecord(
        goal_id="goal-schedule-contract",
        npc_id="npc-a",
        goal_type="기연 조사",
        description="기연을 조사한다",
        priority=70,
        urgency=30,
        created_at_shijin=0,
        action_type="discover",
        target_id="opportunity-a",
        precondition_key="opportunity_open",
        source_event_id="source-event",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npc_goals": [goal.model_dump()],
    })
    planned = plan_npc_goal_schedules(state, current_shijin=0)
    schedule = planned.npc_schedules[0].model_copy(update={field: value})
    with pytest.raises(ValueError, match="invalid goal reference"):
        GameState.model_validate({
            **planned.model_dump(),
            "npc_schedules": [schedule.model_dump()],
        })


def test_completed_immediate_npc_goal_timestamp_must_match_schedule_execution():
    state = npc_state()
    opportunity = OpportunityRecord(
        opportunity_id="goal-time-opportunity",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    goal = NpcGoalRecord(
        goal_id="goal-time-check",
        npc_id="npc-a",
        goal_type="기연 발견",
        description="기연을 조사한다",
        priority=70,
        urgency=30,
        created_at_shijin=0,
        action_type="discover",
        target_id=opportunity.opportunity_id,
        precondition_key="opportunity_open",
        source_event_id="source-event",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "opportunities": [opportunity.model_dump()],
        "npc_goals": [goal.model_dump()],
    })
    scheduled = plan_npc_goal_schedules(state, current_shijin=0)
    executed = execute_npc_schedule(
        scheduled,
        schedule_id=scheduled.npc_schedules[0].schedule_id,
        current_shijin=0,
        occurred_at="0900-01-01T23:00:00",
        world_preconditions={"opportunity_open": True},
    )
    completed = executed.npc_goals[0].model_copy(update={"completed_at_shijin": 1})
    with pytest.raises(ValidationError, match="completion time must match"):
        GameState.model_validate({
            **executed.model_dump(),
            "world_tick_shijin": 1,
            "npc_goals": [completed.model_dump()],
        })


def test_completed_travel_npc_goal_timestamp_must_match_route_arrival():
    state = npc_state()
    route = route_record()
    goal = NpcGoalRecord(
        goal_id="goal-travel-time-check",
        npc_id="npc-a",
        goal_type="이동",
        description="목적지로 이동한다",
        priority=70,
        urgency=30,
        created_at_shijin=0,
        action_type="travel",
        target_id=route.route_id,
        precondition_key="travel_ready",
        source_event_id="source-event",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "travel_routes": [route.model_dump()],
        "npc_goals": [goal.model_dump()],
    })
    scheduled = plan_npc_goal_schedules(state, current_shijin=0)
    started = execute_npc_schedule(
        scheduled,
        schedule_id=scheduled.npc_schedules[0].schedule_id,
        current_shijin=0,
        occurred_at="0900-01-01T23:00:00",
        world_preconditions={"travel_ready": True},
    )
    arrived = advance_npc_travels(started, route.total_travel_time_shijin)
    tampered = arrived.npc_goals[0].model_copy(update={"completed_at_shijin": 1})
    with pytest.raises(ValidationError, match="completion time must match route arrival"):
        GameState.model_validate({
            **arrived.model_dump(),
            "npc_goals": [tampered.model_dump()],
        })


def test_npc_travels_to_publicly_known_opportunity_and_acquires_after_arrival():
    from app.domain.calendar import format_world_datetime

    opportunity = OpportunityRecord(
        opportunity_id="known-opportunity",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="known-opportunity-info",
        subject_id="known-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="기연의 위치가 공개되었다",
        known_by=["npc-a"],
    )
    state = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")

    planned_state = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
    )
    travel_goal = planned_state.npc_goals[0]
    assert travel_goal.action_type == "travel"
    assert travel_goal.target_id == "route-ab"

    scheduled_state = plan_npc_goal_schedules(planned_state, current_shijin=0)
    travel_schedule = next(
        schedule for schedule in scheduled_state.npc_schedules
        if schedule.goal_id == travel_goal.goal_id
    )
    started = execute_npc_schedule(
        scheduled_state,
        schedule_id=travel_schedule.schedule_id,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
        world_preconditions={},
    )
    assert started.npc_travels[0].status == "이동중"

    arrived = advance_npc_travels(started, 2)
    assert arrived.npcs[0].location == "place-b"
    assert next(goal for goal in arrived.npc_goals if goal.goal_id == travel_goal.goal_id).status == "완료"

    local_goal_state = generate_npc_opportunity_goals(
        arrived,
        current_shijin=2,
        occurred_at=format_world_datetime(2),
    )
    acquisition_goal = next(
        goal for goal in local_goal_state.npc_goals
        if goal.action_type == "acquire"
    )
    acquisition_scheduled = plan_npc_goal_schedules(local_goal_state, current_shijin=2)
    acquisition_schedule = next(
        schedule for schedule in acquisition_scheduled.npc_schedules
        if schedule.goal_id == acquisition_goal.goal_id
    )
    acquired = execute_npc_schedule(
        acquisition_scheduled,
        schedule_id=acquisition_schedule.schedule_id,
        current_shijin=2,
        occurred_at=format_world_datetime(2),
        world_preconditions={},
    )
    result = next(item for item in acquired.opportunities if item.opportunity_id == "known-opportunity")
    assert result.acquisition is not None
    assert result.acquisition.character_id == "npc-a"


def test_npc_private_opportunity_information_causes_travel_then_local_discovery():
    from app.domain.calendar import format_world_datetime

    opportunity = OpportunityRecord(
        opportunity_id="private-known-opportunity",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    private_info = InformationRecord(
        information_id="private-known-opportunity-info",
        subject_id="private-known-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="NPC만 아는 기연 위치",
        known_by=["npc-a"],
    )
    state = npc_state(opportunity=opportunity, info=private_info, npc_location="place-a")
    planned_state = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
    )
    assert planned_state.npc_goals[0].action_type == "travel"

    scheduled_state = plan_npc_goal_schedules(planned_state, current_shijin=0)
    schedule = next(item for item in scheduled_state.npc_schedules if item.action_type == "travel")
    started = execute_npc_schedule(
        scheduled_state,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
        world_preconditions={},
    )
    arrived = advance_npc_travels(started, 2)
    local = generate_npc_opportunity_goals(
        arrived,
        current_shijin=2,
        occurred_at=format_world_datetime(2),
    )

    assert any(goal.action_type == "discover" for goal in local.npc_goals)
    assert not any(goal.action_type == "acquire" for goal in local.npc_goals)


def test_npc_does_not_travel_if_known_opportunity_expires_before_route_arrival():
    opportunity = OpportunityRecord(
        opportunity_id="too-late-opportunity",
        location_id="place-b",
        available_from_shijin=0,
        expires_at_shijin=2,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="too-late-opportunity-info",
        subject_id="too-late-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="곧 만료되는 기연 위치",
        known_by=["npc-a"],
    )
    state = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")

    unchanged = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
    )

    assert unchanged.npc_goals == []
    assert unchanged.events == state.events


def test_npc_chains_existing_routes_to_reach_remote_known_opportunity():
    from app.domain.calendar import format_world_datetime

    route_bc = TravelRouteRecord(
        route_id="route-bc",
        origin_location_id="place-b",
        destination_location_id="place-c",
        segments=[
            TravelSegmentRecord(
                origin_location_id="place-b",
                destination_location_id="place-c",
                distance_li=Decimal("40"),
                travel_time_shijin=1,
                travel_mode="도보",
            )
        ],
    )
    opportunity = OpportunityRecord(
        opportunity_id="multi-hop-opportunity",
        location_id="place-c",
        available_from_shijin=0,
        expires_at_shijin=4,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="multi-hop-info",
        subject_id="multi-hop-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="먼 지역 기연의 위치",
        known_by=["npc-a"],
    )
    initial = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")
    state = GameState.model_validate({
        **initial.model_dump(),
        "travel_routes": [route_record().model_dump(), route_bc.model_dump()],
    })

    first_goals = generate_npc_opportunity_goals(
        state, current_shijin=0, occurred_at=format_world_datetime(0),
    )
    first_goal = first_goals.npc_goals[0]
    assert first_goal.action_type == "travel"
    assert first_goal.target_id == "route-ab"

    first_schedules = plan_npc_goal_schedules(first_goals, current_shijin=0)
    first_schedule = next(item for item in first_schedules.npc_schedules if item.goal_id == first_goal.goal_id)
    first_started = execute_npc_schedule(
        first_schedules,
        schedule_id=first_schedule.schedule_id,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
        world_preconditions={},
    )
    at_b = advance_npc_travels(first_started, 2)
    assert at_b.npcs[0].location == "place-b"

    second_goals = generate_npc_opportunity_goals(
        at_b, current_shijin=2, occurred_at=format_world_datetime(2),
    )
    second_goal = next(
        item for item in second_goals.npc_goals
        if item.action_type == "travel" and item.status == "활성"
    )
    assert second_goal.target_id == "route-bc"

    second_schedules = plan_npc_goal_schedules(second_goals, current_shijin=2)
    second_schedule = next(item for item in second_schedules.npc_schedules if item.goal_id == second_goal.goal_id)
    second_started = execute_npc_schedule(
        second_schedules,
        schedule_id=second_schedule.schedule_id,
        current_shijin=2,
        occurred_at=format_world_datetime(2),
        world_preconditions={},
    )
    at_c = advance_npc_travels(second_started, 1)
    assert at_c.npcs[0].location == "place-c"

    final_goals = generate_npc_opportunity_goals(
        at_c, current_shijin=3, occurred_at=format_world_datetime(3),
    )
    assert any(goal.action_type == "acquire" for goal in final_goals.npc_goals)


def test_canonical_world_clock_completes_multi_hop_npc_opportunity_journey():
    from app.domain.calendar import format_world_datetime

    route_bc = TravelRouteRecord(
        route_id="clock-route-bc",
        origin_location_id="place-b",
        destination_location_id="place-c",
        segments=[
            TravelSegmentRecord(
                origin_location_id="place-b",
                destination_location_id="place-c",
                distance_li=Decimal("40"),
                travel_time_shijin=1,
                travel_mode="도보",
            )
        ],
    )
    opportunity = OpportunityRecord(
        opportunity_id="clock-multi-hop-opportunity",
        location_id="place-c",
        available_from_shijin=0,
        expires_at_shijin=6,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="clock-multi-hop-info",
        subject_id="clock-multi-hop-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="먼 지역 기연의 위치",
        known_by=["npc-a"],
    )
    initial = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")
    state = GameState.model_validate({
        **initial.model_dump(),
        "travel_routes": [route_record().model_dump(), route_bc.model_dump()],
    })
    timestamps = {
        tick: format_world_datetime(tick)
        for tick in range(1, 5)
    }

    advanced = advance_world_time(
        state,
        elapsed_shijin=4,
        occurred_at_by_tick=timestamps,
        world_preconditions_by_tick={},
    )

    assert advanced.world_tick_shijin == 4
    assert advanced.npcs[0].location == "place-c"
    result = next(
        item for item in advanced.opportunities
        if item.opportunity_id == "clock-multi-hop-opportunity"
    )
    assert result.acquisition is not None
    assert result.acquisition.character_id == "npc-a"


def test_npc_opportunity_route_choice_prefers_time_then_distance_deterministically():
    from app.domain.calendar import format_world_datetime

    slow_short = TravelRouteRecord(
        route_id="route-slow-short",
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[
            TravelSegmentRecord(
                origin_location_id="place-a",
                destination_location_id="place-b",
                distance_li=Decimal("10"),
                travel_time_shijin=3,
                travel_mode="도보",
            )
        ],
    )
    fast_short = TravelRouteRecord(
        route_id="route-fast-short",
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[
            TravelSegmentRecord(
                origin_location_id="place-a",
                destination_location_id="place-b",
                distance_li=Decimal("80"),
                travel_time_shijin=2,
                travel_mode="도보",
            )
        ],
    )
    opportunity = OpportunityRecord(
        opportunity_id="route-choice-opportunity",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="route-choice-info",
        subject_id="route-choice-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="기연 위치 정보",
        known_by=["npc-a"],
    )
    initial = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")
    state = GameState.model_validate({
        **initial.model_dump(),
        "travel_routes": [
            route_record().model_dump(),
            slow_short.model_dump(),
            fast_short.model_dump(),
        ],
    })

    generated = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
    )

    assert generated.npc_goals[0].target_id == "route-fast-short"


def test_npc_does_not_invent_a_route_to_a_known_remote_opportunity():
    opportunity = OpportunityRecord(
        opportunity_id="unreachable-opportunity",
        location_id="place-c",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="unreachable-opportunity-info",
        subject_id="unreachable-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="경로가 없는 기연 위치",
        known_by=["npc-a"],
    )
    initial = npc_state(opportunity=opportunity, info=public_info, npc_location="place-a")
    state = GameState.model_validate({
        **initial.model_dump(),
        "travel_routes": [],
    })

    unchanged = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
    )

    assert unchanged.npc_goals == []
    assert unchanged.events == state.events



def test_npc_opportunity_route_choice_breaks_time_ties_by_distance_then_route_id():
    from app.domain.calendar import format_world_datetime

    routes = [
        TravelRouteRecord(
            route_id=route_id,
            origin_location_id="place-a",
            destination_location_id="place-b",
            segments=[
                TravelSegmentRecord(
                    origin_location_id="place-a",
                    destination_location_id="place-b",
                    distance_li=Decimal(distance),
                    travel_time_shijin=2,
                    travel_mode="도보",
                )
            ],
        )
        for route_id, distance in (
            ("route-z", "20"),
            ("route-m", "10"),
            ("route-a", "10"),
        )
    ]
    opportunity = OpportunityRecord(
        opportunity_id="route-tie-opportunity",
        location_id="place-b",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    public_info = InformationRecord(
        information_id="route-tie-info",
        subject_id="route-tie-opportunity",
        source_event_id="source-event",
        confidence="확인",
        visibility="공개",
        summary="기연 위치 정보",
        known_by=["npc-a"],
    )
    initial = npc_state(
        opportunity=opportunity,
        info=public_info,
        npc_location="place-a",
    )
    state = GameState.model_validate({
        **initial.model_dump(),
        "travel_routes": [route.model_dump() for route in routes],
    })

    generated = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
    )

    assert len(generated.npc_goals) == 1
    assert generated.npc_goals[0].target_id == "route-a"


def test_npc_actionability_annotation_resolves_on_supported_python_versions():
    hints = get_type_hints(_npc_is_unable_to_act)
    assert hints["npc"] is CharacterRecord
    assert hints["return"] is bool



def test_quest_linked_npc_action_is_attributed_and_completes_only_on_actor_evidence():
    from app.services.npc_autonomy import execute_npc_schedule

    opportunity = OpportunityRecord(
        opportunity_id="opportunity-quest-proof",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-a")
    quest = QuestRecord(
        quest_id="quest-npc-proof",
        objective={
            "evidence_requirements": [{
                "event_type": "기연 발견",
                "related_entity_id": "opportunity-quest-proof",
                "minimum_count": 1,
                "actor_id": "npc-a",
            }]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })
    state = create_npc_goal(
        state,
        goal_id="goal-npc-quest-proof",
        npc_id="npc-a",
        goal_type="퀘스트 목표 수행",
        description="의뢰 목표에 필요한 기연을 현장에서 발견한다",
        priority=50,
        urgency=50,
        action_type="discover",
        target_id=opportunity.opportunity_id,
        precondition_key="opportunity_open",
        source_event_id="source-event",
        current_shijin=0,
        quest_id=quest.quest_id,
    )
    state = plan_npc_goal_schedules(state, current_shijin=0)
    schedule = next(item for item in state.npc_schedules if item.goal_id == "goal-npc-quest-proof")
    assert schedule.quest_id == quest.quest_id

    updated = execute_npc_schedule(
        state,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"opportunity_open": True},
    )

    evidence_event = next(event for event in updated.events if event.event_id == schedule.event_id)
    assert evidence_event.event_type == "기연 발견"
    assert evidence_event.quest_id == quest.quest_id
    assert evidence_event.actor_id == "npc-a"
    assert updated.quest_participations[0].status == "완료"
    assert next(item for item in updated.quests if item.quest_id == quest.quest_id).status == "완료"
    assert next(item for item in updated.npc_goals if item.goal_id == "goal-npc-quest-proof").status == "완료"


def test_quest_linked_npc_action_does_not_complete_when_actor_scope_disagrees():
    from app.services.npc_autonomy import execute_npc_schedule

    opportunity = OpportunityRecord(
        opportunity_id="opportunity-quest-wrong-actor",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-a")
    quest = QuestRecord(
        quest_id="quest-npc-wrong-actor",
        objective={
            "evidence_requirements": [{
                "event_type": "기연 발견",
                "related_entity_id": opportunity.opportunity_id,
                "minimum_count": 1,
                "actor_id": "another-npc",
            }]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })
    state = create_npc_goal(
        state,
        goal_id="goal-npc-wrong-actor",
        npc_id="npc-a",
        goal_type="퀘스트 목표 수행",
        description="의뢰 목표 수행 시도",
        priority=50,
        urgency=50,
        action_type="discover",
        target_id=opportunity.opportunity_id,
        precondition_key="opportunity_open",
        source_event_id="source-event",
        current_shijin=0,
        quest_id=quest.quest_id,
    )
    state = plan_npc_goal_schedules(state, current_shijin=0)
    schedule = next(item for item in state.npc_schedules if item.goal_id == "goal-npc-wrong-actor")

    updated = execute_npc_schedule(
        state,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"opportunity_open": True},
    )

    evidence_event = next(event for event in updated.events if event.event_id == schedule.event_id)
    assert evidence_event.quest_id == quest.quest_id
    assert evidence_event.actor_id == "npc-a"
    assert updated.quest_participations[0].status == "수락"
    assert next(item for item in updated.quests if item.quest_id == quest.quest_id).status == "진행중"



def test_npc_opportunity_planner_auto_links_unambiguous_active_quest_objective():
    from app.services.npc_autonomy import (
        execute_npc_schedule,
        generate_npc_opportunity_goals,
    )

    opportunity = OpportunityRecord(
        opportunity_id="opportunity-auto-quest",
        location_id="place-a",
        available_from_shijin=0,
        precondition_key="opportunity_open",
    )
    state = npc_state(opportunity=opportunity, npc_location="place-a")
    quest = QuestRecord(
        quest_id="quest-auto-opportunity",
        objective={
            "evidence_requirements": [{
                "event_type": "기연 발견",
                "related_entity_id": opportunity.opportunity_id,
                "minimum_count": 1,
                "result_equals": "발견",
                "actor_id": "npc-a",
            }]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })

    planned = generate_npc_opportunity_goals(
        state,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
    )
    goal = next(
        item for item in planned.npc_goals
        if item.npc_id == "npc-a"
        and item.action_type == "discover"
        and item.target_id == opportunity.opportunity_id
    )
    assert goal.quest_id == quest.quest_id

    scheduled = plan_npc_goal_schedules(planned, current_shijin=0)
    schedule = next(item for item in scheduled.npc_schedules if item.goal_id == goal.goal_id)
    assert schedule.quest_id == quest.quest_id
    completed = execute_npc_schedule(
        scheduled,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"opportunity_open": True},
    )

    evidence = next(event for event in completed.events if event.event_id == schedule.event_id)
    assert evidence.quest_id == quest.quest_id
    assert evidence.actor_id == "npc-a"
    assert evidence.impact["quest_contribution_units"] == {"investigation": 1}
    assert completed.quest_participations[0].status == "완료"
    assert completed.quest_participations[0].contribution["investigation"] == 100
    assert completed.quests[0].status == "완료"



def test_npc_travel_goal_matches_only_exact_unambiguous_structured_quest_target():
    from app.services.npc_autonomy import _matching_npc_opportunity_quest_id

    state = npc_state()
    quest = QuestRecord(
        quest_id="quest-route-evidence",
        objective={
            "evidence_requirements": [{
                "event_type": "NPC 이동 시작",
                "related_entity_id": "route-place-a-place-b",
                "minimum_count": 1,
                "result_equals": "이동중",
                "actor_id": "npc-a",
            }]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })

    assert _matching_npc_opportunity_quest_id(
        state,
        npc_id="npc-a",
        related_entity_ids={"opportunity-1", "route-place-a-place-b"},
        action_type="travel",
    ) == quest.quest_id
    assert _matching_npc_opportunity_quest_id(
        state,
        npc_id="npc-a",
        related_entity_ids={"opportunity-1"},
        action_type="travel",
    ) is None

    second_quest = quest.model_copy(update={"quest_id": "quest-route-evidence-2"})
    second_participation = participation.model_copy(update={"quest_id": second_quest.quest_id})
    ambiguous = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest, second_quest],
        "quest_participations": [participation, second_participation],
    })
    assert _matching_npc_opportunity_quest_id(
        ambiguous,
        npc_id="npc-a",
        related_entity_ids={"opportunity-1", "route-place-a-place-b"},
        action_type="travel",
    ) is None

def test_npc_marriage_goal_matches_only_exact_actor_scoped_quest_evidence():
    from app.services.npc_autonomy import _matching_npc_opportunity_quest_id

    state = npc_state()
    quest = QuestRecord(
        quest_id="quest-marriage-proof",
        objective={
            "evidence_requirements": [{
                "event_type": "혼인",
                "related_entity_id": "npc-b",
                "minimum_count": 1,
                "result_equals": "혼인 성립",
                "actor_id": "npc-a",
            }]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })

    assert _matching_npc_opportunity_quest_id(
        state, npc_id="npc-a", related_entity_ids={"npc-b"}, action_type="marry"
    ) == quest.quest_id
    assert _matching_npc_opportunity_quest_id(
        state, npc_id="npc-a", related_entity_ids={"npc-c"}, action_type="marry"
    ) is None

    wrong_result = quest.model_copy(update={
        "objective": {
            "evidence_requirements": [{
                "event_type": "혼인",
                "related_entity_id": "npc-b",
                "minimum_count": 1,
                "result_equals": "이혼",
                "actor_id": "npc-a",
            }]
        }
    })
    mismatched = GameState.model_validate({**state.model_dump(), "quests": [wrong_result]})
    assert _matching_npc_opportunity_quest_id(
        mismatched, npc_id="npc-a", related_entity_ids={"npc-b"}, action_type="marry"
    ) is None

    second_quest = quest.model_copy(update={"quest_id": "quest-marriage-proof-2"})
    second_participation = participation.model_copy(update={"quest_id": second_quest.quest_id})
    ambiguous = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest, second_quest],
        "quest_participations": [participation, second_participation],
    })
    assert _matching_npc_opportunity_quest_id(
        ambiguous, npc_id="npc-a", related_entity_ids={"npc-b"}, action_type="marry"
    ) is None

def test_quest_linked_npc_travel_completes_only_after_arrival_evidence():
    quest = QuestRecord(
        quest_id="quest-npc-arrival",
        objective={
            "evidence_requirements": [
                {
                    "event_type": "NPC 이동 시작",
                    "related_entity_id": "route-ab",
                    "minimum_count": 1,
                    "result_equals": "이동중",
                    "actor_id": "npc-a",
                },
                {
                    "event_type": "NPC 이동 도착",
                    "related_entity_id": "route-ab",
                    "minimum_count": 1,
                    "result_equals": "도착",
                    "actor_id": "npc-a",
                },
            ]
        },
        status="진행중",
        acceptance_mode="협력",
    )
    participation = QuestParticipationRecord(
        quest_id=quest.quest_id,
        character_id="npc-a",
        accepted_at_shijin=0,
        status="수락",
    )
    state = npc_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [quest],
        "quest_participations": [participation],
    })
    goal = NpcGoalRecord(
        goal_id="goal-npc-arrival",
        npc_id="npc-a",
        goal_type="퀘스트 이동",
        description="정본 경로로 목적지에 도착한다",
        priority=70,
        urgency=70,
        created_at_shijin=0,
        action_type="travel",
        target_id="route-ab",
        quest_id=quest.quest_id,
        precondition_key="npc_ready",
        source_event_id="source-event",
    )
    state = GameState.model_validate({**state.model_dump(), "npc_goals": [goal]})
    planned = plan_npc_goal_schedules(state, current_shijin=0)
    schedule = planned.npc_schedules[0]
    started = execute_npc_schedule(
        planned,
        schedule_id=schedule.schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"npc_ready": True},
    )
    assert started.quest_participations[0].status == "수락"
    assert started.quests[0].status == "진행중"

    arrived = advance_world_time_on_canonical_calendar(
        started,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    arrival = next(event for event in arrived.events if event.event_type == "NPC 이동 도착")
    assert arrival.quest_id == quest.quest_id
    assert arrival.actor_id == "npc-a"
    assert "route-ab" in arrival.related_entities
    assert arrival.result == "도착"
    assert arrived.quest_participations[0].status == "완료"
    assert next(item for item in arrived.quests if item.quest_id == quest.quest_id).status == "완료"



def npc_hostility_state(*, hostility=85, grudge=10, location_a="inn", location_b="inn",
                        source_event=True, visibility="공개"):
    stats = {"STR": 20, "AGI": 20, "STA": 20, "DUR": 20, "SENSE": 20}
    first = CharacterRecord(
        character_id="npc-a", name="NPC A", realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=50, max_mp=50, core_stats=stats,
        location=location_a,
    )
    second = CharacterRecord(
        character_id="npc-b", name="NPC B", realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=50, max_mp=50, core_stats=stats,
        location=location_b,
    )
    events = []
    cause_id = "relationship-source"
    if source_event:
        events.append(EventRecord(
            event_id=cause_id,
            occurred_at="서기 900년 1월 1일 자시",
            location="inn",
            cause="NPC 간 관계 악화",
            related_entities=["npc-a", "npc-b"],
            event_type="관계 변화",
            result="적대 심화",
            information_visibility=visibility,
        ))
    relationship = RelationshipRecord(
        subject_id="npc-a",
        target_id="npc-b",
        hostility=hostility,
        grudge=grudge,
        cause_event_id=cause_id if source_event else None,
    )
    return GameState(
        npcs=[first, second],
        relationships=[relationship],
        events=events,
        world_tick_shijin=5,
    )


def test_event_backed_high_npc_hostility_starts_npc_only_combat():
    state = npc_hostility_state(hostility=80)
    updated = generate_npc_hostility_encounters(
        state, current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert len(updated.combat_encounters) == 1
    encounter = updated.combat_encounters[0]
    assert encounter.participant_ids == ["npc-a", "npc-b"]
    assert encounter.side_by_participant == {"npc-a": "공격측", "npc-b": "방어측"}
    start_event = next(event for event in updated.events if event.event_id.endswith(":start"))
    assert start_event.conditions["autonomous_hostility"]["relationship_event_id"] == "relationship-source"
    assert start_event.conditions["autonomous_hostility"]["hostility_threshold"] == 80


def test_npc_hostility_requires_threshold_and_public_linked_relationship_evidence():
    below = generate_npc_hostility_encounters(
        npc_hostility_state(hostility=79, grudge=89),
        current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert below.combat_encounters == []

    private = generate_npc_hostility_encounters(
        npc_hostility_state(visibility="비공개"),
        current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert private.combat_encounters == []

    missing = generate_npc_hostility_encounters(
        npc_hostility_state(source_event=False),
        current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert missing.combat_encounters == []


def test_npc_hostility_does_not_start_combat_for_separated_or_incapacitated_npcs():
    separated = generate_npc_hostility_encounters(
        npc_hostility_state(location_b="other-place"),
        current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert separated.combat_encounters == []

    state = npc_hostility_state()
    npc = state.npcs[0].model_copy(update={"hp": 0})
    incapacitated = state.model_copy(update={"npcs": [npc, state.npcs[1]]})
    updated = generate_npc_hostility_encounters(
        incapacitated, current_shijin=5, occurred_at="서기 900년 1월 1일 축시",
    )
    assert updated.combat_encounters == []



def test_world_clock_starts_event_backed_npc_hostility_encounter():
    state = npc_hostility_state(hostility=90)
    updated = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={6: "서기 900년 1월 1일 축시"},
        world_preconditions_by_tick={},
    )
    assert updated.world_tick_shijin == 6
    assert len(updated.combat_encounters) == 1
    assert updated.combat_encounters[0].status == "진행중"



@pytest.mark.parametrize(("hostility", "grudge"), [(True, 0), (101, 0), ("100", 0), (0, -1)])
def test_npc_hostility_ignores_invalid_relationship_axis_values(hostility, grudge):
    updated = generate_npc_hostility_encounters(
        npc_hostility_state(hostility=hostility, grudge=grudge),
        current_shijin=5,
        occurred_at="서기 900년 1월 1일 축시",
    )
    assert updated.combat_encounters == []



def test_canonical_faction_information_network_relays_private_knowledge_only_within_faction():
    sender = CharacterRecord(
        character_id="network-sender", name="정보 전달자",
        faction={"faction_id": "beggars_guild"}, location="place-a", hp=100,
    )
    colleague = CharacterRecord(
        character_id="network-colleague", name="동료",
        faction={"faction_id": "beggars_guild"}, location="place-a", hp=100,
    )
    outsider = CharacterRecord(
        character_id="other-faction", name="외부 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="private-network-source",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["secret-subject"],
        event_type="비밀 정보",
        information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="private-network-info",
        subject_id="secret-subject",
        source_event_id=source_event.event_id,
        confidence="확인",
        visibility="비공개",
        summary="비공개 원천 정보",
        known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, colleague, outsider],
        events=[source_event],
        information=[info],
        world_tick_shijin=4,
    )

    planned = generate_npc_faction_information_plans(
        state, current_shijin=4, occurred_at="서기 900년 1월 1일 축시",
    )
    assert len(planned.information_transmission_plans) == 1
    plan = planned.information_transmission_plans[0]
    assert plan.sender_id == sender.character_id
    assert plan.recipient_id == colleague.character_id
    assert plan.mode == "정확전달"
    assert "private-network-info" not in plan.plan_id
    assert planned.information[0].visibility == "비공개"
    plan_event = next(event for event in planned.events if event.event_id == plan.plan_event_id)
    assert plan_event.information_visibility == "공개"
    assert info.information_id not in plan_event.related_entities

    repeated = generate_npc_faction_information_plans(
        planned, current_shijin=4, occurred_at="서기 900년 1월 1일 축시",
    )
    assert len(repeated.information_transmission_plans) == 1


def test_faction_information_network_requires_same_location_and_known_source():
    sender = CharacterRecord(
        character_id="network-sender", name="정보 전달자",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-a", hp=100,
    )
    remote = CharacterRecord(
        character_id="network-remote", name="원격 동료",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-b", hp=100,
    )
    event = EventRecord(
        event_id="network-public-source", occurred_at="시각",
        event_type="정보 원천", information_visibility="공개",
    )
    info = InformationRecord(
        information_id="network-public-info", subject_id="subject",
        source_event_id=event.event_id, confidence="확인", visibility="공개",
        summary="공개 정보", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, remote], events=[event], information=[info], world_tick_shijin=2,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=2, occurred_at="시각",
    )
    assert updated.information_transmission_plans == []


def test_non_network_faction_does_not_autonomously_relay_information():
    sender = CharacterRecord(
        character_id="sender", name="일반 문파 인물",
        faction={"faction_id": "shaolin"}, location="place-a", hp=100,
    )
    colleague = CharacterRecord(
        character_id="colleague", name="동문",
        faction={"faction_id": "shaolin"}, location="place-a", hp=100,
    )
    event = EventRecord(
        event_id="shaolin-source", occurred_at="시각",
        event_type="정보 원천", information_visibility="공개",
    )
    info = InformationRecord(
        information_id="shaolin-info", subject_id="subject",
        source_event_id=event.event_id, confidence="확인", visibility="공개",
        summary="일반 공개 정보", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, colleague], events=[event], information=[info], world_tick_shijin=1,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=1, occurred_at="시각",
    )
    assert updated.information_transmission_plans == []



def test_world_clock_executes_private_faction_network_relay_without_publicizing_it():
    sender = CharacterRecord(
        character_id="network-sender", name="정보 전달자",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="network-recipient", name="동료",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="network-private-source", occurred_at="서기 900년 1월 1일 자시",
        related_entities=["network-secret"], event_type="비밀 정보",
        information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="network-private-info", subject_id="network-secret",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="조직 내부 비밀", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient], events=[source_event], information=[info],
        world_tick_shijin=0,
    )
    advanced = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={1: "서기 900년 1월 1일 축시"},
        world_preconditions_by_tick={},
    )
    delivered = next(
        item for item in advanced.information_transmissions
        if item.source_information_id == info.information_id
    )
    assert delivered.mode == "정확전달"
    assert delivered.recipient_id == recipient.character_id
    updated_info = next(item for item in advanced.information if item.information_id == info.information_id)
    assert updated_info.visibility == "비공개"
    assert recipient.character_id in updated_info.known_by
    assert all(
        event.information_visibility == "공개"
        and info.information_id not in event.related_entities
        for event in advanced.events
        if event.event_id in {
            advanced.information_transmissions[0].event_id,
            advanced.information_transmission_plans[0].plan_event_id,
        }
    )
    execution_marker = next(event for event in advanced.events if event.event_type == "NPC 정보 전달 실행")
    assert info.information_id not in execution_marker.related_entities
    assert any(
        event.event_type == "NPC 정보 전달 실행"
        and event.actor_id == sender.character_id
        for event in advanced.events
    )



def test_remote_faction_information_network_uses_physical_message_route():
    sender = CharacterRecord(
        character_id="remote-network-sender", name="서신 발신자",
        faction={"faction_id": "kunlun"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="remote-network-recipient", name="서신 수신자",
        faction={"faction_id": "kunlun"}, location="place-b", hp=100,
    )
    source_event = EventRecord(
        event_id="remote-network-source", occurred_at="서기 900년 1월 1일 자시",
        related_entities=["remote-secret"], event_type="비밀 정보",
        information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="remote-network-info", subject_id="remote-secret",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="원격 전달할 내부 정보",
        known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient], events=[source_event], information=[info],
        travel_routes=[route_record()], world_tick_shijin=0,
    )
    sent = advance_world_time(
        state, elapsed_shijin=1,
        occurred_at_by_tick={1: "서기 900년 1월 1일 축시"},
        world_preconditions_by_tick={},
    )
    assert len(sent.npc_messages) == 1
    assert sent.npc_messages[0].sent is True
    assert sent.npc_messages[0].route_id == "route-ab"
    assert recipient.character_id not in sent.information[0].known_by

    arrived = advance_world_time(
        sent, elapsed_shijin=2,
        occurred_at_by_tick={
            2: "서기 900년 1월 1일 인시",
            3: "서기 900년 1월 1일 묘시",
        },
        world_preconditions_by_tick={},
    )
    assert recipient.character_id in arrived.information[0].known_by
    assert arrived.information[0].visibility == "비공개"
    assert arrived.npc_messages[0].delivered_at_shijin == 3



def test_network_npc_circulates_public_information_as_rumor_to_hostile_rival():
    sender = CharacterRecord(
        character_id="rumor-sender", name="정보 조직원",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="rumor-recipient", name="적대 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="rumor-source-event", occurred_at="서기 900년 1월 1일 자시",
        related_entities=["public-subject"], event_type="공개 정보",
        information_visibility="공개",
    )
    relation_event = EventRecord(
        event_id="rumor-hostility-event", occurred_at="서기 900년 1월 1일 자시",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화", information_visibility="공개",
    )
    info = InformationRecord(
        information_id="rumor-source-info", subject_id="public-subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="공개", summary="공개적으로 확인된 사건", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=80, grudge=0, cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event],
        information=[info], world_tick_shijin=0,
    )
    planned = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    assert len(planned.information_transmission_plans) == 1
    plan = planned.information_transmission_plans[0]
    assert plan.mode == "소문"
    assert plan.recipient_belief == "의심"
    assert plan.transmitted_summary == "소문에 따르면, 공개적으로 확인된 사건"
    assert info.information_id not in plan.plan_id

    with_goals = generate_npc_information_goals(planned, current_shijin=0)
    scheduled = plan_npc_goal_schedules(with_goals, current_shijin=0)
    result = execute_npc_schedule(
        scheduled,
        schedule_id=scheduled.npc_schedules[0].schedule_id,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    transmission = result.information_transmissions[0]
    rumor = next(item for item in result.information if item.information_id == transmission.resulting_information_id)
    assert transmission.mode == "소문"
    assert transmission.recipient_belief == "의심"
    assert rumor.confidence == "소문"
    assert rumor.visibility == "공개"
    assert recipient.character_id in rumor.known_by
    assert recipient.character_id not in next(
        item for item in result.information if item.information_id == info.information_id
    ).known_by


@pytest.mark.parametrize(("visibility", "hostility"), [("비공개", 100), ("공개", 79)])
def test_network_rumor_propagation_requires_public_source_and_high_hostility(visibility, hostility):
    sender = CharacterRecord(
        character_id="rumor-sender", name="정보 조직원",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="rumor-recipient", name="다른 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="rumor-source-event", occurred_at="시각",
        event_type="정보 원천", information_visibility=visibility,
    )
    relation_event = EventRecord(
        event_id="rumor-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화",
    )
    info = InformationRecord(
        information_id="rumor-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility=visibility, summary="정보", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=hostility, grudge=0, cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    assert updated.information_transmission_plans == []



@pytest.mark.parametrize(("hostility", "grudge"), [(True, 0), (101, 0), (0, -1), ("100", 0)])
def test_network_rumor_propagation_ignores_invalid_relationship_values(hostility, grudge):
    sender = CharacterRecord(
        character_id="rumor-sender", name="정보 조직원",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="rumor-recipient", name="다른 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="rumor-source-event", occurred_at="시각",
        event_type="정보 원천", information_visibility="공개",
    )
    relation_event = EventRecord(
        event_id="rumor-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화",
    )
    info = InformationRecord(
        information_id="rumor-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="공개", summary="정보", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=hostility, grudge=grudge, cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    assert updated.information_transmission_plans == []



def test_information_network_collects_witnessed_public_event_and_can_propagate_rumor():
    sender = CharacterRecord(
        character_id="observer-network", name="정보망 목격자",
        faction={"faction_id": "beggars_guild"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="rival-network-target", name="적대 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    witnessed = EventRecord(
        event_id="witnessed-public-event", occurred_at="서기 900년 1월 1일 자시",
        related_entities=["subject-witnessed"], witnesses=[sender.character_id],
        event_type="공개 사건", result="장안 시장에서 공개 회합이 열렸다",
        information_visibility="공개", information_confidence="확인",
    )
    relation_event = EventRecord(
        event_id="witnessed-rivalry-event", occurred_at="서기 900년 1월 1일 자시",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화", information_visibility="공개",
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=85, grudge=0, cause_event_id=relation_event.event_id,
        )],
        events=[witnessed, relation_event],
        world_tick_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    observed = next(
        item for item in updated.information
        if item.source_event_id == witnessed.event_id
    )
    assert observed.known_by == [sender.character_id]
    assert observed.visibility == "공개"
    assert observed.confidence == "확인"
    assert observed.summary == witnessed.result
    assert any(
        event.event_type == "NPC 정보 수집"
        and event.actor_id == sender.character_id
        and observed.information_id in event.related_entities
        for event in updated.events
    )
    assert len(updated.information_transmission_plans) == 1
    assert updated.information_transmission_plans[0].mode == "소문"


def test_information_network_does_not_collect_private_or_unwitnessed_events():
    observer = CharacterRecord(
        character_id="observer-network", name="정보망 목격자",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-a", hp=100,
    )
    private_event = EventRecord(
        event_id="private-unseen-event", occurred_at="시각",
        related_entities=["private-subject"], witnesses=[observer.character_id],
        event_type="비공개 사건", result="비밀 내용",
        information_visibility="비공개",
    )
    public_unwitnessed = EventRecord(
        event_id="public-unwitnessed-event", occurred_at="시각",
        related_entities=["public-subject"], event_type="공개 사건",
        result="목격하지 않은 공개 사건", information_visibility="공개",
    )
    state = GameState(npcs=[observer], events=[private_event, public_unwitnessed], world_tick_shijin=0)
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    assert updated.information == []
    assert not any(event.event_type == "NPC 정보 수집" for event in updated.events)


def test_information_network_collection_is_idempotent_and_ignores_malformed_confidence():
    observer = CharacterRecord(
        character_id="observer-network", name="정보망 목격자",
        faction={"faction_id": "seven_star_merchant"}, location="place-a", hp=100,
    )
    witnessed = EventRecord(
        event_id="malformed-confidence-event", occurred_at="시각",
        related_entities=["subject"], witnesses=[observer.character_id],
        event_type="공개 사건", result="확인한 사실",
        information_visibility="공개", information_confidence={"unknown": "shape"},
    )
    state = GameState(npcs=[observer], events=[witnessed], world_tick_shijin=0)
    first = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    second = generate_npc_faction_information_plans(
        first, current_shijin=0, occurred_at="시각",
    )
    assert len(second.information) == 1
    assert second.information[0].confidence == "확인"
    assert len([event for event in second.events if event.event_type == "NPC 정보 수집"]) == 1



def test_information_network_detects_only_recorded_private_leaks_to_other_factions():
    from app.services.information import transmit_information

    sender = CharacterRecord(
        character_id="leak-sender", name="정보망 발신자",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    observer = CharacterRecord(
        character_id="leak-observer", name="방첩 담당자",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="leak-recipient", name="외부 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="leak-private-source", occurred_at="서기 900년 1월 1일 자시",
        related_entities=["leak-subject"], event_type="비밀 정보",
        information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="leak-private-info", subject_id="leak-subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="조직 내부 비밀",
        known_by=[sender.character_id, observer.character_id],
    )
    state = GameState(
        npcs=[sender, observer, recipient], events=[source_event], information=[info],
        world_tick_shijin=0,
    )
    leaked = transmit_information(
        state,
        transmission_id="recorded-private-leak",
        source_information_id=info.information_id,
        sender_id=sender.character_id,
        recipient_id=recipient.character_id,
        mode="유출",
        event_id="recorded-private-leak-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
        resulting_information_id="recorded-private-leak-copy",
        transmitted_summary="유출된 비밀 정보",
        recipient_belief="의심",
    )
    detected = generate_npc_faction_information_plans(
        leaked, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    detection_events = [event for event in detected.events if event.event_type == "NPC 정보 유출 탐지"]
    assert len(detection_events) == 1
    detection = detection_events[0]
    assert detection.actor_id == observer.character_id
    assert detection.information_visibility == "비공개"
    assert info.information_id not in detection.related_entities
    assert recipient.character_id in detection.related_entities

    repeated = generate_npc_faction_information_plans(
        detected, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )
    assert len([event for event in repeated.events if event.event_type == "NPC 정보 유출 탐지"]) == 1


def test_information_network_does_not_detect_unrecorded_or_internal_transfers_as_leaks():
    from app.services.information import transmit_information

    sender = CharacterRecord(
        character_id="internal-sender", name="일반 문파 인물",
        faction={"faction_id": "shaolin"}, location="place-a", hp=100,
    )
    observer = CharacterRecord(
        character_id="internal-observer", name="동문",
        faction={"faction_id": "shaolin"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="internal-recipient", name="동문 수신자",
        faction={"faction_id": "shaolin"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="internal-private-source", occurred_at="시각",
        event_type="비밀 정보", information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="internal-private-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="내부 정보",
        known_by=[sender.character_id, observer.character_id],
    )
    state = GameState(
        npcs=[sender, observer, recipient], events=[source_event], information=[info],
        world_tick_shijin=0,
    )
    transmitted = transmit_information(
        state,
        transmission_id="internal-accurate-transfer",
        source_information_id=info.information_id,
        sender_id=sender.character_id,
        recipient_id=recipient.character_id,
        mode="정확전달",
        event_id="internal-accurate-transfer-event",
        occurred_at="시각",
        current_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        transmitted, current_shijin=0, occurred_at="시각",
    )
    assert not any(event.event_type == "NPC 정보 유출 탐지" for event in updated.events)



def test_hostile_network_distorts_confirmed_public_statement_only_by_omitting_contrast_clause():
    sender = CharacterRecord(
        character_id="distortion-sender", name="정보 조직원",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="distortion-recipient", name="적대 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="distortion-source-event", occurred_at="시각",
        related_entities=["subject"], event_type="공개 사건",
        information_visibility="공개",
    )
    relation_event = EventRecord(
        event_id="distortion-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화", information_visibility="공개",
    )
    source_summary = "무림맹이 산적을 토벌했다. 그러나 민간인 피해가 발생했다."
    info = InformationRecord(
        information_id="distortion-source-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="공개", summary=source_summary, known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=85, grudge=0, cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    planned = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    plan = planned.information_transmission_plans[0]
    assert plan.mode == "왜곡"
    assert plan.transmitted_summary == "무림맹이 산적을 토벌했다."
    assert info.summary == source_summary

    with_goals = generate_npc_information_goals(planned, current_shijin=0)
    scheduled = plan_npc_goal_schedules(with_goals, current_shijin=0)
    result = execute_npc_schedule(
        scheduled,
        schedule_id=scheduled.npc_schedules[0].schedule_id,
        current_shijin=0,
        occurred_at="시각",
        world_preconditions={},
    )
    transmission = result.information_transmissions[0]
    distorted = next(
        item for item in result.information
        if item.information_id == transmission.resulting_information_id
    )
    assert transmission.mode == "왜곡"
    assert distorted.confidence == "미검증"
    assert distorted.summary == "무림맹이 산적을 토벌했다."
    assert distorted.visibility == "공개"
    assert info.summary == source_summary


def test_estimated_public_information_is_rumored_not_deliberately_distorted():
    sender = CharacterRecord(
        character_id="estimated-sender", name="정보 조직원",
        faction={"faction_id": "seven_star_merchant"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="estimated-recipient", name="다른 세력 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="estimated-source-event", occurred_at="시각",
        event_type="공개 사건", information_visibility="공개",
    )
    relation_event = EventRecord(
        event_id="estimated-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화",
    )
    info = InformationRecord(
        information_id="estimated-source-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="추정",
        visibility="공개", summary="사건이 일어났지만 세부 사항은 확인되지 않았다.",
        known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            hostility=80, grudge=0, cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    assert len(updated.information_transmission_plans) == 1
    assert updated.information_transmission_plans[0].mode == "소문"



def test_network_npc_leaks_private_information_only_to_trusted_external_contact():
    sender = CharacterRecord(
        character_id="trusted-leak-sender", name="정보망 조직원",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    observer = CharacterRecord(
        character_id="trusted-leak-observer", name="방첩 동료",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="trusted-leak-recipient", name="외부 신뢰 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="trusted-leak-source-event", occurred_at="시각",
        related_entities=[sender.character_id, "secret-subject"],
        event_type="비밀 정보", actor_id=sender.character_id,
        information_visibility="비공개",
    )
    relation_event = EventRecord(
        event_id="trusted-leak-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화", information_visibility="공개",
    )
    info = InformationRecord(
        information_id="trusted-leak-source-info", subject_id="secret-subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="혈영루의 내부 비밀",
        known_by=[sender.character_id, observer.character_id],
    )
    state = GameState(
        npcs=[sender, observer, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            trust=80, wariness=20, hostility=0, grudge=0,
            cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    planned = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    leak_plan = next(plan for plan in planned.information_transmission_plans if plan.mode == "유출")
    plan_event = next(event for event in planned.events if event.event_id == leak_plan.plan_event_id)
    assert plan_event.information_visibility == "비공개"
    assert info.information_id not in plan_event.related_entities

    with_goals = generate_npc_information_goals(planned, current_shijin=0)
    scheduled = plan_npc_goal_schedules(with_goals, current_shijin=0)
    leaked = execute_npc_schedule(
        scheduled,
        schedule_id=next(item.schedule_id for item in scheduled.npc_schedules if item.goal_id == scheduled.npc_goals[0].goal_id),
        current_shijin=0,
        occurred_at="시각",
        world_preconditions={},
    )
    transmission = next(item for item in leaked.information_transmissions if item.mode == "유출")
    leaked_info = next(
        item for item in leaked.information
        if item.information_id == transmission.resulting_information_id
    )
    assert leaked_info.visibility == "비공개"
    assert leaked_info.confidence == "소문"
    assert leaked_info.summary == info.summary
    assert recipient.character_id in leaked_info.known_by
    assert recipient.character_id not in next(
        item for item in leaked.information if item.information_id == info.information_id
    ).known_by
    assert next(event for event in leaked.events if event.event_id == transmission.event_id).information_visibility == "비공개"
    assert next(
        event for event in leaked.events
        if event.event_type == "NPC 정보 전달 실행" and event.actor_id == sender.character_id
    ).information_visibility == "비공개"

    detected = generate_npc_faction_information_plans(
        leaked, current_shijin=0, occurred_at="시각",
    )
    assert any(
        event.event_type == "NPC 정보 유출 탐지"
        and event.actor_id == observer.character_id
        for event in detected.events
    )


@pytest.mark.parametrize(("trust", "wariness"), [(True, 0), (79, 20), (80, 21), (80, -1), ("90", 0)])
def test_network_npc_does_not_leak_without_valid_trust_and_low_wariness(trust, wariness):
    sender = CharacterRecord(
        character_id="leak-sender", name="정보망 조직원",
        faction={"faction_id": "hyunmyeong_cult"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="leak-recipient", name="외부 인물",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="leak-source-event", occurred_at="시각",
        related_entities=[sender.character_id, "subject"], event_type="비밀 정보",
        actor_id=sender.character_id, information_visibility="비공개",
    )
    relation_event = EventRecord(
        event_id="leak-relation-event", occurred_at="시각",
        related_entities=[sender.character_id, recipient.character_id],
        event_type="관계 변화",
    )
    info = InformationRecord(
        information_id="leak-source-info", subject_id="subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="내부 비밀", known_by=[sender.character_id],
    )
    state = GameState(
        npcs=[sender, recipient],
        relationships=[RelationshipRecord(
            subject_id=sender.character_id, target_id=recipient.character_id,
            trust=trust, wariness=wariness, hostility=0, grudge=0,
            cause_event_id=relation_event.event_id,
        )],
        events=[source_event, relation_event], information=[info], world_tick_shijin=0,
    )
    updated = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="시각",
    )
    assert not any(plan.mode == "유출" for plan in updated.information_transmission_plans)


def test_npc_training_goal_executes_with_talent_based_server_xp(monkeypatch):
    import app.services.npc_autonomy as npc_module
    from app.domain.calendar import format_world_datetime
    from app.domain.models import MartialArtRecord

    monkeypatch.setattr(npc_module.secrets, "randbelow", lambda upper: 99)
    base = npc_state()
    npc = base.npcs[0].model_copy(update={
        "talent": "수재",
        "martial_arts": [MartialArtRecord(
            martial_art_id="art-training",
            name="기초검법",
            category="검법",
            overall_mastery_stars=2,
            overall_mastery_xp=0,
            techniques=[],
        )],
    })
    source_event = EventRecord(
        event_id="npc-growth-source",
        occurred_at=format_world_datetime(4),
        related_entities=["npc-a", "art-training", "action-training"],
        event_type="NPC 성장",
        conditions={
            "combat_action_id": "action-training",
            "encounter_id": "encounter-training",
        },
        result="실전 경험 축적",
    )
    state = GameState.model_validate({
        **base.model_dump(),
        "npcs": [npc.model_dump()],
        "events": [source_event.model_dump()],
        "world_tick_shijin": 5,
    })

    generated = generate_npc_training_goals(state, current_shijin=5)
    repeated = generate_npc_training_goals(generated, current_shijin=5)
    assert len(generated.npc_goals) == 1
    assert len(repeated.npc_goals) == 1
    goal = generated.npc_goals[0]
    assert goal.action_type == "train"
    assert goal.target_id == "art-training"
    assert goal.source_event_id == "npc-growth-source"

    planned = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={6: format_world_datetime(6)},
        world_preconditions_by_tick={6: {}},
    )
    assert len(planned.npc_goals) == 1
    schedule = planned.npc_schedules[0]
    assert schedule.action_type == "train"
    assert schedule.due_at_shijin == 7
    due_state = GameState.model_validate({
        **planned.model_dump(),
        "world_tick_shijin": 7,
    })

    executed = execute_npc_schedule(
        due_state,
        schedule_id=schedule.schedule_id,
        current_shijin=7,
        occurred_at=format_world_datetime(7),
        world_preconditions={},
    )

    trained_npc = executed.npcs[0]
    assert trained_npc.martial_arts[0].overall_mastery_xp == 14
    assert executed.npc_schedules[0].status == "executed"
    assert executed.npc_goals[0].status == "완료"
    training_event = next(
        event for event in executed.events if event.event_type == "NPC 수련"
    )
    assert training_event.conditions["quality_roll"] == 100
    assert training_event.conditions["awarded_xp"] == 14


def test_npc_personality_preferences_change_existing_goal_priority():
    state = npc_state()
    npc = state.npcs[0].model_copy(update={
        "personality": {"goal_preferences": {"train": 20, "trade": -20}},
    })
    goals = [
        NpcGoalRecord(
            goal_id="goal-train", npc_id="npc-a", goal_type="실전 수련",
            description="무공 수련", priority=40, urgency=0,
            created_at_shijin=0, action_type="train", target_id="art-a",
            precondition_key="npc_can_train", source_event_id="source-event",
        ),
        NpcGoalRecord(
            goal_id="goal-trade", npc_id="npc-a", goal_type="거래",
            description="합의 거래", priority=45, urgency=0,
            created_at_shijin=0, action_type="trade", target_id="offer-a",
            precondition_key="trade_ready", source_event_id="source-event",
        ),
    ]
    state = GameState.model_validate({
        **state.model_dump(), "npcs": [npc], "npc_goals": [goal.model_dump() for goal in goals],
    })

    planned = plan_npc_goal_schedules(state, current_shijin=0)

    assert len(planned.npc_schedules) == 1
    assert planned.npc_schedules[0].goal_id == "goal-train"


def test_npc_personal_long_term_goal_bonus_ranks_only_matching_existing_goal():
    state = npc_state()
    npc = state.npcs[0].model_copy(update={
        "goals": [
            {"action_type": "travel", "target_id": "route-ab", "priority_bonus": 25},
            {"action_type": "travel", "priority_bonus": 1000},  # outside the supported range
            {"action_type": "train", "priority_bonus": True},   # bool is not an integer score
            {"action_type": "train", "priority_bonus": 30, "status": []},  # malformed status is ignored
        ],
    })
    goals = [
        NpcGoalRecord(
            goal_id="goal-train", npc_id="npc-a", goal_type="실전 수련",
            description="무공 수련", priority=45, urgency=0,
            created_at_shijin=0, action_type="train", target_id="art-a",
            precondition_key="npc_can_train", source_event_id="source-event",
        ),
        NpcGoalRecord(
            goal_id="goal-travel", npc_id="npc-a", goal_type="원정",
            description="정본 경로 이동", priority=40, urgency=0,
            created_at_shijin=0, action_type="travel", target_id="route-ab",
            precondition_key="npc_ready", source_event_id="source-event",
        ),
    ]
    state = GameState.model_validate({
        **state.model_dump(), "npcs": [npc], "npc_goals": [goal.model_dump() for goal in goals],
    })

    planned = plan_npc_goal_schedules(state, current_shijin=0)

    assert len(planned.npc_schedules) == 1
    assert planned.npc_schedules[0].goal_id == "goal-travel"


def test_npc_goal_scoring_ignores_unstructured_or_out_of_range_personality_data():
    state = npc_state()
    npc = state.npcs[0].model_copy(update={
        "personality": {"goal_preferences": {"train": 999, "trade": True}},
        "goals": ["임의의 문자열", {"goal_type": "실전 수련", "priority_bonus": -999}],
    })
    goal = NpcGoalRecord(
        goal_id="goal-train", npc_id="npc-a", goal_type="실전 수련",
        description="무공 수련", priority=40, urgency=5,
        created_at_shijin=0, action_type="train", target_id="art-a",
        precondition_key="npc_can_train", source_event_id="source-event",
    )

    assert _npc_goal_score(goal, 0, npc) == 85


def _npc_quest_evidence_state(*, actor_id="npc-a", include_player_participation=False, deadline=None):
    npc = CharacterRecord(character_id="npc-a", name="NPC A", location="place-a", hp=100)
    player = CharacterRecord(character_id="player", name="주인공", location="place-a", hp=100)
    quest = QuestRecord(
        quest_id="quest-auto",
        acceptance_mode="협력",
        objective={
            "evidence_requirements": [{
                "event_type": "조사 완료",
                "related_entity_id": "target-a",
                "minimum_count": 1,
            }],
        },
        deadline=deadline,
        status="진행중",
    )
    participation = QuestParticipationRecord(
        quest_id="quest-auto",
        character_id="npc-a",
        accepted_at_shijin=0,
        status="진행중",
    )
    participations = [participation]
    if include_player_participation:
        participations.append(QuestParticipationRecord(
            quest_id="quest-auto",
            character_id="player",
            accepted_at_shijin=0,
            status="진행중",
        ))
    event = EventRecord(
        event_id="quest-evidence-event",
        occurred_at="서기 900년 1월 2일 축시",
        related_entities=["quest-auto", actor_id, "target-a"],
        event_type="조사 완료",
        quest_id="quest-auto",
        actor_id=actor_id,
        result="조사 완료",
        information_visibility="공개",
        information_confidence="확인",
    )
    return GameState(
        player=player,
        npcs=[npc],
        quests=[quest],
        quest_participations=participations,
        events=[event],
        world_tick_shijin=1,
    )


def test_world_clock_auto_completes_npc_quest_from_actor_scoped_evidence():
    state = _npc_quest_evidence_state()
    completed = complete_npc_quests_from_evidence(
        state,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )

    assert completed.quest_participations[0].status == "완료"
    assert completed.quests[0].status == "완료"
    results = [event for event in completed.events if event.event_type == "퀘스트 결과"]
    assert len(results) == 1
    assert results[0].quest_id == "quest-auto"
    assert results[0].actor_id is None
    assert "npc-a" in results[0].related_entities

    repeated = complete_npc_quests_from_evidence(
        completed,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )
    assert len([event for event in repeated.events if event.event_type == "퀘스트 결과"]) == 1


def test_npc_quest_completion_does_not_complete_player_participation():
    state = _npc_quest_evidence_state(include_player_participation=True)
    completed = complete_npc_quests_from_evidence(
        state,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )

    statuses = {item.character_id: item.status for item in completed.quest_participations}
    assert statuses == {"npc-a": "완료", "player": "진행중"}
    assert completed.quests[0].status == "진행중"
    assert not any(event.event_type == "퀘스트 결과" for event in completed.events)


def test_npc_quest_completion_rejects_evidence_from_another_actor():
    state = _npc_quest_evidence_state(actor_id="player")
    unchanged = complete_npc_quests_from_evidence(
        state,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )

    assert unchanged.quest_participations[0].status == "진행중"
    assert unchanged.quests[0].status == "진행중"
    assert unchanged.events == state.events


def test_npc_quest_completion_does_not_accept_evidence_at_expired_deadline():
    state = _npc_quest_evidence_state(deadline=1)
    unchanged = complete_npc_quests_from_evidence(
        state,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )

    assert unchanged.quest_participations[0].status == "진행중"
    assert unchanged.quests[0].status == "진행중"
    assert unchanged.events == state.events


def test_npc_quest_completion_pass_does_not_finalize_player_only_quests():
    state = _npc_quest_evidence_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [],
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-auto",
            character_id="player",
            accepted_at_shijin=0,
            status="완료",
        )],
    })
    unchanged = complete_npc_quests_from_evidence(
        state,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
    )

    assert unchanged.quests[0].status == "진행중"
    assert not any(event.event_type == "퀘스트 결과" for event in unchanged.events)


def test_overdue_unsent_npc_message_gets_goal_when_sender_becomes_available():
    """A busy sender must not permanently strand a message after its planned tick."""
    info = InformationRecord(
        information_id="info-overdue-message",
        subject_id="subject-overdue-message",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달 대기 중인 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-overdue",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=[info.information_id],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=False,
    )
    base = npc_state(info=info, message=message)
    state = GameState.model_validate({
        **base.model_dump(),
        "world_tick_shijin": 1,
    })

    generated = generate_npc_message_goals(state, current_shijin=1)
    repeated = generate_npc_message_goals(generated, current_shijin=1)

    assert len(generated.npc_goals) == 1
    assert generated.npc_goals[0].action_type == "send_message"
    assert generated.npc_goals[0].target_id == message.message_id
    assert generated.npc_goals[0].due_at_shijin == 1
    assert repeated.npc_goals == generated.npc_goals

def test_overdue_npc_message_dispatch_resets_physical_route_timeline():
    """A delayed dispatch starts its route at the actual execution tick."""
    info = InformationRecord(
        information_id="info-overdue-dispatch",
        subject_id="subject-overdue-dispatch",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="늦게 발송되는 정보",
        known_by=["npc-a"],
    )
    message = NpcMessageRecord(
        message_id="message-overdue-dispatch",
        sender_id="npc-a",
        recipient_id="player",
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        information_ids=[info.information_id],
        sent_at_shijin=0,
        arrival_at_shijin=2,
        sent=False,
    )
    base = npc_state(info=info, message=message)
    state = GameState.model_validate({
        **base.model_dump(),
        "world_tick_shijin": 1,
    })

    generated = generate_npc_message_goals(state, current_shijin=1)
    planned = plan_npc_goal_schedules(generated, current_shijin=1)
    schedule = next(item for item in planned.npc_schedules if item.target_id == message.message_id)
    route = next(item for item in planned.travel_routes if item.route_id == message.route_id)
    executed = execute_npc_schedule(
        planned,
        schedule_id=schedule.schedule_id,
        current_shijin=1,
        occurred_at="서기 900년 1월 2일 축시",
        world_preconditions={"message_ready": True},
    )

    dispatched = next(item for item in executed.npc_messages if item.message_id == message.message_id)
    assert dispatched.sent is True
    assert dispatched.sent_at_shijin == 1
    assert dispatched.arrival_at_shijin == 1 + route.total_travel_time_shijin
    assert executed.npc_schedules[0].status == "executed"

def test_pending_npc_information_schedule_waits_until_recipient_returns_to_sender_location():
    info = InformationRecord(
        information_id="info-recipient-away",
        subject_id="subject-recipient-away",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="전달 대기 정보",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-recipient-away",
        transmission_id="trans-recipient-away",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id=info.information_id,
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id="event-plan-recipient-away",
        transmission_event_id="event-send-recipient-away",
    )
    plan_event = EventRecord(
        event_id=plan.plan_event_id,
        occurred_at="서기 900년 1월 1일 자시",
        location="place-a",
        related_entities=[plan.plan_id, "npc-a", "player"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    state = npc_state(info=info, npc_location="place-a", player_location="place-a")
    state = GameState.model_validate({
        **state.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "events": [*state.events, plan_event.model_dump()],
    })
    generated = generate_npc_information_goals(state, current_shijin=0)
    planned = plan_npc_goal_schedules(generated, current_shijin=0)
    schedule = next(item for item in planned.npc_schedules if item.action_type == "share_information")
    recipient_departed = GameState.model_validate({
        **planned.model_dump(),
        "player": planned.player.model_copy(update={"location": "place-b"}).model_dump(),
    })

    deferred = run_due_npc_schedules(
        recipient_departed,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert deferred.information_transmissions == []
    assert next(item for item in deferred.information_transmission_plans if item.plan_id == plan.plan_id).status == "대기"
    assert next(item for item in deferred.npc_schedules if item.schedule_id == schedule.schedule_id).status == "pending"

    recipient_returned = GameState.model_validate({
        **deferred.model_dump(),
        "player": deferred.player.model_copy(update={"location": "place-a"}).model_dump(),
    })
    delivered = run_due_npc_schedules(
        recipient_returned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert len(delivered.information_transmissions) == 1
    assert next(item for item in delivered.information_transmission_plans if item.plan_id == plan.plan_id).status == "전달"
    assert next(item for item in delivered.npc_schedules if item.schedule_id == schedule.schedule_id).status == "executed"



@pytest.mark.parametrize("condition", ["incapacitated", "fighting"])
def test_pending_npc_information_schedule_waits_while_player_recipient_cannot_act(condition):
    from app.domain.models import CombatEncounterRecord
    from app.services.npc_autonomy import generate_npc_information_goals, plan_npc_goal_schedules, run_due_npc_schedules

    info = InformationRecord(
        information_id=f"info-player-unavailable-{condition}",
        subject_id=f"subject-player-unavailable-{condition}",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="행동 불능 수신자에게 전달하지 않을 정보",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id=f"plan-player-unavailable-{condition}",
        transmission_id=f"trans-player-unavailable-{condition}",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id=info.information_id,
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id=f"event-plan-player-unavailable-{condition}",
        transmission_event_id=f"event-send-player-unavailable-{condition}",
    )
    plan_event = EventRecord(
        event_id=plan.plan_event_id,
        occurred_at="서기 900년 1월 1일 자시",
        location="place-a",
        related_entities=[plan.plan_id, "npc-a", "player"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    base = npc_state(info=info, npc_location="place-a", player_location="place-a")
    data = {
        **base.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "events": [*base.events, plan_event.model_dump()],
    }
    if condition == "incapacitated":
        data["player"] = base.player.model_copy(update={"injuries": [{
            "injury_id": "player-incapacitating",
            "name": "행동 불능 부상",
            "severity": "중증",
            "incapacitated": True,
        }]}).model_dump()
    else:
        stats = {"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40}
        player = base.player.model_copy(update={
            "realm": "삼류", "realm_stage": "초입",
            "hp": 100, "max_hp": 100, "mp": 100, "max_mp": 100,
            "core_stats": stats,
        })
        opponent = player.model_copy(update={"character_id": "opponent", "name": "상대"})
        data["player"] = player.model_dump()
        data["npcs"] = [base.npcs[0].model_dump(), opponent.model_dump()]
        data["combat_encounters"] = [CombatEncounterRecord(
            encounter_id="player-unavailable-combat",
            participant_ids=["player", "opponent"],
            turn_order=["player", "opponent"],
            ap_per_round={"player": 2, "opponent": 2},
            ap_remaining={"player": 2, "opponent": 2},
            current_actor_id="player",
            location_id="place-a",
            started_at_shijin=0,
            status="진행중",
        ).model_dump()]
    state = GameState.model_validate(data)
    planned = plan_npc_goal_schedules(
        generate_npc_information_goals(state, current_shijin=0),
        current_shijin=0,
    )
    schedule = next(item for item in planned.npc_schedules if item.action_type == "share_information")

    deferred = run_due_npc_schedules(
        planned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={"information_ready": True},
    )

    assert deferred.information_transmissions == []
    assert next(item for item in deferred.information_transmission_plans if item.plan_id == plan.plan_id).status == "대기"
    assert next(item for item in deferred.npc_schedules if item.schedule_id == schedule.schedule_id).status == "pending"


def test_pending_npc_information_schedule_waits_while_player_recipient_is_traveling():
    from decimal import Decimal
    from app.domain.npc_models import PlayerTravelRecord, TravelSegmentRecord
    from app.services.npc_autonomy import generate_npc_information_goals, plan_npc_goal_schedules, run_due_npc_schedules

    info = InformationRecord(
        information_id="info-player-in-transit",
        subject_id="subject-player-in-transit",
        source_event_id="source-event",
        confidence="확인",
        visibility="비공개",
        summary="이동 중 수신자에게 전달하지 않을 정보",
        known_by=["npc-a"],
    )
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-player-in-transit",
        transmission_id="trans-player-in-transit",
        sender_id="npc-a",
        recipient_id="player",
        source_information_id=info.information_id,
        mode="정확전달",
        created_at_shijin=0,
        plan_event_id="event-plan-player-in-transit",
        transmission_event_id="event-send-player-in-transit",
    )
    plan_event = EventRecord(
        event_id=plan.plan_event_id,
        occurred_at="서기 900년 1월 1일 자시",
        location="place-a",
        related_entities=[plan.plan_id, "npc-a", "player"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    base = npc_state(info=info, npc_location="place-a", player_location="place-a")
    state = GameState.model_validate({
        **base.model_dump(),
        "information_transmission_plans": [plan.model_dump()],
        "events": [*base.events, plan_event],
    })
    planned = plan_npc_goal_schedules(
        generate_npc_information_goals(state, current_shijin=0),
        current_shijin=0,
    )
    schedule = next(item for item in planned.npc_schedules if item.action_type == "share_information")
    travel = PlayerTravelRecord(
        travel_id="player-recipient-travel",
        player_id="player",
        route_ids=["route-ab"],
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[TravelSegmentRecord(
            origin_location_id="place-a",
            destination_location_id="place-b",
            distance_li=Decimal("100"),
            travel_time_shijin=2,
            travel_mode="도보",
        )],
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="place-a",
        distance_traveled_li=Decimal("0"),
        speed_multiplier=Decimal("1"),
        status="이동중",
    )
    traveling = GameState.model_validate({
        **planned.model_dump(),
        "player_travels": [travel.model_dump()],
    })

    deferred = run_due_npc_schedules(
        traveling,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert deferred.information_transmissions == []
    assert next(item for item in deferred.information_transmission_plans if item.plan_id == plan.plan_id).status == "대기"
    assert next(item for item in deferred.npc_schedules if item.schedule_id == schedule.schedule_id).status == "pending"

    returned = GameState.model_validate({
        **deferred.model_dump(),
        "player_travels": [],
    })
    delivered = run_due_npc_schedules(
        returned,
        current_shijin=0,
        occurred_at="서기 900년 1월 1일 자시",
        world_preconditions={},
    )
    assert len(delivered.information_transmissions) == 1
    assert next(item for item in delivered.information_transmission_plans if item.plan_id == plan.plan_id).status == "전달"
