import pytest

from app.domain.models import CharacterRecord, EventRecord, GameState, QuestParticipationRecord, QuestRecord
from app.services.quest_evidence import evaluate_quest_objective


def _state(*, objective=None, conditions=None, restrictions=None, deadline=None, events=None, tick=0):
    return GameState(
        quests=[QuestRecord(
            quest_id="quest-1",
            objective=objective if objective is not None else {
                "evidence_requirements": [{
                    "event_type": "기연 발견",
                    "related_entity_id": "opportunity-1",
                    "minimum_count": 1,
                    "result_equals": "현장 발견",
                }]
            },
            conditions=conditions,
            restrictions=restrictions,
            deadline=deadline,
        )],
        events=events or [],
        world_tick_shijin=tick,
    )


def _event(**overrides):
    values = {
        "event_id": "event-1",
        "occurred_at": "서기 900년 1월 1일 자시",
        "related_entities": ["quest-1", "opportunity-1"],
        "event_type": "기연 발견",
        "result": "현장 발견",
        "information_visibility": "공개",
        "information_confidence": "확인",
    }
    values.update(overrides)
    return EventRecord(**values)


def test_structured_quest_objective_is_satisfied_by_explicit_canonical_event():
    state = _state(events=[_event()])
    before = state.model_dump()
    result = evaluate_quest_objective(state, "quest-1")
    assert result["status"] == "충족"
    assert result["evidence"][0]["matched_event_ids"] == ["event-1"]
    assert state.model_dump() == before


def test_sanitized_npc_information_execution_marker_is_quest_evidence_without_private_content():
    event = _event(
        event_type="NPC 정보 전달 실행",
        related_entities=["quest-1", "npc-a", "plan-1"],
        quest_id="quest-1",
        actor_id="npc-a",
        result="정확전달",
        information_visibility=None,
        information_confidence=None,
        conditions={"plan_id": "plan-1"},
    )
    state = _state(
        objective={"evidence_requirements": [{
            "event_type": "NPC 정보 전달 실행",
            "related_entity_id": "plan-1",
            "minimum_count": 1,
            "result_equals": "정확전달",
            "actor_id": "npc-a",
        }]},
        events=[event],
    )
    result = evaluate_quest_objective(state, "quest-1", actor_id="npc-a")
    assert result["status"] == "충족"
    assert result["evidence"][0]["matched_event_ids"] == ["event-1"]


@pytest.mark.parametrize(
    "event",
    [
        _event(related_entities=["opportunity-1"]),
        _event(related_entities=["quest-1"]),
        _event(information_visibility="비공개"),
        _event(information_confidence="소문"),
        _event(information_confidence="추정"),
        _event(information_confidence="미검증"),
        _event(event_type="정보 전달"),
        _event(result="다른 결과"),
        _event(occurred_at="시각"),
        _event(occurred_at="서기 900년 1월 1일 축시"),
    ],
)
def test_ineligible_events_never_satisfy_quest_objective(event):
    result = evaluate_quest_objective(_state(events=[event]), "quest-1")
    assert result["status"] == "불충족"
    assert result["evidence"][0]["matched_count"] == 0


def test_future_event_is_not_evidence():
    result = evaluate_quest_objective(
        _state(events=[_event(occurred_at="서기 900년 1월 2일 자시")], tick=0),
        "quest-1",
    )
    assert result["status"] == "불충족"


@pytest.mark.parametrize(
    "objective",
    [
        "기연을 발견한다",
        {},
        {"evidence_requirements": []},
        {"evidence_requirements": [{"event_type": "기연 발견", "related_entity_id": "opportunity-1", "minimum_count": True}]},
        {"evidence_requirements": [{"event_type": "기연 발견", "related_entity_id": "opportunity-1", "minimum_count": 1, "unexpected": "value"}]},
    ],
)
def test_unsupported_or_malformed_objectives_remain_unconfirmed(objective):
    result = evaluate_quest_objective(_state(objective=objective), "quest-1")
    assert result["status"] == "미확정"


@pytest.mark.parametrize("field,value", [
    ("conditions", {"requires": "unknown"}),
    ("restrictions", {"must_not": "unknown"}),
    ("deadline", "서기 900년 1월 1일"),
])
def test_unsupported_conditions_restrictions_or_deadlines_block_completion(field, value):
    kwargs = {field: value}
    result = evaluate_quest_objective(_state(events=[_event()], **kwargs), "quest-1")
    assert result["status"] == "미확정"


def test_all_requirements_must_be_met_and_shortage_is_not_completion():
    objective = {
        "evidence_requirements": [
            {"event_type": "기연 발견", "related_entity_id": "opportunity-1", "minimum_count": 1},
            {"event_type": "기연 획득", "related_entity_id": "opportunity-1", "minimum_count": 1},
        ]
    }
    result = evaluate_quest_objective(_state(objective=objective, events=[_event()]), "quest-1")
    assert result["status"] == "불충족"
    assert len(result["unmet_requirements"]) == 1


