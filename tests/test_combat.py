from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.rules.combat import (
    CultivationPosition,
    CultivationRealm,
    CultivationSubstage,
    WeaponAffinityGrade,
    calculate_weapon_affinity_damage,
    classify_weapon_affinity_roll,
    calculate_weapon_affinity_hit_threshold,
    resolve_weapon_affinity_grade,
    calculate_attack_damage,
    calculate_round_ap,
    calculate_total_manual_defense,
    resolve_damage_after_defense,
    spend_action_points,
    spend_action_resources,
    spend_counter_resources,
    validate_technique_ap_cost,
    resolve_attack_with_evasion,
    apply_passive_defense_upkeep,
    resolve_status_recovery_attempt,
    spend_defense_activation_resources,
)


def pos(realm, substage):
    return CultivationPosition(realm, substage)


def test_equal_cultivation_position_grants_two_ap_each():
    assert calculate_round_ap(
        pos(CultivationRealm.SAMRYU, CultivationSubstage.BEGINNER),
        pos(CultivationRealm.SAMRYU, CultivationSubstage.BEGINNER),
    ) == (2, 2)


def test_ap_uses_continuous_substage_rank_across_major_realms():
    first = pos(CultivationRealm.SAMRYU, CultivationSubstage.PEAK)
    second = pos(CultivationRealm.IRYU, CultivationSubstage.BEGINNER)
    assert calculate_round_ap(first, second) == (2, 3)


def test_ap_difference_counts_all_intervening_substages():
    lower = pos(CultivationRealm.SAMRYU, CultivationSubstage.BEGINNER)
    higher = pos(CultivationRealm.IRYU, CultivationSubstage.PEAK)
    assert calculate_round_ap(lower, higher) == (2, 7)


def test_higher_first_argument_receives_higher_ap():
    lower = pos(CultivationRealm.ILLYU, CultivationSubstage.MATURE)
    higher = pos(CultivationRealm.JEOLJEONG, CultivationSubstage.BEGINNER)
    assert calculate_round_ap(higher, lower) == (4, 2)


def test_attack_damage_uses_martial_art_and_technique_mastery():
    assert calculate_attack_damage(100, 2, False, 3, False, 1, False) == 106


def test_manual_defense_adds_base_dur_to_manual_defense_bonus():
    result = calculate_total_manual_defense(100, "기본", 1, False, 1, False)
    assert result == Decimal("209.242")


def test_final_damage_keeps_ten_percent_floor_after_defense():
    assert resolve_damage_after_defense(100, 100, 200) == Decimal("10.0")


def test_fractional_critical_damage_can_pass_through_defense():
    assert resolve_damage_after_defense(Decimal("159.0"), 100, 20) == Decimal("139.0")


def test_ap_spend_rejects_missing_or_insufficient_cost():
    assert spend_action_points(2, 1) == 1
    with pytest.raises(ValueError, match="not specified"):
        validate_technique_ap_cost(None)
    with pytest.raises(ValueError, match="insufficient AP"):
        spend_action_points(1, 2)


def test_weapon_affinity_grade_modifiers_are_bounded():
    assert calculate_weapon_affinity_hit_threshold(56, WeaponAffinityGrade.DULL) == 60
    assert calculate_weapon_affinity_hit_threshold(56, WeaponAffinityGrade.ABSOLUTE) == 52
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.DULL) == 97
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.POOR) == 98
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.AVERAGE) == 100
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.GOOD) == 101
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.EXCELLENT) == 101
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.NATURAL) == 102
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.ABSOLUTE) == 103


