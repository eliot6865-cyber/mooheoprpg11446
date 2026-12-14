import pytest
from pydantic import ValidationError

from app.domain.models import (
    CharacterRecord,
    EventRecord,
    GameState,
    MartialArtRecord,
    TechniqueRecord,
)
from app.services.combat import activate_passive_defense, resolve_attack_action, start_combat_encounter, _advance_combat_round_statuses


def fighter(character_id, name, *, realm="삼류", stage="초입", hp=100, mp=100, stats=None, arts=None, location="yard"):
    return CharacterRecord(
        character_id=character_id,
        name=name,
        realm=realm,
        realm_stage=stage,
        hp=hp,
        mp=mp,
        core_stats=stats or {"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=arts or [],
        location=location,
    )


def attacking_art():
    return MartialArtRecord(
        martial_art_id="art-sword",
        name="청풍검법",
        category="검법",
        martial_realm_stars=2,
        martial_realm_mastered=False,
        overall_mastery_stars=2,
        overall_mastered=False,
        techniques=[
            TechniqueRecord(
                technique_id="tech-slash",
                name="횡소천군",
                kind="공격",
                ap_cost=1,
                mp_cost=10,
                base_damage=20,
                mastery_stars=2,
                mastered=False,
            )
        ],
    )


def combat_state():
    player = fighter("player", "甲", arts=[attacking_art()])
    npc = fighter("npc-a", "乙")
    return GameState(player=player, npcs=[npc], world_tick_shijin=1)


def start(state):
    return start_combat_encounter(
        state,
        encounter_id="fight-1",
        participant_ids=["player", "npc-a"],
        turn_order=["player", "npc-a"],
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=1,
    )


def attack(state, **overrides):
    args = {
        "action_id": "action-1",
        "encounter_id": "fight-1",
        "actor_id": "player",
        "target_id": "npc-a",
        "martial_art_id": "art-sword",
        "technique_id": "tech-slash",
        "hit_roll": 100,
        "critical_roll": 100,
        "evasion_selected": False,
        "evasion_roll": None,
        "event_id": "event-attack",
        "occurred_at": "서기 900년 1월 2일 축시",
        "current_shijin": 1,
    }
    args.update(overrides)
    return resolve_attack_action(state, **args)


def test_combat_ends_when_last_opponent_is_incapacitated_with_hp_remaining():
    state = start(combat_state())
    target = state.npcs[0].model_copy(update={"hp": 200, "max_hp": 200})
    art = state.player.martial_arts[0]
    technique = art.techniques[0].model_copy(update={"base_damage": 100})
    art = art.model_copy(update={"techniques": [technique]})
    player = state.player.model_copy(update={"martial_arts": [art]})
    state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump(),
        "npcs": [target.model_dump()],
    })

    updated = attack(state, injury_roll=1, body_part_roll=1)
    target = updated.npcs[0]
    assert 0 < target.hp < target.max_hp
    assert target.injuries[-1]["incapacitated"] is True
    encounter = updated.combat_encounters[0]
    assert encounter.status == "종료"
    assert encounter.current_actor_id is None
    assert encounter.winner_side_id == "player"


def test_attack_applies_explicit_structured_status_and_records_application():
    state = start(combat_state())
    art = attacking_art()
    status = {
        "condition_id": "poisoned",
        "name": "중독",
        "severity": "경미",
        "duration_unit": "시진",
        "remaining_duration": 3,
        "effects": {"hp_per_shijin": -1},
    }
    technique = art.techniques[0].model_copy(update={"effects": {"status_condition": status}})
    art = art.model_copy(update={"techniques": [technique]})
    player = state.player.model_copy(update={"martial_arts": [art]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})

    updated = attack(state)
    condition = updated.npcs[0].status_conditions[0]
    assert condition["condition_id"] == "poisoned"
    assert condition["remaining_duration"] == 3
    assert condition["source_event_id"] == "event-attack:status"
    event = next(item for item in updated.events if item.event_id == "event-attack:status")
    assert event.event_type == "상태 이상 적용"
    assert event.conditions["refreshed"] is False


def test_reapplying_same_status_refreshes_duration_without_removing_other_conditions():
    state = start(combat_state())
    npc = state.npcs[0].model_copy(update={"status_conditions": [
        {
            "condition_id": "poisoned",
            "name": "중독",
            "severity": "경미",
            "duration_unit": "시진",
            "remaining_duration": 1,
            "effects": {"hp_per_shijin": -1},
            "failed_recovery_attempts": 2,
        },
        {
            "condition_id": "bleeding",
            "name": "출혈",
            "severity": "경미",
            "duration_unit": "전투 라운드",
            "remaining_duration": 2,
            "effects": {},
        },
    ]})
    status = {
        "condition_id": "poisoned",
        "name": "중독",
        "severity": "경미",
        "duration_unit": "시진",
        "remaining_duration": 5,
        "effects": {"hp_per_shijin": -1},
    }
    art = attacking_art()
    technique = art.techniques[0].model_copy(update={"effects": {"status_condition": status}})
    art = art.model_copy(update={"techniques": [technique]})
    player = state.player.model_copy(update={"martial_arts": [art]})
    state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump(),
        "npcs": [npc.model_dump()],
    })

    updated = attack(state)
    conditions = {item["condition_id"]: item for item in updated.npcs[0].status_conditions}
    assert set(conditions) == {"poisoned", "bleeding"}
    assert conditions["poisoned"]["remaining_duration"] == 5
    assert conditions["poisoned"]["failed_recovery_attempts"] == 2
    assert conditions["bleeding"]["remaining_duration"] == 2
    event = next(item for item in updated.events if item.event_id == "event-attack:status")
    assert event.event_type == "상태 이상 갱신"
    assert event.conditions["refreshed"] is True


