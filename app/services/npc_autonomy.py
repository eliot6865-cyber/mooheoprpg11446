"""Deterministic NPC travel, message delivery, and opportunity state services.

Travel uses only stored route records and deterministic path selection. Goal
and event IDs are derived from existing canonical IDs; calendar timestamps and
explicit scenario preconditions remain caller-supplied. No travel speed is
invented by these services.
"""
import heapq
import hashlib
import secrets
from decimal import Decimal

from app.domain.calendar import format_world_datetime
from app.domain.models import CharacterRecord, EventRecord, GameState, ItemRecord
from app.services.family import create_family, record_marriage
from app.services.life import advance_character_ages
from app.services.quests import (
    accept_quest as accept_npc_quest,
    update_quest_participation,
    finalize_quest,
)
from app.services.quest_evidence import evaluate_quest_objective
from app.services.trading import settle_item_trade
from app.domain.npc_models import (
    InformationRecord,
    NpcMessageRecord,
    NpcTravelRecord,
    PlayerTravelRecord,
    OpportunityAcquisitionRecord,
    OpportunityDiscoveryRecord,
    OpportunityRecord,
    TravelRouteRecord,
    calculate_travel_progress,
    NpcScheduleRecord,
    ScheduleExecutionRecord,
    NpcGoalRecord,
)


def _replace_state(state: GameState, **updates) -> GameState:
    payload = state.model_dump()
    payload.update(updates)
    return GameState.model_validate(payload)


def _location_id(location) -> str | None:
    if isinstance(location, str):
        return location
    if isinstance(location, dict):
        value = location.get("location_id")
        if isinstance(value, str):
            return value
    return None


NPC_MARRIAGE_MIN_AGE = 16
NPC_MARRIAGE_MUTUAL_AFFECTION_THRESHOLD = 80

# Canonical factions whose established roles include intelligence networks,
# information organizations, or information trading.
NPC_INFORMATION_NETWORK_FACTIONS = frozenset({
    "kunlun",
    "beggars_guild",
    "hyunmyeong_cult",
    "blood_shadow_tower",
    "seven_star_merchant",
})


def _npc_faction_id(npc: CharacterRecord) -> str | None:
    faction = npc.faction
    if isinstance(faction, str):
        return faction
    if isinstance(faction, dict):
        value = faction.get("faction_id")
        return value if isinstance(value, str) and value else None
    value = getattr(faction, "faction_id", None)
    return value if isinstance(value, str) and value else None


