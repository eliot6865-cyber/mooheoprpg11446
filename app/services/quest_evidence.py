"""Conservative, read-only evidence evaluation for structured quest objectives."""

import re
from decimal import Decimal

from app.domain.calendar import START_DATETIME, SHIJIN_NAMES
from app.domain.models import GameState

_SHIJIN_START_HOUR = {
    "자시": 23, "축시": 1, "인시": 3, "묘시": 5, "진시": 7, "사시": 9,
    "오시": 11, "미시": 13, "신시": 15, "유시": 17, "술시": 19, "해시": 21,
}
_TIME_PATTERN = re.compile(r"^서기 (\d+)년 (\d+)월 (\d+)일 ([^ ]+)$")
_LOW_CONFIDENCE = {"소문", "추정", "미검증"}
_INFORMATION_EVENTS = {"정보 전달", "정보 전달 계획"}


def _event_tick(occurred_at: str) -> int | None:
    """Parse only the canonical Korean world-clock format; reject ambiguous dates."""
    if not isinstance(occurred_at, str):
        return None
    match = _TIME_PATTERN.fullmatch(occurred_at.strip())
    if match is None:
        return None
    year, month, day = (int(match.group(index)) for index in (1, 2, 3))
    shijin = match.group(4)
    hour = _SHIJIN_START_HOUR.get(shijin)
    if hour is None or shijin not in SHIJIN_NAMES:
        return None
    try:
        from datetime import datetime

        occurred = datetime(year, month, day, hour)
    except ValueError:
        return None
    delta = occurred - START_DATETIME
    seconds = delta.total_seconds()
    if seconds < 0 or seconds % 7200 != 0:
        return None
    return int(seconds // 7200)


def _unsupported(reason: str) -> dict:
    return {"status": "미확정", "reason": reason, "evidence": []}


def evaluate_quest_objective(state: GameState, quest_id: str, *, actor_id: str | None = None) -> dict:
    """Evaluate explicit event requirements without mutating state or adjudicating outcomes.

    A positive result means only that the recorded objective evidence is sufficient.
    It does not finalize the quest, complete participant records, or award rewards.
    """
    if not isinstance(state, GameState):
        raise TypeError("state must be a validated GameState")
    quest = next((item for item in state.quests if item.quest_id == quest_id), None)
    if quest is None:
        raise ValueError("unknown quest")

    if actor_id is not None and (not isinstance(actor_id, str) or not actor_id.strip()):
        return _unsupported("invalid_actor_scope")

    objective = quest.objective
    if not isinstance(objective, dict) or set(objective) != {"evidence_requirements"}:
        return _unsupported("unsupported_objective_shape")
    requirements = objective.get("evidence_requirements")
    if not isinstance(requirements, list) or not requirements:
        return _unsupported("empty_or_invalid_evidence_requirements")

    # Conditions and restrictions remain unimplemented. A positive integer
    # deadline is already defined as a per-participant duration by the quest
    # expiry service, so it can be checked without inventing another format.
    if quest.conditions not in (None, {}, [], ""):
        return _unsupported("unsupported_quest_conditions")
    if quest.restrictions not in (None, {}, [], ""):
        return _unsupported("unsupported_quest_restrictions")
    objective_start_tick = None
    if quest.deadline not in (None, {}, [], ""):
        if (
            isinstance(quest.deadline, bool)
            or not isinstance(quest.deadline, int)
            or quest.deadline <= 0
        ):
            return _unsupported("unsupported_quest_deadline")
        if actor_id is None:
            return _unsupported("quest_deadline_requires_actor_scope")
        participation = next(
            (
                item for item in state.quest_participations
                if item.quest_id == quest_id
                and item.character_id == actor_id
                and item.status in {"수락", "진행중"}
            ),
            None,
        )
        if participation is None:
            return _unsupported("missing_active_quest_participation")
        objective_start_tick = participation.accepted_at_shijin
        expires_at = objective_start_tick + quest.deadline
        if state.world_tick_shijin >= expires_at:
            return _unsupported("quest_deadline_expired")

    normalized = []
    seen = set()
    allowed_keys = {"event_type", "related_entity_id", "minimum_count", "result_equals", "actor_id"}
    for requirement in requirements:
        if not isinstance(requirement, dict) or not {"event_type", "related_entity_id", "minimum_count"} <= set(requirement):
            return _unsupported("invalid_requirement_shape")
        if set(requirement) - allowed_keys:
            return _unsupported("unsupported_requirement_field")
        event_type = requirement.get("event_type")
        entity_id = requirement.get("related_entity_id")
        minimum = requirement.get("minimum_count")
        result_equals = requirement.get("result_equals")
        required_actor_id = requirement.get("actor_id")
        if (
            not isinstance(event_type, str) or not event_type.strip()
            or not isinstance(entity_id, str) or not entity_id.strip()
            or isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1
            or ("result_equals" in requirement and (not isinstance(result_equals, str) or not result_equals))
            or ("actor_id" in requirement and (not isinstance(required_actor_id, str) or not required_actor_id.strip()))
        ):
            return _unsupported("invalid_requirement_value")
        if actor_id is not None and required_actor_id not in (None, actor_id):
            return _unsupported("actor_scope_conflict")
        effective_actor_id = actor_id if actor_id is not None else required_actor_id
        key = (event_type, entity_id, minimum, result_equals, effective_actor_id)
        if key in seen:
            return _unsupported("duplicate_requirement")
        seen.add(key)
        normalized.append((event_type, entity_id, minimum, result_equals, effective_actor_id))

    evidence = []
    unmet = []
    for event_type, entity_id, minimum, result_equals, actor_id in normalized:
        matching_ids = set()
        for event in state.events:
            if event.event_id in matching_ids:
                continue
            if event.event_type != event_type or event.event_type in _INFORMATION_EVENTS:
                continue
            if event.information_visibility == "비공개":
                continue
            if event.information_confidence in _LOW_CONFIDENCE:
                continue
            if event.information_confidence not in (None, "확인"):
                continue
            conditions = event.conditions if isinstance(event.conditions, dict) else {}
            linked_by_fields = event.quest_id == quest_id
            linked_by_legacy = quest_id in event.related_entities or conditions.get("quest_id") == quest_id
            if not (linked_by_fields or linked_by_legacy):
                continue
            if entity_id not in event.related_entities:
                continue
            if actor_id is not None:
                explicit_actor = event.actor_id == actor_id
                legacy_actor = isinstance(event.conditions, dict) and event.conditions.get("actor_id") == actor_id
                if not (explicit_actor or legacy_actor) or actor_id not in event.related_entities:
                    continue
            if result_equals is not None and event.result != result_equals:
                continue
            tick = _event_tick(event.occurred_at)
            if (
                tick is None
                or tick > state.world_tick_shijin
                or (objective_start_tick is not None and tick < objective_start_tick)
            ):
                continue
            matching_ids.add(event.event_id)
        ids = sorted(matching_ids)
        evidence.append({
            "event_type": event_type,
            "related_entity_id": entity_id,
            "actor_id": actor_id,
            "required_count": minimum,
            "matched_event_ids": ids,
            "matched_count": len(ids),
        })
        if len(ids) < minimum:
            unmet.append({"event_type": event_type, "related_entity_id": entity_id, "actor_id": actor_id, "required_count": minimum, "matched_count": len(ids)})

    return {
        "status": "충족" if not unmet else "불충족",
        "reason": "all_requirements_satisfied" if not unmet else "required_evidence_count_not_met",
        "evidence": evidence,
        "unmet_requirements": unmet,
    }


def attach_quest_evidence_context(
    state: GameState,
    *,
    event_ids: list[str],
    quest_id: str,
    actor_id: str,
) -> GameState:
    """Attach explicit provenance to exact action events for an active participant."""
    if not isinstance(state, GameState):
        raise TypeError("state must be a validated GameState")
    if not event_ids or len(set(event_ids)) != len(event_ids):
        raise ValueError("unique event IDs are required")
    quest = next((item for item in state.quests if item.quest_id == quest_id), None)
    if quest is None:
        raise ValueError("unknown quest")
    participation = next(
        (item for item in state.quest_participations
         if item.quest_id == quest_id and item.character_id == actor_id),
        None,
    )
    if participation is None or participation.status not in {"수락", "진행중"}:
        raise ValueError("quest evidence requires an active participant")
    by_id = {event.event_id: event for event in state.events}
    if any(event_id not in by_id for event_id in event_ids):
        raise ValueError("quest evidence event was not created by this action")
    updated = []
    for event in state.events:
        if event.event_id not in event_ids:
            updated.append(event)
            continue
        if actor_id not in event.related_entities:
            raise ValueError("quest evidence event does not identify the acting character")
        if event.actor_id not in (None, actor_id) or event.quest_id not in (None, quest_id):
            raise ValueError("event is already attributed to another actor or quest")
        related = list(event.related_entities)
        if quest_id not in related:
            related.append(quest_id)
        update = {
            "actor_id": actor_id,
            "quest_id": quest_id,
            "related_entities": related,
        }
        contribution_category = None
        if event.event_type in {"기연 발견", "기연 획득"}:
            contribution_category = "investigation"
        elif event.event_type == "정보 전달" and event.information_visibility != "비공개":
            contribution_category = "intelligence"
        elif event.event_type == "NPC 정보 전달 실행" and event.information_visibility != "비공개":
            contribution_category = "intelligence"
        elif event.event_type == "NPC 거래 실행":
            contribution_category = "negotiation"
        elif (
            event.event_type == "물품 소유·보유 상태 변경"
            and event.cause == "거래에 따른 물품 소유·보유권 이전"
            and event.result == "거래로 소유권 및 보유권 이전"
        ):
            contribution_category = "negotiation"
        if contribution_category is not None:
            impact = dict(event.impact) if isinstance(event.impact, dict) else {}
            evidence = impact.get("quest_contribution_units")
            evidence = dict(evidence) if isinstance(evidence, dict) else {}
            prior = evidence.get(contribution_category, 0)
            if isinstance(prior, bool) or not isinstance(prior, (int, float, Decimal)):
                raise ValueError("invalid existing quest contribution evidence")
            evidence[contribution_category] = prior + 1
            impact["quest_contribution_units"] = evidence
            update["impact"] = impact
        updated.append(event.model_copy(update=update))
    return GameState.model_validate({
        **state.model_dump(),
        "events": [event.model_dump() for event in updated],
    })


__all__ = ["evaluate_quest_objective", "attach_quest_evidence_context"]

