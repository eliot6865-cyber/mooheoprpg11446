import pytest

from app.domain.models import CharacterRecord, GameState, InjuryRecord, MartialArtRecord, TechniqueRecord
from app.services.player_training_actions import PlayerTrainingActions
from app.services.session import GameSession


def training_session(*, talent="수재"):
    player = CharacterRecord(
        character_id="player",
        name="주인공",
        talent=talent,
        realm="삼류",
        realm_stage="초입",
        hp=100,
        max_hp=100,
        mp=90,
        max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="yard",
        martial_arts=[MartialArtRecord(
            martial_art_id="sword-art",
            name="기초검법",
            category="검법",
            martial_realm_stars=1,
            overall_mastery_stars=1,
            overall_mastery_xp=0,
            techniques=[TechniqueRecord(
                technique_id="slash",
                name="횡베기",
                kind="공격",
                ap_cost=1,
                mp_cost=5,
                base_damage=10,
                mastery_stars=1,
                mastery_xp=0,
            )],
        )],
    )
    return GameSession(GameState(player=player, world_tick_shijin=0))


def test_core_stat_training_generates_server_xp_from_talent_and_quality_rolls(monkeypatch):
    import app.services.player_training_actions as training_module

    rolls = iter([94, 99])
    monkeypatch.setattr(training_module.secrets, "randbelow", lambda upper: next(rolls))
    session = training_session(talent="수재")
    result = PlayerTrainingActions(session).train(
        "core_stat", "STR", elapsed_shijin=2, expected_world_tick=0,
    )
    assert result.world_tick_shijin == 2
    assert result.player.core_stats["STR"] == 40
    assert result.player.xp["STR"] == 24
    training_event = next(event for event in result.events if event.event_type == "수련")
    assert training_event.conditions[0]["quality_rolls"] == [95, 100]
    assert training_event.conditions[0]["xp_by_shijin"] == [10, 14]
    assert "24 XP" in training_event.result


def test_technique_training_advances_only_the_selected_technique(monkeypatch):
    import app.services.player_training_actions as training_module

    monkeypatch.setattr(training_module.secrets, "randbelow", lambda upper: 99)
    session = training_session(talent="범부")
    result = PlayerTrainingActions(session).train(
        "technique", "sword-art", technique_id="slash",
        elapsed_shijin=1, expected_world_tick=0,
    )
    art = result.player.martial_arts[0]
    assert art.overall_mastery_xp == 0
    assert art.techniques[0].mastery_xp == 12
    assert result.world_tick_shijin == 1


@pytest.mark.parametrize(
    ("training_type", "target_id", "expected_score_key", "expected_capacity_key", "expected_xp_key"),
    [
        ("insight", "sword", "sword", None, None),
        ("meridian", "meridian", None, "meridian_capacity", "meridian_capacity_xp"),
        ("dantian", "dantian", None, "dantian_capacity", "dantian_capacity_xp"),
    ],
)
def test_insight_meridian_and_dantian_training_apply_server_xp_and_record_each_tick(
    monkeypatch, training_type, target_id, expected_score_key, expected_capacity_key, expected_xp_key,
):
    import app.services.player_training_actions as training_module

    monkeypatch.setattr(training_module.secrets, "randbelow", lambda upper: 99)
    session = training_session(talent="수재")
    player = session.snapshot().player
    player = player.model_copy(update={
        "meridians_dantian": {
            "meridian_capacity": 10,
            "dantian_capacity": 10,
            "meridian_capacity_xp": 0,
            "dantian_capacity_xp": 0,
            "meridian_condition": "정상",
        },
    })
    session = GameSession(GameState.model_validate({
        **session.snapshot().model_dump(),
        "player": player.model_dump(),
    }))
    result = PlayerTrainingActions(session).train(
        training_type, target_id, elapsed_shijin=8, expected_world_tick=0,
    )
    assert result.world_tick_shijin == 8
    event = next(item for item in result.events if item.event_type == "수련")
    assert event.conditions[0]["quality_rolls"] == [100] * 8
    assert event.conditions[0]["xp_by_shijin"] == [14] * 8
    assert event.conditions[0]["target_id"] == target_id
    if expected_score_key is not None:
        assert result.player.insights[expected_score_key] == 2
        assert result.player.insight_xp[expected_score_key] == 12
    else:
        assert result.player.meridians_dantian[expected_capacity_key] == 11
        assert result.player.meridians_dantian[expected_xp_key] == 12
        assert result.player.mp == 90