def test_start_combat_calculates_round_ap_and_turn_order():
    state = start(combat_state())
    encounter = state.combat_encounters[0]
    assert encounter.ap_per_round == {"player": 2, "npc-a": 2}
    assert encounter.current_actor_id == "player"
    assert encounter.status == "진행중"


def test_attack_action_spends_ap_mp_and_updates_target_hp_atomically():
    state = start(combat_state())
    updated = attack(state)
    assert updated.player.mp < state.player.mp
    assert updated.combat_encounters[0].ap_remaining["player"] == 1
    assert updated.combat_encounters[0].current_actor_id == "npc-a"
    assert updated.npcs[0].hp < state.npcs[0].hp
    assert updated.combat_actions[0].hit is True
    assert updated.combat_actions[0].damage > 0
    assert state.player.mp == 100
    assert state.npcs[0].hp == 100


def test_missed_attack_spends_attacker_resources_but_not_defender_evasion_ap():
    state = start(combat_state())
    updated = attack(state, hit_roll=1, critical_roll=None)
    assert updated.combat_actions[0].hit is False
    assert updated.combat_actions[0].defender_ap_spent == 0
    assert updated.combat_encounters[0].ap_remaining["npc-a"] == 2
    assert updated.npcs[0].hp == 100


def test_successful_evasion_spends_one_defender_ap_and_prevents_damage():
    state = start(combat_state())
    npc = state.npcs[0].model_copy(update={"martial_arts": [MartialArtRecord(
            martial_art_id="art-footwork",
            name="유운보",
            category="경공",
            overall_mastery_stars=1,
            overall_mastered=False,
        )]})
    state = GameState.model_validate({**state.model_dump(), "npcs": [npc.model_dump()]})
    updated = attack(
        state, hit_roll=100, evasion_selected=True, evasion_roll=95, critical_roll=None,
    )
    assert updated.combat_actions[0].evasion_attempted is True
    assert updated.combat_actions[0].evasion_succeeded is True
    assert updated.combat_actions[0].damage == 0
    assert updated.npcs[0].hp == 100
    assert updated.combat_encounters[0].ap_remaining["npc-a"] == 1


def test_attack_rejects_wrong_turn_or_missing_technique_costs_without_mutation():
    state = start(combat_state())
    with pytest.raises(ValueError, match="not this character's turn"):
        attack(state, actor_id="npc-a", target_id="player")
    broken_art = attacking_art().model_copy(update={
        "techniques": [attacking_art().techniques[0].model_copy(update={"ap_cost": None})],
    })
    broken = GameState.model_validate({
        **state.model_dump(),
        "player": state.player.model_copy(update={"martial_arts": [broken_art]}).model_dump(),
    })
    with pytest.raises(ValueError, match="combat data is incomplete"):
        attack(broken)
    assert state.player.mp == 100
    assert state.npcs[0].hp == 100


def test_combat_cannot_start_with_a_traveling_player():
    from decimal import Decimal
    from app.domain.npc_models import PlayerTravelRecord, TravelRouteRecord, TravelSegmentRecord

    state = combat_state()
    segment = TravelSegmentRecord(
        origin_location_id="yard",
        destination_location_id="road",
        distance_li=Decimal("10"),
        travel_time_shijin=2,
        travel_mode="육로",
    )
    route = TravelRouteRecord(
        route_id="player-route",
        origin_location_id="yard",
        destination_location_id="road",
        segments=[segment],
    )
    travel = PlayerTravelRecord(
        travel_id="player-trip",
        player_id="player",
        route_ids=["player-route"],
        origin_location_id="yard",
        destination_location_id="road",
        segments=[segment],
        started_at_shijin=1,
        elapsed_shijin=0,
        current_location_id="yard",
        distance_traveled_li=Decimal("0"),
        speed_multiplier=Decimal("1"),
        status="이동중",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "travel_routes": [route.model_dump()],
        "player_travels": [travel.model_dump()],
    })

    with pytest.raises(ValueError, match="traveling player cannot enter combat"):
        start(state)

    assert state.combat_encounters == []


def test_combat_requires_explicit_realm_stats_and_location():
    state = GameState(
        player=fighter("player", "甲", realm=None),
        npcs=[fighter("npc-a", "乙")],
    )
    with pytest.raises(ValueError, match="known cultivation realm"):
        start_combat_encounter(
            state, encounter_id="fight-1", participant_ids=["player", "npc-a"],
            turn_order=["player", "npc-a"], location_id="yard",
            occurred_at="시각", current_shijin=0,
        )


def test_evasion_requires_a_known_movement_martial_art():
    state = start(combat_state())
    with pytest.raises(ValueError, match="known movement martial art"):
        attack(state, hit_roll=100, evasion_selected=True, evasion_roll=95, critical_roll=None)
    assert state.npcs[0].hp == 100
    assert state.combat_encounters[0].ap_remaining["npc-a"] == 2


