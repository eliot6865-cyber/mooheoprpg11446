"""Combat helpers constrained by GAME_RULEBOOK.md.

Missing technique costs/effects remain unresolved. Weapon affinity uses only
the separately documented, user-approved modifier table.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from enum import Enum

from app.rules.calculations import (
    calculate_critical_chance_percent,
    calculate_critical_damage,
    calculate_damage,
    calculate_evasion_threshold,
    calculate_final_damage_after_defense,
    calculate_hit_threshold,
    calculate_manual_defense_bonus,
    calculate_mp_cost,
    calculate_status_recovery_chance_percent,
    validate_d100_roll,
    is_evasion_success,
    is_hit,
)


class WeaponAffinityGrade(str, Enum):
    DULL = "둔함"
    POOR = "부족"
    AVERAGE = "평균"
    GOOD = "양호"
    EXCELLENT = "우수"
    NATURAL = "천부적"
    ABSOLUTE = "절대 적성"


# Canonical weapon families listed in docs/canon/QUICK_GUIDE.md §2.1.
WEAPON_AFFINITY_TYPES = (
    "검", "도", "창", "극·월아", "봉", "쌍검", "비수·단도",
    "암기", "활·궁", "편·연병기", "부채·철선", "선장·석장",
)
WEAPON_AFFINITY_ROLL_FIELDS = {
    weapon_type: f"weapon_affinity_roll__{weapon_type}"
    for weapon_type in WEAPON_AFFINITY_TYPES
}


def resolve_weapon_affinity_grade(character, martial_art, technique):
    """Resolve only an explicitly identified weapon family for this attack."""
    weapon_type = getattr(technique, "weapon_type", None)
    if weapon_type is None:
        for metadata in (getattr(technique, "effects", None), getattr(technique, "conditions", None)):
            if isinstance(metadata, dict) and metadata.get("weapon_type") is not None:
                weapon_type = metadata["weapon_type"]
                break
    if weapon_type is None:
        compatible = [
            item for item in (getattr(martial_art, "compatible_weapons", None) or [])
            if item in WEAPON_AFFINITY_TYPES
        ]
        if len(compatible) == 1:
            weapon_type = compatible[0]
    if weapon_type not in WEAPON_AFFINITY_TYPES:
        return None

    records = getattr(character, "weapon_affinities", None) or []
    record = next(
        (item for item in records if getattr(item, "weapon_type", None) == weapon_type),
        None,
    )
    if record is not None:
        return getattr(record, "grade", None)
    legacy = getattr(character, "weapon_affinity", None)
    if legacy is not None and getattr(legacy, "weapon_type", None) == weapon_type:
        return getattr(legacy, "grade", None)
    return None


@dataclass(frozen=True)
class WeaponAffinityModifier:
    hit_bonus_percentage_points: int
    damage_bonus_percent: Decimal

WEAPON_AFFINITY_MODIFIERS = {
    WeaponAffinityGrade.DULL: WeaponAffinityModifier(-4, Decimal("-3")),
    WeaponAffinityGrade.POOR: WeaponAffinityModifier(-2, Decimal("-1.5")),
    WeaponAffinityGrade.AVERAGE: WeaponAffinityModifier(0, Decimal("0")),
    WeaponAffinityGrade.GOOD: WeaponAffinityModifier(1, Decimal("1")),
    WeaponAffinityGrade.EXCELLENT: WeaponAffinityModifier(2, Decimal("1.5")),
    WeaponAffinityGrade.NATURAL: WeaponAffinityModifier(3, Decimal("2")),
    WeaponAffinityGrade.ABSOLUTE: WeaponAffinityModifier(4, Decimal("3")),
}


def _weapon_affinity_grade(grade: WeaponAffinityGrade | str) -> WeaponAffinityGrade:
    try:
        return grade if isinstance(grade, WeaponAffinityGrade) else WeaponAffinityGrade(grade)
    except ValueError as exc:
        raise ValueError(f"unknown weapon affinity grade: {grade}") from exc

def classify_weapon_affinity_roll(roll: int) -> WeaponAffinityGrade:
    """Map the canonical D100 aptitude bands to their seven named grades."""
    validate_d100_roll(roll)
    if roll <= 20:
        return WeaponAffinityGrade.DULL
    if roll <= 40:
        return WeaponAffinityGrade.POOR
    if roll <= 60:
        return WeaponAffinityGrade.AVERAGE
    if roll <= 75:
        return WeaponAffinityGrade.GOOD
    if roll <= 90:
        return WeaponAffinityGrade.EXCELLENT
    if roll <= 99:
        return WeaponAffinityGrade.NATURAL
    return WeaponAffinityGrade.ABSOLUTE


def weapon_affinity_numeric_modifier(
    grade: WeaponAffinityGrade | str,
) -> WeaponAffinityModifier:
    """Return the approved, deliberately modest weapon-affinity modifiers."""
    return WEAPON_AFFINITY_MODIFIERS[_weapon_affinity_grade(grade)]


def calculate_weapon_affinity_hit_threshold(
    base_threshold: int, grade: WeaponAffinityGrade | str
) -> int:
    if (
        isinstance(base_threshold, bool)
        or not isinstance(base_threshold, int)
        or not 1 <= base_threshold <= 99
    ):
        raise ValueError("base hit threshold must be from 1 to 99")
    modifier = weapon_affinity_numeric_modifier(grade)
    return max(1, min(99, base_threshold - modifier.hit_bonus_percentage_points))


def calculate_weapon_affinity_damage(
    damage: int | Decimal, grade: WeaponAffinityGrade | str
) -> int:
    if isinstance(damage, bool):
        raise ValueError("damage must be a finite non-negative number")
    try:
        value = Decimal(str(damage))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("damage must be a finite non-negative number") from exc
    if not value.is_finite() or value < 0:
        raise ValueError("damage must be a finite non-negative number")
    modifier = weapon_affinity_numeric_modifier(grade)
    adjusted = value * (Decimal(1) + modifier.damage_bonus_percent / Decimal(100))
    return int(adjusted.to_integral_value(rounding=ROUND_FLOOR))


class CultivationRealm(str, Enum):
    SAMRYU = "삼류"
    IRYU = "이류"
    ILLYU = "일류"
    JEOLJEONG = "절정"
    CHOJEOLJEONG = "초절정"
    HWAGYEONG = "화경"
    HYEONGYEONG = "현경"
    SAENGSAGYEONG = "생사경"


class CultivationSubstage(str, Enum):
    BEGINNER = "초입"
    MATURE = "완숙"
    PEAK = "극의"


REALM_ORDER = tuple(CultivationRealm)
SUBSTAGE_ORDER = tuple(CultivationSubstage)


@dataclass(frozen=True)
class CultivationPosition:
    realm: CultivationRealm
    substage: CultivationSubstage

    @property
    def continuous_rank(self) -> int:
        realm_index = REALM_ORDER.index(self.realm)
        substage_index = SUBSTAGE_ORDER.index(self.substage)
        return realm_index * len(SUBSTAGE_ORDER) + substage_index


@dataclass(frozen=True)
class CombatRoundAP:
    lower_rank_ap: int
    higher_rank_ap: int
    rank_difference: int


def calculate_round_ap(
    first: CultivationPosition,
    second: CultivationPosition,
) -> tuple[int, int]:
    """Return (first AP, second AP) for one round.

    Equal continuous ranks receive 2 AP each. Otherwise the lower-ranked
    combatant receives 2 AP and the higher-ranked combatant receives
    2 + one AP per continuous substage of difference.
    """
    first_rank = first.continuous_rank
    second_rank = second.continuous_rank
    difference = abs(first_rank - second_rank)
    if difference == 0:
        return 2, 2
    higher_ap = 2 + difference
    if first_rank > second_rank:
        return higher_ap, 2
    return 2, higher_ap


@dataclass(frozen=True)
class InitiativeResolution:
    first_score: int
    second_score: int
    first_roll: int | None
    second_roll: int | None
    first_adjusted_roll: int | None
    second_adjusted_roll: int | None
    first_moves_first: bool
    method: str


def calculate_initiative_score(agi: int, lightness_mastery_stars: int, lightness_mastered: bool) -> int:
    """AGI is primary; lightness training adds a modest tactical edge."""
    if isinstance(agi, bool) or not isinstance(agi, int) or agi < 1:
        raise ValueError("AGI must be a positive integer")
    if isinstance(lightness_mastery_stars, bool) or not isinstance(lightness_mastery_stars, int) or not 0 <= lightness_mastery_stars <= 10:
        raise ValueError("lightness mastery stars must be from 0 to 10")
    if not isinstance(lightness_mastered, bool):
        raise ValueError("lightness_mastered must be boolean")
    return agi + lightness_mastery_stars * 2 + (10 if lightness_mastered else 0)


def resolve_combat_initiative(*, first_agi: int, first_lightness_stars: int, first_lightness_mastered: bool, second_agi: int, second_lightness_stars: int, second_lightness_mastered: bool, first_roll: int | None, second_roll: int | None) -> InitiativeResolution:
    """Resolve initiative with AGI/lightness, then opposed D100 if close.

    A score lead greater than 10 is decisive. Otherwise both sides roll D100;
    each full 10-point score advantage adds 5 to that side's roll. Exact ties
    are broken by raw AGI, then lightness stars, then first-argument order.
    """
    first_score = calculate_initiative_score(first_agi, first_lightness_stars, first_lightness_mastered)
    second_score = calculate_initiative_score(second_agi, second_lightness_stars, second_lightness_mastered)
    difference = first_score - second_score
    if abs(difference) > 10:
        return InitiativeResolution(first_score, second_score, None, None, None, None, difference > 0, "능력 우세")
    if first_roll is None or second_roll is None:
        raise ValueError("both initiative D100 rolls are required when initiative scores are close")
    validate_d100_roll(first_roll)
    validate_d100_roll(second_roll)
    modifier = int(difference / 10) * 5
    first_adjusted = first_roll + modifier
    second_adjusted = second_roll - modifier
    if first_adjusted != second_adjusted:
        first_first = first_adjusted > second_adjusted
    elif first_agi != second_agi:
        first_first = first_agi > second_agi
    elif first_lightness_stars != second_lightness_stars:
        first_first = first_lightness_stars > second_lightness_stars
    else:
        first_first = True
    return InitiativeResolution(first_score, second_score, first_roll, second_roll, first_adjusted, second_adjusted, first_first, "대항 D100")

def calculate_combat_hit_threshold(
    agi: int,
    sense: int,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
) -> int:
    return calculate_hit_threshold(
        agi,
        sense,
        overall_mastery_stars,
        overall_mastered,
        technique_mastery_stars,
        technique_mastered,
    )


def calculate_combat_evasion_threshold(
    agi: int,
    sense: int,
    movement_mastery_stars: int,
    movement_mastered: bool,
) -> int:
    return calculate_evasion_threshold(
        agi, sense, movement_mastery_stars, movement_mastered
    )


def resolve_hit(roll: int, threshold: int) -> bool:
    return is_hit(roll, threshold)


def resolve_evasion(roll: int, threshold: int) -> bool:
    return is_evasion_success(roll, threshold)


def calculate_attack_damage(
    base_damage: int,
    martial_realm_stars: int,
    martial_realm_mastered: bool,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
    critical: bool = False,
):
    if not isinstance(critical, bool):
        raise ValueError("critical must be boolean")
    damage = calculate_damage(
        base_damage,
        martial_realm_stars,
        martial_realm_mastered,
        overall_mastery_stars,
        overall_mastered,
        technique_mastery_stars,
        technique_mastered,
    )
    return calculate_critical_damage(damage) if critical else damage


def calculate_total_manual_defense(
    dur: int,
    martial_grade: str,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
):
    additional = calculate_manual_defense_bonus(
        dur,
        martial_grade,
        overall_mastery_stars,
        overall_mastered,
        technique_mastery_stars,
        technique_mastered,
    )
    return dur + additional


def resolve_damage_after_defense(
    attack_damage,
    attack_base_damage: int,
    defense_value,
):
    return calculate_final_damage_after_defense(
        attack_damage, attack_base_damage, defense_value
    )


def calculate_critical_chance(agi: int, sense: int) -> int:
    return calculate_critical_chance_percent(agi, sense)


def calculate_technique_mp_cost(
    base_cost: int | None,
    overall_mastery_stars: int,
    overall_mastered: bool,
    additional_discount_percentages=(),
) -> int:
    if base_cost is None:
        raise ValueError("technique MP cost is not specified in its data")
    return calculate_mp_cost(
        base_cost,
        overall_mastery_stars,
        overall_mastered,
        additional_discount_percentages,
    )


def validate_technique_ap_cost(ap_cost: int | None) -> int:
    if ap_cost is None:
        raise ValueError("technique AP cost is not specified in its data")
    if isinstance(ap_cost, bool) or not isinstance(ap_cost, int) or ap_cost < 0:
        raise ValueError("technique AP cost must be a non-negative integer")
    return ap_cost


def spend_action_points(current_ap: int, ap_cost: int | None) -> int:
    if isinstance(current_ap, bool) or not isinstance(current_ap, int) or current_ap < 0:
        raise ValueError("current AP must be a non-negative integer")
    cost = validate_technique_ap_cost(ap_cost)
    if cost > current_ap:
        raise ValueError("insufficient AP")
    return current_ap - cost


def spend_action_resources(
    current_ap: int,
    current_mp: int,
    ap_cost: int | None,
    mp_cost: int | None,
) -> tuple[int, int]:
    """Validate and spend AP/MP together; return unchanged values on no partial path.

    Costs must be explicit. This pure function performs no mutation, so an
    insufficient value rejects the entire spend without partially charging.
    """
    for name, value in (("current AP", current_ap), ("current MP", current_mp)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if ap_cost is None or mp_cost is None:
        raise ValueError("both AP and MP costs must be explicitly specified")
    for name, value in (("AP cost", ap_cost), ("MP cost", mp_cost)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if ap_cost > current_ap:
        raise ValueError("insufficient AP")
    if mp_cost > current_mp:
        raise ValueError("insufficient MP")
    return current_ap - ap_cost, current_mp - mp_cost




def spend_counter_resources(
    *,
    block_or_parry_succeeded: bool,
    current_ap: int,
    current_mp: int,
    counter_mp_cost: int | None,
    counter_chain_depth: int,
) -> tuple[int, int, int]:
    """Spend a special counter's AP/MP after a successful block or parry.

    A chain permits the initial counter and one counter-counter only.
    """
    if block_or_parry_succeeded is not True:
        raise ValueError("a successful block or parry is required before countering")
    if isinstance(counter_chain_depth, bool) or not isinstance(counter_chain_depth, int) or not 0 <= counter_chain_depth <= 2:
        raise ValueError("counter chain depth must be 0, 1, or 2")
    if counter_chain_depth >= 2:
        raise ValueError("the counter-counter limit has already been reached")
    if counter_mp_cost is None:
        raise ValueError("counter MP cost is not specified")
    if isinstance(current_ap, bool) or not isinstance(current_ap, int) or current_ap < 2:
        raise ValueError("insufficient AP; at least one AP must remain after countering")
    next_ap, next_mp = spend_action_resources(
        current_ap=current_ap,
        current_mp=current_mp,
        ap_cost=1,
        mp_cost=counter_mp_cost,
    )
    return next_ap, next_mp, counter_chain_depth + 1


def _validate_technique_effect_percent(name: str, value: int | None, *, maximum: int) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise ValueError(f"{name} must be an integer from 0 to {maximum}")
    return value


def _critical_chance_with_bonus(agi: int, sense: int, bonus: int | None) -> int:
    validated = _validate_technique_effect_percent(
        "critical_chance_bonus_percent", bonus, maximum=30,
    )
    return min(30, calculate_critical_chance_percent(agi, sense) + validated)


@dataclass(frozen=True)
class AttackResolution:
    hit: bool
    critical: bool
    critical_chance_percent: int
    calculated_attack_damage: int | object
    final_damage: object


def resolve_attack(
    *,
    hit_roll: int,
    critical_roll: int | None,
    hit_threshold: int,
    attacker_agi: int,
    attacker_sense: int,
    base_damage: int,
    martial_realm_stars: int,
    martial_realm_mastered: bool,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
    target_defense: int | object,
    weapon_affinity: WeaponAffinityGrade | str | None = None,
    armor_penetration_percent: int | None = None,
    critical_chance_bonus_percent: int | None = None,
):
    """Resolve one attack from supplied D100 results; never rolls randomness.

    Affinity is applied only when the caller supplies the grade for the
    currently used weapon. A missing grade leaves the attack unmodified.
    """
    validate_d100_roll(hit_roll)
    effective_hit_threshold = (
        calculate_weapon_affinity_hit_threshold(hit_threshold, weapon_affinity)
        if weapon_affinity is not None
        else hit_threshold
    )
    hit = is_hit(hit_roll, effective_hit_threshold)
    chance = _critical_chance_with_bonus(
        attacker_agi, attacker_sense, critical_chance_bonus_percent,
    )
    penetration = _validate_technique_effect_percent(
        "armor_penetration_percent", armor_penetration_percent, maximum=100,
    )
    effective_defense = (
        target_defense
        if penetration == 0
        else Decimal(str(target_defense)) * Decimal(100 - penetration) / Decimal(100)
    )
    if not hit:
        return AttackResolution(False, False, chance, 0, Decimal("0"))
    if critical_roll is None:
        raise ValueError("critical D100 result is required after a hit")
    validate_d100_roll(critical_roll)
    critical = critical_roll <= chance
    attack_damage = calculate_attack_damage(
        base_damage,
        martial_realm_stars,
        martial_realm_mastered,
        overall_mastery_stars,
        overall_mastered,
        technique_mastery_stars,
        technique_mastered,
        False,
    )
    if weapon_affinity is not None:
        attack_damage = calculate_weapon_affinity_damage(attack_damage, weapon_affinity)
    if critical:
        attack_damage = calculate_critical_damage(attack_damage)
    final_damage = resolve_damage_after_defense(
        attack_damage, base_damage, effective_defense
    )
    return AttackResolution(hit, critical, chance, attack_damage, final_damage)


@dataclass(frozen=True)
class EvasionAttackResolution:
    attack: AttackResolution
    evasion_attempted: bool
    evasion_succeeded: bool | None
    defender_ap_remaining: int


def resolve_attack_with_evasion(
    *,
    hit_roll: int,
    critical_roll: int | None,
    hit_threshold: int,
    attacker_agi: int,
    attacker_sense: int,
    base_damage: int,
    martial_realm_stars: int,
    martial_realm_mastered: bool,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
    target_defense: int | Decimal,
    defender_agi: int,
    defender_sense: int,
    movement_mastery_stars: int,
    movement_mastered: bool,
    defender_current_ap: int,
    evasion_selected: bool,
    evasion_roll: int | None,
    weapon_affinity: WeaponAffinityGrade | str | None = None,
    armor_penetration_percent: int | None = None,
    critical_chance_bonus_percent: int | None = None,
) -> EvasionAttackResolution:
    """Resolve hit first, then an independently rolled AP-costing evasion.

    A missed attack does not trigger an evasion attempt or spend defender AP.
    A successful evasion prevents damage and therefore needs no critical roll.
    """
    if not isinstance(evasion_selected, bool):
        raise ValueError("evasion_selected must be boolean")
    if isinstance(defender_current_ap, bool) or not isinstance(defender_current_ap, int) or defender_current_ap < 0:
        raise ValueError("defender_current_ap must be a non-negative integer")
    validate_d100_roll(hit_roll)
    effective_hit_threshold = (
        calculate_weapon_affinity_hit_threshold(hit_threshold, weapon_affinity)
        if weapon_affinity is not None else hit_threshold
    )
    if not is_hit(hit_roll, effective_hit_threshold):
        missed = AttackResolution(
            False,
            False,
            _critical_chance_with_bonus(attacker_agi, attacker_sense, critical_chance_bonus_percent),
            0,
            Decimal("0"),
        )
        if evasion_roll is not None:
            raise ValueError("evasion roll must not be supplied when the attack misses")
        return EvasionAttackResolution(missed, False, None, defender_current_ap)

    if evasion_selected:
        if evasion_roll is None:
            raise ValueError("independent evasion D100 result is required")
        remaining_ap = spend_action_points(defender_current_ap, 1)
        evasion_threshold = calculate_combat_evasion_threshold(
            defender_agi,
            defender_sense,
            movement_mastery_stars,
            movement_mastered,
        )
        evaded = resolve_evasion(evasion_roll, evasion_threshold)
        if evaded:
            avoided = AttackResolution(
                True,
                False,
                _critical_chance_with_bonus(attacker_agi, attacker_sense, critical_chance_bonus_percent),
                0,
                Decimal("0"),
            )
            return EvasionAttackResolution(avoided, True, True, remaining_ap)
    else:
        if evasion_roll is not None:
            raise ValueError("evasion roll supplied without selecting evasion")
        remaining_ap = defender_current_ap
        evaded = None

    attack = resolve_attack(
        hit_roll=hit_roll,
        critical_roll=critical_roll,
        hit_threshold=hit_threshold,
        attacker_agi=attacker_agi,
        attacker_sense=attacker_sense,
        base_damage=base_damage,
        martial_realm_stars=martial_realm_stars,
        martial_realm_mastered=martial_realm_mastered,
        overall_mastery_stars=overall_mastery_stars,
        overall_mastered=overall_mastered,
        technique_mastery_stars=technique_mastery_stars,
        technique_mastered=technique_mastered,
        target_defense=target_defense,
        weapon_affinity=weapon_affinity,
        armor_penetration_percent=armor_penetration_percent,
        critical_chance_bonus_percent=critical_chance_bonus_percent,
    )
    return EvasionAttackResolution(attack, evasion_selected, evaded, remaining_ap)


def spend_defense_activation_resources(
    *,
    current_ap: int,
    current_mp: int,
    initial_mp_cost: int | None,
) -> tuple[int, int]:
    """Pay the canonical AP 1 and explicit initial MP cost for a defense art.

    This validates and returns resource balances only. It does not choose the
    defense art, replace an existing active defense, or persist an active state.
    """
    if initial_mp_cost is None:
        raise ValueError("defense activation MP cost is not specified")
    return spend_action_resources(
        current_ap=current_ap,
        current_mp=current_mp,
        ap_cost=1,
        mp_cost=initial_mp_cost,
    )


def apply_passive_defense_upkeep(
    *,
    passive_defense_active: bool,
    current_mp: int,
    upkeep_mp_cost: int | None,
    conditions_allow: bool = True,
) -> tuple[bool, int]:
    """Pay one turn of passive-guard upkeep or end it without partial payment.

    The caller supplies the technique's explicit upkeep cost and whether
    circulation/interruption conditions still permit the guard. This function
    never activates or automatically reactivates a passive defense.
    """
    if not isinstance(passive_defense_active, bool) or not isinstance(conditions_allow, bool):
        raise ValueError("defense state flags must be boolean")
    if isinstance(current_mp, bool) or not isinstance(current_mp, int) or current_mp < 0:
        raise ValueError("current MP must be a non-negative integer")
    if not passive_defense_active:
        return False, current_mp
    if not conditions_allow:
        return False, current_mp
    if upkeep_mp_cost is None:
        raise ValueError("passive defense upkeep MP cost is not specified")
    if isinstance(upkeep_mp_cost, bool) or not isinstance(upkeep_mp_cost, int) or upkeep_mp_cost < 0:
        raise ValueError("passive defense upkeep MP cost must be a non-negative integer")
    if current_mp < upkeep_mp_cost:
        return False, current_mp
    return True, current_mp - upkeep_mp_cost


@dataclass(frozen=True)
class StatusRecoveryResolution:
    succeeded: bool
    success_chance_percent: int
    remaining_ap: int
    failed_attempts: int


def resolve_status_recovery_attempt(
    *,
    current_ap: int,
    failed_attempts: int,
    d100_roll: int,
) -> StatusRecoveryResolution:
    """Resolve one AP-costing status recovery attempt with canonical escalation."""
    chance = calculate_status_recovery_chance_percent(failed_attempts)
    validate_d100_roll(d100_roll)
    remaining_ap = spend_action_points(current_ap, 1)
    succeeded = d100_roll <= chance
    return StatusRecoveryResolution(
        succeeded=succeeded,
        success_chance_percent=chance,
        remaining_ap=remaining_ap,
        failed_attempts=0 if succeeded else failed_attempts + 1,
    )

def calculate_retreat_success_chance(
    *,
    actor_agility: int,
    pursuer_agility: int,
    actor_movement_mastery_stars: int,
    pursuer_movement_mastery_stars: int,
    actor_movement_mastered: bool,
    pursuer_movement_mastered: bool,
    actor_agility_injury_penalty: int,
    pursuer_agility_injury_penalty: int,
    route_travel_time_shijin: int,
    route_distance_li: Decimal | int | float,
    pursuer_count: int,
) -> int:
    """Calculate a bounded D100 escape chance from the canonical retreat factors.

    Route travel time and distance carry the route's terrain and length burden;
    the strongest active pursuer supplies the opposing AGI/footwork comparison.
    """
    integer_fields = {
        "actor_agility": actor_agility,
        "pursuer_agility": pursuer_agility,
        "actor_movement_mastery_stars": actor_movement_mastery_stars,
        "pursuer_movement_mastery_stars": pursuer_movement_mastery_stars,
        "actor_agility_injury_penalty": actor_agility_injury_penalty,
        "pursuer_agility_injury_penalty": pursuer_agility_injury_penalty,
        "route_travel_time_shijin": route_travel_time_shijin,
        "pursuer_count": pursuer_count,
    }
    for field, value in integer_fields.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} must be a non-negative integer")
    if actor_movement_mastery_stars > 10 or pursuer_movement_mastery_stars > 10:
        raise ValueError("movement mastery stars must be from 0 to 10")
    if route_travel_time_shijin < 1 or pursuer_count < 1:
        raise ValueError("retreat requires a positive route duration and at least one pursuer")
    if not isinstance(actor_movement_mastered, bool) or not isinstance(pursuer_movement_mastered, bool):
        raise ValueError("movement mastery flags must be boolean")
    if route_distance_li is None or isinstance(route_distance_li, bool):
        raise ValueError("route distance must be a finite positive number")
    try:
        distance = Decimal(str(route_distance_li))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("route distance must be a finite positive number") from exc
    if not distance.is_finite() or distance <= 0:
        raise ValueError("route distance must be a finite positive number")

    agility_edge = (actor_agility - pursuer_agility) // 2
    mastery_edge = 5 * (
        actor_movement_mastery_stars - pursuer_movement_mastery_stars
    )
    mastery_completion_edge = (
        10 * int(actor_movement_mastered)
        - 10 * int(pursuer_movement_mastered)
    )
    injury_edge = 5 * (pursuer_agility_injury_penalty - actor_agility_injury_penalty)
    route_time_penalty = min(20, 3 * (route_travel_time_shijin - 1))
    distance_penalty = min(20, int(distance // Decimal("5")))
    pursuit_penalty = 5 * (pursuer_count - 1)
    chance = (
        50 + agility_edge + mastery_edge + mastery_completion_edge
        + injury_edge - route_time_penalty - distance_penalty - pursuit_penalty
    )
    return max(5, min(95, chance))