def generate_npc_faction_information_plans(
    state: GameState, *, current_shijin: int, occurred_at: str,
) -> GameState:
    """Run evidence-backed collection, relay, rumor, selective distortion, and leak detection.

    Agents collect witnessed public events, relay known information within their
    faction, circulate public facts as rumors, selectively omit explicit contrast
    clauses from confirmed public statements, and detect only ledger-proven leaks.
    No private source or replacement fact is autonomously invented.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("faction information planning must use the current world clock")
    if not isinstance(occurred_at, str) or not occurred_at.strip():
        return state

    from app.services.information import create_information_transmission_plan

    npcs_by_faction: dict[str, list[CharacterRecord]] = {}
    for npc in state.npcs:
        faction_id = _npc_faction_id(npc)
        if faction_id in NPC_INFORMATION_NETWORK_FACTIONS:
            npcs_by_faction.setdefault(faction_id, []).append(npc)

    updated = state
    # Network agents can collect only public events they explicitly witnessed
    # or personally performed. The information summary is copied from the
    # recorded result; no event facts or confidence are invented.
    for faction_id in sorted(npcs_by_faction):
        for observer in sorted(npcs_by_faction[faction_id], key=lambda item: item.character_id):
            if (
                _npc_is_unable_to_act(updated, observer)
                or any(
                    travel.npc_id == observer.character_id and travel.status == "이동중"
                    for travel in updated.npc_travels
                )
            ):
                continue
            for source_event in sorted(state.events, key=lambda item: item.event_id):
                if (
                    source_event.information_visibility != "공개"
                    or source_event.event_type in {
                        "정보 전달", "정보 전달 계획", "NPC 정보 전달 실행", "NPC 정보 수집",
                    }
                    or (
                        observer.character_id not in source_event.witnesses
                        and source_event.actor_id != observer.character_id
                    )
                    or not isinstance(source_event.result, str)
                    or not source_event.result.strip()
                ):
                    continue
                confidence = (
                    source_event.information_confidence
                    if isinstance(source_event.information_confidence, str)
                    and source_event.information_confidence in {"확인", "추정", "소문", "미검증"}
                    else "확인"
                )
                existing_info = next(
                    (
                        info for info in updated.information
                        if info.source_event_id == source_event.event_id
                        and info.summary == source_event.result
                        and info.confidence == confidence
                        and info.visibility == "공개"
                    ),
                    None,
                )
                opaque_key = hashlib.sha256(
                    f"observed|{source_event.event_id}|{source_event.result}|{confidence}".encode("utf-8")
                ).hexdigest()[:24]
                information_id = (
                    existing_info.information_id
                    if existing_info is not None
                    else f"npc-observed-info:{opaque_key}"
                )
                if existing_info is not None and observer.character_id in existing_info.known_by:
                    continue
                collection_event_id = f"npc-info-gather:{opaque_key}:{observer.character_id}"
                if any(event.event_id == collection_event_id for event in updated.events):
                    continue
                if existing_info is None:
                    subject_id = next(
                        (
                            entity_id for entity_id in source_event.related_entities
                            if entity_id != observer.character_id
                        ),
                        source_event.event_id,
                    )
                    information = InformationRecord(
                        information_id=information_id,
                        subject_id=subject_id,
                        source_event_id=source_event.event_id,
                        confidence=confidence,
                        visibility="공개",
                        summary=source_event.result,
                        known_by=[observer.character_id],
                    )
                    updated = _replace_state(
                        updated, information=[*updated.information, information],
                    )
                else:
                    updated = _replace_state(
                        updated,
                        information=[
                            info.model_copy(update={
                                "known_by": [*info.known_by, observer.character_id],
                            }) if info.information_id == information_id else info
                            for info in updated.information
                        ],
                    )
                updated = _replace_state(
                    updated,
                    events=[*updated.events, EventRecord(
                        event_id=collection_event_id,
                        occurred_at=occurred_at,
                        location=_location_id(observer.location),
                        cause="직접 목격하거나 수행한 공개 사건에서 정보 수집",
                        related_entities=[observer.character_id, information_id, source_event.event_id],
                        event_type="NPC 정보 수집",
                        actor_id=observer.character_id,
                        result="공개 정보 확인",
                        information_visibility="공개",
                    )],
                )
    for faction_id in sorted(npcs_by_faction):
        members = sorted(npcs_by_faction[faction_id], key=lambda item: item.character_id)
        for sender in members:
            if _npc_is_unable_to_act(updated, sender) or any(
                travel.npc_id == sender.character_id and travel.status == "이동중"
                for travel in updated.npc_travels
            ):
                continue
            sender_location = _location_id(sender.location)
            if sender_location is None:
                continue
            for source in sorted(updated.information, key=lambda item: item.information_id):
                if sender.character_id not in source.known_by:
                    continue
                source_event = next(
                    (event for event in updated.events if event.event_id == source.source_event_id),
                    None,
                )
                if source_event is None:
                    continue
                if source.visibility == "비공개" and source_event.information_visibility != "비공개":
                    continue
                if source.visibility == "공개" and source_event.information_visibility == "비공개":
                    continue
                for recipient in members:
                    if (
                        recipient.character_id == sender.character_id
                        or recipient.character_id in source.known_by
                        or _npc_is_unable_to_act(updated, recipient)
                        or any(
                            travel.npc_id == recipient.character_id and travel.status == "이동중"
                            for travel in updated.npc_travels
                        )
                    ):
                        continue
                    prior = [
                        plan for plan in updated.information_transmission_plans
                        if plan.sender_id == sender.character_id
                        and plan.recipient_id == recipient.character_id
                        and plan.source_information_id == source.information_id
                    ]
                    if any(plan.status in {"대기", "전달"} for plan in prior) or any(
                        tx.sender_id == sender.character_id
                        and tx.recipient_id == recipient.character_id
                        and tx.source_information_id == source.information_id
                        for tx in updated.information_transmissions
                    ):
                        continue
                    opaque_key = hashlib.sha256(
                        f"{faction_id}|{source.information_id}|{sender.character_id}|{recipient.character_id}".encode("utf-8")
                    ).hexdigest()[:24]
                    if sender_location != _location_id(recipient.location):
                        if any(
                            message.sender_id == sender.character_id
                            and message.recipient_id == recipient.character_id
                            and source.information_id in message.information_ids
                            for message in updated.npc_messages
                        ):
                            continue
                        routes = [
                            route for route in updated.travel_routes
                            if route.origin_location_id == sender_location
                            and route.destination_location_id == _location_id(recipient.location)
                        ]
                        if not routes:
                            continue
                        route = min(
                            routes,
                            key=lambda item: (item.total_travel_time_shijin, item.route_id),
                        )
                        message_id = f"npc-network-message:{opaque_key}:{current_shijin}"
                        if any(item.message_id == message_id for item in updated.npc_messages):
                            continue
                        message = NpcMessageRecord(
                            message_id=message_id,
                            sender_id=sender.character_id,
                            recipient_id=recipient.character_id,
                            route_id=route.route_id,
                            origin_location_id=route.origin_location_id,
                            destination_location_id=route.destination_location_id,
                            information_ids=[source.information_id],
                            sent_at_shijin=current_shijin,
                            arrival_at_shijin=current_shijin + route.total_travel_time_shijin,
                            sent=False,
                        )
                        updated = _replace_state(
                            updated, npc_messages=[*updated.npc_messages, message],
                        )
                        continue
                    plan_id = f"npc-network:{opaque_key}:{current_shijin}"
                    try:
                        updated = create_information_transmission_plan(
                            updated,
                            plan_id=plan_id,
                            transmission_id=f"{plan_id}:tx",
                            sender_id=sender.character_id,
                            recipient_id=recipient.character_id,
                            source_information_id=source.information_id,
                            mode="정확전달",
                            plan_event_id=f"{plan_id}:plan-event",
                            transmission_event_id=f"{plan_id}:send-event",
                            occurred_at=occurred_at,
                            current_shijin=current_shijin,
                        )
                    except ValueError as exc:
                        # A concurrent reservation or invalid source is skipped;
                        # unrelated validation errors remain visible.
                        if "already exists" in str(exc) or "already reserved" in str(exc):
                            continue
                        raise
    # Public information can be circulated as a rumor or, when a confirmed
    # statement has an explicit contrast clause, selectively distorted by
    # omission. Private information is never used in propaganda.
    network_senders = sorted(
        (npc for npc in updated.npcs if _npc_faction_id(npc) in NPC_INFORMATION_NETWORK_FACTIONS),
        key=lambda item: item.character_id,
    )
    for sender in network_senders:
        sender_faction = _npc_faction_id(sender)
        if (
            _npc_is_unable_to_act(updated, sender)
            or any(t.npc_id == sender.character_id and t.status == "이동중" for t in updated.npc_travels)
        ):
            continue
        sender_location = _location_id(sender.location)
        if sender_location is None:
            continue
        for relationship in sorted(
            (item for item in updated.relationships if item.subject_id == sender.character_id),
            key=lambda item: item.target_id,
        ):
            recipient = next((npc for npc in updated.npcs if npc.character_id == relationship.target_id), None)
            if (
                recipient is None
                or recipient.character_id == sender.character_id
                or _npc_faction_id(recipient) in (None, sender_faction)
                or _location_id(recipient.location) != sender_location
                or _npc_is_unable_to_act(updated, recipient)
                or any(t.npc_id == recipient.character_id and t.status == "이동중" for t in updated.npc_travels)
            ):
                continue
            hostility = (
                relationship.hostility
                if isinstance(relationship.hostility, int)
                and not isinstance(relationship.hostility, bool)
                and 0 <= relationship.hostility <= 100 else 0
            )
            grudge = (
                relationship.grudge
                if isinstance(relationship.grudge, int)
                and not isinstance(relationship.grudge, bool)
                and 0 <= relationship.grudge <= 100 else 0
            )
            if hostility < NPC_HOSTILITY_COMBAT_THRESHOLD and grudge < NPC_GRUDGE_COMBAT_THRESHOLD:
                continue
            relationship_event = next(
                (event for event in updated.events if event.event_id == relationship.cause_event_id),
                None,
            )
            if (
                relationship_event is None
                or relationship_event.event_type != "관계 변화"
                or relationship_event.information_visibility == "비공개"
                or not {sender.character_id, recipient.character_id}.issubset(set(relationship_event.related_entities))
            ):
                continue
            for source in sorted(updated.information, key=lambda item: item.information_id):
                if (
                    source.visibility != "공개"
                    or source.confidence not in {"확인", "추정"}
                    or sender.character_id not in source.known_by
                    or recipient.character_id in source.known_by
                ):
                    continue
                source_event = next(
                    (event for event in updated.events if event.event_id == source.source_event_id),
                    None,
                )
                if source_event is None or source_event.information_visibility == "비공개":
                    continue
                if any(
                    plan.sender_id == sender.character_id
                    and plan.recipient_id == recipient.character_id
                    and plan.source_information_id == source.information_id
                    for plan in updated.information_transmission_plans
                ) or any(
                    tx.sender_id == sender.character_id
                    and tx.recipient_id == recipient.character_id
                    and tx.source_information_id == source.information_id
                    for tx in updated.information_transmissions
                ):
                    continue
                # Deliberate distortion is limited to selective omission from a
                # confirmed multi-clause public statement. It never invents a
                # replacement fact or rewrites a private/unverified source.
                distorted_summary = None
                if source.confidence == "확인":
                    for marker in ("그러나", "하지만", "다만", "반면"):
                        marker_index = source.summary.find(marker)
                        if marker_index <= 0:
                            continue
                        candidate = source.summary[:marker_index].rstrip(" ,;:-")
                        if len(candidate) >= 6 and candidate.endswith((".", "다", "요")):
                            distorted_summary = candidate
                            break
                mode = "왜곡" if distorted_summary is not None else "소문"
                mode_key = "distortion" if mode == "왜곡" else "rumor"
                opaque_key = hashlib.sha256(
                    f"{mode_key}|{sender_faction}|{source.information_id}|{sender.character_id}|{recipient.character_id}".encode("utf-8")
                ).hexdigest()[:24]
                plan_id = f"npc-{mode_key}:{opaque_key}:{current_shijin}"
                result_id = f"npc-{mode_key}-info:{opaque_key}:{current_shijin}"
                if any(info.information_id == result_id for info in updated.information):
                    continue
                try:
                    updated = create_information_transmission_plan(
                        updated,
                        plan_id=plan_id,
                        transmission_id=f"{plan_id}:tx",
                        sender_id=sender.character_id,
                        recipient_id=recipient.character_id,
                        source_information_id=source.information_id,
                        mode=mode,
                        plan_event_id=f"{plan_id}:plan-event",
                        transmission_event_id=f"{plan_id}:send-event",
                        occurred_at=occurred_at,
                        current_shijin=current_shijin,
                        resulting_information_id=result_id,
                        transmitted_summary=(
                            distorted_summary
                            if distorted_summary is not None
                            else f"소문에 따르면, {source.summary}"
                        ),
                        recipient_belief="의심",
                    )
                except ValueError as exc:
                    if "already exists" in str(exc) or "already reserved" in str(exc):
                        continue
                    raise

    # A network agent may disclose a private fact to a trusted outsider only
    # when a public relationship-change record proves both parties and the
    # original private event belongs to the sender's own faction.
    for sender in network_senders:
        sender_faction = _npc_faction_id(sender)
        if (
            _npc_is_unable_to_act(updated, sender)
            or any(t.npc_id == sender.character_id and t.status == "이동중" for t in updated.npc_travels)
        ):
            continue
        sender_location = _location_id(sender.location)
        if sender_location is None:
            continue
        for relationship in sorted(
            (item for item in updated.relationships if item.subject_id == sender.character_id),
            key=lambda item: item.target_id,
        ):
            recipient = next((npc for npc in updated.npcs if npc.character_id == relationship.target_id), None)
            if (
                recipient is None
                or recipient.character_id == sender.character_id
                or _npc_faction_id(recipient) in (None, sender_faction)
                or _location_id(recipient.location) != sender_location
                or _npc_is_unable_to_act(updated, recipient)
                or any(t.npc_id == recipient.character_id and t.status == "이동중" for t in updated.npc_travels)
            ):
                continue
            trust = (
                relationship.trust
                if isinstance(relationship.trust, int)
                and not isinstance(relationship.trust, bool)
                and 0 <= relationship.trust <= 100 else -1
            )
            wariness = (
                relationship.wariness
                if isinstance(relationship.wariness, int)
                and not isinstance(relationship.wariness, bool)
                and 0 <= relationship.wariness <= 100 else 101
            )
            hostility = (
                relationship.hostility
                if isinstance(relationship.hostility, int)
                and not isinstance(relationship.hostility, bool)
                and 0 <= relationship.hostility <= 100 else 100
            )
            grudge = (
                relationship.grudge
                if isinstance(relationship.grudge, int)
                and not isinstance(relationship.grudge, bool)
                and 0 <= relationship.grudge <= 100 else 100
            )
            if trust < 80 or wariness > 20 or hostility >= NPC_HOSTILITY_COMBAT_THRESHOLD or grudge >= NPC_GRUDGE_COMBAT_THRESHOLD:
                continue
            relationship_event = next(
                (event for event in updated.events if event.event_id == relationship.cause_event_id),
                None,
            )
            if (
                relationship_event is None
                or relationship_event.event_type != "관계 변화"
                or relationship_event.information_visibility == "비공개"
                or not {sender.character_id, recipient.character_id}.issubset(set(relationship_event.related_entities))
            ):
                continue
            for source in sorted(updated.information, key=lambda item: item.information_id):
                if (
                    source.visibility != "비공개"
                    or sender.character_id not in source.known_by
                    or recipient.character_id in source.known_by
                ):
                    continue
                source_event = next(
                    (event for event in updated.events if event.event_id == source.source_event_id),
                    None,
                )
                source_owner = next(
                    (
                        character for character in ([updated.player] if updated.player is not None else []) + updated.npcs
                        if source_event is not None and character.character_id == source_event.actor_id
                    ),
                    None,
                )
                if (
                    source_event is None
                    or source_event.information_visibility != "비공개"
                    or source_owner is None
                    or _npc_faction_id(source_owner) != sender_faction
                ):
                    continue
                if any(
                    plan.sender_id == sender.character_id
                    and plan.recipient_id == recipient.character_id
                    and plan.source_information_id == source.information_id
                    for plan in updated.information_transmission_plans
                ) or any(
                    tx.sender_id == sender.character_id
                    and tx.recipient_id == recipient.character_id
                    and tx.source_information_id == source.information_id
                    for tx in updated.information_transmissions
                ):
                    continue
                opaque_key = hashlib.sha256(
                    f"leak|{sender_faction}|{source.information_id}|{sender.character_id}|{recipient.character_id}".encode("utf-8")
                ).hexdigest()[:24]
                plan_id = f"npc-leak:{opaque_key}:{current_shijin}"
                result_id = f"npc-leak-info:{opaque_key}:{current_shijin}"
                if any(info.information_id == result_id for info in updated.information):
                    continue
                try:
                    updated = create_information_transmission_plan(
                        updated,
                        plan_id=plan_id,
                        transmission_id=f"{plan_id}:tx",
                        sender_id=sender.character_id,
                        recipient_id=recipient.character_id,
                        source_information_id=source.information_id,
                        mode="유출",
                        plan_event_id=f"{plan_id}:plan-event",
                        transmission_event_id=f"{plan_id}:send-event",
                        occurred_at=occurred_at,
                        current_shijin=current_shijin,
                        resulting_information_id=result_id,
                        transmitted_summary=source.summary,
                        recipient_belief="보류",
                    )
                except ValueError as exc:
                    if "already exists" in str(exc) or "already reserved" in str(exc):
                        continue
                    raise

    # Counterintelligence records only leaks already proven by the canonical
    # transmission ledger. It never guesses that a private fact was leaked.
    for transmission in sorted(
        updated.information_transmissions,
        key=lambda item: item.transmission_id,
    ):
        if transmission.mode != "유출":
            continue
        source = next(
            (info for info in updated.information if info.information_id == transmission.source_information_id),
            None,
        )
        sender = next(
            (npc for npc in updated.npcs if npc.character_id == transmission.sender_id),
            None,
        )
        recipient = next(
            (npc for npc in updated.npcs if npc.character_id == transmission.recipient_id),
            None,
        )
        if (
            source is None
            or source.visibility != "비공개"
            or sender is None
            or recipient is None
        ):
            continue
        sender_faction = _npc_faction_id(sender)
        recipient_faction = _npc_faction_id(recipient)
        if (
            sender_faction not in NPC_INFORMATION_NETWORK_FACTIONS
            or recipient_faction in (None, sender_faction)
        ):
            continue
        for observer in sorted(
            (
                npc for npc in updated.npcs
                if npc.character_id != sender.character_id
                and _npc_faction_id(npc) == sender_faction
                and npc.character_id in source.known_by
                and not _npc_is_unable_to_act(updated, npc)
                and not any(
                    travel.npc_id == npc.character_id and travel.status == "이동중"
                    for travel in updated.npc_travels
                )
            ),
            key=lambda item: item.character_id,
        ):
            opaque_key = hashlib.sha256(
                f"counterintel|{transmission.transmission_id}|{observer.character_id}".encode("utf-8")
            ).hexdigest()[:24]
            detection_event_id = f"npc-leak-detected:{opaque_key}"
            if any(event.event_id == detection_event_id for event in updated.events):
                continue
            updated = _replace_state(
                updated,
                events=[*updated.events, EventRecord(
                    event_id=detection_event_id,
                    occurred_at=occurred_at,
                    location=_location_id(observer.location),
                    cause="기존 비공개 정보 유출 전송 원장 대조",
                    related_entities=[
                        observer.character_id,
                        sender.character_id,
                        recipient.character_id,
                        transmission.transmission_id,
                    ],
                    witnesses=[observer.character_id],
                    event_type="NPC 정보 유출 탐지",
                    actor_id=observer.character_id,
                    result="타 세력으로 전달된 비공개 정보의 유출 정황 확인",
                    information_visibility="비공개",
                    information_confidence="확인",
                )],
            )

    return updated




def _npc_has_active_marriage_consent(
    state: GameState,
    subject_id: str,
    partner_id: str,
) -> bool:
    """Require the subject's latest explicit marriage promise to remain active.

    Consent is directional and must be recorded by each NPC independently in
    RelationshipRecord.promises. Affection is never treated as consent.
    """
    relationship = next(
        (
            item for item in state.relationships
            if item.subject_id == subject_id and item.target_id == partner_id
        ),
        None,
    )
    if relationship is None:
        return False
    latest_status = None
    for promise in relationship.promises:
        if not isinstance(promise, dict):
            continue
        if (
            promise.get("type") == "혼인 동의"
            and promise.get("partner_id") == partner_id
        ):
            latest_status = promise.get("status")
    return latest_status == "동의"


def _npc_are_close_kin(state: GameState, first_id: str, second_id: str) -> bool:
    parents_by_child = {}
    for family in state.families:
        for relation in family.parent_child:
            parents_by_child.setdefault(relation.child_id, set()).update(relation.parent_ids)

    def ancestor_distances(character_id: str) -> dict[str, int]:
        distances = {}
        pending = [(parent_id, 1) for parent_id in parents_by_child.get(character_id, ())]
        while pending:
            ancestor_id, distance = pending.pop(0)
            if ancestor_id in distances and distances[ancestor_id] <= distance:
                continue
            distances[ancestor_id] = distance
            pending.extend(
                (parent_id, distance + 1)
                for parent_id in parents_by_child.get(ancestor_id, ())
            )
        return distances

    first_ancestors = ancestor_distances(first_id)
    second_ancestors = ancestor_distances(second_id)
    if first_id in second_ancestors or second_id in first_ancestors:
        return True
    # Exclude siblings, aunt/uncle relations, and first cousins: a shared
    # ancestor within two generations on both sides is considered close kin.
    return any(
        first_ancestors[ancestor_id] <= 2
        and second_ancestors[ancestor_id] <= 2
        for ancestor_id in first_ancestors.keys() & second_ancestors.keys()
    )


def _npc_marriage_pair_is_eligible_without_consent(
    state: GameState, first_id: str, second_id: str,
) -> bool:
    if first_id == second_id or _npc_are_close_kin(state, first_id, second_id):
        return False
    by_id = {npc.character_id: npc for npc in state.npcs}
    first, second = by_id.get(first_id), by_id.get(second_id)
    if first is None or second is None:
        return False
    if (
        isinstance(first.age, bool) or not isinstance(first.age, int)
        or isinstance(second.age, bool) or not isinstance(second.age, int)
        or first.age < NPC_MARRIAGE_MIN_AGE or second.age < NPC_MARRIAGE_MIN_AGE
    ):
        return False
    if _npc_is_unable_to_act(state, first) or _npc_is_unable_to_act(state, second):
        return False
    if any(travel.npc_id in {first_id, second_id} and travel.status == "이동중" for travel in state.npc_travels):
        return False
    first_location = _location_id(first.location)
    if first_location is None or first_location != _location_id(second.location):
        return False
    actively_married = {
        partner_id for family in state.families for marriage in family.marriages
        if marriage.status == "혼인" for partner_id in marriage.partner_ids
    }
    if first_id in actively_married or second_id in actively_married:
        return False
    affection = {(record.subject_id, record.target_id): record.affection for record in state.relationships}
    threshold = NPC_MARRIAGE_MUTUAL_AFFECTION_THRESHOLD
    return (
        affection.get((first_id, second_id)) is not None
        and affection.get((second_id, first_id)) is not None
        and affection[(first_id, second_id)] >= threshold
        and affection[(second_id, first_id)] >= threshold
    )


def _npc_marriage_is_eligible(state: GameState, first_id: str, second_id: str) -> bool:
    return (
        _npc_marriage_pair_is_eligible_without_consent(state, first_id, second_id)
        and _npc_has_active_marriage_consent(state, first_id, second_id)
        and _npc_has_active_marriage_consent(state, second_id, first_id)
    )


def _relationship_score(value, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(0, min(100, value))


def _npc_marriage_consent_chance(relationship) -> int:
    affection = _relationship_score(relationship.affection, 0)
    trust = _relationship_score(relationship.trust, 50)
    wariness = _relationship_score(relationship.wariness, 0)
    hostility = _relationship_score(relationship.hostility, 0)
    grudge = _relationship_score(relationship.grudge, 0)
    chance = 20 + (affection - NPC_MARRIAGE_MUTUAL_AFFECTION_THRESHOLD) * 2
    chance += (trust - 50) // 5 - wariness // 5 - hostility // 2 - grudge // 4
    return max(1, min(85, chance))


def _npc_marriage_decision_roll(subject_id: str, partner_id: str, tick: int, chance: int) -> int:
    raw = f"{subject_id}|{partner_id}|{tick}|{chance}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:4], "big") % 100 + 1


def generate_npc_marriage_consent_decisions(
    state: GameState, *, current_shijin: int, occurred_at: str | None = None,
) -> GameState:
    """Each eligible NPC independently decides; affection alone never grants consent."""
    _require_current_tick(state, current_shijin, "NPC marriage consent decision")
    updated = state
    engaged = {
        character_id for goal in updated.npc_goals
        if goal.action_type == "marry" and goal.status in {"활성", "계획됨"}
        for character_id in (goal.npc_id, goal.target_id) if character_id is not None
    }
    npcs = sorted(updated.npcs, key=lambda item: item.character_id)
    for index, first in enumerate(npcs):
        for second in npcs[index + 1:]:
            if first.character_id in engaged or second.character_id in engaged:
                continue
            if not _npc_marriage_pair_is_eligible_without_consent(updated, first.character_id, second.character_id):
                continue
            for subject_id, partner_id in ((first.character_id, second.character_id), (second.character_id, first.character_id)):
                relationship = next(
                    (item for item in updated.relationships if item.subject_id == subject_id and item.target_id == partner_id),
                    None,
                )
                if relationship is None:
                    continue
                latest = next(
                    (promise for promise in reversed(relationship.promises)
                     if isinstance(promise, dict) and promise.get("type") == "혼인 동의"
                     and promise.get("partner_id") == partner_id),
                    None,
                )
                if latest is not None and latest.get("status") == "동의":
                    continue
                previous_tick = latest.get("decided_at_shijin") if latest else None
                if isinstance(previous_tick, int) and not isinstance(previous_tick, bool) and current_shijin - previous_tick < 24:
                    continue
                if not isinstance(occurred_at, str) or not occurred_at.strip():
                    raise ValueError("calendar timestamp is required for NPC marriage consent decisions")
                chance = _npc_marriage_consent_chance(relationship)
                roll = _npc_marriage_decision_roll(subject_id, partner_id, current_shijin, chance)
                status = "동의" if roll <= chance else "거절"
                event_id = f"npc-marriage-consent:{subject_id}:{partner_id}:{current_shijin}"
                if _event_exists(updated, event_id):
                    continue
                subject = next(item for item in updated.npcs if item.character_id == subject_id)
                event = EventRecord(
                    event_id=event_id, occurred_at=occurred_at, location=_location_id(subject.location),
                    cause="NPC의 개별 혼인 의사 판단", related_entities=[subject_id, partner_id],
                    event_type="관계 변화",
                    conditions=[{
                        "decision_roll": roll, "consent_chance_percent": chance,
                        "affection": relationship.affection, "trust": relationship.trust,
                        "wariness": relationship.wariness, "hostility": relationship.hostility,
                        "grudge": relationship.grudge,
                    }],
                    result=status,
                )
                from app.services.relationships import record_npc_marriage_consent
                updated = record_npc_marriage_consent(
                    updated, subject_id=subject_id, partner_id=partner_id,
                    status=status, event=event, current_shijin=current_shijin,
                    decision_tick=current_shijin,
                )
                if status == "동의":
                    engaged.add(subject_id)
    return updated


def generate_npc_marriage_goals(
    state: GameState,
    *,
    current_shijin: int,
    occurred_at: str | None = None,
) -> GameState:
    """Create marriage goals only after both adult NPCs explicitly consent.

    Mutual affection, shared location, kinship, and existing family status are
    additional checks. Each partner's latest directed marriage promise must be
    active; a withdrawn or absent promise blocks goal creation and execution.
    The planner never infers consent from affection and does not involve the player.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("NPC marriage planning must use the current world clock")

    existing_goal_ids = {goal.goal_id for goal in state.npc_goals}
    existing_event_ids = {event.event_id for event in state.events}
    existing_pairs = {
        (min(goal.npc_id, goal.target_id), max(goal.npc_id, goal.target_id))
        for goal in state.npc_goals
        if goal.action_type == "marry"
        and goal.status in {"활성", "계획됨"}
        and goal.target_id is not None
    }
    new_goals = list(state.npc_goals)
    new_events = []
    engaged_npcs = {
        character_id
        for goal in state.npc_goals
        if goal.action_type == "marry" and goal.status in {"활성", "계획됨"}
        for character_id in (goal.npc_id, goal.target_id)
        if character_id is not None
    }
    npcs = sorted(state.npcs, key=lambda item: item.character_id)
    for index, first in enumerate(npcs):
        for second in npcs[index + 1:]:
            pair = (first.character_id, second.character_id)
            if first.character_id in engaged_npcs or second.character_id in engaged_npcs:
                continue
            if pair in existing_pairs or not _npc_marriage_is_eligible(
                state, first.character_id, second.character_id
            ):
                continue
            prior_revisions = sum(
                1 for goal in new_goals
                if goal.action_type == "marry"
                and goal.npc_id == first.character_id
                and goal.target_id == second.character_id
            )
            revision = prior_revisions + 1
            goal_id = (
                f"npc-auto:{first.character_id}:marriage:"
                f"{second.character_id}:{revision}"
            )
            event_id = f"{goal_id}:source"
            if goal_id in existing_goal_ids or event_id in existing_event_ids:
                continue
            if not isinstance(occurred_at, str) or not occurred_at.strip():
                raise ValueError("calendar timestamp is required for autonomous marriage goal creation")
            goal = NpcGoalRecord(
                goal_id=goal_id,
                npc_id=first.character_id,
                goal_type="혼인",
                description=f"{first.character_id}와 {second.character_id}의 혼인 관계를 맺는다",
                priority=55,
                urgency=55,
                created_at_shijin=current_shijin,
                action_type="marry",
                target_id=second.character_id,
                quest_id=_matching_npc_opportunity_quest_id(
                    state,
                    npc_id=first.character_id,
                    related_entity_ids={second.character_id},
                    action_type="marry",
                ),
                precondition_key="marriage_ready",
                source_event_id=event_id,
                status="활성",
            )
            new_goals.append(goal)
            new_events.append(
                EventRecord(
                    event_id=event_id,
                    occurred_at=occurred_at,
                    location=_location_id(first.location),
                    cause="성년·상호 호감·동일 장소 조건에 따른 NPC 자율 혼인 목표",
                    related_entities=[first.character_id, second.character_id, goal_id],
                    event_type="NPC 혼인 목표 생성",
                    result="혼인 목표",
                )
            )
            existing_goal_ids.add(goal_id)
            existing_event_ids.add(event_id)
            existing_pairs.add(pair)
            engaged_npcs.update(pair)

    if not new_events:
        return state
    return _replace_state(
        state,
        npc_goals=new_goals,
        events=[*state.events, *new_events],
    )


