"""Validated 1v1 combat encounter and attack-action state machine."""

import secrets

from app.domain.models import (
    CombatActionRecord,
    CombatEncounterRecord,
    CombatGroupRecord,
    EventRecord,
    GameState,
    StatusConditionRecord,
)
from app.services.encumbrance import calculate_encumbrance
from app.services.injury_adjudication import (
    adjudicate_combat_injury,
    calculate_active_combat_stat_penalties,
    calculate_status_effects,
    apply_status_mp_cost,
)
from app.rules.character import (
    resolve_constitution_martial_affinity,
    resolve_yin_yang_martial_affinity,
)
from app.rules.combat import (
    CultivationPosition,
    CultivationRealm,
    CultivationSubstage,
    calculate_combat_hit_threshold,
    calculate_initiative_score,
    calculate_round_ap,
    resolve_combat_initiative,
    calculate_technique_mp_cost,
    resolve_attack_with_evasion,
    spend_action_resources,
    validate_technique_ap_cost,
    resolve_status_recovery_attempt,
    calculate_total_manual_defense,
    spend_defense_activation_resources,
    apply_passive_defense_upkeep,
)


def _location_id(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        location_id = value.get("location_id")
        return location_id if isinstance(location_id, str) else None
    return None


def _characters(state: GameState):
    return ([state.player] if state.player is not None else []) + list(state.npcs)


def _has_incapacitating_injury(character) -> bool:
    for injury in character.injuries:
        value = injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)
        status = injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)
        if value is True and status != "회복":
            return True
    return False


def _incapacitated_character_ids(state: GameState) -> set[str]:
    return {character.character_id for character in _characters(state) if _has_incapacitating_injury(character)}


def _replace_character(state: GameState, replacement):
    player = state.player
    npcs = list(state.npcs)
    if player is not None and player.character_id == replacement.character_id:
        player = replacement
    else:
        npcs = [
            replacement if npc.character_id == replacement.character_id else npc
            for npc in npcs
        ]
    return player, npcs


def _text_values(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for item in value.values() if isinstance(item, str)]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _combatant_is_key_enemy(character) -> bool:
    key_titles = (
        "문주", "장문인", "장문", "장로", "호법", "당주", "방주",
        "맹주", "교주", "장군", "통솔", "지휘관", "대장", "수장",
        "부대장", "총관", "단주", "주요 적",
    )
    source = [character.name, *_text_values(character.occupation)]
    for keyword in key_titles:
        for source_text in source:
            if keyword in source_text:
                return True
    return False


def _faction_group_key(character) -> str:
    faction = character.faction
    if isinstance(faction, str) and faction.strip():
        return faction.strip()
    if isinstance(faction, dict):
        for key in ("faction_id", "id", "name"):
            value = faction.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "same-side"


def _build_combat_groups(state, participant_ids, side_by_participant, characters):
    # The 1-vs-2 case remains fully individual. With at least three
    # opponents, named/commanding enemies stay individual while ordinary
    # opponents sharing a faction are resolved as one tactical unit.
    if len(participant_ids) <= 3 or state.player is None or state.player.character_id not in participant_ids:
        return [
            CombatGroupRecord(
                group_id=f"individual:{character_id}",
                side_id=side_by_participant[character_id],
                participant_ids=[character_id],
                handling="개별",
            )
            for character_id in participant_ids
        ]
    grouped = {}
    groups = []
    player_side_id = side_by_participant[state.player.character_id]
    for character_id in participant_ids:
        character = characters[character_id]
        side_id = side_by_participant[character_id]
        if (
            character_id == state.player.character_id
            or side_id == player_side_id
            or _combatant_is_key_enemy(character)
        ):
            groups.append(CombatGroupRecord(
                group_id=f"individual:{character_id}",
                side_id=side_id,
                participant_ids=[character_id],
                handling="개별",
            ))
            continue
        key = (side_id, _faction_group_key(character))
        grouped.setdefault(key, []).append(character_id)
    for (side_id, faction_key), member_ids in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        if len(member_ids) == 1:
            groups.append(CombatGroupRecord(
                group_id=f"individual:{member_ids[0]}",
                side_id=side_id,
                participant_ids=member_ids,
                handling="개별",
            ))
        else:
            groups.append(CombatGroupRecord(
                group_id=f"group:{side_id}:{faction_key}",
                side_id=side_id,
                participant_ids=member_ids,
                handling="집단",
            ))
    return groups


