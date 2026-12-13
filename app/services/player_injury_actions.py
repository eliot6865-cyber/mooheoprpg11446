"""Authenticated player actions for evidence-backed injury treatment."""

from uuid import uuid4

from app.domain.models import EventRecord, GameState, InjuryRecord
from app.domain.calendar import format_world_datetime
from app.services.injuries import begin_injury_treatment, complete_injury_treatment


_MEDICAL_OCCUPATION_TERMS = ("의원", "의술", "의방", "약방", "의사")


def _location_id(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        location_id = value.get("location_id")
        return location_id if isinstance(location_id, str) else None
    return None


def _occupation_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(str(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return " ".join(str(item) for item in value)
    return ""


def _has_active_incapacitating_injury(character) -> bool:
    for raw in character.injuries:
        if not isinstance(raw, dict) or not raw.get("injury_id"):
            continue
        injury = InjuryRecord.model_validate(raw)
        if injury.incapacitated and injury.status in {"진행중", "치료중", "영구"}:
            return True
    return False


class PlayerInjuryActions:
    """Expose only player-owned injury actions backed by a co-located medical NPC."""

    def __init__(self, session):
        self._session = session

    @staticmethod
    def _player_id(state: GameState) -> str:
        if state.player is None:
            raise ValueError("player character has not been created")
        return state.player.character_id

    def record_medical_treatment_condition(
        self,
        injury_id: str,
        condition: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Ask a present medical NPC to perform one declared treatment prerequisite."""
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            player = state.player
            location_id = _location_id(player.location)
            if not location_id:
                raise ValueError("player must have a known location for medical treatment")
            if any(
                item.player_id == player_id and item.status == "이동중"
                for item in state.player_travels
            ):
                raise ValueError("player cannot receive treatment while traveling")
            if any(
                item.status == "진행중" and player_id in item.participant_ids
                for item in state.combat_encounters
            ):
                raise ValueError("player cannot receive treatment during active combat")

            injury_index = next(
                (
                    index for index, raw in enumerate(player.injuries)
                    if isinstance(raw, dict) and raw.get("injury_id") == injury_id
                ),
                None,
            )
            if injury_index is None:
                raise ValueError("structured player injury not found")
            injury = InjuryRecord.model_validate(player.injuries[injury_index])
            if injury.status != "진행중":
                raise ValueError("only an untreated active injury can receive medical prerequisites")
            if condition not in injury.treatment_conditions:
                raise ValueError("treatment condition is not declared for this injury")
            if condition in injury.satisfied_treatment_conditions:
                raise ValueError("treatment condition has already been recorded")

            available_doctors = []
            for npc in state.npcs:
                if _location_id(npc.location) != location_id:
                    continue
                occupation = _occupation_text(npc.occupation)
                if not any(term in occupation for term in _MEDICAL_OCCUPATION_TERMS):
                    continue
                if isinstance(npc.hp, int) and npc.hp <= 0:
                    continue
                if isinstance(npc.life_status, str) and npc.life_status in {"사망", "사망 확정"}:
                    continue
                if _has_active_incapacitating_injury(npc):
                    continue
                if any(
                    travel.npc_id == npc.character_id and travel.status == "이동중"
                    for travel in state.npc_travels
                ):
                    continue
                if any(
                    encounter.status == "진행중" and npc.character_id in encounter.participant_ids
                    for encounter in state.combat_encounters
                ):
                    continue
                available_doctors.append((npc.character_id, npc, occupation))
            if not available_doctors:
                raise ValueError("no available medical NPC is present at the player's location")
            _, doctor, doctor_occupation = sorted(available_doctors, key=lambda item: item[0])[0]

            known_character_ids = {player_id, *(item.character_id for item in state.npcs)}
            duplicate = any(
                event.event_type == condition
                and event.actor_id in known_character_ids
                and player_id in event.related_entities
                and injury_id in event.related_entities
                and event.information_visibility != "비공개"
                for event in state.events
            )
            if duplicate:
                raise ValueError("medical treatment condition evidence already exists")

            event_id = f"injury-medical-condition:{uuid4()}"
            event = EventRecord(
                event_id=event_id,
                occurred_at=format_world_datetime(state.world_tick_shijin),
                location=location_id,
                cause=f"{doctor.name}의 {player.name} 부상 치료",
                related_entities=[player_id, injury_id, doctor.character_id],
                actor_id=doctor.character_id,
                event_type=condition,
                conditions={
                    "patient_id": player_id,
                    "injury_id": injury_id,
                    "doctor_id": doctor.character_id,
                    "doctor_occupation": doctor_occupation,
                    "treatment_condition": condition,
                },
                result=f"{doctor.name}이 {condition}을 시행",
                witnesses=[player_id],
                information_visibility="공개",
            )
            updated_injuries = list(player.injuries)
            updated_injuries[injury_index] = injury.model_copy(update={
                "satisfied_treatment_conditions": [
                    *injury.satisfied_treatment_conditions,
                    condition,
                ],
            }).model_dump()
            updated_player = player.model_copy(update={"injuries": updated_injuries})
            return GameState.model_validate({
                **state.model_dump(),
                "player": updated_player.model_dump(),
                "events": [*state.events, event.model_dump()],
            })

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def use_treatment_item(
        self,
        injury_id: str,
        condition: str,
        item_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Consume one held, co-located item whose explicit effect grants this treatment condition."""
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            player = state.player
            location_id = _location_id(player.location)
            if not location_id:
                raise ValueError("player must have a known location for medical treatment")
            if any(item.player_id == player_id and item.status == "이동중" for item in state.player_travels):
                raise ValueError("player cannot use treatment items while traveling")
            if any(item.status == "진행중" and player_id in item.participant_ids for item in state.combat_encounters):
                raise ValueError("player cannot use treatment items during active combat")
            injury_index = next(
                (i for i, raw in enumerate(player.injuries)
                 if isinstance(raw, dict) and raw.get("injury_id") == injury_id),
                None,
            )
            if injury_index is None:
                raise ValueError("structured player injury not found")
            injury = InjuryRecord.model_validate(player.injuries[injury_index])
            if injury.status != "진행중":
                raise ValueError("only an untreated active injury can receive treatment items")
            if condition not in injury.treatment_conditions:
                raise ValueError("treatment condition is not declared for this injury")
            if condition in injury.satisfied_treatment_conditions:
                raise ValueError("treatment condition has already been recorded")
            item_index = next((i for i, item in enumerate(state.items) if item.item_id == item_id), None)
            if item_index is None:
                raise ValueError("unknown treatment item")
            item = state.items[item_index]
            if item.holder_id != player_id:
                raise ValueError("player must currently hold the treatment item")
            if item.owner_id not in {None, player_id}:
                raise ValueError("player must own or be authorized to use the treatment item")
            if _location_id(item.current_location) != location_id:
                raise ValueError("treatment item must be at the player's current location")
            if not item.acquisition_event_id:
                raise ValueError("treatment item acquisition evidence is missing")
            acquisition = next(
                (event for event in state.events if event.event_id == item.acquisition_event_id),
                None,
            )
            if (
                acquisition is None
                or acquisition.information_visibility == "비공개"
                or item.item_id not in acquisition.related_entities
                or (player_id not in acquisition.related_entities and player_id not in acquisition.witnesses)
            ):
                raise ValueError("treatment item acquisition evidence is invalid")
            effect = item.effect
            supported = effect.get("treatment_conditions") if isinstance(effect, dict) else None
            if not isinstance(supported, list) or condition not in supported:
                raise ValueError("item effect does not explicitly support this treatment condition")
            if not all(isinstance(value, str) and value.strip() for value in supported):
                raise ValueError("item treatment condition metadata is invalid")
            doctors = [
                npc for npc in state.npcs
                if _location_id(npc.location) == location_id
                and any(term in _occupation_text(npc.occupation) for term in _MEDICAL_OCCUPATION_TERMS)
                and not (isinstance(npc.hp, int) and npc.hp <= 0)
                and not (isinstance(npc.life_status, str) and npc.life_status in {"사망", "사망 확정"})
                and not _has_active_incapacitating_injury(npc)
                and not any(t.npc_id == npc.character_id and t.status == "이동중" for t in state.npc_travels)
                and not any(e.status == "진행중" and npc.character_id in e.participant_ids for e in state.combat_encounters)
            ]
            if not doctors:
                raise ValueError("no available medical NPC is present at the player's location")
            doctor = sorted(doctors, key=lambda npc: npc.character_id)[0]
            complication = injury.effects.get("complication")
            removes_complications = effect.get("removes_complications", [])
            if not isinstance(removes_complications, list) or any(
                not isinstance(value, str) or value not in {"출혈", "내상", "장기 손상"}
                for value in removes_complications
            ) or len(removes_complications) != len(set(removes_complications)):
                raise ValueError("treatment item complication metadata is invalid")
            if removes_complications and complication not in removes_complications:
                raise ValueError("treatment item does not explicitly treat this injury complication")
            updated_effects = dict(injury.effects)
            if complication in removes_complications:
                updated_effects["complication"] = None
            hp_restore = effect.get("hp_restore", 0)
            mp_restore = effect.get("mp_restore", 0)
            for label, amount in (("hp_restore", hp_restore), ("mp_restore", mp_restore)):
                if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                    raise ValueError(f"treatment item {label} must be a non-negative integer")
            if hp_restore and (player.hp is None or player.max_hp is None):
                raise ValueError("player HP and max HP must be known to apply this treatment item")
            if mp_restore and (player.mp is None or player.max_mp is None):
                raise ValueError("player MP and max MP must be known to apply this treatment item")
            actual_hp_restore = min(hp_restore, player.max_hp - player.hp) if hp_restore else 0
            actual_mp_restore = min(mp_restore, player.max_mp - player.mp) if mp_restore else 0
            healed_player = player.model_copy(update={
                "hp": player.hp + actual_hp_restore if player.hp is not None else None,
                "mp": player.mp + actual_mp_restore if player.mp is not None else None,
            })
            event = EventRecord(
                event_id=f"injury-treatment-item:{uuid4()}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                location=location_id,
                cause=f"{doctor.name}이 {item.name}을 사용해 {condition} 시행",
                related_entities=[player_id, injury_id, doctor.character_id, item.item_id],
                actor_id=doctor.character_id,
                event_type=condition,
                conditions={
                    "patient_id": player_id,
                    "injury_id": injury_id,
                    "doctor_id": doctor.character_id,
                    "item_id": item.item_id,
                    "item_name": item.name,
                    "quantity_consumed": 1,
                    "treatment_condition": condition,
                    "hp_restored": actual_hp_restore,
                    "mp_restored": actual_mp_restore,
                    "complication_removed": complication if complication in removes_complications else None,
                },
                result=f"{doctor.name}이 {item.name}을 1개 사용하여 {condition} 시행",
                witnesses=[player_id],
                information_visibility="공개",
            )
            updated_items = list(state.items)
            if item.quantity == 1:
                updated_items.pop(item_index)
            else:
                updated_items[item_index] = item.model_copy(update={"quantity": item.quantity - 1})
            updated_injuries = list(player.injuries)
            updated_injuries[injury_index] = injury.model_copy(update={
                "satisfied_treatment_conditions": [*injury.satisfied_treatment_conditions, condition],
                "effects": updated_effects,
            }).model_dump()
            updated_player = healed_player.model_copy(update={"injuries": updated_injuries})
            return GameState.model_validate({
                **state.model_dump(),
                "player": updated_player.model_dump(),
                "items": [item.model_dump() for item in updated_items],
                "events": [*state.events, event.model_dump()],
            })
        return self._session.apply(transition, expected_world_tick=expected_world_tick)

    def complete_treatment(
        self,
        injury_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Complete treatment only after the canonical severity duration and a local physician check."""
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            player = state.player
            location_id = _location_id(player.location)
            if not location_id:
                raise ValueError("player must have a known location for medical treatment")
            if any(
                item.player_id == player_id and item.status == "이동중"
                for item in state.player_travels
            ):
                raise ValueError("player cannot complete treatment while traveling")
            if any(
                item.status == "진행중" and player_id in item.participant_ids
                for item in state.combat_encounters
            ):
                raise ValueError("player cannot complete treatment during active combat")
            available_doctor = any(
                _location_id(npc.location) == location_id
                and any(term in _occupation_text(npc.occupation) for term in _MEDICAL_OCCUPATION_TERMS)
                and not (isinstance(npc.hp, int) and npc.hp <= 0)
                and not (isinstance(npc.life_status, str) and npc.life_status in {"사망", "사망 확정"})
                and not _has_active_incapacitating_injury(npc)
                and not any(travel.npc_id == npc.character_id and travel.status == "이동중" for travel in state.npc_travels)
                and not any(encounter.status == "진행중" and npc.character_id in encounter.participant_ids for encounter in state.combat_encounters)
                for npc in state.npcs
            )
            if not available_doctor:
                raise ValueError("no available medical NPC is present at the player's location")
            return complete_injury_treatment(
                state,
                character_id=player_id,
                injury_id=injury_id,
                event_id=f"injury-treatment-complete:{uuid4()}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def begin_treatment(
        self,
        injury_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Begin treatment only after the server verifies every declared condition."""
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            if any(
                item.player_id == player_id and item.status == "이동중"
                for item in state.player_travels
            ):
                raise ValueError("player cannot begin treatment while traveling")
            if any(
                item.status == "진행중" and player_id in item.participant_ids
                for item in state.combat_encounters
            ):
                raise ValueError("player cannot begin treatment during active combat")
            location_id = _location_id(state.player.location)
            if not location_id:
                raise ValueError("player must have a known location for medical treatment")
            available_doctor = any(
                _location_id(npc.location) == location_id
                and any(term in _occupation_text(npc.occupation) for term in _MEDICAL_OCCUPATION_TERMS)
                and not (isinstance(npc.hp, int) and npc.hp <= 0)
                and not (isinstance(npc.life_status, str) and npc.life_status in {"사망", "사망 확정"})
                and not _has_active_incapacitating_injury(npc)
                and not any(travel.npc_id == npc.character_id and travel.status == "이동중" for travel in state.npc_travels)
                and not any(encounter.status == "진행중" and npc.character_id in encounter.participant_ids for encounter in state.combat_encounters)
                for npc in state.npcs
            )
            if not available_doctor:
                raise ValueError("no available medical NPC is present at the player's location")
            return begin_injury_treatment(
                state,
                character_id=player_id,
                injury_id=injury_id,
                event_id=f"injury-treatment-start:{uuid4()}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )


__all__ = ["PlayerInjuryActions"]
