"""Player-facing read models that expose only the viewer's own and known state.

These projections are pure: they never mutate GameState, infer hidden facts,
or make information public merely because it exists in the save.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.domain.models import GameState
from app.domain.calendar import format_world_datetime
from app.services.encumbrance import calculate_encumbrance


def _json(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _require_player(state: GameState) -> str:
    if state.player is None:
        raise ValueError("player character has not been created")
    return state.player.character_id


def get_player_dashboard(state: GameState) -> dict[str, Any]:
    """Return the player's own status and immediate gameplay counters."""
    player_id = _require_player(state)
    player = state.player
    held_items = [item for item in state.items if item.holder_id == player_id]
    owned_items = [item for item in state.items if item.owner_id == player_id]
    participations = [
        item for item in state.quest_participations
        if item.character_id == player_id
    ]
    active_encounters = [
        item for item in state.combat_encounters
        if player_id in item.participant_ids and item.status == "진행중"
    ]
    character_view = _json(player)
    # These internal character ledgers have dedicated, narrower projections.
    # Keeping them out of the dashboard prevents bypassing their visibility rules.
    for private_field in ("relationships", "known_information", "secrets", "schedule"):
        character_view.pop(private_field, None)
    return {
        "character": character_view,
        "encumbrance": calculate_encumbrance(player, state.items),
        "world_clock": {
            "tick": state.world_tick_shijin,
            "datetime": format_world_datetime(state.world_tick_shijin),
        },
        "inventory": {
            "held_stack_count": len(held_items),
            "held_item_quantity": sum(item.quantity for item in held_items),
            "owned_stack_count": len(owned_items),
            "owned_elsewhere_stack_count": sum(
                1 for item in owned_items if item.holder_id != player_id
            ),
        },
        "quests": {
            "active": sum(item.status in {"수락", "진행중"} for item in participations),
            "completed": sum(item.status == "완료" for item in participations),
            "abandoned_or_failed": sum(item.status in {"포기", "실패"} for item in participations),
        },
        "active_combat_count": len(active_encounters),
    }


def get_player_inventory(state: GameState) -> dict[str, list[dict[str, Any]]]:
    """Separate ownership/custody and show non-private history of relevant items."""
    player_id = _require_player(state)
    held = [item for item in state.items if item.holder_id == player_id]
    owned_elsewhere = [
        item for item in state.items
        if item.owner_id == player_id and item.holder_id != player_id
    ]
    items_by_id = {item.item_id: item for item in state.items}
    relevant_item_ids = {
        item.item_id for item in state.items
        if item.owner_id == player_id or item.holder_id == player_id
    }
    # Keep an item's history visible after it leaves the player's custody when
    # the player was a party or witness to one of its recorded transfers.
    relevant_item_ids.update(
        item_id
        for event in state.events
        if event.event_type == "물품 소유·보유 상태 변경"
        and (player_id in event.related_entities or player_id in event.witnesses)
        for item_id in event.related_entities
        if item_id in items_by_id
    )
    transfer_history = []
    for item_id in sorted(relevant_item_ids):
        item = items_by_id[item_id]
        for event in state.events:
            if event.information_visibility == "비공개":
                continue
            is_acquisition = event.event_id == item.acquisition_event_id
            is_transfer = (
                event.event_type == "물품 소유·보유 상태 변경"
                and item_id in event.related_entities
            )
            if is_acquisition or is_transfer:
                transfer_history.append({
                    "item_id": item_id,
                    "item_name": item.name,
                    "event": _json(event),
                })
    return {
        "held": [_json(item) for item in held],
        "owned_elsewhere": [_json(item) for item in owned_elsewhere],
        "transfer_history": transfer_history,
    }