def start_combat_encounter(
    state: GameState,
    *,
    encounter_id: str,
    participant_ids: list[str],
    turn_order: list[str] | None = None,
    initiative_rolls: dict[str, int] | None = None,
    side_by_participant: dict[str, str] | None = None,
    location_id: str,
    occurred_at: str,
    current_shijin: int,
) -> GameState:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("combat start time must match the current world clock")
    if any(item.encounter_id == encounter_id for item in state.combat_encounters):
        raise ValueError("combat encounter ID already exists")
    if len(participant_ids) < 2 or len(set(participant_ids)) != len(participant_ids):
        raise ValueError("combat requires at least two unique participants")
    characters = {character.character_id: character for character in _characters(state)}
    if any(character_id not in characters for character_id in participant_ids):
        raise ValueError("unknown combat participant")
    if any(
        encounter.status == "진행중" and set(encounter.participant_ids).intersection(participant_ids)
        for encounter in state.combat_encounters
    ):
        raise ValueError("a combat participant is already in an active encounter")
    traveling_participants = {
        travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
    }
    if traveling_participants.intersection(participant_ids):
        raise ValueError("a traveling NPC cannot enter combat before reaching a location")
    for character_id in participant_ids:
        character = characters[character_id]
        if character.realm is None or character.realm_stage is None:
            raise ValueError("combat AP requires a known cultivation realm and substage")
        if character.hp is None or character.mp is None or set(character.core_stats) != {"STR", "AGI", "STA", "DUR", "SENSE"}:
            raise ValueError("combat requires HP, MP, and complete core stats")
        if character.hp <= 0:
            raise ValueError("a character with zero HP cannot enter combat")
        if _has_incapacitating_injury(character):
            raise ValueError("a character with an incapacitating injury cannot enter combat")
        if _location_id(character.location) != location_id:
            raise ValueError("all combat participants must be at the encounter location")

    if side_by_participant is None:
        if len(participant_ids) > 2:
            raise ValueError("multi-participant combat requires explicit opposing sides")
        side_by_participant = {participant_ids[0]: participant_ids[0], participant_ids[1]: participant_ids[1]}
    if set(side_by_participant) != set(participant_ids) or len(set(side_by_participant.values())) < 2:
        raise ValueError("combat requires an explicit side assignment for every participant")

    combat_groups = _build_combat_groups(state, participant_ids, side_by_participant, characters)
    initiative_evidence = None
    if turn_order is None:
        scores = {}
        for character_id in participant_ids:
            character = characters[character_id]
            stars, mastered = _movement_mastery(character)
            scores[character_id] = calculate_initiative_score(character.core_stats["AGI"], stars, mastered)
        if initiative_rolls is not None and set(initiative_rolls) != set(participant_ids):
            raise ValueError("initiative rolls must contain exactly all participant IDs")
        rolls = {}
        adjusted = dict(scores)
        # Preserve the canonical 1v1 initiative resolver exactly.
        if len(participant_ids) == 2:
            first, second = (characters[item] for item in participant_ids)
            first_stars, first_mastered = _movement_mastery(first)
            second_stars, second_mastered = _movement_mastery(second)
            if initiative_rolls is None and abs(scores[participant_ids[0]] - scores[participant_ids[1]]) <= 10:
                initiative_rolls = {item: secrets.randbelow(100) + 1 for item in participant_ids}
            result = resolve_combat_initiative(
                first_agi=first.core_stats["AGI"], first_lightness_stars=first_stars, first_lightness_mastered=first_mastered,
                second_agi=second.core_stats["AGI"], second_lightness_stars=second_stars, second_lightness_mastered=second_mastered,
                first_roll=None if initiative_rolls is None else initiative_rolls[participant_ids[0]],
                second_roll=None if initiative_rolls is None else initiative_rolls[participant_ids[1]],
            )
            turn_order = [participant_ids[0], participant_ids[1]] if result.first_moves_first else [participant_ids[1], participant_ids[0]]
            initiative_evidence = {
                "method": result.method, "scores": {participant_ids[0]: result.first_score, participant_ids[1]: result.second_score},
                "rolls": {participant_ids[0]: result.first_roll, participant_ids[1]: result.second_roll},
                "adjusted_rolls": {participant_ids[0]: result.first_adjusted_roll, participant_ids[1]: result.second_adjusted_roll},
                "first_actor_id": turn_order[0],
            }
        else:
            # Initiative is resolved by tactical unit first, then by AGI/
            # lightness inside each unit. This keeps ordinary enemy groups
            # together without merging their individual character ledgers.
            group_scores = {
                group.group_id: max(scores[item] for item in group.participant_ids)
                for group in combat_groups
            }
            ordered_groups = sorted(combat_groups, key=lambda group: (-group_scores[group.group_id], group.group_id))
            group_rolls = {}
            group_adjusted_rolls = {}

            def group_representative(group):
                return max(
                    group.participant_ids,
                    key=lambda item: (
                        scores[item],
                        characters[item].core_stats["AGI"],
                        _movement_mastery(characters[item])[0],
                        -participant_ids.index(item),
                    ),
                )

            for index in range(1, len(ordered_groups)):
                previous, current = ordered_groups[index - 1], ordered_groups[index]
                previous_score = group_scores[previous.group_id]
                current_score = group_scores[current.group_id]
                score_difference = previous_score - current_score
                if abs(score_difference) <= 10:
                    if initiative_rolls is None:
                        if previous.group_id not in group_rolls:
                            group_rolls[previous.group_id] = secrets.randbelow(100) + 1
                        if current.group_id not in group_rolls:
                            group_rolls[current.group_id] = secrets.randbelow(100) + 1
                    else:
                        if previous.group_id not in group_rolls:
                            group_rolls[previous.group_id] = max(initiative_rolls[item] for item in previous.participant_ids)
                        if current.group_id not in group_rolls:
                            group_rolls[current.group_id] = max(initiative_rolls[item] for item in current.participant_ids)
                    modifier = int(score_difference / 10) * 5
                    group_adjusted_rolls[previous.group_id] = group_rolls[previous.group_id] + modifier
                    group_adjusted_rolls[current.group_id] = group_rolls[current.group_id] - modifier
                    previous_adjusted = group_adjusted_rolls[previous.group_id]
                    current_adjusted = group_adjusted_rolls[current.group_id]
                    if current_adjusted > previous_adjusted:
                        ordered_groups[index - 1], ordered_groups[index] = current, previous
                    elif current_adjusted == previous_adjusted:
                        previous_rep = group_representative(previous)
                        current_rep = group_representative(current)
                        previous_tie = (
                            characters[previous_rep].core_stats["AGI"],
                            _movement_mastery(characters[previous_rep])[0],
                            -combat_groups.index(previous),
                        )
                        current_tie = (
                            characters[current_rep].core_stats["AGI"],
                            _movement_mastery(characters[current_rep])[0],
                            -combat_groups.index(current),
                        )
                        if current_tie > previous_tie:
                            ordered_groups[index - 1], ordered_groups[index] = current, previous
            turn_order = [
                character_id
                for group in ordered_groups
                for character_id in sorted(
                    group.participant_ids,
                    key=lambda item: (
                        -scores[item],
                        -characters[item].core_stats["AGI"],
                        -_movement_mastery(characters[item])[0],
                        participant_ids.index(item),
                    ),
                )
            ]
            initiative_evidence = {
                "method": "multi_participant_tactical_group_agi_lightness_with_d100_ties",
                "scores": scores,
                "group_scores": group_scores,
                "group_rolls": group_rolls,
                "group_adjusted_rolls": group_adjusted_rolls,
                "first_actor_id": turn_order[0],
            }
    else:
        if not isinstance(turn_order, list) or len(turn_order) != len(participant_ids) or set(turn_order) != set(participant_ids):
            raise ValueError("turn order must list every participant exactly once")
        if initiative_rolls is not None:
            raise ValueError("initiative rolls cannot accompany an explicit trusted turn order")

    positions = {
        character_id: CultivationPosition(
            CultivationRealm(characters[character_id].realm),
            CultivationSubstage(characters[character_id].realm_stage),
        )
        for character_id in participant_ids
    }
    ap_by_id = {}
    for character_id in participant_ids:
        opposing_positions = [
            positions[other_id]
            for other_id in participant_ids
            if side_by_participant[other_id] != side_by_participant[character_id]
        ]
        strongest_opponent = max(opposing_positions, key=lambda position: position.continuous_rank)
        ap_by_id[character_id] = calculate_round_ap(positions[character_id], strongest_opponent)[0]
    encounter = CombatEncounterRecord(
        encounter_id=encounter_id, participant_ids=participant_ids, turn_order=turn_order,
        ap_per_round=ap_by_id, ap_remaining=ap_by_id, current_actor_id=turn_order[0],
        round_number=1, location_id=location_id, started_at_shijin=current_shijin,
        status="진행중", side_by_participant=side_by_participant,
        combat_groups=combat_groups,
    )
    event = EventRecord(
        event_id=f"{encounter_id}:start", occurred_at=occurred_at, location=location_id,
        cause="전투 개시", related_entities=[encounter_id, *participant_ids],
        event_type="전투 시작",
        conditions={
            "initiative": initiative_evidence if initiative_evidence is not None else {
                "method": "trusted_explicit_order", "first_actor_id": turn_order[0]
            },
            "sides": side_by_participant,
            "combat_groups": [group.model_dump() for group in combat_groups],
        },
        result=f"{len(participant_ids)}인 다수 전투 시작" if len(participant_ids) > 2 else "1대1 전투 시작",
    )
    return GameState.model_validate({
        **state.model_dump(), "combat_encounters": [*state.combat_encounters, encounter.model_dump()],
        "events": [*state.events, event.model_dump()],
    })