def test_combat_round_resets_ap_after_both_fighters_exhaust_their_turns():
    state = start(combat_state())
    npc_art = attacking_art().model_copy(update={
        "martial_art_id": "art-sword-npc",
        "techniques": [attacking_art().techniques[0].model_copy(update={"technique_id": "tech-slash-npc"})],
    })
    npc = state.npcs[0].model_copy(update={"martial_arts": [npc_art]})
    state = GameState.model_validate({**state.model_dump(), "npcs": [npc.model_dump()]})
    state = attack(state)

    def npc_attack(current, action_id, event_id):
        return resolve_attack_action(
            current,
            action_id=action_id,
            encounter_id="fight-1",
            actor_id="npc-a",
            target_id="player",
            martial_art_id="art-sword-npc",
            technique_id="tech-slash-npc",
            hit_roll=100,
            critical_roll=100,
            evasion_selected=False,
            evasion_roll=None,
            event_id=event_id,
            occurred_at="서기 900년 1월 2일 축시",
            current_shijin=1,
        )

    state = npc_attack(state, "npc-action-1", "event-npc-1")
    state = resolve_attack_action(
        state, action_id="player-action-2", encounter_id="fight-1",
        actor_id="player", target_id="npc-a", martial_art_id="art-sword",
        technique_id="tech-slash", hit_roll=100, critical_roll=100,
        evasion_selected=False, evasion_roll=None, event_id="event-player-2",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    state = npc_attack(state, "npc-action-2", "event-npc-2")
    encounter = state.combat_encounters[0]
    assert encounter.round_number == 2
    assert encounter.ap_remaining == encounter.ap_per_round == {"player": 2, "npc-a": 2}
    assert encounter.current_actor_id == "player"


def test_round_based_statuses_decrement_and_expire_when_next_combat_round_begins():
    state = combat_state()
    player = state.player.model_copy(update={"status_conditions": [{
        "condition_id": "player-round-1", "name": "기절 직전", "duration_unit": "전투 라운드", "remaining_duration": 1,
    }]})
    npc = state.npcs[0].model_copy(update={"status_conditions": [{
        "condition_id": "npc-round-2", "name": "둔화", "duration_unit": "전투 라운드", "remaining_duration": 2,
    }]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump(), "npcs": [npc.model_dump()]})
    state = start(state)
    state = attack(state)
    npc_art = attacking_art().model_copy(update={
        "martial_art_id": "art-sword-npc",
        "techniques": [attacking_art().techniques[0].model_copy(update={"technique_id": "tech-slash-npc"})],
    })
    npc = state.npcs[0].model_copy(update={"martial_arts": [npc_art]})
    state = GameState.model_validate({**state.model_dump(), "npcs": [npc.model_dump()]})
    for suffix in ("one", "two"):
        state = resolve_attack_action(
            state, action_id=f"npc-action-{suffix}", encounter_id="fight-1",
            actor_id="npc-a", target_id="player", martial_art_id="art-sword-npc",
            technique_id="tech-slash-npc", hit_roll=1, critical_roll=None,
            evasion_selected=False, evasion_roll=None, event_id=f"npc-event-{suffix}",
            occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
        )
        if suffix == "one":
            state = attack(state, action_id="player-action-two", event_id="player-event-two")
    assert state.combat_encounters[0].round_number == 2
    assert state.player.status_conditions == []
    assert state.npcs[0].status_conditions[0]["remaining_duration"] == 1
    expiry = [event for event in state.events if event.event_type == "상태 이상 만료"]
    assert len(expiry) == 1
    assert expiry[0].conditions["expired_after_round"] == 1
    assert expiry[0].related_entities == ["fight-1", "player", "player-round-1"]


def test_combat_ends_when_target_hp_reaches_zero_without_marking_death():
    state = combat_state()
    npc = state.npcs[0].model_copy(update={"hp": 1})
    state = GameState.model_validate({**state.model_dump(), "npcs": [npc.model_dump()]})
    state = start(state)
    updated = attack(state)
    encounter = updated.combat_encounters[0]
    assert updated.npcs[0].hp == 0
    assert encounter.status == "종료"
    assert encounter.winner_id == "player"
    assert encounter.current_actor_id is None
    assert updated.npcs[0].life_status is None


def test_combat_action_event_result_and_location_must_match_the_ledger():
    state = attack(start(combat_state()))
    event = state.events[-1]
    assert event.event_type == "전투 행동"
    assert event.result == state.combat_actions[-1].result
    assert event.location == "yard"

    corrupted = state.model_dump()
    corrupted["events"][-1]["result"] = "변조된 전투 결과"
    with pytest.raises(ValidationError, match="invalid event reference"):
        GameState.model_validate(corrupted)

    corrupted = state.model_dump()
    corrupted["events"][-1]["location"] = "다른 장소"
    with pytest.raises(ValidationError, match="invalid event reference"):
        GameState.model_validate(corrupted)


def test_incapacitating_injury_prevents_combat_entry_and_player_action():
    state = combat_state()
    injured = state.player.model_copy(update={"injuries": [{
        "injury_id": "broken-leg", "name": "다리 골절", "severity": "중증",
        "incapacitated": True,
    }]})
    state = GameState.model_validate({**state.model_dump(), "player": injured.model_dump()})
    with pytest.raises(ValueError, match="incapacitating injury"):
        start(state)

    state = start(combat_state())
    injured = state.player.model_copy(update={"injuries": [{
        "injury_id": "broken-leg-player", "name": "다리 골절", "severity": "중증",
        "incapacitated": True,
    }]})
    state = GameState.model_validate({**state.model_dump(), "player": injured.model_dump()})
    with pytest.raises(ValueError, match="incapacitating injury"):
        attack(state)


def test_incapacitated_combatant_is_skipped_when_turn_advances():
    state = GameState(
        player=fighter("player", "甲", arts=[attacking_art()]),
        npcs=[fighter("npc-a", "乙"), fighter("npc-b", "丙")],
        world_tick_shijin=1,
    )
    state = start_combat_encounter(
        state,
        encounter_id="fight-1",
        participant_ids=["player", "npc-a", "npc-b"],
        turn_order=["player", "npc-a", "npc-b"],
        side_by_participant={
            "player": "player-side",
            "npc-a": "enemy-side",
            "npc-b": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=1,
    )
    incapacitated_npc = state.npcs[0].model_copy(update={"injuries": [{
        "injury_id": "stunned-npc", "name": "전투 불능 부상", "severity": "중상",
        "incapacitated": True,
    }]})
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [incapacitated_npc.model_dump(), state.npcs[1].model_dump()],
    })
    updated = attack(state, target_id="npc-b")
    assert updated.combat_encounters[0].current_actor_id == "npc-b"
    assert updated.combat_encounters[0].ap_remaining["npc-a"] == 2


