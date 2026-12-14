"""Player opportunity discovery tests."""
from decimal import Decimal

import pytest

from app.domain.models import CharacterRecord, CombatEncounterRecord, GameState, InjuryRecord, RewardDefinitionRecord
from app.domain.npc_models import OpportunityRecord, PlayerTravelRecord, TravelRouteRecord, TravelSegmentRecord
from app.services.player_opportunity_actions import PlayerOpportunityActions
from app.services.session import GameSession


def opportunity_session(*, location="here", available=0, expiry=10, precondition="opportunity_open", tick=0):
    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입", hp=100, max_hp=100,
        mp=90, max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location=location,
    )
    opportunity = OpportunityRecord(
        opportunity_id="cache", location_id="here",
        available_from_shijin=available, expires_at_shijin=expiry,
        precondition_key=precondition,
        reward_definition_ids=["reward"],
    )
    reward = RewardDefinitionRecord(
        reward_definition_id="reward", category="비급", name="기연 보상",
        quantity=1, status="미감정", effect=None, information_confidence="미검증",
    )
    return GameSession(GameState(
        player=player, opportunities=[opportunity], reward_definitions=[reward],
        world_tick_shijin=tick,
    ))


def test_player_can_discover_only_while_present_and_within_availability_window():
    session = opportunity_session()
    result = PlayerOpportunityActions(session).discover("cache", expected_world_tick=0)
    discovery = result.opportunities[0].discoveries[0]
    assert discovery.character_id == "player"
    assert discovery.source == "현장"
    assert discovery.discovered_at_shijin == 0
    assert any(event.event_type == "기연 발견" for event in result.events)


def test_player_discovery_rejects_wrong_location_duplicate_expiry_and_stale_tick():
    for session, expected_message, expected_tick in [
        (opportunity_session(location="elsewhere"), "not at the opportunity location", 0),
        (opportunity_session(available=1), "not available", 0),
        (opportunity_session(expiry=1, tick=1), "expired", 1),
        (opportunity_session(precondition="unknown"), "precondition is not explicitly true", 0),
    ]:
        before = session.snapshot()
        with pytest.raises(ValueError, match=expected_message):
            PlayerOpportunityActions(session).discover("cache", expected_world_tick=expected_tick)
        assert session.snapshot() == before

    session = opportunity_session()
    actions = PlayerOpportunityActions(session)
    actions.discover("cache", expected_world_tick=0)
    before = session.snapshot()
    with pytest.raises(ValueError, match="already discovered"):
        actions.discover("cache", expected_world_tick=0)
    with pytest.raises(ValueError, match="world clock changed"):
        actions.discover("cache", expected_world_tick=1)
    assert session.snapshot() == before



def test_player_acquires_only_personally_discovered_opportunity_and_receives_canonical_items():
    session = opportunity_session()
    actions = PlayerOpportunityActions(session)
    with pytest.raises(ValueError, match="personally discover"):
        actions.acquire("cache", expected_world_tick=0)
    actions.discover("cache", expected_world_tick=0)
    acquired = actions.acquire("cache", expected_world_tick=0)
    assert acquired.opportunities[0].acquisition.character_id == "player"
    assert acquired.items[0].owner_id == "player"
    assert acquired.items[0].holder_id == "player"
    assert acquired.items[0].source["opportunity_id"] == "cache"
    assert any(event.event_type == "기연 획득" for event in acquired.events)
    assert any(event.event_type == "물품 취득" for event in acquired.events)
    with pytest.raises(ValueError, match="already been acquired"):
        actions.acquire("cache", expected_world_tick=0)


def _mark_player_traveling(session):
    travel = PlayerTravelRecord(
        travel_id="player-travel-active",
        player_id="player",
        route_ids=["here-away"],
        origin_location_id="here",
        destination_location_id="away",
        segments=[TravelSegmentRecord(
            origin_location_id="here",
            destination_location_id="away",
            distance_li=Decimal("10"),
            travel_time_shijin=2,
            travel_mode="육로",
        )],
        started_at_shijin=0,
        elapsed_shijin=0,
        current_location_id="here",
        distance_traveled_li=Decimal("0"),
        speed_multiplier=Decimal("1"),
        status="이동중",
    )
    session.apply(
        lambda state: type(state).model_validate({
            **state.model_dump(),
            "travel_routes": [TravelRouteRecord(
                route_id="here-away",
                origin_location_id="here",
                destination_location_id="away",
                segments=[TravelSegmentRecord(
                    origin_location_id="here",
                    destination_location_id="away",
                    distance_li=Decimal("10"),
                    travel_time_shijin=2,
                    travel_mode="육로",
                )],
            ).model_dump()],
            "player_travels": [travel.model_dump()],
        }),
        expected_world_tick=0,
    )


def test_player_cannot_discover_opportunity_while_traveling():
    session = opportunity_session()
    _mark_player_traveling(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="traveling player cannot discover"):
        PlayerOpportunityActions(session).discover("cache", expected_world_tick=0)
    assert session.snapshot() == before


def test_player_cannot_acquire_opportunity_while_traveling():
    session = opportunity_session()
    actions = PlayerOpportunityActions(session)
    actions.discover("cache", expected_world_tick=0)
    _mark_player_traveling(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="traveling player cannot acquire"):
        actions.acquire("cache", expected_world_tick=0)
    assert session.snapshot() == before


def _mark_player_unable_to_act(session, *, fighting):
    state = session.snapshot()
    if fighting:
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
            location_id="here",
            started_at_shijin=0,
            status="진행중",
        )
        updated = {
            **state.model_dump(),
            "npcs": [opponent.model_dump()],
            "combat_encounters": [encounter.model_dump()],
        }
    else:
        injury = InjuryRecord(
            injury_id="incapacitating-injury",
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


@pytest.mark.parametrize("action_name", ["discover", "acquire"])
@pytest.mark.parametrize("fighting", [False, True], ids=["incapacitated", "fighting"])
def test_player_cannot_discover_or_acquire_opportunity_while_incapacitated_or_fighting(action_name, fighting):
    session = opportunity_session()
    actions = PlayerOpportunityActions(session)
    if action_name == "acquire":
        actions.discover("cache", expected_world_tick=0)
    _mark_player_unable_to_act(session, fighting=fighting)
    before = session.snapshot()

    with pytest.raises(ValueError, match="incapacitated or fighting player cannot"):
        getattr(actions, action_name)("cache", expected_world_tick=0)

    assert session.snapshot() == before
