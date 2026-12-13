"""Pure calculations from GAME_RULEBOOK.md.

Only explicit formulas are implemented. This module does not generate random
rolls, invent missing technique data, calculate maximum MP, or orchestrate
combat resolution.
"""

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from typing import Sequence


D = Decimal
CORE_STATS = ("STR", "AGI", "STA", "DUR", "SENSE")

REALM_BASE_HP_BONUS = {
    "삼류": 0,
    "이류": 20,
    "일류": 40,
    "절정": 70,
    "초절정": 100,
    "화경": 140,
    "현경": 180,
    "생사경": 230,
}

REALM_SUBSTAGE_HP_BONUS = {
    "삼류": {"초입": 0, "완숙": 5, "극의": 10},
    "이류": {"초입": 0, "완숙": 5, "극의": 10},
    "일류": {"초입": 0, "완숙": 8, "극의": 16},
    "절정": {"초입": 0, "완숙": 10, "극의": 20},
    "초절정": {"초입": 0, "완숙": 12, "극의": 24},
    "화경": {"초입": 0, "완숙": 15, "극의": 30},
    "현경": {"초입": 0, "완숙": 20, "극의": 40},
    "생사경": {"초입": 0, "완숙": 25, "극의": 50},
}

REALM_BASE_MP_BONUS = {
    "삼류": 0,
    "이류": 10,
    "일류": 20,
    "절정": 35,
    "초절정": 50,
    "화경": 70,
    "현경": 90,
    "생사경": 120,
}
SUBSTAGE_MP_BONUS = {"초입": 0, "완숙": 5, "극의": 10}

WEAPON_GRADE_DEFENSE_BONUS = {
    "기본": D("0.05"),
    "일반": D("0.10"),
    "고급": D("0.15"),
    "절학": D("0.20"),
    "비전": D("0.25"),
    "신공": D("0.35"),
    "전설": D("0.45"),
}