def test_combat_cannot_start_with_a_zero_hp_participant():
    state = GameState(
        player=fighter("player", "甲", hp=0, arts=[attacking_art()]),
        npcs=[fighter("npc-a", "乙")],
        world_tick_shijin=1,
    )
    with pytest.raises(ValueError, match="zero HP cannot enter combat"):
        start(state)


def test_combat_action_rejects_participant_reduced_to_zero_hp_after_start():
    state = start(combat_state())
    incapacitated = state.npcs[0].model_copy(update={"hp": 0})
    state = state.model_copy(update={"npcs": [incapacitated]})
    with pytest.raises(ValueError, match="zero HP cannot take a combat action"):
        attack(state)
    assert state.player.mp == 100
    assert state.combat_actions == []


def test_status_recovery_failure_spends_ap_and_increments_only_failure_counter():
    from app.services.combat import attempt_status_recovery
    state = start(combat_state())
    player = state.player.model_copy(update={
        "status_conditions": [{"condition_id": "poison-1", "name": "독", "failed_recovery_attempts": 0}]
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    updated = attempt_status_recovery(
        state, encounter_id="fight-1", character_id="player",
        condition_id="poison-1", d100_roll=100, event_id="event-recovery-fail",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    assert updated.player.status_conditions[0]["failed_recovery_attempts"] == 1
    assert updated.combat_encounters[0].ap_remaining["player"] == 1
    assert updated.combat_encounters[0].current_actor_id == "npc-a"
    assert updated.events[-1].conditions["success_chance_percent"] == 30


def test_status_recovery_success_removes_condition_and_resets_attempts():
    from app.services.combat import attempt_status_recovery
    state = start(combat_state())
    player = state.player.model_copy(update={
        "status_conditions": [{"condition_id": "poison-1", "name": "독", "failed_recovery_attempts": 5}]
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    updated = attempt_status_recovery(
        state, encounter_id="fight-1", character_id="player",
        condition_id="poison-1", d100_roll=80, event_id="event-recovery-success",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    assert updated.player.status_conditions == []
    assert updated.combat_encounters[0].ap_remaining["player"] == 1
    assert updated.events[-1].conditions["success_chance_percent"] == 80


def test_status_recovery_rejects_unknown_condition_without_spending_resources():
    from app.services.combat import attempt_status_recovery
    state = start(combat_state())
    with pytest.raises(ValueError, match="unknown structured status condition"):
        attempt_status_recovery(
            state, encounter_id="fight-1", character_id="player",
            condition_id="missing", d100_roll=50, event_id="event-recovery-missing",
            occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
        )
    assert state.combat_encounters[0].ap_remaining["player"] == 2
    assert len(state.events) == 1
    assert state.events[0].event_type == "전투 시작"


def test_game_state_rejects_combat_action_before_encounter_start():
    state = attack(start(combat_state()))
    action = state.combat_actions[0].model_copy(update={"occurred_at_shijin": 0})
    with pytest.raises(ValueError, match="predates its encounter"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_actions": [action.model_dump()],
        })


def test_game_state_rejects_combat_action_from_future_round():
    state = attack(start(combat_state()))
    action = state.combat_actions[0].model_copy(update={"round_number": 2})
    with pytest.raises(ValueError, match="ahead of its encounter round"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_actions": [action.model_dump()],
        })


def test_game_state_rejects_combat_action_ap_cost_above_round_allowance():
    state = attack(start(combat_state()))
    action = state.combat_actions[0].model_copy(update={"ap_spent": 3})
    with pytest.raises(ValueError, match="actor's round allowance"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_actions": [action.model_dump()],
        })


def test_game_state_rejects_remaining_combat_ap_above_round_allowance():
    state = start(combat_state())
    encounter = state.combat_encounters[0].model_copy(update={
        "ap_remaining": {"player": 3, "npc-a": 2},
    })
    with pytest.raises(ValueError, match="within the round allowance"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_encounters": [encounter.model_dump()],
        })


def test_game_state_rejects_nonpositive_round_ap_allowance():
    state = start(combat_state())
    encounter = state.combat_encounters[0].model_copy(update={
        "ap_per_round": {"player": 0, "npc-a": 2},
        "ap_remaining": {"player": 0, "npc-a": 2},
    })
    with pytest.raises(ValueError, match="must be positive"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_encounters": [encounter.model_dump()],
        })


def test_status_recovery_rejects_encounter_with_incapacitated_opponent():
    from app.services.combat import attempt_status_recovery
    state = start(combat_state())
    player = state.player.model_copy(update={
        "status_conditions": [{"condition_id": "poison-1", "name": "독"}]
    })
    npc = state.npcs[0].model_copy(update={"hp": 0})
    state = state.model_copy(update={"player": player, "npcs": [npc]})
    with pytest.raises(ValueError, match="all combat participants must have positive HP"):
        attempt_status_recovery(
            state, encounter_id="fight-1", character_id="player",
            condition_id="poison-1", d100_roll=50, event_id="event-recovery-incapacitated",
            occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
        )
    assert state.combat_encounters[0].ap_remaining["player"] == 2
    assert state.player.status_conditions[0]["condition_id"] == "poison-1"
    assert len(state.events) == 1


def test_combat_cannot_start_while_a_participant_npc_is_traveling():
    from decimal import Decimal
    from app.domain.npc_models import NpcTravelRecord, TravelRouteRecord, TravelSegmentRecord

    state = combat_state()
    route = TravelRouteRecord(
        route_id="route-yard",
        origin_location_id="yard",
        destination_location_id="road",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id="road",
            distance_li=10,
            travel_time_shijin=2,
            travel_mode="도보",
        )],
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "travel_routes": [route.model_dump()],
        "npc_travels": [NpcTravelRecord(
            travel_id="travel-active",
            npc_id="npc-a",
            route_id="route-yard",
            started_at_shijin=1,
            elapsed_shijin=0,
            current_location_id="yard",
            distance_traveled_li=Decimal("0"),
            status="이동중",
        ).model_dump()],
    })
    with pytest.raises(ValueError, match="traveling NPC cannot enter combat"):
        start(state)



