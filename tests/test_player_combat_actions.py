import pytest

from app.domain.models import CharacterRecord, GameState, MartialArtRecord
from app.services.player_combat_actions import PlayerCombatActions
from app.services.session import GameSession


def fighter(character_id: str, name: str, *, location: str = "yard") -> CharacterRecord:
    return CharacterRecord(
        character_id=character_id,
        name=name,
        realm="삼류",
        realm_stage="초입",
        hp=100,
        mp=100,
        core_stats={"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=[MartialArtRecord(
            martial_art_id=f"art-{character_id}",
            name="기초무공",
            category="검법",
            martial_realm_stars=1,
            overall_mastery_stars=1,
            techniques=[],
        )],
        location=location,
    )


def make_session() -> GameSession:
    return GameSession(GameState(
        player=fighter("player", "주인공"),
        npcs=[fighter("npc", "상대")],
        world_tick_shijin=7,
    ))


def test_player_combat_action_starts_encounter_in_the_same_session():
    session = make_session()
    actions = PlayerCombatActions(session)

    result = actions.start_encounter(
        encounter_id="player-fight",
        participant_ids=["player", "npc"],
        turn_order=["player", "npc"],
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        expected_world_tick=7,
    )

    assert result.combat_encounters[0].participant_ids == ["player", "npc"]
    assert result.combat_encounters[0].current_actor_id == "player"
    assert result.combat_encounters[0].status == "진행중"
    assert session.snapshot() == result
    assert session.read_player_view()["dashboard"]["active_combat_count"] == 1
    assert len(session.read_player_view()["combat_history"]["encounters"]) == 1


def test_player_combat_action_rejects_encounter_without_player():
    session = make_session()
    before = session.snapshot()

    with pytest.raises(ValueError, match="active player must participate"):
        PlayerCombatActions(session).start_encounter(
            encounter_id="npc-only-fight",
            participant_ids=["npc", "other"],
            turn_order=["npc", "other"],
            location_id="yard",
            occurred_at="시각",
            expected_world_tick=7,
        )

    assert session.snapshot() == before


def test_player_combat_action_rejects_stale_world_tick_atomically():
    session = make_session()
    before = session.snapshot()

    with pytest.raises(ValueError, match="world clock changed"):
        PlayerCombatActions(session).start_encounter(
            encounter_id="stale-fight",
            participant_ids=["player", "npc"],
            turn_order=["player", "npc"],
            location_id="yard",
            occurred_at="시각",
            expected_world_tick=6,
        )

    assert session.snapshot() == before


def test_player_combat_action_rejects_invalid_encounter_without_mutating_session():
    session = make_session()
    before = session.snapshot()

    with pytest.raises(ValueError, match="turn order"):
        PlayerCombatActions(session).start_encounter(
            encounter_id="bad-order-fight",
            participant_ids=["player", "npc"],
            turn_order=["player", "player"],
            location_id="yard",
            occurred_at="시각",
            expected_world_tick=7,
        )

    assert session.snapshot() == before



def combat_session_with_npc_evasion() -> GameSession:
    from app.domain.models import TechniqueRecord
    from app.services.combat import start_combat_encounter

    player = CharacterRecord(
        character_id="player",
        name="주인공",
        realm="삼류",
        realm_stage="초입",
        hp=100,
        mp=100,
        core_stats={"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=[MartialArtRecord(
            martial_art_id="player-sword",
            name="기초검법",
            category="검법",
            martial_realm_stars=1,
            overall_mastery_stars=1,
            techniques=[TechniqueRecord(
                technique_id="player-slash",
                name="횡베기",
                kind="공격",
                ap_cost=1,
                mp_cost=5,
                base_damage=20,
                mastery_stars=1,
            )],
        )],
        location="yard",
    )
    npc = CharacterRecord(
        character_id="npc",
        name="상대",
        realm="삼류",
        realm_stage="초입",
        hp=100,
        mp=100,
        core_stats={"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=[MartialArtRecord(
            martial_art_id="npc-footwork",
            name="유운보",
            category="경공",
            overall_mastery_stars=1,
        )],
        location="yard",
    )
    state = GameState(player=player, npcs=[npc], world_tick_shijin=7)
    state = start_combat_encounter(
        state, encounter_id="player-fight", participant_ids=["player", "npc"],
        turn_order=["player", "npc"], location_id="yard",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=7,
    )
    return GameSession(state)


