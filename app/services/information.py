"""Same-location information sharing, rumor, distortion, and leak records."""

from app.domain.models import EventRecord, GameState
from app.domain.npc_models import InformationRecord, InformationTransmissionRecord, InformationTransmissionPlanRecord


def _location_id(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        location_id = value.get("location_id")
        return location_id if isinstance(location_id, str) else None
    return None


def _character_is_unable_to_act(state: GameState, character) -> bool:
    if character.hp is not None and character.hp <= 0:
        return True
    if any(
        (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
        and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
        for injury in character.injuries
    ):
        return True
    return any(
        encounter.status == "진행중" and character.character_id in encounter.participant_ids
        for encounter in state.combat_encounters
    )


def transmit_information(
    state: GameState,
    *,
    transmission_id: str,
    source_information_id: str,
    sender_id: str,
    recipient_id: str,
    mode: str,
    event_id: str,
    occurred_at: str,
    current_shijin: int,
    resulting_information_id: str | None = None,
    transmitted_summary: str | None = None,
    recipient_belief: str = "보류",
) -> GameState:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("information transmission must use the current world clock")
    if any(item.transmission_id == transmission_id for item in state.information_transmissions):
        raise ValueError("information transmission ID already exists")
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("information transmission event ID already exists")
    characters = ([state.player] if state.player is not None else []) + state.npcs
    by_id = {character.character_id: character for character in characters}
    sender, recipient = by_id.get(sender_id), by_id.get(recipient_id)
    if sender is None or recipient is None or sender_id == recipient_id:
        raise ValueError("information transmission requires two distinct known characters")
    if _character_is_unable_to_act(state, sender) or _character_is_unable_to_act(state, recipient):
        raise ValueError("incapacitated or fighting characters cannot directly transmit information")
    sender_location = _location_id(sender.location)
    if sender_location is None or sender_location != _location_id(recipient.location):
        raise ValueError("direct information transmission requires both characters at the same location")
    moving_character_ids = {
        travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
    } | {
        travel.player_id for travel in state.player_travels if travel.status == "이동중"
    }
    if sender_id in moving_character_ids or recipient_id in moving_character_ids:
        raise ValueError("characters in transit cannot directly transmit information")
    source = next((info for info in state.information if info.information_id == source_information_id), None)
    if source is None or sender_id not in source.known_by:
        raise ValueError("sender must already know the source information")
    if mode not in ("정확전달", "소문", "왜곡", "유출"):
        raise ValueError("unsupported information transmission mode")
    if mode == "유출" and source.visibility != "비공개":
        raise ValueError("leak mode is reserved for private information")
    if not occurred_at.strip():
        raise ValueError("information transmission timestamp must be non-empty")

    updated_information = list(state.information)
    if mode == "정확전달":
        if recipient_id in source.known_by:
            raise ValueError("recipient already knows this information")
        resulting_id = source.information_id
        result_info = InformationRecord(
            **{
                **source.model_dump(),
                "known_by": [*source.known_by, recipient_id],
            }
        )
        updated_information = [
            result_info if item.information_id == source_information_id else item
            for item in updated_information
        ]
    else:
        if not isinstance(resulting_information_id, str) or not resulting_information_id.strip():
            raise ValueError("rumor, distortion, and leak require a new information ID")
        if any(info.information_id == resulting_information_id for info in state.information):
            raise ValueError("resulting information ID already exists")
        if any(
            plan.status == "대기"
            and plan.transmission_id != transmission_id
            and plan.resulting_information_id == resulting_information_id
            for plan in state.information_transmission_plans
        ):
            raise ValueError("resulting information ID is reserved by another pending plan")
        if not isinstance(transmitted_summary, str) or not transmitted_summary.strip():
            raise ValueError("rumor, distortion, and leak require a transmitted summary")
        resulting_id = resulting_information_id
        confidence = "미검증" if mode == "왜곡" else "소문"
        result_info = InformationRecord(
            information_id=resulting_id,
            subject_id=source.subject_id,
            source_event_id=source.source_event_id,
            confidence=confidence,
            visibility=source.visibility,
            summary=transmitted_summary,
            known_by=[sender_id, recipient_id],
        )
        updated_information.append(result_info)

    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=sender_location,
        cause=f"정보 {mode}",
        related_entities=[transmission_id, sender_id, recipient_id],
        event_type="정보 전달",
        result=f"{sender_id} → {recipient_id}: {mode}",
        # This event records only the act of transmission, never the information ID or content.
        information_visibility="비공개" if mode == "유출" else "공개",
    )
    transmission = InformationTransmissionRecord(
        transmission_id=transmission_id,
        source_information_id=source_information_id,
        resulting_information_id=resulting_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        mode=mode,
        recipient_belief=recipient_belief,
        occurred_at_shijin=current_shijin,
        event_id=event_id,
    )
    updated_plans = [
        plan.model_copy(update={"status": "전달"}) if plan.transmission_id == transmission_id else plan
        for plan in state.information_transmission_plans
    ]
    return GameState.model_validate({
        **state.model_dump(),
        "information": [info.model_dump() for info in updated_information],
        "information_transmissions": [*state.information_transmissions, transmission.model_dump()],
        "information_transmission_plans": [plan.model_dump() for plan in updated_plans],
        "events": [*state.events, event.model_dump()],
    })


def create_information_transmission_plan(
    state: GameState,
    *,
    plan_id: str,
    transmission_id: str,
    sender_id: str,
    recipient_id: str,
    source_information_id: str,
    mode: str,
    plan_event_id: str,
    transmission_event_id: str,
    occurred_at: str,
    current_shijin: int,
    resulting_information_id: str | None = None,
    transmitted_summary: str | None = None,
    recipient_belief: str = "보류",
) -> GameState:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("information plan must use the current world clock")
    if any(plan.plan_id == plan_id for plan in state.information_transmission_plans):
        raise ValueError("information plan ID already exists")
    if any(item.transmission_id == transmission_id for item in state.information_transmissions) or any(
        plan.transmission_id == transmission_id for plan in state.information_transmission_plans
    ):
        raise ValueError("information transmission ID already exists or is reserved")
    reserved_plan_events = {plan.plan_event_id for plan in state.information_transmission_plans}
    reserved_transmission_events = {plan.transmission_event_id for plan in state.information_transmission_plans}
    used_event_ids = {event.event_id for event in state.events} | reserved_plan_events | reserved_transmission_events
    if plan_event_id == transmission_event_id or plan_event_id in used_event_ids:
        raise ValueError("information plan event ID is invalid or already used")
    if transmission_event_id in used_event_ids:
        raise ValueError("information transmission event ID is already used")
    characters = ([state.player] if state.player is not None else []) + state.npcs
    by_id = {character.character_id: character for character in characters}
    if sender_id not in {npc.character_id for npc in state.npcs} or recipient_id not in by_id:
        raise ValueError("information plan requires a known NPC sender and known recipient")
    if sender_id == recipient_id:
        raise ValueError("information plan requires distinct sender and recipient")
    if _character_is_unable_to_act(state, by_id[sender_id]):
        raise ValueError("incapacitated or fighting NPCs cannot create information plans")
    source = next((info for info in state.information if info.information_id == source_information_id), None)
    if source is None or sender_id not in source.known_by:
        raise ValueError("information plan sender must know the source information")
    if mode not in ("정확전달", "소문", "왜곡", "유출"):
        raise ValueError("unsupported information transmission mode")
    if mode == "유출" and source.visibility != "비공개":
        raise ValueError("leak plans are reserved for private information")
    if mode == "정확전달" and recipient_id in source.known_by:
        raise ValueError("recipient already knows this information")
    if mode == "정확전달":
        if resulting_information_id not in (None, source_information_id) or transmitted_summary is not None:
            raise ValueError("accurate information plans must retain the source information")
    else:
        if not isinstance(resulting_information_id, str) or not resulting_information_id.strip():
            raise ValueError("rumor, distortion, and leak plans require a new information ID")
        if not isinstance(transmitted_summary, str) or not transmitted_summary.strip():
            raise ValueError("rumor, distortion, and leak plans require a transmitted summary")
        if resulting_information_id == source_information_id or any(
            info.information_id == resulting_information_id for info in state.information
        ):
            raise ValueError("resulting information ID already exists")
        if any(
            plan.resulting_information_id == resulting_information_id
            for plan in state.information_transmission_plans
        ):
            raise ValueError("resulting information ID is already reserved by another plan")
    plan = InformationTransmissionPlanRecord(
        plan_id=plan_id,
        transmission_id=transmission_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        source_information_id=source_information_id,
        mode=mode,
        resulting_information_id=resulting_information_id,
        transmitted_summary=transmitted_summary,
        recipient_belief=recipient_belief,
        created_at_shijin=current_shijin,
        plan_event_id=plan_event_id,
        transmission_event_id=transmission_event_id,
        status="대기",
    )
    event = EventRecord(
        event_id=plan_event_id,
        occurred_at=occurred_at,
        location=_location_id(by_id[sender_id].location),
        cause="NPC 정보 전달 계획",
        related_entities=[plan_id, sender_id, recipient_id],
        event_type="정보 전달 계획",
        result=mode,
        # The plan event exposes only the action and participants, not the source ID.
        information_visibility="비공개" if mode == "유출" else "공개",
    )
    return GameState.model_validate({
        **state.model_dump(),
        "information_transmission_plans": [
            *state.information_transmission_plans, plan.model_dump(),
        ],
        "events": [*state.events, event.model_dump()],
    })


__all__ = ["transmit_information", "create_information_transmission_plan"]