def _shortest_route_path(
    adjacency: dict[str, list[TravelRouteRecord]],
    origin_location_id: str,
    destination_location_id: str,
) -> tuple[str, ...] | None:
    """Choose the fastest existing route chain with deterministic tie breaks."""
    if origin_location_id == destination_location_id:
        return ()

    initial = (0, Decimal("0"), ())
    best = {origin_location_id: initial}
    queue = [(0, Decimal("0"), (), origin_location_id)]
    while queue:
        elapsed, distance, route_ids, location_id = heapq.heappop(queue)
        if best.get(location_id) != (elapsed, distance, route_ids):
            continue
        if location_id == destination_location_id:
            return route_ids
        for route in adjacency.get(location_id, ()):
            candidate = (
                elapsed + route.total_travel_time_shijin,
                distance + route.total_distance_li,
                route_ids + (route.route_id,),
            )
            next_location = route.destination_location_id
            if next_location not in best or candidate < best[next_location]:
                best[next_location] = candidate
                heapq.heappush(queue, (*candidate, next_location))
    return None


def _event_exists(state: GameState, event_id: str) -> bool:
    return any(event.event_id == event_id for event in state.events)


def _require_current_tick(state: GameState, value: int, operation: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value != state.world_tick_shijin:
        raise ValueError(f"{operation} must use the current world tick")


def _opportunity_is_open(state: GameState, npc, opportunity) -> bool:
    if opportunity.acquisition is not None:
        return False
    if state.world_tick_shijin < opportunity.available_from_shijin:
        return False
    if opportunity.expires_at_shijin is not None and state.world_tick_shijin >= opportunity.expires_at_shijin:
        return False
    if _location_id(npc.location) != opportunity.location_id:
        return False
    return not any(
        travel.npc_id == npc.character_id and travel.status == "이동중"
        for travel in state.npc_travels
    )



_NPC_TRAINING_BASE_XP = {
    "범부": 6,
    "수재": 7,
    "천재": 8,
    "절세천재": 9,
    "무학의 기재": 10,
}


def _npc_training_art(npc: CharacterRecord):
    if npc.talent not in _NPC_TRAINING_BASE_XP:
        return None
    eligible = [
        art for art in npc.martial_arts
        if art.overall_mastery_stars is not None
        and art.overall_mastery_xp is not None
        and art.overall_mastery_stars < 10
    ]
    if not eligible:
        return None
    return min(
        eligible,
        key=lambda art: (
            art.overall_mastery_stars,
            art.overall_mastery_xp,
            art.martial_art_id,
        ),
    )


def _npc_has_incapacitating_injury(npc: CharacterRecord) -> bool:
    return any(
        (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
        and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
        for injury in npc.injuries
    )


def _schedule_precondition_is_met(
    state: GameState,
    schedule: NpcScheduleRecord,
    world_preconditions: dict[str, bool],
    *,
    key: str | None = None,
) -> bool:
    """Use explicit scenario facts when supplied, otherwise derive core facts per NPC."""
    condition = key or schedule.precondition_key
    if condition == "npc_can_train":
        if condition in world_preconditions and world_preconditions[condition] is not True:
            return False
        npc = next((item for item in state.npcs if item.character_id == schedule.npc_id), None)
        if npc is None or _npc_is_unable_to_act(state, npc) or _npc_has_incapacitating_injury(npc):
            return False
        return not any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        )
    if condition == "marriage_ready":
        return _npc_marriage_is_eligible(state, schedule.npc_id, schedule.target_id)
    if condition in {
        "npc_ready", "opportunity_open", "quest_open", "trade_ready",
        "information_ready", "message_ready",
    } and world_preconditions.get(condition) is False:
        return False
    if condition in world_preconditions and condition not in {
        "npc_ready", "opportunity_open", "quest_open", "trade_ready",
        "information_ready", "message_ready",
    }:
        return world_preconditions[condition] is True
    npc = next((item for item in state.npcs if item.character_id == schedule.npc_id), None)
    if npc is None:
        return False
    if condition == "npc_ready":
        return not any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        )
    if condition == "opportunity_open":
        opportunity = next(
            (item for item in state.opportunities if item.opportunity_id == schedule.target_id),
            None,
        )
        return opportunity is not None and _opportunity_is_open(state, npc, opportunity)

    if condition == "quest_open":
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            return False
        quest = next((item for item in state.quests if item.quest_id == schedule.target_id), None)
        if quest is None or quest.status in ("완료", "실패", "취소"):
            return False
        if quest.acceptance_mode not in ("협력", "선점"):
            return False
        participation = next(
            (item for item in state.quest_participations
             if item.quest_id == quest.quest_id and item.character_id == npc.character_id),
            None,
        )
        if participation is not None and participation.status in ("수락", "진행중", "완료"):
            return False
        if quest.acceptance_mode == "선점":
            if quest.grade is None:
                return False
            if (
                quest.reserved_by is not None
                and quest.reserved_by != npc.character_id
                and (quest.reopen_at_shijin is None or state.world_tick_shijin < quest.reopen_at_shijin)
            ):
                return False
        return True

    if condition == "trade_ready":
        offer = next((item for item in state.trade_offers if item.offer_id == schedule.target_id), None)
        if offer is None or offer.status != "대기" or not (offer.buyer_agreed and offer.seller_agreed):
            return False
        if schedule.npc_id not in (offer.buyer_id, offer.seller_id):
            return False
        characters = ([state.player] if state.player is not None else []) + state.npcs
        by_id = {character.character_id: character for character in characters}
        buyer, seller = by_id.get(offer.buyer_id), by_id.get(offer.seller_id)
        item = next((entry for entry in state.items if entry.item_id == offer.item_id), None)
        moving_character_ids = {
            travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
        } | {
            travel.player_id for travel in state.player_travels if travel.status == "이동중"
        }
        return bool(
            buyer is not None and seller is not None and item is not None
            and buyer.currency_wen >= offer.amount_wen
            and _location_id(buyer.location) == offer.location_id
            and _location_id(seller.location) == offer.location_id
            and item.owner_id == offer.seller_id and item.holder_id == offer.seller_id
            and _location_id(item.current_location) == offer.location_id
            and not _character_is_unable_to_act(state, buyer)
            and not _character_is_unable_to_act(state, seller)
            and not ({buyer.character_id, seller.character_id} & moving_character_ids)
        )
    if condition == "information_ready":
        plan = next((item for item in state.information_transmission_plans if item.plan_id == schedule.target_id), None)
        if plan is None or plan.status != "대기" or schedule.npc_id != plan.sender_id:
            return False
        characters = ([state.player] if state.player is not None else []) + state.npcs
        by_id = {character.character_id: character for character in characters}
        sender, recipient = by_id.get(plan.sender_id), by_id.get(plan.recipient_id)
        source = next((info for info in state.information if info.information_id == plan.source_information_id), None)
        moving_character_ids = {
            travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
        } | {
            travel.player_id for travel in state.player_travels if travel.status == "이동중"
        }
        return bool(
            sender is not None and recipient is not None and source is not None
            and sender.character_id in source.known_by
            and _location_id(sender.location) is not None
            and _location_id(sender.location) == _location_id(recipient.location)
            and not _character_is_unable_to_act(state, sender)
            and not _character_is_unable_to_act(state, recipient)
            and not ({sender.character_id, recipient.character_id} & moving_character_ids)
        )
    if condition == "message_ready":
        message = next(
            (item for item in state.npc_messages if item.message_id == schedule.target_id),
            None,
        )
        if message is None or message.sender_id != npc.character_id or message.sent:
            return False
        route = next((item for item in state.travel_routes if item.route_id == message.route_id), None)
        if route is None or _location_id(npc.location) != route.origin_location_id:
            return False
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            return False
        known = {info.information_id: info for info in state.information}
        return all(
            info_id in known and npc.character_id in known[info_id].known_by
            for info_id in message.information_ids
        )
    return False




def create_npc_goal(
    state: GameState,
    *,
    goal_id: str,
    npc_id: str,
    goal_type: str,
    description: str,
    priority: int,
    urgency: int,
    action_type: str,
    target_id: str,
    precondition_key: str,
    source_event_id: str,
    current_shijin: int,
    due_at_shijin: int | None = None,
    deadline_shijin: int | None = None,
    quest_id: str | None = None,
) -> GameState:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("NPC goal creation must use the current world tick")
    if not any(npc.character_id == npc_id for npc in state.npcs):
        raise ValueError("NPC goal must belong to a known NPC")
    if not _event_exists(state, source_event_id):
        raise ValueError("NPC goal requires an existing source event")
    if any(goal.goal_id == goal_id for goal in state.npc_goals):
        raise ValueError("NPC goal ID already exists")
    if quest_id is not None:
        quest = next((item for item in state.quests if item.quest_id == quest_id), None)
        if quest is None:
            raise ValueError("NPC quest goal references an unknown quest")
        if action_type == "accept_quest":
            if target_id != quest_id:
                raise ValueError("NPC quest-acceptance goal target must match its quest")
        elif not any(
            item.quest_id == quest_id
            and item.character_id == npc_id
            and item.status in {"수락", "진행중"}
            for item in state.quest_participations
        ):
            raise ValueError("quest-linked NPC action requires an active quest participation")
    goal = NpcGoalRecord(
        goal_id=goal_id,
        npc_id=npc_id,
        goal_type=goal_type,
        description=description,
        priority=priority,
        urgency=urgency,
        created_at_shijin=current_shijin,
        due_at_shijin=due_at_shijin,
        deadline_shijin=deadline_shijin,
        quest_id=quest_id,
        action_type=action_type,
        target_id=target_id,
        precondition_key=precondition_key,
        source_event_id=source_event_id,
        status="활성",
    )
    return _replace_state(state, npc_goals=[*state.npc_goals, goal])


def _character_is_unable_to_act(state: GameState, character: CharacterRecord) -> bool:
    """Combatants and incapacitated/zero-HP characters cannot perform active actions."""
    if character.hp is not None and character.hp <= 0:
        return True
    if _npc_has_incapacitating_injury(character):
        return True
    return any(
        encounter.status == "진행중" and character.character_id in encounter.participant_ids
        for encounter in state.combat_encounters
    )


def _npc_is_unable_to_act(state: GameState, npc: CharacterRecord) -> bool:
    """NPC autonomy uses the same action-capability rules as player opportunity actions."""
    return _character_is_unable_to_act(state, npc)


def _npc_goal_personality_adjustment(npc: CharacterRecord, goal: NpcGoalRecord) -> int:
    """Apply bounded, authored NPC preferences without creating new actions.

    Supported optional data:
      personality.goal_preferences: {action_type: integer[-20, 20]}
      goals: [{action_type?, goal_type?, target_id?, priority_bonus[-30, 30], status?}]

    A personal-goal entry must match at least one selector. Invalid or unrelated
    legacy values are ignored. The engine only ranks goals already backed by
    existing source events and allowlisted action types.
    """
    adjustment = 0
    personality = npc.personality
    if isinstance(personality, dict):
        preferences = personality.get("goal_preferences")
        if isinstance(preferences, dict):
            value = preferences.get(goal.action_type)
            if (
                isinstance(value, int)
                and not isinstance(value, bool)
                and -20 <= value <= 20
            ):
                adjustment += value

    personal_bonuses = []
    if isinstance(npc.goals, list):
        for personal_goal in npc.goals:
            if not isinstance(personal_goal, dict):
                continue
            status = personal_goal.get("status", "active")
            if not isinstance(status, str) or status not in {"active", "활성", "진행중"}:
                continue
            selectors = {
                "action_type": goal.action_type,
                "goal_type": goal.goal_type,
                "target_id": goal.target_id,
            }
            supplied = [
                key for key in selectors
                if key in personal_goal
            ]
            if not supplied or any(personal_goal.get(key) != selectors[key] for key in supplied):
                continue
            bonus = personal_goal.get("priority_bonus")
            if (
                isinstance(bonus, int)
                and not isinstance(bonus, bool)
                and -30 <= bonus <= 30
            ):
                personal_bonuses.append(bonus)
    if personal_bonuses:
        # Multiple notes about the same ambition do not stack without limit.
        adjustment += max(personal_bonuses)
    return adjustment


def _npc_goal_score(
    goal: NpcGoalRecord,
    current_shijin: int,
    npc: CharacterRecord | None = None,
) -> int:
    deadline_pressure = 0
    if goal.deadline_shijin is not None:
        remaining = goal.deadline_shijin - current_shijin
        if remaining <= 0:
            deadline_pressure = 40
        elif remaining <= 6:
            deadline_pressure = 30
        elif remaining <= 12:
            deadline_pressure = 15
    score = goal.priority * 2 + goal.urgency + deadline_pressure
    if npc is not None:
        score += _npc_goal_personality_adjustment(npc, goal)
    return score



def _matching_npc_opportunity_quest_id(
    state: GameState,
    *,
    npc_id: str,
    related_entity_ids: set[str],
    action_type: str,
    expected_result_override: str | None = None,
) -> str | None:
    """Return one unambiguous active quest whose structured evidence matches this action."""
    actionable_events = {
        "travel": {"기연 발견", "기연 획득", "NPC 이동 시작", "NPC 이동 도착"},
        "discover": {"기연 발견", "기연 획득"},
        "acquire": {"기연 획득"},
        "marry": {"혼인"},
        "trade": {"NPC 거래 실행"},
        "send_message": {"서신 발송"},
        "share_information": {"NPC 정보 전달 실행"},
    }.get(action_type, set())
    if not actionable_events:
        return None

    quests_by_id = {quest.quest_id: quest for quest in state.quests}
    candidates: set[str] = set()
    for participation in state.quest_participations:
        if (
            participation.character_id != npc_id
            or participation.status not in {"수락", "진행중"}
        ):
            continue
        quest = quests_by_id.get(participation.quest_id)
        objective = quest.objective if quest is not None else None
        requirements = objective.get("evidence_requirements") if isinstance(objective, dict) else None
        if not isinstance(requirements, list):
            continue
        for requirement in requirements:
            if not isinstance(requirement, dict):
                continue
            event_type = requirement.get("event_type")
            if event_type not in actionable_events:
                continue
            if requirement.get("related_entity_id") not in related_entity_ids:
                continue
            if requirement.get("actor_id") not in (None, npc_id):
                continue
            minimum_count = requirement.get("minimum_count", 1)
            if isinstance(minimum_count, bool) or minimum_count != 1:
                continue
            expected_result = {
                "기연 획득": "획득",
                "기연 발견": "발견",
                "NPC 이동 시작": "이동중",
                "NPC 이동 도착": "도착",
                "혼인": "혼인 성립",
                "NPC 거래 실행": "거래 체결",
                "서신 발송": "전달 대기",
                "NPC 정보 전달 실행": expected_result_override,
            }[event_type]
            if requirement.get("result_equals") not in (None, expected_result):
                continue
            candidates.add(quest.quest_id)
    return next(iter(candidates)) if len(candidates) == 1 else None


