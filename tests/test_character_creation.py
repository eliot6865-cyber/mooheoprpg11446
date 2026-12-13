import pytest
from uuid import UUID

from app.services.character_creation import (
    STARTING_BACKGROUNDS,
    available_starting_backgrounds,
    create_initial_campaign,
)


def _create(background_id="wudang_outer_disciple"):
    return create_initial_campaign(
        background_id=background_id,
        name="테스트 인물",
        age=20,
        gender="남성",
        talent_roll=56,
        core_stat_rolls={"STR": 50, "AGI": 60, "STA": 70, "DUR": 80, "SENSE": 90},
        weapon_affinity_roll=75,
        constitution_roll=701,
        yin_yang_roll=50,
    )


def test_starting_background_catalog_is_public_and_complete():
    choices = available_starting_backgrounds()
    assert len(choices) == len(STARTING_BACKGROUNDS) == 8
    assert {item["background_id"] for item in choices} == set(STARTING_BACKGROUNDS)


def test_campaign_creation_uses_canonical_start_time_and_resolved_rules():
    state = _create()
    player = state.player
    assert state.world_tick_shijin == 0
    assert player.name == "테스트 인물"
    assert player.talent == "수재"
    assert player.core_stats == {
        "STR": 50, "AGI": 60, "STA": 70, "DUR": 80, "SENSE": 90
    }
    assert player.realm == "삼류"
    assert player.realm_stage == "초입"
    assert player.max_hp == 240
    assert player.hp == 240
    assert player.max_mp == 90
    assert player.mp == 90
    assert player.constitution == {
        "rarity": "희귀", "roll": 701, "subtype": "음맥체",
        "attribute": "음", "effect_status": "확정"
    }
    assert player.yin_yang["type"] == "편음"
    assert player.yin_yang["effect_status"] == "확정"
    assert player.yin_yang["mechanical_effect"] == "무공 음양 속성 상응/상극에 따른 피해 배율"
    assert player.meridians_dantian["meridian_capacity"] == 10
    assert player.meridians_dantian["dantian_capacity"] == 10



def test_campaign_creation_persists_independent_affinity_for_every_weapon_family():
    from app.rules.combat import WEAPON_AFFINITY_TYPES

    rolls = {weapon_type: index + 1 for index, weapon_type in enumerate(WEAPON_AFFINITY_TYPES)}
    state = create_initial_campaign(
        background_id="wudang_outer_disciple", name="백검", age=21, gender="남성",
        talent_roll=50,
        core_stat_rolls={"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
        weapon_affinity_roll=rolls["검"], weapon_affinity_rolls=rolls,
        constitution_roll=500, yin_yang_roll=50,
    )
    assert [item.weapon_type for item in state.player.weapon_affinities] == list(WEAPON_AFFINITY_TYPES)
    assert [item.roll for item in state.player.weapon_affinities] == list(range(1, 13))
    assert state.player.weapon_affinity.weapon_type == "검"
    assert state.player.weapon_affinity.roll == rolls["검"]


def test_campaign_creation_generates_distinct_server_side_uuid4_ids():
    state = _create()
    identifiers = [
        state.player.character_id,
        state.player.martial_arts[0].martial_art_id,
        state.events[0].event_id,
        *(item.item_id for item in state.items),
    ]
    assert len(identifiers) == 5
    assert len(set(identifiers)) == 5
    assert all(UUID(identifier).version == 4 for identifier in identifiers)

def test_starting_items_have_owner_holder_and_one_acquisition_event():
    state = _create()
    player_id = state.player.character_id
    assert len(state.items) == 2
    assert len(state.events) == 1
    event_id = state.events[0].event_id
    assert {item.acquisition_event_id for item in state.items} == {event_id}
    assert all(item.owner_id == player_id and item.holder_id == player_id for item in state.items)
    assert all(item.quantity == 1 for item in state.items)


@pytest.mark.parametrize("background_id", sorted(STARTING_BACKGROUNDS))
def test_each_background_creates_a_valid_basic_starting_package(background_id):
    state = _create(background_id)
    background = STARTING_BACKGROUNDS[background_id]
    assert state.player.origin["background_id"] == background_id
    assert state.player.faction == background.faction
    assert state.player.location["place"] == background.location
    assert state.player.weapon_affinity.weapon_type == background.weapon_type
    assert state.player.currency_wen == background.currency_wen
    assert state.player.martial_arts[0].grade == "기본"
    assert state.player.martial_arts[0].techniques == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"background_id": "not-a-background"},
        {"name": "   "},
        {"age": True},
        {"gender": ""},
        {"constitution_roll": 1001},
        {"yin_yang_roll": 101},
        {"weapon_affinity_roll": 101},
    ],
)
def test_campaign_creation_rejects_invalid_inputs(overrides):
    arguments = {
        "background_id": "wudang_outer_disciple",
        "name": "테스트 인물",
        "age": 20,
        "gender": "남성",
        "talent_roll": 56,
        "core_stat_rolls": {"STR": 50, "AGI": 60, "STA": 70, "DUR": 80, "SENSE": 90},
        "weapon_affinity_roll": 75,
        "constitution_roll": 701,
        "yin_yang_roll": 50,
    }
    arguments.update(overrides)
    with pytest.raises((ValueError, TypeError)):
        create_initial_campaign(**arguments)