def test_duplicate_requirements_and_unknown_quest_are_rejected_safely():
    clause = {"event_type": "기연 발견", "related_entity_id": "opportunity-1", "minimum_count": 1}
    result = evaluate_quest_objective(
        _state(objective={"evidence_requirements": [clause, clause]}, events=[_event()]),
        "quest-1",
    )
    assert result["status"] == "미확정"
    with pytest.raises(ValueError, match="unknown quest"):
        evaluate_quest_objective(_state(), "missing")


def test_actor_scoped_evidence_requires_explicit_actor_identity_and_link():
    objective = {
        "evidence_requirements": [{
            "event_type": "기연 발견",
            "related_entity_id": "opportunity-1",
            "minimum_count": 1,
            "actor_id": "player-1",
        }]
    }
    valid = _event(
        related_entities=["quest-1", "opportunity-1", "player-1"],
        conditions={"actor_id": "player-1", "quest_id": "quest-1"},
    )
    assert evaluate_quest_objective(
        _state(objective=objective, events=[valid]), "quest-1"
    )["status"] == "충족"

    wrong_actor = valid.model_copy(update={
        "conditions": {"actor_id": "npc-1", "quest_id": "quest-1"},
        "related_entities": ["quest-1", "opportunity-1", "npc-1"],
    })
    assert evaluate_quest_objective(
        _state(objective=objective, events=[wrong_actor]), "quest-1"
    )["status"] == "불충족"

    unlinked_actor = valid.model_copy(update={
        "related_entities": ["quest-1", "opportunity-1"],
    })
    assert evaluate_quest_objective(
        _state(objective=objective, events=[unlinked_actor]), "quest-1"
    )["status"] == "불충족"


def test_actor_scoped_evidence_rejects_non_object_conditions():
    objective = {
        "evidence_requirements": [{
            "event_type": "기연 발견",
            "related_entity_id": "opportunity-1",
            "minimum_count": 1,
            "actor_id": "player-1",
        }]
    }
    event = _event(
        related_entities=["quest-1", "opportunity-1", "player-1"],
        conditions=[{"actor_id": "player-1", "quest_id": "quest-1"}],
    )
    assert evaluate_quest_objective(
        _state(objective=objective, events=[event]), "quest-1"
    )["status"] == "불충족"


def test_explicit_quest_context_links_only_action_events_for_active_actor():
    from app.domain.models import QuestParticipationRecord
    from app.services.quest_evidence import attach_quest_evidence_context

    objective = {
        "evidence_requirements": [{
            "event_type": "기연 발견",
            "related_entity_id": "opportunity-1",
            "minimum_count": 1,
            "actor_id": "player-1",
        }]
    }
    state = _state(
        objective=objective,
        events=[_event(related_entities=["player-1", "opportunity-1"])],
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "player": CharacterRecord(character_id="player-1", name="Player").model_dump(),
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-1",
            character_id="player-1",
            accepted_at_shijin=0,
            status="수락",
        ).model_dump()],
    })
    linked = attach_quest_evidence_context(
        state,
        event_ids=["event-1"],
        quest_id="quest-1",
        actor_id="player-1",
    )
    event = linked.events[0]
    assert event.quest_id == "quest-1"
    assert event.actor_id == "player-1"
    assert "quest-1" in event.related_entities
    assert evaluate_quest_objective(linked, "quest-1")["status"] == "충족"
    assert state.events[0].quest_id is None


def test_attaching_quest_context_records_activity_contribution_units():
    from app.domain.models import QuestParticipationRecord
    from app.services.quest_evidence import attach_quest_evidence_context

    events = [
        _event(event_id="discover", related_entities=["player-1", "opportunity-1"]),
        _event(
            event_id="trade", event_type="물품 소유·보유 상태 변경",
            cause="거래에 따른 물품 소유·보유권 이전",
            result="거래로 소유권 및 보유권 이전",
            related_entities=["player-1", "item-1", "npc-1"],
        ),
        _event(
            event_id="private-info", event_type="정보 전달",
            information_visibility="비공개",
            related_entities=["player-1", "npc-1", "tx-private"],
        ),
        _event(
            event_id="public-info", event_type="정보 전달",
            information_visibility="공개",
            related_entities=["player-1", "npc-1", "tx-public"],
        ),
    ]
    state = _state(events=events)
    state = GameState.model_validate({
        **state.model_dump(),
        "player": CharacterRecord(character_id="player-1", name="Player").model_dump(),
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-1", character_id="player-1", accepted_at_shijin=0, status="수락",
        ).model_dump()],
    })
    linked = attach_quest_evidence_context(
        state, event_ids=["discover", "trade", "private-info", "public-info"],
        quest_id="quest-1", actor_id="player-1",
    )
    by_id = {event.event_id: event for event in linked.events}
    assert by_id["discover"].impact["quest_contribution_units"] == {"investigation": 1}
    assert by_id["trade"].impact["quest_contribution_units"] == {"negotiation": 1}
    assert "quest_contribution_units" not in (by_id["private-info"].impact or {})
    assert by_id["public-info"].impact["quest_contribution_units"] == {"intelligence": 1}