def test_player_attack_uses_server_dice_and_npc_evasion_response(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([99, 99])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = combat_session_with_npc_evasion()
    result = PlayerCombatActions(session).attack(
        encounter_id="player-fight",
        target_id="npc",
        martial_art_id="player-sword",
        technique_id="player-slash",
        expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.hit is True
    assert action.evasion_selected is True
    assert action.evasion_attempted is True
    assert action.evasion_succeeded is True
    assert action.evasion_roll == 100
    assert action.critical_roll is None
    assert action.damage == 0
    assert result.npcs[0].hp == 100
    assert result.combat_encounters[0].ap_remaining["npc"] == 1
    assert result.combat_encounters[0].current_actor_id == "npc"
    assert action.event_id == result.events[-1].event_id


def test_player_attack_miss_does_not_consume_npc_evasion_ap(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([0])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = combat_session_with_npc_evasion()
    result = PlayerCombatActions(session).attack(
        encounter_id="player-fight",
        target_id="npc",
        martial_art_id="player-sword",
        technique_id="player-slash",
        expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.hit is False
    assert action.evasion_selected is True
    assert action.evasion_attempted is False
    assert action.evasion_roll is None
    assert result.combat_encounters[0].ap_remaining["npc"] == 2


def test_incapacitated_npc_cannot_attempt_evasion_or_spend_ap(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([99, 99])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    incapacitated_npc = state.npcs[0].model_copy(update={
        "injuries": [{
            "injury_id": "incapacitating-leg-injury",
            "name": "전투 불능 부상",
            "severity": "중상",
            "status": "진행중",
            "incapacitated": True,
        }],
    })
    session = GameSession(state.model_copy(update={"npcs": [incapacitated_npc]}))

    result = PlayerCombatActions(session).attack(
        encounter_id="player-fight",
        target_id="npc",
        martial_art_id="player-sword",
        technique_id="player-slash",
        expected_world_tick=7,
    )

    action = result.combat_actions[-1]
    assert action.hit is True
    assert action.evasion_selected is False
    assert action.evasion_attempted is False
    assert action.evasion_roll is None
    assert result.combat_encounters[0].ap_remaining["npc"] == 2
    assert result.npcs[0].hp < 100


def test_player_attack_rejects_caller_supplied_rolls_and_wrong_target():
    session = combat_session_with_npc_evasion()
    before = session.snapshot()
    with pytest.raises(TypeError):
        PlayerCombatActions(session).attack(
            encounter_id="player-fight", target_id="npc",
            martial_art_id="player-sword", technique_id="player-slash",
            hit_roll=100, expected_world_tick=7,
        )
    with pytest.raises(ValueError, match="other combat participant"):
        PlayerCombatActions(session).attack(
            encounter_id="player-fight", target_id="player",
            martial_art_id="player-sword", technique_id="player-slash",
            expected_world_tick=7,
        )
    assert session.snapshot() == before


def test_player_attack_rejects_same_side_ally_without_mutating_state():
    from app.services.combat import start_combat_encounter

    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    ally = fighter("ally", "아군")
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [*state.npcs, ally],
        "combat_encounters": [],
        "combat_actions": [],
        "events": [],
    })
    state = start_combat_encounter(
        state,
        encounter_id="allied-fire-test",
        participant_ids=["player", "ally", "npc"],
        turn_order=["player", "ally", "npc"],
        side_by_participant={
            "player": "allies",
            "ally": "allies",
            "npc": "opponents",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    session = GameSession(state)
    before = session.snapshot()

    with pytest.raises(ValueError, match="only an opposing combatant"):
        PlayerCombatActions(session).attack(
            encounter_id="allied-fire-test",
            target_id="ally",
            martial_art_id="player-sword",
            technique_id="player-slash",
            expected_world_tick=7,
        )

    assert session.snapshot() == before



def test_player_can_activate_owned_data_defined_active_defense():
    from app.domain.models import TechniqueRecord

    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    art = MartialArtRecord(
        martial_art_id="player-guard",
        name="철포삼",
        category="방어공",
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="guard-stance",
            name="호신식",
            kind="능동 방어",
            ap_cost=1,
            mp_cost=8,
            duration=2,
            effects={"damage_reduction_percent": 25},
        )],
    )
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, art]})
    state = state.model_copy(update={"player": player})
    from app.services.combat import start_combat_encounter
    # Rebuild the test session with the added art and an active encounter.
    session = GameSession(state)
    result = PlayerCombatActions(session).activate_defense(
        encounter_id="player-fight",
        martial_art_id="player-guard",
        technique_id="guard-stance",
        expected_world_tick=7,
    )
    assert result.player.mp == 92
    assert result.combat_encounters[0].ap_remaining["player"] == 1
    assert result.combat_encounters[0].current_actor_id == "npc"
    assert result.combat_encounters[0].active_defenses["player"] == {
        "martial_art_id": "player-guard",
        "technique_id": "guard-stance",
        "damage_reduction_percent": 25,
        "attacks_remaining": 2,
    }
    assert result.events[-1].event_type == "전투 행동"


def test_player_active_defense_rejects_incomplete_data_without_mutation():
    from app.domain.models import TechniqueRecord

    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    art = MartialArtRecord(
        martial_art_id="player-guard",
        name="미완성 방어공",
        category="방어공",
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="guard-stance",
            name="호신식",
            kind="능동 방어",
            mp_cost=None,
            duration=2,
            effects={"damage_reduction_percent": 25},
        )],
    )
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, art]})
    session = GameSession(state.model_copy(update={"player": player}))
    before = session.snapshot()
    with pytest.raises(ValueError, match="explicit MP cost"):
        PlayerCombatActions(session).activate_defense(
            encounter_id="player-fight",
            martial_art_id="player-guard",
            technique_id="guard-stance",
            expected_world_tick=7,
        )
    assert session.snapshot() == before


def npc_attack_session() -> GameSession:
    from app.domain.models import TechniqueRecord
    from app.services.combat import start_combat_encounter

    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    npc = state.npcs[0].model_copy(update={"martial_arts": [
        *state.npcs[0].martial_arts,
        MartialArtRecord(
            martial_art_id="npc-sword",
            name="기초검법",
            category="검법",
            martial_realm_stars=1,
            overall_mastery_stars=1,
            techniques=[TechniqueRecord(
                technique_id="npc-slash",
                name="횡베기",
                kind="공격",
                ap_cost=1,
                mp_cost=5,
                base_damage=20,
                mastery_stars=1,
            )],
        ),
    ]})
    player = state.player.model_copy(update={"martial_arts": [
        *state.player.martial_arts,
        MartialArtRecord(
            martial_art_id="player-footwork",
            name="유운보",
            category="경공",
            overall_mastery_stars=1,
        ),
    ]})
    state = state.model_copy(update={"player": player, "npcs": [npc], "combat_encounters": [], "events": []})
    state = start_combat_encounter(
        state, encounter_id="npc-fight", participant_ids=["npc", "player"],
        turn_order=["npc", "player"], location_id="yard",
        occurred_at="서기 900년 1월 2일 축시", current_shijin=7,
    )
    return GameSession(state)


def test_npc_hit_waits_for_explicit_player_response(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 99)
    session = npc_attack_session()
    result = PlayerCombatActions(session).take_npc_turn(
        encounter_id="npc-fight", expected_world_tick=7,
    )
    encounter = result.combat_encounters[0]
    assert encounter.current_actor_id == "npc"
    assert encounter.pending_attack is not None
    assert encounter.pending_attack.target_id == "player"
    assert encounter.pending_attack.hit_roll == 100
    assert result.combat_actions == []
    assert result.player.hp == 100