def test_weapon_affinity_d100_uses_the_seven_canonical_bands():
    assert classify_weapon_affinity_roll(1) is WeaponAffinityGrade.DULL
    assert classify_weapon_affinity_roll(20) is WeaponAffinityGrade.DULL
    assert classify_weapon_affinity_roll(21) is WeaponAffinityGrade.POOR
    assert classify_weapon_affinity_roll(40) is WeaponAffinityGrade.POOR
    assert classify_weapon_affinity_roll(41) is WeaponAffinityGrade.AVERAGE
    assert classify_weapon_affinity_roll(60) is WeaponAffinityGrade.AVERAGE
    assert classify_weapon_affinity_roll(61) is WeaponAffinityGrade.GOOD
    assert classify_weapon_affinity_roll(75) is WeaponAffinityGrade.GOOD
    assert classify_weapon_affinity_roll(76) is WeaponAffinityGrade.EXCELLENT
    assert classify_weapon_affinity_roll(90) is WeaponAffinityGrade.EXCELLENT
    assert classify_weapon_affinity_roll(91) is WeaponAffinityGrade.NATURAL
    assert classify_weapon_affinity_roll(99) is WeaponAffinityGrade.NATURAL
    assert classify_weapon_affinity_roll(100) is WeaponAffinityGrade.ABSOLUTE

def test_weapon_affinity_resolves_only_the_weapon_family_used_by_the_technique():
    character = SimpleNamespace(
        weapon_affinity=None,
        weapon_affinities=[
            SimpleNamespace(weapon_type="검", grade="절대 적성"),
            SimpleNamespace(weapon_type="도", grade="둔함"),
        ],
    )
    single_weapon_art = SimpleNamespace(compatible_weapons=["검"])
    ambiguous_art = SimpleNamespace(compatible_weapons=["검", "도"])
    implicit_technique = SimpleNamespace(weapon_type=None, effects=None, conditions=None)
    explicit_technique = SimpleNamespace(weapon_type="도", effects=None, conditions=None)

    assert resolve_weapon_affinity_grade(character, single_weapon_art, implicit_technique) == "절대 적성"
    assert resolve_weapon_affinity_grade(character, ambiguous_art, implicit_technique) is None
    assert resolve_weapon_affinity_grade(character, ambiguous_art, explicit_technique) == "둔함"


def test_weapon_affinity_is_applied_inside_attack_resolution():
    from app.rules.combat import resolve_attack

    result = resolve_attack(
        hit_roll=55,
        critical_roll=100,
        hit_threshold=56,
        attacker_agi=0,
        attacker_sense=0,
        base_damage=100,
        martial_realm_stars=1,
        martial_realm_mastered=False,
        overall_mastery_stars=1,
        overall_mastered=False,
        technique_mastery_stars=1,
        technique_mastered=False,
        target_defense=0,
        weapon_affinity=WeaponAffinityGrade.ABSOLUTE,
    )
    assert result.hit is True
    assert result.critical is False
    # The +3% absolute weapon aptitude damage modifier applies after mastery.
    assert result.calculated_attack_damage == 106
    assert result.final_damage == 106

def test_neutral_affinity_keeps_base_damage_unchanged():
    assert calculate_weapon_affinity_damage(100, WeaponAffinityGrade.AVERAGE) == 100


def test_manual_defense_mastery_adds_twenty_five_percent_per_mastered_track():
    result = calculate_total_manual_defense(100, "기본", 1, True, 1, True)
    assert result == Decimal("269.354500")


def test_attack_pipeline_applies_critical_before_normal_defense():
    from app.rules.combat import resolve_attack

    result = resolve_attack(
        hit_roll=56,
        critical_roll=11,
        hit_threshold=56,
        attacker_agi=50,
        attacker_sense=40,
        base_damage=100,
        martial_realm_stars=2,
        martial_realm_mastered=False,
        overall_mastery_stars=3,
        overall_mastered=False,
        technique_mastery_stars=1,
        technique_mastered=False,
        target_defense=20,
    )
    assert result.hit is True
    assert result.critical is True
    assert result.calculated_attack_damage == Decimal("159.0")
    assert result.final_damage == Decimal("139.0")


def test_attack_pipeline_does_not_roll_critical_on_a_miss():
    from app.rules.combat import resolve_attack

    result = resolve_attack(
        hit_roll=55,
        critical_roll=None,
        hit_threshold=56,
        attacker_agi=50,
        attacker_sense=40,
        base_damage=100,
        martial_realm_stars=2,
        martial_realm_mastered=False,
        overall_mastery_stars=3,
        overall_mastered=False,
        technique_mastery_stars=1,
        technique_mastered=False,
        target_defense=20,
    )
    assert result.hit is False
    assert result.critical is False
    assert result.final_damage == Decimal("0")



