"""Quest acceptance, reservation, contribution, and shared reward primitives.

Exclusive reopening windows scale with quest grade (in shijin). The first
acceptor retains priority during that window; later participants may join
after it expires. Abandonment/failure by the reservation owner releases it
immediately. This module does not fabricate reward contents or issue items.
"""
from typing import Any, Literal
import hashlib
from decimal import Decimal, InvalidOperation

from app.domain.models import GameState, QuestParticipationRecord, QuestRecord
from app.services.rewards import distribute_integer_reward
from app.domain.models import EventRecord
from app.services.currency import transfer_currency
from app.services.quest_evidence import _event_tick

_REOPEN_DELAY_SHIJIN = {
    "F": 1,
    "E": 1,
    "D": 1,
    "C": 2,
    "B": 2,
    "A": 3,
    "S": 3,
    "SS": 4,
}
_ACTIVE = {"수락", "진행중"}
_TERMINAL = {"완료", "포기", "실패"}


def _quest_and_participant(state: GameState, quest_id: str, character_id: str):
    quest = next((q for q in state.quests if q.quest_id == quest_id), None)
    if quest is None:
        raise ValueError("unknown quest")
    if not any(
        c.character_id == character_id
        for c in ([state.player] if state.player is not None else []) + state.npcs
    ):
        raise ValueError("unknown quest participant")
    return quest


def _replace_quest(state: GameState, changed: QuestRecord) -> list[dict[str, Any]]:
    return [
        changed.model_dump() if quest.quest_id == changed.quest_id else quest.model_dump()
        for quest in state.quests
    ]