def test_game_state_rejects_combat_action_with_tampered_event_linkage():
    state = start(combat_state())
    updated = attack(state)
    action = updated.combat_actions[0]
    event = next(item for item in updated.events if item.event_id == action.event_id)
    forged_event = event.model_copy(update={
        "related_entities": [action.encounter_id, action.actor_id, action.target_id],
    })
    with pytest.raises(ValueError, match="invalid event reference"):
        GameState.model_validate({
            **updated.model_dump(),
            "events": [
                forged_event.model_dump() if item.event_id == action.event_id else item.model_dump()
                for item in updated.events
            ],
        })


def test_game_state_rejects_active_combat_with_incapacitated_participant():
    state = start(combat_state())
    incapacitated = state.npcs[0].model_copy(update={"hp": 0})
    with pytest.raises(ValueError, match="active combat participants must have positive HP"):
        GameState.model_validate({
            **state.model_dump(),
            "npcs": [incapacitated.model_dump()],
        })


def test_game_state_rejects_active_combat_and_active_npc_travel_overlap():
    from decimal import Decimal
    from app.domain.npc_models import NpcTravelRecord, TravelRouteRecord, TravelSegmentRecord

    state = start(combat_state())
    route = TravelRouteRecord(
        route_id="route-overlap",
        origin_location_id="yard",
        destination_location_id="road",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id="road",
            distance_li=10,
            travel_time_shijin=2,
            travel_mode="도보",
        )],
    )
    travel = NpcTravelRecord(
        travel_id="travel-overlap", npc_id="npc-a", route_id="route-overlap",
        started_at_shijin=1, elapsed_shijin=0, current_location_id="yard",
        distance_traveled_li=Decimal("0"), status="이동중",
    )
    with pytest.raises(ValueError, match="cannot be moving during an active combat encounter"):
        GameState.model_validate({
            **state.model_dump(),
            "travel_routes": [route.model_dump()],
            "npc_travels": [travel.model_dump()],
        })



def test_game_state_rejects_cumulative_combat_ap_overuse_within_a_round():
    state = attack(start(combat_state()))
    original = state.combat_actions[0]
    first = original.model_copy(update={"ap_spent": 2})
    second = original.model_copy(update={
        "action_id": "action-extra",
        "ap_spent": 1,
        "event_id": "event-extra",
    })
    original_event = next(event for event in state.events if event.event_id == original.event_id)
    second_event = original_event.model_copy(update={
        "event_id": "event-extra",
        "related_entities": ["action-extra", original.encounter_id, original.actor_id, original.target_id],
    })
    with pytest.raises(ValueError, match="cumulative AP"):
        GameState.model_validate({
            **state.model_dump(),
            "combat_actions": [first.model_dump(), second.model_dump()],
            "events": [*state.events, second_event.model_dump()],
        })