def generate_npc_opportunity_goals(
    state: GameState, *, current_shijin: int, occurred_at: str | None = None,
) -> GameState:
    """Create local or route-backed goals for opportunities an NPC can know.

    A remote NPC travels only when a direct, existing route is available and
    the opportunity is already known through discovery or recorded information.
    Public information can support acquisition after arrival; private information
    first requires an on-site discovery. Unknown remote opportunities are not
    invented as targets.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("autonomous opportunity planning must use the current world clock")

    information_by_subject = {}
    public_information_by_subject = {}
    for info in state.information:
        information_by_subject.setdefault(info.subject_id, set()).update(info.known_by)
        if info.visibility == "공개":
            public_information_by_subject.setdefault(info.subject_id, set()).update(info.known_by)

    existing_goal_ids = {goal.goal_id for goal in state.npc_goals}
    existing_event_ids = {event.event_id for event in state.events}
    routes_by_id = {route.route_id: route for route in state.travel_routes}
    routes_by_origin = {}
    for route in state.travel_routes:
        routes_by_origin.setdefault(route.origin_location_id, []).append(route)
    for options in routes_by_origin.values():
        options.sort(key=lambda item: item.route_id)
    new_goals = list(state.npc_goals)
    new_schedules = list(state.npc_schedules)
    new_events = []
    changed = False
    for npc in sorted(state.npcs, key=lambda item: item.character_id):
        if _npc_is_unable_to_act(state, npc):
            continue
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            continue
        npc_location = _location_id(npc.location)
        for opportunity in sorted(state.opportunities, key=lambda item: item.opportunity_id):
            if opportunity.acquisition is not None:
                continue
            if current_shijin < opportunity.available_from_shijin:
                continue
            if (
                opportunity.expires_at_shijin is not None
                and current_shijin >= opportunity.expires_at_shijin
            ):
                continue

            discovered = any(
                discovery.character_id == npc.character_id
                for discovery in opportunity.discoveries
            )
            knows_information = npc.character_id in information_by_subject.get(
                opportunity.opportunity_id, set()
            )
            publicly_known = npc.character_id in public_information_by_subject.get(
                opportunity.opportunity_id, set()
            )
            is_at_opportunity = npc_location == opportunity.location_id

            if not is_at_opportunity:
                if not (discovered or knows_information):
                    continue
                route_path = _shortest_route_path(
                    routes_by_origin,
                    npc_location,
                    opportunity.location_id,
                )
                if not route_path:
                    continue
                route = routes_by_id[route_path[0]]
                total_travel_time = sum(
                    routes_by_id[route_id].total_travel_time_shijin
                    for route_id in route_path
                )
                arrival_tick = current_shijin + total_travel_time
                if (
                    opportunity.expires_at_shijin is not None
                    and arrival_tick >= opportunity.expires_at_shijin
                ):
                    continue
                revision = 1 + sum(
                    1 for goal in new_goals
                    if goal.npc_id == npc.character_id
                    and goal.action_type == "travel"
                    and goal.target_id == route.route_id
                )
                goal_id = (
                    f"npc-auto:{npc.character_id}:{opportunity.opportunity_id}:"
                    f"travel:{route.route_id}:{revision}"
                )
                action_type = "travel"
                target_id = route.route_id
                goal_type = "기연 이동"
                description = (
                    f"{opportunity.opportunity_id} 기연을 향해 "
                    f"{route.route_id} 경로로 이동한다"
                )
                precondition_key = "npc_ready"
                event_location = route.origin_location_id
                related_entities = [
                    npc.character_id, opportunity.opportunity_id,
                    route.route_id, goal_id,
                ]
            else:
                action_type = "acquire" if discovered or publicly_known else "discover"
                target_id = opportunity.opportunity_id
                goal_id = (
                    f"npc-auto:{npc.character_id}:"
                    f"{opportunity.opportunity_id}:{action_type}"
                )
                goal_type = "기연 획득" if action_type == "acquire" else "기연 탐색"
                description = (
                    f"{opportunity.opportunity_id} 기연을 획득한다"
                    if action_type == "acquire"
                    else f"{opportunity.opportunity_id} 기연의 존재를 조사한다"
                )
                precondition_key = opportunity.precondition_key
                event_location = opportunity.location_id
                related_entities = [
                    npc.character_id, opportunity.opportunity_id, goal_id,
                ]

            quest_id = _matching_npc_opportunity_quest_id(
                state,
                npc_id=npc.character_id,
                related_entity_ids=(
                    {opportunity.opportunity_id, target_id}
                    if action_type == "travel"
                    else {opportunity.opportunity_id}
                ),
                action_type=action_type,
            )
            existing_goal = next((
                goal for goal in new_goals
                if goal.npc_id == npc.character_id
                and goal.action_type == action_type
                and goal.target_id == target_id
                and goal.status in (
                    {"활성", "계획됨"} if action_type == "travel"
                    else {"활성", "계획됨", "완료"}
                )
            ), None)
            if existing_goal is not None:
                if (
                    quest_id is not None
                    and existing_goal.quest_id is None
                    and existing_goal.status in {"활성", "계획됨"}
                ):
                    linked_schedules = [
                        schedule for schedule in new_schedules
                        if schedule.goal_id == existing_goal.goal_id
                    ]
                    if all(schedule.status == "pending" for schedule in linked_schedules):
                        new_goals = [
                            goal.model_copy(update={"quest_id": quest_id})
                            if goal.goal_id == existing_goal.goal_id else goal
                            for goal in new_goals
                        ]
                        new_schedules = [
                            schedule.model_copy(update={"quest_id": quest_id})
                            if schedule.goal_id == existing_goal.goal_id else schedule
                            for schedule in new_schedules
                        ]
                        changed = True
                continue
            event_id = f"{goal_id}:source"
            if goal_id in existing_goal_ids or event_id in existing_event_ids:
                continue
            if not isinstance(occurred_at, str) or not occurred_at.strip():
                raise ValueError("calendar timestamp is required for autonomous NPC goal creation")
            goal = NpcGoalRecord(
                goal_id=goal_id,
                npc_id=npc.character_id,
                goal_type=goal_type,
                description=description,
                priority=50,
                urgency=50,
                created_at_shijin=current_shijin,
                deadline_shijin=opportunity.expires_at_shijin,
                action_type=action_type,
                target_id=target_id,
                quest_id=quest_id,
                precondition_key=precondition_key,
                source_event_id=event_id,
                status="활성",
            )
            new_goals.append(goal)
            new_events.append(
                EventRecord(
                    event_id=event_id,
                    occurred_at=occurred_at,
                    location=event_location,
                    cause="기연 정보·현장 위치·기존 경로에 따른 NPC 자율 목표 생성",
                    related_entities=list(dict.fromkeys(related_entities)),
                    event_type="NPC 자율 목표 생성",
                    result=action_type,
                )
            )
            existing_goal_ids.add(goal_id)
            existing_event_ids.add(event_id)
            changed = True

    if not changed:
        return state
    return _replace_state(
        state,
        npc_goals=new_goals,
        npc_schedules=new_schedules,
        events=[*state.events, *new_events],
    )


def generate_npc_information_goals(state: GameState, *, current_shijin: int) -> GameState:
    """Turn already-approved pending NPC transmission plans into executable goals.

    This does not invent recipients, information, motives, or transmission modes.
    It only connects an existing plan and its source event to the established
    goal/schedule runner; location and knowledge checks remain at execution time.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("autonomous information planning must use the current world clock")

    goals = list(state.npc_goals)
    existing_ids = {goal.goal_id for goal in goals}
    changed = False
    for plan in sorted(state.information_transmission_plans, key=lambda item: item.plan_id):
        if plan.status != "대기":
            continue
        goal_id = f"npc-auto:information:{plan.plan_id}"
        existing_goal = next(
            (
                goal for goal in goals
                if goal.npc_id == plan.sender_id
                and goal.action_type == "share_information"
                and goal.target_id == plan.plan_id
                and goal.status in {"활성", "계획됨", "완료"}
            ),
            None,
        )
        if existing_goal is not None or goal_id in existing_ids:
            if (
                existing_goal is not None
                and existing_goal.quest_id is None
                and existing_goal.status in {"활성", "계획됨"}
            ):
                quest_id = _matching_npc_opportunity_quest_id(
                    state,
                    npc_id=plan.sender_id,
                    related_entity_ids={plan.plan_id},
                    action_type="share_information",
                    expected_result_override=plan.mode,
                )
                if quest_id is not None:
                    goals = [
                        goal.model_copy(update={"quest_id": quest_id})
                        if goal.goal_id == existing_goal.goal_id else goal
                        for goal in goals
                    ]
                    schedules = [
                        schedule.model_copy(update={"quest_id": quest_id})
                        if schedule.goal_id == existing_goal.goal_id and schedule.status == "pending"
                        else schedule
                        for schedule in state.npc_schedules
                    ]
                    state = _replace_state(state, npc_goals=goals, npc_schedules=schedules)
                    changed = True
            continue
        sender = next((npc for npc in state.npcs if npc.character_id == plan.sender_id), None)
        if sender is None or _npc_is_unable_to_act(state, sender):
            continue
        quest_id = _matching_npc_opportunity_quest_id(
            state,
            npc_id=plan.sender_id,
            related_entity_ids={plan.plan_id},
            action_type="share_information",
            expected_result_override=plan.mode,
        )
        goals.append(
            NpcGoalRecord(
                goal_id=goal_id,
                npc_id=plan.sender_id,
                goal_type="정보 전달",
                description=f"{plan.plan_id} 정보 전달 계획을 실행한다",
                priority=60,
                urgency=60,
                created_at_shijin=current_shijin,
                quest_id=quest_id,
                action_type="share_information",
                target_id=plan.plan_id,
                precondition_key="information_ready",
                source_event_id=plan.plan_event_id,
                status="활성",
            )
        )
        existing_ids.add(goal_id)
        changed = True

    if not changed:
        return state
    return _replace_state(state, npc_goals=goals)


def generate_npc_trade_goals(state: GameState, *, current_shijin: int) -> GameState:
    """Schedule only already-agreed trades whose exact settlement preconditions hold."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("NPC trade goal planning must use the current world clock")
    existing_offers = {
        goal.target_id for goal in state.npc_goals
        if goal.action_type == "trade" and goal.status in {"활성", "계획됨"}
    }
    existing_offers.update(
        schedule.target_id for schedule in state.npc_schedules
        if schedule.action_type == "trade" and schedule.status == "pending"
    )
    events_by_id = {event.event_id: event for event in state.events}
    goals = list(state.npc_goals)
    changed = False
    for offer in sorted(state.trade_offers, key=lambda item: item.offer_id):
        if (
            offer.status != "대기" or not offer.buyer_agreed or not offer.seller_agreed
            or offer.offer_id in existing_offers
            or offer.offer_event_id not in events_by_id
        ):
            continue
        eligible = []
        for npc_id in sorted({offer.buyer_id, offer.seller_id}):
            npc = next((item for item in state.npcs if item.character_id == npc_id), None)
            if npc is None or _npc_is_unable_to_act(state, npc):
                continue
            if any(
                travel.npc_id == npc_id and travel.status == "이동중"
                for travel in state.npc_travels
            ):
                continue
            if any(
                schedule.npc_id == npc_id and schedule.status == "pending"
                for schedule in state.npc_schedules
            ):
                continue
            preflight = NpcScheduleRecord(
                schedule_id=f"preflight:trade:{offer.offer_id}:{npc_id}",
                npc_id=npc_id,
                due_at_shijin=current_shijin,
                action_type="trade",
                target_id=offer.offer_id,
                precondition_key="trade_ready",
                execution_id=f"preflight:trade-execution:{offer.offer_id}:{npc_id}",
                event_id=f"preflight:trade-event:{offer.offer_id}:{npc_id}",
            )
            if _schedule_precondition_is_met(state, preflight, {}):
                eligible.append(npc_id)
        if not eligible:
            continue
        npc_id = eligible[0]
        goal_id = f"npc-auto:trade:{npc_id}:{offer.offer_id}"
        if any(goal.goal_id == goal_id for goal in goals):
            continue
        quest_id = _matching_npc_opportunity_quest_id(
            state,
            npc_id=npc_id,
            related_entity_ids={offer.offer_id},
            action_type="trade",
        )
        goals.append(NpcGoalRecord(
            goal_id=goal_id,
            npc_id=npc_id,
            goal_type="합의 거래 체결",
            description=f"양측이 합의한 거래 {offer.offer_id}를 정해진 장소에서 체결한다",
            priority=55,
            urgency=55,
            created_at_shijin=current_shijin,
            due_at_shijin=current_shijin,
            quest_id=quest_id,
            action_type="trade",
            target_id=offer.offer_id,
            precondition_key="trade_ready",
            source_event_id=offer.offer_event_id,
        ))
        existing_offers.add(offer.offer_id)
        changed = True
    return _replace_state(state, npc_goals=goals) if changed else state


def generate_npc_message_goals(state: GameState, *, current_shijin: int) -> GameState:
    """Turn already-authored, not-yet-sent NPC messages into one-shot goals."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("NPC message goal planning must use the current world clock")
    existing_messages = {
        goal.target_id for goal in state.npc_goals
        if goal.action_type == "send_message" and goal.status in {"활성", "계획됨"}
    }
    existing_messages.update(
        schedule.target_id for schedule in state.npc_schedules
        if schedule.action_type == "send_message" and schedule.status == "pending"
    )
    existing_event_ids = {event.event_id for event in state.events}
    information_by_id = {item.information_id: item for item in state.information}
    routes_by_id = {item.route_id: item for item in state.travel_routes}
    characters = {
        item.character_id: item for item in ([state.player] if state.player is not None else []) + state.npcs
    }
    goals = list(state.npc_goals)
    changed = False
    for message in sorted(state.npc_messages, key=lambda item: item.message_id):
        if (
            message.sent or message.message_id in existing_messages
        ):
            continue
        sender = next((item for item in state.npcs if item.character_id == message.sender_id), None)
        recipient = characters.get(message.recipient_id)
        route = routes_by_id.get(message.route_id)
        if (
            sender is None or recipient is None or route is None
            or route.origin_location_id != message.origin_location_id
            or route.destination_location_id != message.destination_location_id
            or _npc_is_unable_to_act(state, sender)
            or any(travel.npc_id == sender.character_id and travel.status == "이동중" for travel in state.npc_travels)
            or any(schedule.npc_id == sender.character_id and schedule.status == "pending" for schedule in state.npc_schedules)
        ):
            continue
        source_information = [
            information_by_id.get(info_id) for info_id in message.information_ids
        ]
        if any(
            info is None or sender.character_id not in info.known_by
            or info.source_event_id not in existing_event_ids
            for info in source_information
        ):
            continue
        preflight = NpcScheduleRecord(
            schedule_id=f"preflight:message:{message.message_id}",
            npc_id=sender.character_id,
            due_at_shijin=message.sent_at_shijin,
            action_type="send_message",
            target_id=message.message_id,
            precondition_key="message_ready",
            execution_id=f"preflight:message-execution:{message.message_id}",
            event_id=f"preflight:message-event:{message.message_id}",
        )
        if not _schedule_precondition_is_met(state, preflight, {}):
            continue
        source = sorted(source_information, key=lambda item: item.information_id)[0]
        goal_id = f"npc-auto:message:{sender.character_id}:{message.message_id}"
        if any(goal.goal_id == goal_id for goal in goals):
            continue
        quest_id = _matching_npc_opportunity_quest_id(
            state,
            npc_id=sender.character_id,
            related_entity_ids={message.message_id},
            action_type="send_message",
        )
        goals.append(NpcGoalRecord(
            goal_id=goal_id,
            npc_id=sender.character_id,
            goal_type="예약 서신 발송",
            description=f"이미 작성된 서신 {message.message_id}를 정본 경로로 발송한다",
            priority=50,
            urgency=50,
            created_at_shijin=current_shijin,
            due_at_shijin=max(current_shijin, message.sent_at_shijin),
            quest_id=quest_id,
            action_type="send_message",
            target_id=message.message_id,
            precondition_key="message_ready",
            source_event_id=source.source_event_id,
        ))
        existing_messages.add(message.message_id)
        changed = True
    return _replace_state(state, npc_goals=goals) if changed else state