def _movement_mastery(character):
    arts = [
        art for art in character.martial_arts
        if art.category in ("경공", "경공술", "lightness_footwork")
    ]
    if not arts:
        return 0, False
    art = max(arts, key=lambda item: item.overall_mastery_stars or 0)
    return art.overall_mastery_stars or 0, art.overall_mastered


def _side_for(encounter: CombatEncounterRecord, character_id: str) -> str:
    # Legacy 1v1 saves have no explicit side map and therefore remain opposing.
    return encounter.side_by_participant.get(character_id, character_id)


def _next_turn(
    encounter: CombatEncounterRecord,
    ap_remaining: dict[str, int],
    alive_ids: set[str] | None = None,
    incapacitated_ids: set[str] | None = None,
):
    order = encounter.turn_order
    active = set(encounter.participant_ids) if alive_ids is None else set(alive_ids)
    active.difference_update(incapacitated_ids or set())
    if not active:
        raise ValueError("combat cannot advance without a living participant")
    index = order.index(encounter.current_actor_id) if encounter.current_actor_id in order else -1
    for offset in range(1, len(order) + 1):
        candidate = order[(index + offset) % len(order)]
        if candidate in active and ap_remaining[candidate] > 0:
            return encounter.round_number, candidate, ap_remaining
    refreshed = {
        character_id: encounter.ap_per_round[character_id] if character_id in active else 0
        for character_id in order
    }
    first_active = next(character_id for character_id in order if character_id in active)
    return encounter.round_number + 1, first_active, refreshed



def _advance_combat_round_statuses(
    state: GameState,
    *,
    previous_encounter: CombatEncounterRecord,
    updated_encounter: CombatEncounterRecord,
    occurred_at: str,
) -> GameState:
    """Apply upkeep when a guarded fighter's turn begins and tick round statuses."""
    round_advanced = updated_encounter.round_number > previous_encounter.round_number
    turn_started = (
        updated_encounter.current_actor_id is not None
        and (
            updated_encounter.current_actor_id != previous_encounter.current_actor_id
            or round_advanced
        )
    )
    if not round_advanced and not turn_started:
        return state
    characters = {item.character_id: item for item in _characters(state)}
    player = state.player
    npcs = list(state.npcs)
    events = list(state.events)
    changed = False
    passive_defenses = {key: dict(value) for key, value in updated_encounter.passive_defenses.items()}

    # Upkeep is paid once when the guard owner's next turn begins, not at an
    # unrelated participant's turn or merely because the round counter changed.
    actor_id = updated_encounter.current_actor_id
    if turn_started and actor_id in passive_defenses:
        defense = passive_defenses[actor_id]
        character = characters[actor_id]
        art = next((item for item in character.martial_arts if item.martial_art_id == defense["martial_art_id"]), None)
        technique = next((item for item in art.techniques if item.technique_id == defense["technique_id"]), None) if art else None
        effects = technique.effects if technique is not None and isinstance(technique.effects, dict) else {}
        upkeep = effects.get("upkeep_mp_cost")
        allowed = (
            not _has_incapacitating_injury(character)
            and character.hp is not None
            and character.hp > 0
            and not calculate_status_effects(character)["qi_circulation_blocked"]
        )
        effective_upkeep = apply_status_mp_cost(character, upkeep) if isinstance(upkeep, int) and not isinstance(upkeep, bool) else upkeep
        active, next_mp = apply_passive_defense_upkeep(
            passive_defense_active=True,
            current_mp=character.mp,
            upkeep_mp_cost=effective_upkeep,
            conditions_allow=allowed,
        )
        if active:
            replacement = character.model_copy(update={"mp": next_mp})
            events.append(EventRecord(
                event_id=f"passive-defense-upkeep:{previous_encounter.encounter_id}:{actor_id}:{len(events)}",
                occurred_at=occurred_at, location=previous_encounter.location_id,
                cause=f"{character.name}의 수동 방어 유지",
                related_entities=[previous_encounter.encounter_id, actor_id, defense["martial_art_id"], defense["technique_id"]],
                actor_id=actor_id, event_type="전투 행동",
                conditions={"upkeep_mp_cost": effective_upkeep, "round_number": updated_encounter.round_number},
                result=f"수동 방어 유지 MP {effective_upkeep} 소모",
            ))
        else:
            passive_defenses.pop(actor_id, None)
            replacement = character
            events.append(EventRecord(
                event_id=f"passive-defense-ended:{previous_encounter.encounter_id}:{actor_id}:{len(events)}",
                occurred_at=occurred_at, location=previous_encounter.location_id,
                cause=f"{character.name}의 수동 방어 종료",
                related_entities=[previous_encounter.encounter_id, actor_id, defense["martial_art_id"], defense["technique_id"]],
                actor_id=actor_id, event_type="전투 행동",
                conditions={"upkeep_mp_cost": effective_upkeep, "reason": "기혈 운행 불가 또는 유지 MP 부족"},
                result="수동 방어 자세 종료; 자동 재활성화하지 않음",
            ))
        if replacement != character:
            if player is not None and player.character_id == actor_id:
                player = replacement
            else:
                npcs = [replacement if item.character_id == actor_id else item for item in npcs]
            characters[actor_id] = replacement
        changed = True

    if round_advanced:
        for character_id in previous_encounter.participant_ids:
            character = characters[character_id]
            remaining = []
            for raw in character.status_conditions:
                if not isinstance(raw, dict) or raw.get("duration_unit") != "전투 라운드":
                    remaining.append(raw)
                    continue
                condition = dict(raw)
                duration = condition.get("remaining_duration")
                if isinstance(duration, bool) or not isinstance(duration, int) or duration < 1:
                    raise ValueError("round-based status requires a positive remaining duration")
                if duration > 1:
                    condition["remaining_duration"] = duration - 1
                    remaining.append(condition)
                    changed = True
                    continue
                event_id = (
                    f"combat-status-expiry:{previous_encounter.encounter_id}:"
                    f"{character_id}:{condition['condition_id']}:{previous_encounter.round_number}"
                )
                if any(event.event_id == event_id for event in events):
                    raise ValueError("combat status expiry event ID already exists")
                events.append(EventRecord(
                    event_id=event_id,
                    occurred_at=occurred_at,
                    location=previous_encounter.location_id,
                    cause=f"{character.name}의 {condition.get('name', '상태 이상')} 지속시간 만료",
                    related_entities=[previous_encounter.encounter_id, character_id, condition["condition_id"]],
                    actor_id=character_id,
                    event_type="상태 이상 만료",
                    conditions={
                        "condition_id": condition["condition_id"],
                        "duration_unit": "전투 라운드",
                        "expired_after_round": previous_encounter.round_number,
                    },
                    result=f"{condition.get('name', '상태 이상')}의 전투 라운드 지속시간이 만료되어 제거됨",
                ))
                changed = True
            if remaining != character.status_conditions:
                replacement = character.model_copy(update={"status_conditions": remaining})
                if player is not None and player.character_id == character_id:
                    player = replacement
                else:
                    npcs = [replacement if item.character_id == character_id else item for item in npcs]
                characters[character_id] = replacement

    if not changed:
        return state
    return GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [item.model_dump() for item in npcs],
        "combat_encounters": [
            updated_encounter.model_copy(update={"passive_defenses": passive_defenses}).model_dump()
            if item.encounter_id == updated_encounter.encounter_id else item.model_dump()
            for item in state.combat_encounters
        ],
        "events": [item.model_dump() for item in events],
    })

