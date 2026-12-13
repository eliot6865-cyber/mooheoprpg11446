import pytest
from pydantic import ValidationError
from app.domain.models import CharacterRecord, MartialArtRecord
from app.services.character_development import (
    INSIGHT_AREAS, REALM_CAPACITY_LIMITS,
    apply_insight_xp, apply_meridian_dantian_xp,
)


def player(*, realm="삼류", meridian=10, dantian=10, condition="정상", max_mp=90, mp=50):
    return CharacterRecord(
        character_id="development-player", name="성장 시험자",
        realm=realm, realm_stage="초입", mp=mp, max_mp=max_mp,
        meridians_dantian={
            "meridian_capacity": meridian, "meridian_capacity_xp": 0,
            "meridian_condition": condition, "dantian_capacity": dantian,
            "dantian_capacity_xp": 0,
        },
    )


def test_all_ten_insight_domains_are_supported_and_start_at_one():
    assert len(INSIGHT_AREAS) == 10
    updated = apply_insight_xp(player(), area="sword", gained_xp=100)
    assert updated.insights["sword"] == 2
    assert updated.insight_xp["sword"] == 0


def test_insight_xp_carries_remainder_and_caps_at_100():
    first = apply_insight_xp(player(), area="sword", gained_xp=250)
    assert first.insights["sword"] == 3
    assert first.insight_xp["sword"] == 50
    maxed = apply_insight_xp(
        first.model_copy(update={"insights": {"sword": 99}, "insight_xp": {"sword": 50}}),
        area="sword", gained_xp=100,
    )
    assert maxed.insights["sword"] == 100
    assert maxed.insight_xp["sword"] == 0


def test_insight_xp_rejects_unknown_area_and_invalid_amount():
    with pytest.raises(ValueError, match="unknown insight"):
        apply_insight_xp(player(), area="alchemy", gained_xp=100)
    with pytest.raises(ValueError, match="non-negative"):
        apply_insight_xp(player(), area="sword", gained_xp=-1)


def test_capacity_xp_grows_independently_and_recalculates_max_mp_without_healing():
    updated = apply_meridian_dantian_xp(player(), channel="meridian", gained_xp=150)
    assert updated.meridians_dantian["meridian_capacity"] == 11
    assert updated.meridians_dantian["meridian_capacity_xp"] == 50
    assert updated.max_mp == 92
    assert updated.mp == 50
    dantian = apply_meridian_dantian_xp(updated, channel="dantian", gained_xp=100)
    assert dantian.meridians_dantian["dantian_capacity"] == 11
    assert dantian.max_mp == 94


def test_capacity_growth_preserves_explicit_meditation_max_mp_override():
    original = player(max_mp=180, mp=50)
    updated = apply_meridian_dantian_xp(original, channel="meridian", gained_xp=100)
    assert updated.meridians_dantian["meridian_capacity"] == 11
    assert updated.max_mp == 180
    assert updated.mp == 50


def test_capacity_growth_is_limited_by_cultivation_realm():
    with pytest.raises(ValueError, match="current realm limit"):
        apply_meridian_dantian_xp(player(meridian=20), channel="meridian", gained_xp=100)
    assert REALM_CAPACITY_LIMITS["생사경"] == 100


def test_capacity_growth_requires_initialized_capacity_and_normal_meridians():
    with pytest.raises(ValueError, match="initialized"):
        apply_meridian_dantian_xp(
            CharacterRecord(character_id="legacy", name="구형 저장본", realm="삼류", realm_stage="초입"),
            channel="meridian", gained_xp=100,
        )
    with pytest.raises(ValueError, match="prevent capacity growth"):
        apply_meridian_dantian_xp(player(condition="폐색"), channel="dantian", gained_xp=100)


def test_character_rejects_invalid_insight_and_capacity_xp():
    with pytest.raises(ValidationError, match="insight XP"):
        CharacterRecord(character_id="bad-insight", name="잘못된 통찰", insight_xp={"sword": 100})
    with pytest.raises(ValidationError, match="meridian_capacity_xp"):
        CharacterRecord(
            character_id="bad-capacity", name="잘못된 경맥",
            meridians_dantian={"meridian_capacity": 10, "meridian_capacity_xp": 100},
        )

def test_capacity_growth_keeps_selected_meditation_method_max_mp_profile():
    base = player(max_mp=120, mp=50)
    method = MartialArtRecord(
        martial_art_id="taixu-heart",
        name="태허심법",
        category="심법",
        meditation_max_mp_override=120,
        meditation_recovery_per_shijin=15,
    )
    original = CharacterRecord.model_validate({
        **base.model_dump(),
        "martial_arts": [method],
        "meridians_dantian": {
            **base.meridians_dantian,
            "active_meditation_method_id": "taixu-heart",
        },
    })
    updated = apply_meridian_dantian_xp(original, channel="meridian", gained_xp=100)
    assert updated.meridians_dantian["meridian_capacity"] == 11
    assert updated.max_mp == 120
    assert updated.mp == 50
