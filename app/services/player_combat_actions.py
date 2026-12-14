"""Player-bound combat actions over a trusted GameSession.

Combat setup and attack resolution remain server-authoritative. Player requests
never supply dice, NPC decisions, event IDs, or timestamps.
"""
import secrets
from decimal import Decimal, ROUND_CEILING
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord, GameState, PendingCombatAttackRecord
from app.rules.calculations import (
    calculate_evasion_threshold, calculate_defensive_technique_threshold,
    is_evasion_success, is_hit,
)
from app.services.combat import (
    _movement_mastery,
    _side_for,
    _characters,
    _incapacitated_character_ids,
    _next_turn,
    _advance_combat_round_statuses,
    activate_active_defense,
    activate_passive_defense,
    resolve_attack_action,
    attempt_status_recovery,
    start_combat_encounter,
)
from app.services.encumbrance import calculate_encumbrance
from app.rules.combat import (
    calculate_combat_hit_threshold,
    calculate_weapon_affinity_hit_threshold,
    resolve_weapon_affinity_grade,
    calculate_technique_mp_cost,
    spend_action_resources,
    validate_technique_ap_cost,
    calculate_retreat_success_chance,
)
from app.services.session import GameSession
from app.services.quest_evidence import attach_quest_evidence_context
from app.services.injury_adjudication import calculate_active_combat_stat_penalties, calculate_status_effects, apply_status_mp_cost
from app.services.character_development import apply_insight_xp
from app.services.character_progression import apply_martial_art_mastery_xp


def _record_npc_combat_growth(
    state: GameState,
    *,
    actor_id: str,
    encounter_id: str,
    martial_art_id: str,
    technique_id: str,
    action_id: str,
) -> GameState:
    """Accumulate one verified practice XP from an executed NPC combat action."""
    event_id = f"npc-combat-growth:{action_id}"
    if any(event.event_id == event_id for event in state.events):
        return state
    npc = next((item for item in state.npcs if item.character_id == actor_id), None)
    if npc is None:
        return state

    updated_npc = npc
    awarded = {}
    art = next(
        (item for item in updated_npc.martial_arts if item.martial_art_id == martial_art_id),
        None,
    )
    if art is not None:
        if (
            art.overall_mastery_stars is not None
            and art.overall_mastery_xp is not None
            and art.overall_mastery_stars < 10
        ):
            updated_npc = apply_martial_art_mastery_xp(
                updated_npc, martial_art_id=martial_art_id, gained_xp=1,
            )
            awarded["overall_mastery_xp"] = 1
        technique = next(
            (item for item in art.techniques if item.technique_id == technique_id),
            None,
        )
        if (
            technique is not None
            and technique.mastery_stars is not None
            and technique.mastery_xp is not None
            and technique.mastery_stars < 10
        ):
            updated_npc = apply_martial_art_mastery_xp(
                updated_npc, martial_art_id=martial_art_id,
                technique_id=technique_id, gained_xp=1,
            )
            awarded["technique_mastery_xp"] = 1

    if updated_npc.insights.get("combat_practice", 1) < 100:
        updated_npc = apply_insight_xp(
            updated_npc, area="combat_practice", gained_xp=1,
        )
        awarded["combat_practice_insight_xp"] = 1
    if not awarded:
        return state

    encounter = next(
        (item for item in state.combat_encounters if item.encounter_id == encounter_id),
        None,
    )
    event = EventRecord(
        event_id=event_id,
        occurred_at=format_world_datetime(state.world_tick_shijin),
        location=encounter.location_id if encounter is not None else None,
        cause=f"{npc.name}의 실전 경험 축적",
        related_entities=[actor_id, martial_art_id, technique_id, action_id],
        event_type="NPC 성장",
        conditions={
            "combat_action_id": action_id,
            "encounter_id": encounter_id,
            "martial_art_id": martial_art_id,
            "technique_id": technique_id,
            "awarded_xp": awarded,
        },
        result="실전 경험 축적",
    )
    return GameState.model_validate({
        **state.model_dump(),
        "npcs": [
            updated_npc.model_dump() if item.character_id == actor_id else item.model_dump()
            for item in state.npcs
        ],
        "events": [*state.events, event.model_dump()],
    })


