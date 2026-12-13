import uuid
from decimal import Decimal, ROUND_CEILING

import pytest

from app.domain.models import CharacterRecord, GameState
from app.services.initial_world import FACTION_ROSTER, NPC_ROSTER, OPPORTUNITY_SEEDS, QUEST_SEEDS, TRAVEL_ROUTE_SEEDS, initialize_canonical_world
from app.services.npc_autonomy import generate_npc_opportunity_goals, generate_npc_quest_goals
from app.domain.calendar import format_world_datetime
from app.services.player_views import get_player_known_information, get_player_opportunity_journal


def _player_state():
    return GameState(player=CharacterRecord(
        character_id=str(uuid.uuid4()),
        name="시험자",
        realm="삼류",
        realm_stage="초입",
        hp=100,
        max_hp=100,
        mp=90,
        max_mp=90,
        core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
    ))


def test_initial_world_seeds_only_canonical_public_npcs_and_factions():
    seeded = initialize_canonical_world(_player_state())

    assert len(NPC_ROSTER) == 10
    assert len(seeded.npcs) == 10
    assert len(seeded.factions) == len(FACTION_ROSTER) == 21

    ids = [npc.character_id for npc in seeded.npcs]
    assert len(ids) == len(set(ids))
    assert all(uuid.UUID(value).version == 4 for value in ids)

    by_name = {npc.name: npc for npc in seeded.npcs}
    assert set(by_name) == {entry["name"] for entry in NPC_ROSTER}
    # Canon records reported realms as public reputation, not verified NPC stats.
    assert all(npc.realm is None and npc.core_stats == {} for npc in seeded.npcs)
    from app.rules.combat import WEAPON_AFFINITY_TYPES
    assert all([item.weapon_type for item in npc.weapon_affinities] == list(WEAPON_AFFINITY_TYPES) for npc in seeded.npcs)
    assert all(len(npc.weapon_affinities) == 12 for npc in seeded.npcs)
    assert by_name["모용경"].faction["faction_id"] == "murong_clan"
    assert by_name["혜명대사"].faction["faction_id"] == "shaolin"

    profiles = seeded.records_and_codex["public_npc_profiles"]
    assert profiles[by_name["진무양"].character_id]["reported_realm"] == "화경"
    assert seeded.world_state["initial_world_seed"]["npc_profiles"] == "public_reputation_only"
    seed_meta = seeded.world_state["initial_world_seed"]
    assert seed_meta["quests"] == "preplaced_open_world_hooks"
    assert seed_meta["opportunities"] == "preplaced_hidden_opportunities_with_public_rumors"
    assert len(seeded.quests) == seed_meta["quest_count"] == 8
    assert len(seeded.opportunities) == seed_meta["opportunity_count"] == 16
    assert len(seeded.travel_routes) == seed_meta["travel_route_count"] == len(TRAVEL_ROUTE_SEEDS) * 2
    assert len(seeded.reward_definitions) == seed_meta["reward_definition_count"]
    assert len({quest.quest_id for quest in seeded.quests}) == len(seeded.quests)
    assert len({opportunity.opportunity_id for opportunity in seeded.opportunities}) == len(seeded.opportunities)
    reward_ids = {reward.reward_definition_id for reward in seeded.reward_definitions}
    assert all(set(opportunity.reward_definition_ids).issubset(reward_ids) for opportunity in seeded.opportunities)
    assert all(quest.status == "모집중" and quest.acceptance_mode in {"협력", "선점"} for quest in seeded.quests)
    assert all(route.total_distance_li > 0 and route.total_travel_time_shijin > 0 for route in seeded.travel_routes)
    assert all(info.source_event_id in {event.event_id for event in seeded.events} for info in seeded.information)


def test_initial_world_seed_rejects_duplicate_or_uninitialized_world():
    seeded = initialize_canonical_world(_player_state())
    with pytest.raises(ValueError, match="already populated"):
        initialize_canonical_world(seeded)

    no_player = GameState()
    with pytest.raises(ValueError, match="player character"):
        initialize_canonical_world(no_player)

def test_seeded_public_rumors_hide_exact_opportunity_locations_and_private_npc_leads():
    seeded = initialize_canonical_world(_player_state())
    known = get_player_known_information(seeded)
    journal = get_player_opportunity_journal(seeded)

    assert known
    assert all(item["visibility"] == "공개" for item in known)
    assert any(item["subject_id"] in {opp.opportunity_id for opp in seeded.opportunities} for item in known)
    information_only = [item for item in journal if item["knowledge_status"] == "정보 보유"]
    assert information_only
    assert all(item["location_id"] is None for item in information_only)


