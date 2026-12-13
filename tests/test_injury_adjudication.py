import pytest

from app.domain.models import CharacterRecord, InjuryRecord, CombatActionRecord
from app.services.injury_adjudication import (
    adjudicate_combat_injury, calculate_injury_stat_penalties,
    calculate_status_effects, calculate_active_combat_stat_penalties, apply_status_mp_cost,
)


def character(injuries=None):
    return CharacterRecord(
        character_id="target",
        name="대상",
        hp=100,
        max_hp=100,
        injuries=injuries or [],
    )


def adjudicate(target, *, damage, critical=False, injury_roll=1, body_part_roll=1):
    return adjudicate_combat_injury(
        target,
        damage=damage,
        critical=critical,
        injury_roll=injury_roll,
        body_part_roll=body_part_roll,
        action_id="action-1",
        combat_event_id="combat-event-1",
        occurred_at="서기 900년 1월 1일 자시",
        occurred_at_shijin=0,
        location="test-location",
        attacker_id="attacker",
        attacker_name="공격자",
    )


def test_severe_head_hit_records_injury_event_and_incapacitation():
    updated, event = adjudicate(character(), damage=60, critical=True)
    injury = InjuryRecord.model_validate(updated.injuries[0])
    assert injury.body_part == "머리"
    assert injury.severity == "위중"
    assert injury.incapacitated is True
    assert injury.cause_event_id == "combat-event-1"
    assert event.event_type == "부상 발생"
    assert event.conditions["injury_roll"] == 1
    assert event.conditions["body_part_roll"] == 1


def test_damage_below_threshold_does_not_create_injury():
    updated, event = adjudicate(character(), damage=11)
    assert updated.injuries == []
    assert event is None


def test_injury_roll_must_pass_damage_scaled_chance():
    updated, event = adjudicate(character(), damage=20, injury_roll=99)
    assert updated.injuries == []
    assert event is None


def test_repeated_hit_to_same_body_part_worsens_active_injury():
    previous = {
        "injury_id": "old-injury",
        "name": "왼팔 중상 부상",
        "severity": "중상",
        "body_part": "왼팔",
        "status": "진행중",
    }
    updated, event = adjudicate(
        character([previous]), damage=15, body_part_roll=50,
    )
    injury = InjuryRecord.model_validate(updated.injuries[-1])
    assert injury.body_part == "왼팔"
    assert injury.severity == "중증"
    assert event.conditions["severity"] == "중증"


@pytest.mark.parametrize("roll", [0, 101, True, "1"])
def test_invalid_d100_evidence_is_rejected(roll):
    with pytest.raises(ValueError, match="D100"):
        adjudicate(character(), damage=30, injury_roll=roll)


def test_legacy_unstructured_injury_notes_are_preserved_and_do_not_break_adjudication():
    updated, event = adjudicate(character([{"name": "과거 기록 메모"}]), damage=60)
    assert updated.injuries[0] == {"name": "과거 기록 메모"}
    assert len(updated.injuries) == 2
    assert event is not None



def test_active_injury_applies_body_part_stat_penalty():
    updated, _ = adjudicate(
        character(), damage=30, critical=False, injury_roll=1, body_part_roll=80,
    )
    injury = InjuryRecord.model_validate(updated.injuries[-1])
    assert injury.body_part == "왼다리"
    assert injury.effects == {
        "stat_penalties": {"AGI": 2},
        "complication": "출혈",
        "hp_per_shijin": -1,
    }
    assert injury.treatment_conditions == ["의원의 진찰", "지혈 처치"]
    assert calculate_injury_stat_penalties(updated) == {"AGI": 2}


def test_recovered_injury_no_longer_applies_stat_penalty():
    recovered = {
        "injury_id": "recovered",
        "name": "회복한 다리 부상",
        "severity": "중상",
        "body_part": "왼다리",
        "effects": {"stat_penalties": {"AGI": 2}},
        "status": "회복",
    }
    assert calculate_injury_stat_penalties(character([recovered])) == {}


def test_multiple_injuries_use_strongest_penalty_without_double_counting():
    injuries = [
        {
            "injury_id": "left-arm",
            "name": "왼팔 부상",
            "severity": "중상",
            "body_part": "왼팔",
            "effects": {"stat_penalties": {"STR": 2}},
            "status": "진행중",
        },
        {
            "injury_id": "right-arm",
            "name": "오른팔 부상",
            "severity": "중증",
            "body_part": "오른팔",
            "effects": {"stat_penalties": {"STR": 3}},
            "status": "치료중",
        },
    ]
    assert calculate_injury_stat_penalties(character(injuries)) == {"STR": 3}


def test_invalid_structured_injury_penalty_data_is_rejected():
    injury = {
        "injury_id": "bad-penalty",
        "name": "잘못된 부상",
        "severity": "중상",
        "body_part": "왼다리",
        "effects": {"stat_penalties": {"AGI": -1}},
        "status": "진행중",
    }
    with pytest.raises(ValueError, match="non-negative integer"):
        calculate_injury_stat_penalties(character([injury]))



