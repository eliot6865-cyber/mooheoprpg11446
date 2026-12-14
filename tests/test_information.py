import pytest
from pydantic import ValidationError

from app.domain.models import CharacterRecord, EventRecord, GameState
from app.domain.npc_models import InformationRecord, InformationTransmissionPlanRecord, NpcGoalRecord, TravelRouteRecord, TravelSegmentRecord
from app.services.information import create_information_transmission_plan, transmit_information
from app.services.npc_autonomy import create_npc_goal
from app.services.world_clock import advance_world_time_on_canonical_calendar


def information_state(*, visibility="공개", recipient_location="place-a"):
    source_event = EventRecord(
        event_id="source-event",
        occurred_at="서기 900년 1월 1일 자시",
        event_type="정보 원천",
        result="정보가 발생했다",
    )
    return GameState(
        player=CharacterRecord(character_id="player", name="주인공", location="place-a"),
        npcs=[
            CharacterRecord(character_id="npc-a", name="정보원", location="place-a"),
            CharacterRecord(character_id="npc-b", name="수신자", location=recipient_location),
        ],
        events=[source_event],
        travel_routes=[TravelRouteRecord(
            route_id="route-ab", origin_location_id="place-a", destination_location_id="place-b",
            segments=[TravelSegmentRecord(
                origin_location_id="place-a", destination_location_id="place-b",
                distance_li="10", travel_time_shijin=2, travel_mode="도보",
            )],
        )],
        information=[
            InformationRecord(
                information_id="info-source",
                subject_id="secret-subject",
                source_event_id="source-event",
                confidence="확인",
                visibility=visibility,
                summary="원본 사실",
                known_by=["npc-a"],
            )
        ],
        world_tick_shijin=2,
    )


def transmit(state, **overrides):
    args = {
        "transmission_id": "transmission-1",
        "source_information_id": "info-source",
        "sender_id": "npc-a",
        "recipient_id": "npc-b",
        "mode": "정확전달",
        "event_id": "event-transmission",
        "occurred_at": "서기 900년 1월 1일 축시",
        "current_shijin": 2,
    }
    args.update(overrides)
    return transmit_information(state, **args)


def test_accurate_information_transfer_adds_recipient_without_changing_source_confidence():
    state = information_state(visibility="비공개")
    updated = transmit(state)
    info = updated.information[0]
    assert info.known_by == ["npc-a", "npc-b"]
    assert info.confidence == "확인"
    assert info.visibility == "비공개"
    assert updated.information_transmissions[0].resulting_information_id == "info-source"


def test_rumor_creates_a_separate_low_confidence_version_and_preserves_private_visibility():
    state = information_state(visibility="비공개")
    updated = transmit(
        state,
        mode="소문",
        resulting_information_id="info-rumor",
        transmitted_summary="그곳에 비급이 숨겨져 있다는 소문이 있다",
    )
    rumor = next(info for info in updated.information if info.information_id == "info-rumor")
    assert rumor.confidence == "소문"
    assert rumor.visibility == "비공개"
    assert rumor.known_by == ["npc-a", "npc-b"]
    assert state.information[0].summary == "원본 사실"


def test_deliberate_distortion_is_marked_unverified_and_keeps_source_provenance():
    updated = transmit(
        information_state(),
        mode="왜곡",
        resulting_information_id="info-distorted",
        transmitted_summary="원본과 반대되는 주장",
    )
    distorted = next(info for info in updated.information if info.information_id == "info-distorted")
    assert distorted.confidence == "미검증"
    assert distorted.source_event_id == "source-event"
    assert updated.information_transmissions[0].mode == "왜곡"


def test_private_leak_is_visible_only_to_the_sender_and_named_recipient():
    updated = transmit(
        information_state(visibility="비공개"),
        mode="유출",
        resulting_information_id="info-leak",
        transmitted_summary="비밀이 외부 인물에게 새어나갔다",
    )
    leaked = next(info for info in updated.information if info.information_id == "info-leak")
    assert leaked.visibility == "비공개"
    assert set(leaked.known_by) == {"npc-a", "npc-b"}
    assert "player" not in leaked.known_by


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"sender_id": "player"}, "already know"),
        ({"mode": "유출"}, "reserved for private"),
        ({"current_shijin": 1}, "current world clock"),
    ],
)
def test_information_transmission_rejects_invalid_sender_location_mode_or_time(overrides, match):
    with pytest.raises(ValueError, match=match):
        transmit(information_state(), **overrides)