def test_action_ap_and_mp_are_spent_atomically():
    assert spend_action_resources(2, 30, 1, 10) == (1, 20)
    assert spend_action_resources(0, 30, 0, 10) == (0, 20)


def test_action_resource_spend_rejects_missing_or_insufficient_costs():
    with pytest.raises(ValueError, match="explicitly specified"):
        spend_action_resources(2, 30, 1, None)
    with pytest.raises(ValueError, match="insufficient AP"):
        spend_action_resources(0, 30, 1, 10)
    with pytest.raises(ValueError, match="insufficient MP"):
        spend_action_resources(2, 5, 1, 10)
    with pytest.raises(ValueError):
        spend_action_resources(2, 30, True, 10)



def test_special_counter_requires_successful_block_and_spends_one_ap():
    assert spend_counter_resources(
        block_or_parry_succeeded=True,
        current_ap=2,
        current_mp=20,
        counter_mp_cost=5,
        counter_chain_depth=0,
    ) == (1, 15, 1)


def test_counter_counter_is_allowed_once_then_chain_stops():
    assert spend_counter_resources(
        block_or_parry_succeeded=True,
        current_ap=2,
        current_mp=10,
        counter_mp_cost=3,
        counter_chain_depth=1,
    ) == (1, 7, 2)
    with pytest.raises(ValueError, match="limit"):
        spend_counter_resources(
            block_or_parry_succeeded=True,
            current_ap=1,
            current_mp=10,
            counter_mp_cost=3,
            counter_chain_depth=2,
        )


def test_counter_rejects_failed_defense_missing_mp_cost_and_insufficient_ap():
    base = {
        "current_ap": 1,
        "current_mp": 10,
        "counter_mp_cost": 3,
        "counter_chain_depth": 0,
    }
    with pytest.raises(ValueError, match="successful block or parry"):
        spend_counter_resources(block_or_parry_succeeded=False, **base)
    with pytest.raises(ValueError, match="not specified"):
        spend_counter_resources(block_or_parry_succeeded=True, **{**base, "counter_mp_cost": None})
    with pytest.raises(ValueError, match="insufficient AP"):
        spend_counter_resources(block_or_parry_succeeded=True, **{**base, "current_ap": 0})



def _evasion_attack_args():
    return {
        "hit_roll": 56,
        "critical_roll": None,
        "hit_threshold": 56,
        "attacker_agi": 0,
        "attacker_sense": 0,
        "base_damage": 100,
        "martial_realm_stars": 1,
        "martial_realm_mastered": False,
        "overall_mastery_stars": 1,
        "overall_mastered": False,
        "technique_mastery_stars": 1,
        "technique_mastered": False,
        "target_defense": 0,
        "defender_agi": 0,
        "defender_sense": 0,
        "movement_mastery_stars": 1,
        "movement_mastered": False,
        "defender_current_ap": 2,
        "evasion_selected": True,
        "evasion_roll": 56,
    }


def test_successful_independent_evasion_spends_one_ap_and_prevents_damage():
    result = resolve_attack_with_evasion(**_evasion_attack_args())
    assert result.attack.hit is True
    assert result.evasion_attempted is True
    assert result.evasion_succeeded is True
    assert result.defender_ap_remaining == 1
    assert result.attack.final_damage == Decimal("0")
    assert result.attack.critical is False


def test_failed_independent_evasion_spends_ap_then_attack_damage_resolves():
    args = {**_evasion_attack_args(), "evasion_roll": 54, "critical_roll": 100}
    result = resolve_attack_with_evasion(**args)
    assert result.evasion_attempted is True
    assert result.evasion_succeeded is False
    assert result.defender_ap_remaining == 1
    assert result.attack.final_damage == 103


