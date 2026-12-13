import pytest
from pydantic import ValidationError

from app.domain.models import CharacterRecord, GameState
from app.services.combat import resolve_attack_action, start_combat_encounter


def fighter(character_id, name, *, hp=100, agi=50, arts=None):
    from app.domain.models import MartialArtRecord, TechniqueRecord
    return CharacterRecord(
        character_id=character_id,
        name=name,
        realm="삼류",
        realm_stage="초입",
        hp=hp,
        mp=100,
        core_stats={"STR": 40, "AGI": agi, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=arts or [],
        location="yard",
    )


def player_attack_art():
    from app.domain.models import MartialArtRecord, TechniqueRecord
    return MartialArtRecord(
        martial_art_id="sword",
        name="기초검법",
        category="검법",
        martial_realm_stars=1,
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="slash",
            name="횡베기",
            kind="공격",
            ap_cost=1,
            mp_cost=5,
            base_damage=20,
            mastery_stars=1,
        )],
    )


def multi_state(*, npc_a_hp=1, npc_b_hp=100):
    player = fighter("player", "주인공", arts=[player_attack_art()], agi=100)
    npc_a = fighter("npc-a", "적대자 A", hp=npc_a_hp, agi=50)
    npc_b = fighter("npc-b", "적대자 B", hp=npc_b_hp, agi=40)
    return GameState(player=player, npcs=[npc_a, npc_b], world_tick_shijin=7)