def test_automatic_initiative_uses_agility_and_lightness_before_dice():
    from app.rules.combat import resolve_combat_initiative
    decisive = resolve_combat_initiative(first_agi=30, first_lightness_stars=0, first_lightness_mastered=False, second_agi=15, second_lightness_stars=0, second_lightness_mastered=False, first_roll=None, second_roll=None)
    assert decisive.first_moves_first is True
    assert decisive.method == "능력 우세"
    just_over_threshold = resolve_combat_initiative(
        first_agi=31, first_lightness_stars=0, first_lightness_mastered=False,
        second_agi=20, second_lightness_stars=0, second_lightness_mastered=False,
        first_roll=None, second_roll=None,
    )
    assert just_over_threshold.method == "능력 우세"
    trained = resolve_combat_initiative(first_agi=20, first_lightness_stars=5, first_lightness_mastered=True, second_agi=25, second_lightness_stars=0, second_lightness_mastered=False, first_roll=50, second_roll=50)
    assert trained.first_score == 40 and trained.second_score == 25
    assert trained.first_moves_first is True


def test_close_initiative_requires_both_d100_and_applies_agility_bonus():
    from app.rules.combat import resolve_combat_initiative
    with pytest.raises(ValueError, match="both initiative D100 rolls"):
        resolve_combat_initiative(first_agi=20, first_lightness_stars=0, first_lightness_mastered=False, second_agi=21, second_lightness_stars=0, second_lightness_mastered=False, first_roll=None, second_roll=None)
    result = resolve_combat_initiative(first_agi=30, first_lightness_stars=0, first_lightness_mastered=False, second_agi=20, second_lightness_stars=0, second_lightness_mastered=False, first_roll=40, second_roll=60)
    assert result.first_adjusted_roll == 45 and result.second_adjusted_roll == 55
    assert result.first_moves_first is False


def test_start_combat_generates_server_d100_for_close_initiative(monkeypatch):
    import app.services.combat as combat_module

    rolls = iter([39, 59])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    state = combat_state()
    started = start_combat_encounter(
        state, encounter_id="fight-random-initiative",
        participant_ids=["player", "npc-a"], turn_order=None,
        location_id="yard", occurred_at="서기 900년 1월 2일 축시",
        current_shijin=1,
    )
    evidence = started.events[-1].conditions["initiative"]
    assert evidence["method"] == "대항 D100"
    assert evidence["rolls"] == {"player": 40, "npc-a": 60}
    assert evidence["adjusted_rolls"] == {"player": 40, "npc-a": 60}
    assert started.combat_encounters[-1].turn_order == ["npc-a", "player"]


def test_start_combat_automatic_initiative_records_the_evidence():
    state = combat_state()
    player = state.player.model_copy(update={"core_stats": {**state.player.core_stats, "AGI": 20}})
    npc = state.npcs[0].model_copy(update={"core_stats": {**state.npcs[0].core_stats, "AGI": 35}})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump(), "npcs": [npc.model_dump()]})
    started = start_combat_encounter(state, encounter_id="fight-auto", participant_ids=["player", "npc-a"], turn_order=None, location_id="yard", occurred_at="서기 900년 1월 2일 축시", current_shijin=1)
    assert started.combat_encounters[0].turn_order == ["npc-a", "player"]
    assert started.events[-1].conditions["initiative"]["method"] == "능력 우세"
    assert started.events[-1].conditions["initiative"]["scores"] == {"player": 20, "npc-a": 35}
def defensive_art():
    return MartialArtRecord(
        martial_art_id="art-guard", name="철포삼", category="호신",
        overall_mastery_stars=2, overall_mastered=False,
        techniques=[TechniqueRecord(
            technique_id="guard-stance", name="철포삼 호신", kind="능동 방어",
            ap_cost=1, mp_cost=8, mastery_stars=2, mastered=False,
            duration=2, effects={"damage_reduction_percent": 40},
        )],
    )