def test_status_effects_stack_explicit_ap_and_mp_costs_and_max_stat_penalties():
    target = CharacterRecord(
        character_id="target",
        name="대상",
        hp=100,
        max_hp=100,
        status_conditions=[
            {
                "condition_id": "poison",
                "name": "독",
                "duration_unit": "영구",
                "effects": {
                    "stat_penalties": {"AGI": 2, "SENSE": 1},
                    "ap_cost_increase": 1,
                    "mp_cost_percent": 50,
                },
            },
            {
                "condition_id": "sealing",
                "name": "내공 봉쇄",
                "duration_unit": "영구",
                "effects": {
                    "stat_penalties": {"AGI": 3},
                    "ap_cost_increase": 2,
                    "mp_cost_percent": 100,
                },
            },
        ],
    )
    effects = calculate_status_effects(target)
    assert effects == {
        "stat_penalties": {"AGI": 3, "SENSE": 1},
        "ap_cost_increase": 3,
        "mp_cost_percent": 150,
        "qi_circulation_blocked": False,
    }
    assert apply_status_mp_cost(target, 11) == 28


def test_status_stat_penalties_combine_with_injury_by_strongest_effect():
    injury = {
        "injury_id": "leg-injury",
        "name": "다리 부상",
        "severity": "중상",
        "body_part": "왼다리",
        "effects": {"stat_penalties": {"AGI": 2}},
        "status": "진행중",
    }
    target = CharacterRecord(
        character_id="target",
        name="대상",
        injuries=[injury],
        status_conditions=[{
            "condition_id": "slowed",
            "name": "둔화",
            "duration_unit": "영구",
            "effects": {"stat_penalties": {"AGI": 3}},
        }],
    )
    assert calculate_active_combat_stat_penalties(target) == {"AGI": 3}


def test_status_effect_model_rejects_invalid_ap_and_mp_costs():
    with pytest.raises(ValueError, match="AP cost increase"):
        CharacterRecord(
            character_id="target",
            name="대상",
            status_conditions=[{
                "condition_id": "bad-ap",
                "name": "잘못된 상태",
                "duration_unit": "영구",
                "effects": {"ap_cost_increase": -1},
            }],
        )
    with pytest.raises(ValueError, match="MP cost percent"):
        CharacterRecord(
            character_id="target",
            name="대상",
            status_conditions=[{
                "condition_id": "bad-mp",
                "name": "잘못된 상태",
                "duration_unit": "영구",
                "effects": {"mp_cost_percent": 201},
            }],
        )



def test_combat_action_ledger_allows_status_adjusted_evasion_ap_cost():
    action = CombatActionRecord(
        action_id="action",
        encounter_id="encounter",
        actor_id="attacker",
        target_id="defender",
        martial_art_id="art",
        technique_id="technique",
        round_number=1,
        occurred_at_shijin=1,
        ap_spent=1,
        mp_spent=0,
        defender_ap_spent=3,
        hit_roll=10,
        critical_roll=None,
        evasion_selected=True,
        evasion_roll=99,
        evasion_attempted=True,
        evasion_succeeded=True,
        hit=True,
        critical=False,
        damage=0,
        result="회피 성공",
        event_id="event",
    )
    assert action.defender_ap_spent == 3



def test_explicit_qi_circulation_block_is_aggregated_from_active_statuses():
    target = CharacterRecord(
        character_id="target",
        name="대상",
        status_conditions=[{
            "condition_id": "sealed",
            "name": "기혈 운행 차단",
            "duration_unit": "영구",
            "effects": {"qi_circulation_blocked": True},
        }],
    )
    assert calculate_status_effects(target)["qi_circulation_blocked"] is True



@pytest.mark.parametrize(
    ("damage", "critical", "body_part_roll", "expected_severity", "expected_complication", "expected_hp_delta"),
    [
        (30, False, 50, "중상", "출혈", -1),
        (40, False, 20, "중증", "내상", -2),
        (60, True, 20, "위중", "장기 손상", -3),
        (40, False, 1, "중증", "내상", -1),
    ],
)
def test_combat_injury_derives_complication_and_ongoing_damage_from_site_and_severity(
    damage, critical, body_part_roll, expected_severity, expected_complication, expected_hp_delta,
):
    updated, event = adjudicate(
        character(),
        damage=damage,
        critical=critical,
        body_part_roll=body_part_roll,
    )
    injury = InjuryRecord.model_validate(updated.injuries[-1])
    assert injury.severity == expected_severity
    assert injury.effects["complication"] == expected_complication
    assert injury.effects["hp_per_shijin"] == expected_hp_delta
    assert event.conditions["complication"] == expected_complication
    assert event.conditions["hp_per_shijin"] == expected_hp_delta
    assert injury.treatment_conditions[0] == "의원의 진찰"


def test_unknown_vitals_record_complication_without_inventing_hp_loss():
    target = CharacterRecord(character_id="target", name="대상", max_hp=100)
    updated, _ = adjudicate(target, damage=40, body_part_roll=20)
    injury = InjuryRecord.model_validate(updated.injuries[-1])
    assert injury.effects["complication"] == "내상"
    assert "hp_per_shijin" not in injury.effects
