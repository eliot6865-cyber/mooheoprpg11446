from types import SimpleNamespace

from app.services.character_creation_preview import preview_character_rolls


def test_character_creation_preview_is_pure_and_complete():
    payload = SimpleNamespace(
        talent_roll=50,
        core_stat_rolls={"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
        weapon_type=None,
        background_id=None,
        weapon_affinity_roll=None,
        constitution_roll=500,
        yin_yang_roll=50,
    )
    result = preview_character_rolls(payload)

    assert result["committed"] is False
    assert result["preview_only"] is True
    assert result["talent"]["roll"] == 50
    assert set(result["core_stats"]) == {"STR", "AGI", "STA", "DUR", "SENSE"}
    assert result["constitution_rarity"]["roll"] == 500
    assert result["yin_yang_tendency"]["type"]
    assert result["hp_preview"]["preview_only"] is True
    assert "origin_and_starting_location" in result["unresolved_creation_fields"]


def test_character_creation_preview_resolves_each_weapon_family_independently():
    from app.rules.combat import WEAPON_AFFINITY_TYPES

    payload = SimpleNamespace(
        talent_roll=50,
        core_stat_rolls={"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
        weapon_type="검",
        background_id=None,
        weapon_affinity_roll=1,
        weapon_affinity_rolls={kind: index + 1 for index, kind in enumerate(WEAPON_AFFINITY_TYPES)},
        constitution_roll=500,
        yin_yang_roll=50,
    )
    result = preview_character_rolls(payload)
    assert [item["weapon_type"] for item in result["weapon_affinities"]] == list(WEAPON_AFFINITY_TYPES)
    assert [item["roll"] for item in result["weapon_affinities"]] == list(range(1, 13))
    assert result["weapon_affinity"]["weapon_type"] == "검"
    assert result["weapon_affinity"]["grade"] == "둔함"