def accept_quest(
    state: GameState,
    *,
    quest_id: str,
    character_id: str,
    current_shijin: int,
) -> GameState:
    """Accept a cooperative quest or join an exclusive quest after its window."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("acceptance time must match the current world clock")
    quest = _quest_and_participant(state, quest_id, character_id)
    if quest.acceptance_mode not in ("협력", "선점"):
        raise ValueError("quest acceptance mode must be specified")
    if quest.status in ("완료", "실패", "취소"):
        raise ValueError("quest is no longer accepting participants")

    existing = next(
        (p for p in state.quest_participations
         if p.quest_id == quest_id and p.character_id == character_id),
        None,
    )
    if existing is not None and existing.status == "완료":
        raise ValueError("a completed participant cannot accept the same quest again")
    if existing is not None and existing.status in _ACTIVE:
        raise ValueError("character has already accepted this quest")

    changed_quest = quest
    if quest.acceptance_mode == "선점":
        if quest.grade is None:
            raise ValueError("exclusive quest requires a grade to determine reopening")
        if quest.reserved_by is not None and character_id != quest.reserved_by:
            if quest.reopen_at_shijin is None or current_shijin < quest.reopen_at_shijin:
                raise ValueError("exclusive quest is still reserved by its first acceptor")
        elif quest.reserved_by is None:
            delay = _REOPEN_DELAY_SHIJIN[quest.grade]
            changed_quest = quest.model_copy(update={
                "reserved_by": character_id,
                "reservation_started_at_shijin": current_shijin,
                "reopen_at_shijin": current_shijin + delay,
            })

    participation = QuestParticipationRecord(
        quest_id=quest_id,
        character_id=character_id,
        accepted_at_shijin=current_shijin,
        status="수락",
        contribution=existing.contribution if existing is not None else {},
    )
    participations = [
        p.model_dump() for p in state.quest_participations
        if not (p.quest_id == quest_id and p.character_id == character_id)
    ]
    participations.append(participation.model_dump())
    quests = _replace_quest(state, changed_quest.model_copy(update={"status": "진행중"}))
    return GameState.model_validate({
        **state.model_dump(),
        "quests": quests,
        "quest_participations": participations,
    })


def update_quest_participation(
    state: GameState,
    *,
    quest_id: str,
    character_id: str,
    status: Literal["진행중", "완료", "포기", "실패"],
    current_shijin: int,
) -> GameState:
    """Advance one participant; reservation owner abandonment/failure releases immediately."""
    quest = _quest_and_participant(state, quest_id, character_id)
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("participation time must match the current world clock")
    target = next(
        (p for p in state.quest_participations
         if p.quest_id == quest_id and p.character_id == character_id),
        None,
    )
    if target is None or target.status not in _ACTIVE:
        raise ValueError("no active quest participation to update")

    changed_participations = [
        p.model_copy(update={"status": status}).model_dump()
        if p.quest_id == quest_id and p.character_id == character_id
        else p.model_dump()
        for p in state.quest_participations
    ]
    changed_quest = quest
    if quest.reserved_by == character_id and status in _TERMINAL:
        changed_quest = quest.model_copy(update={
            "reserved_by": None,
            "reservation_started_at_shijin": None,
            "reopen_at_shijin": current_shijin,
        })
    any_active = any(
        p["quest_id"] == quest_id and p["status"] in _ACTIVE
        for p in changed_participations
    )
    new_quest_status = "진행중" if any_active else "모집중"
    changed_quest = changed_quest.model_copy(update={"status": new_quest_status})
    return GameState.model_validate({
        **state.model_dump(),
        "quests": _replace_quest(state, changed_quest),
        "quest_participations": changed_participations,
    })


def record_quest_contribution(
    state: GameState,
    *,
    quest_id: str,
    character_id: str,
    category: str,
    rating: int | float,
) -> GameState:
    """Record a normalized 0..100 contribution rating for an active participant."""
    allowed = {
        "combat.damage", "combat.kills", "combat.ally_protection",
        "combat.suppression", "combat.dangerous_engagement",
        "combat.outcome_impact", "intelligence", "investigation",
        "negotiation", "material_support",
    }
    if category not in allowed:
        raise ValueError("unknown quest contribution category")
    if isinstance(rating, bool) or not isinstance(rating, (int, float)) or not 0 <= rating <= 100:
        raise ValueError("quest contribution rating must be from 0 to 100")
    _quest_and_participant(state, quest_id, character_id)
    target = next(
        (p for p in state.quest_participations
         if p.quest_id == quest_id and p.character_id == character_id),
        None,
    )
    if target is None or target.status not in _ACTIVE:
        raise ValueError("contribution requires an active quest participant")
    if category.startswith("combat."):
        combat = dict(target.contribution.get("combat", {}))
        component = category.split(".", 1)[1]
        combat[component] = max(combat.get(component, 0), rating)
        contribution = {**target.contribution, "combat": combat}
    else:
        contribution = {
            **target.contribution,
            category: max(target.contribution.get(category, 0), rating),
        }
    updated = QuestParticipationRecord.model_validate({
        **target.model_dump(),
        "status": "진행중",
        "contribution": contribution,
    })
    participations = [
        updated.model_dump()
        if p.quest_id == quest_id and p.character_id == character_id
        else p.model_dump()
        for p in state.quest_participations
    ]
    return GameState.model_validate({
        **state.model_dump(),
        "quest_participations": participations,
    })


def _contribution_unit(value: Any, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} contribution units must be finite and non-negative")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} contribution units must be finite and non-negative") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field} contribution units must be finite and non-negative")
    return amount


def refresh_quest_contributions_from_evidence(state: GameState, *, quest_id: str) -> GameState:
    """Derive completed participants' normalized contribution ratings from quest-linked evidence.

    Combat damage comes from actual CombatActionRecord rows. Kills come from
    quest-linked death events with an explicit actor. Other categories use the
    trusted event impact contract: impact.quest_contribution_units. Ratings
    are normalized within each component across completed participants.
    """
    quest = next((item for item in state.quests if item.quest_id == quest_id), None)
    if quest is None:
        raise ValueError("unknown quest")
    completed_ids = {
        item.character_id for item in state.quest_participations
        if item.quest_id == quest_id and item.status == "완료"
    }
    if not completed_ids:
        return state

    units: dict[str, dict[str, Any]] = {
        character_id: {
            "combat": {
                "damage": Decimal(0), "kills": Decimal(0),
                "ally_protection": Decimal(0), "suppression": Decimal(0),
                "dangerous_engagement": Decimal(0), "outcome_impact": Decimal(0),
            },
            "intelligence": Decimal(0),
            "investigation": Decimal(0),
            "negotiation": Decimal(0),
            "material_support": Decimal(0),
        }
        for character_id in completed_ids
    }
    events_by_id = {event.event_id: event for event in state.events}
    participations_by_actor = {
        item.character_id: item
        for item in state.quest_participations
        if item.quest_id == quest_id and item.character_id in completed_ids
    }

    def eligible_event(event, actor_id: str) -> bool:
        if (
            event.quest_id != quest_id
            or event.actor_id != actor_id
            or actor_id not in event.related_entities
            or event.information_visibility == "비공개"
            or event.information_confidence in {"소문", "추정", "미검증"}
            or event.information_confidence not in (None, "확인")
        ):
            return False
        participation = participations_by_actor.get(actor_id)
        if participation is None:
            return False
        tick = _event_tick(event.occurred_at)
        if tick is None or tick > state.world_tick_shijin or tick < participation.accepted_at_shijin:
            return False
        if quest.deadline not in (None, {}, [], ""):
            if (
                isinstance(quest.deadline, bool)
                or not isinstance(quest.deadline, int)
                or quest.deadline <= 0
                or tick >= participation.accepted_at_shijin + quest.deadline
            ):
                return False
        return True

    for action in state.combat_actions:
        if action.actor_id not in completed_ids:
            continue
        event = events_by_id.get(action.event_id)
        if event is not None and eligible_event(event, action.actor_id):
            units[action.actor_id]["combat"]["damage"] += Decimal(action.damage)

    for event in state.events:
        actor_id = event.actor_id
        if actor_id not in completed_ids or not eligible_event(event, actor_id):
            continue
        if event.event_type == "사망":
            units[actor_id]["combat"]["kills"] += Decimal(1)
        if not isinstance(event.impact, dict):
            continue
        evidence = event.impact.get("quest_contribution_units")
        if evidence is None:
            continue
        if not isinstance(evidence, dict):
            raise ValueError("quest_contribution_units must be an object")
        allowed_top = {"combat", "intelligence", "investigation", "negotiation", "material_support"}
        if set(evidence) - allowed_top:
            raise ValueError("unknown quest contribution evidence category")
        for category in ("intelligence", "investigation", "negotiation", "material_support"):
            if category in evidence:
                units[actor_id][category] += _contribution_unit(evidence[category], category)
        if "combat" in evidence:
            combat_units = evidence["combat"]
            if not isinstance(combat_units, dict):
                raise ValueError("combat quest contribution evidence must be an object")
            allowed_combat = {"ally_protection", "suppression", "dangerous_engagement", "outcome_impact"}
            if set(combat_units) - allowed_combat:
                raise ValueError("unknown combat quest contribution evidence component")
            for component, value in combat_units.items():
                units[actor_id]["combat"][component] += _contribution_unit(
                    value, f"combat.{component}"
                )

    ratings: dict[str, dict[str, Any]] = {
        character_id: {} for character_id in completed_ids
    }
    metrics = [
        ("combat", component)
        for component in (
            "damage", "kills", "ally_protection", "suppression",
            "dangerous_engagement", "outcome_impact",
        )
    ] + [
        (category, None)
        for category in ("intelligence", "investigation", "negotiation", "material_support")
    ]
    for category, component in metrics:
        values = {
            character_id: (
                units[character_id][category][component]
                if component is not None else units[character_id][category]
            )
            for character_id in completed_ids
        }
        total = sum(values.values(), Decimal(0))
        if total <= 0:
            continue
        for character_id, amount in values.items():
            if amount <= 0:
                continue
            rating = float((amount * Decimal(100) / total).quantize(Decimal("0.01")))
            if component is None:
                ratings[character_id][category] = rating
            else:
                ratings[character_id].setdefault("combat", {})[component] = rating

    updated_participations = []
    for participation in state.quest_participations:
        if participation.quest_id != quest_id or participation.character_id not in completed_ids:
            updated_participations.append(participation.model_dump())
            continue
        contribution = dict(participation.contribution)
        auto = ratings[participation.character_id]
        for category in ("intelligence", "investigation", "negotiation", "material_support"):
            if category in auto:
                contribution[category] = max(
                    _contribution_unit(contribution.get(category, 0), category),
                    Decimal(str(auto[category])),
                )
                contribution[category] = float(contribution[category])
        if "combat" in auto:
            combat = dict(contribution.get("combat", {}))
            for component, rating in auto["combat"].items():
                combat[component] = float(max(
                    _contribution_unit(combat.get(component, 0), f"combat.{component}"),
                    Decimal(str(rating)),
                ))
            contribution["combat"] = combat
        updated_participations.append(
            participation.model_copy(update={"contribution": contribution}).model_dump()
        )
    return GameState.model_validate({
        **state.model_dump(),
        "quest_participations": updated_participations,
    })


def allocate_quest_shared_reward(
    state: GameState,
    *,
    quest_id: str,
    total_units: int,
) -> dict[str, int]:
    """Allocate a divisible shared reward among contributors, excluding unique rewards."""
    if not any(q.quest_id == quest_id for q in state.quests):
        raise ValueError("unknown quest")
    state = refresh_quest_contributions_from_evidence(state, quest_id=quest_id)
    contributions = {
        p.character_id: p.contribution
        for p in state.quest_participations
        if p.quest_id == quest_id and p.status in {"수락", "진행중", "완료"}
    }
    return distribute_integer_reward(total_units, contributions)



def claim_quest_currency_reward(
    state: GameState,
    *,
    quest_id: str,
    character_id: str,
    total_amount_wen: int,
    payer_id: str,
    claim_id: str,
    transaction_id: str | None,
    event_id: str | None,
    occurred_at: str,
    current_shijin: int,
) -> GameState:
    """Atomically pay a completed participant's contribution share exactly once.

    The total reward and payer are explicit inputs; this service never invents
    a quest reward amount or assumes who funds it.
    """
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("reward claim time must match the current world clock")
    if isinstance(total_amount_wen, bool) or not isinstance(total_amount_wen, int) or total_amount_wen < 0:
        raise ValueError("total reward must be a non-negative integer number of wen")
    quest = _quest_and_participant(state, quest_id, character_id)
    if quest.status != "완료":
        raise ValueError("quest must be completed before reward claims")
    prior_claims = [claim for claim in state.quest_reward_claims if claim.quest_id == quest_id]
    if any(claim.total_amount_wen != total_amount_wen or claim.payer_id != payer_id for claim in prior_claims):
        raise ValueError("reward claims must use the original reward pool and payer")
    if any(claim.quest_id == quest_id and claim.character_id == character_id for claim in state.quest_reward_claims):
        raise ValueError("quest reward has already been claimed by this participant")
    participant = next(
        (p for p in state.quest_participations
         if p.quest_id == quest_id and p.character_id == character_id),
        None,
    )
    if participant is None or participant.status != "완료":
        raise ValueError("only a completed quest participant can claim a reward")
    if any(p.quest_id == quest_id and p.status in _ACTIVE for p in state.quest_participations):
        raise ValueError("all quest participants must reach a terminal status before reward claims")
    state = refresh_quest_contributions_from_evidence(state, quest_id=quest_id)
    completed = {
        p.character_id: p.contribution
        for p in state.quest_participations
        if p.quest_id == quest_id and p.status == "완료"
    }
    allocation = distribute_integer_reward(total_amount_wen, completed)
    amount = allocation.get(character_id, 0)
    if amount > 0:
        if not transaction_id or not event_id or not occurred_at:
            raise ValueError("positive reward claims require transaction, event, and occurrence identifiers")
        if payer_id == character_id:
            raise ValueError("reward payer and recipient must differ")
        event = EventRecord(
            event_id=event_id,
            occurred_at=occurred_at,
            cause="퀘스트 공동 보상 지급",
            related_entities=[quest_id, payer_id, character_id, claim_id],
            event_type="화폐 이동",
            result=f"{amount}문 지급",
        )
        updated = transfer_currency(
            state,
            transaction_id=transaction_id,
            from_character_id=payer_id,
            to_character_id=character_id,
            amount_wen=amount,
            transaction_type="보상",
            event=event,
            current_shijin=current_shijin,
        )
    else:
        if transaction_id is not None or event_id is not None:
            raise ValueError("zero-share claims must not supply transaction or event IDs")
        updated = state
    claim = {
        "claim_id": claim_id,
        "quest_id": quest_id,
        "character_id": character_id,
        "amount_wen": amount,
        "total_amount_wen": total_amount_wen,
        "payer_id": payer_id,
        "claimed_at_shijin": current_shijin,
        "transaction_id": transaction_id if amount > 0 else None,
        "event_id": event_id if amount > 0 else None,
    }
    return GameState.model_validate({
        **updated.model_dump(),
        "quest_reward_claims": [*updated.quest_reward_claims, claim],
    })



def claim_quest_item_reward(
    state: GameState, *, quest_id: str, character_id: str,
    reward_definition_id: str, total_quantity: int, claim_id: str,
    item_id: str | None, event_id: str | None, occurred_at: str,
    location_id: str, current_shijin: int,
) -> GameState:
    """Claim a completed participant's contribution-weighted share of a defined item pool."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("item reward claim time must match the current world clock")
    if isinstance(total_quantity, bool) or not isinstance(total_quantity, int) or total_quantity <= 0:
        raise ValueError("item reward pool must be a positive integer quantity")
    if not isinstance(location_id, str) or not location_id.strip() or not isinstance(occurred_at, str) or not occurred_at.strip():
        raise ValueError("item reward location and occurrence timestamp are required")
    quest = _quest_and_participant(state, quest_id, character_id)
    if quest.status != "완료":
        raise ValueError("quest must be completed before item reward claims")
    participant = next((p for p in state.quest_participations if p.quest_id == quest_id and p.character_id == character_id), None)
    if participant is None or participant.status != "완료":
        raise ValueError("only a completed quest participant can claim an item reward")
    if any(c.quest_id == quest_id and c.reward_definition_id == reward_definition_id and c.total_quantity != total_quantity for c in state.quest_item_reward_claims):
        raise ValueError("item reward claims must use the original reward pool")
    if any(c.quest_id == quest_id and c.character_id == character_id and c.reward_definition_id == reward_definition_id for c in state.quest_item_reward_claims):
        raise ValueError("quest item reward has already been claimed by this participant")
    if any(p.quest_id == quest_id and p.status in _ACTIVE for p in state.quest_participations):
        raise ValueError("all quest participants must reach a terminal status before item reward claims")
    template = next((r for r in state.reward_definitions if r.reward_definition_id == reward_definition_id), None)
    if template is None:
        raise ValueError("unknown quest item reward definition")
    recipient = next((c for c in ([state.player] if state.player is not None else []) + state.npcs if c.character_id == character_id), None)
    actual_location = recipient.location.get("location_id") if isinstance(recipient.location, dict) else recipient.location
    if actual_location != location_id:
        raise ValueError("item reward recipient must be at the reward location")
    state = refresh_quest_contributions_from_evidence(state, quest_id=quest_id)
    completed = {p.character_id: p.contribution for p in state.quest_participations if p.quest_id == quest_id and p.status == "완료"}
    quantity = distribute_integer_reward(total_quantity, completed).get(character_id, 0)
    if quantity > 0:
        if not item_id or not event_id:
            raise ValueError("positive item reward claims require item and event IDs")
        if any(i.item_id == item_id for i in state.items) or any(e.event_id == event_id for e in state.events):
            raise ValueError("quest reward item or event ID already exists")
        from app.domain.models import EventRecord, ItemRecord, QuestItemRewardClaimRecord
        from app.services.inventory import record_item_acquisition
        event = EventRecord(
            event_id=event_id, occurred_at=occurred_at, location=location_id,
            cause="퀘스트 공동 물품 보상",
            related_entities=[quest_id, reward_definition_id, character_id, claim_id, item_id],
            event_type="퀘스트 물품 보상", result=f"{template.name} {quantity}개 지급",
        )
        item = ItemRecord(
            item_id=item_id, category=template.category, name=template.name,
            quantity=quantity, weight=template.weight, owner_id=character_id,
            holder_id=character_id, current_location=location_id,
            status=template.status, effect=template.effect,
            source={"quest_id": quest_id, "reward_definition_id": reward_definition_id, "claim_id": claim_id},
            acquisition_event_id=event_id, information_confidence=template.information_confidence,
        )
        updated = record_item_acquisition(state, item=item, event=event)
    else:
        if item_id is not None or event_id is not None:
            raise ValueError("zero-share item claims must not supply item or event IDs")
        updated = state
    from app.domain.models import QuestItemRewardClaimRecord
    claim = QuestItemRewardClaimRecord(
        claim_id=claim_id, quest_id=quest_id, character_id=character_id,
        reward_definition_id=reward_definition_id, quantity=quantity,
        total_quantity=total_quantity, claimed_at_shijin=current_shijin,
        item_id=item_id if quantity else None, event_id=event_id if quantity else None,
    )
    return GameState.model_validate({**updated.model_dump(), "quest_item_reward_claims": [*updated.quest_item_reward_claims, claim.model_dump()]})