def test_active_defense_activation_spends_resources_and_records_duration():
    from app.services.combat import activate_active_defense
    state = combat_state()
    player = state.player.model_copy(update={"martial_arts": [attacking_art(), defensive_art()]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    state = start(state)
    result = activate_active_defense(
        state, encounter_id="fight-1", character_id="player",
        martial_art_id="art-guard", technique_id="guard-stance",
        event_id="event-guard", occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    assert result.combat_encounters[0].active_defenses["player"]["attacks_remaining"] == 2
    assert result.combat_encounters[0].active_defenses["player"]["damage_reduction_percent"] == 40
    assert result.player.mp < state.player.mp
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_active_defense_reduces_damage_and_expires_after_declared_hits():
    from app.services.combat import activate_active_defense
    state = combat_state()
    player = state.player.model_copy(update={"martial_arts": [attacking_art(), defensive_art()]})
    npc_art = attacking_art().model_copy(update={
        "martial_art_id": "art-sword-npc",
        "techniques": [attacking_art().techniques[0].model_copy(update={"technique_id": "tech-slash-npc"})],
    })
    npc = state.npcs[0].model_copy(update={"martial_arts": [npc_art]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump(), "npcs": [npc.model_dump()]})
    state = start(state)
    state = activate_active_defense(
        state, encounter_id="fight-1", character_id="player",
        martial_art_id="art-guard", technique_id="guard-stance",
        event_id="event-guard", occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    encounter = state.combat_encounters[0].model_copy(update={"current_actor_id": "npc-a"})
    state = GameState.model_validate({**state.model_dump(), "combat_encounters": [encounter.model_dump()]})
    result = resolve_attack_action(
        state, action_id="npc-attack", encounter_id="fight-1", actor_id="npc-a", target_id="player",
        martial_art_id="art-sword-npc", technique_id="tech-slash-npc", hit_roll=100, critical_roll=100,
        evasion_selected=False, evasion_roll=None, event_id="event-npc-attack",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )
    assert result.combat_encounters[0].active_defenses["player"]["attacks_remaining"] == 1
    assert result.player.hp > 0


def test_attacker_yin_yang_tendency_changes_damage_and_is_recorded_in_event():
    neutral_state = combat_state()
    neutral_art = neutral_state.player.martial_arts[0].model_copy(update={"yin_yang_attribute": "음"})
    neutral_player = neutral_state.player.model_copy(update={
        "martial_arts": [neutral_art], "yin_yang": {"type": "중화"},
    })
    neutral_state = neutral_state.model_copy(update={"player": neutral_player})
    neutral_result = attack(start(neutral_state))

    aligned_state = combat_state()
    aligned_art = aligned_state.player.martial_arts[0].model_copy(update={"yin_yang_attribute": "음"})
    aligned_player = aligned_state.player.model_copy(update={
        "martial_arts": [aligned_art], "yin_yang": {"type": "극음"},
    })
    aligned_state = aligned_state.model_copy(update={"player": aligned_player})
    aligned_result = attack(start(aligned_state))

    assert aligned_result.combat_actions[-1].damage >= neutral_result.combat_actions[-1].damage
    event = next(item for item in aligned_result.events if item.event_id == "event-attack")
    assert event.conditions[0]["attacker_yin_yang_affinity"]["damage_multiplier"] == 1.06

def test_one_player_against_two_npcs_resolves_individual_turns_until_enemy_side_falls():
    def unique_art(suffix):
        art = attacking_art()
        return art.model_copy(update={
            "martial_art_id": f"art-sword-{suffix}",
            "techniques": [
                technique.model_copy(update={"technique_id": f"tech-slash-{suffix}"})
                for technique in art.techniques
            ],
        })

    player = fighter("player", "甲", arts=[unique_art("player")])
    npc_a = fighter("npc-a", "乙", hp=1, arts=[unique_art("npc-a")])
    npc_b = fighter("npc-b", "丙", hp=1, arts=[unique_art("npc-b")])
    state = GameState(player=player, npcs=[npc_a, npc_b], world_tick_shijin=1)
    state = start_combat_encounter(
        state, encounter_id="multi-fight",
        participant_ids=["player", "npc-a", "npc-b"],
        turn_order=["player", "npc-a", "npc-b"],
        side_by_participant={
            "player": "player-side", "npc-a": "opponent-side", "npc-b": "opponent-side",
        },
        location_id="yard", occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
    )

    def act(current, action_id, event_id, actor_id, target_id):
        return resolve_attack_action(
            current, action_id=action_id, encounter_id="multi-fight",
            actor_id=actor_id, target_id=target_id,
            martial_art_id=f"art-sword-{actor_id}",
            technique_id=f"tech-slash-{actor_id}",
            hit_roll=100, critical_roll=100, evasion_selected=False, evasion_roll=None,
            event_id=event_id, occurred_at="서기 900년 1월 2일 축시", current_shijin=1,
        )

    state = act(state, "action-player-a", "event-player-a", "player", "npc-a")
    encounter = state.combat_encounters[0]
    assert next(npc for npc in state.npcs if npc.character_id == "npc-a").hp == 0
    assert encounter.status == "진행중"
    assert encounter.current_actor_id == "npc-b"

    state = act(state, "action-b-player", "event-b-player", "npc-b", "player")
    assert state.combat_encounters[0].status == "진행중"
    assert state.combat_encounters[0].current_actor_id == "player"

    state = act(state, "action-player-b", "event-player-b", "player", "npc-b")
    encounter = state.combat_encounters[0]
    assert next(npc for npc in state.npcs if npc.character_id == "npc-b").hp == 0
    assert encounter.status == "종료"
    assert encounter.winner_id == "player"
    assert encounter.winner_side_id == "player-side"
    assert len(state.combat_actions) == 3



def passive_guard_art():
    return MartialArtRecord(
        martial_art_id="art-guard",
        name="철포삼",
        category="방어공",
        grade="기본",
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="tech-guard",
            name="호신식",
            kind="호신공",
            mp_cost=8,
            mastery_stars=1,
            effects={"upkeep_mp_cost": 2},
        )],
    )


def test_passive_defense_requires_explicit_activation_and_pays_initial_resources():
    state = start(combat_state())
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, passive_guard_art()]})
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    updated = activate_passive_defense(
        state, encounter_id="fight-1", character_id="player",
        martial_art_id="art-guard", technique_id="tech-guard",
        event_id="event-guard", occurred_at="서기 900년 1월 2일 축시",
        current_shijin=1,
    )
    encounter = updated.combat_encounters[0]
    assert updated.player.mp == 92
    assert encounter.ap_remaining["player"] == 1
    assert encounter.passive_defenses["player"] == {
        "martial_art_id": "art-guard", "technique_id": "tech-guard",
    }
    assert encounter.current_actor_id == "npc-a"
    assert updated.events[-1].conditions["upkeep_mp_cost"] == 2