def test_allied_npc_turn_resolves_npc_vs_npc_damage_and_injury(monkeypatch):
    import app.services.player_combat_actions as combat_module
    from app.domain.models import TechniqueRecord
    from app.services.combat import start_combat_encounter

    session = npc_attack_session()
    state = session.snapshot()
    enemy = state.npcs[0]
    enemy_sword = next(art for art in enemy.martial_arts if art.martial_art_id == "npc-sword")
    enemy = enemy.model_copy(update={
        "character_id": "enemy",
        "hp": 300,
        "max_hp": 300,
        "martial_arts": [enemy_sword],
    })
    ally_art = enemy_sword.model_copy(update={
        "martial_art_id": "ally-sword",
        "techniques": [
            technique.model_copy(update={"technique_id": "ally-slash", "base_damage": 100})
            for technique in enemy_sword.techniques
        ],
    })
    ally = fighter("ally", "아군 무인").model_copy(update={
        "martial_arts": [ally_art],
        "max_hp": 100,
    })
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [enemy, ally],
        "combat_encounters": [],
        "combat_actions": [],
        "events": [],
    })
    state = start_combat_encounter(
        state,
        encounter_id="three-way-fight",
        participant_ids=["player", "enemy", "ally"],
        turn_order=["ally", "player", "enemy"],
        side_by_participant={
            "player": "friendly",
            "ally": "friendly",
            "enemy": "hostile",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    session = GameSession(state)

    class FixedRandom:
        @staticmethod
        def randint(lower, upper):
            return 1

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 99)
    monkeypatch.setattr(combat_module.secrets, "SystemRandom", FixedRandom)

    result = PlayerCombatActions(session).take_npc_turn(
        encounter_id="three-way-fight",
        expected_world_tick=7,
    )

    action = result.combat_actions[-1]
    updated_enemy = next(item for item in result.npcs if item.character_id == "enemy")
    assert action.actor_id == "ally"
    assert action.target_id == "enemy"
    assert action.hit is True
    assert action.damage > 0
    assert updated_enemy.hp < 300
    assert updated_enemy.injuries
    injury_event = next(event for event in result.events if event.event_type == "부상 발생")
    assert "enemy" in injury_event.related_entities
    assert result.combat_encounters[0].current_actor_id == "player"
    assert result.combat_encounters[0].pending_attack is None


def test_player_selects_successful_evasion_and_server_skips_critical_roll(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([99, 99])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    PlayerCombatActions(session).take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    result = PlayerCombatActions(session).respond_to_npc_attack(
        encounter_id="npc-fight", response="evade", expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.actor_id == "npc"
    assert action.evasion_selected is True
    assert action.evasion_succeeded is True
    assert action.critical_roll is None
    assert action.damage == 0
    assert result.combat_encounters[0].pending_attack is None
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_player_can_block_an_incoming_attack_with_owned_defense_technique(monkeypatch):
    from app.domain.models import TechniqueRecord

    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: 99)
    session = npc_attack_session()
    state = session.snapshot()
    block_art = MartialArtRecord(
        martial_art_id="player-blocking",
        name="철벽검",
        category="방어공",
        grade="일반",
        overall_mastery_stars=2,
        techniques=[TechniqueRecord(
            technique_id="block-tech",
            name="철벽",
            kind="막기",
            ap_cost=1,
            mp_cost=8,
            mastery_stars=2,
        )],
    )
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, block_art]})
    session = GameSession(state.model_copy(update={"player": player}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before_mp = session.snapshot().player.mp
    result = actions.respond_to_npc_attack(
        encounter_id="npc-fight", response="block",
        martial_art_id="player-blocking", technique_id="block-tech",
        expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.defense_type == "막기"
    assert action.defense_roll == 100
    assert action.defense_succeeded is True
    assert action.defense_martial_art_id == "player-blocking"
    assert action.defense_technique_id == "block-tech"
    assert action.defender_ap_spent == 1
    assert result.player.mp < before_mp
    assert result.player.hp < 100
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_failed_parry_still_spends_ap_and_mp_without_manual_defense(monkeypatch):
    from app.domain.models import TechniqueRecord

    rolls = iter([99, 0, 99])
    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    state = session.snapshot()
    parry_art = MartialArtRecord(
        martial_art_id="player-parrying",
        name="유수검",
        category="방어공",
        grade="고급",
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="parry-tech",
            name="유수",
            kind="흘리기",
            ap_cost=1,
            mp_cost=6,
            mastery_stars=1,
        )],
    )
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, parry_art]})
    session = GameSession(state.model_copy(update={"player": player}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before_mp = session.snapshot().player.mp
    result = actions.respond_to_npc_attack(
        encounter_id="npc-fight", response="parry",
        martial_art_id="player-parrying", technique_id="parry-tech",
        expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.defense_type == "흘리기"
    assert action.defense_roll == 1
    assert action.defense_succeeded is False
    assert action.defender_ap_spent == 1
    assert result.player.mp < before_mp
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_block_and_parry_require_matching_owned_technique_without_mutation(monkeypatch):
    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: 99)
    session = npc_attack_session()
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before = session.snapshot()
    with pytest.raises(ValueError, match="matching defensive technique"):
        actions.respond_to_npc_attack(
            encounter_id="npc-fight", response="parry",
            martial_art_id="player-footwork", technique_id="missing",
            expected_world_tick=7,
        )
    assert session.snapshot() == before


def test_successful_block_can_trigger_immediate_special_counter(monkeypatch):
    from app.domain.models import TechniqueRecord

    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: 99)
    session = npc_attack_session()
    state = session.snapshot()
    npc = state.npcs[0].model_copy(update={
        "martial_arts": [art for art in state.npcs[0].martial_arts if art.martial_art_id == "npc-sword"]
    })
    block_art = MartialArtRecord(
        martial_art_id="player-block-counter",
        name="철벽검",
        category="검법",
        grade="일반",
        martial_realm_stars=1,
        overall_mastery_stars=2,
        techniques=[TechniqueRecord(
            technique_id="block-counter-tech",
            name="철벽",
            kind="막기",
            ap_cost=1,
            mp_cost=8,
            mastery_stars=2,
        )],
    )
    counter_art = MartialArtRecord(
        martial_art_id="player-counter-art",
        name="반격검법",
        category="검법",
        martial_realm_stars=1,
        overall_mastery_stars=2,
        techniques=[TechniqueRecord(
            technique_id="special-counter",
            name="역린참",
            kind="특수 반격",
            ap_cost=1,
            mp_cost=7,
            base_damage=25,
            mastery_stars=2,
        )],
    )
    player = state.player.model_copy(update={
        "martial_arts": [*state.player.martial_arts, block_art, counter_art]
    })
    session = GameSession(state.model_copy(update={"player": player, "npcs": [npc]}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before_mp = session.snapshot().player.mp
    result = actions.respond_to_npc_attack(
        encounter_id="npc-fight", response="block",
        martial_art_id="player-block-counter", technique_id="block-counter-tech",
        counter_martial_art_id="player-counter-art", counter_technique_id="special-counter",
        expected_world_tick=7,
    )
    assert len(result.combat_actions) == 2
    incoming, counter = result.combat_actions
    assert incoming.defense_succeeded is True
    assert counter.actor_id == "player"
    assert counter.target_id == "npc"
    assert counter.technique_id == "special-counter"
    assert counter.ap_spent == 1
    assert counter.mp_spent > 0
    assert counter.hit is True
    assert counter.damage > 0
    assert result.npcs[0].hp < 100
    assert result.player.mp < before_mp
    assert result.combat_encounters[0].current_actor_id == "npc"
    assert result.combat_encounters[0].ap_remaining["player"] == 0


def test_incapacitated_npc_cannot_evade_special_counter(monkeypatch):
    from app.domain.models import TechniqueRecord

    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: 99)
    session = npc_attack_session()
    state = session.snapshot()
    npc = state.npcs[0].model_copy(update={
        "martial_arts": [art for art in state.npcs[0].martial_arts if art.martial_art_id == "npc-sword"]
    })
    block_art = MartialArtRecord(
        martial_art_id="player-block-counter",
        name="철벽검",
        category="검법",
        grade="일반",
        martial_realm_stars=1,
        overall_mastery_stars=2,
        techniques=[TechniqueRecord(
            technique_id="block-counter-tech",
            name="철벽",
            kind="막기",
            ap_cost=1,
            mp_cost=8,
            mastery_stars=2,
        )],
    )
    counter_art = MartialArtRecord(
        martial_art_id="player-counter-art",
        name="반격검법",
        category="검법",
        martial_realm_stars=1,
        overall_mastery_stars=2,
        techniques=[TechniqueRecord(
            technique_id="special-counter",
            name="역린참",
            kind="특수 반격",
            ap_cost=1,
            mp_cost=7,
            base_damage=25,
            mastery_stars=2,
        )],
    )
    player = state.player.model_copy(update={
        "martial_arts": [*state.player.martial_arts, block_art, counter_art]
    })
    session = GameSession(state.model_copy(update={"player": player, "npcs": [npc]}))
    PlayerCombatActions(session).take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)

    pending_state = session.snapshot()
    incapacitated_npc = pending_state.npcs[0].model_copy(update={
        "injuries": [{
            "injury_id": "counter-target-incapacitated",
            "name": "전투 불능 부상",
            "severity": "중상",
            "status": "진행중",
            "incapacitated": True,
        }],
    })
    session = GameSession(pending_state.model_copy(update={"npcs": [incapacitated_npc]}))
    result = PlayerCombatActions(session).respond_to_npc_attack(
        encounter_id="npc-fight", response="block",
        martial_art_id="player-block-counter", technique_id="block-counter-tech",
        counter_martial_art_id="player-counter-art", counter_technique_id="special-counter",
        expected_world_tick=7,
    )

    assert len(result.combat_actions) == 2
    counter = result.combat_actions[-1]
    assert counter.hit is True
    assert counter.evasion_selected is False
    assert counter.evasion_attempted is False
    assert counter.evasion_roll is None
    assert result.npcs[0].hp < 100


def test_failed_block_does_not_trigger_or_charge_special_counter(monkeypatch):
    from app.domain.models import TechniqueRecord

    rolls = iter([99, 0, 99])
    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    state = session.snapshot()
    block_art = MartialArtRecord(
        martial_art_id="player-block-counter",
        name="철벽검",
        category="검법",
        grade="일반",
        martial_realm_stars=1,
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="block-counter-tech",
            name="철벽",
            kind="막기",
            ap_cost=1,
            mp_cost=8,
            mastery_stars=1,
        )],
    )
    counter_art = MartialArtRecord(
        martial_art_id="player-counter-art",
        name="반격검법",
        category="검법",
        martial_realm_stars=1,
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="special-counter",
            name="역린참",
            kind="특수 반격",
            ap_cost=1,
            mp_cost=7,
            base_damage=25,
            mastery_stars=1,
        )],
    )
    player = state.player.model_copy(update={
        "martial_arts": [*state.player.martial_arts, block_art, counter_art]
    })
    session = GameSession(state.model_copy(update={"player": player}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before_mp = session.snapshot().player.mp
    result = actions.respond_to_npc_attack(
        encounter_id="npc-fight", response="block",
        martial_art_id="player-block-counter", technique_id="block-counter-tech",
        counter_martial_art_id="player-counter-art", counter_technique_id="special-counter",
        expected_world_tick=7,
    )
    assert len(result.combat_actions) == 1
    assert result.combat_actions[0].defense_succeeded is False
    assert result.player.mp < before_mp
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_player_can_recover_status_condition_on_combat_turn(monkeypatch):
    rolls = iter([99, 99, 0])
    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    state = session.snapshot()
    player = state.player.model_copy(update={"status_conditions": [{
        "condition_id": "player-poison",
        "name": "독",
        "severity": "경미",
        "duration_unit": "시진",
        "remaining_duration": 5,
        "effects": {},
        "failed_recovery_attempts": 0,
    }]})
    session = GameSession(state.model_copy(update={"player": player}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    actions.respond_to_npc_attack(encounter_id="npc-fight", response="stand", expected_world_tick=7)
    result = actions.recover_status_condition(
        encounter_id="npc-fight", condition_id="player-poison", expected_world_tick=7,
    )
    assert result.player.status_conditions == []
    event = result.events[-1]
    assert event.event_type == "상태 회복 시도"
    assert event.conditions["d100_roll"] == 1
    assert event.conditions["success_chance_percent"] == 30
    assert event.conditions["succeeded"] is True
    assert event.conditions["ap_spent"] == 1
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_failed_player_status_recovery_increases_only_future_success_chance(monkeypatch):
    rolls = iter([99, 99, 99])
    monkeypatch.setattr("app.services.player_combat_actions.secrets.randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    state = session.snapshot()
    player = state.player.model_copy(update={"status_conditions": [{
        "condition_id": "player-poison",
        "name": "독",
        "severity": "경미",
        "duration_unit": "시진",
        "remaining_duration": 5,
        "effects": {},
        "failed_recovery_attempts": 0,
    }]})
    session = GameSession(state.model_copy(update={"player": player}))
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    actions.respond_to_npc_attack(encounter_id="npc-fight", response="stand", expected_world_tick=7)
    result = actions.recover_status_condition(
        encounter_id="npc-fight", condition_id="player-poison", expected_world_tick=7,
    )
    assert result.player.status_conditions[0]["failed_recovery_attempts"] == 1
    assert result.events[-1].conditions["success_chance_percent"] == 30
    assert result.events[-1].conditions["succeeded"] is False
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_player_can_stand_and_accept_incoming_attack(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([99, 99])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    PlayerCombatActions(session).take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    result = PlayerCombatActions(session).respond_to_npc_attack(
        encounter_id="npc-fight", response="stand", expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.evasion_selected is False
    assert action.evasion_attempted is False
    assert action.critical_roll == 100
    assert result.combat_encounters[0].ap_remaining["player"] == 2
    assert result.combat_encounters[0].pending_attack is None


def test_pending_npc_attack_rejects_invalid_or_stale_player_response_atomically(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 99)
    session = npc_attack_session()
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    before = session.snapshot()
    with pytest.raises(ValueError, match="response must"):
        actions.respond_to_npc_attack(encounter_id="npc-fight", response="counter", expected_world_tick=7)
    with pytest.raises(ValueError, match="world clock changed"):
        actions.respond_to_npc_attack(encounter_id="npc-fight", response="stand", expected_world_tick=6)
    assert session.snapshot() == before


def test_pending_npc_attack_requires_player_to_choose_evasion_or_stand():
    session = npc_attack_session()
    actions = PlayerCombatActions(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="no affordable attack technique"):
        # Remove the NPC's attack data; an incomplete technique is never guessed.
        state = session.snapshot()
        npc = state.npcs[0].model_copy(update={"martial_arts": state.npcs[0].martial_arts[:1]})
        session._state = state.model_copy(update={"npcs": [npc]})
        actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)


def test_player_evasion_failure_generates_critical_roll_after_evasion_roll(monkeypatch):
    import app.services.player_combat_actions as combat_module

    rolls = iter([99, 0, 99])
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: next(rolls))
    session = npc_attack_session()
    actions = PlayerCombatActions(session)
    actions.take_npc_turn(encounter_id="npc-fight", expected_world_tick=7)
    result = actions.respond_to_npc_attack(
        encounter_id="npc-fight", response="evade", expected_world_tick=7,
    )
    action = result.combat_actions[-1]
    assert action.evasion_attempted is True
    assert action.evasion_succeeded is False
    assert action.critical_roll == 100
    assert action.defender_ap_spent == 1
    assert result.combat_encounters[0].ap_remaining["player"] == 1


def test_authenticated_combat_api_starts_encounter_without_client_turn_order(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    import app.services.combat as combat_module

    player = fighter("player", "주인공")
    npc = fighter("npc", "상대")
    player = player.model_copy(update={"core_stats": {"STR": 40, "AGI": 100, "STA": 40, "DUR": 30, "SENSE": 50}})
    npc = npc.model_copy(update={"core_stats": {"STR": 40, "AGI": 10, "STA": 40, "DUR": 30, "SENSE": 50}})
    session = GameSession(GameState(player=player, npcs=[npc], world_tick_shijin=7))
    monkeypatch.setattr(main_module, "get_authenticated_game_session", lambda request: session)
    client = TestClient(main_module.app)

    response = client.post("/api/v1/player/actions/combat/start", json={
        "target_id": "npc", "expected_world_tick": 7,
        "turn_order": ["npc", "player"], "initiative_rolls": {"npc": 100, "player": 1},
    })
    assert response.status_code == 422
    response = client.post("/api/v1/player/actions/combat/start", json={
        "target_id": "npc", "expected_world_tick": 7,
    })
    assert response.status_code == 200
    encounter = session.snapshot().combat_encounters[0]
    assert encounter.participant_ids == ["player", "npc"]
    assert encounter.turn_order == ["player", "npc"]
    assert encounter.current_actor_id == "player"


def test_authenticated_combat_api_waits_for_player_defensive_response(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    import app.services.player_combat_actions as action_module

    player = CharacterRecord(
        character_id="player", name="주인공", realm="삼류", realm_stage="초입",
        hp=100, mp=100,
        core_stats={"STR": 40, "AGI": 10, "STA": 40, "DUR": 30, "SENSE": 50},
        location="yard",
        martial_arts=[MartialArtRecord(
            martial_art_id="player-footwork", name="유운보", category="경공",
            overall_mastery_stars=1,
        )],
    )
    npc = CharacterRecord(
        character_id="npc", name="상대", realm="삼류", realm_stage="초입",
        hp=100, mp=100,
        core_stats={"STR": 40, "AGI": 100, "STA": 40, "DUR": 30, "SENSE": 50},
        location="yard",
        martial_arts=[MartialArtRecord(
            martial_art_id="npc-sword", name="기초검법", category="검법",
            martial_realm_stars=1, overall_mastery_stars=1,
            techniques=[__import__("app.domain.models", fromlist=["TechniqueRecord"]).TechniqueRecord(
                technique_id="npc-slash", name="횡베기", kind="공격",
                ap_cost=1, mp_cost=5, base_damage=20, mastery_stars=1,
            )],
        )],
    )
    session = GameSession(GameState(player=player, npcs=[npc], world_tick_shijin=7))
    monkeypatch.setattr(main_module, "get_authenticated_game_session", lambda request: session)
    monkeypatch.setattr(action_module.secrets, "randbelow", lambda upper: 99)
    client = TestClient(main_module.app)
    started = client.post("/api/v1/player/actions/combat/start", json={
        "target_id": "npc", "expected_world_tick": 7,
    })
    assert started.status_code == 200
    encounter_id = session.snapshot().combat_encounters[0].encounter_id
    assert session.snapshot().combat_encounters[0].current_actor_id == "npc"
    npc_turn = client.post("/api/v1/player/actions/combat/npc-turn", json={
        "encounter_id": encounter_id, "expected_world_tick": 7,
    })
    assert npc_turn.status_code == 200
    assert session.snapshot().combat_encounters[0].pending_attack is not None
    bad_response = client.post("/api/v1/player/actions/combat/respond", json={
        "encounter_id": encounter_id, "response": "stand", "expected_world_tick": 7,
        "hit_roll": 100,
    })
    assert bad_response.status_code == 422
    resolved = client.post("/api/v1/player/actions/combat/respond", json={
        "encounter_id": encounter_id, "response": "stand", "expected_world_tick": 7,
    })
    assert resolved.status_code == 200
    assert session.snapshot().combat_encounters[0].pending_attack is None
    assert len(session.snapshot().combat_actions) == 1



def test_player_can_explicitly_activate_owned_passive_defense():
    from app.domain.models import TechniqueRecord

    session = combat_session_with_npc_evasion()
    state = session.snapshot()
    art = MartialArtRecord(
        martial_art_id="player-passive-guard",
        name="철포삼",
        category="방어공",
        grade="기본",
        overall_mastery_stars=1,
        techniques=[TechniqueRecord(
            technique_id="passive-guard",
            name="호신식",
            kind="호신공",
            mp_cost=8,
            mastery_stars=1,
            effects={"upkeep_mp_cost": 2},
        )],
    )
    player = state.player.model_copy(update={"martial_arts": [*state.player.martial_arts, art]})
    session = GameSession(state.model_copy(update={"player": player}))
    result = PlayerCombatActions(session).activate_passive_defense(
        encounter_id="player-fight",
        martial_art_id="player-passive-guard",
        technique_id="passive-guard",
        expected_world_tick=7,
    )
    assert result.player.mp == 92
    assert result.combat_encounters[0].passive_defenses["player"] == {
        "martial_art_id": "player-passive-guard",
        "technique_id": "passive-guard",
    }
    assert result.combat_encounters[0].current_actor_id == "npc"



def test_npc_only_combat_targets_lowest_hp_opponent_deterministically():
    from app.services.combat import start_combat_encounter

    base = npc_attack_session().snapshot()
    attacker = base.npcs[0]
    stats = {"STR": 30, "AGI": 30, "STA": 30, "DUR": 30, "SENSE": 30}
    healthy = CharacterRecord(
        character_id="enemy-healthy", name="건강한 적", realm="삼류",
        realm_stage="초입", hp=90, max_hp=100, mp=50, max_mp=50,
        core_stats=stats, location="yard",
    )
    weakened = CharacterRecord(
        character_id="enemy-weakened", name="쇠약한 적", realm="삼류",
        realm_stage="초입", hp=20, max_hp=100, mp=50, max_mp=50,
        core_stats=stats, location="yard",
    )
    state = base.model_copy(update={
        "player": None,
        "npcs": [attacker, healthy, weakened],
        "combat_encounters": [],
        "events": [],
    })
    state = start_combat_encounter(
        state,
        encounter_id="npc-tactical-target",
        participant_ids=["npc", "enemy-healthy", "enemy-weakened"],
        turn_order=["npc", "enemy-healthy", "enemy-weakened"],
        side_by_participant={
            "npc": "attackers",
            "enemy-healthy": "defenders",
            "enemy-weakened": "defenders",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    result = PlayerCombatActions(GameSession(state)).take_npc_turn(
        encounter_id="npc-tactical-target",
        expected_world_tick=7,
    )
    assert result.combat_actions[-1].actor_id == "npc"
    assert result.combat_actions[-1].target_id == "enemy-weakened"



def test_low_hp_solo_npc_retreats_to_shortest_existing_route():
    from decimal import Decimal
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord

    base = npc_attack_session().snapshot()
    npc = base.npcs[0].model_copy(update={"hp": 20, "max_hp": 100})
    route = TravelRouteRecord(
        route_id="retreat-route",
        origin_location_id="yard",
        destination_location_id="safe-haven",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id="safe-haven",
            distance_li=Decimal("20"),
            travel_time_shijin=2,
            travel_mode="도보",
        )],
    )
    state = base.model_copy(update={"npcs": [npc], "travel_routes": [route]})
    result = PlayerCombatActions(GameSession(state)).take_npc_turn(
        encounter_id="npc-fight",
        expected_world_tick=7,
    )
    encounter = result.combat_encounters[0]
    assert encounter.status == "종료"
    assert encounter.winner_id == "player"
    assert result.combat_actions == []
    assert result.npc_travels[-1].npc_id == "npc"
    assert result.npc_travels[-1].route_id == "retreat-route"
    retreat_event = next(event for event in result.events if event.event_type == "전투 결과")
    assert retreat_event.result == "도주"
    assert retreat_event.conditions["retreat_threshold_percent"] == 20



@pytest.mark.parametrize(("hp", "include_route"), [(21, True), (20, False)])
def test_npc_retreat_requires_low_hp_and_an_existing_route(hp, include_route):
    from decimal import Decimal
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord

    base = npc_attack_session().snapshot()
    npc = base.npcs[0].model_copy(update={"hp": hp, "max_hp": 100})
    routes = []
    if include_route:
        routes.append(TravelRouteRecord(
            route_id="retreat-route",
            origin_location_id="yard",
            destination_location_id="safe-haven",
            segments=[TravelSegmentRecord(
                origin_location_id="yard",
                destination_location_id="safe-haven",
                distance_li=Decimal("20"),
                travel_time_shijin=2,
                travel_mode="도보",
            )],
        ))
    state = base.model_copy(update={"npcs": [npc], "travel_routes": routes})
    result = PlayerCombatActions(GameSession(state)).take_npc_turn(
        encounter_id="npc-fight",
        expected_world_tick=7,
    )
    assert result.npc_travels == []
    assert result.combat_encounters[0].status == "진행중"
    assert not any(event.event_type == "전투 결과" and event.result == "도주" for event in result.events)


def test_last_capable_npc_in_group_retreats_after_allies_are_incapacitated():
    from decimal import Decimal
    from app.domain.models import GameState
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord
    from app.services.combat import start_combat_encounter

    base = npc_attack_session().snapshot()
    npc = base.npcs[0].model_copy(update={"hp": 20, "max_hp": 100})
    ally = npc.model_copy(update={
        "character_id": "fallen-ally",
        "name": "전투 불능 아군",
        "hp": 100,
        "martial_arts": [],
    })
    state = base.model_copy(update={
        "npcs": [npc, ally],
        "combat_encounters": [],
        "events": [],
    })
    state = start_combat_encounter(
        state,
        encounter_id="npc-group-retreat",
        participant_ids=["npc", "fallen-ally", "player"],
        turn_order=["npc", "fallen-ally", "player"],
        side_by_participant={
            "npc": "allies",
            "fallen-ally": "allies",
            "player": "opponents",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    fallen_ally = state.npcs[1].model_copy(update={
        "injuries": [{
            "injury_id": "ally-incapacitating-injury",
            "name": "전투 불능 부상",
            "severity": "중상",
            "status": "진행중",
            "incapacitated": True,
        }],
    })
    route = TravelRouteRecord(
        route_id="group-retreat-route",
        origin_location_id="yard",
        destination_location_id="safe-haven",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id="safe-haven",
            distance_li=Decimal("20"),
            travel_time_shijin=2,
            travel_mode="도보",
        )],
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [state.npcs[0].model_dump(), fallen_ally.model_dump()],
        "travel_routes": [route.model_dump()],
    })

    result = PlayerCombatActions(GameSession(state)).take_npc_turn(
        encounter_id="npc-group-retreat",
        expected_world_tick=7,
    )

    encounter = result.combat_encounters[0]
    assert encounter.status == "종료"
    assert encounter.winner_side_id == "opponents"
    assert result.combat_actions == []
    assert result.npc_travels[-1].npc_id == "npc"
    retreat_event = next(
        event for event in result.events
        if event.event_type == "전투 결과" and event.result == "도주"
    )
    assert retreat_event.conditions["retreat_threshold_percent"] == 20


def test_executed_npc_attack_accumulates_mastery_and_combat_insight_xp(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 99)
    base = npc_attack_session().snapshot()
    npc = base.npcs[0]
    art = next(item for item in npc.martial_arts if item.martial_art_id == "npc-sword")
    technique = art.techniques[0].model_copy(update={"mastery_xp": 0})
    art = art.model_copy(update={
        "overall_mastery_xp": 0,
        "techniques": [technique],
    })
    npc = npc.model_copy(update={
        "martial_arts": [
            art if item.martial_art_id == art.martial_art_id else item
            for item in npc.martial_arts
        ],
    })
    state = GameState.model_validate({
        **base.model_dump(),
        "npcs": [npc.model_dump()],
    })
    session = GameSession(state)
    actions = PlayerCombatActions(session)

    pending = actions.take_npc_turn(
        encounter_id="npc-fight", expected_world_tick=7,
    )
    assert pending.combat_encounters[0].pending_attack is not None
    action_id = pending.combat_encounters[0].pending_attack.action_id

    resolved = actions.respond_to_npc_attack(
        encounter_id="npc-fight",
        response="stand",
        expected_world_tick=7,
    )

    grown_npc = next(item for item in resolved.npcs if item.character_id == "npc")
    grown_art = next(item for item in grown_npc.martial_arts if item.martial_art_id == "npc-sword")
    assert grown_art.overall_mastery_xp == 1
    assert grown_art.techniques[0].mastery_xp == 1
    assert grown_npc.insights["combat_practice"] == 1
    assert grown_npc.insight_xp["combat_practice"] == 1
    growth_event = next(
        event for event in resolved.events
        if event.event_id == f"npc-combat-growth:{action_id}"
    )
    assert growth_event.event_type == "NPC 성장"
    assert growth_event.conditions["awarded_xp"] == {
        "overall_mastery_xp": 1,
        "technique_mastery_xp": 1,
        "combat_practice_insight_xp": 1,
    }
    assert resolved.player.insight_xp == {}

def _retreat_session():
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord
    from app.services.combat import start_combat_encounter

    player = fighter("player", "주인공").model_copy(update={"max_hp": 100})
    opponent = fighter("npc", "추격자").model_copy(update={"max_hp": 100})
    route = TravelRouteRecord(
        route_id="yard-to-gate",
        origin_location_id="yard",
        destination_location_id="gate",
        segments=[TravelSegmentRecord(
            origin_location_id="yard",
            destination_location_id="gate",
            distance_li=10,
            travel_time_shijin=2,
            travel_mode="육로",
        )],
    )
    state = GameState(
        player=player,
        npcs=[opponent],
        travel_routes=[route],
        world_tick_shijin=7,
    )
    state = start_combat_encounter(
        state,
        encounter_id="player-retreat-fight",
        participant_ids=["player", "npc"],
        turn_order=["player", "npc"],
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    return GameSession(state)


def test_player_retreat_success_ends_combat_and_starts_existing_route_travel(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 0)
    session = _retreat_session()

    result = PlayerCombatActions(session).retreat(
        encounter_id="player-retreat-fight",
        destination_location_id="gate",
        expected_world_tick=7,
    )

    encounter = result.combat_encounters[0]
    assert encounter.status == "종료"
    assert encounter.current_actor_id is None
    assert encounter.winner_id == "npc"
    assert encounter.winner_side_id == "npc"
    assert encounter.ap_remaining["player"] == encounter.ap_per_round["player"] - 1
    assert len(result.player_travels) == 1
    assert result.player_travels[0].destination_location_id == "gate"
    assert result.player_travels[0].route_ids == ["yard-to-gate"]
    assert result.player_travels[0].status == "이동중"
    retreat = next(event for event in result.events if event.event_type == "전투 행동" and event.conditions.get("action") == "후퇴")
    assert retreat.conditions["d100_roll"] == 1
    assert retreat.result == "후퇴 성공"
    assert any(event.event_type == "전투 결과" and event.result == "후퇴한 측의 패배" for event in result.events)


def test_player_retreat_failure_spends_ap_and_keeps_combat_active(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: upper - 1)
    session = _retreat_session()

    result = PlayerCombatActions(session).retreat(
        encounter_id="player-retreat-fight",
        destination_location_id="gate",
        expected_world_tick=7,
    )

    encounter = result.combat_encounters[0]
    assert encounter.status == "진행중"
    assert encounter.current_actor_id == "player"
    assert encounter.ap_remaining["player"] == encounter.ap_per_round["player"] - 1
    assert result.player_travels == []
    retreat = next(event for event in result.events if event.event_type == "전투 행동" and event.conditions.get("action") == "후퇴")
    assert retreat.conditions["d100_roll"] == 100
    assert retreat.result == "후퇴 실패"


def test_player_retreat_rejects_missing_route_without_spending_ap():
    session = _retreat_session()
    before = session.snapshot()

    with pytest.raises(ValueError, match="no canonical retreat route"):
        PlayerCombatActions(session).retreat(
            encounter_id="player-retreat-fight",
            destination_location_id="unknown-place",
            expected_world_tick=7,
        )

    assert session.snapshot() == before


def test_player_retreat_ap_cost_includes_active_status_increase(monkeypatch):
    import app.services.player_combat_actions as combat_module

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 0)
    session = _retreat_session()
    state = session.snapshot()
    player = state.player.model_copy(update={
        "status_conditions": [{
            "condition_id": "slowed-retreat",
            "name": "둔화",
            "severity": "경미",
            "duration_unit": "전투 라운드",
            "remaining_duration": 2,
            "effects": {"ap_cost_increase": 1},
        }],
    })
    session = GameSession(state.model_copy(update={"player": player}))

    result = PlayerCombatActions(session).retreat(
        encounter_id="player-retreat-fight",
        destination_location_id="gate",
        expected_world_tick=7,
    )

    assert result.combat_encounters[0].ap_remaining["player"] == 0
    retreat = next(event for event in result.events if event.event_type == "전투 행동" and event.conditions.get("action") == "후퇴")
    assert retreat.conditions["ap_spent"] == 2

def test_player_retreat_leaves_group_combat_running_for_remaining_allies(monkeypatch):
    import app.services.player_combat_actions as combat_module
    from app.services.combat import start_combat_encounter

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 0)
    session = _retreat_session()
    state = session.snapshot().model_copy(update={"combat_encounters": []})
    ally = fighter("ally", "동료").model_copy(update={"max_hp": 100})
    state = state.model_copy(update={"npcs": [*state.npcs, ally]})
    state = start_combat_encounter(
        state,
        encounter_id="group-retreat-fight",
        participant_ids=["player", "npc", "ally"],
        turn_order=["player", "npc", "ally"],
        side_by_participant={"player": "player-side", "ally": "player-side", "npc": "opposing-side"},
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    session = GameSession(state)

    result = PlayerCombatActions(session).retreat(
        encounter_id="group-retreat-fight",
        destination_location_id="gate",
        expected_world_tick=7,
    )

    encounter = next(item for item in result.combat_encounters if item.encounter_id == "group-retreat-fight")
    assert encounter.status == "진행중"
    assert encounter.participant_ids == ["npc", "ally"]
    assert encounter.turn_order == ["npc", "ally"]
    assert encounter.current_actor_id == "npc"
    assert "player" not in encounter.ap_remaining
    assert encounter.side_by_participant == {"ally": "player-side", "npc": "opposing-side"}
    assert all("player" not in group.participant_ids for group in encounter.combat_groups)
    assert len(result.player_travels) == 1
    assert result.player_travels[0].destination_location_id == "gate"
    assert not [event for event in result.events if event.event_type == "전투 결과" and event.cause == "플레이어가 후퇴해 전투 종료"]


def test_player_retreat_leaves_other_factions_fighting_in_multi_faction_encounter(monkeypatch):
    import app.services.player_combat_actions as combat_module
    from app.services.combat import start_combat_encounter

    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: 0)
    state = _retreat_session().snapshot().model_copy(update={"combat_encounters": []})
    rival = fighter("rival", "다른 세력의 무인").model_copy(update={"max_hp": 100})
    state = state.model_copy(update={"npcs": [*state.npcs, rival]})
    state = start_combat_encounter(
        state,
        encounter_id="multi-faction-retreat-fight",
        participant_ids=["player", "npc", "rival"],
        turn_order=["player", "npc", "rival"],
        side_by_participant={
            "player": "player-side",
            "npc": "faction-a",
            "rival": "faction-b",
        },
        location_id="yard",
        occurred_at="서기 900년 1월 2일 축시",
        current_shijin=7,
    )
    session = GameSession(state)

    result = PlayerCombatActions(session).retreat(
        encounter_id="multi-faction-retreat-fight",
        destination_location_id="gate",
        expected_world_tick=7,
    )

    encounter = next(
        item for item in result.combat_encounters
        if item.encounter_id == "multi-faction-retreat-fight"
    )
    assert encounter.status == "진행중"
    assert encounter.participant_ids == ["npc", "rival"]
    assert encounter.turn_order == ["npc", "rival"]
    assert encounter.current_actor_id == "npc"
    assert encounter.side_by_participant == {"npc": "faction-a", "rival": "faction-b"}
    assert encounter.winner_id is None
    assert encounter.winner_side_id is None
    assert len(result.player_travels) == 1
    assert not [
        event for event in result.events
        if event.event_type == "전투 결과"
        and event.cause == "플레이어가 후퇴해 전투 종료"
    ]