def finalize_quest(
    state: GameState, *, quest_id: str, outcome: str,
    event: EventRecord, current_shijin: int,
) -> GameState:
    """Close a quest only after every recorded participant has a terminal result.

    The caller supplies the adjudicated outcome and its event; this service
    does not infer objective completion, failure, or cancellation.
    """
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("quest finalization must use the current world clock")
    if outcome not in {"완료", "실패", "취소"}:
        raise ValueError("unsupported quest final outcome")
    quest = next((item for item in state.quests if item.quest_id == quest_id), None)
    if quest is None:
        raise ValueError("unknown quest")
    if quest.status in {"완료", "실패", "취소"}:
        raise ValueError("quest is already finalized")
    participants = [p for p in state.quest_participations if p.quest_id == quest_id]
    if not participants:
        raise ValueError("quest cannot be finalized without recorded participants")
    if any(p.status in _ACTIVE for p in participants):
        raise ValueError("all quest participants must reach a terminal status before finalization")
    if outcome == "완료" and not any(p.status == "완료" for p in participants):
        raise ValueError("a completed quest requires at least one completed participant")
    if not isinstance(event, EventRecord) or event.event_type != "퀘스트 결과" or quest_id not in event.related_entities:
        raise ValueError("quest finalization requires an event referencing the quest")
    if any(existing.event_id == event.event_id for existing in state.events):
        raise ValueError("quest finalization event ID already exists")
    if not event.occurred_at.strip():
        raise ValueError("quest finalization event requires an occurrence timestamp")
    if outcome == "완료":
        state = refresh_quest_contributions_from_evidence(state, quest_id=quest_id)
    changed = quest.model_copy(update={"status": outcome, "result": event.result})
    quests = [changed if item.quest_id == quest_id else item for item in state.quests]
    return GameState.model_validate({
        **state.model_dump(),
        "quests": [item.model_dump() for item in quests],
        "events": [*state.events, event.model_dump()],
    })


