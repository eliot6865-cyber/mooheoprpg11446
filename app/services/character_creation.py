"""Canonical first-campaign character and background initialization.

Background packages are product defaults approved for the beta. They grant
only basic training records; no unverified technique damage, AP/MP cost,
constitution effect, or hidden aptitude bonus is inferred here.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import (
    CharacterRecord,
    EventRecord,
    GameState,
    ItemRecord,
    MartialArtRecord,
    WeaponAffinityRecord,
)
from app.rules.calculations import calculate_max_hp, calculate_max_mp
from app.rules.character import (
    classify_constitution_subtype_roll,
    constitution_attribute_for_subtype,
    classify_constitution_rarity_roll,
    classify_talent_roll,
    classify_yin_yang_roll,
    YIN_YANG_RARITY,
    resolve_initial_core_stats,
)
from app.rules.combat import (
    classify_weapon_affinity_roll, WEAPON_AFFINITY_TYPES, WEAPON_AFFINITY_ROLL_FIELDS,
)


@dataclass(frozen=True)
class StartingBackground:
    background_id: str
    label: str
    occupation: str
    faction: str | None
    region: str
    location: str
    weapon_type: str
    training_name: str
    training_category: str
    currency_wen: int
    weapon_name: str
    weapon_weight_kg: str
    clothing_name: str
    clothing_weight_kg: str


STARTING_BACKGROUNDS: dict[str, StartingBackground] = {
    "shaolin_outer_disciple": StartingBackground(
        "shaolin_outer_disciple", "소림 외문 제자", "문파 외문 제자", "소림 계통",
        "중원·하남", "등봉 소실산 일대", "봉", "기초 봉술", "봉법", 300,
        "하급 목봉", "1.2", "수련복", "0.8",
    ),
    "wudang_outer_disciple": StartingBackground(
        "wudang_outer_disciple", "무당 외문 제자", "문파 외문 제자", "무당 계통",
        "산남동도", "무당산 일대", "검", "기초 검식", "검법", 300,
        "하급 철검", "1.4", "도복", "0.8",
    ),
    "huashan_outer_disciple": StartingBackground(
        "huashan_outer_disciple", "화산 외문 제자", "문파 외문 제자", "화산 계통",
        "중원·관중", "화산 일대", "검", "기초 검식", "검법", 300,
        "하급 철검", "1.4", "수련복", "0.8",
    ),
    "qingcheng_outer_disciple": StartingBackground(
        "qingcheng_outer_disciple", "청성 외문 제자", "문파 외문 제자", "청성 계통",
        "사천·검남", "성도 서쪽 청성산 일대", "검", "기초 검식", "검법", 300,
        "하급 철검", "1.4", "수련복", "0.8",
    ),
    "family_branch": StartingBackground(
        "family_branch", "세가 방계", "가문 방계 무인", "모용세가",
        "북방·하북", "하북 모용세가 근거지", "검", "가문 기초 검술", "검법", 1000,
        "하급 철검", "1.4", "가문 평상복", "0.9",
    ),
    "escort_guard": StartingBackground(
        "escort_guard", "표국 호위", "표국 호위 무인", "철위표국",
        "중원·하남", "낙양", "도", "기초 호위 도법", "도법", 700,
        "하급 환도", "1.5", "호위 복장", "1.0",
    ),
    "merchant_guard": StartingBackground(
        "merchant_guard", "상단 호위", "상단 호위 무인", "칠성상회",
        "강남·회남", "양주", "창", "기초 창술", "창법", 900,
        "하급 장창", "2.0", "여행 호위복", "1.0",
    ),
    "wandering_martial_artist": StartingBackground(
        "wandering_martial_artist", "유랑 무인", "유랑 무인", None,
        "중원", "장안", "검", "기초 검식", "검법", 400,
        "하급 철검", "1.4", "여행복", "0.9",
    ),
}


def available_starting_backgrounds() -> list[dict[str, str | int | None]]:
    """Return public choices only; no hidden world/NPC state is exposed."""
    return [
        {
            "background_id": item.background_id,
            "label": item.label,
            "occupation": item.occupation,
            "faction": item.faction,
            "region": item.region,
            "location": item.location,
            "weapon_type": item.weapon_type,
            "training_name": item.training_name,
            "currency_wen": item.currency_wen,
            "weapon_name": item.weapon_name,
            "weapon_weight_kg": item.weapon_weight_kg,
            "clothing_name": item.clothing_name,
            "clothing_weight_kg": item.clothing_weight_kg,
        }
        for item in STARTING_BACKGROUNDS.values()
    ]


def create_initial_campaign(
    *,
    background_id: str,
    name: str,
    age: int,
    gender: str,
    talent_roll: int,
    core_stat_rolls: dict[str, int],
    weapon_affinity_roll: int,
    constitution_roll: int,
    yin_yang_roll: int,
    weapon_affinity_rolls: dict[str, int] | None = None,
) -> GameState:
    """Create a complete, validated starting player state at 900-01-01 자시.

    Canonical entity IDs are generated here with server-side UUIDv4. Dice
    results are supplied by the trusted server; this function never rolls or
    rerolls them.
    """
    background = STARTING_BACKGROUNDS.get(background_id)
    if background is None:
        raise ValueError("unknown starting background")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("character name must not be blank")
    if isinstance(age, bool) or not isinstance(age, int) or age < 0:
        raise ValueError("age must be a non-negative integer")
    if not isinstance(gender, str) or not gender.strip():
        raise ValueError("gender must not be blank")

    ids = {
        key: str(uuid4())
        for key in (
            "character_id",
            "martial_art_id",
            "starting_event_id",
            "weapon_item_id",
            "clothing_item_id",
        )
    }

    talent = classify_talent_roll(talent_roll)
    stats = resolve_initial_core_stats(core_stat_rolls)
    resolved_affinity_rolls = dict(weapon_affinity_rolls or {background.weapon_type: weapon_affinity_roll})
    if set(resolved_affinity_rolls) - set(WEAPON_AFFINITY_TYPES):
        raise ValueError("unknown weapon type in weapon affinity rolls")
    affinity_records = [
        WeaponAffinityRecord(
            weapon_type=weapon_type,
            grade=classify_weapon_affinity_roll(roll).value,
            roll=roll,
        )
        for weapon_type in WEAPON_AFFINITY_TYPES
        if (roll := resolved_affinity_rolls.get(weapon_type)) is not None
    ]
    primary_affinity = next(
        (record for record in affinity_records if record.weapon_type == background.weapon_type),
        None,
    )
    if primary_affinity is None:
        raise ValueError("starting weapon type requires a weapon affinity roll")
    constitution_rarity = classify_constitution_rarity_roll(constitution_roll)
    yin_yang_type = classify_yin_yang_roll(yin_yang_roll)

    # Neutral initial capacities are explicit beta defaults. Their only
    # numerical use is the already-defined maximum-MP formula.
    meridian_capacity = 10
    dantian_capacity = 10
    realm = "삼류"
    realm_stage = "초입"
    max_hp = calculate_max_hp(
        sta=stats["STA"],
        realm_bonus=0,
        constitution_bonus=0,
        permanent_bonus=0,
    )
    max_mp = calculate_max_mp(
        meridian_capacity=meridian_capacity,
        dantian_capacity=dantian_capacity,
        realm=realm,
        substage=realm_stage,
    )

    character_id = ids["character_id"]
    location = {
        "region": background.region,
        "place": background.location,
        "location_id": background.location,
        "information_status": "확인",
    }
    player = CharacterRecord(
        character_id=character_id,
        name=name.strip(),
        age=age,
        gender=gender.strip(),
        origin={
            "background_id": background.background_id,
            "label": background.label,
        },
        occupation=background.occupation,
        faction=background.faction,
        talent=talent.value,
        constitution={
            "rarity": constitution_rarity.value,
            "roll": constitution_roll,
            "subtype": classify_constitution_subtype_roll(constitution_roll),
            "attribute": constitution_attribute_for_subtype(
                classify_constitution_subtype_roll(constitution_roll)
            ),
            "effect_status": "확정",
        },
        yin_yang={
            "type": yin_yang_type.value,
            "roll": yin_yang_roll,
            "rarity": YIN_YANG_RARITY[yin_yang_type],
            "effect_status": "확정",
            "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
        },
        weapon_affinity=primary_affinity,
        weapon_affinities=affinity_records,
        realm=realm,
        realm_stage=realm_stage,
        hp=max_hp,
        max_hp=max_hp,
        mp=max_mp,
        max_mp=max_mp,
        currency_wen=background.currency_wen,
        core_stats=stats,
        xp={key: 0 for key in stats},
        meridians_dantian={
            "meridian_capacity": meridian_capacity,
            "meridian_capacity_xp": 0,
            "meridian_condition": "정상",
            "dantian_capacity": dantian_capacity,
            "dantian_capacity_xp": 0,
        },
        martial_arts=[
            MartialArtRecord(
                martial_art_id=ids["martial_art_id"],
                name=background.training_name,
                category=background.training_category,
                compatible_weapons=[background.weapon_type],
                grade="기본",
                manual_completeness="기초 동작만 전수; 개별 초식 수치 미확정",
                techniques=[],
                information_confidence="시작 배경에 따른 기초 교육",
            )
        ],
        location=location,
    )

    event_id = ids["starting_event_id"]
    event = EventRecord(
        event_id=event_id,
        occurred_at=format_world_datetime(0),
        location=location,
        cause={"type": "campaign_initialization", "background_id": background_id},
        related_entities=[character_id],
        event_type="캐릭터 생성 및 시작 물품 지급",
        result={
            "background": background.label,
            "faction": background.faction,
            "starting_currency_wen": background.currency_wen,
            "granted_item_ids": [ids["weapon_item_id"], ids["clothing_item_id"]],
        },
        information_visibility="본인 확인",
        information_confidence="시스템 생성 기록",
    )

    items = [
        ItemRecord(
            item_id=ids["weapon_item_id"],
            category="무기",
            name=background.weapon_name,
            quantity=1,
            weight=Decimal(background.weapon_weight_kg),
            owner_id=character_id,
            holder_id=character_id,
            current_location=location,
            status="보유",
            effect=None,
            source={"event_id": event_id, "background_id": background_id},
            acquisition_event_id=event_id,
            information_confidence="확인",
        ),
        ItemRecord(
            item_id=ids["clothing_item_id"],
            category="의복",
            name=background.clothing_name,
            quantity=1,
            weight=Decimal(background.clothing_weight_kg),
            owner_id=character_id,
            holder_id=character_id,
            current_location=location,
            status="보유",
            effect=None,
            source={"event_id": event_id, "background_id": background_id},
            acquisition_event_id=event_id,
            information_confidence="확인",
        ),
    ]

    return GameState(
        player=player,
        items=items,
        events=[event],
        world_state={
            "rule_version": "1.1",
            "world_version": "2.0",
            "campaign_start": "서기 900년 1월 1일 자시",
            "starting_background_id": background_id,
            "starting_region": background.region,
            "starting_location": background.location,
        },
        world_tick_shijin=0,
    )


__all__ = [
    "STARTING_BACKGROUNDS",
    "available_starting_backgrounds",
    "create_initial_campaign",
]