def activate_passive_defense(state: GameState, *, encounter_id: str, character_id: str, martial_art_id: str, technique_id: str, event_id: str, occurred_at: str, current_shijin: int) -> GameState:
    """Explicitly activate a data-defined manual guard; never auto-activate it."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("passive defense time must match the current world clock")
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("passive defense event ID already exists")
    encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
    if encounter is None or encounter.status != "진행중":
        raise ValueError("active combat encounter not found")
    if encounter.current_actor_id != character_id or character_id not in encounter.participant_ids:
        raise ValueError("passive defense can only be activated on the character's turn")
    character = next(item for item in _characters(state) if item.character_id == character_id)
    if _has_incapacitating_injury(character) or character.hp is None or character.hp <= 0:
        raise ValueError("an incapacitated character cannot activate passive defense")
    if calculate_status_effects(character)["qi_circulation_blocked"]:
        raise ValueError("qi circulation is blocked; passive defense cannot be activated")
    art = next((item for item in character.martial_arts if item.martial_art_id == martial_art_id), None)
    if art is None or art.grade is None:
        raise ValueError("passive defense requires a known martial art with an explicit grade")
    technique = next((item for item in art.techniques if item.technique_id == technique_id), None)
    if technique is None or technique.kind not in ("호신공", "수동 방어", "수동방어"):
        raise ValueError("selected technique is not a manual passive defense")
    effects = technique.effects if isinstance(technique.effects, dict) else {}
    upkeep = effects.get("upkeep_mp_cost")
    if isinstance(upkeep, bool) or not isinstance(upkeep, int) or upkeep < 0:
        raise ValueError("passive defense requires an explicit non-negative upkeep_mp_cost")
    if technique.mp_cost is None or art.overall_mastery_stars is None or technique.mastery_stars is None:
        raise ValueError("passive defense requires explicit activation MP and mastery data")
    status_effects = calculate_status_effects(character)
    initial_mp = apply_status_mp_cost(
        character,
        calculate_technique_mp_cost(technique.mp_cost, art.overall_mastery_stars, art.overall_mastered),
    )
    ap_left, mp_left = spend_defense_activation_resources(
        current_ap=encounter.ap_remaining[character_id],
        current_mp=character.mp,
        initial_mp_cost=initial_mp,
    )
    defenses = {key: dict(value) for key, value in encounter.passive_defenses.items()}
    defenses[character_id] = {"martial_art_id": martial_art_id, "technique_id": technique_id}
    updated_character = character.model_copy(update={"mp": mp_left})
    player, npcs = _replace_character(state, updated_character)
    ap_remaining = dict(encounter.ap_remaining)
    ap_remaining[character_id] = ap_left - status_effects["ap_cost_increase"]
    if ap_remaining[character_id] < 0:
        raise ValueError("insufficient AP after status effects")
    next_round, next_actor, ap_remaining = _next_turn(
        encounter, ap_remaining, incapacitated_ids=_incapacitated_character_ids(state)
    )
    updated_encounter = encounter.model_copy(update={
        "passive_defenses": defenses,
        "ap_remaining": ap_remaining,
        "round_number": next_round,
        "current_actor_id": next_actor,
    })
    event = EventRecord(
        event_id=event_id, occurred_at=occurred_at, location=encounter.location_id,
        cause=f"{character.name}의 {technique.name}", related_entities=[encounter_id, character_id, martial_art_id, technique_id],
        actor_id=character_id, event_type="전투 행동",
        conditions={"passive_defense": defenses[character_id], "activation_ap_cost": 1 + status_effects["ap_cost_increase"], "activation_mp_cost": initial_mp, "upkeep_mp_cost": upkeep},
        result=f"{technique.name} 발동: 다음 라운드부터 명시된 유지 MP를 지불하며 수동 방어 자세 유지",
    )
    updated_state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
        "combat_encounters": [updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump() for item in state.combat_encounters],
        "events": [*state.events, event.model_dump()],
    })
    return _advance_combat_round_statuses(updated_state, previous_encounter=encounter, updated_encounter=updated_encounter, occurred_at=occurred_at)


def activate_active_defense(state: GameState, *, encounter_id: str, character_id: str, martial_art_id: str, technique_id: str, event_id: str, occurred_at: str, current_shijin: int) -> GameState:
    """Activate a data-defined defense for its declared number of incoming attacks."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("active defense time must match the current world clock")
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("active defense event ID already exists")
    encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
    if encounter is None or encounter.status != "진행중":
        raise ValueError("active combat encounter not found")
    if encounter.current_actor_id != character_id or character_id not in encounter.participant_ids:
        raise ValueError("active defense can only be activated on the character's turn")
    character = next(item for item in _characters(state) if item.character_id == character_id)
    if _has_incapacitating_injury(character):
        raise ValueError("a character with an incapacitating injury cannot activate a defense")
    art = next((item for item in character.martial_arts if item.martial_art_id == martial_art_id), None)
    if art is None:
        raise ValueError("character does not know the selected defensive martial art")
    technique = next((item for item in art.techniques if item.technique_id == technique_id), None)
    if technique is None or technique.kind not in ("능동 방어", "능동방어"):
        raise ValueError("selected technique is not an active defense technique")
    duration = technique.duration
    effects = technique.effects
    reduction = effects.get("damage_reduction_percent") if isinstance(effects, dict) else None
    if isinstance(duration, bool) or not isinstance(duration, int) or duration < 1:
        raise ValueError("active defense duration must be a positive integer number of incoming attacks")
    if isinstance(reduction, bool) or not isinstance(reduction, int) or not 1 <= reduction <= 90:
        raise ValueError("active defense requires explicit damage_reduction_percent from 1 to 90")
    if technique.mp_cost is None or technique.ap_cost not in (None, 1):
        raise ValueError("active defense requires explicit MP cost and one AP activation")
    status_effects = calculate_status_effects(character)
    defense_mp_cost = apply_status_mp_cost(
        character,
        calculate_technique_mp_cost(technique.mp_cost, art.overall_mastery_stars, art.overall_mastered),
    )
    ap_left, mp_left = spend_action_resources(
        current_ap=encounter.ap_remaining[character_id],
        current_mp=character.mp,
        ap_cost=1 + status_effects["ap_cost_increase"],
        mp_cost=defense_mp_cost,
    )
    updated_character = character.model_copy(update={"mp": mp_left})
    player, npcs = _replace_character(state, updated_character)
    defense = {"martial_art_id": martial_art_id, "technique_id": technique_id, "damage_reduction_percent": reduction, "attacks_remaining": duration}
    defenses = {key: dict(value) for key, value in encounter.active_defenses.items()}
    defenses[character_id] = defense
    ap_remaining = dict(encounter.ap_remaining)
    ap_remaining[character_id] = ap_left
    next_round, next_actor, ap_remaining = _next_turn(encounter, ap_remaining, incapacitated_ids=_incapacitated_character_ids(state))
    updated_encounter = encounter.model_copy(update={"active_defenses": defenses, "ap_remaining": ap_remaining, "round_number": next_round, "current_actor_id": next_actor})
    event = EventRecord(event_id=event_id, occurred_at=occurred_at, location=encounter.location_id, cause=f"{character.name}의 {technique.name}", related_entities=[encounter_id, character_id, martial_art_id, technique_id], event_type="전투 행동", conditions={"active_defense": defense, "ap_cost": 1 + status_effects["ap_cost_increase"], "mp_cost": defense_mp_cost}, result=f"{technique.name} 발동: 피해 감소 {reduction}%, 피격 {duration}회 지속")
    updated_state = GameState.model_validate({**state.model_dump(), "player": player.model_dump() if player is not None else None, "npcs": [npc.model_dump() for npc in npcs], "combat_encounters": [updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump() for item in state.combat_encounters], "events": [*state.events, event.model_dump()]})
    return _advance_combat_round_statuses(updated_state, previous_encounter=encounter, updated_encounter=updated_encounter, occurred_at=occurred_at)

