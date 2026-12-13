"""Contract tests for preview-only character creation API."""

from fastapi.testclient import TestClient

import app.main as main


def test_random_character_preview_uses_only_supported_rolls_and_never_commits(monkeypatch):
    """Server rolls confirmed fields while preserving unresolved raw values."""
    rolls = iter([0, 54, 55, 84, 85, 95, 96, *([0] * 11), 998, 99])
    monkeypatch.setattr(main.secrets, "randbelow", lambda upper: next(rolls))

    response = TestClient(main.app).post(
        "/api/v1/character/roll-preview/random",
        json={"weapon_type": "검"},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["roll_source"] == "server_secure_random"
    assert result["committed"] is False
    assert result["preview_only"] is True

    assert result["talent"] == {
        "roll": 1,
        "grade": "범부",
        "simultaneous_meditation_method_limit": 1,
    }
    assert {
        stat: result["core_stats"][stat]["roll"]
        for stat in ("STR", "AGI", "STA", "DUR", "SENSE")
    } == {
        "STR": 55,
        "AGI": 56,
        "STA": 85,
        "DUR": 86,
        "SENSE": 96,
    }
    assert result["weapon_affinity"]["roll"] == 97
    assert result["weapon_affinity"]["grade"] == "천부적"
    assert len(result["weapon_affinities"]) == 12
    assert result["weapon_affinities"][0]["weapon_type"] == "검"
    assert result["weapon_affinities"][0]["roll"] == 97
    assert result["constitution_rarity"] == {
        "roll": 999, "rarity": "전설", "subtype": "음양조화체",
        "attribute": "중성", "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
    }
    assert result["yin_yang_tendency"] == {
        "roll": 100, "type": "음양동체", "rarity": "전설", "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
    }
    assert result["unclassified_rolls"] == {}
    assert result["creation_field_status"]["constitution"]["status"] == "resolved"
    assert result["creation_field_status"]["yin_yang"]["status"] == "resolved"
    assert result["hp_preview"]["final_max_hp"] is not None
    assert result["hp_preview"]["final_max_mp"] == 90
    assert result["creation_field_status"]["realm_and_substage"]["status"] == "resolved"
    assert result["creation_field_status"]["hp_and_mp"]["status"] == "resolved"
    assert result["creation_field_status"]["meridians_and_dantian"]["status"] == "resolved"
    assert "realm_and_substage" not in result["unresolved_creation_fields"]
    assert result["creation_field_status"]["realm_and_substage"]["status"] == "resolved"
    assert "meridians_and_dantian" not in result["unresolved_creation_fields"]
    assert result["creation_field_status"]["meridians_and_dantian"]["status"] == "resolved"


def test_random_character_preview_rejects_blank_weapon_type():
    response = TestClient(main.app).post(
        "/api/v1/character/roll-preview/random",
        json={"weapon_type": "   "},
    )

    assert response.status_code == 422


def test_preview_accepts_d1000_constitution_rarity_and_resolves_subtype():
    response = TestClient(main.app).post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {
                "STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50,
            },
            "constitution_roll": 964,
            "yin_yang_roll": 50,
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["constitution_rarity"] == {
        "roll": 964,
        "rarity": "특수",
        "subtype": "금강체",
        "attribute": "중성",
        "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
    }
    assert result["creation_field_status"]["constitution"]["status"] == "resolved"
    assert result["hp_preview"]["final_max_hp"] == 200