def generate_npc_quest_goals(state: GameState, *, current_shijin: int) -> GameState:
    """Create quest-acceptance goals only for quests an NPC actually knows.

    Knowledge is sourced from existing InformationRecord entries whose subject
    is the quest ID. The planner does not invent quest postings, locations,
    motives, or rewards; normal quest-open checks remain at execution time.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("autonomous quest planning must use the current world clock")

    events_by_id = {event.event_id: event for event in state.events}
    known_quest_information: dict[tuple[str, str], list[InformationRecord]] = {}
    for info in state.information:
        if info.subject_id not in {quest.quest_id for quest in state.quests}:
            continue
        for npc_id in info.known_by:
            known_quest_information.setdefault((npc_id, info.subject_id), []).append(info)

    goals = list(state.npc_goals)
    existing_goal_keys = {
        (goal.npc_id, goal.target_id)
        for goal in goals
        if goal.action_type == "accept_quest" and goal.status in {"활성", "계획됨"}
    }
    changed = False
    for npc in sorted(state.npcs, key=lambda item: item.character_id):
        if _npc_is_unable_to_act(state, npc):
            continue
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            continue
        for quest in sorted(state.quests, key=lambda item: item.quest_id):
            if quest.status in ("완료", "실패", "취소"):
                continue
            if quest.acceptance_mode not in ("협력", "선점"):
                continue
            key = (npc.character_id, quest.quest_id)
            if key in existing_goal_keys:
                continue
            participation = next(
                (
                    item for item in state.quest_participations
                    if item.quest_id == quest.quest_id
                    and item.character_id == npc.character_id
                ),
                None,
            )
            if participation is not None and participation.status in ("수락", "진행중", "완료"):
                continue
            known = known_quest_information.get(key, [])
            source = next(
                (info for info in sorted(known, key=lambda item: item.information_id)
                 if info.source_event_id in events_by_id),
                None,
            )
            if source is None:
                continue
            goal_id = f"npc-auto:quest:{npc.character_id}:{quest.quest_id}:{source.information_id}"
            if any(goal.goal_id == goal_id for goal in goals):
                continue
            goals.append(
                NpcGoalRecord(
                    goal_id=goal_id,
                    npc_id=npc.character_id,
                    goal_type="퀘스트 수락",
                    description=f"{source.summary}에 근거해 퀘스트를 검토하고 수락한다",
                    priority=40,
                    urgency=30,
                    created_at_shijin=current_shijin,
                    action_type="accept_quest",
                    target_id=quest.quest_id,
                    quest_id=quest.quest_id,
                    precondition_key="quest_open",
                    source_event_id=source.source_event_id,
                    status="활성",
                )
            )
            existing_goal_keys.add(key)
            changed = True

    if not changed:
        return state
    return _replace_state(state, npc_goals=goals)




def generate_npc_training_goals(state: GameState, *, current_shijin: int) -> GameState:
    """Create one low-priority training goal per NPC and completed combat encounter."""
    _require_current_tick(state, current_shijin, "NPC training goal generation")
    existing_goal_ids = {goal.goal_id for goal in state.npc_goals}
    seen_encounters: set[tuple[str, str]] = set()
    updated = state
    for event in reversed(state.events):
        conditions = event.conditions if isinstance(event.conditions, dict) else {}
        encounter_id = conditions.get("encounter_id")
        if (
            event.event_type != "NPC 성장"
            or not isinstance(encounter_id, str)
            or not encounter_id.strip()
            or not isinstance(conditions.get("combat_action_id"), str)
        ):
            continue
        for npc in sorted(updated.npcs, key=lambda item: item.character_id):
            key = (npc.character_id, encounter_id)
            if key in seen_encounters or npc.character_id not in event.related_entities:
                continue
            seen_encounters.add(key)
            goal_id = f"npc-training:{npc.character_id}:{encounter_id}"
            if goal_id in existing_goal_ids:
                continue
            if (
                _npc_is_unable_to_act(updated, npc)
                or _npc_has_incapacitating_injury(npc)
                or any(
                    travel.npc_id == npc.character_id and travel.status == "이동중"
                    for travel in updated.npc_travels
                )
            ):
                continue
            art = _npc_training_art(npc)
            if art is None:
                continue
            updated = create_npc_goal(
                updated,
                goal_id=goal_id,
                npc_id=npc.character_id,
                goal_type="실전 수련",
                description=f"{art.name}의 실전 경험을 바탕으로 숙련을 다듬는다",
                priority=35,
                urgency=20,
                action_type="train",
                target_id=art.martial_art_id,
                precondition_key="npc_can_train",
                source_event_id=event.event_id,
                current_shijin=current_shijin,
                due_at_shijin=current_shijin + 1,
            )
            existing_goal_ids.add(goal_id)
    return updated


def plan_npc_goal_schedules(state: GameState, *, current_shijin: int) -> GameState:
    """Plan the highest-scoring active goal for each NPC without replacing pending actions."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("NPC goal planning must use the current world tick")
    schedules = list(state.npc_schedules)
    goals = list(state.npc_goals)
    for npc in sorted(state.npcs, key=lambda item: item.character_id):
        if any(schedule.npc_id == npc.character_id and schedule.status == "pending" for schedule in schedules):
            continue
        if any(travel.npc_id == npc.character_id and travel.status == "이동중" for travel in state.npc_travels):
            continue
        if _npc_is_unable_to_act(state, npc):
            continue
        candidates = [goal for goal in goals if goal.npc_id == npc.character_id and goal.status == "활성"]
        if not candidates:
            continue
        candidates.sort(
            key=lambda goal: (
                -_npc_goal_score(goal, current_shijin, npc),
                goal.deadline_shijin if goal.deadline_shijin is not None else 10**18,
                goal.created_at_shijin,
                goal.goal_id,
            )
        )
        goal = candidates[0]
        revision = 1 + sum(1 for schedule in schedules if schedule.goal_id == goal.goal_id)
        schedule_id = f"npc-goal-schedule:{goal.goal_id}:{revision}"
        execution_id = f"npc-goal-execution:{goal.goal_id}:{revision}"
        event_id = f"npc-goal-event:{goal.goal_id}:{revision}"
        result_id = None
        if goal.action_type in ("travel", "discover", "acquire", "marry"):
            result_id = f"npc-goal-result:{goal.goal_id}:{revision}"
        schedule = NpcScheduleRecord(
            schedule_id=schedule_id,
            npc_id=goal.npc_id,
            due_at_shijin=max(current_shijin, goal.due_at_shijin or current_shijin),
            action_type=goal.action_type,
            target_id=goal.target_id,
            quest_id=goal.quest_id,
            precondition_key=goal.precondition_key,
            execution_id=execution_id,
            event_id=event_id,
            result_id=result_id,
            goal_id=goal.goal_id,
            status="pending",
        )
        schedules.append(schedule)
        goals = [
            goal.model_copy(update={"status": "계획됨", "schedule_id": schedule_id})
            if item.goal_id == goal.goal_id else item
            for item in goals
        ]
    return _replace_state(state, npc_schedules=schedules, npc_goals=goals)


def start_npc_travel(
    state: GameState,
    *,
    npc_id: str,
    route_id: str,
    travel_id: str,
    event_id: str,
    occurred_at: str,
    started_at_shijin: int,
) -> GameState:
    """Start a route-backed trip; the travel record persists independently of schedules."""
    npc = next((item for item in state.npcs if item.character_id == npc_id), None)
    if npc is None:
        raise ValueError("unknown NPC")
    if any(
        encounter.status == "진행중" and npc_id in encounter.participant_ids
        for encounter in state.combat_encounters
    ):
        raise ValueError("an NPC in active combat cannot start travel")
    if _npc_is_unable_to_act(state, npc):
        raise ValueError("an incapacitated NPC cannot start travel")
    route = next((item for item in state.travel_routes if item.route_id == route_id), None)
    if route is None:
        raise ValueError("unknown travel route")
    if _location_id(npc.location) != route.origin_location_id:
        raise ValueError("NPC is not at the route origin")
    if any(item.npc_id == npc_id and item.status == "이동중" for item in state.npc_travels):
        raise ValueError("NPC is already moving")
    _require_current_tick(state, started_at_shijin, "travel must start")
    if _event_exists(state, event_id):
        raise ValueError("duplicate event_id")

    travel = NpcTravelRecord(
        travel_id=travel_id,
        npc_id=npc_id,
        route_id=route_id,
        started_at_shijin=started_at_shijin,
        elapsed_shijin=0,
        current_location_id=route.origin_location_id,
        distance_traveled_li=Decimal("0"),
        status="이동중",
    )
    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=route.origin_location_id,
        cause="NPC 자율 이동 시작",
        related_entities=[npc_id, route_id],
        event_type="NPC 이동 시작",
        result="이동중",
    )
    return _replace_state(
        state,
        npc_travels=[*state.npc_travels, travel],
        events=[*state.events, event],
    )


def advance_npc_travel_record(
    travel: NpcTravelRecord,
    route: TravelRouteRecord,
    elapsed_shijin_delta: int,
) -> NpcTravelRecord:
    if isinstance(elapsed_shijin_delta, bool) or not isinstance(elapsed_shijin_delta, int) or elapsed_shijin_delta < 0:
        raise ValueError("elapsed_shijin_delta must be a non-negative integer")
    if route.route_id != travel.route_id:
        raise ValueError("travel record and route ID do not match")
    if travel.status != "이동중" or elapsed_shijin_delta == 0:
        return travel
    elapsed = min(
        route.total_travel_time_shijin,
        travel.elapsed_shijin + elapsed_shijin_delta,
    )
    location, distance, status = calculate_travel_progress(route, elapsed)
    return NpcTravelRecord(
        travel_id=travel.travel_id,
        npc_id=travel.npc_id,
        route_id=travel.route_id,
        started_at_shijin=travel.started_at_shijin,
        elapsed_shijin=elapsed,
        current_location_id=location,
        distance_traveled_li=distance,
        status=status,
    )


def advance_npc_travels(state: GameState, elapsed_shijin_delta: int) -> GameState:
    """Advance every active trip, even if its original schedule no longer exists."""
    if isinstance(elapsed_shijin_delta, bool) or not isinstance(elapsed_shijin_delta, int) or elapsed_shijin_delta < 0:
        raise ValueError("elapsed_shijin_delta must be a non-negative integer")
    routes = {route.route_id: route for route in state.travel_routes}
    npc_by_id = {npc.character_id: npc for npc in state.npcs}
    updated_travels = []
    arrived_quest_travels = []
    updated_npcs = list(state.npcs)
    schedules_by_travel_id = {
        schedule.result_id: schedule
        for schedule in state.npc_schedules
        if schedule.action_type == "travel" and schedule.result_id is not None
    }
    for travel in state.npc_travels:
        route = routes.get(travel.route_id)
        if route is None:
            raise ValueError(f"missing route for travel {travel.travel_id}")
        was_moving = travel.status == "이동중"
        updated = advance_npc_travel_record(travel, route, elapsed_shijin_delta)
        updated_travels.append(updated)
        if was_moving and updated.status == "도착":
            schedule = schedules_by_travel_id.get(updated.travel_id)
            if schedule is not None and schedule.quest_id is not None:
                arrival_event_id = f"npc-travel-arrived:{updated.travel_id}"
                if any(event.event_id == arrival_event_id for event in state.events):
                    raise ValueError("duplicate NPC travel arrival event")
                arrival_tick = updated.started_at_shijin + route.total_travel_time_shijin
                arrival_event = EventRecord(
                    event_id=arrival_event_id,
                    occurred_at=format_world_datetime(arrival_tick),
                    location=route.destination_location_id,
                    cause="NPC의 정본 경로 이동 완료",
                    related_entities=[updated.npc_id, updated.travel_id, route.route_id, route.destination_location_id],
                    event_type="NPC 이동 도착",
                    result="도착",
                    quest_id=schedule.quest_id,
                    actor_id=updated.npc_id,
                )
                arrived_quest_travels.append((updated, arrival_event, schedule))
        # Historical arrived/stopped records must never rewind an NPC's later location.
        if was_moving and updated.current_location_id != _location_id(npc_by_id[updated.npc_id].location):
            index = next(i for i, npc in enumerate(updated_npcs) if npc.character_id == updated.npc_id)
            updated_npcs[index] = updated_npcs[index].model_copy(
                update={"location": updated.current_location_id}
            )
    new_tick = state.world_tick_shijin + elapsed_shijin_delta
    arrived_ids = {travel.travel_id for travel in updated_travels if travel.status == "도착"}
    updated_goals = []
    schedule_by_id = {schedule.schedule_id: schedule for schedule in state.npc_schedules}
    for goal in state.npc_goals:
        schedule = schedule_by_id.get(goal.schedule_id) if goal.schedule_id else None
        if goal.status == "계획됨" and schedule is not None and schedule.action_type == "travel" and schedule.result_id in arrived_ids:
            route = routes[schedule.target_id]
            completion_tick = next(
                travel.started_at_shijin + route.total_travel_time_shijin
                for travel in updated_travels if travel.travel_id == schedule.result_id
            )
            updated_goals.append(goal.model_copy(update={"status": "완료", "completed_at_shijin": completion_tick}))
        else:
            updated_goals.append(goal)
    player = state.player
    player_travels = list(state.player_travels)
    updated_events = list(state.events)
    updated_events.extend(event for _, event, _ in arrived_quest_travels)
    for index, travel in enumerate(player_travels):
        if travel.status != "이동중":
            continue
        if player is None:
            raise ValueError("active player travel requires a player character")
        route = TravelRouteRecord(
            route_id=travel.travel_id,
            origin_location_id=travel.origin_location_id,
            destination_location_id=travel.destination_location_id,
            segments=travel.segments,
        )
        elapsed = min(
            sum(segment.travel_time_shijin for segment in travel.segments),
            travel.elapsed_shijin + elapsed_shijin_delta,
        )
        location, distance, route_status = calculate_travel_progress(route, elapsed)
        status = "도착" if route_status == "도착" else "이동중"
        player_travels[index] = travel.model_copy(update={
            "elapsed_shijin": elapsed,
            "current_location_id": location,
            "distance_traveled_li": distance,
            "status": status,
        })
        if location != _location_id(player.location):
            location_value = (
                {**player.location, "place": location, "location_id": location}
                if isinstance(player.location, dict) else location
            )
            player = player.model_copy(update={"location": location_value})
        if status == "도착":
            event_id = f"player-travel-arrived:{travel.travel_id}"
            if any(event.event_id == event_id for event in updated_events):
                raise ValueError("duplicate player travel arrival event")
            arrival_tick = travel.started_at_shijin + elapsed
            updated_events.append(EventRecord(
                event_id=event_id,
                occurred_at=format_world_datetime(arrival_tick),
                location=travel.destination_location_id,
                cause="플레이어의 경로 이동 완료",
                related_entities=[travel.player_id, travel.travel_id, *travel.route_ids],
                event_type="플레이어 이동 도착",
                result="도착",
            ))
    updated_state = _replace_state(
        state,
        player=player,
        player_travels=player_travels,
        events=updated_events,
        npc_travels=updated_travels,
        npcs=updated_npcs,
        npc_goals=updated_goals,
        world_tick_shijin=new_tick,
    )
    for travel, arrival_event, schedule in arrived_quest_travels:
        adjudication = evaluate_quest_objective(
            updated_state, schedule.quest_id, actor_id=travel.npc_id,
        )
        if adjudication.get("status") != "충족":
            continue
        participant = next((
            item for item in updated_state.quest_participations
            if item.quest_id == schedule.quest_id
            and item.character_id == travel.npc_id
        ), None)
        if participant is None or participant.status not in {"수락", "진행중"}:
            continue
        updated_state = update_quest_participation(
            updated_state,
            quest_id=schedule.quest_id,
            character_id=travel.npc_id,
            status="완료",
            current_shijin=new_tick,
        )
        participants = [
            item for item in updated_state.quest_participations
            if item.quest_id == schedule.quest_id
        ]
        if (
            participants
            and all(item.status not in {"수락", "진행중"} for item in participants)
            and any(item.status == "완료" for item in participants)
        ):
            completion_event = EventRecord(
                event_id=f"quest-completed:npc:travel:{travel.travel_id}",
                occurred_at=arrival_event.occurred_at,
                cause="NPC의 정본 이동 도착 증거 충족",
                related_entities=[schedule.quest_id, travel.npc_id],
                event_type="퀘스트 결과",
                result="완료",
                quest_id=schedule.quest_id,
                actor_id=travel.npc_id,
            )
            updated_state = finalize_quest(
                updated_state,
                quest_id=schedule.quest_id,
                outcome="완료",
                event=completion_event,
                current_shijin=new_tick,
            )
    return updated_state