def test_training_rejects_client_xp_and_stale_or_invalid_actions_atomically():
    session = training_session()
    actions = PlayerTrainingActions(session)
    before = session.snapshot()
    with pytest.raises(TypeError):
        actions.train("core_stat", "STR", elapsed_shijin=1, gained_xp=999)
    with pytest.raises(ValueError, match="world clock changed"):
        actions.train("core_stat", "STR", elapsed_shijin=1, expected_world_tick=1)
    with pytest.raises(ValueError, match="unsupported training type"):
        actions.train("invented", "STR", elapsed_shijin=1, expected_world_tick=0)
    assert session.snapshot() == before


@pytest.mark.parametrize("condition", ["zero_hp", "incapacitating_injury"])
def test_training_rejects_zero_hp_or_incapacitating_injury(condition):
    session = training_session()
    state = session.snapshot()
    if condition == "zero_hp":
        player = state.player.model_copy(update={"hp": 0})
    else:
        injury = InjuryRecord(
            injury_id="training-incapacitating-injury",
            name="행동 불능 부상",
            severity="중증",
            incapacitated=True,
        )
        player = state.player.model_copy(update={"injuries": [injury]})
    updated = {**state.model_dump(), "player": player.model_dump()}
    session.apply(
        lambda current: GameState.model_validate(updated),
        expected_world_tick=0,
    )
    before = session.snapshot()

    with pytest.raises(ValueError, match="incapacitated player cannot train"):
        PlayerTrainingActions(session).train(
            "core_stat", "STR", elapsed_shijin=1, expected_world_tick=0,
        )

    assert session.snapshot() == before


def test_training_requires_known_talent_and_cannot_run_during_combat():
    session = training_session(talent=None)
    actions = PlayerTrainingActions(session)
    with pytest.raises(ValueError, match="known talent"):
        actions.train("core_stat", "STR", elapsed_shijin=1, expected_world_tick=0)
    assert session.snapshot().world_tick_shijin == 0



def test_training_rejects_player_travel_without_advancing_time():
    from decimal import Decimal
    from app.domain.npc_models import PlayerTravelRecord, TravelRouteRecord, TravelSegmentRecord

    session = training_session()
    state = session.snapshot()
    segment = TravelSegmentRecord(
        origin_location_id="yard",
        destination_location_id="road",
        distance_li=Decimal("10"),
        travel_time_shijin=2,
        travel_mode="육로",
    )
    route = TravelRouteRecord(
        route_id="training-route",
        origin_location_id="yard",
        destination_location_id="road",
        segments=[segment],
    )
    travel = PlayerTravelRecord(
        travel_id="training-trip",
        player_id="player",
        route_ids=["training-route"],
        origin_location_id="yard",
        destination_location_id="road",
        segments=[segment],
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="yard",
        distance_traveled_li=Decimal("0"),
        speed_multiplier=Decimal("1"),
        status="이동중",
    )
    traveling = GameState.model_validate({
        **state.model_dump(),
        "travel_routes": [route.model_dump()],
        "player_travels": [travel.model_dump()],
    })
    session = GameSession(traveling)
    before = session.snapshot()

    with pytest.raises(ValueError, match="training cannot be performed while traveling"):
        PlayerTrainingActions(session).train(
            "core_stat", "STR", elapsed_shijin=1, expected_world_tick=0,
        )

    assert session.snapshot() == before


def test_training_rejects_active_combat_without_advancing_time():
    from app.domain.models import CombatEncounterRecord

    session = training_session()
    state = session.snapshot()
    opponent = CharacterRecord(
        character_id="opponent", name="상대", realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=100, max_mp=100,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="yard",
    )
    encounter = CombatEncounterRecord(
        encounter_id="training-combat",
        participant_ids=["player", "opponent"],
        turn_order=["player", "opponent"],
        ap_per_round={"player": 2, "opponent": 2},
        ap_remaining={"player": 2, "opponent": 2},
        current_actor_id="player",
        location_id="yard",
        started_at_shijin=0,
        status="진행중",
    )
    active = GameState.model_validate({
        **state.model_dump(),
        "npcs": [opponent.model_dump()],
        "combat_encounters": [encounter.model_dump()],
    })
    session = GameSession(active)
    before = session.snapshot()

    with pytest.raises(ValueError, match="training cannot be performed during active combat"):
        PlayerTrainingActions(session).train(
            "core_stat", "STR", elapsed_shijin=1, expected_world_tick=0,
        )

    assert session.snapshot() == before


