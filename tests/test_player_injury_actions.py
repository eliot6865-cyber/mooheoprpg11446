"""Authenticated player injury actions require a present, available medical NPC."""

import pytest
from pydantic import ValidationError

from app.domain.models import CharacterRecord, EventRecord, GameState, ItemRecord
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



def session_with_treatment_item(*, holder="player", owner="player", location="clinic",
                                effect=None, quantity=1):
    session = make_session()
    item = ItemRecord(
        item_id="hemostatic-herb",
        category="약재",
        name="지혈 약재",
        quantity=quantity,
        weight=1,
        owner_id=owner,
        holder_id=holder,
        current_location=location,
        effect=effect if effect is not None else {"treatment_conditions": ["지혈 처치"]},
        acquisition_event_id="hemostatic-herb:acquired",
    )
    acquisition = EventRecord(
        event_id="hemostatic-herb:acquired",
        occurred_at="900-01-01T23:00",
        location="clinic",
        cause="약재 획득",
        related_entities=["player", "hemostatic-herb"],
        actor_id="player",
        event_type="물품 획득",
        result="지혈 약재 획득",
    )
    session.apply(lambda state: state.model_copy(update={
        "items": [item], "events": [*state.events, acquisition],
    }), expected_world_tick=0)
    return session


def test_treatment_item_consumption_records_medical_evidence_and_decrements_stack():
    session = session_with_treatment_item(quantity=2)
    updated = PlayerInjuryActions(session).use_treatment_item(
        "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
    )
    assert updated.items[0].quantity == 1
    assert updated.player.injuries[0]["satisfied_treatment_conditions"] == ["지혈 처치"]
    event = updated.events[-1]
    assert event.actor_id == "doctor"
    assert event.related_entities == ["player", "injury-leg-1", "doctor", "hemostatic-herb"]
    assert event.conditions["quantity_consumed"] == 1


def test_last_treatment_item_is_removed_and_duplicate_condition_cannot_consume_again():
    session = session_with_treatment_item(quantity=1)
    actions = PlayerInjuryActions(session)
    actions.use_treatment_item("injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0)
    assert session.snapshot().items == []
    with pytest.raises(ValueError, match="already been recorded"):
        actions.use_treatment_item("injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0)


@pytest.mark.parametrize(
    ("holder", "owner", "location", "effect", "message"),
    [
        ("doctor", "player", "clinic", {"treatment_conditions": ["지혈 처치"]}, "currently hold"),
        ("player", "doctor", "clinic", {"treatment_conditions": ["지혈 처치"]}, "own or be authorized"),
        ("player", "player", "elsewhere", {"treatment_conditions": ["지혈 처치"]}, "current location"),
        ("player", "player", "clinic", {"treatment_conditions": ["내상 진찰"]}, "does not explicitly support"),
        ("player", "player", "clinic", {}, "does not explicitly support"),
    ],
)
def test_treatment_item_rejects_wrong_custody_location_or_effect(
    holder, owner, location, effect, message,
):
    session = session_with_treatment_item(
        holder=holder, owner=owner, location=location, effect=effect,
    )
    with pytest.raises(ValueError, match=message):
        PlayerInjuryActions(session).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
        )
    assert session.snapshot().items[0].quantity == 1
    assert session.snapshot().player.injuries[0].get("satisfied_treatment_conditions", []) == []


def test_treatment_item_rejects_stale_world_tick_without_consumption():
    session = session_with_treatment_item()
    with pytest.raises(ValueError, match="world clock changed"):
        PlayerInjuryActions(session).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=1,
        )
    assert session.snapshot().items[0].quantity == 1



def test_treatment_item_applies_only_explicit_hp_restore_and_caps_at_maximum():
    session = session_with_treatment_item(
        effect={"treatment_conditions": ["지혈 처치"], "hp_restore": 50},
    )
    updated = PlayerInjuryActions(session).use_treatment_item(
        "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
    )
    assert updated.player.hp == 100
    assert updated.player.injuries[0]["status"] == "진행중"
    assert updated.events[-1].conditions["hp_restored"] == 20
    assert updated.events[-1].conditions["mp_restored"] == 0


def test_treatment_item_does_not_infer_healing_and_rejects_invalid_restore_values():
    session = session_with_treatment_item()
    updated = PlayerInjuryActions(session).use_treatment_item(
        "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
    )
    assert updated.player.hp == 80
    assert updated.events[-1].conditions["hp_restored"] == 0

    invalid = session_with_treatment_item(
        effect={"treatment_conditions": ["지혈 처치"], "hp_restore": True},
    )
    with pytest.raises(ValueError, match="non-negative integer"):
        PlayerInjuryActions(invalid).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
        )
    assert invalid.snapshot().items[0].quantity == 1



def test_treatment_item_removes_only_explicitly_declared_matching_complication():
    session = session_with_treatment_item(
        effect={
            "treatment_conditions": ["지혈 처치"],
            "removes_complications": ["출혈"],
        },
    )
    updated = PlayerInjuryActions(session).use_treatment_item(
        "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
    )
    injury = updated.player.injuries[0]
    assert injury["effects"]["complication"] is None
    assert updated.events[-1].conditions["complication_removed"] == "출혈"
    assert updated.items == []


def test_treatment_item_cannot_remove_unmatched_or_invalid_complication():
    mismatch = session_with_treatment_item(
        effect={
            "treatment_conditions": ["지혈 처치"],
            "removes_complications": ["내상"],
        },
    )
    with pytest.raises(ValueError, match="does not explicitly treat"):
        PlayerInjuryActions(mismatch).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
        )
    assert mismatch.snapshot().items[0].quantity == 1
    assert mismatch.snapshot().player.injuries[0]["effects"]["complication"] == "출혈"

    invalid = session_with_treatment_item(
        effect={
            "treatment_conditions": ["지혈 처치"],
            "removes_complications": ["골절"],
        },
    )
    with pytest.raises(ValueError, match="metadata is invalid"):
        PlayerInjuryActions(invalid).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
        )
    assert invalid.snapshot().items[0].quantity == 1



@pytest.mark.parametrize("provenance", ["missing", "private", "unlinked"])
def test_treatment_item_rejects_missing_or_invalid_acquisition_evidence(provenance):
    session = session_with_treatment_item()
    def corrupt(state):
        items = list(state.items)
        events = list(state.events)
        if provenance == "missing":
            items[0] = items[0].model_copy(update={"acquisition_event_id": "missing-acquisition"})
        elif provenance == "private":
            events[-1] = events[-1].model_copy(update={"information_visibility": "비공개"})
        else:
            events[-1] = events[-1].model_copy(update={"related_entities": ["player", "another-item"]})
        return state.model_copy(update={"items": items, "events": events})
    if provenance == "missing":
        # The canonical GameState validator rejects orphaned item provenance before gameplay.
        with pytest.raises(ValidationError, match="requires an acquisition event"):
            session.apply(corrupt, expected_world_tick=0)
        assert session.snapshot().items[0].quantity == 1
        return

    session.apply(corrupt, expected_world_tick=0)
    with pytest.raises(ValueError, match="acquisition evidence"):
        PlayerInjuryActions(session).use_treatment_item(
            "injury-leg-1", "지혈 처치", "hemostatic-herb", expected_world_tick=0,
        )
    assert session.snapshot().items[0].quantity == 1
    assert session.snapshot().player.injuries[0].get("satisfied_treatment_conditions", []) == []
