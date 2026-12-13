import pytest

from app.domain.models import CharacterRecord, EventRecord, GameState
from app.domain.calendar import format_world_datetime
from app.services.combat import start_combat_encounter
from app.services.injuries import begin_injury_treatment, complete_injury_treatment


def character(character_id, name, *, injuries=None):
    return CharacterRecord(
        character_id=character_id, name=name, realm="삼류", realm_stage="초입",
        hp=100, mp=100,
        core_stats={"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        injuries=injuries or [], location="clinic",
    )


def treatment_state(*, severity="중상", incapacitated=True):
    injury = {
        "injury_id": "injury-1", "name": "다리 골절", "severity": severity,
        "body_part": "왼쪽 다리",
        "treatment_conditions": ["정골의 진찰", "고정 처치"],
        "incapacitated": incapacitated,
    }
    return GameState(
        player=character("player", "주인공", injuries=[injury]),
        npcs=[character("npc", "상대")], world_tick_shijin=1,
    )


def with_treatment_evidence(state, *, conditions=("정골의 진찰", "고정 처치")):
    events = [
        EventRecord(
            event_id=f"evidence-{index}",
            occurred_at="서기 900년 1월 2일 축시",
            related_entities=["player", "injury-1", "npc"],
            actor_id="npc",
            event_type=condition,
            result="확인",
            information_visibility="공개",
        )
        for index, condition in enumerate(conditions)
    ]
    return GameState.model_validate({
        **state.model_dump(),
        "events": [*state.events, *[event.model_dump() for event in events]],
    })


def begin(state, **overrides):
    args = {
        "character_id": "player", "injury_id": "injury-1",
        "event_id": "treatment-start", "occurred_at": "서기 900년 1월 2일 축시",
        "current_shijin": 1,
    }
    args.update(overrides)
    return begin_injury_treatment(state, **args)


def test_injury_treatment_requires_all_declared_conditions_as_linked_server_events():
    state = with_treatment_evidence(treatment_state(), conditions=("정골의 진찰",))
    with pytest.raises(ValueError, match="lack linked event evidence"):
        begin(state)
    unrelated = EventRecord(
        event_id="unrelated-treatment",
        occurred_at="서기 900년 1월 2일 축시",
        related_entities=["npc", "injury-1"],
        actor_id="npc",
        event_type="고정 처치",
        result="다른 인물의 처치",
        information_visibility="공개",
    )
    private = EventRecord(
        event_id="private-treatment",
        occurred_at="서기 900년 1월 2일 축시",
        related_entities=["player", "injury-1", "npc"],
        actor_id="npc",
        event_type="고정 처치",
        result="비공개 처치",
        information_visibility="비공개",
    )
    forged = GameState.model_validate({
        **state.model_dump(),
        "events": [*state.events, unrelated.model_dump(), private.model_dump()],
    })
    with pytest.raises(ValueError, match="lack linked event evidence"):
        begin(forged)
    from app.domain.models import InjuryRecord
    assert InjuryRecord.model_validate(treatment_state().player.injuries[0]).status == "진행중"


def test_injury_treatment_records_evidence_without_automatic_hp_or_mp_healing():
    state = with_treatment_evidence(treatment_state())
    updated = begin(state)
    injury = updated.player.injuries[0]
    assert injury["status"] == "치료중"
    assert injury["satisfied_treatment_conditions"] == ["정골의 진찰", "고정 처치"]
    assert injury["treatment_event_ids"] == ["treatment-start"]
    assert updated.player.hp == state.player.hp
    assert updated.player.mp == state.player.mp
    assert updated.events[-1].event_type == "부상 치료"
    assert updated.events[-1].conditions["phase"] == "시작"


def test_completed_treatment_marks_injury_recovered_after_minimum_duration():
    state = begin(with_treatment_evidence(treatment_state()))
    completion_tick = 7
    state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": completion_tick,
    })
    completed_at = format_world_datetime(completion_tick)
    updated = complete_injury_treatment(
        state, character_id="player", injury_id="injury-1",
        event_id="treatment-complete", occurred_at=completed_at,
        current_shijin=completion_tick,
    )
    injury = updated.player.injuries[0]
    assert injury["status"] == "회복"
    assert injury["incapacitated"] is True
    assert injury["treatment_event_ids"] == ["treatment-start", "treatment-complete"]
    assert updated.player.hp == 100
    combat = start_combat_encounter(
        updated, encounter_id="after-treatment", participant_ids=["player", "npc"],
        turn_order=["player", "npc"], location_id="clinic",
        occurred_at=completed_at, current_shijin=completion_tick,
    )
    assert combat.combat_encounters[0].status == "진행중"