def resolve_attack_action(
    state: GameState,
    *,
    action_id: str,
    encounter_id: str,
    actor_id: str,
    target_id: str,
    martial_art_id: str,
    technique_id: str,
    hit_roll: int,
    critical_roll: int | None,
    evasion_selected: bool,
    evasion_roll: int | None,
    event_id: str,
    occurred_at: str,
    current_shijin: int,
    injury_roll: int | None = None,
    body_part_roll: int | None = None,
    defense_type: str | None = None,
    defense_roll: int | None = None,
    defense_succeeded: bool | None = None,
    defense_martial_art_id: str | None = None,
    defense_technique_id: str | None = None,
    forced_next_actor_id: str | None = None,
) -> GameState:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("combat action time must match the current world clock")
    if any(action.action_id == action_id for action in state.combat_actions):
        raise ValueError("combat action ID already exists")
    encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
    if encounter is None or encounter.status != "진행중":
        raise ValueError("active combat encounter not found")
    if encounter.current_actor_id != actor_id:
        raise ValueError("it is not this character's turn")
    if target_id not in encounter.participant_ids or target_id == actor_id:
        raise ValueError("target must be another combat participant")
    if _side_for(encounter, target_id) == _side_for(encounter, actor_id):
        raise ValueError("combat actions must target an opposing side")
    characters = {character.character_id: character for character in _characters(state)}
    attacker, target = characters[actor_id], characters[target_id]
    if attacker.hp is None or target.hp is None:
        raise ValueError("combat participants must have known HP")
    if attacker.hp <= 0 or target.hp <= 0:
        raise ValueError("a character with zero HP cannot take a combat action")
    if _has_incapacitating_injury(attacker):
        raise ValueError("a character with an incapacitating injury cannot take a combat action")
    martial_art = next((art for art in attacker.martial_arts if art.martial_art_id == martial_art_id), None)
    if martial_art is None:
        raise ValueError("attacker does not know the selected martial art")
    technique = next((item for item in martial_art.techniques if item.technique_id == technique_id), None)
    if technique is None:
        raise ValueError("selected technique does not belong to the martial art")
    required = (
        martial_art.martial_realm_stars,
        martial_art.overall_mastery_stars,
        technique.mastery_stars,
        technique.ap_cost,
        technique.mp_cost,
        technique.base_damage,
    )
    if any(value is None for value in required):
        raise ValueError("technique or martial-art combat data is incomplete")
    if target.hp is None:
        raise ValueError("target HP is not specified")
    attacker_status = calculate_status_effects(attacker)
    target_status = calculate_status_effects(target)
    ap_cost = validate_technique_ap_cost(technique.ap_cost) + attacker_status["ap_cost_increase"]
    mp_cost = apply_status_mp_cost(
        attacker,
        calculate_technique_mp_cost(
            technique.mp_cost,
            martial_art.overall_mastery_stars,
            martial_art.overall_mastered,
        ),
    )
    attacker_ap = encounter.ap_remaining[actor_id]
    remaining_attacker_ap, remaining_attacker_mp = spend_action_resources(
        current_ap=attacker_ap,
        current_mp=attacker.mp,
        ap_cost=ap_cost,
        mp_cost=mp_cost,
    )
    attacker_load = calculate_encumbrance(attacker, state.items)
    defender_load = calculate_encumbrance(target, state.items)
    attacker_injury = calculate_active_combat_stat_penalties(attacker)
    defender_injury = calculate_active_combat_stat_penalties(target)
    attacker_agi = max(1, attacker.core_stats["AGI"] - (attacker_load["agi_penalty"] or 0) - attacker_injury.get("AGI", 0))
    defender_agi = max(1, target.core_stats["AGI"] - (defender_load["agi_penalty"] or 0) - defender_injury.get("AGI", 0))
    attacker_sense = max(1, attacker.core_stats["SENSE"] - attacker_injury.get("SENSE", 0))
    defender_sense = max(1, target.core_stats["SENSE"] - defender_injury.get("SENSE", 0))
    target_dur = max(1, target.core_stats["DUR"] - defender_injury.get("DUR", 0))
    if defense_type is not None:
        if defense_type not in ("막기", "흘리기") or defense_roll is None or defense_succeeded is None:
            raise ValueError("block/parry requires a valid response type and D100 result")
        if evasion_selected:
            raise ValueError("evasion and block/parry cannot be selected together")
        if defense_martial_art_id is None or defense_technique_id is None:
            raise ValueError("block/parry requires a known defensive technique")
        if defense_succeeded:
            response_art = next((item for item in target.martial_arts if item.martial_art_id == defense_martial_art_id), None)
            response_technique = next((item for item in response_art.techniques if item.technique_id == defense_technique_id), None) if response_art else None
            if response_art is None or response_technique is None or response_art.grade is None or response_art.overall_mastery_stars is None or response_technique.mastery_stars is None:
                raise ValueError("successful block/parry technique data is incomplete")
            target_dur = calculate_total_manual_defense(
                target_dur, response_art.grade, response_art.overall_mastery_stars,
                response_art.overall_mastered, response_technique.mastery_stars,
                response_technique.mastered,
            )
    elif any(value is not None for value in (defense_roll, defense_succeeded, defense_martial_art_id, defense_technique_id)):
        raise ValueError("block/parry result fields require a response type")
    passive_defense = encounter.passive_defenses.get(target_id)
    if passive_defense is not None:
        defense_art = next((item for item in target.martial_arts if item.martial_art_id == passive_defense["martial_art_id"]), None)
        defense_technique = next((item for item in defense_art.techniques if item.technique_id == passive_defense["technique_id"]), None) if defense_art else None
        if defense_art is None or defense_technique is None or defense_art.grade is None or defense_art.overall_mastery_stars is None or defense_technique.mastery_stars is None:
            raise ValueError("active passive defense data is incomplete")
        target_dur = calculate_total_manual_defense(
            target_dur,
            defense_art.grade,
            defense_art.overall_mastery_stars,
            defense_art.overall_mastered,
            defense_technique.mastery_stars,
            defense_technique.mastered,
        )
    hit_threshold = calculate_combat_hit_threshold(
        attacker_agi,
        attacker_sense,
        martial_art.overall_mastery_stars,
        martial_art.overall_mastered,
        technique.mastery_stars,
        technique.mastered,
    )
    if technique.hit_modifier is not None:
        hit_threshold = max(1, min(99, hit_threshold - technique.hit_modifier))
    movement_stars, movement_mastered = _movement_mastery(target)
    if evasion_selected and movement_stars == 0:
        raise ValueError("evasion requires a known movement martial art")
    defender_current_ap = encounter.ap_remaining[target_id]
    response_ap_spent = 0
    if evasion_selected:
        if defender_current_ap <= target_status["ap_cost_increase"]:
            raise ValueError("insufficient AP for status-adjusted evasion")
        defender_current_ap -= target_status["ap_cost_increase"]
        response_ap_spent = 1 + target_status["ap_cost_increase"]
    elif defense_type is not None:
        if defender_current_ap <= target_status["ap_cost_increase"]:
            raise ValueError("insufficient AP for block/parry after status effects")
        defender_current_ap -= 1 + target_status["ap_cost_increase"]
        response_ap_spent = 1 + target_status["ap_cost_increase"]
    resolution = resolve_attack_with_evasion(
        hit_roll=hit_roll,
        critical_roll=critical_roll,
        hit_threshold=hit_threshold,
        attacker_agi=attacker_agi,
        attacker_sense=attacker_sense,
        base_damage=technique.base_damage,
        martial_realm_stars=martial_art.martial_realm_stars,
        martial_realm_mastered=martial_art.martial_realm_mastered,
        overall_mastery_stars=martial_art.overall_mastery_stars,
        overall_mastered=martial_art.overall_mastered,
        technique_mastery_stars=technique.mastery_stars,
        technique_mastered=technique.mastered,
        target_defense=target_dur,
        defender_agi=defender_agi,
        defender_sense=defender_sense,
        movement_mastery_stars=movement_stars,
        movement_mastered=movement_mastered,
        defender_current_ap=defender_current_ap,
        evasion_selected=evasion_selected,
        evasion_roll=evasion_roll,
        weapon_affinity=None,
    )
    recorded_defender_ap_spent = (
        response_ap_spent
        if resolution.evasion_attempted or defense_type is not None
        else 0
    )
    affinity = resolve_constitution_martial_affinity(
        martial_attribute=martial_art.yin_yang_attribute,
        constitution=target.constitution,
    )
    tendency_affinity = resolve_yin_yang_martial_affinity(
        martial_attribute=martial_art.yin_yang_attribute,
        yin_yang=attacker.yin_yang,
    )
    raw_damage = int(resolution.attack.final_damage)
    damage = (
        max(1, int(
            raw_damage
            * affinity["damage_multiplier"]
            * tendency_affinity["damage_multiplier"]
        ))
        if raw_damage > 0 else 0
    )
    active_defenses = {key: dict(value) for key, value in encounter.active_defenses.items()}
    active_defense = active_defenses.get(target_id)
    if active_defense is not None and damage > 0:
        damage = max(1, damage * (100 - active_defense["damage_reduction_percent"]) // 100)
    if active_defense is not None:
        active_defense["attacks_remaining"] -= 1
        if active_defense["attacks_remaining"] <= 0:
            active_defenses.pop(target_id, None)
        else:
            active_defenses[target_id] = active_defense
    updated_attacker = attacker.model_copy(update={"mp": remaining_attacker_mp})
    status_event = None
    status_conditions = list(target.status_conditions)
    technique_effects = technique.effects if isinstance(technique.effects, dict) else {}
    if damage > 0 and "status_condition" in technique_effects:
        raw_status = technique_effects["status_condition"]
        if not isinstance(raw_status, dict):
            raise ValueError("technique status_condition effect must be a structured mapping")
        status_event_id = f"{event_id}:status"
        if any(event.event_id == status_event_id for event in state.events):
            raise ValueError("status application event ID already exists")
        status_record = StatusConditionRecord.model_validate({
            **raw_status,
            "source_event_id": status_event_id,
            "applied_at_shijin": current_shijin,
        })
        existing_index = next(
            (
                index for index, raw in enumerate(status_conditions)
                if (raw.get("condition_id") if isinstance(raw, dict) else getattr(raw, "condition_id", None))
                == status_record.condition_id
            ),
            None,
        )
        refreshed = existing_index is not None
        if refreshed:
            existing = StatusConditionRecord.model_validate(status_conditions[existing_index])
            status_record = status_record.model_copy(update={
                "failed_recovery_attempts": existing.failed_recovery_attempts,
            })
            status_conditions[existing_index] = status_record.model_dump()
        else:
            status_conditions.append(status_record.model_dump())
        status_event = EventRecord(
            event_id=status_event_id,
            occurred_at=occurred_at,
            location=encounter.location_id,
            cause=f"{attacker.name}의 {technique.name}",
            related_entities=[action_id, encounter_id, actor_id, target_id, status_record.condition_id],
            actor_id=actor_id,
            event_type="상태 이상 갱신" if refreshed else "상태 이상 적용",
            conditions={
                "condition_id": status_record.condition_id,
                "duration_unit": status_record.duration_unit,
                "remaining_duration": status_record.remaining_duration,
                "refreshed": refreshed,
            },
            result=(
                f"{target.name}의 {status_record.name} 지속시간 갱신"
                if refreshed else f"{target.name}에게 {status_record.name} 적용"
            ),
        )
    updated_target = target.model_copy(update={
        "hp": max(0, target.hp - damage),
        "status_conditions": status_conditions,
    })
    injury_event = None
    if damage > 0 and injury_roll is not None and body_part_roll is not None:
        updated_target, injury_event = adjudicate_combat_injury(
            updated_target,
            damage=damage,
            critical=resolution.attack.critical,
            injury_roll=injury_roll,
            body_part_roll=body_part_roll,
            action_id=action_id,
            combat_event_id=event_id,
            occurred_at=occurred_at,
            occurred_at_shijin=current_shijin,
            location=encounter.location_id,
            attacker_id=actor_id,
            attacker_name=attacker.name,
        )
    player, npcs = _replace_character(state, updated_attacker)
    intermediate = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
    })
    player, npcs = _replace_character(intermediate, updated_target)
    ap_remaining = dict(encounter.ap_remaining)
    ap_remaining[actor_id] = remaining_attacker_ap
    ap_remaining[target_id] = 0 if updated_target.hp == 0 else resolution.defender_ap_remaining
    living_ids = {
        character.character_id
        for character in ([player] if player is not None else []) + npcs
        if character.hp is not None and character.hp > 0
    }
    opposing_sides = {
        _side_for(encounter, participant_id)
        for participant_id in encounter.participant_ids
        if _side_for(encounter, participant_id) != _side_for(encounter, actor_id)
    }
    surviving_opposing_sides = {
        _side_for(encounter, participant_id)
        for participant_id in living_ids
        if participant_id in encounter.participant_ids
        and _side_for(encounter, participant_id) in opposing_sides
    }
    ended = not surviving_opposing_sides
    if ended:
        next_round, next_actor = encounter.round_number, None
        winner_id = actor_id
        winner_side_id = _side_for(encounter, actor_id)
        status = "종료"
    else:
        if forced_next_actor_id is not None:
            if forced_next_actor_id not in encounter.participant_ids or forced_next_actor_id == actor_id:
                raise ValueError("forced reaction successor must be another combat participant")
            next_round, next_actor = encounter.round_number, forced_next_actor_id
        else:
            next_round, next_actor, ap_remaining = _next_turn(
                encounter, ap_remaining, living_ids, _incapacitated_character_ids(intermediate)
            )
        winner_id = None
        winner_side_id = None
        status = "진행중"
    updated_encounter = encounter.model_copy(update={
        "ap_remaining": ap_remaining,
        "active_defenses": active_defenses,
        "round_number": next_round,
        "current_actor_id": next_actor,
        "status": status,
        "winner_id": winner_id,
        "winner_side_id": winner_side_id,
    })
    action = CombatActionRecord(
        action_id=action_id,
        encounter_id=encounter_id,
        actor_id=actor_id,
        target_id=target_id,
        martial_art_id=martial_art_id,
        technique_id=technique_id,
        round_number=encounter.round_number,
        occurred_at_shijin=current_shijin,
        ap_spent=ap_cost,
        mp_spent=mp_cost,
        defender_ap_spent=recorded_defender_ap_spent,
        hit_roll=hit_roll,
        critical_roll=critical_roll,
        evasion_selected=evasion_selected,
        evasion_roll=evasion_roll,
        evasion_attempted=resolution.evasion_attempted,
        evasion_succeeded=resolution.evasion_succeeded,
        defense_type=defense_type,
        defense_roll=defense_roll,
        defense_succeeded=defense_succeeded,
        defense_martial_art_id=defense_martial_art_id,
        defense_technique_id=defense_technique_id,
        hit=resolution.attack.hit,
        critical=resolution.attack.critical,
        damage=damage,
        result=f"{technique.name}: {'명중' if resolution.attack.hit else '빗나감'}, 피해 {damage}",
        event_id=event_id,
    )
    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=encounter.location_id,
        cause=f"{attacker.name}의 {technique.name}",
        related_entities=[action_id, encounter_id, actor_id, target_id],
        event_type="전투 행동",
        conditions=[{
            "constitution_affinity": affinity,
            "attacker_yin_yang_affinity": tendency_affinity,
            "raw_damage": raw_damage,
            "final_damage": damage,
            "defense_response": ({
                "type": defense_type,
                "roll": defense_roll,
                "succeeded": defense_succeeded,
                "martial_art_id": defense_martial_art_id,
                "technique_id": defense_technique_id,
                "ap_spent": response_ap_spent,
            } if defense_type is not None else None),
        }],
        result=action.result,
    )
    updated_state = GameState.model_validate({
        **intermediate.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
        "combat_encounters": [
            updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump()
            for item in intermediate.combat_encounters
        ],
        "combat_actions": [*intermediate.combat_actions, action.model_dump()],
        "events": [
            *intermediate.events,
            *([injury_event.model_dump()] if injury_event is not None else []),
            *([status_event.model_dump()] if status_event is not None else []),
            event.model_dump(),
        ],
    })
    return _advance_combat_round_statuses(updated_state, previous_encounter=encounter, updated_encounter=updated_encounter, occurred_at=occurred_at)