def test_missed_attack_does_not_spend_evasion_ap():
    args = {
        **_evasion_attack_args(),
        "hit_roll": 55,
        "evasion_roll": None,
    }
    result = resolve_attack_with_evasion(**args)
    assert result.attack.hit is False
    assert result.evasion_attempted is False
    assert result.evasion_succeeded is None
    assert result.defender_ap_remaining == 2


def test_evasion_requires_ap_and_rejects_missing_roll_after_hit():
    with pytest.raises(ValueError, match="insufficient AP"):
        resolve_attack_with_evasion(
            **{**_evasion_attack_args(), "defender_current_ap": 0}
        )
    with pytest.raises(ValueError, match="D100 result is required"):
        resolve_attack_with_evasion(
            **{**_evasion_attack_args(), "evasion_roll": None}
        )



@pytest.mark.parametrize("bad_damage", [True, float("nan"), float("inf")])
def test_weapon_affinity_damage_rejects_invalid_numeric_values(bad_damage):
    with pytest.raises(ValueError):
        calculate_weapon_affinity_damage(bad_damage, WeaponAffinityGrade.AVERAGE)



def test_passive_defense_pays_upkeep_each_turn_without_action_points():
    assert apply_passive_defense_upkeep(
        passive_defense_active=True,
        current_mp=20,
        upkeep_mp_cost=5,
    ) == (True, 15)


def test_passive_defense_ends_without_partial_payment_when_mp_is_insufficient():
    assert apply_passive_defense_upkeep(
        passive_defense_active=True,
        current_mp=4,
        upkeep_mp_cost=5,
    ) == (False, 4)


def test_passive_defense_ends_when_circulation_or_interruption_condition_fails():
    assert apply_passive_defense_upkeep(
        passive_defense_active=True,
        current_mp=20,
        upkeep_mp_cost=5,
        conditions_allow=False,
    ) == (False, 20)


def test_inactive_passive_defense_does_not_consume_mp_or_reactivate():
    assert apply_passive_defense_upkeep(
        passive_defense_active=False,
        current_mp=20,
        upkeep_mp_cost=5,
    ) == (False, 20)


def test_passive_defense_requires_explicit_upkeep_cost():
    with pytest.raises(ValueError, match="not specified"):
        apply_passive_defense_upkeep(
            passive_defense_active=True,
            current_mp=20,
            upkeep_mp_cost=None,
        )



def test_special_counter_requires_one_ap_to_remain_after_spending():
    with pytest.raises(ValueError, match="at least one AP must remain"):
        spend_counter_resources(
            block_or_parry_succeeded=True,
            current_ap=1,
            current_mp=10,
            counter_mp_cost=3,
            counter_chain_depth=0,
        )



def test_status_recovery_attempt_spends_one_ap_and_resets_on_success():
    result = resolve_status_recovery_attempt(
        current_ap=2,
        failed_attempts=0,
        d100_roll=30,
    )
    assert result.succeeded is True
    assert result.success_chance_percent == 30
    assert result.remaining_ap == 1
    assert result.failed_attempts == 0


def test_status_recovery_failure_spends_only_ap_and_increases_next_chance():
    result = resolve_status_recovery_attempt(
        current_ap=2,
        failed_attempts=0,
        d100_roll=31,
    )
    assert result.succeeded is False
    assert result.success_chance_percent == 30
    assert result.remaining_ap == 1
    assert result.failed_attempts == 1
    next_result = resolve_status_recovery_attempt(
        current_ap=2,
        failed_attempts=result.failed_attempts,
        d100_roll=40,
    )
    assert next_result.succeeded is True
    assert next_result.success_chance_percent == 40
    assert next_result.failed_attempts == 0


def test_status_recovery_caps_success_chance_at_eighty_percent():
    result = resolve_status_recovery_attempt(
        current_ap=1,
        failed_attempts=99,
        d100_roll=80,
    )
    assert result.success_chance_percent == 80
    assert result.succeeded is True
    assert result.remaining_ap == 0