def test_injury_treatment_rejects_permanent_injuries_and_stale_time():
    with pytest.raises(ValueError, match="permanent injury"):
        begin(treatment_state(severity="영구"))
    with pytest.raises(ValueError, match="current world clock"):
        begin(treatment_state(), current_shijin=0)


def test_injury_treatment_completion_requires_a_recorded_start_event():
    state = treatment_state()
    forged = dict(state.player.injuries[0])
    forged["status"] = "치료중"
    forged["satisfied_treatment_conditions"] = ["정골의 진찰", "고정 처치"]
    forged["treatment_event_ids"] = []
    player = state.player.model_copy(update={"injuries": [forged]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    with pytest.raises(ValueError, match="start evidence"):
        complete_injury_treatment(
            state, character_id="player", injury_id="injury-1",
            event_id="forged-complete", occurred_at="서기 900년 1월 2일 축시",
            current_shijin=1,
        )


def test_injury_model_rejects_satisfied_conditions_not_declared_for_that_injury():
    injury = {
        "injury_id": "injury-1", "name": "골절", "severity": "중상",
        "treatment_conditions": ["정골의 진찰"],
        "satisfied_treatment_conditions": ["기공 치료"],
    }
    with pytest.raises(ValueError, match="declared prerequisites"):
        CharacterRecord(character_id="player", name="주인공", injuries=[injury])


@pytest.mark.parametrize(
    ("actor_id", "visibility", "related_entities", "recorded_conditions"),
    [
        ("npc", "공개", ["player", "injury-1"], ["정골의 진찰", "고정 처치"]),
        ("player", "비공개", ["player", "injury-1"], ["정골의 진찰", "고정 처치"]),
        ("player", "공개", ["player"], ["정골의 진찰", "고정 처치"]),
        ("player", "공개", ["player", "injury-1"], ["정골의 진찰"]),
    ],
)
def test_treatment_completion_rejects_unlinked_or_incomplete_start_evidence(
    actor_id, visibility, related_entities, recorded_conditions,
):
    state = treatment_state()
    injury = dict(state.player.injuries[0])
    injury["status"] = "치료중"
    injury["satisfied_treatment_conditions"] = ["정골의 진찰", "고정 처치"]
    injury["treatment_event_ids"] = ["forged-start"]
    player = state.player.model_copy(update={"injuries": [injury]})
    event = EventRecord(
        event_id="forged-start",
        occurred_at="서기 900년 1월 2일 축시",
        related_entities=related_entities,
        actor_id=actor_id,
        event_type="부상 치료",
        conditions={
            "injury_id": "injury-1",
            "phase": "시작",
            "satisfied_treatment_conditions": recorded_conditions,
        },
        result="위조된 치료 시작",
        information_visibility=visibility,
    )
    forged = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump(),
        "events": [event.model_dump()],
    })
    with pytest.raises(ValueError, match="start evidence"):
        complete_injury_treatment(
            forged, character_id="player", injury_id="injury-1",
            event_id="treatment-complete", occurred_at="서기 900년 1월 2일 축시",
            current_shijin=1,
        )


@pytest.mark.parametrize(
    ("severity", "duration"),
    [("경미", 1), ("중상", 6), ("중증", 18), ("위중", 36)],
)
def test_injury_treatment_cannot_complete_before_severity_duration(severity, duration):
    state = begin(with_treatment_evidence(treatment_state(severity=severity)))
    early_tick = 1 + duration - 1
    early_state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": early_tick,
    })
    with pytest.raises(ValueError, match="minimum treatment duration"):
        complete_injury_treatment(
            early_state, character_id="player", injury_id="injury-1",
            event_id="too-early", occurred_at=format_world_datetime(early_tick),
            current_shijin=early_tick,
        )

    completion_tick = 1 + duration
    ready_state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": completion_tick,
    })
    completed = complete_injury_treatment(
        ready_state, character_id="player", injury_id="injury-1",
        event_id="on-time", occurred_at=format_world_datetime(completion_tick),
        current_shijin=completion_tick,
    )
    assert completed.player.injuries[0]["status"] == "회복"