def test_information_transmission_rejects_missing_summary_and_duplicate_ids():
    state = information_state()
    with pytest.raises(ValueError, match="require a transmitted summary"):
        transmit(state, mode="소문", resulting_information_id="info-rumor")
    updated = transmit(state)
    with pytest.raises(ValueError, match="ID already exists"):
        transmit(updated, transmission_id="transmission-1", event_id="event-second")


def test_direct_information_transmission_requires_shared_location():
    state = information_state(recipient_location="far-away")
    with pytest.raises(ValueError, match="same location"):
        transmit(state)


def test_npc_goal_executes_planned_rumor_when_recipient_is_present():
    state = information_state(visibility="공개")
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-rumor",
        transmission_id="transmission-rumor",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="소문",
        plan_event_id="event-plan-rumor",
        transmission_event_id="event-send-rumor",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
        resulting_information_id="info-rumor-planned",
        transmitted_summary="그곳에 비급이 숨겨져 있다는 소문",
    )
    goal = NpcGoalRecord(
        goal_id="goal-rumor",
        npc_id="npc-a",
        goal_type="소문 유포",
        description="기연에 관한 소문을 퍼뜨린다",
        priority=70,
        urgency=50,
        created_at_shijin=2,
        action_type="share_information",
        target_id="plan-rumor",
        precondition_key="information_ready",
        source_event_id="event-plan-rumor",
    )
    planned = GameState.model_validate({**planned.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        planned, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.information_transmission_plans[0].status == "전달"
    assert updated.information_transmissions[0].mode == "소문"
    assert updated.npc_goals[0].status == "완료"
    assert updated.npc_schedules[0].status == "executed"
    assert "npc-b" in next(info for info in updated.information if info.information_id == "info-rumor-planned").known_by


def test_npc_information_goal_waits_until_recipient_is_at_the_same_location():
    state = information_state(recipient_location="far-away")
    planned = create_information_transmission_plan(
        state, plan_id="plan-remote", transmission_id="transmission-remote",
        sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
        mode="정확전달", plan_event_id="event-plan-remote",
        transmission_event_id="event-send-remote",
        occurred_at="서기 900년 1월 1일 축시", current_shijin=2,
    )
    goal = NpcGoalRecord(
        goal_id="goal-remote", npc_id="npc-a", goal_type="정보 전달",
        description="수신자가 도착하면 정보를 전달한다", priority=60, urgency=40,
        created_at_shijin=2, action_type="share_information", target_id="plan-remote",
        precondition_key="information_ready", source_event_id="event-plan-remote",
    )
    planned = GameState.model_validate({**planned.model_dump(), "npc_goals": [goal.model_dump()]})
    updated = advance_world_time_on_canonical_calendar(
        planned, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.information_transmission_plans[0].status == "대기"
    assert updated.information_transmissions == []
    assert updated.npc_schedules[0].status == "pending"
    assert updated.npc_goals[0].status == "계획됨"





def test_information_plan_and_transmission_events_must_match_their_modes():
    planned = create_information_transmission_plan(
        information_state(visibility="공개"),
        plan_id="plan-event-mode",
        transmission_id="trans-event-mode",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="소문",
        plan_event_id="event-plan-mode",
        transmission_event_id="event-send-mode",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
        resulting_information_id="info-event-mode",
        transmitted_summary="전달된 소문",
    )
    altered_plan_events = [
        event.model_copy(update={"result": "왜곡"}).model_dump()
        if event.event_id == "event-plan-mode" else event.model_dump()
        for event in planned.events
    ]
    with pytest.raises(ValidationError, match="invalid plan event"):
        GameState.model_validate({**planned.model_dump(), "events": altered_plan_events})

    delivered = transmit_information(
        planned, transmission_id="trans-event-mode",
        source_information_id="info-source", sender_id="npc-a",
        recipient_id="npc-b", mode="소문", event_id="event-send-mode",
        occurred_at="서기 900년 1월 1일 축시", current_shijin=2,
        resulting_information_id="info-event-mode",
        transmitted_summary="전달된 소문",
    )
    altered_send_events = [
        event.model_copy(update={"result": "npc-a → npc-b: 왜곡"}).model_dump()
        if event.event_id == "event-send-mode" else event.model_dump()
        for event in delivered.events
    ]
    with pytest.raises(ValidationError, match="invalid event"):
        GameState.model_validate({**delivered.model_dump(), "events": altered_send_events})


def test_npc_information_schedule_execution_event_must_match_planned_mode():
    state = information_state(visibility="공개")
    planned = create_information_transmission_plan(
        state, plan_id="plan-schedule-event", transmission_id="trans-schedule-event",
        sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
        mode="소문", plan_event_id="event-plan-schedule",
        transmission_event_id="event-send-schedule",
        occurred_at="서기 900년 1월 1일 축시", current_shijin=2,
        resulting_information_id="info-schedule-event",
        transmitted_summary="일정 실행 소문",
    )
    goal = NpcGoalRecord(
        goal_id="goal-schedule-event", npc_id="npc-a", goal_type="정보 전달",
        description="정보 전달", priority=70, urgency=50, created_at_shijin=2,
        action_type="share_information", target_id="plan-schedule-event",
        precondition_key="information_ready", source_event_id="event-plan-schedule",
    )
    planned = GameState.model_validate({**planned.model_dump(), "npc_goals": [goal.model_dump()]})
    executed = advance_world_time_on_canonical_calendar(
        planned, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    schedule = next(item for item in executed.npc_schedules if item.action_type == "share_information")
    tampered_events = [
        event.model_copy(update={"result": "왜곡"}).model_dump()
        if event.event_id == schedule.event_id else event.model_dump()
        for event in executed.events
    ]
    with pytest.raises(ValidationError, match="invalid execution event"):
        GameState.model_validate({**executed.model_dump(), "events": tampered_events})


def test_pending_information_plan_generates_and_executes_npc_goal_automatically():
    state = information_state(visibility="공개")
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-auto",
        transmission_id="transmission-auto",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="소문",
        plan_event_id="event-plan-auto",
        transmission_event_id="event-send-auto",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
        resulting_information_id="info-rumor-auto",
        transmitted_summary="기연에 관한 소문",
    )
    updated = advance_world_time_on_canonical_calendar(
        planned, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert len(updated.npc_goals) == 1
    assert updated.npc_goals[0].action_type == "share_information"
    assert updated.npc_goals[0].status == "완료"
    assert updated.information_transmission_plans[0].status == "전달"
    assert updated.information_transmissions[0].mode == "소문"
    assert updated.npc_schedules[0].status == "executed"


def test_pending_information_plan_waits_for_recipient_and_retries_without_duplicate_goal():
    state = information_state(recipient_location="far-away")
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-auto-wait",
        transmission_id="transmission-auto-wait",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="정확전달",
        plan_event_id="event-plan-auto-wait",
        transmission_event_id="event-send-auto-wait",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
    )
    waiting = advance_world_time_on_canonical_calendar(
        planned, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert len(waiting.npc_goals) == 1
    assert waiting.npc_goals[0].status == "계획됨"
    assert waiting.npc_schedules[0].status == "pending"
    waiting = GameState.model_validate({
        **waiting.model_dump(),
        "npcs": [
            npc.model_copy(update={"location": "place-a"}).model_dump()
            if npc.character_id == "npc-b" else npc.model_dump()
            for npc in waiting.npcs
        ],
    })
    delivered = advance_world_time_on_canonical_calendar(
        waiting, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert len(delivered.npc_goals) == 1
    assert delivered.npc_goals[0].status == "완료"
    assert delivered.information_transmission_plans[0].status == "전달"


@pytest.mark.parametrize(
    "mode,visibility",
    [("소문", "공개"), ("왜곡", "공개"), ("유출", "비공개")],
)
def test_information_plan_rejects_sender_as_own_recipient(mode, visibility):
    state = information_state(visibility=visibility)
    with pytest.raises(ValueError, match="distinct sender and recipient"):
        create_information_transmission_plan(
            state,
            plan_id="self-plan",
            transmission_id="self-transmission",
            sender_id="npc-a",
            recipient_id="npc-a",
            source_information_id="info-source",
            mode=mode,
            plan_event_id="self-plan-event",
            transmission_event_id="self-send-event",
            occurred_at="서기 900년 1월 1일 축시",
            current_shijin=2,
            resulting_information_id="self-result",
            transmitted_summary="자기 자신에게 전달하는 정보",
        )


@pytest.mark.parametrize(
    "visibility,mode,recipient_knows,match",
    [
        ("공개", "유출", False, "reserved for private"),
        ("비공개", "정확전달", True, "already knows"),
    ],
)
def test_information_plan_rejects_impossible_transmission_at_creation(visibility, mode, recipient_knows, match):
    state = information_state(visibility=visibility)
    if recipient_knows:
        info = state.information[0].model_copy(update={"known_by": ["npc-a", "npc-b"]})
        state = GameState.model_validate({**state.model_dump(), "information": [info.model_dump()]})
    with pytest.raises(ValueError, match=match):
        create_information_transmission_plan(
            state, plan_id="invalid-plan", transmission_id="invalid-transmission",
            sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
            mode=mode, plan_event_id="invalid-plan-event",
            transmission_event_id="invalid-send-event", occurred_at="시각",
            current_shijin=2,
            resulting_information_id="invalid-result" if mode == "유출" else None,
            transmitted_summary="비밀 정보" if mode == "유출" else None,
        )


def test_information_plans_reserve_result_ids_and_both_event_ids_uniquely():
    state = information_state(visibility="공개")
    first = create_information_transmission_plan(
        state, plan_id="plan-one", transmission_id="trans-one",
        sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
        mode="소문", plan_event_id="event-plan-one", transmission_event_id="event-send-one",
        occurred_at="시각", current_shijin=2,
        resulting_information_id="reserved-rumor", transmitted_summary="첫 번째 소문",
    )
    with pytest.raises(ValueError, match="already reserved by another plan"):
        create_information_transmission_plan(
            first, plan_id="plan-two", transmission_id="trans-two",
            sender_id="npc-a", recipient_id="player", source_information_id="info-source",
            mode="왜곡", plan_event_id="event-plan-two", transmission_event_id="event-send-two",
            occurred_at="시각", current_shijin=2,
            resulting_information_id="reserved-rumor", transmitted_summary="다른 왜곡",
        )
    with pytest.raises(ValueError, match="plan event ID"):
        create_information_transmission_plan(
            first, plan_id="plan-two", transmission_id="trans-two",
            sender_id="npc-a", recipient_id="player", source_information_id="info-source",
            mode="정확전달", plan_event_id="event-plan-one", transmission_event_id="event-send-two",
            occurred_at="시각", current_shijin=2,
        )


def test_direct_information_transmission_cannot_use_another_pending_plans_reserved_result_id():
    state = information_state(visibility="공개")
    planned = create_information_transmission_plan(
        state, plan_id="plan-reserved", transmission_id="trans-reserved",
        sender_id="npc-a", recipient_id="player", source_information_id="info-source",
        mode="소문", plan_event_id="event-plan-reserved", transmission_event_id="event-send-reserved",
        occurred_at="시각", current_shijin=2,
        resulting_information_id="reserved-info", transmitted_summary="예약된 소문",
    )
    with pytest.raises(ValueError, match="reserved by another pending plan"):
        transmit(
            planned, recipient_id="npc-b", mode="왜곡",
            resulting_information_id="reserved-info", transmitted_summary="다른 정보",
            event_id="event-direct-transmit",
        )


def test_game_state_rejects_duplicate_pending_information_result_reservations():
    from app.domain.npc_models import InformationTransmissionPlanRecord

    state = information_state(visibility="공개")
    first = create_information_transmission_plan(
        state, plan_id="plan-first", transmission_id="trans-first",
        sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
        mode="소문", plan_event_id="event-plan-first", transmission_event_id="event-send-first",
        occurred_at="시각", current_shijin=2,
        resulting_information_id="info-reserved", transmitted_summary="예약된 소문",
    )
    second_event = EventRecord(
        event_id="event-plan-second", occurred_at="시각",
        related_entities=["plan-second", "npc-a", "player", "info-source"],
        event_type="정보 전달 계획", result="왜곡",
    )
    second = InformationTransmissionPlanRecord(
        plan_id="plan-second", transmission_id="trans-second",
        sender_id="npc-a", recipient_id="player", source_information_id="info-source",
        mode="왜곡", resulting_information_id="info-reserved",
        transmitted_summary="다른 왜곡", created_at_shijin=2,
        plan_event_id="event-plan-second", transmission_event_id="event-send-second",
    )
    with pytest.raises(ValueError, match="duplicate pending_information_plan_result_id"):
        GameState.model_validate({
            **first.model_dump(),
            "information_transmission_plans": [*first.information_transmission_plans, second.model_dump()],
            "events": [*first.events, second_event.model_dump()],
        })


def test_game_state_rejects_pending_information_plan_reserving_existing_information_id():
    from app.domain.npc_models import InformationTransmissionPlanRecord

    state = information_state(visibility="공개")
    existing = InformationRecord(
        information_id="already-known", subject_id="other-subject",
        source_event_id="source-event", confidence="소문", visibility="공개",
        summary="이미 존재하는 정보", known_by=["npc-a"],
    )
    state = GameState.model_validate({**state.model_dump(), "information": [*state.information, existing.model_dump()]})
    plan = InformationTransmissionPlanRecord(
        plan_id="plan-conflict", transmission_id="trans-conflict",
        sender_id="npc-a", recipient_id="npc-b", source_information_id="info-source",
        mode="소문", resulting_information_id="already-known",
        transmitted_summary="충돌하는 정보", created_at_shijin=2,
        plan_event_id="event-plan-conflict", transmission_event_id="event-send-conflict",
    )
    event = EventRecord(
        event_id="event-plan-conflict", occurred_at="시각",
        related_entities=["plan-conflict", "npc-a", "npc-b", "info-source"],
        event_type="정보 전달 계획", result="소문",
    )
    with pytest.raises(ValueError, match="reserves an existing information ID"):
        GameState.model_validate({
            **state.model_dump(),
            "information_transmission_plans": [plan.model_dump()],
            "events": [*state.events, event.model_dump()],
        })


def test_game_state_rejects_transmission_result_unknown_to_its_sender():
    updated = transmit(
        information_state(),
        mode="왜곡",
        resulting_information_id="info-distorted-unknown-to-sender",
        transmitted_summary="원본과 다른 주장",
    )
    distorted = next(
        info for info in updated.information
        if info.information_id == "info-distorted-unknown-to-sender"
    )
    corrupted = distorted.model_copy(update={"known_by": ["npc-b"]})
    invalid_state = {
        **updated.model_dump(),
        "information": [
            corrupted.model_dump() if info.information_id == corrupted.information_id
            else info.model_dump()
            for info in updated.information
        ],
    }
    with pytest.raises(ValidationError, match="sender does not know the result"):
        GameState.model_validate(invalid_state)


def test_game_state_rejects_information_plan_with_player_as_sender():
    state = information_state()
    source = state.information[0].model_copy(update={"known_by": ["npc-a", "player"]})
    plan = InformationTransmissionPlanRecord(
        plan_id="player-sender-plan",
        transmission_id="player-sender-transmission",
        sender_id="player",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="정확전달",
        created_at_shijin=2,
        plan_event_id="player-sender-plan-event",
        transmission_event_id="player-sender-send-event",
    )
    event = EventRecord(
        event_id="player-sender-plan-event",
        occurred_at="서기 900년 1월 1일 축시",
        related_entities=["player-sender-plan", "player", "npc-b", "info-source"],
        event_type="정보 전달 계획",
        result="정확전달",
    )
    with pytest.raises(ValidationError, match="sender must be an NPC"):
        GameState.model_validate({
            **state.model_dump(),
            "information": [source.model_dump()],
            "information_transmission_plans": [plan.model_dump()],
            "events": [*state.events, event.model_dump()],
        })


def test_game_state_rejects_public_information_as_a_leak_transmission():
    updated = transmit(
        information_state(visibility="공개"),
        mode="소문",
        resulting_information_id="public-rumor",
        transmitted_summary="공개 정보에서 나온 소문",
    )
    invalid_transmission = updated.information_transmissions[0].model_copy(update={"mode": "유출"})
    with pytest.raises(ValidationError, match="leak transmissions require private"):
        GameState.model_validate({
            **updated.model_dump(),
            "information_transmissions": [invalid_transmission.model_dump()],
        })


def test_game_state_rejects_delivered_plan_with_changed_result_summary_or_belief():
    from app.services.information import transmit_information

    state = information_state()
    planned = create_information_transmission_plan(
        state,
        plan_id="plan-summary-integrity",
        transmission_id="trans-summary-integrity",
        sender_id="npc-a",
        recipient_id="npc-b",
        source_information_id="info-source",
        mode="소문",
        plan_event_id="event-plan-summary-integrity",
        transmission_event_id="event-send-summary-integrity",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
        resulting_information_id="info-summary-integrity",
        transmitted_summary="계획된 전달 요약",
        recipient_belief="의심",
    )
    delivered = transmit_information(
        planned,
        transmission_id="trans-summary-integrity",
        source_information_id="info-source",
        sender_id="npc-a",
        recipient_id="npc-b",
        mode="소문",
        event_id="event-send-summary-integrity",
        occurred_at="서기 900년 1월 1일 축시",
        current_shijin=2,
        resulting_information_id="info-summary-integrity",
        transmitted_summary="계획된 전달 요약",
        recipient_belief="의심",
    )
    altered_info = delivered.information[-1].model_copy(update={"summary": "변조된 요약"})
    with pytest.raises(ValidationError, match="result does not match its planned summary"):
        GameState.model_validate({
            **delivered.model_dump(),
            "information": [
                altered_info.model_dump() if item.information_id == altered_info.information_id else item.model_dump()
                for item in delivered.information
            ],
        })
    altered_tx = delivered.information_transmissions[0].model_copy(update={"recipient_belief": "신뢰"})
    with pytest.raises(ValidationError, match="no matching transmission"):
        GameState.model_validate({
            **delivered.model_dump(),
            "information_transmissions": [altered_tx.model_dump()],
        })



def test_information_record_rejects_duplicate_knowledge_holders():
    with pytest.raises(ValidationError, match="knowledge holder IDs must be unique"):
        InformationRecord(
            information_id="info-duplicate-knowers",
            subject_id="subject-duplicate-knowers",
            source_event_id="source-event",
            confidence="확인",
            visibility="공개",
            summary="중복 지식 보유자",
            known_by=["npc-a", "npc-a"],
        )


@pytest.mark.parametrize("incapacitated_id", ["npc-a", "npc-b"])
def test_direct_information_transmission_rejects_incapacitated_sender_or_recipient(incapacitated_id):
    state = information_state()
    injured = next(npc for npc in state.npcs if npc.character_id == incapacitated_id)
    injured = injured.model_copy(update={"injuries": [{
        "injury_id": f"{incapacitated_id}-incapacitating",
        "name": "행동 불능 부상",
        "severity": "중증",
        "body_part": "왼다리",
        "incapacitated": True,
        "status": "진행중",
    }]})
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [injured.model_dump() if npc.character_id == incapacitated_id else npc.model_dump() for npc in state.npcs],
    })

    with pytest.raises(ValueError, match="incapacitated or fighting"):
        transmit(state)


def test_information_plan_rejects_incapacitated_npc_sender():
    state = information_state()
    sender = next(npc for npc in state.npcs if npc.character_id == "npc-a")
    sender = sender.model_copy(update={"injuries": [{
        "injury_id": "npc-a-incapacitating",
        "name": "행동 불능 부상",
        "severity": "중증",
        "body_part": "왼다리",
        "incapacitated": True,
        "status": "진행중",
    }]})
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [sender.model_dump() if npc.character_id == "npc-a" else npc.model_dump() for npc in state.npcs],
    })

    with pytest.raises(ValueError, match="incapacitated or fighting"):
        create_information_transmission_plan(
            state,
            plan_id="plan-incapacitated-sender",
            transmission_id="trans-incapacitated-sender",
            sender_id="npc-a",
            recipient_id="player",
            source_information_id=state.information[0].information_id,
            mode="정확전달",
            plan_event_id="event-plan-incapacitated-sender",
            transmission_event_id="event-send-incapacitated-sender",
            occurred_at="서기 900년 1월 1일 자시",
            current_shijin=state.world_tick_shijin,
        )


def test_direct_information_transmission_rejects_player_sender_while_traveling():
    from decimal import Decimal

    from app.domain.npc_models import PlayerTravelRecord, TravelSegmentRecord

    state = information_state()
    source = state.information[0].model_copy(update={"known_by": ["npc-a", "player"]})
    travel = PlayerTravelRecord(
        travel_id="player-transit",
        player_id="player",
        route_ids=["route-ab"],
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[TravelSegmentRecord(
            origin_location_id="place-a",
            destination_location_id="place-b",
            distance_li=Decimal("10"),
            travel_time_shijin=2,
            travel_mode="도보",
        )],
        started_at_shijin=1,
        elapsed_shijin=1,
        current_location_id="place-a",
        distance_traveled_li=Decimal("5"),
        speed_multiplier=Decimal("1"),
        status="이동중",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "information": [source.model_dump()],
        "player_travels": [travel.model_dump()],
    })

    with pytest.raises(ValueError, match="in transit"):
        transmit(
            state,
            sender_id="player",
            recipient_id="npc-a",
        )
