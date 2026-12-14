"""Server-authoritative player travel tests."""
from decimal import Decimal

import pytest

from app.domain.calendar import format_world_datetime
from app.domain.models import CharacterRecord, CombatEncounterRecord, GameState, InjuryRecord
from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord
from app.services.npc_autonomy import advance_world_time
from app.services.player_travel_actions import PlayerTravelActions
from app.services.session import GameSession


def travel_session(*, location="origin", strength=40):
    player = CharacterRecord(
        character_id="player",
        name="주인공",
        talent="수재",
        realm="삼류",
        realm_stage="초입",
        hp=100,
        max_hp=100,
        mp=90,
        max_mp=90,
        core_stats={"STR": strength, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location=location,
    )
    route = TravelRouteRecord(
        route_id="origin-destination",
        origin_location_id="origin",
        destination_location_id="destination",
        segments=[
            TravelSegmentRecord(
                origin_location_id="origin",
                destination_location_id="destination",
                distance_li=Decimal("20"),
                travel_time_shijin=2,
                travel_mode="육로",
            )
        ],
    )
    return GameSession(GameState(player=player, travel_routes=[route], world_tick_shijin=0))


def test_player_travel_starts_on_server_selected_route_and_arrives_with_world_clock():
    session = travel_session()
    started = PlayerTravelActions(session).start_travel("destination", expected_world_tick=0)
    travel = started.player_travels[0]
    assert travel.status == "이동중"
    assert travel.route_ids == ["origin-destination"]
    assert travel.speed_multiplier == Decimal("1")
    halfway = advance_world_time(
        started, elapsed_shijin=1,
        occurred_at_by_tick={1: format_world_datetime(1)},
        world_preconditions_by_tick={},
    )
    assert halfway.player.location == "origin"
    assert halfway.player_travels[0].elapsed_shijin == 1
    arrived = advance_world_time(
        halfway, elapsed_shijin=1,
        occurred_at_by_tick={2: format_world_datetime(2)},
        world_preconditions_by_tick={},
    )
    assert arrived.player.location == "destination"
    assert arrived.player_travels[0].status == "도착"
    assert any(event.event_type == "플레이어 이동 도착" for event in arrived.events)


def test_player_travel_resolves_existing_region_place_location_shape():
    session = travel_session(location={"region": "중원", "place": "origin", "information_status": "확인"})
    started = PlayerTravelActions(session).start_travel("destination", expected_world_tick=0)
    assert started.player_travels[0].origin_location_id == "origin"
    assert started.player.location["place"] == "origin"
    assert started.player.location["location_id"] == "origin"
    arrived = advance_world_time(
        started, elapsed_shijin=2,
        occurred_at_by_tick={1: format_world_datetime(1), 2: format_world_datetime(2)},
        world_preconditions_by_tick={},
    )
    assert arrived.player.location["location_id"] == "destination"
    assert arrived.player.location["place"] == "destination"


def test_player_travel_stop_and_invalid_or_stale_actions_are_atomic():
    session = travel_session()
    actions = PlayerTravelActions(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="no canonical travel route"):
        actions.start_travel("unknown", expected_world_tick=0)
    with pytest.raises(ValueError, match="world clock changed"):
        actions.start_travel("destination", expected_world_tick=1)
    assert session.snapshot() == before
    actions.start_travel("destination", expected_world_tick=0)
    stopped = actions.stop_travel(expected_world_tick=0)
    assert stopped.player_travels[0].status == "중단"
    assert stopped.world_tick_shijin == 0


def test_player_cannot_start_travel_twice():
    session = travel_session()
    actions = PlayerTravelActions(session)
    actions.start_travel("destination", expected_world_tick=0)
    with pytest.raises(ValueError, match="already traveling"):
        actions.start_travel("destination", expected_world_tick=0)


@pytest.mark.parametrize("condition", ["zero_hp", "incapacitated", "combat"])
def test_player_cannot_start_travel_when_unable_to_act(condition):
    session = travel_session()
    state = session.snapshot()
    updated = {**state.model_dump()}
    if condition == "zero_hp":
        updated["player"] = state.player.model_copy(update={"hp": 0}).model_dump()
    elif condition == "incapacitated":
        injury = InjuryRecord(
            injury_id="incapacitating-injury",
            name="행동 불능 부상",
            severity="중증",
            incapacitated=True,
        )
        updated["player"] = state.player.model_copy(update={"injuries": [injury]}).model_dump()
    else:
        opponent = state.player.model_copy(update={
            "character_id": "opponent",
            "name": "상대",
        })
        encounter = CombatEncounterRecord(
            encounter_id="active-encounter",
            participant_ids=["player", "opponent"],
            turn_order=["player", "opponent"],
            ap_per_round={"player": 2, "opponent": 2},
            ap_remaining={"player": 2, "opponent": 2},
            current_actor_id="player",
            location_id="origin",
            started_at_shijin=0,
            status="진행중",
        )
        updated["npcs"] = [opponent.model_dump()]
        updated["combat_encounters"] = [encounter.model_dump()]
    session.apply(
        lambda current: GameState.model_validate(updated),
        expected_world_tick=0,
    )
    before = session.snapshot()

    expected_message = "active combat" if condition == "combat" else "incapacitated player"
    with pytest.raises(ValueError, match=expected_message):
        PlayerTravelActions(session).start_travel("destination", expected_world_tick=0)

    assert session.snapshot() == before