def deliver_due_npc_messages(state: GameState, current_shijin: int) -> GameState:
    """Deliver only sent messages whose physical route duration has elapsed."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin < 0:
        raise ValueError("current_shijin must be a non-negative integer")
    if current_shijin != state.world_tick_shijin:
        raise ValueError("message delivery must use the current world tick")
    info_by_id = {info.information_id: info for info in state.information}
    character_by_id = {character.character_id: character for character in ([state.player] if state.player else []) + state.npcs}
    routes_by_id = {route.route_id: route for route in state.travel_routes}
    updated_information = list(state.information)
    updated_messages = []
    updated_events = list(state.events)
    for message in state.npc_messages:
        if not message.sent or message.delivered_at_shijin is not None or message.arrival_at_shijin > current_shijin:
            updated_messages.append(message)
            continue
        route = routes_by_id[message.route_id]
        recipient = character_by_id[message.recipient_id]
        if _location_id(recipient.location) != route.destination_location_id:
            updated_messages.append(message)
            continue
        for information_id in message.information_ids:
            info = info_by_id.get(information_id)
            if info is None or message.sender_id not in info.known_by:
                raise ValueError("message contains information the sender does not know")
            if message.recipient_id not in info.known_by:
                replacement = InformationRecord(
                    **{
                        **info.model_dump(),
                        "known_by": [*info.known_by, message.recipient_id],
                    }
                )
                index = next(i for i, item in enumerate(updated_information) if item.information_id == information_id)
                updated_information[index] = replacement
                info_by_id[information_id] = replacement
        delivery_event_id = f"npc-message-delivered:{message.message_id}"
        if any(event.event_id == delivery_event_id for event in updated_events):
            raise ValueError("duplicate NPC message delivery event")
        updated_events.append(EventRecord(
            event_id=delivery_event_id,
            occurred_at=format_world_datetime(current_shijin),
            location=message.destination_location_id,
            cause="정본 경로를 통한 NPC 서신 도착",
            related_entities=[
                message.sender_id,
                message.recipient_id,
                message.message_id,
                message.route_id,
            ],
            event_type="서신 도착",
            result="전달 완료",
        ))
        updated_messages.append(
            NpcMessageRecord(
                **{
                    **message.model_dump(),
                    "delivered_at_shijin": current_shijin,
                }
            )
        )
    return _replace_state(
        state,
        information=updated_information,
        npc_messages=updated_messages,
        events=updated_events,
    )


def _require_opportunity_conditions(
    opportunity,
    *,
    current_shijin: int,
    location_id: str,
    preconditions: dict[str, bool],
) -> None:
    if current_shijin < opportunity.available_from_shijin:
        raise ValueError("opportunity is not available yet")
    if opportunity.expires_at_shijin is not None and current_shijin >= opportunity.expires_at_shijin:
        raise ValueError("opportunity has expired")
    if location_id != opportunity.location_id:
        raise ValueError("character is not at the opportunity location")
    if preconditions.get(opportunity.precondition_key) is not True:
        raise ValueError("opportunity precondition is not explicitly true")


def record_opportunity_discovery(
    state: GameState,
    *,
    opportunity_id: str,
    character_id: str,
    location_id: str,
    current_shijin: int,
    preconditions: dict[str, bool],
    discovery_id: str,
    event_id: str,
    occurred_at: str,
    source: str = "현장",
) -> GameState:
    _require_current_tick(state, current_shijin, "opportunity discovery")
    if any(travel.npc_id == character_id and travel.status == "이동중" for travel in state.npc_travels):
        raise ValueError("a moving NPC cannot discover an opportunity")
    if any(travel.player_id == character_id and travel.status == "이동중" for travel in state.player_travels):
        raise ValueError("a traveling player cannot discover an opportunity")
    opportunity = next((item for item in state.opportunities if item.opportunity_id == opportunity_id), None)
    if opportunity is None:
        raise ValueError("unknown opportunity")
    actor = next(
        (character for character in ([state.player] if state.player else []) + state.npcs
         if character.character_id == character_id),
        None,
    )
    if actor is None:
        raise ValueError("unknown discovering character")
    npc_actor = next((npc for npc in state.npcs if npc.character_id == character_id), None)
    if _character_is_unable_to_act(state, actor):
        if npc_actor is not None:
            raise ValueError("an incapacitated or fighting NPC cannot discover an opportunity")
        raise ValueError("an incapacitated or fighting player cannot discover an opportunity")
    if _location_id(actor.location) != location_id:
        raise ValueError("supplied location does not match the character's saved location")
    if opportunity.acquisition is not None:
        raise ValueError("opportunity has already been acquired")
    if any(item.character_id == character_id for item in opportunity.discoveries):
        raise ValueError("character has already discovered this opportunity")
    _require_opportunity_conditions(
        opportunity,
        current_shijin=current_shijin,
        location_id=location_id,
        preconditions=preconditions,
    )
    if source == "정보" and not any(
        info.subject_id == opportunity_id and character_id in info.known_by
        for info in state.information
    ):
        raise ValueError("information-based discovery requires information known by the character")
    if _event_exists(state, event_id):
        raise ValueError("duplicate event_id")
    discovery = OpportunityDiscoveryRecord(
        discovery_id=discovery_id,
        character_id=character_id,
        discovered_at_shijin=current_shijin,
        event_id=event_id,
        source=source,
    )
    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=location_id,
        cause="기연 탐색",
        related_entities=[character_id, opportunity_id],
        event_type="기연 발견",
        result="발견",
    )
    updated_opportunities = [
        OpportunityRecord(
            **{
                **item.model_dump(),
                "discoveries": [*item.discoveries, discovery],
            }
        ) if item.opportunity_id == opportunity_id else item
        for item in state.opportunities
    ]
    return _replace_state(
        state,
        opportunities=updated_opportunities,
        events=[*state.events, event],
    )


def record_opportunity_acquisition(
    state: GameState,
    *,
    opportunity_id: str,
    character_id: str,
    location_id: str,
    current_shijin: int,
    preconditions: dict[str, bool],
    acquisition_id: str,
    event_id: str,
    occurred_at: str,
) -> GameState:
    _require_current_tick(state, current_shijin, "opportunity acquisition")
    if any(travel.npc_id == character_id and travel.status == "이동중" for travel in state.npc_travels):
        raise ValueError("a moving NPC cannot acquire an opportunity")
    if any(travel.player_id == character_id and travel.status == "이동중" for travel in state.player_travels):
        raise ValueError("a traveling player cannot acquire an opportunity")
    opportunity = next((item for item in state.opportunities if item.opportunity_id == opportunity_id), None)
    if opportunity is None:
        raise ValueError("unknown opportunity")
    actor = next(
        (character for character in ([state.player] if state.player else []) + state.npcs
         if character.character_id == character_id),
        None,
    )
    if actor is None:
        raise ValueError("unknown acquiring character")
    npc_actor = next((npc for npc in state.npcs if npc.character_id == character_id), None)
    if _character_is_unable_to_act(state, actor):
        if npc_actor is not None:
            raise ValueError("an incapacitated or fighting NPC cannot acquire an opportunity")
        raise ValueError("an incapacitated or fighting player cannot acquire an opportunity")
    if _location_id(actor.location) != location_id:
        raise ValueError("supplied location does not match the character's saved location")
    if opportunity.acquisition is not None:
        raise ValueError("opportunity has already been acquired")
    _require_opportunity_conditions(
        opportunity,
        current_shijin=current_shijin,
        location_id=location_id,
        preconditions=preconditions,
    )
    has_direct_discovery = any(
        discovery.character_id == character_id for discovery in opportunity.discoveries
    )
    has_public_knowledge = any(
        info.subject_id == opportunity_id
        and info.visibility == "공개"
        and character_id in info.known_by
        for info in state.information
    )
    if not (has_direct_discovery or has_public_knowledge):
        raise ValueError("character has neither discovered nor received public information about the opportunity")
    if _event_exists(state, event_id):
        raise ValueError("duplicate event_id")
    acquisition = OpportunityAcquisitionRecord(
        acquisition_id=acquisition_id,
        character_id=character_id,
        acquired_at_shijin=current_shijin,
        event_id=event_id,
    )
    event = EventRecord(
        event_id=event_id,
        occurred_at=occurred_at,
        location=location_id,
        cause="기연 획득",
        related_entities=[character_id, opportunity_id],
        event_type="기연 획득",
        result="획득",
    )

    reward_definitions = {
        reward.reward_definition_id: reward
        for reward in state.reward_definitions
    }
    reward_items = []
    reward_events = []
    for reward_id in opportunity.reward_definition_ids:
        reward = reward_definitions[reward_id]
        item_id = f"item:{acquisition_id}:{reward_id}"
        reward_event_id = f"{event_id}:reward:{reward_id}"
        reward_events.append(
            EventRecord(
                event_id=reward_event_id,
                occurred_at=occurred_at,
                location=location_id,
                cause="기연 획득 보상",
                related_entities=[character_id, opportunity_id, reward_id, item_id],
                event_type="물품 취득",
                result=f"{reward.name} 획득",
            )
        )
        reward_items.append(
            ItemRecord(
                item_id=item_id,
                category=reward.category,
                name=reward.name,
                quantity=reward.quantity,
                weight=reward.weight,
                owner_id=character_id,
                holder_id=character_id,
                current_location=location_id,
                status=reward.status,
                effect=reward.effect,
                source={
                    "source_type": "기연 보상",
                    "opportunity_id": opportunity_id,
                    "reward_definition_id": reward_id,
                    "acquisition_id": acquisition_id,
                },
                acquisition_event_id=reward_event_id,
                information_confidence=reward.information_confidence,
            )
        )
    updated_opportunities = [
        OpportunityRecord(
            **{
                **item.model_dump(),
                "acquisition": acquisition,
            }
        ) if item.opportunity_id == opportunity_id else item
        for item in state.opportunities
    ]
    return _replace_state(
        state,
        opportunities=updated_opportunities,
        items=[*state.items, *reward_items],
        events=[*state.events, event, *reward_events],
    )


def execute_npc_schedule(
    state: GameState,
    *,
    schedule_id: str,
    current_shijin: int,
    occurred_at: str,
    world_preconditions: dict[str, bool],
) -> GameState:
    """Execute one due schedule as a single validated state transition.

    Ineligible actions remain pending. No action cost or execution record is
    written for a deferred schedule. Trade dispatch is connected separately.
    """
    schedule = next((item for item in state.npc_schedules if item.schedule_id == schedule_id), None)
    if schedule is None:
        raise ValueError("unknown NPC schedule")
    _require_current_tick(state, current_shijin, "schedule execution")
    if schedule.status != "pending" or schedule.due_at_shijin > current_shijin:
        return state
    if any(
        encounter.status == "진행중" and schedule.npc_id in encounter.participant_ids
        for encounter in state.combat_encounters
    ):
        return state
    if not _schedule_precondition_is_met(state, schedule, world_preconditions):
        return state

    npc = next((item for item in state.npcs if item.character_id == schedule.npc_id), None)
    if npc is None:
        raise ValueError("scheduled NPC does not exist")
    if _npc_is_unable_to_act(state, npc):
        return state

    updated_travels = list(state.npc_travels)
    updated_opportunities = list(state.opportunities)
    updated_messages = list(state.npc_messages)
    updated_state = state
    new_events = []
    result_text = ""

    if schedule.action_type == "train":
        art = next(
            (item for item in npc.martial_arts if item.martial_art_id == schedule.target_id),
            None,
        )
        base_xp = _NPC_TRAINING_BASE_XP.get(npc.talent)
        if (
            art is None
            or base_xp is None
            or art.overall_mastery_stars is None
            or art.overall_mastery_xp is None
            or art.overall_mastery_stars >= 10
        ):
            new_events.append(EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="NPC 자율 수련 일정 실행",
                related_entities=[npc.character_id, schedule.target_id],
                event_type="NPC 수련",
                result="수련 중단: 성장 트랙 상한 또는 자료 불완전",
            ))
            result_text = "수련 중단"
        else:
            roll = secrets.randbelow(100) + 1
            gained_xp = (
                0 if roll <= 5 else
                base_xp if roll <= 85 else
                base_xp + base_xp // 2 if roll <= 97 else
                base_xp * 2
            )
            updated_npc = npc
            if gained_xp:
                from app.services.character_progression import apply_martial_art_mastery_xp

                updated_npc = apply_martial_art_mastery_xp(
                    npc,
                    martial_art_id=art.martial_art_id,
                    gained_xp=gained_xp,
                )
                updated_state = _replace_state(
                    state,
                    npcs=[
                        updated_npc.model_dump() if item.character_id == npc.character_id else item.model_dump()
                        for item in state.npcs
                    ],
                )
            new_events.append(EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="NPC 자율 수련",
                related_entities=[npc.character_id, art.martial_art_id],
                event_type="NPC 수련",
                conditions={
                    "goal_id": schedule.goal_id,
                    "training_type": "martial_art",
                    "target_id": art.martial_art_id,
                    "elapsed_shijin": 1,
                    "talent": npc.talent,
                    "base_xp_per_shijin": base_xp,
                    "quality_roll": roll,
                    "awarded_xp": gained_xp,
                },
                result=f"{art.name} 1시진 수련 · {gained_xp} XP",
            ))
            result_text = "무공 수련"
    elif schedule.action_type == "travel":
        if any(
            encounter.status == "진행중" and schedule.npc_id in encounter.participant_ids
            for encounter in state.combat_encounters
        ):
            return state
        route = next((item for item in state.travel_routes if item.route_id == schedule.target_id), None)
        if route is None:
            raise ValueError("scheduled route does not exist")
        if _location_id(npc.location) != route.origin_location_id:
            return state
        if any(item.npc_id == npc.character_id and item.status == "이동중" for item in state.npc_travels):
            return state
        if schedule.result_id is None:
            raise ValueError("travel schedule requires a travel ID")
        updated_travels.append(
            NpcTravelRecord(
                travel_id=schedule.result_id,
                npc_id=schedule.npc_id,
                route_id=schedule.target_id,
                started_at_shijin=current_shijin,
                elapsed_shijin=0,
                current_location_id=route.origin_location_id,
                distance_traveled_li=Decimal("0"),
                status="이동중",
            )
        )
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=route.origin_location_id,
                cause="NPC 자율 이동 시작",
                related_entities=[schedule.npc_id, route.route_id],
                event_type="NPC 이동 시작",
                result="이동중",
            )
        )
        result_text = "이동 시작"

    elif schedule.action_type == "discover":
        opportunity = next(
            (item for item in state.opportunities if item.opportunity_id == schedule.target_id),
            None,
        )
        if opportunity is None:
            raise ValueError("scheduled opportunity does not exist")
        if any(item.npc_id == npc.character_id and item.status == "이동중" for item in state.npc_travels):
            return state
        if _location_id(npc.location) != opportunity.location_id:
            return state
        if opportunity.acquisition is not None or any(
            item.character_id == npc.character_id for item in opportunity.discoveries
        ):
            return state
        if current_shijin < opportunity.available_from_shijin or (
            opportunity.expires_at_shijin is not None
            and current_shijin >= opportunity.expires_at_shijin
        ):
            return state
        if not _schedule_precondition_is_met(state, schedule, world_preconditions, key=opportunity.precondition_key):
            return state
        if schedule.result_id is None:
            raise ValueError("discovery schedule requires a discovery ID")
        discovery = OpportunityDiscoveryRecord(
            discovery_id=schedule.result_id,
            character_id=npc.character_id,
            discovered_at_shijin=current_shijin,
            event_id=schedule.event_id,
            source="현장",
        )
        updated_opportunities = [
            OpportunityRecord(
                **{**item.model_dump(), "discoveries": [*item.discoveries, discovery]}
            ) if item.opportunity_id == opportunity.opportunity_id else item
            for item in state.opportunities
        ]
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=opportunity.location_id,
                cause="기연 탐색",
                related_entities=[npc.character_id, opportunity.opportunity_id],
                event_type="기연 발견",
                result="발견",
            )
        )
        result_text = "기연 발견"

    elif schedule.action_type == "acquire":
        opportunity = next(
            (item for item in state.opportunities if item.opportunity_id == schedule.target_id),
            None,
        )
        if opportunity is None:
            raise ValueError("scheduled opportunity does not exist")
        if any(item.npc_id == npc.character_id and item.status == "이동중" for item in state.npc_travels):
            return state
        if _location_id(npc.location) != opportunity.location_id:
            return state
        if opportunity.acquisition is not None:
            return state
        if current_shijin < opportunity.available_from_shijin or (
            opportunity.expires_at_shijin is not None
            and current_shijin >= opportunity.expires_at_shijin
        ):
            return state
        if not _schedule_precondition_is_met(state, schedule, world_preconditions, key=opportunity.precondition_key):
            return state
        knows_opportunity = any(
            item.character_id == npc.character_id for item in opportunity.discoveries
        ) or any(
            info.subject_id == opportunity.opportunity_id
            and info.visibility == "공개"
            and npc.character_id in info.known_by
            for info in state.information
        )
        if not knows_opportunity:
            return state
        if schedule.result_id is None:
            raise ValueError("acquisition schedule requires an acquisition ID")
        effective_preconditions = dict(world_preconditions)
        effective_preconditions[opportunity.precondition_key] = True
        acquisition_input = GameState.model_validate({
            **state.model_dump(),
            "npc_schedules": [
                item.model_dump() for item in state.npc_schedules
                if item.schedule_id != schedule.schedule_id
            ],
            "npc_goals": [
                item.model_dump() for item in state.npc_goals
                if item.schedule_id != schedule.schedule_id
            ],
        })
        updated_state = record_opportunity_acquisition(
            acquisition_input,
            opportunity_id=opportunity.opportunity_id,
            character_id=npc.character_id,
            location_id=opportunity.location_id,
            current_shijin=current_shijin,
            preconditions=effective_preconditions,
            acquisition_id=schedule.result_id,
            event_id=schedule.event_id,
            occurred_at=occurred_at,
        )
        updated_opportunities = list(updated_state.opportunities)
        result_text = "기연 획득"



    elif schedule.action_type == "marry":
        partner = next(
            (item for item in state.npcs if item.character_id == schedule.target_id),
            None,
        )
        if partner is None or not _npc_marriage_is_eligible(
            state, npc.character_id, partner.character_id
        ):
            return state
        if schedule.result_id is None:
            raise ValueError("marriage schedule requires a marriage ID")

        marriage_input = GameState.model_validate({
            **state.model_dump(),
            "npc_schedules": [
                item.model_dump() for item in state.npc_schedules
                if item.schedule_id != schedule.schedule_id
            ],
            "npc_goals": [
                item.model_dump() for item in state.npc_goals
                if item.schedule_id != schedule.schedule_id
            ],
        })
        existing_family = next(
            (
                family for family in marriage_input.families
                if npc.character_id in family.member_ids
            ),
            None,
        ) or next(
            (
                family for family in marriage_input.families
                if partner.character_id in family.member_ids
            ),
            None,
        )
        family_id = existing_family.family_id if existing_family is not None else None
        if family_id is None:
            family_id = f"npc-family:{npc.character_id}"
            suffix = 1
            existing_family_ids = {family.family_id for family in marriage_input.families}
            while family_id in existing_family_ids:
                family_id = f"npc-family:{npc.character_id}:{suffix}"
                suffix += 1
            family_event = EventRecord(
                event_id=f"{schedule.event_id}:family",
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="NPC 혼인에 따른 신규 가문 창설",
                related_entities=[npc.character_id, partner.character_id],
                event_type="가문 창설",
                result=f"{npc.name} 가문",
            )
            updated_state = create_family(
                marriage_input,
                family_id=family_id,
                name=f"{npc.name} 가문",
                founder_id=npc.character_id,
                event=family_event,
                current_shijin=current_shijin,
            )
        else:
            updated_state = marriage_input
        marriage_event = EventRecord(
            event_id=schedule.event_id,
            occurred_at=occurred_at,
            location=_location_id(npc.location),
            cause="양측의 명시적 동의와 혼인 조건 충족에 따른 NPC 자율 혼인",
            related_entities=[npc.character_id, partner.character_id],
            event_type="혼인",
            result="혼인 성립",
        )
        updated_state = record_marriage(
            updated_state,
            family_id=family_id,
            marriage_id=f"marriage:{schedule.result_id}",
            partner_ids=[npc.character_id, partner.character_id],
            event=marriage_event,
            current_shijin=current_shijin,
        )
        from app.services.relationships import record_npc_marriage_consent
        for subject_id, partner_id in (
            (npc.character_id, partner.character_id),
            (partner.character_id, npc.character_id),
        ):
            consent_event = EventRecord(
                event_id=f"{schedule.event_id}:consent-used:{subject_id}",
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="혼인 성립에 따른 명시적 동의의 일회성 소비",
                related_entities=[subject_id, partner_id],
                event_type="관계 변화",
                result="사용됨",
            )
            updated_state = record_npc_marriage_consent(
                updated_state,
                subject_id=subject_id,
                partner_id=partner_id,
                status="사용됨",
                event=consent_event,
                current_shijin=current_shijin,
            )
        result_text = "혼인 성립"

    elif schedule.action_type == "share_information":
        plan = next(
            (item for item in state.information_transmission_plans if item.plan_id == schedule.target_id),
            None,
        )
        if plan is None or plan.status != "대기":
            raise ValueError("scheduled information plan does not exist or is not pending")
        if schedule.npc_id != plan.sender_id or schedule.event_id in {
            plan.plan_event_id, plan.transmission_event_id,
        }:
            raise ValueError("information schedule sender or event ID does not match its plan")
        recipient = next(
            (item for item in ([state.player] if state.player is not None else []) + state.npcs
             if item.character_id == plan.recipient_id),
            None,
        )
        if recipient is None:
            raise ValueError("information plan recipient does not exist")
        if _character_is_unable_to_act(state, recipient):
            return state
        # A plan records intent, not a guarantee that the recipient remains
        # physically available. Defer it until direct contact is possible.
        if _location_id(npc.location) != _location_id(recipient.location):
            return state
        recipient_npc = next(
            (item for item in state.npcs if item.character_id == plan.recipient_id),
            None,
        )
        if recipient_npc is not None and (
            _npc_is_unable_to_act(state, recipient_npc)
            or any(
                travel.npc_id == recipient_npc.character_id and travel.status == "이동중"
                for travel in state.npc_travels
            )
        ):
            return state
        if any(
            travel.player_id == recipient.character_id and travel.status == "이동중"
            for travel in state.player_travels
        ):
            return state
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            return state
        transmission_input = GameState.model_validate({
            **state.model_dump(),
            "npc_schedules": [
                item.model_dump() for item in state.npc_schedules
                if item.schedule_id != schedule.schedule_id
            ],
            "npc_goals": [
                item.model_dump() for item in state.npc_goals
                if item.schedule_id != schedule.schedule_id
            ],
            "information_transmission_plans": [
                item.model_dump() for item in state.information_transmission_plans
                if item.plan_id != plan.plan_id
            ],
        })
        from app.services.information import transmit_information
        updated_state = transmit_information(
            transmission_input,
            transmission_id=plan.transmission_id,
            source_information_id=plan.source_information_id,
            sender_id=plan.sender_id,
            recipient_id=plan.recipient_id,
            mode=plan.mode,
            event_id=plan.transmission_event_id,
            occurred_at=occurred_at,
            current_shijin=current_shijin,
            resulting_information_id=plan.resulting_information_id,
            transmitted_summary=plan.transmitted_summary,
            recipient_belief=plan.recipient_belief,
        )
        delivered_plan = plan.model_copy(update={"status": "전달"})
        updated_state = GameState.model_validate({
            **updated_state.model_dump(),
            "information_transmission_plans": [
                *updated_state.information_transmission_plans,
                delivered_plan.model_dump(),
            ],
        })
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=_location_id(next(npc for npc in state.npcs if npc.character_id == plan.sender_id).location),
                cause="NPC 정보 전달 일정 실행",
                related_entities=[schedule.npc_id, plan.plan_id],
                event_type="NPC 정보 전달 실행",
                actor_id=schedule.npc_id,
                result=plan.mode,
                information_visibility="비공개" if plan.mode == "유출" else "공개",
            )
        )
        result_text = "정보 전달"

    elif schedule.action_type == "accept_quest":
        quest = next(
            (item for item in state.quests if item.quest_id == schedule.target_id),
            None,
        )
        if quest is None:
            raise ValueError("scheduled quest does not exist")
        updated_state = accept_npc_quest(
            state,
            quest_id=quest.quest_id,
            character_id=npc.character_id,
            current_shijin=current_shijin,
        )
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="NPC 자율 퀘스트 수락",
                related_entities=[npc.character_id, quest.quest_id],
                event_type="퀘스트 수락",
                result="수락",
            )
        )
        result_text = "퀘스트 수락"


    elif schedule.action_type == "trade":
        offer = next(
            (item for item in state.trade_offers if item.offer_id == schedule.target_id),
            None,
        )
        if offer is None:
            raise ValueError("scheduled trade offer does not exist")
        if offer.status != "대기":
            return state
        if npc.character_id not in {offer.buyer_id, offer.seller_id}:
            raise ValueError("scheduled NPC must be a party to the agreed trade")
        if schedule.event_id in {offer.offer_event_id, offer.currency_event_id, offer.item_event_id}:
            raise ValueError("trade schedule event ID must be distinct from reserved offer events")
        settlement_input = GameState.model_validate({
            **state.model_dump(),
            "npc_schedules": [
                item.model_dump() for item in state.npc_schedules
                if item.schedule_id != schedule.schedule_id
            ],
            "trade_offers": [
                item.model_dump() for item in state.trade_offers
                if item.offer_id != offer.offer_id
            ],
            "npc_goals": [
                item.model_dump() for item in state.npc_goals
                if item.schedule_id != schedule.schedule_id
            ],
        })
        updated_state = settle_item_trade(
            settlement_input,
            trade_id=offer.offer_id,
            buyer_id=offer.buyer_id,
            seller_id=offer.seller_id,
            item_id=offer.item_id,
            amount_wen=offer.amount_wen,
            trade_location_id=offer.location_id,
            buyer_agreed=offer.buyer_agreed,
            seller_agreed=offer.seller_agreed,
            currency_transaction_id=offer.currency_transaction_id,
            currency_event_id=offer.currency_event_id,
            item_event_id=offer.item_event_id,
            occurred_at=occurred_at,
            current_shijin=current_shijin,
        )
        completed_offer = offer.model_copy(update={"status": "체결"})
        updated_state = GameState.model_validate({
            **updated_state.model_dump(),
            "trade_offers": [*updated_state.trade_offers, completed_offer.model_dump()],
        })
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=offer.location_id,
                cause="NPC 합의 거래 일정 실행",
                related_entities=[schedule.npc_id, offer.offer_id],
                event_type="NPC 거래 실행",
                result="거래 체결",
            )
        )
        result_text = "거래 체결"

    elif schedule.action_type == "send_message":
        message = next(
            (item for item in state.npc_messages if item.message_id == schedule.target_id),
            None,
        )
        if message is None:
            raise ValueError("scheduled message does not exist")
        if message.sender_id != npc.character_id or message.sent_at_shijin > schedule.due_at_shijin:
            raise ValueError("scheduled message sender/time mismatch")
        route = next((item for item in state.travel_routes if item.route_id == message.route_id), None)
        recipient = next(
            (item for item in ([state.player] if state.player else []) + state.npcs
             if item.character_id == message.recipient_id),
            None,
        )
        if route is None or recipient is None:
            raise ValueError("scheduled message route or recipient is missing")
        if _location_id(npc.location) != route.origin_location_id:
            return state
        if any(
            travel.npc_id == npc.character_id and travel.status == "이동중"
            for travel in state.npc_travels
        ):
            return state
        # The recipient need not be waiting at the destination when the message
        # is sent. Delivery is physical and remains pending until arrival and
        # the recipient's later presence at the destination.
        if message.sent or current_shijin < schedule.due_at_shijin:
            return state
        # A delayed dispatch starts a fresh physical journey now. The
        # canonical message invariant requires arrival = dispatch + route time.
        actual_arrival = current_shijin + route.total_travel_time_shijin
        updated_messages = [
            NpcMessageRecord(**{
                **item.model_dump(),
                "sent": True,
                "sent_at_shijin": current_shijin,
                "arrival_at_shijin": actual_arrival,
            })
            if item.message_id == message.message_id else item
            for item in state.npc_messages
        ]
        new_events.append(
            EventRecord(
                event_id=schedule.event_id,
                occurred_at=occurred_at,
                location=_location_id(npc.location),
                cause="NPC 서신 발송",
                related_entities=[npc.character_id, message.recipient_id, message.message_id],
                event_type="서신 발송",
                result="전달 대기",
            )
        )
        result_text = "서신 발송"


    else:
        raise ValueError(f"unsupported NPC schedule action: {schedule.action_type}")

    # Build the execution ledger before validating the newly created event.
    # Pending schedules reserve their event IDs, so the event and executed status
    # must enter the validated GameState atomically.
    updated_schedule = NpcScheduleRecord(
        **{**schedule.model_dump(), "status": "executed"}
    )
    updated_schedules = [
        updated_schedule if item.schedule_id == schedule.schedule_id else item
        for item in state.npc_schedules
    ]
    execution = ScheduleExecutionRecord(
        execution_id=schedule.execution_id,
        schedule_id=schedule.schedule_id,
        npc_id=schedule.npc_id,
        executed_at_shijin=current_shijin,
        event_id=schedule.event_id,
        result=result_text,
    )
    updated_goals = [
        goal.model_copy(update={"status": "완료", "completed_at_shijin": current_shijin})
        if schedule.goal_id == goal.goal_id and schedule.action_type != "travel" else goal
        for goal in updated_state.npc_goals
    ]
    if schedule.goal_id is not None and not any(goal.goal_id == schedule.goal_id for goal in updated_goals):
        original_goal = next((goal for goal in state.npc_goals if goal.goal_id == schedule.goal_id), None)
        if original_goal is None:
            raise ValueError("executed schedule references a missing NPC goal")
        if schedule.action_type != "travel":
            updated_goals.append(original_goal.model_copy(update={
                "status": "완료",
                "completed_at_shijin": current_shijin,
            }))

    # Merge action-specific events and attach strict quest provenance only to
    # events created by this exact scheduled action and involving its actor.
    original_event_ids = {event.event_id for event in state.events}
    events_after_execution = list(updated_state.events)
    event_ids_after_execution = {event.event_id for event in events_after_execution}
    for event in new_events:
        if event.event_id not in event_ids_after_execution:
            events_after_execution.append(event)
            event_ids_after_execution.add(event.event_id)
    if schedule.quest_id is not None:
        contribution_category_by_event_type = {
            "NPC 정보 전달 실행": "intelligence",
            "기연 발견": "investigation",
            "기연 획득": "investigation",
            "NPC 거래 실행": "negotiation",
        }
        attributed_events = []
        for event in events_after_execution:
            if (
                event.event_id in original_event_ids
                or schedule.npc_id not in event.related_entities
            ):
                attributed_events.append(event)
                continue
            update = {
                "quest_id": schedule.quest_id,
                "actor_id": schedule.npc_id,
            }
            category = contribution_category_by_event_type.get(event.event_type)
            if category is not None:
                impact = dict(event.impact) if isinstance(event.impact, dict) else {}
                units = impact.get("quest_contribution_units")
                units = dict(units) if isinstance(units, dict) else {}
                prior = units.get(category, 0)
                if isinstance(prior, bool) or not isinstance(prior, (int, float, Decimal)):
                    raise ValueError("invalid existing NPC quest contribution evidence")
                units[category] = prior + 1
                impact["quest_contribution_units"] = units
                update["impact"] = impact
            attributed_events.append(event.model_copy(update=update))
        events_after_execution = attributed_events
    updated_state = _replace_state(
        updated_state,
        events=events_after_execution,
        npc_schedules=updated_schedules,
        schedule_executions=[*state.schedule_executions, execution],
        npc_goals=updated_goals,
        npc_travels=updated_travels,
        opportunities=updated_opportunities,
        npc_messages=updated_messages,
    )

    # An NPC is completed only when the existing actor-scoped evidence evaluator
    # confirms every explicit objective requirement for this quest.
    if schedule.quest_id is not None:
        adjudication = evaluate_quest_objective(
            updated_state, schedule.quest_id, actor_id=schedule.npc_id,
        )
        if adjudication.get("status") == "충족":
            participant = next((
                item for item in updated_state.quest_participations
                if item.quest_id == schedule.quest_id
                and item.character_id == schedule.npc_id
            ), None)
            if participant is not None and participant.status in {"수락", "진행중"}:
                updated_state = update_quest_participation(
                    updated_state,
                    quest_id=schedule.quest_id,
                    character_id=schedule.npc_id,
                    status="완료",
                    current_shijin=current_shijin,
                )
                participants = [
                    item for item in updated_state.quest_participations
                    if item.quest_id == schedule.quest_id
                ]
                if (
                    participants
                    and all(item.status not in {"수락", "진행중"} for item in participants)
                    and any(item.status == "완료" for item in participants)
                ):
                    completion_event = EventRecord(
                        event_id=f"quest-completed:npc:{schedule.execution_id}",
                        occurred_at=occurred_at,
                        cause="NPC의 정본 퀘스트 목표 증거 충족",
                        related_entities=[schedule.quest_id, schedule.npc_id],
                        event_type="퀘스트 결과",
                        result="완료",
                        quest_id=schedule.quest_id,
                        actor_id=schedule.npc_id,
                    )
                    updated_state = finalize_quest(
                        updated_state,
                        quest_id=schedule.quest_id,
                        outcome="완료",
                        event=completion_event,
                        current_shijin=current_shijin,
                    )

    return updated_state


def run_due_npc_schedules(
    state: GameState,
    *,
    current_shijin: int,
    occurred_at: str,
    world_preconditions: dict[str, bool],
) -> GameState:
    """Run due NPC schedules in deterministic NPC-ID order as one pure update."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin < 0:
        raise ValueError("current_shijin must be a non-negative integer")
    if current_shijin != state.world_tick_shijin:
        raise ValueError("schedule processing must use the current world tick")
    due = sorted(
        (
            item for item in state.npc_schedules
            if item.status == "pending" and item.due_at_shijin <= current_shijin
        ),
        key=lambda item: (item.npc_id, item.due_at_shijin, item.schedule_id),
    )
    updated = state
    for schedule in due:
        updated = execute_npc_schedule(
            updated,
            schedule_id=schedule.schedule_id,
            current_shijin=current_shijin,
            occurred_at=occurred_at,
            world_preconditions=world_preconditions,
        )
    return updated