def test_defense_activation_spends_one_ap_and_explicit_initial_mp():
    assert spend_defense_activation_resources(
        current_ap=2,
        current_mp=30,
        initial_mp_cost=12,
    ) == (1, 18)


def test_defense_activation_requires_explicit_mp_and_sufficient_resources():
    with pytest.raises(ValueError, match="not specified"):
        spend_defense_activation_resources(
            current_ap=2,
            current_mp=30,
            initial_mp_cost=None,
        )
    with pytest.raises(ValueError, match="insufficient AP"):
        spend_defense_activation_resources(
            current_ap=0,
            current_mp=30,
            initial_mp_cost=12,
        )
    with pytest.raises(ValueError, match="insufficient MP"):
        spend_defense_activation_resources(
            current_ap=2,
            current_mp=5,
            initial_mp_cost=12,
        )



@pytest.mark.parametrize("bad_critical", [0, 1, "false", "true"])
def test_attack_damage_rejects_non_boolean_critical_flag(bad_critical):
    with pytest.raises(ValueError, match="critical must be boolean"):
        calculate_attack_damage(
            base_damage=100,
            martial_realm_stars=1,
            martial_realm_mastered=False,
            overall_mastery_stars=1,
            overall_mastered=False,
            technique_mastery_stars=1,
            technique_mastered=False,
            critical=bad_critical,
        )

def test_retreat_chance_accounts_for_agility_footwork_injury_route_and_pursuit():
    from app.rules.combat import calculate_retreat_success_chance

    baseline = calculate_retreat_success_chance(
        actor_agility=50,
        pursuer_agility=50,
        actor_movement_mastery_stars=0,
        pursuer_movement_mastery_stars=0,
        actor_movement_mastered=False,
        pursuer_movement_mastered=False,
        actor_agility_injury_penalty=0,
        pursuer_agility_injury_penalty=0,
        route_travel_time_shijin=1,
        route_distance_li=5,
        pursuer_count=1,
    )
    advantaged = calculate_retreat_success_chance(
        actor_agility=70,
        pursuer_agility=50,
        actor_movement_mastery_stars=3,
        pursuer_movement_mastery_stars=1,
        actor_movement_mastered=True,
        pursuer_movement_mastered=False,
        actor_agility_injury_penalty=0,
        pursuer_agility_injury_penalty=0,
        route_travel_time_shijin=1,
        route_distance_li=5,
        pursuer_count=1,
    )
    burdened = calculate_retreat_success_chance(
        actor_agility=50,
        pursuer_agility=50,
        actor_movement_mastery_stars=0,
        pursuer_movement_mastery_stars=0,
        actor_movement_mastered=False,
        pursuer_movement_mastered=False,
        actor_agility_injury_penalty=2,
        pursuer_agility_injury_penalty=0,
        route_travel_time_shijin=4,
        route_distance_li=30,
        pursuer_count=3,
    )
    assert baseline == 49
    assert advantaged > baseline
    assert burdened < baseline


@pytest.mark.parametrize("overrides", [
    {"actor_agility": True},
    {"pursuer_agility_injury_penalty": True},
    {"actor_movement_mastery_stars": 11},
    {"actor_movement_mastered": 1},
    {"route_travel_time_shijin": 0},
    {"route_distance_li": 0},
    {"route_distance_li": float("inf")},
    {"pursuer_count": 0},
])
def test_retreat_chance_rejects_invalid_inputs(overrides):
    from app.rules.combat import calculate_retreat_success_chance

    values = {
        "actor_agility": 50,
        "pursuer_agility": 50,
        "actor_movement_mastery_stars": 0,
        "pursuer_movement_mastery_stars": 0,
        "actor_movement_mastered": False,
        "pursuer_movement_mastered": False,
        "actor_agility_injury_penalty": 0,
        "pursuer_agility_injury_penalty": 0,
        "route_travel_time_shijin": 1,
        "route_distance_li": 5,
        "pursuer_count": 1,
    }
    values.update(overrides)
    with pytest.raises(ValueError):
        calculate_retreat_success_chance(**values)