def get_player_economy(state: GameState) -> dict[str, Any]:
    """Return the player's balance and only ledger/trade records involving them."""
    player_id = _require_player(state)
    transactions = [
        item for item in state.currency_transactions
        if player_id in {item.from_character_id, item.to_character_id}
    ]
    trades = [
        item for item in state.trades
        if player_id in {item.buyer_id, item.seller_id}
    ]
    offers = [
        item for item in state.trade_offers
        if player_id in {item.buyer_id, item.seller_id}
    ]
    return {
        "balance_wen": state.player.currency_wen,
        "transactions": [_json(item) for item in transactions],
        "completed_trades": [_json(item) for item in trades],
        "trade_offers": [_json(item) for item in offers],
    }


def get_player_quest_board(state: GameState) -> list[dict[str, Any]]:
    """Expose only still-open quests the player has personally learned about or accepted."""
    player_id = _require_player(state)
    def serialize(value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        if isinstance(value, list):
            return [serialize(item) for item in value]
        if isinstance(value, dict):
            return {key: serialize(item) for key, item in value.items()}
        return value

    known_quest_ids = {
        info.subject_id for info in state.information
        if info.visibility == "공개" and player_id in info.known_by
    }
    accepted_quest_ids = {
        item.quest_id for item in state.quest_participations
        if item.character_id == player_id
    }
    result = []
    for quest in sorted(state.quests, key=lambda item: item.quest_id):
        if (quest.quest_id not in known_quest_ids and quest.quest_id not in accepted_quest_ids) or quest.status in {"완료", "실패", "취소"}:
            continue
        participations = [
            item for item in state.quest_participations
            if item.quest_id == quest.quest_id and item.status in {"수락", "진행중", "완료"}
        ]
        notices = [
            info.summary for info in state.information
            if info.subject_id == quest.quest_id and info.visibility == "공개" and player_id in info.known_by
        ]
        result.append({
            "quest_id": quest.quest_id,
            "grade": quest.grade,
            "client": quest.client,
            "objective": quest.objective,
            "conditions": serialize(quest.conditions),
            "restrictions": serialize(quest.restrictions),
            "deadline": quest.deadline,
            "risk": serialize(quest.risk),
            "status": quest.status,
            "acceptance_mode": quest.acceptance_mode,
            "accepted_participant_count": len(participations),
            "public_notices": notices,
        })
    return result


def get_player_quest_journal(state: GameState) -> list[dict[str, Any]]:
    """Show only quests in which the player has a recorded participation."""
    player_id = _require_player(state)
    quests = {item.quest_id: item for item in state.quests}
    currency_claims = {
        item.quest_id: item for item in state.quest_reward_claims
        if item.character_id == player_id
    }
    item_claims = [
        item for item in state.quest_item_reward_claims
        if item.character_id == player_id
    ]
    result = []
    for participation in state.quest_participations:
        if participation.character_id != player_id:
            continue
        quest = quests.get(participation.quest_id)
        if quest is None:
            continue
        canonical_quest = _json(quest)
        # The player journal exposes the quest details relevant to this player's
        # participation, but not server-side cross-participant or scheduling data.
        # Reward visibility can include personalized or undiscovered unique rewards,
        # so the opaque reward payload is never exposed through this projection.
        quest_view = {
            key: canonical_quest[key]
            for key in (
                "quest_id",
                "grade",
                "client",
                "objective",
                "conditions",
                "restrictions",
                "deadline",
                "risk",
                "status",
                "acceptance_mode",
            )
        }
        result.append({
            "quest": quest_view,
            "participation": _json(participation),
            "currency_reward_claim": (
                _json(currency_claims[quest.quest_id])
                if quest.quest_id in currency_claims else None
            ),
            "item_reward_claims": [
                _json(claim) for claim in item_claims
                if claim.quest_id == quest.quest_id
            ],
        })
    return result




def get_player_character_codex(state: GameState) -> list[dict[str, Any]]:
    """Return only explicitly seeded public NPC profiles, never hidden character state."""
    _require_player(state)
    profiles = state.records_and_codex.get("public_npc_profiles", {})
    if not isinstance(profiles, dict):
        return []
    known_npcs = {npc.character_id: npc for npc in state.npcs}
    known_information = get_player_known_information(state)
    public_fields = ("alias", "reported_realm", "appearance_grade", "public_profile", "source")
    result = []
    for character_id, profile in profiles.items():
        if character_id not in known_npcs or not isinstance(profile, dict):
            continue
        entry = {"character_id": character_id, "name": known_npcs[character_id].name}
        entry.update({key: profile[key] for key in public_fields if key in profile})
        entry["known_information"] = [
            {
                "information_id": item["information_id"],
                "summary": item["summary"],
                "confidence": item["confidence"],
                "visibility": item["visibility"],
            }
            for item in known_information
            if item["subject_id"] == character_id
        ]
        result.append(entry)
    return sorted(result, key=lambda item: (item["name"], item["character_id"]))


def get_player_nearby_known_npcs(state: GameState) -> list[dict[str, Any]]:
    """Expose only already-known public NPC profiles physically at the player's location."""
    player_id = _require_player(state)
    player_location_id = _location_id_for_view(state.player.location)
    if player_location_id is None:
        return []
    known_profiles = {
        item["character_id"]: item
        for item in get_player_character_codex(state)
    }
    result = []
    for npc in state.npcs:
        if npc.character_id not in known_profiles:
            continue
        if _location_id_for_view(npc.location) != player_location_id:
            continue
        if (
            npc.life_status == "사망"
            or (
                isinstance(npc.life_status, dict)
                and npc.life_status.get("status") == "사망"
            )
        ):
            continue
        result.append(deepcopy(known_profiles[npc.character_id]))
    return sorted(result, key=lambda item: (item["name"], item["character_id"]))


def get_player_faction_codex(state: GameState) -> list[dict[str, Any]]:
    """Return public faction directory fields only; exclude private strength/assets."""
    _require_player(state)
    public_fields = ("name", "type", "base", "role", "source")
    player_id = _require_player(state)
    known_information = [
        _json(item) for item in state.information
        if item.subject_id in state.factions
        and (item.visibility == "공개" or player_id in item.known_by)
    ]
    result = []
    for faction_id, details in state.factions.items():
        if not isinstance(details, dict) or not isinstance(details.get("name"), str):
            continue
        result.append({
            "faction_id": faction_id,
            **{key: details[key] for key in public_fields if key in details},
            "known_information": [
                {
                    "information_id": item["information_id"],
                    "summary": item["summary"],
                    "confidence": item["confidence"],
                    "visibility": item["visibility"],
                }
                for item in known_information
                if item["subject_id"] == faction_id
            ],
        })
    return sorted(result, key=lambda item: (item["name"], item["faction_id"]))

def get_player_relationships(state: GameState) -> list[dict[str, Any]]:
    """Return only the player's own directed relationship assessments.

    NPC-to-player records can contain private internal feelings and are not
    disclosed merely because the player is the target of that relationship.
    """
    player_id = _require_player(state)
    return [
        _json(item) for item in state.relationships
        if item.subject_id == player_id
    ]


def get_player_family_history(state: GameState) -> list[dict[str, Any]]:
    """Return family membership and only lineage records directly involving the player."""
    player_id = _require_player(state)
    result = []
    for family in state.families:
        if player_id not in family.member_ids:
            continue
        result.append({
            "family_id": family.family_id,
            "name": family.name,
            "founder_id": family.founder_id,
            "head_id": family.head_id,
            "established_at_shijin": family.established_at_shijin,
            "marriages": [
                _json(item) for item in family.marriages
                if player_id in item.partner_ids
            ],
            "parent_child": [
                _json(item) for item in family.parent_child
                if player_id == item.child_id or player_id in item.parent_ids
            ],
            "succession_history": [
                _json(item) for item in family.succession_history
                if player_id in {item.predecessor_id, item.successor_id}
            ],
        })
    return result


def get_player_public_rumors(state: GameState) -> list[dict[str, Any]]:
    """Return public information the player knows or personally encountered."""
    player_id = _require_player(state)
    player_event_ids = {
        event.event_id for event in state.events
        if player_id in event.related_entities or player_id in event.witnesses
    }
    result = []
    for item in state.information:
        if item.visibility != "공개":
            continue
        if player_id not in item.known_by and item.source_event_id not in player_event_ids:
            continue
        projected = _json(item)
        projected.pop("known_by", None)
        result.append(projected)
    return result


def get_player_known_information(state: GameState) -> list[dict[str, Any]]:
    """Return only information explicitly known by the player, regardless of its visibility."""
    player_id = _require_player(state)
    result = []
    for item in state.information:
        if player_id not in item.known_by:
            continue
        projected = _json(item)
        # Knowing a fact does not reveal every other character who holds it.
        projected.pop("known_by", None)
        result.append(projected)
    return result



def get_player_opportunity_journal(state: GameState) -> list[dict[str, Any]]:
    """Return only opportunities the player discovered or has information about.

    Reward templates and other characters' discoveries/acquisitions are never
    exposed. A location is shown only after the player personally discovered
    or acquired that opportunity; information-only knowledge stays at the
    information summary level.
    """
    player_id = _require_player(state)
    known_information: dict[str, list[dict[str, Any]]] = {}
    for information in state.information:
        if player_id not in information.known_by:
            continue
        projected = _json(information)
        projected.pop("known_by", None)
        known_information.setdefault(information.subject_id, []).append(projected)

    result = []
    for opportunity in state.opportunities:
        own_discoveries = [
            discovery for discovery in opportunity.discoveries
            if discovery.character_id == player_id
        ]
        own_acquisition = (
            opportunity.acquisition
            if opportunity.acquisition is not None
            and opportunity.acquisition.character_id == player_id
            else None
        )
        information = known_information.get(opportunity.opportunity_id, [])
        if not own_discoveries and own_acquisition is None and not information:
            continue
        result.append({
            "opportunity_id": opportunity.opportunity_id,
            "knowledge_status": (
                "획득" if own_acquisition is not None
                else "발견" if own_discoveries
                else "정보 보유"
            ),
            "location_id": (
                opportunity.location_id
                if own_discoveries or own_acquisition is not None
                else None
            ),
            "discoveries": [_json(item) for item in own_discoveries],
            "acquisition": _json(own_acquisition) if own_acquisition is not None else None,
            "known_information": information,
        })
    return result




def get_player_combat_preparation(state: GameState) -> dict[str, Any]:
    """Return active player combat context and only opponent information already known."""
    player_id = _require_player(state)
    characters = {character.character_id: character for character in ([state.player] if state.player else []) + state.npcs}
    known_information = get_player_known_information(state)
    profiles = state.records_and_codex.get("public_npc_profiles", {})
    if not isinstance(profiles, dict):
        profiles = {}
    active_encounters = []
    for encounter in state.combat_encounters:
        if encounter.status != "진행중" or player_id not in encounter.participant_ids:
            continue
        opponent_ids = [item for item in encounter.participant_ids if item != player_id]
        opponents = []
        for opponent_id in opponent_ids:
            opponent = characters.get(opponent_id)
            if opponent is None:
                continue
            profile = profiles.get(opponent_id, {})
            public_profile = {}
            if isinstance(profile, dict):
                public_profile = {
                    key: profile[key]
                    for key in ("alias", "reported_realm", "appearance_grade", "public_profile")
                    if key in profile
                }
            player_side = encounter.side_by_participant.get(player_id, player_id)
            opponent_side = encounter.side_by_participant.get(opponent_id, opponent_id)
            combat_group = next(
                (group for group in encounter.combat_groups if opponent_id in group.participant_ids),
                None,
            )
            opponents.append({
                "character_id": opponent_id,
                "name": opponent.name,
                "side": "아군" if opponent_side == player_side else "적군",
                "is_defeated": opponent.hp is not None and opponent.hp <= 0,
                "is_current_actor": encounter.current_actor_id == opponent_id,
                "combat_group": None if combat_group is None else {
                    "group_id": combat_group.group_id,
                    "handling": combat_group.handling,
                    "member_count": len(combat_group.participant_ids),
                },
                "public_profile": public_profile,
                "known_information": [
                    {
                        "information_id": item["information_id"],
                        "summary": item["summary"],
                        "confidence": item["confidence"],
                        "visibility": item["visibility"],
                    }
                    for item in known_information
                    if item["subject_id"] == opponent_id
                ],
            })
        pending_response = None
        if encounter.pending_attack is not None and encounter.pending_attack.target_id == player_id:
            pending_response = {
                "attacker_id": encounter.pending_attack.actor_id,
                "martial_art_id": encounter.pending_attack.martial_art_id,
                "technique_id": encounter.pending_attack.technique_id,
                "response_required": True,
            }
        active_encounters.append({
            "encounter_id": encounter.encounter_id,
            "round_number": encounter.round_number,
            "location_id": encounter.location_id,
            "started_at_shijin": encounter.started_at_shijin,
            "current_actor_id": encounter.current_actor_id,
            "current_actor_name": characters[encounter.current_actor_id].name if encounter.current_actor_id in characters else None,
            "turn_order": list(encounter.turn_order),
            "participant_count": len(encounter.participant_ids),
            "combat_groups": [
                {
                    "group_id": group.group_id,
                    "side": "아군" if group.side_id == encounter.side_by_participant.get(player_id, player_id) else "적군",
                    "handling": group.handling,
                    "member_count": len(group.participant_ids),
                    "member_names": [characters[item].name for item in group.participant_ids if item in characters],
                }
                for group in encounter.combat_groups
            ],
            "is_player_turn": encounter.current_actor_id == player_id,
            "player_ap_per_round": encounter.ap_per_round[player_id],
            "player_ap_remaining": encounter.ap_remaining[player_id],
            "player_active_defense": deepcopy(encounter.active_defenses.get(player_id)),
            "player_passive_defense": deepcopy(encounter.passive_defenses.get(player_id)),
            "pending_response": pending_response,
            "opponents": opponents,
        })
    player = state.player
    return {
        "player": {
            "hp": player.hp,
            "max_hp": player.max_hp,
            "mp": player.mp,
            "max_mp": player.max_mp,
            "core_stats": dict(player.core_stats),
            "injuries": deepcopy(player.injuries),
            "status_conditions": deepcopy(player.status_conditions),
            "martial_arts": [
                {"martial_art_id": art.martial_art_id, "name": art.name}
                for art in player.martial_arts
            ],
        },
        "active_encounters": active_encounters,
    }

def get_player_combat_history(state: GameState) -> dict[str, list[dict[str, Any]]]:
    """Return only encounters/actions in which the player was a participant."""
    player_id = _require_player(state)
    encounters = [
        item for item in state.combat_encounters
        if player_id in item.participant_ids
    ]
    encounter_ids = {item.encounter_id for item in encounters}
    # A player-participated encounter is visible as a whole: include NPC-vs-NPC
    # actions that occurred in the same battle, not only actions targeting the player.
    actions = [
        item for item in state.combat_actions
        if item.encounter_id in encounter_ids
    ]
    group_action_summaries = []
    for encounter in encounters:
        encounter_actions = [
            action for action in actions
            if action.encounter_id == encounter.encounter_id
        ]
        for group in encounter.combat_groups:
            if group.handling != "집단":
                continue
            by_round: dict[int, list[Any]] = {}
            for action in encounter_actions:
                if action.actor_id in group.participant_ids:
                    by_round.setdefault(action.round_number, []).append(action)
            for round_number, group_actions in sorted(by_round.items()):
                ordered_actions = sorted(
                    group_actions,
                    key=lambda action: (action.occurred_at_shijin, action.action_id),
                )
                group_action_summaries.append({
                    "encounter_id": encounter.encounter_id,
                    "group_id": group.group_id,
                    "side_id": group.side_id,
                    "round_number": round_number,
                    "member_ids": list(group.participant_ids),
                    "acting_member_ids": list(dict.fromkeys(
                        action.actor_id for action in ordered_actions
                    )),
                    "target_ids": list(dict.fromkeys(
                        action.target_id for action in ordered_actions
                    )),
                    "action_ids": [action.action_id for action in ordered_actions],
                    "action_count": len(ordered_actions),
                    "total_damage": sum(action.damage for action in ordered_actions),
                    "total_ap_spent": sum(action.ap_spent for action in ordered_actions),
                    "total_mp_spent": sum(action.mp_spent for action in ordered_actions),
                    "member_results": [
                        {
                            "action_id": action.action_id,
                            "actor_id": action.actor_id,
                            "target_id": action.target_id,
                            "ap_spent": action.ap_spent,
                            "mp_spent": action.mp_spent,
                            "damage": action.damage,
                            "hit": action.hit,
                            "critical": action.critical,
                            "result": action.result,
                        }
                        for action in ordered_actions
                    ],
                })
    summaries = []
    for encounter in encounters:
        encounter_actions = [
            action for action in actions
            if action.encounter_id == encounter.encounter_id
        ]
        outcome = (
            "진행중" if encounter.status == "진행중"
            else "승리" if encounter.winner_id == player_id
            else "패배"
        )
        summaries.append({
            "encounter_id": encounter.encounter_id,
            "participant_ids": list(encounter.participant_ids),
            "location_id": encounter.location_id,
            "started_at_shijin": encounter.started_at_shijin,
            "rounds_elapsed": encounter.round_number,
            "status": encounter.status,
            "outcome": outcome,
            "winner_id": encounter.winner_id,
            "winner_side_id": encounter.winner_side_id,
            "combat_groups": [
                {
                    "group_id": group.group_id,
                    "side_id": group.side_id,
                    "handling": group.handling,
                    "participant_ids": list(group.participant_ids),
                }
                for group in encounter.combat_groups
            ],
            "action_count": len(encounter_actions),
            "player_damage_dealt": sum(
                action.damage for action in encounter_actions
                if action.actor_id == player_id
            ),
            "player_damage_received": sum(
                action.damage for action in encounter_actions
                if action.target_id == player_id
            ),
        })
    return {
        "summaries": summaries,
        "encounters": [_json(item) for item in encounters],
        "actions": [_json(item) for item in actions],
        "group_actions": group_action_summaries,
    }


def get_player_character_sheet(state: GameState) -> dict[str, Any]:
    """Project the player's own canonical identity, cultivation, and condition fields."""
    player = state.player
    _require_player(state)
    return {
        "identity": {
            "character_id": player.character_id,
            "name": player.name,
            "age": player.age,
            "birth_tick": player.birth_tick,
            "gender": player.gender,
            "origin": deepcopy(player.origin),
            "occupation": deepcopy(player.occupation),
            "faction": deepcopy(player.faction),
            "location": _player_location_for_view(player.location),
            "life_status": deepcopy(player.life_status),
            "personality": deepcopy(player.personality),
            "goals": deepcopy(player.goals),
        },
        "cultivation": {
            "talent": player.talent,
            "constitution": deepcopy(player.constitution),
            "yin_yang": deepcopy(player.yin_yang),
            "weapon_affinity": _json(player.weapon_affinity) if player.weapon_affinity else None,
            "weapon_affinities": [_json(item) for item in player.weapon_affinities],
            "realm": player.realm,
            "realm_stage": player.realm_stage,
            "hp": player.hp,
            "max_hp": player.max_hp,
            "mp": player.mp,
            "max_mp": player.max_mp,
            "meridians_dantian": deepcopy(player.meridians_dantian),
        },
        "growth": {
            "core_stats": dict(player.core_stats),
            "core_stat_xp": dict(player.xp),
            "insights": dict(player.insights),
            "insight_xp": dict(player.insight_xp),
        },
        "martial_arts": [_json(item) for item in player.martial_arts],
        "condition": {
            "injuries": deepcopy(player.injuries),
            "status_conditions": deepcopy(player.status_conditions),
        },
    }


def _player_location_for_view(location: Any) -> Any:
    """Expose a canonical location ID for legacy region/place-shaped saves."""
    projected = deepcopy(location)
    if isinstance(projected, dict) and not isinstance(projected.get("location_id"), str):
        place = projected.get("place")
        if isinstance(place, str):
            projected["location_id"] = place
    return projected


def _location_id_for_view(location: Any) -> str | None:
    if isinstance(location, str):
        return location
    if isinstance(location, dict):
        value = location.get("location_id")
        if isinstance(value, str):
            return value
        place = location.get("place")
        return place if isinstance(place, str) else None
    return None



def get_player_messages(state: GameState) -> list[dict[str, Any]]:
    """Return only the player's own outgoing or physically delivered incoming messages.

    Message payload references are expanded only when the player is the sender
    or the incoming message has actually been delivered. Undelivered messages
    to the player and all third-party messages remain hidden.
    """
    player_id = _require_player(state)
    known_information = {
        item["information_id"]: item
        for item in get_player_known_information(state)
    }
    result = []
    for message in state.npc_messages:
        is_sender = message.sender_id == player_id
        is_delivered_recipient = (
            message.recipient_id == player_id
            and message.sent
            and message.delivered_at_shijin is not None
        )
        if not is_sender and not is_delivered_recipient:
            continue
        information = [
            {
                "information_id": information_id,
                "summary": known_information[information_id]["summary"],
                "confidence": known_information[information_id]["confidence"],
                "visibility": known_information[information_id]["visibility"],
            }
            for information_id in message.information_ids
            if information_id in known_information
        ]
        result.append({
            "message_id": message.message_id,
            "sender_id": message.sender_id,
            "recipient_id": message.recipient_id,
            "route_id": message.route_id,
            "origin_location_id": message.origin_location_id,
            "destination_location_id": message.destination_location_id,
            "sent_at_shijin": message.sent_at_shijin,
            "arrival_at_shijin": message.arrival_at_shijin,
            "delivered_at_shijin": message.delivered_at_shijin,
            "status": (
                "전달 완료" if message.delivered_at_shijin is not None
                else "전달 대기" if message.sent
                else "발송 대기"
            ),
            "information": information,
        })
    return sorted(result, key=lambda item: (item["sent_at_shijin"], item["message_id"]))


def get_player_death_status(state: GameState) -> dict[str, Any] | None:
    """Expose only the authenticated player's own confirmed death record."""
    player_id = _require_player(state)
    death = next((item for item in state.deaths if item.character_id == player_id), None)
    life_status = state.player.life_status
    is_dead = (
        life_status == "사망"
        or (isinstance(life_status, dict) and life_status.get("status") == "사망")
        or death is not None
    )
    if not is_dead:
        return None
    return {
        "is_dead": True,
        "cause": death.cause if death is not None else (
            life_status.get("cause") if isinstance(life_status, dict) else "사망"
        ),
        "occurred_at_shijin": death.occurred_at_shijin if death is not None else (
            life_status.get("died_at_shijin") if isinstance(life_status, dict) else None
        ),
        "event_id": death.event_id if death is not None else (
            life_status.get("event_id") if isinstance(life_status, dict) else None
        ),
        "death_id": death.death_id if death is not None else None,
        "automatic_inheritance": False,
        "available_choices": ["end_run", "rollback_latest_verified_save"],
    }


def get_player_reputation_history(state: GameState) -> list[dict[str, Any]]:
    """Show only recorded reputation/fame events that explicitly involve the player."""
    player_id = _require_player(state)
    terms = ("명성", "별호", "평판", "악명", "범죄", "현상금", "수배")
    return [
        _json(event)
        for event in state.events
        if (
            any(term in event.event_type for term in terms)
            and event.information_visibility != "비공개"
            and (
                event.actor_id == player_id
                or player_id in event.related_entities
                or player_id in event.witnesses
            )
        )
    ]


def get_player_crafting_research_history(state: GameState) -> list[dict[str, Any]]:
    """Show only actual crafting/research events performed or witnessed by the player."""
    player_id = _require_player(state)
    terms = ("제작", "연구")
    return [
        _json(event)
        for event in state.events
        if (
            any(term in event.event_type for term in terms)
            and event.information_visibility != "비공개"
            and (
                event.actor_id == player_id
                or player_id in event.related_entities
                or player_id in event.witnesses
            )
        )
    ]


def get_player_read_model(state: GameState) -> dict[str, Any]:
    """Assemble the supported read-only player console from one validated state."""
    player_id = _require_player(state)
    relevant_event_ids = {
        action.event_id for action in state.combat_actions
        if player_id in {action.actor_id, action.target_id}
    }
    relevant_events = [
        event for event in state.events
        if (
            player_id in event.related_entities
            or player_id in event.witnesses
            or event.event_id in relevant_event_ids
        )
        # Explicitly private event records are not made visible by a
        # participant/witness link alone. Unknown legacy visibility values
        # remain unchanged until their canonical shape is defined.
        and event.information_visibility != "비공개"
    ]
    return {
        "player_death": get_player_death_status(state),
        "dashboard": get_player_dashboard(state),
        "character_sheet": get_player_character_sheet(state),
        "inventory": get_player_inventory(state),
        "economy": get_player_economy(state),
        "quest_board": get_player_quest_board(state),
        "quest_journal": get_player_quest_journal(state),
        "relationships": get_player_relationships(state),
        "character_codex": get_player_character_codex(state),
        "nearby_known_npcs": get_player_nearby_known_npcs(state),
        "faction_codex": get_player_faction_codex(state),
        "family_history": get_player_family_history(state),
        "known_information": get_player_known_information(state) + [
            {
                key: value for key, value in _json(item).items()
                if key != "known_by"
            }
            for item in state.information
            if item.visibility == "공개"
            and item.source_event_id in {
                event.event_id for event in state.events
                if player_id in event.related_entities or player_id in event.witnesses
            }
            and player_id not in item.known_by
        ],
        "messages": get_player_messages(state),
        "player_schedule": deepcopy(state.player.schedule),
        "public_rumors": get_player_public_rumors(state),
        "opportunity_journal": get_player_opportunity_journal(state),
        "combat_history": get_player_combat_history(state),
        "combat_preparation": get_player_combat_preparation(state),
        "reputation_history": get_player_reputation_history(state),
        "crafting_research_history": get_player_crafting_research_history(state),
        "chronicle": [_json(event) for event in relevant_events],
        "player_travel": [_json(item) for item in state.player_travels if item.player_id == player_id],
        "travel_destinations": [
            {"location_id": location_id, "route_count": sum(1 for route in state.travel_routes if route.origin_location_id == location_id)}
            for location_id in sorted({route.destination_location_id for route in state.travel_routes} | {route.origin_location_id for route in state.travel_routes})
            if location_id != _location_id_for_view(state.player.location)
        ],
        "direct_travel_destinations": [
            {
                "location_id": location_id,
                "route_count": sum(
                    1 for route in state.travel_routes
                    if route.origin_location_id == _location_id_for_view(state.player.location)
                    and route.destination_location_id == location_id
                ),
            }
            for location_id in sorted({
                route.destination_location_id
                for route in state.travel_routes
                if route.origin_location_id == _location_id_for_view(state.player.location)
            })
        ],
    }


__all__ = [
    "get_player_dashboard",
    "get_player_character_sheet",
    "get_player_inventory",
    "get_player_economy",
    "get_player_quest_board",
    "get_player_quest_journal",
    "get_player_relationships",
    "get_player_character_codex",
    "get_player_nearby_known_npcs",
    "get_player_faction_codex",
    "get_player_family_history",
    "get_player_known_information",
    "get_player_messages",
    "get_player_public_rumors",
    "get_player_opportunity_journal",
    "get_player_combat_history",
    "get_player_combat_preparation",
    "get_player_reputation_history",
    "get_player_crafting_research_history",
    "get_player_read_model",
    "get_player_death_status",
]