def test_passive_defense_reduces_damage_using_manual_defense_formula():
    state = start(combat_state())
    guard = passive_guard_art()
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, guard]})
    npc_attack_art = attacking_art().model_copy(update={
        "martial_art_id": "npc-art-sword", "name": "상대 검법",
        "techniques": [attacking_art().techniques[0].model_copy(update={"technique_id": "npc-tech-slash", "base_damage": 100})],
    })
    npc = state.npcs[0].model_copy(update={"martial_arts": [npc_attack_art]})
    encounter = state.combat_encounters[0].model_copy(update={
        "current_actor_id": "npc-a",
        "passive_defenses": {"player": {"martial_art_id": "art-guard", "technique_id": "tech-guard"}},
    })
    guarded = GameState.model_validate({
        **state.model_dump(), "player": player.model_dump(), "npcs": [npc.model_dump()],
        "combat_encounters": [encounter.model_dump()],
    })
    baseline = GameState.model_validate({
        **guarded.model_dump(),
        "combat_encounters": [encounter.model_copy(update={"passive_defenses": {}}).model_dump()],
    })
    args = {
        "encounter_id": "fight-1", "actor_id": "npc-a", "target_id": "player",
        "martial_art_id": "npc-art-sword", "technique_id": "npc-tech-slash",
        "hit_roll": 100, "critical_roll": 100, "evasion_selected": False,
        "evasion_roll": None, "occurred_at": "서기 900년 1월 2일 축시", "current_shijin": 1,
    }
    unguarded = resolve_attack_action(baseline, action_id="plain-action", event_id="plain-event", **args)
    defended = resolve_attack_action(guarded, action_id="guarded-action", event_id="guarded-event", **args)
    assert defended.combat_actions[-1].damage < unguarded.combat_actions[-1].damage


def test_passive_defense_pays_each_owner_turn_and_ends_without_mp_when_unaffordable():
    state = start(combat_state())
    guard = passive_guard_art()
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, guard], "mp": 20})
    encounter = state.combat_encounters[0].model_copy(update={
        "current_actor_id": "npc-a",
        "passive_defenses": {"player": {"martial_art_id": "art-guard", "technique_id": "tech-guard"}},
    })
    state = GameState.model_validate({
        **state.model_dump(), "player": player.model_dump(), "combat_encounters": [encounter.model_dump()],
    })
    player_turn = encounter.model_copy(update={"current_actor_id": "player"})
    paid = _advance_combat_round_statuses(
        state, previous_encounter=encounter, updated_encounter=player_turn,
        occurred_at="서기 900년 1월 2일 축시",
    )
    assert paid.player.mp == 18
    assert "player" in paid.combat_encounters[0].passive_defenses

    # A second player turn in the same round pays upkeep again with a unique event.
    low_mp_player = paid.player.model_copy(update={"mp": 1})
    previous_turn = paid.combat_encounters[0].model_copy(update={"current_actor_id": "npc-a"})
    low_mp_state = GameState.model_validate({
        **paid.model_dump(), "player": low_mp_player.model_dump(),
        "combat_encounters": [previous_turn.model_dump()],
    })
    second_player_turn = previous_turn.model_copy(update={"current_actor_id": "player"})
    ended = _advance_combat_round_statuses(
        low_mp_state, previous_encounter=previous_turn,
        updated_encounter=second_player_turn, occurred_at="서기 900년 1월 2일 축시",
    )
    assert ended.player.mp == 1
    assert "player" not in ended.combat_encounters[0].passive_defenses
    assert len({event.event_id for event in ended.events}) == len(ended.events)


def test_qi_circulation_block_ends_passive_guard_when_owner_turn_begins():
    state = start(combat_state())
    guard = passive_guard_art()
    player = state.player.model_copy(update={
        "martial_arts": [*state.player.martial_arts, guard],
        "status_conditions": [{
            "condition_id": "sealed",
            "name": "기혈 운행 차단",
            "duration_unit": "영구",
            "effects": {"qi_circulation_blocked": True},
        }],
    })
    previous = state.combat_encounters[0].model_copy(update={
        "current_actor_id": "npc-a",
        "passive_defenses": {"player": {"martial_art_id": "art-guard", "technique_id": "tech-guard"}},
    })
    state = GameState.model_validate({
        **state.model_dump(), "player": player.model_dump(),
        "combat_encounters": [previous.model_dump()],
    })
    next_turn = previous.model_copy(update={"current_actor_id": "player"})
    updated = _advance_combat_round_statuses(
        state, previous_encounter=previous, updated_encounter=next_turn,
        occurred_at="서기 900년 1월 2일 축시",
    )
    assert "player" not in updated.combat_encounters[0].passive_defenses
    assert updated.player.mp == 100
    assert updated.events[-1].conditions["reason"] == "기혈 운행 불가 또는 유지 MP 부족"



def test_qi_circulation_block_prevents_passive_guard_activation():
    state = start(combat_state())
    player = state.player.model_copy(update={
        "martial_arts": [*state.player.martial_arts, passive_guard_art()],
        "status_conditions": [{
            "condition_id": "sealed",
            "name": "기혈 운행 차단",
            "duration_unit": "영구",
            "effects": {"qi_circulation_blocked": True},
        }],
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    with pytest.raises(ValueError, match="qi circulation is blocked"):
        activate_passive_defense(
            state, encounter_id="fight-1", character_id="player",
            martial_art_id="art-guard", technique_id="tech-guard",
            event_id="event-blocked-guard", occurred_at="서기 900년 1월 2일 축시",
            current_shijin=1,
        )
