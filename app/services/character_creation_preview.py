"""Pure character-creation preview shared by server and browser-local runtime."""

from app.services.character_creation import STARTING_BACKGROUNDS
from app.rules.character import (
    classify_talent_roll,
    classify_constitution_rarity_roll,
    classify_constitution_subtype_roll,
    constitution_attribute_for_subtype,
    classify_yin_yang_roll,
    YIN_YANG_RARITY,
    simultaneous_meditation_method_limit,
    resolve_initial_core_stats,
)
from app.rules.combat import (
    classify_weapon_affinity_roll, weapon_affinity_numeric_modifier,
    WEAPON_AFFINITY_TYPES, WEAPON_AFFINITY_ROLL_FIELDS,
)
from app.rules.calculations import calculate_max_hp, calculate_max_mp

def preview_character_rolls(payload) -> dict:
    """Resolve only canonical D100 fields already supported by the rule engine."""
    talent = classify_talent_roll(payload.talent_roll)
    core_stats = resolve_initial_core_stats(payload.core_stat_rolls)
    supplied_affinity_rolls = getattr(payload, "weapon_affinity_rolls", None)
    if supplied_affinity_rolls is None and payload.weapon_affinity_roll is not None:
        supplied_affinity_rolls = {payload.weapon_type: payload.weapon_affinity_roll}
    supplied_affinity_rolls = supplied_affinity_rolls or {}
    weapon_affinities = []
    for weapon_type in WEAPON_AFFINITY_TYPES:
        roll = supplied_affinity_rolls.get(weapon_type)
        if roll is None:
            continue
        grade = classify_weapon_affinity_roll(roll)
        modifier = weapon_affinity_numeric_modifier(grade)
        weapon_affinities.append({
            "weapon_type": weapon_type,
            "roll": roll,
            "grade": grade.value,
            "modifier": {
                "hit_bonus_percentage_points": modifier.hit_bonus_percentage_points,
                "damage_bonus_percent": str(modifier.damage_bonus_percent),
            },
        })
    primary_weapon_type = getattr(payload, "weapon_type", None)
    weapon_affinity = next(
        (item for item in weapon_affinities if item["weapon_type"] == primary_weapon_type),
        weapon_affinities[0] if weapon_affinities else None,
    )
    unresolved = ["constitution", "yin_yang", "weapon_affinity", "origin_and_starting_location"]
    if weapon_affinities:
        unresolved.remove("weapon_affinity")
    if payload.constitution_roll is not None:
        unresolved.remove("constitution")
    if payload.yin_yang_roll is not None:
        unresolved.remove("yin_yang")
    if payload.background_id is not None:
        unresolved.remove("origin_and_starting_location")
    initial_realm = "삼류"
    initial_substage = "초입"
    initial_meridian_capacity = 10
    initial_dantian_capacity = 10
    initial_max_hp = calculate_max_hp(
        sta=core_stats["STA"], realm_bonus=0, constitution_bonus=0, permanent_bonus=0,
    )
    initial_max_mp = calculate_max_mp(
        meridian_capacity=initial_meridian_capacity,
        dantian_capacity=initial_dantian_capacity,
        realm=initial_realm,
        substage=initial_substage,
    )
    selected_background = STARTING_BACKGROUNDS.get(payload.background_id) if payload.background_id else None
    creation_field_status = {
        "talent": {
            "status": "resolved",
            "detail": "정본의 D100 구간표로 재능 등급을 판정했습니다.",
        },
        "core_stats": {
            "status": "resolved",
            "detail": "STR·AGI·STA·DUR·SENSE 독립 D100 결과를 초기 능력치로 반영했습니다.",
        },
        "weapon_affinity": {
            "status": "resolved" if weapon_affinities else "unresolved",
            "detail": (
                "선택한 무기 종류에 대한 정본 적성표와 보정값을 적용했습니다."
                if weapon_affinities
                else "무기 종류와 적성 D100 판정이 필요합니다."
            ),
        },
        "constitution": {
            "status": "resolved" if payload.constitution_roll is not None else "unresolved",
            "detail": (
                "승인된 D1000 구간으로 희귀도·세부 체질·음양 속성을 판정하고 기존 무공 피해 상성 계산에 연결했습니다."
                if payload.constitution_roll is not None
                else "체질 D1000 판정이 필요합니다."
            ),
        },
        "yin_yang": {
            "status": "resolved" if payload.yin_yang_roll is not None else "unresolved",
            "detail": (
                "D100 성향과 무공 음양 속성에 따른 피해 상응/상극 배율을 적용합니다. MP 비용·회복과 숙련 획득에는 영향을 주지 않습니다."
                if payload.yin_yang_roll is not None
                else "음양 성향 D100 판정이 필요합니다."
            ),
        },
        "realm_and_substage": {
            "status": "resolved",
            "detail": "모든 신규 캐릭터는 삼류 초입에서 시작합니다.",
        },
        "hp_and_mp": {
            "status": "resolved",
            "detail": "HP=100+STA×2, MP=50+경맥 용량×2+단전 용량×2+경지/단계 보정. 초기 보정은 0입니다.",
        },
        "meridians_and_dantian": {
            "status": "resolved",
            "detail": "초기 경맥 용량과 단전 용량은 각각 10이며 상태는 정상입니다.",
        },
        "origin_and_starting_location": {
            "status": "resolved" if selected_background is not None else "unresolved",
            "detail": (
                f"{selected_background.label} 배경의 출신·직업·세력·시작 위치를 적용합니다."
                if selected_background is not None
                else "시작 배경을 선택하면 출신·직업·세력·시작 위치가 결정됩니다."
            ),
        },
    }
    return {
        "committed": False,
        "preview_only": True,
        "talent": {
            "roll": payload.talent_roll,
            "grade": talent.value,
            "simultaneous_meditation_method_limit":
                simultaneous_meditation_method_limit(talent),
        },
        "core_stats": {
            stat: {"roll": roll, "value": core_stats[stat]}
            for stat, roll in payload.core_stat_rolls.items()
        },
        "background": (
            {
                "background_id": selected_background.background_id,
                "label": selected_background.label,
                "origin": selected_background.region,
                "starting_location": selected_background.location,
                "occupation": selected_background.occupation,
                "faction": selected_background.faction,
            }
            if selected_background is not None else None
        ),
        "weapon_affinity": weapon_affinity,
        "weapon_affinities": weapon_affinities,
        "constitution_rarity": (
            {
                "roll": payload.constitution_roll,
                "rarity": classify_constitution_rarity_roll(payload.constitution_roll).value,
                "subtype": classify_constitution_subtype_roll(payload.constitution_roll),
                "attribute": constitution_attribute_for_subtype(
                    classify_constitution_subtype_roll(payload.constitution_roll)
                ),
                "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
            }
            if payload.constitution_roll is not None else None
        ),
        "yin_yang_tendency": (
            {
                "roll": payload.yin_yang_roll,
                "type": classify_yin_yang_roll(payload.yin_yang_roll).value,
                "rarity": YIN_YANG_RARITY[
                    classify_yin_yang_roll(payload.yin_yang_roll)
                ],
                "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
            }
            if payload.yin_yang_roll is not None else None
        ),
        "unclassified_rolls": {
            key: value for key, value in {
            }.items() if value is not None
        },
        "hp_preview": {
            "sta_component": core_stats["STA"] * 2,
            "final_max_hp": initial_max_hp,
            "final_max_mp": initial_max_mp,
            "initial_realm": initial_realm,
            "initial_substage": initial_substage,
            "meridian_capacity": initial_meridian_capacity,
            "dantian_capacity": initial_dantian_capacity,
            "unresolved_components": [],
            "hp_formula": "100 + (STA * 2) + realm_bonus + constitution_bonus + permanent_bonus",
            "mp_formula": "50 + (경맥 용량 * 2) + (단전 용량 * 2) + 경지 보정 + 단계 보정",
            "preview_only": True,
        },
        "unresolved_creation_fields": unresolved,
        "creation_field_status": creation_field_status,
    }