NPC_HOSTILITY_COMBAT_THRESHOLD = 80
NPC_GRUDGE_COMBAT_THRESHOLD = 90


def generate_npc_hostility_encounters(
    state: GameState, *, current_shijin: int, occurred_at: str,
) -> GameState:
    """Start NPC-only encounters from event-backed, explicit high hostility."""
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("NPC hostility decisions must use the current world clock")
    if not isinstance(occurred_at, str) or not occurred_at.strip():
        return state

    npcs = {npc.character_id: npc for npc in state.npcs}
    traveling = {
        travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
    }
    active = {
        character_id for encounter in state.combat_encounters
        if encounter.status == "진행중"
        for character_id in encounter.participant_ids
    }
    updated = state
    engaged: set[str] = set()
    from app.services.combat import start_combat_encounter

    relationships = sorted(
        state.relationships,
        key=lambda item: (item.subject_id, item.target_id),
    )
    for relationship in relationships:
        attacker_id, target_id = relationship.subject_id, relationship.target_id
        if (
            attacker_id == target_id
            or attacker_id not in npcs
            or target_id not in npcs
            or attacker_id in engaged
            or target_id in engaged
            or attacker_id in traveling
            or target_id in traveling
            or attacker_id in active
            or target_id in active
        ):
            continue
        hostility = (
            relationship.hostility
            if isinstance(relationship.hostility, int)
            and not isinstance(relationship.hostility, bool)
            and 0 <= relationship.hostility <= 100 else 0
        )
        grudge = (
            relationship.grudge
            if isinstance(relationship.grudge, int)
            and not isinstance(relationship.grudge, bool)
            and 0 <= relationship.grudge <= 100 else 0
        )
        if (
            hostility < NPC_HOSTILITY_COMBAT_THRESHOLD
            and grudge < NPC_GRUDGE_COMBAT_THRESHOLD
        ):
            continue
        source_event = next(
            (event for event in updated.events if event.event_id == relationship.cause_event_id),
            None,
        )
        if (
            source_event is None
            or source_event.event_type != "관계 변화"
            or source_event.information_visibility == "비공개"
            or not {attacker_id, target_id}.issubset(set(source_event.related_entities))
        ):
            continue
        attacker, target = npcs[attacker_id], npcs[target_id]
        location_id = _location_id(attacker.location)
        if (
            location_id is None
            or location_id != _location_id(target.location)
            or _npc_is_unable_to_act(updated, attacker)
            or _npc_is_unable_to_act(updated, target)
        ):
            continue
        encounter_id = f"npc-hostility:{attacker_id}:{target_id}:{current_shijin}"
        if any(item.encounter_id == encounter_id for item in updated.combat_encounters):
            continue
        try:
            updated = start_combat_encounter(
                updated,
                encounter_id=encounter_id,
                participant_ids=[attacker_id, target_id],
                side_by_participant={attacker_id: "공격측", target_id: "방어측"},
                location_id=location_id,
                occurred_at=occurred_at,
                current_shijin=current_shijin,
            )
        except ValueError as exc:
            # Incomplete combat sheets are not silently filled with invented stats.
            if any(token in str(exc) for token in (
                "combat AP requires", "combat requires HP", "cultivation realm",
                "zero HP", "incapacitating injury",
            )):
                continue
            raise
        start_event_id = f"{encounter_id}:start"
        events = list(updated.events)
        for index, event in enumerate(events):
            if event.event_id == start_event_id:
                conditions = dict(event.conditions) if isinstance(event.conditions, dict) else {}
                conditions["autonomous_hostility"] = {
                    "relationship_event_id": relationship.cause_event_id,
                    "hostility": hostility,
                    "grudge": grudge,
                    "hostility_threshold": NPC_HOSTILITY_COMBAT_THRESHOLD,
                    "grudge_threshold": NPC_GRUDGE_COMBAT_THRESHOLD,
                    "aggressor_id": attacker_id,
                }
                events[index] = event.model_copy(update={"conditions": conditions})
                break
        updated = _replace_state(updated, events=events)
        engaged.update((attacker_id, target_id))
        active.update((attacker_id, target_id))
    return updated