def start_multi(state):
    return start_combat_encounter(
        state,
        encounter_id="multi-fight",
        participant_ids=["player", "npc-a", "npc-b"],
        turn_order=["player", "npc-a", "npc-b"],
        side_by_participant={"player": "player-side", "npc-a": "enemy-side", "npc-b": "enemy-side"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )


def test_multi_participant_encounter_validates_sides_turn_order_and_ap():
    state = start_multi(multi_state())
    encounter = state.combat_encounters[0]
    assert encounter.participant_ids == ["player", "npc-a", "npc-b"]
    assert encounter.turn_order == ["player", "npc-a", "npc-b"]
    assert encounter.side_by_participant == {
        "player": "player-side", "npc-a": "enemy-side", "npc-b": "enemy-side"
    }
    assert encounter.ap_per_round == {"player": 2, "npc-a": 2, "npc-b": 2}


def test_multi_participant_encounter_rejects_missing_side_assignment():
    from app.domain.models import CombatEncounterRecord
    with pytest.raises(ValidationError, match="side map"):
        CombatEncounterRecord(
            encounter_id="bad-multi",
            participant_ids=["player", "npc-a", "npc-b"],
            turn_order=["player", "npc-a", "npc-b"],
            ap_per_round={"player": 2, "npc-a": 2, "npc-b": 2},
            ap_remaining={"player": 2, "npc-a": 2, "npc-b": 2},
            current_actor_id="player",
            location_id="yard",
            started_at_shijin=7,
        )


def test_defeating_one_opponent_does_not_end_multi_enemy_combat():
    state = start_multi(multi_state())
    updated = resolve_attack_action(
        state,
        action_id="multi-action-1",
        encounter_id="multi-fight",
        actor_id="player",
        target_id="npc-a",
        martial_art_id="sword",
        technique_id="slash",
        hit_roll=100,
        critical_roll=100,
        evasion_selected=False,
        evasion_roll=None,
        event_id="multi-event-1",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    encounter = updated.combat_encounters[0]
    assert updated.npcs[0].hp == 0
    assert encounter.status == "진행중"
    assert encounter.winner_id is None
    assert encounter.current_actor_id == "npc-b"
    assert encounter.ap_remaining["npc-a"] == 0
    assert encounter.ap_remaining["npc-b"] == 2


def test_three_general_opponents_are_recorded_as_one_tactical_group():
    from app.domain.models import CharacterRecord

    player = fighter("player", "주인공", agi=80, arts=[player_attack_art()])
    npc_a = fighter("npc-a", "적졸 A")
    npc_b = fighter("npc-b", "적졸 B")
    npc_c = fighter("npc-c", "적졸 C")
    state = GameState(player=player, npcs=[npc_a, npc_b, npc_c], world_tick_shijin=7)
    started = start_combat_encounter(
        state,
        encounter_id="group-fight",
        participant_ids=["player", "npc-a", "npc-b", "npc-c"],
        turn_order=["player", "npc-a", "npc-b", "npc-c"],
        side_by_participant={
            "player": "player-side",
            "npc-a": "enemy-side",
            "npc-b": "enemy-side",
            "npc-c": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    groups = started.combat_encounters[0].combat_groups
    enemy_group = next(group for group in groups if group.side_id == "enemy-side")
    assert enemy_group.handling == "집단"
    assert set(enemy_group.participant_ids) == {"npc-a", "npc-b", "npc-c"}
    assert next(group for group in groups if group.side_id == "player-side").handling == "개별"


def test_key_enemy_remains_individual_while_general_opponents_form_group():
    from app.domain.models import CharacterRecord

    player = fighter("player", "주인공", arts=[player_attack_art()])
    leader = CharacterRecord(
        character_id="leader",
        name="흑풍채 장로",
        occupation="장로",
        realm="삼류",
        realm_stage="초입",
        hp=100,
        mp=100,
        core_stats={"STR": 40, "AGI": 60, "STA": 40, "DUR": 30, "SENSE": 50},
        location="yard",
    )
    npc_a = fighter("npc-a", "산적 A")
    npc_b = fighter("npc-b", "산적 B")
    state = GameState(player=player, npcs=[leader, npc_a, npc_b], world_tick_shijin=7)
    started = start_combat_encounter(
        state,
        encounter_id="leader-group-fight",
        participant_ids=["player", "leader", "npc-a", "npc-b"],
        turn_order=["player", "leader", "npc-a", "npc-b"],
        side_by_participant={
            "player": "player-side",
            "leader": "enemy-side",
            "npc-a": "enemy-side",
            "npc-b": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    groups = started.combat_encounters[0].combat_groups
    leader_group = next(group for group in groups if "leader" in group.participant_ids)
    enemy_group = next(group for group in groups if group.side_id == "enemy-side" and group.handling == "집단")
    assert leader_group.handling == "개별"
    assert enemy_group.participant_ids == ["npc-a", "npc-b"]

def test_player_side_allies_remain_individual_when_enemy_mob_is_grouped():
    player = fighter("player", "주인공", agi=80, arts=[player_attack_art()])
    ally_a = fighter("ally-a", "아군 A")
    ally_b = fighter("ally-b", "아군 B")
    enemy_a = fighter("enemy-a", "적졸 A")
    enemy_b = fighter("enemy-b", "적졸 B")
    enemy_c = fighter("enemy-c", "적졸 C")
    state = GameState(
        player=player, npcs=[ally_a, ally_b, enemy_a, enemy_b, enemy_c],
        world_tick_shijin=7,
    )
    started = start_combat_encounter(
        state,
        encounter_id="allies-and-mob",
        participant_ids=["player", "ally-a", "ally-b", "enemy-a", "enemy-b", "enemy-c"],
        turn_order=["player", "ally-a", "ally-b", "enemy-a", "enemy-b", "enemy-c"],
        side_by_participant={
            "player": "player-side", "ally-a": "player-side", "ally-b": "player-side",
            "enemy-a": "enemy-side", "enemy-b": "enemy-side", "enemy-c": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    groups = started.combat_encounters[0].combat_groups
    player_side_groups = [group for group in groups if group.side_id == "player-side"]
    enemy_side_groups = [group for group in groups if group.side_id == "enemy-side"]
    assert all(group.handling == "개별" for group in player_side_groups)
    assert len(enemy_side_groups) == 1
    assert enemy_side_groups[0].handling == "집단"
    assert set(enemy_side_groups[0].participant_ids) == {"enemy-a", "enemy-b", "enemy-c"}


def test_multi_enemy_combat_preparation_exposes_group_summary_without_hidden_enemy_data():
    from app.services.player_views import get_player_combat_preparation

    player = fighter("player", "주인공", arts=[player_attack_art()])
    npc_a = fighter("npc-a", "적졸 A")
    npc_b = fighter("npc-b", "적졸 B")
    npc_c = fighter("npc-c", "적졸 C")
    state = start_combat_encounter(
        GameState(player=player, npcs=[npc_a, npc_b, npc_c], world_tick_shijin=7),
        encounter_id="group-view-fight",
        participant_ids=["player", "npc-a", "npc-b", "npc-c"],
        turn_order=["player", "npc-a", "npc-b", "npc-c"],
        side_by_participant={
            "player": "player-side", "npc-a": "enemy-side",
            "npc-b": "enemy-side", "npc-c": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    view = get_player_combat_preparation(state)["active_encounters"][0]
    enemy_group = next(group for group in view["combat_groups"] if group["side"] == "적군")
    assert enemy_group["handling"] == "집단"
    assert enemy_group["member_count"] == 3
    assert all(item["side"] == "적군" for item in view["opponents"])
    assert all(item["combat_group"]["handling"] == "집단" for item in view["opponents"])


def test_tactical_group_initiative_keeps_general_enemies_in_one_turn_block():
    from app.domain.models import CharacterRecord

    player = fighter("player", "주인공", agi=100, arts=[player_attack_art()])
    leader = CharacterRecord(
        character_id="leader", name="산채 장로", occupation="장로",
        realm="삼류", realm_stage="초입", hp=100, mp=100,
        core_stats={"STR": 40, "AGI": 80, "STA": 40, "DUR": 30, "SENSE": 50},
        location="yard",
    )
    npc_a = fighter("npc-a", "산적 A", agi=60)
    npc_b = fighter("npc-b", "산적 B", agi=40)
    started = start_combat_encounter(
        GameState(player=player, npcs=[leader, npc_a, npc_b], world_tick_shijin=7),
        encounter_id="initiative-group-fight",
        participant_ids=["player", "leader", "npc-a", "npc-b"],
        side_by_participant={
            "player": "player-side", "leader": "enemy-side",
            "npc-a": "enemy-side", "npc-b": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    order = started.combat_encounters[0].turn_order
    assert order[0] == "player"
    assert order[1] == "leader"
    assert set(order[2:]) == {"npc-a", "npc-b"}


def test_general_enemy_group_turn_batches_misses_until_a_player_defense_is_needed(monkeypatch):
    from app.domain.models import MartialArtRecord, TechniqueRecord
    from app.services.player_combat_actions import PlayerCombatActions
    from app.services.session import GameSession
    import app.services.player_combat_actions as actions_module

    def npc_art(suffix):
        return MartialArtRecord(
            martial_art_id=f"npc-art-{suffix}",
            name="기초검법",
            category="검법",
            martial_realm_stars=1,
            overall_mastery_stars=1,
            techniques=[TechniqueRecord(
                technique_id=f"npc-tech-{suffix}",
                name="횡베기",
                kind="공격",
                ap_cost=1,
                mp_cost=5,
                base_damage=10,
                mastery_stars=1,
            )],
        )

    player = fighter("player", "주인공", agi=50)
    npc_a = fighter("npc-a", "적졸 A", agi=50, arts=[npc_art("a")])
    npc_b = fighter("npc-b", "적졸 B", agi=50, arts=[npc_art("b")])
    npc_c = fighter("npc-c", "적졸 C", agi=50, arts=[npc_art("c")])
    state = start_combat_encounter(
        GameState(player=player, npcs=[npc_a, npc_b, npc_c], world_tick_shijin=7),
        encounter_id="group-turn-fight",
        participant_ids=["npc-a", "npc-b", "npc-c", "player"],
        turn_order=["npc-a", "npc-b", "npc-c", "player"],
        side_by_participant={
            "npc-a": "enemy-side", "npc-b": "enemy-side", "npc-c": "enemy-side",
            "player": "player-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    rolls = iter([0, 99])
    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: next(rolls))
    session = GameSession(state)
    result = PlayerCombatActions(session).take_npc_turn(
        encounter_id="group-turn-fight", expected_world_tick=7,
    )
    encounter = result.combat_encounters[0]
    assert len(result.combat_actions) == 1
    assert result.combat_actions[0].actor_id == "npc-a"
    assert result.combat_actions[0].hit is False
    assert encounter.current_actor_id == "npc-b"
    assert encounter.pending_attack is not None
    assert encounter.pending_attack.actor_id == "npc-b"
    assert encounter.pending_attack.target_id == "player"

    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: 99)
    defended = PlayerCombatActions(session).respond_to_npc_attack(
        encounter_id="group-turn-fight",
        response="stand",
        expected_world_tick=7,
    )
    assert defended.combat_encounters[0].current_actor_id == "npc-c"
    continued = PlayerCombatActions(session).take_npc_turn(
        encounter_id="group-turn-fight",
        expected_world_tick=7,
    )
    assert continued.combat_encounters[0].pending_attack is not None
    assert continued.combat_encounters[0].pending_attack.actor_id == "npc-c"


def test_player_combat_history_includes_group_action_summaries_and_all_battle_actions():
    from app.services.player_views import get_player_combat_history

    def unique_art(suffix):
        art = player_attack_art()
        return art.model_copy(update={
            "martial_art_id": f"sword-{suffix}",
            "techniques": [
                technique.model_copy(update={"technique_id": f"slash-{suffix}"})
                for technique in art.techniques
            ],
        })

    player = fighter("player", "주인공", arts=[unique_art("player")], agi=100)
    npc_a = fighter("npc-a", "적졸 A", arts=[unique_art("npc-a")], agi=50)
    npc_b = fighter("npc-b", "적졸 B", arts=[unique_art("npc-b")], agi=40)
    npc_c = fighter("npc-c", "적졸 C", arts=[unique_art("npc-c")], agi=30)
    state = GameState(
        player=player, npcs=[npc_a, npc_b, npc_c], world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="group-history",
        participant_ids=["player", "npc-a", "npc-b", "npc-c"],
        turn_order=["player", "npc-a", "npc-b", "npc-c"],
        side_by_participant={
            "player": "player-side",
            "npc-a": "enemy-side", "npc-b": "enemy-side", "npc-c": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    for actor_id, action_id in (
        ("player", "player-open"),
        ("npc-a", "mob-a"),
        ("npc-b", "mob-b"),
        ("npc-c", "mob-c"),
    ):
        target_id = "npc-a" if actor_id == "player" else "player"
        state = resolve_attack_action(
            state,
            action_id=action_id,
            encounter_id="group-history",
            actor_id=actor_id,
            target_id=target_id,
            martial_art_id=f"sword-{actor_id}",
            technique_id=f"slash-{actor_id}",
            hit_roll=100,
            critical_roll=100,
            evasion_selected=False,
            evasion_roll=None,
            event_id=f"event-{action_id}",
            occurred_at="서기 900년 1월 2일 축시",
            current_shijin=7,
        )
    history = get_player_combat_history(state)
    assert {action["action_id"] for action in history["actions"]} == {
        "player-open", "mob-a", "mob-b", "mob-c",
    }
    assert len(history["group_actions"]) == 1
    group_action = history["group_actions"][0]
    assert group_action["group_id"] == next(
        group.group_id for group in state.combat_encounters[0].combat_groups
        if group.side_id == "enemy-side"
    )
    assert group_action["action_count"] == 3
    assert set(group_action["acting_member_ids"]) == {"npc-a", "npc-b", "npc-c"}
    assert group_action["total_damage"] == sum(
        action.damage for action in state.combat_actions
        if action.actor_id in {"npc-a", "npc-b", "npc-c"}
    )



def test_tactical_group_initiative_applies_canonical_five_point_d100_modifier(monkeypatch):
    import app.services.combat as combat_module

    player = fighter("player", "주인공", agi=60, arts=[player_attack_art()])
    npc_a = fighter("npc-a", "적졸 A", agi=50)
    npc_b = fighter("npc-b", "적졸 B", agi=45)
    npc_c = fighter("npc-c", "적졸 C", agi=40)
    rolls = iter([49, 54])  # D100 results 50 vs 55; +5 score modifier decides.
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    started = start_combat_encounter(
        GameState(player=player, npcs=[npc_a, npc_b, npc_c], world_tick_shijin=7),
        encounter_id="initiative-modifier-fight",
        participant_ids=["player", "npc-a", "npc-b", "npc-c"],
        side_by_participant={
            "player": "player-side", "npc-a": "enemy-side",
            "npc-b": "enemy-side", "npc-c": "enemy-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    evidence = started.events[-1].conditions["initiative"]
    assert started.combat_encounters[0].turn_order[0] == "player"
    assert evidence["group_adjusted_rolls"]["individual:player"] == 55
    assert evidence["group_adjusted_rolls"]["group:enemy-side:same-side"] == 50



@pytest.mark.parametrize("include_player", [True, False])
def test_npc_only_encounter_advances_one_npc_turn_during_world_time(monkeypatch, include_player):
    import app.services.player_combat_actions as actions_module
    from app.services.npc_autonomy import advance_world_time

    def npc_art(suffix):
        art = player_attack_art()
        return art.model_copy(update={
            "martial_art_id": f"npc-sword-{suffix}",
            "techniques": [
                art.techniques[0].model_copy(update={
                    "technique_id": f"npc-slash-{suffix}",
                })
            ],
        })

    player = fighter("player", "주인공") if include_player else None
    npc_a = fighter("npc-a", "산적 A", arts=[npc_art("a")])
    npc_b = fighter("npc-b", "표사 B", arts=[npc_art("b")])
    state = GameState(
        player=player,
        npcs=[npc_a, npc_b],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="npc-only-world-fight",
        participant_ids=["npc-a", "npc-b"],
        turn_order=["npc-a", "npc-b"],
        side_by_participant={"npc-a": "bandits", "npc-b": "guards"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: upper - 1)

    advanced = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={8: "서기 900년 1월 2일 인시"},
        world_preconditions_by_tick={8: {}},
    )

    assert advanced.world_tick_shijin == 8
    assert len(advanced.combat_actions) == 1
    action = advanced.combat_actions[0]
    assert (action.actor_id, action.target_id) == ("npc-a", "npc-b")
    assert advanced.combat_encounters[0].current_actor_id == "npc-b"
    assert advanced.combat_encounters[0].status == "진행중"



def test_unarmed_npc_only_encounter_does_not_block_other_autonomous_battles(monkeypatch):
    import app.services.player_combat_actions as actions_module
    from app.services.npc_autonomy import advance_world_time

    art_c = player_attack_art().model_copy(update={
        "martial_art_id": "npc-sword-c",
        "techniques": [
            player_attack_art().techniques[0].model_copy(update={
                "technique_id": "npc-slash-c",
            })
        ],
    })
    art_b = player_attack_art().model_copy(update={
        "martial_art_id": "npc-sword-b",
        "techniques": [
            player_attack_art().techniques[0].model_copy(update={
                "technique_id": "npc-slash-b",
            })
        ],
    })
    art_d = player_attack_art().model_copy(update={
        "martial_art_id": "npc-sword-d",
        "techniques": [
            player_attack_art().techniques[0].model_copy(update={
                "technique_id": "npc-slash-d",
            })
        ],
    })
    npc_a = fighter("npc-a", "무공을 갖추지 못한 NPC")
    npc_b = fighter("npc-b", "상대 NPC", arts=[art_b])
    npc_c = fighter("npc-c", "전투 가능한 NPC", arts=[art_c])
    npc_d = fighter("npc-d", "다른 상대 NPC", arts=[art_d])
    state = GameState(
        player=None,
        npcs=[npc_a, npc_b, npc_c, npc_d],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="blocked-npc-fight",
        participant_ids=["npc-a", "npc-b"],
        turn_order=["npc-a", "npc-b"],
        side_by_participant={"npc-a": "side-a", "npc-b": "side-b"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="runnable-npc-fight",
        participant_ids=["npc-c", "npc-d"],
        turn_order=["npc-c", "npc-d"],
        side_by_participant={"npc-c": "side-c", "npc-d": "side-d"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: upper - 1)

    advanced = advance_world_time(
        state,
        elapsed_shijin=1,
        occurred_at_by_tick={8: "서기 900년 1월 2일 인시"},
        world_preconditions_by_tick={8: {}},
    )

    encounters = {item.encounter_id: item for item in advanced.combat_encounters}
    assert advanced.world_tick_shijin == 8
    assert encounters["blocked-npc-fight"].current_actor_id == "npc-a"
    assert encounters["blocked-npc-fight"].status == "진행중"
    assert encounters["runnable-npc-fight"].current_actor_id == "npc-d"
    assert encounters["runnable-npc-fight"].status == "진행중"
    assert len(advanced.combat_actions) == 1
    assert advanced.combat_actions[0].actor_id == "npc-c"
    assert advanced.combat_actions[0].target_id == "npc-d"

def _retreat_route(route_id, travel_time):
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord
    return TravelRouteRecord(
        route_id=route_id,
        origin_location_id="yard",
        destination_location_id=f"safe-{route_id}",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id=f"safe-{route_id}",
            distance_li=travel_time * 5,
            travel_time_shijin=travel_time,
            travel_mode="육로",
        )],
    )


def test_low_health_solo_npc_retreats_on_its_turn_using_fastest_existing_route():
    from app.services.npc_autonomy import run_npc_only_combat_turns

    retreating = fighter("npc-retreat", "궁지에 몰린 NPC", hp=20).model_copy(update={"max_hp": 100})
    opponent = fighter("npc-opponent", "추격자", hp=100).model_copy(update={"max_hp": 100})
    state = GameState(
        player=None,
        npcs=[retreating, opponent],
        travel_routes=[
            _retreat_route("z-slow", 3),
            _retreat_route("b-fast", 2),
            _retreat_route("a-fast", 2),
        ],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="solo-retreat",
        participant_ids=["npc-retreat", "npc-opponent"],
        turn_order=["npc-retreat", "npc-opponent"],
        side_by_participant={"npc-retreat": "retreating-side", "npc-opponent": "opposing-side"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )

    updated = run_npc_only_combat_turns(state, current_shijin=7)

    encounter = next(item for item in updated.combat_encounters if item.encounter_id == "solo-retreat")
    assert encounter.status == "종료"
    assert encounter.current_actor_id is None
    assert encounter.winner_id == "npc-opponent"
    assert encounter.winner_side_id == "opposing-side"
    assert encounter.ap_remaining["npc-retreat"] == encounter.ap_per_round["npc-retreat"] - 1
    assert len(updated.npc_travels) == 1
    assert updated.npc_travels[0].route_id == "a-fast"
    assert updated.npc_travels[0].status == "이동중"
    retreat = next(event for event in updated.events if event.event_type == "전투 행동" and event.conditions.get("action") == "후퇴")
    assert retreat.conditions["ap_spent"] == 1
    assert retreat.conditions["hp_percent"] == 20
    assert any(event.event_type == "전투 결과" and event.result == "후퇴한 측의 패배" for event in updated.events)
    assert any(event.event_type == "NPC 이동 시작" for event in updated.events)


def test_low_health_npc_does_not_retreat_while_another_able_ally_remains():
    from app.services.npc_autonomy import run_npc_only_combat_turns

    retreating = fighter("npc-retreat", "궁지에 몰린 NPC", hp=20).model_copy(update={"max_hp": 100})
    ally = fighter("npc-ally", "동료", hp=100).model_copy(update={"max_hp": 100})
    opponent = fighter("npc-opponent", "추격자", hp=100).model_copy(update={"max_hp": 100})
    state = GameState(
        player=None,
        npcs=[retreating, ally, opponent],
        travel_routes=[_retreat_route("escape-route", 1)],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="group-hold",
        participant_ids=["npc-retreat", "npc-ally", "npc-opponent"],
        turn_order=["npc-retreat", "npc-opponent", "npc-ally"],
        side_by_participant={
            "npc-retreat": "retreating-side",
            "npc-ally": "retreating-side",
            "npc-opponent": "opposing-side",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )

    updated = run_npc_only_combat_turns(state, current_shijin=7)

    encounter = next(item for item in updated.combat_encounters if item.encounter_id == "group-hold")
    assert encounter.status == "진행중"
    assert updated.npc_travels == []
    assert not [event for event in updated.events if event.event_type == "전투 행동" and event.conditions.get("action") == "후퇴"]


def test_low_health_solo_npc_does_not_retreat_without_an_existing_departure_route():
    from app.services.npc_autonomy import run_npc_only_combat_turns

    retreating = fighter("npc-retreat", "궁지에 몰린 NPC", hp=20).model_copy(update={"max_hp": 100})
    opponent = fighter("npc-opponent", "추격자", hp=100).model_copy(update={"max_hp": 100})
    state = GameState(player=None, npcs=[retreating, opponent], world_tick_shijin=7)
    state = start_combat_encounter(
        state,
        encounter_id="no-route",
        participant_ids=["npc-retreat", "npc-opponent"],
        turn_order=["npc-retreat", "npc-opponent"],
        side_by_participant={"npc-retreat": "retreating-side", "npc-opponent": "opposing-side"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )

    updated = run_npc_only_combat_turns(state, current_shijin=7)

    encounter = next(item for item in updated.combat_encounters if item.encounter_id == "no-route")
    assert encounter.status == "진행중"
    assert updated.npc_travels == []

def test_low_health_solo_npc_above_twenty_percent_does_not_retreat():
    from app.services.npc_autonomy import run_npc_only_combat_turns

    retreating = fighter("npc-retreat", "아직 버틸 수 있는 NPC", hp=21).model_copy(update={"max_hp": 100})
    opponent = fighter("npc-opponent", "추격자", hp=100).model_copy(update={"max_hp": 100})
    state = GameState(
        player=None,
        npcs=[retreating, opponent],
        travel_routes=[_retreat_route("escape-route", 1)],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="above-retreat-threshold",
        participant_ids=["npc-retreat", "npc-opponent"],
        turn_order=["npc-retreat", "npc-opponent"],
        side_by_participant={"npc-retreat": "retreating-side", "npc-opponent": "opposing-side"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )

    updated = run_npc_only_combat_turns(state, current_shijin=7)

    encounter = next(item for item in updated.combat_encounters if item.encounter_id == "above-retreat-threshold")
    assert encounter.status == "진행중"
    assert updated.npc_travels == []
