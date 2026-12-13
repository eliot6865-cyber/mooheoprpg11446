"""Authenticated player injury actions require a present, available medical NPC."""

import pytest

from app.domain.models import CharacterRecord, GameState
from app.services.player_injury_actions import PlayerInjuryActions
from app.services.session import GameSession


def make_session(*, doctor_location="clinic", occupation="의원", doctor_hp=100):
    injury = {
        "injury_id": "injury-leg-1",
        "name": "왼다리 중상 부상",
        "severity": "중상",
        "body_part": "왼다리",
        "effects": {"complication": "출혈", "hp_per_shijin": -1},
        "treatment_conditions": ["의원의 진찰", "지혈 처치"],
        "status": "진행중",
        "incapacitated": False,
    }
    player = CharacterRecord(
        character_id="player",
        name="주인공",
        hp=80,
        max_hp=100,
        location="clinic",
        injuries=[injury],
    )
    doctor = CharacterRecord(
        character_id="doctor",
        name="의원",
        hp=doctor_hp,
        max_hp=100,
        location=doctor_location,
        occupation=occupation,
    )
    return GameSession(GameState(player=player, npcs=[doctor], world_tick_shijin=0))


def test_medical_npc_records_only_declared_conditions_and_treatment_starts_after_all():
    session = make_session()
    actions = PlayerInjuryActions(session)

    actions.record_medical_treatment_condition(
        "injury-leg-1", "의원의 진찰", expected_world_tick=0,
    )
    state = session.snapshot()
    assert state.player.injuries[0]["satisfied_treatment_conditions"] == ["의원의 진찰"]
    assert state.events[-1].actor_id == "doctor"
    assert state.events[-1].event_type == "의원의 진찰"
    assert state.events[-1].related_entities == ["player", "injury-leg-1", "doctor"]

    with pytest.raises(ValueError, match="not declared"):
        actions.record_medical_treatment_condition(
            "injury-leg-1", "임의 완치", expected_world_tick=0,
        )
    with pytest.raises(ValueError, match="lack linked event evidence"):
        actions.begin_treatment("injury-leg-1", expected_world_tick=0)

    actions.record_medical_treatment_condition(
        "injury-leg-1", "지혈 처치", expected_world_tick=0,
    )
    actions.begin_treatment("injury-leg-1", expected_world_tick=0)
    final = session.snapshot()
    assert final.player.injuries[0]["status"] == "치료중"
    assert set(final.player.injuries[0]["satisfied_treatment_conditions"]) == {
        "의원의 진찰", "지혈 처치",
    }
    assert final.events[-1].event_type == "부상 치료"
    assert final.events[-1].conditions["phase"] == "시작"


@pytest.mark.parametrize(
    ("doctor_location", "occupation", "doctor_hp"),
    [
        ("elsewhere", "의원", 100),
        ("clinic", "상인", 100),
        ("clinic", "의원", 0),
    ],
)
def test_medical_condition_rejected_without_available_local_doctor(
    doctor_location, occupation, doctor_hp,
):
    session = make_session(
        doctor_location=doctor_location,
        occupation=occupation,
        doctor_hp=doctor_hp,
    )
    with pytest.raises(ValueError, match="no available medical NPC"):
        PlayerInjuryActions(session).record_medical_treatment_condition(
            "injury-leg-1", "의원의 진찰", expected_world_tick=0,
        )


def test_medical_condition_rejects_duplicate_and_stale_world_tick():
    session = make_session()
    actions = PlayerInjuryActions(session)
    actions.record_medical_treatment_condition(
        "injury-leg-1", "의원의 진찰", expected_world_tick=0,
    )
    with pytest.raises(ValueError, match="already been recorded"):
        actions.record_medical_treatment_condition(
            "injury-leg-1", "의원의 진찰", expected_world_tick=0,
        )
    with pytest.raises(ValueError, match="world clock changed"):
        actions.record_medical_treatment_condition(
            "injury-leg-1", "지혈 처치", expected_world_tick=1,
        )


def test_treatment_cannot_begin_after_the_local_medical_npc_leaves():
    session = make_session()
    actions = PlayerInjuryActions(session)
    actions.record_medical_treatment_condition(
        "injury-leg-1", "의원의 진찰", expected_world_tick=0,
    )
    actions.record_medical_treatment_condition(
        "injury-leg-1", "지혈 처치", expected_world_tick=0,
    )

    def move_doctor(state):
        moved = state.npcs[0].model_copy(update={"location": "elsewhere"})
        return GameState.model_validate({
            **state.model_dump(),
            "npcs": [moved.model_dump()],
        })

    session.apply(move_doctor, expected_world_tick=0)
    with pytest.raises(ValueError, match="no available medical NPC"):
        actions.begin_treatment("injury-leg-1", expected_world_tick=0)
    assert session.snapshot().player.injuries[0]["status"] == "진행중"