def test_seeded_npc_opportunities_generate_local_discovery_and_remote_travel_goals():
    seeded = initialize_canonical_world(_player_state())
    by_name = {npc.name: npc for npc in seeded.npcs}
    updated = generate_npc_opportunity_goals(
        seeded,
        current_shijin=0,
        occurred_at=format_world_datetime(0),
    )

    local_competitors = {
        goal.npc_id for goal in updated.npc_goals
        if goal.action_type == "discover"
        and goal.target_id in {opp.opportunity_id for opp in seeded.opportunities}
    }
    assert by_name["소연화"].character_id in local_competitors
    assert by_name["위청란"].character_id in local_competitors

    arahan_travel = [
        goal for goal in updated.npc_goals
        if goal.npc_id == by_name["아라한"].character_id and goal.action_type == "travel"
    ]
    assert arahan_travel
    assert all(goal.target_id in {route.route_id for route in seeded.travel_routes} for goal in arahan_travel)


def test_seeded_route_network_is_bidirectional_and_connects_campaign_starts():
    seeded = initialize_canonical_world(_player_state())
    routes = {(route.origin_location_id, route.destination_location_id): route for route in seeded.travel_routes}

    assert ("장안", "낙양") in routes
    assert ("낙양", "장안") in routes
    assert ("서역 교역로", "장안") in routes
    assert ("장안", "서역 교역로") in routes
    assert ("성도 서쪽 청성산 일대", "사천") in routes
    assert ("사천", "성도 서쪽 청성산 일대") in routes

    adjacency = {}
    for origin, destination in routes:
        adjacency.setdefault(origin, set()).add(destination)
    pending = [next(iter(adjacency))]
    reachable = set(pending)
    while pending:
        current = pending.pop()
        for destination in adjacency[current]:
            if destination not in reachable:
                reachable.add(destination)
                pending.append(destination)
    assert reachable == set(adjacency)

def test_seeded_npc_quest_information_generates_acceptance_goals_only_for_known_npcs():
    seeded = initialize_canonical_world(_player_state())
    by_name = {npc.name: npc for npc in seeded.npcs}
    updated = generate_npc_quest_goals(seeded, current_shijin=0)

    accepting_npcs = {
        goal.npc_id for goal in updated.npc_goals if goal.action_type == "accept_quest"
    }
    assert by_name["소연화"].character_id in accepting_npcs
    assert by_name["위청란"].character_id in accepting_npcs
    assert by_name["아라한"].character_id in accepting_npcs
    assert by_name["천독노인"].character_id in accepting_npcs
    assert by_name["진무양"].character_id in accepting_npcs
    assert by_name["혜명대사"].character_id in accepting_npcs

def test_player_quest_board_lists_public_hooks_without_rewards_or_npc_identity():
    from app.services.player_views import get_player_read_model

    seeded = initialize_canonical_world(_player_state())
    board = get_player_read_model(seeded)["quest_board"]

    assert len(board) == 8
    assert all(item["status"] == "모집중" for item in board)
    assert all(item["acceptance_mode"] in {"협력", "선점"} for item in board)
    assert all(item["public_notices"] for item in board)
    assert all("rewards" not in item and "related_entities" not in item for item in board)

def test_seeded_mountain_routes_obey_documented_slower_travel_rate():
    seeded = initialize_canonical_world(_player_state())
    mountain_routes = [
        route for route in seeded.travel_routes
        if route.segments[0].travel_mode == "산악로"
    ]
    assert mountain_routes
    for route in mountain_routes:
        expected = int(
            (route.total_distance_li / Decimal("2.5")).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
        assert route.total_travel_time_shijin == expected

def test_initial_npc_quest_and_opportunity_locations_resolve_to_route_nodes():
    route_locations = {
        location
        for route in TRAVEL_ROUTE_SEEDS
        for location in (route[1], route[2])
    }
    assert all(seed["location"] in route_locations for seed in QUEST_SEEDS)
    assert all(seed["location"] in route_locations for seed in OPPORTUNITY_SEEDS)
    unresolved_npc_areas = {
        npc["location"] for npc in NPC_ROSTER
        if npc["location"] not in route_locations
    }
    # Baekriseol's canonical activity range is a broad region, not a point.
    # Do not invent a precise starting node for it.
    assert unresolved_npc_areas == {"북방과 중원 북부"}