class PlayerCombatActions:
    """Expose combat setup only when the active player is a participant."""

    def __init__(self, session: GameSession) -> None:
        if not isinstance(session, GameSession):
            raise TypeError("session must be a trusted GameSession")
        self._session = session

    def start_encounter(
        self,
        *,
        encounter_id: str,
        participant_ids: list[str],
        turn_order: list[str] | None = None,
        initiative_rolls: dict[str, int] | None = None,
        side_by_participant: dict[str, str] | None = None,
        location_id: str,
        occurred_at: str,
        quest_id: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            if state.player.character_id not in participant_ids:
                raise ValueError("the active player must participate in the encounter")
            effective_sides = side_by_participant
            if effective_sides is None and len(participant_ids) > 2:
                effective_sides = {
                    character_id: ("player" if character_id == state.player.character_id else "opponents")
                    for character_id in participant_ids
                }
            updated = start_combat_encounter(
                state,
                encounter_id=encounter_id,
                participant_ids=participant_ids,
                turn_order=turn_order,
                initiative_rolls=initiative_rolls,
                side_by_participant=effective_sides,
                location_id=location_id,
                occurred_at=occurred_at,
                current_shijin=state.world_tick_shijin,
            )
            event_id = f"{encounter_id}:start"
            return attach_quest_evidence_context(updated, event_ids=[event_id], quest_id=quest_id, actor_id=state.player.character_id) if quest_id else updated

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )


    def activate_defense(
        self,
        *,
        encounter_id: str,
        martial_art_id: str,
        technique_id: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Activate the player's explicitly selected, data-defined active defense."""
        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            token = str(uuid4())
            return activate_active_defense(
                state,
                encounter_id=encounter_id,
                character_id=state.player.character_id,
                martial_art_id=martial_art_id,
                technique_id=technique_id,
                event_id=f"player-defense-event:{token}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def activate_passive_defense(
        self,
        *,
        encounter_id: str,
        martial_art_id: str,
        technique_id: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Activate the player's explicitly selected manual guard."""
        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            token = str(uuid4())
            return activate_passive_defense(
                state,
                encounter_id=encounter_id,
                character_id=state.player.character_id,
                martial_art_id=martial_art_id,
                technique_id=technique_id,
                event_id=f"player-passive-defense-event:{token}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def attack(
        self,
        *,
        encounter_id: str,
        target_id: str,
        martial_art_id: str,
        technique_id: str,
        quest_id: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Resolve one player attack with server rolls and an NPC evasion response.

        NPCs with a known movement art and at least one AP attempt an evasion
        when an incoming player attack hits. A miss never consumes NPC AP.
        This is a first-pass defensive reaction, not a full tactical AI.
        """
        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            player = state.player
            encounter = next(
                (item for item in state.combat_encounters if item.encounter_id == encounter_id),
                None,
            )
            if encounter is None or encounter.status != "진행중":
                raise ValueError("active combat encounter not found")
            if encounter.current_actor_id != player.character_id:
                raise ValueError("it is not the player's turn")
            if target_id not in encounter.participant_ids or target_id == player.character_id:
                raise ValueError("target must be the other combat participant")
            if _side_for(encounter, target_id) == _side_for(encounter, player.character_id):
                raise ValueError("player may attack only an opposing combatant")
            target = next((npc for npc in state.npcs if npc.character_id == target_id), None)
            if target is None:
                raise ValueError("player combat actions may target only an NPC")
            art = next((item for item in player.martial_arts if item.martial_art_id == martial_art_id), None)
            if art is None:
                raise ValueError("player does not know the selected martial art")
            technique = next((item for item in art.techniques if item.technique_id == technique_id), None)
            if technique is None or technique.kind not in ("공격", "공격 초식"):
                raise ValueError("selected technique is not an attack technique")
            if any(value is None for value in (
                art.martial_realm_stars, art.overall_mastery_stars,
                technique.mastery_stars, technique.ap_cost,
                technique.mp_cost, technique.base_damage,
            )):
                raise ValueError("technique or martial-art combat data is incomplete")

            player_load = calculate_encumbrance(player, state.items)
            target_load = calculate_encumbrance(target, state.items)
            player_injury = calculate_active_combat_stat_penalties(player)
            target_injury = calculate_active_combat_stat_penalties(target)
            target_status_effects = calculate_status_effects(target)
            attacker_agi = max(1, player.core_stats["AGI"] - (player_load["agi_penalty"] or 0) - player_injury.get("AGI", 0))
            defender_agi = max(1, target.core_stats["AGI"] - (target_load["agi_penalty"] or 0) - target_injury.get("AGI", 0))
            attacker_sense = max(1, player.core_stats["SENSE"] - player_injury.get("SENSE", 0))
            defender_sense = max(1, target.core_stats["SENSE"] - target_injury.get("SENSE", 0))
            hit_threshold = calculate_combat_hit_threshold(
                attacker_agi, attacker_sense,
                art.overall_mastery_stars, art.overall_mastered,
                technique.mastery_stars, technique.mastered,
            )
            if technique.hit_modifier is not None:
                hit_threshold = max(1, min(99, hit_threshold - technique.hit_modifier))
            weapon_grade = resolve_weapon_affinity_grade(player, art, technique)
            if weapon_grade is not None:
                hit_threshold = calculate_weapon_affinity_hit_threshold(hit_threshold, weapon_grade)

            hit_roll = secrets.randbelow(100) + 1
            hit = is_hit(hit_roll, hit_threshold)
            movement_stars, movement_mastered = _movement_mastery(target)
            target_is_incapacitated = target_id in _incapacitated_character_ids(state)
            npc_evasion_selected = (
                not target_is_incapacitated
                and movement_stars > 0
                and encounter.ap_remaining[target_id] > target_status_effects["ap_cost_increase"]
            )
            evasion_roll = None
            critical_roll = None
            if hit and npc_evasion_selected:
                evasion_roll = secrets.randbelow(100) + 1
                evasion_threshold = calculate_evasion_threshold(
                    defender_agi,
                    defender_sense,
                    movement_stars,
                    movement_mastered,
                )
                if not is_evasion_success(evasion_roll, evasion_threshold):
                    critical_roll = secrets.randbelow(100) + 1
            elif hit:
                critical_roll = secrets.randbelow(100) + 1

            token = str(uuid4())
            event_id = f"player-combat-event:{token}"
            updated = resolve_attack_action(
                state,
                action_id=f"player-combat-action:{token}",
                encounter_id=encounter_id,
                actor_id=player.character_id,
                target_id=target_id,
                martial_art_id=martial_art_id,
                technique_id=technique_id,
                hit_roll=hit_roll,
                critical_roll=critical_roll,
                evasion_selected=npc_evasion_selected,
                evasion_roll=evasion_roll,
                event_id=event_id,
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
                injury_roll=secrets.SystemRandom().randint(1, 100) if hit else None,
                body_part_roll=secrets.SystemRandom().randint(1, 100) if hit else None,
            )
            return attach_quest_evidence_context(updated, event_ids=[event_id], quest_id=quest_id, actor_id=player.character_id) if quest_id else updated

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )


    def retreat(
        self,
        *,
        encounter_id: str,
        destination_location_id: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Attempt a player retreat; remaining opposing factions keep fighting when present."""
        if not isinstance(destination_location_id, str) or not destination_location_id.strip():
            raise ValueError("retreat destination location ID is required")

        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            player = state.player
            encounter = next(
                (item for item in state.combat_encounters if item.encounter_id == encounter_id),
                None,
            )
            if encounter is None or encounter.status != "진행중":
                raise ValueError("active combat encounter not found")
            if encounter.current_actor_id != player.character_id:
                raise ValueError("it is not the player's turn")
            if encounter.pending_attack is not None:
                raise ValueError("resolve the pending incoming attack before retreating")
            origin = (
                player.location if isinstance(player.location, str)
                else player.location.get("location_id") or player.location.get("place")
                if isinstance(player.location, dict) else None
            )
            if not isinstance(origin, str) or not origin:
                raise ValueError("player current location is not resolved")
            if origin != encounter.location_id:
                raise ValueError("player must retreat from the active encounter location")
            if destination_location_id == origin:
                raise ValueError("retreat destination must differ from the current location")

            side_ids = (
                set(encounter.side_by_participant.values())
                if encounter.side_by_participant
                else set(encounter.participant_ids)
            )
            if len(side_ids) < 2:
                raise ValueError("retreat resolution requires at least two opposing sides")
            player_side = _side_for(encounter, player.character_id)
            opposing_sides = side_ids - {player_side}

            characters = {item.character_id: item for item in _characters(state)}
            incapacitated = _incapacitated_character_ids(state)
            opponents = [
                characters[character_id]
                for character_id in encounter.participant_ids
                if _side_for(encounter, character_id) in opposing_sides
                and character_id in characters
                and (characters[character_id].hp is None or characters[character_id].hp > 0)
                and character_id not in incapacitated
            ]
            if not opponents:
                raise ValueError("no active opposing combatant can pursue the retreat")
            player_load = calculate_encumbrance(player, state.items)
            if (
                player_load.get("status") != "확정"
                or player_load.get("movement_speed_multiplier") is None
                or player_load.get("agi_penalty") is None
            ):
                raise ValueError("player movement and carried weight must be resolved before retreat")
            multiplier = Decimal(str(player_load["movement_speed_multiplier"]))
            if not multiplier.is_finite() or multiplier <= 0:
                raise ValueError("player movement speed multiplier is invalid")

            from app.services.npc_autonomy import _shortest_route_path

            adjusted_routes = []
            for route in state.travel_routes:
                adjusted_segments = [
                    segment.model_copy(update={
                        "travel_time_shijin": max(
                            1,
                            int((
                                Decimal(segment.travel_time_shijin) / multiplier
                            ).to_integral_value(rounding=ROUND_CEILING)),
                        )
                    })
                    for segment in route.segments
                ]
                adjusted_routes.append(route.model_copy(update={"segments": adjusted_segments}))
            adjacency = {}
            for route in adjusted_routes:
                adjacency.setdefault(route.origin_location_id, []).append(route)
            for routes in adjacency.values():
                routes.sort(key=lambda item: item.route_id)
            route_ids = _shortest_route_path(adjacency, origin, destination_location_id)
            if not route_ids:
                raise ValueError("no canonical retreat route connects the requested destination")
            route_map = {route.route_id: route for route in adjusted_routes}
            selected_routes = [route_map[route_id] for route_id in route_ids]
            segments = [segment for route in selected_routes for segment in route.segments]
            route_time = sum(segment.travel_time_shijin for segment in segments)
            route_distance = sum(
                (segment.distance_li for segment in segments),
                Decimal("0"),
            )

            player_injury = calculate_active_combat_stat_penalties(player)
            actor_agility = max(
                1,
                player.core_stats["AGI"] - player_load["agi_penalty"],
            )
            actor_stars, actor_mastered = _movement_mastery(player)
            pursuer_profiles = []
            for opponent in opponents:
                load = calculate_encumbrance(opponent, state.items)
                if load.get("status") != "확정" or load.get("agi_penalty") is None:
                    raise ValueError("pursuer movement ability is not resolved")
                injury = calculate_active_combat_stat_penalties(opponent)
                agility = max(
                    1,
                    opponent.core_stats["AGI"] - load["agi_penalty"],
                )
                injury_penalty = injury.get("AGI", 0)
                stars, mastered = _movement_mastery(opponent)
                chase_score = agility - injury_penalty + stars * 5 + (10 if mastered else 0)
                pursuer_profiles.append((chase_score, agility, stars, mastered, injury_penalty))
            _, pursuer_agility, pursuer_stars, pursuer_mastered, pursuer_injury_penalty = max(
                pursuer_profiles,
                key=lambda item: item[0],
            )
            chance = calculate_retreat_success_chance(
                actor_agility=actor_agility,
                pursuer_agility=pursuer_agility,
                actor_movement_mastery_stars=actor_stars,
                pursuer_movement_mastery_stars=pursuer_stars,
                actor_movement_mastered=actor_mastered,
                pursuer_movement_mastered=pursuer_mastered,
                actor_agility_injury_penalty=player_injury.get("AGI", 0),
                pursuer_agility_injury_penalty=pursuer_injury_penalty,
                route_travel_time_shijin=route_time,
                route_distance_li=route_distance,
                pursuer_count=len(opponents),
            )
            roll = secrets.randbelow(100) + 1
            succeeded = roll <= chance
            status_effects = calculate_status_effects(player)
            ap_cost = 1 + status_effects["ap_cost_increase"]
            if encounter.ap_remaining[player.character_id] < ap_cost:
                raise ValueError("insufficient AP for retreat after status effects")
            ap_remaining = dict(encounter.ap_remaining)
            ap_remaining[player.character_id] -= ap_cost
            token = str(uuid4())
            occurred_at = format_world_datetime(state.world_tick_shijin)
            retreat_event = EventRecord(
                event_id=f"player-retreat:{token}",
                occurred_at=occurred_at,
                location=origin,
                cause=f"{player.name}의 전투 후퇴 시도",
                related_entities=[
                    encounter_id, player.character_id, destination_location_id,
                    *[item.character_id for item in opponents], *route_ids,
                ],
                actor_id=player.character_id,
                event_type="전투 행동",
                conditions={
                    "action": "후퇴",
                    "ap_spent": ap_cost,
                    "d100_roll": roll,
                    "success_chance_percent": chance,
                    "route_ids": list(route_ids),
                    "route_travel_time_shijin": route_time,
                    "route_distance_li": str(route_distance),
                    "actor_agility": actor_agility,
                    "pursuer_agility": pursuer_agility,
                    "actor_movement_mastery_stars": actor_stars,
                    "pursuer_movement_mastery_stars": pursuer_stars,
                    "actor_agility_injury_penalty": player_injury.get("AGI", 0),
                    "pursuer_agility_injury_penalty": pursuer_injury_penalty,
                    "pursuer_count": len(opponents),
                },
                result="후퇴 성공" if succeeded else "후퇴 실패",
            )
            events = [*state.events, retreat_event]
            if succeeded:
                rotated_order = (
                    encounter.turn_order[encounter.turn_order.index(player.character_id) + 1:]
                    + encounter.turn_order[:encounter.turn_order.index(player.character_id)]
                )
                remaining_order = [item for item in rotated_order if item != player.character_id]
                remaining_ids = [
                    item for item in encounter.participant_ids
                    if item != player.character_id
                ]
                living_ids = {
                    item.character_id for item in characters.values()
                    if item.hp is None or item.hp > 0
                }
                remaining_active_ids = [
                    item for item in remaining_ids
                    if item in living_ids and item not in incapacitated
                ]
                remaining_sides = {
                    _side_for(encounter, item) for item in remaining_active_ids
                }
                if len(remaining_sides) >= 2:
                    remaining_groups = []
                    for group in encounter.combat_groups:
                        group_members = [
                            item for item in group.participant_ids
                            if item != player.character_id
                        ]
                        if group_members:
                            remaining_groups.append(group.model_copy(update={
                                "participant_ids": group_members,
                                "handling": "개별" if len(group_members) == 1 else group.handling,
                            }))
                    next_encounter = encounter.model_copy(update={
                        "participant_ids": remaining_ids,
                        "turn_order": remaining_order,
                        "ap_per_round": {
                            item: encounter.ap_per_round[item] for item in remaining_ids
                        },
                        "ap_remaining": {
                            item: encounter.ap_remaining[item] for item in remaining_ids
                        },
                        "current_actor_id": None,
                        "winner_id": None,
                        "winner_side_id": None,
                        "side_by_participant": {
                            item: side for item, side in encounter.side_by_participant.items()
                            if item != player.character_id
                        },
                        "combat_groups": remaining_groups,
                        "active_defenses": {
                            item: value for item, value in encounter.active_defenses.items()
                            if item != player.character_id
                        },
                        "passive_defenses": {
                            item: value for item, value in encounter.passive_defenses.items()
                            if item != player.character_id
                        },
                        "pending_attack": None,
                    })
                    next_round, next_actor, next_ap = _next_turn(
                        next_encounter,
                        dict(next_encounter.ap_remaining),
                        living_ids,
                        incapacitated,
                    )
                    updated_encounter = next_encounter.model_copy(update={
                        "round_number": next_round,
                        "current_actor_id": next_actor,
                        "ap_remaining": next_ap,
                    })
                    updated = GameState.model_validate({
                        **state.model_dump(),
                        "combat_encounters": [
                            updated_encounter if item.encounter_id == encounter_id else item
                            for item in state.combat_encounters
                        ],
                        "events": [event.model_dump() for event in events],
                    })
                    updated = _advance_combat_round_statuses(
                        updated,
                        previous_encounter=encounter,
                        updated_encounter=updated_encounter,
                        occurred_at=occurred_at,
                    )
                else:
                    if not remaining_sides:
                        raise ValueError("no active combatant remains after retreat")
                    winner_side_id = next(iter(remaining_sides))
                    winner_id = min(
                        (
                            item for item in remaining_active_ids
                            if _side_for(encounter, item) == winner_side_id
                        ),
                        key=lambda item: encounter.turn_order.index(item),
                    )
                    ended_encounter = encounter.model_copy(update={
                        "ap_remaining": ap_remaining,
                        "current_actor_id": None,
                        "status": "종료",
                        "winner_id": winner_id,
                        "winner_side_id": winner_side_id,
                        "active_defenses": {},
                        "passive_defenses": {},
                        "pending_attack": None,
                    })
                    outcome_event = EventRecord(
                        event_id=f"player-retreat-result:{token}",
                        occurred_at=occurred_at,
                        location=origin,
                        cause="플레이어가 후퇴해 전투 종료",
                        related_entities=[encounter_id, player.character_id, winner_id],
                        event_type="전투 결과",
                        conditions={
                            "retreated_character_id": player.character_id,
                            "winner_side_id": winner_side_id,
                            "route_ids": list(route_ids),
                        },
                        result="후퇴한 측의 패배",
                    )
                    updated = GameState.model_validate({
                        **state.model_dump(),
                        "combat_encounters": [
                            ended_encounter if item.encounter_id == encounter_id else item
                            for item in state.combat_encounters
                        ],
                        "events": [*events, outcome_event.model_dump()],
                    })
                from app.services.player_travel_actions import PlayerTravelActions

                travel_session = GameSession(updated)
                PlayerTravelActions(travel_session).start_travel(
                    destination_location_id,
                    expected_world_tick=state.world_tick_shijin,
                )
                return travel_session.snapshot()

            updated_encounter = encounter.model_copy(update={"ap_remaining": ap_remaining})
            if ap_remaining[player.character_id] == 0:
                living_ids = {
                    item.character_id for item in characters.values()
                    if item.hp is None or item.hp > 0
                }
                next_round, next_actor, ap_remaining = _next_turn(
                    encounter,
                    ap_remaining,
                    living_ids,
                    incapacitated,
                )
                updated_encounter = updated_encounter.model_copy(update={
                    "ap_remaining": ap_remaining,
                    "round_number": next_round,
                    "current_actor_id": next_actor,
                })
            updated = GameState.model_validate({
                **state.model_dump(),
                "combat_encounters": [
                    updated_encounter if item.encounter_id == encounter_id else item
                    for item in state.combat_encounters
                ],
                "events": [event.model_dump() for event in events],
            })
            return _advance_combat_round_statuses(
                updated,
                previous_encounter=encounter,
                updated_encounter=updated_encounter,
                occurred_at=occurred_at,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def take_npc_turn(self, *, encounter_id: str, expected_world_tick: int | None = None) -> GameState:
        """Run one autonomous NPC turn against a living opposing participant.

        When the player is a participant, incoming attacks still pause for an
        explicit response. NPC-only encounters use the same attack, evasion,
        damage, status, and injury path without requiring the player to join.
        Tactical groups share initiative only; every member retains an individual ledger.
        """
        def transition(state: GameState) -> GameState:
            player_id = state.player.character_id if state.player is not None else None
            encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
            if encounter is None or encounter.status != "진행중":
                raise ValueError("active combat encounter not found")
            if player_id is not None and player_id in encounter.participant_ids and any(
                item.status == "이동중" for item in state.player_travels
            ):
                raise ValueError("player cannot start combat while traveling")
            if encounter.pending_attack is not None:
                raise ValueError("an incoming attack is already awaiting the player's response")
            actor_id = encounter.current_actor_id
            if player_id is not None and actor_id == player_id:
                raise ValueError("it is the player's turn")

            group = next((item for item in encounter.combat_groups if actor_id in item.participant_ids), None)
            group_actor_ids = (
                set(group.participant_ids)
                if group is not None and group.handling == "집단"
                else {actor_id}
            )
            working_state = state
            processed_any = False

            while True:
                current_encounter = next(
                    item for item in working_state.combat_encounters
                    if item.encounter_id == encounter_id
                )
                if current_encounter.status != "진행중":
                    return working_state
                if current_encounter.pending_attack is not None:
                    return working_state
                current_actor_id = current_encounter.current_actor_id
                if current_actor_id not in group_actor_ids:
                    return working_state
                npc = next((item for item in working_state.npcs if item.character_id == current_actor_id), None)
                if npc is None:
                    if processed_any:
                        return working_state
                    raise ValueError("current combat actor must be an NPC")
                npc_side = current_encounter.side_by_participant.get(npc.character_id, npc.character_id)
                same_side_ids = [
                    participant_id for participant_id in current_encounter.participant_ids
                    if current_encounter.side_by_participant.get(participant_id, participant_id) == npc_side
                ]
                same_side_characters = {
                    character.character_id: character
                    for character in (
                        ([working_state.player] if working_state.player is not None else [])
                        + working_state.npcs
                    )
                }
                # A surviving NPC may withdraw when it is the only capable
                # fighter left on its side, even if defeated allies remain in
                # the encounter roster. Unknown HP is treated as still capable.
                same_side_active_ids = [
                    participant_id for participant_id in same_side_ids
                    if participant_id in same_side_characters
                    and (
                        same_side_characters[participant_id].hp is None
                        or same_side_characters[participant_id].hp > 0
                    )
                    and not any(
                        (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
                        and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
                        for injury in same_side_characters[participant_id].injuries
                    )
                ]
                retreat_routes = [
                    route for route in working_state.travel_routes
                    if route.origin_location_id == (
                        npc.location if isinstance(npc.location, str)
                        else npc.location.get("location_id") if isinstance(npc.location, dict)
                        else None
                    )
                ]
                already_traveling = any(
                    travel.npc_id == npc.character_id and travel.status == "이동중"
                    for travel in working_state.npc_travels
                )
                if (
                    len(same_side_active_ids) == 1
                    and same_side_active_ids[0] == npc.character_id
                    and not already_traveling
                    and isinstance(npc.hp, int) and not isinstance(npc.hp, bool)
                    and isinstance(npc.max_hp, int) and not isinstance(npc.max_hp, bool)
                    and npc.max_hp > 0 and npc.hp > 0
                    and npc.hp * 5 <= npc.max_hp
                    and not any(
                        (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
                        and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
                        for injury in npc.injuries
                    )
                    and retreat_routes
                ):
                    from app.services.npc_autonomy import start_npc_travel

                    opposing_ids = [
                        participant_id for participant_id in current_encounter.participant_ids
                        if current_encounter.side_by_participant.get(participant_id, participant_id) != npc_side
                        and participant_id in {
                            character.character_id
                            for character in ([working_state.player] if working_state.player is not None else []) + working_state.npcs
                        }
                    ]
                    opposing_characters = {
                        character.character_id: character
                        for character in ([working_state.player] if working_state.player is not None else []) + working_state.npcs
                    }
                    living_opponents = [
                        participant_id for participant_id in opposing_ids
                        if opposing_characters[participant_id].hp is not None
                        and opposing_characters[participant_id].hp > 0
                        and not any(
                            (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
                            and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
                            for injury in opposing_characters[participant_id].injuries
                        )
                    ]
                    if living_opponents:
                        route = min(
                            retreat_routes,
                            key=lambda item: (item.total_travel_time_shijin, item.route_id),
                        )
                        winner_id = next(
                            participant_id for participant_id in current_encounter.turn_order
                            if participant_id in living_opponents
                        )
                        winner_side_id = current_encounter.side_by_participant.get(winner_id, winner_id)
                        ended_encounter = current_encounter.model_copy(update={
                            "status": "종료",
                            "winner_id": winner_id,
                            "winner_side_id": winner_side_id,
                            "current_actor_id": None,
                            "pending_attack": None,
                        })
                        event = EventRecord(
                            event_id=f"npc-retreat:{encounter_id}:{npc.character_id}:{expected_world_tick if expected_world_tick is not None else working_state.world_tick_shijin}",
                            occurred_at=format_world_datetime(working_state.world_tick_shijin),
                            location=route.origin_location_id,
                            cause=f"{npc.name}이 열세를 판단하고 전투에서 이탈",
                            related_entities=[encounter_id, npc.character_id, winner_id, route.route_id],
                            actor_id=npc.character_id,
                            event_type="전투 결과",
                            conditions={
                                "result": "도주",
                                "hp": npc.hp,
                                "max_hp": npc.max_hp,
                                "retreat_threshold_percent": 20,
                                "route_id": route.route_id,
                                "destination_location_id": route.destination_location_id,
                            },
                            result="도주",
                        )
                        encounters = [
                            ended_encounter if item.encounter_id == encounter_id else item
                            for item in working_state.combat_encounters
                        ]
                        working_state = GameState.model_validate({
                            **working_state.model_dump(),
                            "combat_encounters": [item.model_dump() for item in encounters],
                            "events": [*working_state.events, event],
                        })
                        return start_npc_travel(
                            working_state,
                            npc_id=npc.character_id,
                            route_id=route.route_id,
                            travel_id=f"npc-retreat-travel:{encounter_id}:{npc.character_id}",
                            event_id=f"npc-retreat-travel-start:{encounter_id}:{npc.character_id}",
                            occurred_at=format_world_datetime(working_state.world_tick_shijin),
                            started_at_shijin=working_state.world_tick_shijin,
                        )
                current_characters = {
                    character.character_id: character
                    for character in ([working_state.player] if working_state.player is not None else []) + working_state.npcs
                }
                living_opponents = [
                    participant_id
                    for participant_id in current_encounter.turn_order
                    if participant_id in current_encounter.participant_ids
                    and current_encounter.side_by_participant.get(participant_id, participant_id)
                    != current_encounter.side_by_participant.get(current_actor_id, current_actor_id)
                    and participant_id in current_characters
                    and current_characters[participant_id].hp is not None
                    and current_characters[participant_id].hp > 0
                    and not any(
                        (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
                        and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
                        for injury in current_characters[participant_id].injuries
                    )
                ]
                if not living_opponents:
                    return working_state
                # Preserve the player's explicit-response flow. In NPC-only
                # encounters, focus the weakest living opponent; ties are stable
                # by character ID so world simulation is reproducible.
                target_id = (
                    player_id
                    if player_id in living_opponents
                    else min(
                        living_opponents,
                        key=lambda participant_id: (
                            current_characters[participant_id].hp,
                            participant_id,
                        ),
                    )
                )
                target_character = current_characters[target_id]
                candidates = []
                for art_index, art in enumerate(npc.martial_arts):
                    if art.martial_realm_stars is None or art.overall_mastery_stars is None:
                        continue
                    for technique_index, technique in enumerate(art.techniques):
                        if technique.kind not in ("공격", "공격 초식"):
                            continue
                        if any(value is None for value in (
                            technique.mastery_stars, technique.ap_cost,
                            technique.mp_cost, technique.base_damage,
                        )):
                            continue
                        try:
                            status_effects = calculate_status_effects(npc)
                            ap_cost = validate_technique_ap_cost(technique.ap_cost) + status_effects["ap_cost_increase"]
                            mp_cost = apply_status_mp_cost(
                                npc,
                                calculate_technique_mp_cost(
                                    technique.mp_cost, art.overall_mastery_stars, art.overall_mastered
                                ),
                            )
                            spend_action_resources(
                                current_ap=current_encounter.ap_remaining[current_actor_id],
                                current_mp=npc.mp, ap_cost=ap_cost, mp_cost=mp_cost,
                            )
                        except ValueError:
                            continue
                        candidates.append((technique.base_damage, -art_index, -technique_index, art, technique))
                if not candidates:
                    raise ValueError("NPC has no affordable attack technique with complete combat data")
                _, _, _, art, technique = max(candidates, key=lambda item: item[:3])
                load = calculate_encumbrance(npc, working_state.items)
                npc_injury = calculate_active_combat_stat_penalties(npc)
                attacker_agi = max(1, npc.core_stats["AGI"] - (load["agi_penalty"] or 0) - npc_injury.get("AGI", 0))
                attacker_sense = max(1, npc.core_stats["SENSE"] - npc_injury.get("SENSE", 0))
                threshold = calculate_combat_hit_threshold(
                    attacker_agi, attacker_sense,
                    art.overall_mastery_stars, art.overall_mastered,
                    technique.mastery_stars, technique.mastered,
                )
                if technique.hit_modifier is not None:
                    threshold = max(1, min(99, threshold - technique.hit_modifier))
                weapon_grade = resolve_weapon_affinity_grade(npc, art, technique)
                if weapon_grade is not None:
                    threshold = calculate_weapon_affinity_hit_threshold(threshold, weapon_grade)
                hit_roll = secrets.randbelow(100) + 1
                token = str(uuid4())
                action_id, event_id = f"npc-combat-action:{token}", f"npc-combat-event:{token}"
                if not is_hit(hit_roll, threshold):
                    working_state = resolve_attack_action(
                        working_state, action_id=action_id, encounter_id=encounter_id,
                        actor_id=current_actor_id, target_id=target_id,
                        martial_art_id=art.martial_art_id, technique_id=technique.technique_id,
                        hit_roll=hit_roll, critical_roll=None, evasion_selected=False,
                        evasion_roll=None, event_id=event_id,
                        occurred_at=format_world_datetime(working_state.world_tick_shijin),
                        current_shijin=working_state.world_tick_shijin,
                    )
                    working_state = _record_npc_combat_growth(
                        working_state, actor_id=current_actor_id, encounter_id=encounter_id,
                        martial_art_id=art.martial_art_id,
                        technique_id=technique.technique_id, action_id=action_id,
                    )
                    processed_any = True
                    continue

                if target_id == player_id:
                    pending = PendingCombatAttackRecord(
                        action_id=action_id, actor_id=current_actor_id,
                        target_id=target_id,
                        martial_art_id=art.martial_art_id, technique_id=technique.technique_id,
                        hit_roll=hit_roll, occurred_at_shijin=working_state.world_tick_shijin,
                        event_id=event_id,
                    )
                    updated_encounter = current_encounter.model_copy(update={"pending_attack": pending})
                    return GameState.model_validate({
                        **working_state.model_dump(),
                        "combat_encounters": [
                            updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump()
                            for item in working_state.combat_encounters
                        ],
                    })

                target_status = calculate_status_effects(target_character)
                target_movement_stars, target_movement_mastered = _movement_mastery(target_character)
                npc_evasion_selected = (
                    target_movement_stars > 0
                    and current_encounter.ap_remaining[target_id] > target_status["ap_cost_increase"]
                )
                npc_evasion_roll = None
                npc_critical_roll = None
                if npc_evasion_selected:
                    target_load = calculate_encumbrance(target_character, working_state.items)
                    target_injury = calculate_active_combat_stat_penalties(target_character)
                    target_agi = max(1, target_character.core_stats["AGI"] - (target_load["agi_penalty"] or 0) - target_injury.get("AGI", 0))
                    target_sense = max(1, target_character.core_stats["SENSE"] - target_injury.get("SENSE", 0))
                    npc_evasion_roll = secrets.randbelow(100) + 1
                    npc_evasion_threshold = calculate_evasion_threshold(
                        target_agi, target_sense, target_movement_stars, target_movement_mastered,
                    )
                    if not is_evasion_success(npc_evasion_roll, npc_evasion_threshold):
                        npc_critical_roll = secrets.randbelow(100) + 1
                else:
                    npc_critical_roll = secrets.randbelow(100) + 1

                working_state = resolve_attack_action(
                    working_state, action_id=action_id, encounter_id=encounter_id,
                    actor_id=current_actor_id, target_id=target_id,
                    martial_art_id=art.martial_art_id, technique_id=technique.technique_id,
                    hit_roll=hit_roll, critical_roll=npc_critical_roll,
                    evasion_selected=npc_evasion_selected,
                    evasion_roll=npc_evasion_roll, event_id=event_id,
                    occurred_at=format_world_datetime(working_state.world_tick_shijin),
                    current_shijin=working_state.world_tick_shijin,
                    injury_roll=secrets.SystemRandom().randint(1, 100),
                    body_part_roll=secrets.SystemRandom().randint(1, 100),
                )
                working_state = _record_npc_combat_growth(
                    working_state, actor_id=current_actor_id, encounter_id=encounter_id,
                    martial_art_id=art.martial_art_id,
                    technique_id=technique.technique_id, action_id=action_id,
                )
                processed_any = True
                continue

        return self._session.apply(transition, expected_world_tick=expected_world_tick)

    def respond_to_npc_attack(
        self, *, encounter_id: str, response: str,
        martial_art_id: str | None = None, technique_id: str | None = None,
        counter_martial_art_id: str | None = None, counter_technique_id: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Resolve an incoming NPC hit with evade, stand, block, or parry."""
        if response not in ("evade", "stand", "block", "parry"):
            raise ValueError("response must be evade, stand, block, or parry")
        if (counter_martial_art_id is None) != (counter_technique_id is None):
            raise ValueError("special counter requires both martial-art and technique IDs")

        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
            if encounter is None or encounter.status != "진행중" or encounter.pending_attack is None:
                raise ValueError("no incoming NPC attack is awaiting a response")
            pending = encounter.pending_attack
            if pending.target_id != state.player.character_id or pending.actor_id != encounter.current_actor_id:
                raise ValueError("pending attack is not directed at the active player")
            npc = next((item for item in state.npcs if item.character_id == pending.actor_id), None)
            art = next((item for item in npc.martial_arts if item.martial_art_id == pending.martial_art_id), None) if npc else None
            technique = next((item for item in art.techniques if item.technique_id == pending.technique_id), None) if art else None
            if npc is None or art is None or technique is None:
                raise ValueError("pending NPC attack technique is no longer available")

            selected_evasion = response == "evade"
            defense_type = "막기" if response == "block" else "흘리기" if response == "parry" else None
            defense_roll = defense_succeeded = None
            defense_art_id = defense_technique_id = None
            evasion_roll = critical_roll = None
            player = state.player
            updated_player = player
            ap_remaining = dict(encounter.ap_remaining)

            if selected_evasion:
                stars, mastered = _movement_mastery(player)
                if stars <= 0:
                    raise ValueError("evasion requires a known movement martial art")
                player_status_effects = calculate_status_effects(player)
                if ap_remaining[player.character_id] <= player_status_effects["ap_cost_increase"]:
                    raise ValueError("insufficient AP to evade after status effects")
                load = calculate_encumbrance(player, state.items)
                player_injury = calculate_active_combat_stat_penalties(player)
                agi = max(1, player.core_stats["AGI"] - (load["agi_penalty"] or 0) - player_injury.get("AGI", 0))
                sense = max(1, player.core_stats["SENSE"] - player_injury.get("SENSE", 0))
                evasion_roll = secrets.randbelow(100) + 1
                threshold = calculate_evasion_threshold(agi, sense, stars, mastered)
                if not is_evasion_success(evasion_roll, threshold):
                    critical_roll = secrets.randbelow(100) + 1
            elif defense_type is not None:
                if not martial_art_id or not technique_id:
                    raise ValueError("block/parry requires martial_art_id and technique_id")
                defense_art = next((item for item in player.martial_arts if item.martial_art_id == martial_art_id), None)
                defense_technique = next((item for item in defense_art.techniques if item.technique_id == technique_id), None) if defense_art else None
                if defense_art is None or defense_technique is None or defense_technique.kind != defense_type:
                    raise ValueError(f"{defense_type} requires a known matching defensive technique")
                if (
                    defense_art.grade is None
                    or defense_art.overall_mastery_stars is None
                    or defense_technique.mastery_stars is None
                    or defense_technique.mp_cost is None
                    or defense_technique.ap_cost not in (None, 1)
                ):
                    raise ValueError("block/parry requires complete martial-art grade, mastery, AP 1, and MP data")
                status_effects = calculate_status_effects(player)
                mp_cost = apply_status_mp_cost(
                    player,
                    calculate_technique_mp_cost(
                        defense_technique.mp_cost,
                        defense_art.overall_mastery_stars,
                        defense_art.overall_mastered,
                    ),
                )
                # The combat resolver charges the response AP exactly once;
                # this preflight only reserves the declared MP cost.
                remaining_ap, remaining_mp = spend_action_resources(
                    current_ap=ap_remaining[player.character_id],
                    current_mp=player.mp,
                    ap_cost=0,
                    mp_cost=mp_cost,
                )
                load = calculate_encumbrance(player, state.items)
                player_injury = calculate_active_combat_stat_penalties(player)
                agi = max(1, player.core_stats["AGI"] - (load["agi_penalty"] or 0) - player_injury.get("AGI", 0))
                sense = max(1, player.core_stats["SENSE"] - player_injury.get("SENSE", 0))
                defense_roll = secrets.randbelow(100) + 1
                threshold = calculate_defensive_technique_threshold(
                    agi, sense,
                    defense_art.overall_mastery_stars, defense_art.overall_mastered,
                    defense_technique.mastery_stars, defense_technique.mastered,
                )
                defense_succeeded = is_evasion_success(defense_roll, threshold)
                defense_art_id, defense_technique_id = martial_art_id, technique_id
                updated_player = player.model_copy(update={"mp": remaining_mp})
                ap_remaining[player.character_id] = remaining_ap
                critical_roll = secrets.randbelow(100) + 1
            else:
                critical_roll = secrets.randbelow(100) + 1

            cleared = encounter.model_copy(update={
                "pending_attack": None,
                "ap_remaining": ap_remaining,
            })
            ready = GameState.model_validate({
                **state.model_dump(),
                "player": updated_player.model_dump(),
                "combat_encounters": [
                    cleared.model_dump() if item.encounter_id == encounter_id else item.model_dump()
                    for item in state.combat_encounters
                ],
            })
            resolved = resolve_attack_action(
                ready, action_id=pending.action_id, encounter_id=encounter_id,
                actor_id=pending.actor_id, target_id=pending.target_id,
                martial_art_id=pending.martial_art_id, technique_id=pending.technique_id,
                hit_roll=pending.hit_roll, critical_roll=critical_roll,
                evasion_selected=selected_evasion, evasion_roll=evasion_roll,
                event_id=pending.event_id, occurred_at=format_world_datetime(pending.occurred_at_shijin),
                current_shijin=state.world_tick_shijin,
                injury_roll=secrets.SystemRandom().randint(1, 100),
                body_part_roll=secrets.SystemRandom().randint(1, 100),
                defense_type=defense_type, defense_roll=defense_roll,
                defense_succeeded=defense_succeeded,
                defense_martial_art_id=defense_art_id,
                defense_technique_id=defense_technique_id,
                attacker_action_already_committed=True,
            )
            resolved = _record_npc_combat_growth(
                resolved, actor_id=pending.actor_id, encounter_id=encounter_id,
                martial_art_id=pending.martial_art_id,
                technique_id=pending.technique_id, action_id=pending.action_id,
            )
            if (
                defense_type is None or defense_succeeded is not True
                or counter_martial_art_id is None or counter_technique_id is None
            ):
                return resolved

            post_encounter = next(
                item for item in resolved.combat_encounters if item.encounter_id == encounter_id
            )
            if post_encounter.status != "진행중":
                return resolved
            counter_player = resolved.player
            counter_target = next(
                (item for item in resolved.npcs if item.character_id == pending.actor_id), None
            )
            if (
                counter_player is None or counter_player.hp is None or counter_player.hp <= 0
                or counter_target is None or counter_target.hp is None or counter_target.hp <= 0
                or any(
                    (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
                    and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
                    for injury in counter_player.injuries
                )
            ):
                return resolved

            counter_art = next(
                (item for item in counter_player.martial_arts if item.martial_art_id == counter_martial_art_id),
                None,
            )
            counter_technique = next(
                (item for item in counter_art.techniques if item.technique_id == counter_technique_id),
                None,
            ) if counter_art else None
            if (
                counter_art is None or counter_technique is None
                or counter_technique.kind != "특수 반격"
                or any(value is None for value in (
                    counter_art.martial_realm_stars, counter_art.overall_mastery_stars,
                    counter_technique.mastery_stars, counter_technique.ap_cost,
                    counter_technique.mp_cost, counter_technique.base_damage,
                ))
                or counter_technique.ap_cost != 1
            ):
                raise ValueError("special counter requires a complete owned special-counter technique with AP 1 and MP data")

            counter_status = calculate_status_effects(counter_player)
            counter_mp_cost = apply_status_mp_cost(
                counter_player,
                calculate_technique_mp_cost(
                    counter_technique.mp_cost,
                    counter_art.overall_mastery_stars,
                    counter_art.overall_mastered,
                ),
            )
            try:
                spend_action_resources(
                    current_ap=post_encounter.ap_remaining[counter_player.character_id],
                    current_mp=counter_player.mp,
                    ap_cost=1 + counter_status["ap_cost_increase"],
                    mp_cost=counter_mp_cost,
                )
            except ValueError:
                # A counter that cannot be paid for is not attempted and costs nothing.
                return resolved

            next_actor_after_reaction = post_encounter.current_actor_id
            forced_successor = (
                next_actor_after_reaction
                if next_actor_after_reaction not in (None, counter_player.character_id)
                else None
            )
            active_defenses = {
                key: dict(value) for key, value in post_encounter.active_defenses.items()
                if key != counter_player.character_id
            }
            passive_defenses = {
                key: dict(value) for key, value in post_encounter.passive_defenses.items()
                if key != counter_player.character_id
            }
            reaction_encounter = post_encounter.model_copy(update={
                "current_actor_id": counter_player.character_id,
                "active_defenses": active_defenses,
                "passive_defenses": passive_defenses,
            })
            reaction_state = GameState.model_validate({
                **resolved.model_dump(),
                "combat_encounters": [
                    reaction_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump()
                    for item in resolved.combat_encounters
                ],
            })

            player_load = calculate_encumbrance(counter_player, reaction_state.items)
            player_injury = calculate_active_combat_stat_penalties(counter_player)
            counter_agi = max(1, counter_player.core_stats["AGI"] - (player_load["agi_penalty"] or 0) - player_injury.get("AGI", 0))
            counter_sense = max(1, counter_player.core_stats["SENSE"] - player_injury.get("SENSE", 0))
            counter_threshold = calculate_combat_hit_threshold(
                counter_agi, counter_sense,
                counter_art.overall_mastery_stars, counter_art.overall_mastered,
                counter_technique.mastery_stars, counter_technique.mastered,
            )
            if counter_technique.hit_modifier is not None:
                counter_threshold = max(1, min(99, counter_threshold - counter_technique.hit_modifier))
            counter_weapon_grade = resolve_weapon_affinity_grade(counter_player, counter_art, counter_technique)
            if counter_weapon_grade is not None:
                counter_threshold = calculate_weapon_affinity_hit_threshold(counter_threshold, counter_weapon_grade)
            counter_hit_roll = secrets.randbelow(100) + 1
            counter_hit = is_hit(counter_hit_roll, counter_threshold)
            target_status = calculate_status_effects(counter_target)
            target_load = calculate_encumbrance(counter_target, reaction_state.items)
            target_injury = calculate_active_combat_stat_penalties(counter_target)
            target_agi = max(1, counter_target.core_stats["AGI"] - (target_load["agi_penalty"] or 0) - target_injury.get("AGI", 0))
            target_sense = max(1, counter_target.core_stats["SENSE"] - target_injury.get("SENSE", 0))
            movement_stars, movement_mastered = _movement_mastery(counter_target)
            counter_target_is_incapacitated = (
                counter_target.character_id in _incapacitated_character_ids(reaction_state)
            )
            target_evasion_selected = (
                counter_hit
                and not counter_target_is_incapacitated
                and movement_stars > 0
                and reaction_encounter.ap_remaining[counter_target.character_id] > target_status["ap_cost_increase"]
            )
            target_evasion_roll = None
            counter_critical_roll = None
            if target_evasion_selected:
                target_evasion_roll = secrets.randbelow(100) + 1
                target_evasion_threshold = calculate_evasion_threshold(
                    target_agi, target_sense, movement_stars, movement_mastered
                )
                if not is_evasion_success(target_evasion_roll, target_evasion_threshold):
                    counter_critical_roll = secrets.randbelow(100) + 1
            elif counter_hit:
                counter_critical_roll = secrets.randbelow(100) + 1

            counter_token = str(uuid4())
            return resolve_attack_action(
                reaction_state,
                action_id=f"special-counter-action:{counter_token}",
                encounter_id=encounter_id,
                actor_id=counter_player.character_id,
                target_id=counter_target.character_id,
                martial_art_id=counter_martial_art_id,
                technique_id=counter_technique_id,
                hit_roll=counter_hit_roll,
                critical_roll=counter_critical_roll,
                evasion_selected=target_evasion_selected,
                evasion_roll=target_evasion_roll,
                event_id=f"special-counter-event:{counter_token}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
                injury_roll=secrets.SystemRandom().randint(1, 100) if counter_hit else None,
                body_part_roll=secrets.SystemRandom().randint(1, 100) if counter_hit else None,
                forced_next_actor_id=forced_successor,
            )

        return self._session.apply(transition, expected_world_tick=expected_world_tick)


    def recover_status_condition(
        self, *, encounter_id: str, condition_id: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Attempt canonical AP-costing recovery of one player's active status."""
        if not isinstance(condition_id, str) or not condition_id.strip():
            raise ValueError("condition_id is required")

        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            return attempt_status_recovery(
                state,
                encounter_id=encounter_id,
                character_id=state.player.character_id,
                condition_id=condition_id,
                d100_roll=secrets.randbelow(100) + 1,
                event_id=f"status-recovery:{uuid4()}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(transition, expected_world_tick=expected_world_tick)



__all__ = ["PlayerCombatActions"]