def test_training_api_calculates_xp_on_server_and_rejects_client_xp(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    import app.services.player_training_actions as training_module

    session = training_session(talent="범부")
    monkeypatch.setattr(main_module, "get_authenticated_game_session", lambda request: session)
    monkeypatch.setattr(training_module.secrets, "randbelow", lambda upper: 99)
    client = TestClient(main_module.app)
    forged = client.post("/api/v1/player/actions/train", json={
        "training_type": "core_stat", "target_id": "STR",
        "elapsed_shijin": 1, "expected_world_tick": 0, "gained_xp": 999,
    })
    assert forged.status_code == 422
    response = client.post("/api/v1/player/actions/train", json={
        "training_type": "core_stat", "target_id": "STR",
        "elapsed_shijin": 1, "expected_world_tick": 0,
    })
    assert response.status_code == 200
    assert session.snapshot().player.xp["STR"] == 12
    assert session.snapshot().world_tick_shijin == 1

def test_meditation_method_profile_controls_max_mp_and_recovery_atomically():
    from app.services.player_progression_actions import PlayerProgressionActions

    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=0, max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="yard",
        meridians_dantian={"meridian_capacity": 10, "dantian_capacity": 10},
        martial_arts=[MartialArtRecord(
            martial_art_id="taixu-heart", name="태허심법", category="심법",
            meditation_max_mp_override=120, meditation_recovery_per_shijin=15,
        )],
    )
    session = GameSession(GameState(player=player, world_tick_shijin=0))
    result = PlayerProgressionActions(session).recover(
        "meditation", 2, meditation_method_id="taixu-heart", expected_world_tick=0,
    )
    assert result.world_tick_shijin == 2
    assert result.player.max_mp == 120
    assert result.player.mp == 30
    assert result.player.meridians_dantian["active_meditation_method_id"] == "taixu-heart"


def test_default_meditation_clears_active_method_and_restores_standard_max_mp():
    from app.services.player_progression_actions import PlayerProgressionActions

    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=0, max_mp=120,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="yard",
        meridians_dantian={
            "meridian_capacity": 10, "dantian_capacity": 10,
            "active_meditation_method_id": "taixu-heart",
        },
        martial_arts=[MartialArtRecord(
            martial_art_id="taixu-heart", name="태허심법", category="심법",
            meditation_max_mp_override=120, meditation_recovery_per_shijin=15,
        )],
    )
    session = GameSession(GameState(player=player, world_tick_shijin=0))
    result = PlayerProgressionActions(session).recover(
        "meditation", 2, meditation_method_id=None, expected_world_tick=0,
    )
    assert result.player.max_mp == 90
    assert result.player.mp == 18
    assert "active_meditation_method_id" not in result.player.meridians_dantian


def test_meditation_rejects_unknown_or_non_meditation_method_without_advancing_time():
    from app.services.player_progression_actions import PlayerProgressionActions

    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입",
        hp=100, max_hp=100, mp=0, max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="yard",
        meridians_dantian={"meridian_capacity": 10, "dantian_capacity": 10},
        martial_arts=[MartialArtRecord(martial_art_id="sword-art", name="기초검법", category="검법")],
    )
    session = GameSession(GameState(player=player, world_tick_shijin=0))
    actions = PlayerProgressionActions(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="known 심법"):
        actions.recover("meditation", 1, meditation_method_id="missing", expected_world_tick=0)
    with pytest.raises(ValueError, match="known 심법"):
        actions.recover("meditation", 1, meditation_method_id="sword-art", expected_world_tick=0)
    with pytest.raises(ValueError, match="only be selected for meditation"):
        actions.recover("rest", 1, meditation_method_id="sword-art", expected_world_tick=0)
    assert session.snapshot() == before


def test_meditation_profile_fields_are_restricted_to_simbeop_records():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="meditation profile fields require a 심법 category"):
        MartialArtRecord(
            martial_art_id="sword-art", name="기초검법", category="검법",
            meditation_recovery_per_shijin=10,
        )