def test_explicit_quest_context_rejects_nonparticipants_and_unrelated_actor():
    from app.domain.models import QuestParticipationRecord
    from app.services.quest_evidence import attach_quest_evidence_context

    state = _state(events=[_event(related_entities=["other-actor", "opportunity-1"])])
    state = GameState.model_validate({
        **state.model_dump(),
        "player": CharacterRecord(character_id="player-1", name="Player").model_dump(),
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-1",
            character_id="player-1",
            accepted_at_shijin=0,
            status="포기",
        ).model_dump()],
    })
    with pytest.raises(ValueError, match="active participant"):
        attach_quest_evidence_context(
            state, event_ids=["event-1"], quest_id="quest-1", actor_id="player-1"
        )

    active = GameState.model_validate({
        **state.model_dump(),
        "player": CharacterRecord(character_id="player-1", name="Player").model_dump(),
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-1",
            character_id="player-1",
            accepted_at_shijin=0,
            status="진행중",
        ).model_dump()],
    })
    with pytest.raises(ValueError, match="does not identify"):
        attach_quest_evidence_context(
            active, event_ids=["event-1"], quest_id="quest-1", actor_id="player-1"
        )


def test_event_provenance_fields_are_first_class_and_actor_scoped():
    event = _event(
        related_entities=["quest-1", "player-1", "opportunity-1"],
        quest_id="quest-1",
        actor_id="player-1",
    )
    state = _state(
        objective={"evidence_requirements": [{
            "event_type": "기연 발견",
            "related_entity_id": "opportunity-1",
            "minimum_count": 1,
            "actor_id": "player-1",
        }]},
        events=[event],
    )
    assert evaluate_quest_objective(state, "quest-1")["status"] == "충족"


@pytest.mark.parametrize(
    ("tick", "expected_status"),
    [(1, "충족"), (2, "미확정")],
)
def test_positive_integer_deadline_uses_actor_acceptance_time(tick, expected_status):
    event = _event(
        related_entities=["quest-1", "opportunity-1", "player-1"],
        quest_id="quest-1",
        actor_id="player-1",
        conditions={"actor_id": "player-1", "quest_id": "quest-1"},
    )
    state = _state(deadline=2, events=[event], tick=tick).model_copy(update={
        "quest_participations": [
            QuestParticipationRecord(
                quest_id="quest-1",
                character_id="player-1",
                accepted_at_shijin=0,
                status="진행중",
            )
        ]
    })
    result = evaluate_quest_objective(state, "quest-1", actor_id="player-1")
    assert result["status"] == expected_status
    if expected_status == "미확정":
        assert result["reason"] == "quest_deadline_expired"


def test_deadline_objective_requires_actor_scope_and_active_participation():
    event = _event(
        related_entities=["quest-1", "opportunity-1", "player-1"],
        quest_id="quest-1",
        actor_id="player-1",
        conditions={"actor_id": "player-1", "quest_id": "quest-1"},
    )
    no_scope = evaluate_quest_objective(
        _state(deadline=2, events=[event]), "quest-1",
    )
    assert no_scope["reason"] == "quest_deadline_requires_actor_scope"

    no_participation = evaluate_quest_objective(
        _state(deadline=2, events=[event]), "quest-1", actor_id="player-1",
    )
    assert no_participation["reason"] == "missing_active_quest_participation"


@pytest.mark.parametrize("deadline", [True, 0, -1, 1.5, "2"])
def test_malformed_or_nonpositive_quest_deadline_remains_unconfirmed(deadline):
    result = evaluate_quest_objective(
        _state(deadline=deadline, events=[_event()]), "quest-1", actor_id="player-1",
    )
    assert result["status"] == "미확정"
    assert result["reason"] == "unsupported_quest_deadline"


def test_deadline_evidence_must_be_created_after_participation_acceptance():
    prior_event = _event(
        related_entities=["quest-1", "opportunity-1", "player-1"],
        quest_id="quest-1",
        actor_id="player-1",
        conditions={"actor_id": "player-1", "quest_id": "quest-1"},
    )
    state = _state(deadline=2, events=[prior_event], tick=1).model_copy(update={
        "quest_participations": [
            QuestParticipationRecord(
                quest_id="quest-1",
                character_id="player-1",
                accepted_at_shijin=1,
                status="진행중",
            )
        ]
    })
    result = evaluate_quest_objective(state, "quest-1", actor_id="player-1")
    assert result["status"] == "불충족"
    assert result["reason"] == "required_evidence_count_not_met"