def expire_due_quest_participations(
    state: GameState,
    *,
    current_shijin: int,
    occurred_at: str,
) -> GameState:
    """Fail only participants whose accepted quest duration has elapsed.

    QuestRecord.deadline is a duration in shijin measured from each
    participant's accepted_at_shijin. Cooperative participants expire
    independently; exclusive reservation owners release their reservation.
    The quest itself remains open/recruitable rather than being globally
    finalized by this participant-level deadline check.
    """
    if (
        isinstance(current_shijin, bool)
        or not isinstance(current_shijin, int)
        or current_shijin < 0
        or current_shijin != state.world_tick_shijin
    ):
        raise ValueError("quest deadline check must use the current world clock")
    updated = state
    participants = sorted(
        state.quest_participations,
        key=lambda item: (item.quest_id, item.accepted_at_shijin, item.character_id),
    )
    for participation in participants:
        if participation.status not in _ACTIVE:
            continue
        quest = next(
            (item for item in updated.quests if item.quest_id == participation.quest_id),
            None,
        )
        if quest is None or quest.status in {"완료", "실패", "취소"}:
            continue
        deadline = quest.deadline
        if (
            isinstance(deadline, bool)
            or not isinstance(deadline, int)
            or deadline <= 0
        ):
            continue
        expires_at = participation.accepted_at_shijin + deadline
        if current_shijin < expires_at:
            continue
        if not isinstance(occurred_at, str) or not occurred_at.strip():
            raise ValueError("quest deadline failure requires a canonical timestamp")
        event_key = hashlib.sha256(
            f"{participation.quest_id}|{participation.character_id}|{participation.accepted_at_shijin}|{expires_at}".encode("utf-8")
        ).hexdigest()[:24]
        event_id = f"quest-deadline-expired:{event_key}"
        if any(event.event_id == event_id for event in updated.events):
            continue
        updated = update_quest_participation(
            updated,
            quest_id=participation.quest_id,
            character_id=participation.character_id,
            status="실패",
            current_shijin=current_shijin,
        )
        updated = GameState.model_validate({
            **updated.model_dump(),
            "events": [*updated.events, EventRecord(
                event_id=event_id,
                occurred_at=occurred_at,
                cause=f"수락 후 제한 기한 {deadline}시진 경과",
                related_entities=[participation.quest_id, participation.character_id],
                event_type="퀘스트 참여 결과",
                result="기한 만료",
                information_visibility="공개",
                information_confidence="확인",
            ).model_dump()],
        })
    return updated


__all__ = [
    "accept_quest",
    "update_quest_participation",
    "expire_due_quest_participations",
    "record_quest_contribution",
    "refresh_quest_contributions_from_evidence",
    "allocate_quest_shared_reward",
    "claim_quest_currency_reward",
    "claim_quest_item_reward",
    "finalize_quest",
]