def _finite_decimal(name: str, value: int | float | Decimal) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        result = D(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be a finite number")
    return result


def _non_negative_int(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _star_level(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10:
        raise ValueError(f"{name} must be an integer from 1 to 10")
    return value


def _mastery_bonus(stars: int, mastered: bool, per_star: Decimal) -> Decimal:
    level = _star_level("stars", stars)
    if not isinstance(mastered, bool):
        raise ValueError("mastered must be boolean")
    return D(level) * per_star + (D("0.15") if mastered else D("0"))


def validate_d100_roll(roll: int) -> int:
    if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= 100:
        raise ValueError("D100 roll must be an integer from 1 to 100")
    return roll


def calculate_hit_threshold(
    agi: int,
    sense: int,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
) -> int:
    """Rulebook hit threshold; a roll at or above the threshold hits."""
    _non_negative_int("AGI", agi)
    _non_negative_int("SENSE", sense)
    overall_bonus = _mastery_bonus(overall_mastery_stars, overall_mastered, D("0.01"))
    technique_bonus = _mastery_bonus(technique_mastery_stars, technique_mastered, D("0.01"))
    reduction = (
        D(agi // 10)
        + D(sense // 10)
        + overall_bonus * 100
        + technique_bonus * 100
    )
    return max(1, min(99, int(D(70) - reduction)))


def is_hit(roll: int, threshold: int) -> bool:
    validate_d100_roll(roll)
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 1 <= threshold <= 99:
        raise ValueError("hit threshold must be from 1 to 99")
    return roll >= threshold


def calculate_evasion_threshold(
    agi: int,
    sense: int,
    movement_mastery_stars: int,
    movement_mastered: bool,
) -> int:
    """Rulebook evasion success threshold; a roll at or above succeeds."""
    _non_negative_int("AGI", agi)
    _non_negative_int("SENSE", sense)
    movement_bonus = _mastery_bonus(
        movement_mastery_stars, movement_mastered, D("0.01")
    ) * 100
    threshold = D(55 + agi // 10 + sense // 10) + movement_bonus
    return max(5, min(95, int(threshold)))


def calculate_defensive_technique_threshold(
    agi: int,
    sense: int,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
) -> int:
    """Resolve a D100 block/parry threshold from the defender and both mastery layers."""
    _non_negative_int("AGI", agi)
    _non_negative_int("SENSE", sense)
    overall = _mastery_bonus(overall_mastery_stars, overall_mastered, D("0.01")) * 100
    technique = _mastery_bonus(technique_mastery_stars, technique_mastered, D("0.01")) * 100
    threshold = D(55 + agi // 10 + sense // 10) + overall + technique
    return max(5, min(95, int(threshold)))


def is_evasion_success(roll: int, threshold: int) -> bool:
    validate_d100_roll(roll)
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 5 <= threshold <= 95:
        raise ValueError("evasion threshold must be from 5 to 95")
    return roll >= threshold


def calculate_critical_chance_percent(agi: int, sense: int) -> int:
    _non_negative_int("AGI", agi)
    _non_negative_int("SENSE", sense)
    return min(30, 2 + agi // 10 + sense // 10)


def calculate_damage(
    base_damage: int,
    martial_realm_stars: int,
    martial_realm_mastered: bool,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
) -> int:
    """Apply the three documented multiplicative bonuses, then floor."""
    _non_negative_int("base_damage", base_damage)
    realm_bonus = _mastery_bonus(
        martial_realm_stars, martial_realm_mastered, D("0.01")
    )
    overall_bonus = _mastery_bonus(
        overall_mastery_stars, overall_mastered, D("0.01")
    )
    technique_bonus = _mastery_bonus(
        technique_mastery_stars, technique_mastered, D("0.01")
    )
    result = (
        D(base_damage)
        * (D(1) + realm_bonus)
        * (D(1) + overall_bonus)
        * (D(1) + technique_bonus)
    )
    return int(result.to_integral_value(rounding=ROUND_FLOOR))


def calculate_mp_discount_percent(
    overall_mastery_stars: int,
    overall_mastered: bool,
    additional_discount_percentages: Sequence[int | float | Decimal] = (),
) -> Decimal:
    """Sum explicitly supplied discounts, capped at the documented 50%."""
    mastery_discount = _mastery_bonus(
        overall_mastery_stars, overall_mastered, D("0.01")
    ) * 100
    total = mastery_discount
    for percentage in additional_discount_percentages:
        value = _finite_decimal("additional discount", percentage)
        if value < 0 or value > 100:
            raise ValueError("each additional discount must be between 0 and 100")
        total += value
    return min(D(50), total)


def calculate_mp_cost(
    base_cost: int,
    overall_mastery_stars: int,
    overall_mastered: bool,
    additional_discount_percentages: Sequence[int | float | Decimal] = (),
) -> int:
    _non_negative_int("base_cost", base_cost)
    if base_cost == 0:
        return 0
    discount = calculate_mp_discount_percent(
        overall_mastery_stars,
        overall_mastered,
        additional_discount_percentages,
    )
    final_cost = D(base_cost) * (D(1) - discount / 100)
    return max(1, int(final_cost.to_integral_value(rounding=ROUND_CEILING)))


def calculate_default_mp_recovery(max_mp: int, activity: str) -> int:
    """Return the documented default recovery; a specific method overrides it."""
    _non_negative_int("max_mp", max_mp)
    if activity == "combat":
        return 0
    if activity == "rest":
        rate = D("0.05")
    elif activity == "meditation":
        rate = D("0.10")
    else:
        raise ValueError("activity must be rest, meditation, or combat")
    return int((D(max_mp) * rate).to_integral_value(rounding=ROUND_FLOOR))


def calculate_max_hp(
    sta: int,
    realm_bonus: int,
    constitution_bonus: int,
    permanent_bonus: int,
) -> int:
    """HPmax = 100 + STA*2 + supplied verified bonuses."""
    _non_negative_int("STA", sta)
    for name, value in (
        ("realm_bonus", realm_bonus),
        ("constitution_bonus", constitution_bonus),
        ("permanent_bonus", permanent_bonus),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    result = 100 + (sta * 2) + realm_bonus + constitution_bonus + permanent_bonus
    if result <= 0:
        raise ValueError("maximum HP must be positive")
    return result


def adjust_current_hp_for_max_change(
    current_hp: int,
    old_max_hp: int,
    new_max_hp: int,
) -> int:
    """Apply the same permanent max-HP delta to current HP, capped on reduction."""
    for name, value in (
        ("current_hp", current_hp),
        ("old_max_hp", old_max_hp),
        ("new_max_hp", new_max_hp),
    ):
        _non_negative_int(name, value)
    if old_max_hp == 0 or new_max_hp == 0:
        raise ValueError("maximum HP must be positive")
    adjusted = current_hp + (new_max_hp - old_max_hp)
    return min(new_max_hp, max(0, adjusted))


def apply_realm_advancement(
    stats: dict[str, int],
    substage_advancements: int = 0,
    major_realm_advancements: int = 0,
) -> dict[str, int]:
    """Apply the documented +1/+2 to all five stats; XP is not modified."""
    if set(stats) != set(CORE_STATS):
        raise ValueError("stats must contain exactly STR, AGI, STA, DUR, SENSE")
    for key, value in stats.items():
        _non_negative_int(key, value)
        if value < 1:
            raise ValueError(f"{key} must be a positive core stat")
    _non_negative_int("substage_advancements", substage_advancements)
    _non_negative_int("major_realm_advancements", major_realm_advancements)
    increase = substage_advancements + (2 * major_realm_advancements)
    return {key: value + increase for key, value in stats.items()}


def calculate_stat_xp_progress(
    current_stat: int,
    current_xp: int,
    gained_xp: int,
    allow_over_100: bool = False,
) -> tuple[int, int]:
    """Convert each 100 XP to +1 stat and carry the remainder forward."""
    _non_negative_int("current_stat", current_stat)
    if current_stat < 1:
        raise ValueError("current_stat must be a positive integer")
    _non_negative_int("current_xp", current_xp)
    _non_negative_int("gained_xp", gained_xp)
    if not isinstance(allow_over_100, bool):
        raise ValueError("allow_over_100 must be boolean")
    total_xp = current_xp + gained_xp
    increase, remainder = divmod(total_xp, 100)
    next_stat = current_stat + increase
    if next_stat > 100 and not allow_over_100:
        raise ValueError("stat above 100 requires a verified permanent enhancement")
    return next_stat, remainder



def calculate_independent_xp_progress(
    current_value: int,
    current_xp: int,
    gained_xp: int,
) -> tuple[int, int]:
    """Apply the documented 100 XP → +1 rule without assuming an attribute cap.

    Intended for separately tracked meridian/dantian attributes. Attribute
    identity, limits, and state storage remain the responsibility of their
    separately defined data contract.
    """
    _non_negative_int("current_value", current_value)
    _non_negative_int("current_xp", current_xp)
    _non_negative_int("gained_xp", gained_xp)
    if current_xp >= 100:
        raise ValueError("current_xp must be from 0 to 99 after carryover")
    increase, remainder = divmod(current_xp + gained_xp, 100)
    return current_value + increase, remainder


def calculate_manual_defense_bonus(
    dur: int,
    martial_grade: str,
    overall_mastery_stars: int,
    overall_mastered: bool,
    technique_mastery_stars: int,
    technique_mastered: bool,
) -> Decimal:
    """Return the additional manual-defense value; base DUR is added separately."""
    _non_negative_int("DUR", dur)
    if martial_grade not in WEAPON_GRADE_DEFENSE_BONUS:
        raise ValueError("unknown martial art grade")
    overall_level = _star_level("overall_mastery_stars", overall_mastery_stars)
    technique_level = _star_level("technique_mastery_stars", technique_mastery_stars)
    if not isinstance(overall_mastered, bool) or not isinstance(technique_mastered, bool):
        raise ValueError("mastered flags must be boolean")
    overall_bonus = D(overall_level) * D("0.02") + (
        D("0.25") if overall_mastered else D("0")
    )
    technique_bonus = D(technique_level) * D("0.02") + (
        D("0.25") if technique_mastered else D("0")
    )
    return (
        D(dur)
        * (D(1) + WEAPON_GRADE_DEFENSE_BONUS[martial_grade])
        * (D(1) + overall_bonus)
        * (D(1) + technique_bonus)
    )


def calculate_status_recovery_chance_percent(failed_attempts: int) -> int:
    _non_negative_int("failed_attempts", failed_attempts)
    return min(80, 30 + (10 * failed_attempts))


def calculate_base_realm_hp_bonus(realm: str) -> int:
    """Return the explicitly listed major-realm HP bonus (substage bonus excluded)."""
    if realm not in REALM_BASE_HP_BONUS:
        raise ValueError("unknown cultivation realm")
    return REALM_BASE_HP_BONUS[realm]


def calculate_substage_hp_bonus(realm: str, substage: str) -> int:
    """Return the current major realm's substage HP bonus; prior realms do not stack."""
    if realm not in REALM_SUBSTAGE_HP_BONUS:
        raise ValueError("unknown cultivation realm")
    if substage not in REALM_SUBSTAGE_HP_BONUS[realm]:
        raise ValueError("unknown cultivation substage")
    return REALM_SUBSTAGE_HP_BONUS[realm][substage]


def calculate_max_hp_for_cultivation(
    sta: int,
    realm: str,
    substage: str,
    constitution_bonus: int = 0,
    permanent_bonus: int = 0,
) -> int:
    """Apply the complete documented max-HP formula for the current realm/substage."""
    realm_bonus = calculate_base_realm_hp_bonus(realm) + calculate_substage_hp_bonus(
        realm, substage
    )
    return calculate_max_hp(sta, realm_bonus, constitution_bonus, permanent_bonus)


def calculate_max_mp(
    meridian_capacity: int | None,
    dantian_capacity: int | None,
    realm: str,
    substage: str,
    specific_meditation_max_mp: int | None = None,
) -> int:
    """Calculate documented max MP, unless the active meditation has its own value."""
    if specific_meditation_max_mp is not None:
        if (
            isinstance(specific_meditation_max_mp, bool)
            or not isinstance(specific_meditation_max_mp, int)
            or specific_meditation_max_mp <= 0
        ):
            raise ValueError("specific meditation max MP must be a positive integer")
        return specific_meditation_max_mp
    if meridian_capacity is None or dantian_capacity is None:
        raise ValueError("meridian and dantian capacities are required for max MP")
    _non_negative_int("meridian_capacity", meridian_capacity)
    _non_negative_int("dantian_capacity", dantian_capacity)
    if realm not in REALM_BASE_MP_BONUS:
        raise ValueError("unknown cultivation realm")
    if substage not in SUBSTAGE_MP_BONUS:
        raise ValueError("unknown cultivation substage")
    return (
        50
        + (2 * meridian_capacity)
        + (2 * dantian_capacity)
        + REALM_BASE_MP_BONUS[realm]
        + SUBSTAGE_MP_BONUS[substage]
    )


def calculate_hp_recovery_amount(
    max_hp: int,
    activity: str,
    duration_shijin: int = 1,
) -> int:
    """Return documented HP recovery over whole shijin; injuries are not treated."""
    if isinstance(max_hp, bool) or not isinstance(max_hp, int) or max_hp <= 0:
        raise ValueError("max_hp must be a positive integer")
    if isinstance(duration_shijin, bool) or not isinstance(duration_shijin, int) or duration_shijin < 0:
        raise ValueError("duration_shijin must be a non-negative integer")
    if activity == "combat":
        return 0
    if activity == "rest":
        rate = D("0.02")
    elif activity == "sleep":
        rate = D("0.04")
    else:
        raise ValueError("activity must be rest, sleep, or combat")
    if duration_shijin == 0:
        return 0
    per_shijin = int(
        (D(max_hp) * rate).to_integral_value(rounding=ROUND_FLOOR)
    )
    return max(1, per_shijin) * duration_shijin


def calculate_final_damage_after_defense(
    attack_damage: int | Decimal,
    attack_base_damage: int,
    defense_value: int | Decimal,
) -> Decimal:
    """Apply defense while preserving the documented 10% base-damage floor."""
    attack = _finite_decimal("attack_damage", attack_damage)
    if attack < 0:
        raise ValueError("attack_damage must be a non-negative finite number")
    _non_negative_int("attack_base_damage", attack_base_damage)
    defense = _finite_decimal("defense_value", defense_value)
    if defense < 0:
        raise ValueError("defense_value must be a non-negative finite number")
    remaining = attack - defense
    minimum = D(attack_base_damage) * D("0.10")
    return max(minimum, remaining)


def calculate_critical_damage(damage: int | Decimal) -> Decimal:
    """Apply the documented 1.5x critical multiplier without inventing rounding."""
    value = _finite_decimal("damage", damage)
    if value < 0:
        raise ValueError("damage must be non-negative")
    return value * D("1.5")