def attempt_status_recovery(
    state: GameState, *, encounter_id: str, character_id: str,
    condition_id: str, d100_roll: int, event_id: str,
    occurred_at: str, current_shijin: int,
) -> GameState:
    """Spend one AP to attempt recovery from one recorded status condition."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("status recovery time must match the current world clock")
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("status recovery event ID already exists")
    encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
    if encounter is None or encounter.status != "진행중":
        raise ValueError("active combat encounter not found")
    if encounter.current_actor_id != character_id:
        raise ValueError("it is not this character's turn")
    if character_id not in encounter.participant_ids:
        raise ValueError("status recovery actor is not a combat participant")
    characters = {character.character_id: character for character in _characters(state)}
    actor = characters[character_id]
    if any(
        characters[participant_id].hp is None or characters[participant_id].hp <= 0
        for participant_id in encounter.participant_ids
    ):
        raise ValueError("all combat participants must have positive HP during status recovery")
    if actor.hp is None or actor.hp <= 0 or _has_incapacitating_injury(actor):
        raise ValueError("an incapacitated character cannot attempt status recovery")
    conditions = list(actor.status_conditions)
    index = next(
        (i for i, condition in enumerate(conditions)
         if isinstance(condition, dict) and condition.get("condition_id") == condition_id),
        None,
    )
    if index is None:
        raise ValueError("unknown structured status condition")
    condition = dict(conditions[index])
    failed_attempts = condition.get("failed_recovery_attempts", 0)
    if isinstance(failed_attempts, bool) or not isinstance(failed_attempts, int) or failed_attempts < 0:
        raise ValueError("failed_recovery_attempts must be a non-negative integer")
    status_effects = calculate_status_effects(actor)
    recovery_ap = encounter.ap_remaining[character_id] - status_effects["ap_cost_increase"]
    if recovery_ap < 1:
        raise ValueError("insufficient AP for status recovery after status effects")
    resolution = resolve_status_recovery_attempt(
        current_ap=recovery_ap,
        failed_attempts=failed_attempts,
        d100_roll=d100_roll,
    )
    if resolution.succeeded:
        conditions.pop(index)
    else:
        condition["failed_recovery_attempts"] = resolution.failed_attempts
        conditions[index] = condition
    updated_actor = actor.model_copy(update={"status_conditions": conditions})
    player, npcs = _replace_character(state, updated_actor)
    ap_remaining = dict(encounter.ap_remaining)
    ap_remaining[character_id] = resolution.remaining_ap
    next_round, next_actor, ap_remaining = _next_turn(
        encounter, ap_remaining, incapacitated_ids=_incapacitated_character_ids(state)
    )
    updated_encounter = encounter.model_copy(update={
        "ap_remaining": ap_remaining,
        "round_number": next_round,
        "current_actor_id": next_actor,
    })
    event = EventRecord(
        event_id=event_id, occurred_at=occurred_at,
        location=encounter.location_id,
        cause=f"{actor.name}의 상태 회복 시도",
        related_entities=[encounter_id, character_id, condition_id],
        event_type="상태 회복 시도",
        conditions={
            "condition_id": condition_id,
            "success_chance_percent": resolution.success_chance_percent,
            "d100_roll": d100_roll,
            "failed_attempts_before": failed_attempts,
            "failed_attempts_after": resolution.failed_attempts,
            "ap_spent": 1 + status_effects["ap_cost_increase"],
        },
        result="상태 이상 회복 성공" if resolution.succeeded else "상태 이상 회복 실패",
    )
    updated_state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
        "combat_encounters": [
            updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump()
            for item in state.combat_encounters
        ],
        "events": [*state.events, event.model_dump()],
    })
    return _advance_combat_round_statuses(updated_state, previous_encounter=encounter, updated_encounter=updated_encounter, occurred_at=occurred_at)


__all__ = ["start_combat_encounter", "resolve_attack_action", "attempt_status_recovery"]

def resolve_status_recovery_action(
    state: GameState,
    *,
    encounter_id: str,
    character_id: str,
    condition_id: str,
    d100_roll: int,
    event_id: str,
    occurred_at: str,
    current_shijin: int,
) -> GameState:
    """Spend one AP to attempt canonical recovery of one active status condition."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("status recovery time must match the current world clock")
    from app.domain.calendar import format_world_datetime
    if occurred_at != format_world_datetime(current_shijin):
        raise ValueError("status recovery timestamp must match the canonical world clock")
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("status recovery event ID already exists")

    encounter = next((item for item in state.combat_encounters if item.encounter_id == encounter_id), None)
    if encounter is None or encounter.status != "진행중" or encounter.current_actor_id != character_id:
        raise ValueError("status recovery requires the character's active combat turn")
    if character_id not in encounter.participant_ids:
        raise ValueError("status recovery actor must participate in this encounter")
    character = next((item for item in _characters(state) if item.character_id == character_id), None)
    if character is None or character.hp is None or character.hp <= 0 or _has_incapacitating_injury(character):
        raise ValueError("an incapacitated or defeated character cannot recover a status condition")

    conditions = list(character.status_conditions)
    condition_index = next(
        (
            index for index, raw in enumerate(conditions)
            if (raw.get("condition_id") if isinstance(raw, dict) else getattr(raw, "condition_id", None)) == condition_id
        ),
        None,
    )
    if condition_index is None:
        raise ValueError("unknown active status condition")
    condition = StatusConditionRecord.model_validate(conditions[condition_index])
    resolution = resolve_status_recovery_attempt(
        current_ap=encounter.ap_remaining[character_id],
        failed_attempts=condition.failed_recovery_attempts,
        d100_roll=d100_roll,
    )
    if resolution.succeeded:
        conditions.pop(condition_index)
    else:
        conditions[condition_index] = condition.model_copy(update={
            "failed_recovery_attempts": resolution.failed_attempts,
        }).model_dump()

    updated_character = character.model_copy(update={"status_conditions": conditions})
    player, npcs = _replace_character(state, updated_character)
    ap_remaining = dict(encounter.ap_remaining)
    ap_remaining[character_id] = resolution.remaining_ap
    living_ids = {
        item.character_id for item in ([player] if player is not None else []) + npcs
        if item.hp is not None and item.hp > 0
    }
    next_round, next_actor, ap_remaining = _next_turn(
        encounter, ap_remaining, living_ids, _incapacitated_character_ids(
            GameState.model_validate({
                **state.model_dump(),
                "player": player.model_dump() if player is not None else None,
                "npcs": [item.model_dump() for item in npcs],
            })
        ),
    )
    updated_encounter = encounter.model_copy(update={
        "ap_remaining": ap_remaining,
        "round_number": next_round,
        "current_actor_id": next_actor,
    })
    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=encounter.location_id,
        cause=f"{character.name}의 {condition.name} 상태 회복 시도",
        related_entities=[encounter_id, character_id, condition_id],
        actor_id=character_id,
        event_type="상태 회복",
        conditions={
            "condition_id": condition_id,
            "d100_roll": d100_roll,
            "success_chance_percent": resolution.success_chance_percent,
            "succeeded": resolution.succeeded,
            "failed_attempts_before": condition.failed_recovery_attempts,
            "failed_attempts_after": resolution.failed_attempts,
            "ap_spent": 1,
        },
        result=(
            f"{condition.name} 상태 회복 성공"
            if resolution.succeeded else f"{condition.name} 상태 회복 실패"
        ),
    )
    updated = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [item.model_dump() for item in npcs],
        "combat_encounters": [
            updated_encounter.model_dump() if item.encounter_id == encounter_id else item.model_dump()
            for item in state.combat_encounters
        ],
        "events": [*state.events, event.model_dump()],
    })
    return _advance_combat_round_statuses(
        updated,
        previous_encounter=encounter,
        updated_encounter=updated_encounter,
        occurred_at=occurred_at,
    )