def _try_npc_autonomous_retreat(
    state: GameState,
    *,
    encounter_id: str,
    current_shijin: int,
) -> GameState:
    """Apply the canonical low-HP solo-survivor retreat using an existing route."""
    encounter = next(
        (item for item in state.combat_encounters if item.encounter_id == encounter_id),
        None,
    )
    if encounter is None or encounter.status != "진행중":
        return state
    npc_id = encounter.current_actor_id
    npc = next((item for item in state.npcs if item.character_id == npc_id), None)
    if npc is None or npc.hp is None or npc.max_hp is None or npc.max_hp <= 0:
        return state
    if npc.hp <= 0 or npc.hp * 100 > npc.max_hp * 20:
        return state
    if encounter.ap_remaining.get(npc_id, 0) < 1 or _npc_has_incapacitating_injury(npc):
        return state

    if encounter.side_by_participant:
        sides = encounter.side_by_participant
        side_ids = set(sides.values())
        if len(side_ids) != 2:
            return state
        retreating_side = sides[npc_id]
        opposing_side = next(side_id for side_id in side_ids if side_id != retreating_side)
        retreating_ids = [
            participant_id for participant_id in encounter.participant_ids
            if sides[participant_id] == retreating_side
        ]
        opposing_ids = [
            participant_id for participant_id in encounter.participant_ids
            if sides[participant_id] == opposing_side
        ]
    else:
        if len(encounter.participant_ids) != 2:
            return state
        retreating_side = npc_id
        opposing_side = next(item for item in encounter.participant_ids if item != npc_id)
        retreating_ids = [npc_id]
        opposing_ids = [opposing_side]

    npcs_by_id = {item.character_id: item for item in state.npcs}

    def able_to_continue(character_id: str) -> bool:
        character = npcs_by_id.get(character_id)
        if character is None:
            return False
        if character.hp is not None and character.hp <= 0:
            return False
        return not _npc_has_incapacitating_injury(character)

    active_allies = [item for item in retreating_ids if able_to_continue(item)]
    active_opponents = [item for item in opposing_ids if able_to_continue(item)]
    if active_allies != [npc_id] or not active_opponents:
        return state

    origin = _location_id(npc.location)
    if origin is None:
        return state
    available_routes = [
        route for route in state.travel_routes
        if route.origin_location_id == origin
        and route.destination_location_id != origin
    ]
    if not available_routes:
        return state
    route = min(
        available_routes,
        key=lambda item: (item.total_travel_time_shijin, item.route_id),
    )

    retreat_event_id = f"npc-retreat:{encounter_id}:{npc_id}"
    result_event_id = f"npc-retreat-result:{encounter_id}:{npc_id}"
    travel_event_id = f"npc-retreat-travel:{encounter_id}:{npc_id}"
    travel_id = f"npc-retreat-trip:{encounter_id}:{npc_id}"
    if any(
        event.event_id in {retreat_event_id, result_event_id, travel_event_id}
        for event in state.events
    ) or any(item.travel_id == travel_id for item in state.npc_travels):
        raise ValueError("NPC retreat record already exists")

    winner_id = sorted(active_opponents, key=lambda item: encounter.turn_order.index(item))[0]
    remaining_ap = dict(encounter.ap_remaining)
    remaining_ap[npc_id] -= 1
    ended_encounter = encounter.model_copy(update={
        "ap_remaining": remaining_ap,
        "current_actor_id": None,
        "status": "종료",
        "winner_id": winner_id,
        "winner_side_id": opposing_side,
        "active_defenses": {},
        "passive_defenses": {},
        "pending_attack": None,
    })
    occurred_at = format_world_datetime(current_shijin)
    retreat_event = EventRecord(
        event_id=retreat_event_id,
        occurred_at=occurred_at,
        location=origin,
        cause=f"{npc.name}이 불리한 전황에서 후퇴",
        related_entities=[encounter_id, npc_id, route.route_id],
        actor_id=npc_id,
        event_type="전투 행동",
        conditions={
            "action": "후퇴",
            "ap_spent": 1,
            "hp": npc.hp,
            "max_hp": npc.max_hp,
            "hp_percent": npc.hp * 100 // npc.max_hp,
            "route_id": route.route_id,
        },
        result="기존 경로를 이용해 전투에서 이탈",
    )
    result_event = EventRecord(
        event_id=result_event_id,
        occurred_at=occurred_at,
        location=origin,
        cause="상대 NPC의 후퇴로 전투 종료",
        related_entities=[encounter_id, npc_id, winner_id],
        event_type="전투 결과",
        conditions={
            "retreated_character_id": npc_id,
            "winner_side_id": opposing_side,
            "route_id": route.route_id,
        },
        result="후퇴한 측의 패배",
    )
    updated = _replace_state(
        state,
        combat_encounters=[
            ended_encounter if item.encounter_id == encounter_id else item
            for item in state.combat_encounters
        ],
        events=[*state.events, retreat_event, result_event],
    )
    return start_npc_travel(
        updated,
        npc_id=npc_id,
        route_id=route.route_id,
        travel_id=travel_id,
        event_id=travel_event_id,
        occurred_at=occurred_at,
        started_at_shijin=current_shijin,
    )


def run_npc_only_combat_turns(state: GameState, *, current_shijin: int) -> GameState:
    """Advance one due NPC turn block in each active encounter without the player.

    This reuses the existing server-authoritative NPC combat action path. It
    does not create encounters, choose hostile targets, or invent combatants.
    NPCs without a complete affordable attack technique leave the encounter
    unchanged rather than blocking the world clock.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("NPC-only combat must use the current world clock")

    player_id = state.player.character_id if state.player is not None else None
    npc_ids = {item.character_id for item in state.npcs}
    encounter_ids = [
        item.encounter_id
        for item in sorted(state.combat_encounters, key=lambda row: row.encounter_id)
        if item.status == "진행중"
        and item.pending_attack is None
        and (player_id is None or player_id not in item.participant_ids)
        and item.current_actor_id in npc_ids
    ]
    updated = state
    if not encounter_ids:
        return updated

    from app.services.player_combat_actions import PlayerCombatActions
    from app.services.session import GameSession

    for encounter_id in encounter_ids:
        updated = _try_npc_autonomous_retreat(
            updated,
            encounter_id=encounter_id,
            current_shijin=current_shijin,
        )
        encounter = next(
            (item for item in updated.combat_encounters if item.encounter_id == encounter_id),
            None,
        )
        if encounter is None or encounter.status != "진행중":
            continue
        session = GameSession(updated)
        try:
            PlayerCombatActions(session).take_npc_turn(
                encounter_id=encounter_id,
                expected_world_tick=current_shijin,
            )
        except ValueError as exc:
            if "NPC has no affordable attack technique with complete combat data" in str(exc):
                continue
            raise
        updated = session.snapshot()
    return updated


def complete_npc_quests_from_evidence(
    state: GameState,
    *,
    current_shijin: int,
    occurred_at: str,
) -> GameState:
    """Complete NPC quest participations only from actor-scoped canonical evidence.

    This pass deliberately excludes player participations. Unsupported objective
    shapes, missing evidence, expired deadlines, and ambiguous actor provenance
    remain unchanged for explicit adjudication rather than being guessed.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("NPC quest evidence evaluation must use the current world tick")

    npc_ids = {npc.character_id for npc in state.npcs}
    updated = state
    for quest in sorted(state.quests, key=lambda item: item.quest_id):
        if quest.status in {"완료", "실패", "취소"}:
            continue
        active_npcs = sorted(
            (
                item for item in updated.quest_participations
                if item.quest_id == quest.quest_id
                and item.character_id in npc_ids
                and item.status in {"수락", "진행중"}
            ),
            key=lambda item: item.character_id,
        )
        for participation in active_npcs:
            adjudication = evaluate_quest_objective(
                updated, quest.quest_id, actor_id=participation.character_id,
            )
            if adjudication.get("status") != "충족":
                continue
            updated = update_quest_participation(
                updated,
                quest_id=quest.quest_id,
                character_id=participation.character_id,
                status="완료",
                current_shijin=current_shijin,
            )

        participants = [
            item for item in updated.quest_participations
            if item.quest_id == quest.quest_id
        ]
        if not any(item.character_id in npc_ids for item in participants):
            continue
        if (
            not participants
            or any(item.status in {"수락", "진행중"} for item in participants)
            or not any(item.status == "완료" for item in participants)
        ):
            continue
        current_quest = next(
            item for item in updated.quests if item.quest_id == quest.quest_id
        )
        if current_quest.status in {"완료", "실패", "취소"}:
            continue
        if not isinstance(occurred_at, str) or not occurred_at.strip():
            raise ValueError("NPC quest finalization requires a canonical timestamp")
        completed_ids = sorted(
            item.character_id for item in participants if item.status == "완료"
        )
        digest = hashlib.sha256(
            f"{quest.quest_id}|{current_shijin}|{','.join(completed_ids)}".encode("utf-8")
        ).hexdigest()[:24]
        completion_event = EventRecord(
            event_id=f"quest-completed:npc:auto:{digest}",
            occurred_at=occurred_at,
            cause="NPC 참여자의 정본 목표 증거 충족",
            related_entities=[quest.quest_id, *completed_ids],
            event_type="퀘스트 결과",
            result="완료",
            quest_id=quest.quest_id,
        )
        updated = finalize_quest(
            updated,
            quest_id=quest.quest_id,
            outcome="완료",
            event=completion_event,
            current_shijin=current_shijin,
        )
    return updated


def advance_world_time(
    state: GameState,
    *,
    elapsed_shijin: int,
    occurred_at_by_tick: dict[int, str],
    world_preconditions_by_tick: dict[int, dict[str, bool]],
) -> GameState:
    """Advance the world clock and process NPC movement, messages, and schedules.

    Each two-hour shijin is processed in order. The function is pure from the
    caller's perspective: if any transition fails, no partially updated state
    is returned. The caller supplies calendar timestamps and explicit world
    preconditions; this module does not invent calendar conversions.
    """
    if isinstance(elapsed_shijin, bool) or not isinstance(elapsed_shijin, int) or elapsed_shijin < 0:
        raise ValueError("elapsed_shijin must be a non-negative integer")
    updated = state
    for tick in range(state.world_tick_shijin + 1, state.world_tick_shijin + elapsed_shijin + 1):
        updated = advance_npc_travels(updated, 1)
        updated = deliver_due_npc_messages(updated, tick)
        timestamp = occurred_at_by_tick.get(tick)
        updated = generate_npc_opportunity_goals(
            updated, current_shijin=updated.world_tick_shijin, occurred_at=timestamp,
        )
        updated = generate_npc_faction_information_plans(
            updated, current_shijin=updated.world_tick_shijin, occurred_at=timestamp or "",
        )
        updated = generate_npc_information_goals(
            updated, current_shijin=updated.world_tick_shijin,
        )
        updated = generate_npc_trade_goals(
            updated, current_shijin=updated.world_tick_shijin,
        )
        updated = generate_npc_message_goals(
            updated, current_shijin=updated.world_tick_shijin,
        )
        updated = generate_npc_quest_goals(
            updated, current_shijin=updated.world_tick_shijin,
        )
        updated = generate_npc_marriage_consent_decisions(
            updated,
            current_shijin=updated.world_tick_shijin,
            occurred_at=timestamp,
        )
        updated = generate_npc_marriage_goals(
            updated,
            current_shijin=updated.world_tick_shijin,
            occurred_at=timestamp,
        )
        updated = generate_npc_training_goals(
            updated, current_shijin=updated.world_tick_shijin,
        )
        updated = plan_npc_goal_schedules(updated, current_shijin=updated.world_tick_shijin)
        updated = advance_character_ages(updated, current_shijin=tick, occurred_at=timestamp)
        preconditions = world_preconditions_by_tick.get(tick, {})
        npc_by_id = {npc.character_id: npc for npc in updated.npcs}
        moving_npc_ids = {
            travel.npc_id for travel in updated.npc_travels if travel.status == "이동중"
        }
        needs_timestamp = any(
            item.status == "pending"
            and item.due_at_shijin <= tick
            and item.npc_id in npc_by_id
            and not _npc_is_unable_to_act(updated, npc_by_id[item.npc_id])
            and not (
                item.action_type in {"discover", "acquire"}
                and item.npc_id in moving_npc_ids
            )
            and _schedule_precondition_is_met(updated, item, preconditions)
            for item in updated.npc_schedules
        )
        if needs_timestamp and (not isinstance(timestamp, str) or not timestamp):
            raise ValueError(f"calendar timestamp is required for scheduled actions at shijin tick {tick}")
        if not isinstance(timestamp, str):
            timestamp = ""
        updated = run_due_npc_schedules(
            updated,
            current_shijin=tick,
            occurred_at=timestamp,
            world_preconditions=preconditions,
        )
        updated = generate_npc_hostility_encounters(
            updated, current_shijin=tick, occurred_at=timestamp,
        )
        updated = run_npc_only_combat_turns(updated, current_shijin=tick)
        updated = complete_npc_quests_from_evidence(
            updated, current_shijin=tick, occurred_at=timestamp,
        )
        # Deadline checks run after scheduled actions at this shijin so a
        # participant has the full final interval to complete their objective.
        from app.services.quests import expire_due_quest_participations

        updated = expire_due_quest_participations(
            updated,
            current_shijin=tick,
            occurred_at=timestamp or "",
        )
    return updated


__all__ = [
    "advance_npc_travel_record",
    "advance_npc_travels",
    "deliver_due_npc_messages",
    "record_opportunity_acquisition",
    "record_opportunity_discovery",
    "start_npc_travel",
    "execute_npc_schedule",
    "run_due_npc_schedules",
    "run_npc_only_combat_turns",
    "generate_npc_hostility_encounters",
    "advance_world_time",
    "complete_npc_quests_from_evidence",
    "create_npc_goal",
    "generate_npc_opportunity_goals",
    "generate_npc_information_goals",
    "generate_npc_faction_information_plans",
    "generate_npc_trade_goals",
    "generate_npc_message_goals",
    "generate_npc_marriage_goals",
    "generate_npc_marriage_consent_decisions",
    "generate_npc_training_goals",
    "plan_npc_goal_schedules",
]
