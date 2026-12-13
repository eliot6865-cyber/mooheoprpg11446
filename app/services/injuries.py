"""Evidence-gated injury treatment transitions; no automatic healing is inferred."""

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord, GameState, InjuryRecord


def _injury_target(state: GameState, character_id: str, injury_id: str):
    character = next(
        (item for item in ([state.player] if state.player is not None else []) + state.npcs
         if item.character_id == character_id),
        None,
    )
    if character is None:
        raise ValueError("unknown injury owner")
    injuries = list(character.injuries)
    index = next(
        (i for i, raw in enumerate(injuries)
         if (raw.get("injury_id") if isinstance(raw, dict) else getattr(raw, "injury_id", None)) == injury_id),
        None,
    )
    if index is None:
        raise ValueError("unknown structured injury")
    injury = InjuryRecord.model_validate(injuries[index])
    return character, injuries, index, injury


def _validate_treatment_clock(state: GameState, *, current_shijin: int, occurred_at: str) -> None:
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("injury treatment time must match the current world clock")
    if occurred_at != format_world_datetime(current_shijin):
        raise ValueError("injury treatment timestamp must match the canonical world clock")


def _treatment_duration_shijin(severity: str) -> int:
    """Minimum monitored recovery interval, measured in two-hour world shijin."""
    durations = {"경미": 1, "중상": 6, "중증": 18, "위중": 36}
    if severity not in durations:
        raise ValueError("permanent injury cannot enter ordinary recovery treatment")
    return durations[severity]


def _treatment_event(
    state: GameState, *, character_id: str, injury: InjuryRecord,
    event_id: str, occurred_at: str, phase: str, conditions: list[str],
    world_tick_shijin: int,
) -> EventRecord:
    if any(event.event_id == event_id for event in state.events):
        raise ValueError("injury treatment event ID already exists")
    character = next(
        item for item in ([state.player] if state.player is not None else []) + state.npcs
        if item.character_id == character_id
    )
    return EventRecord(
        event_id=event_id, occurred_at=occurred_at, location=character.location,
        cause=f"{character.name}의 {injury.name} 치료",
        related_entities=[character_id, injury.injury_id], actor_id=character_id,
        event_type="부상 치료",
        conditions={
            "injury_id": injury.injury_id,
            "phase": phase,
            "satisfied_treatment_conditions": list(conditions),
            "world_tick_shijin": world_tick_shijin,
            "minimum_duration_shijin": _treatment_duration_shijin(injury.severity),
        },
        result="부상 치료 시작" if phase == "시작" else "부상 치료 완료 판정 기록",
    )


def _replace_injury(state: GameState, character, injuries: list, index: int, injury: InjuryRecord, event: EventRecord) -> GameState:
    injuries[index] = injury.model_dump()
    updated_character = character.model_copy(update={"injuries": injuries})
    player = state.player
    npcs = list(state.npcs)
    if player is not None and player.character_id == character.character_id:
        player = updated_character
    else:
        npcs = [updated_character if item.character_id == character.character_id else item for item in npcs]
    return GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [item.model_dump() for item in npcs],
        "events": [*state.events, event.model_dump()],
    })


def _verified_treatment_conditions(
    state: GameState, *, character_id: str, injury: InjuryRecord,
) -> list[str]:
    """Derive prerequisites only from server-recorded, player-relevant events."""
    known_character_ids = {
        item.character_id
        for item in ([state.player] if state.player is not None else []) + state.npcs
    }
    evidenced = {
        event.event_type
        for event in state.events
        if (
            event.event_type in injury.treatment_conditions
            and event.actor_id in known_character_ids
            and character_id in event.related_entities
            and injury.injury_id in event.related_entities
            and event.information_visibility != "비공개"
        )
    }
    return [
        condition for condition in injury.treatment_conditions
        if condition in evidenced
    ]


def begin_injury_treatment(
    state: GameState, *, character_id: str, injury_id: str,
    event_id: str, occurred_at: str, current_shijin: int,
) -> GameState:
    """Start treatment only after every declared prerequisite is evidenced.

    This records treatment state only. It does not restore HP/MP or infer a
    treatment item effect, recovery probability, or healing duration.
    """
    _validate_treatment_clock(state, current_shijin=current_shijin, occurred_at=occurred_at)
    character, injuries, index, injury = _injury_target(state, character_id, injury_id)
    if injury.status != "진행중":
        raise ValueError("only an untreated injury can begin treatment")
    if injury.severity == "영구" or injury.status == "영구":
        raise ValueError("a permanent injury cannot enter ordinary recovery treatment")
    if not injury.treatment_conditions:
        raise ValueError("injury has no declared treatment prerequisites")
    satisfied_conditions = _verified_treatment_conditions(
        state, character_id=character_id, injury=injury,
    )
    if set(satisfied_conditions) != set(injury.treatment_conditions):
        missing = [item for item in injury.treatment_conditions if item not in satisfied_conditions]
        raise ValueError(
            "injury treatment prerequisites lack linked event evidence: "
            + ", ".join(missing)
        )
    event = _treatment_event(
        state, character_id=character_id, injury=injury, event_id=event_id,
        occurred_at=occurred_at, phase="시작", conditions=satisfied_conditions,
        world_tick_shijin=current_shijin,
    )
    updated = injury.model_copy(update={
        "status": "치료중",
        "satisfied_treatment_conditions": list(injury.treatment_conditions),
        "treatment_event_ids": [*injury.treatment_event_ids, event_id],
    })
    return _replace_injury(state, character, injuries, index, updated, event)


def complete_injury_treatment(
    state: GameState, *, character_id: str, injury_id: str,
    event_id: str, occurred_at: str, current_shijin: int,
) -> GameState:
    """Record a trusted treatment-completion adjudication with prior evidence."""
    _validate_treatment_clock(state, current_shijin=current_shijin, occurred_at=occurred_at)
    character, injuries, index, injury = _injury_target(state, character_id, injury_id)
    if injury.status != "치료중":
        raise ValueError("injury must be in treatment before completion")
    if injury.severity == "영구" or injury.status == "영구":
        raise ValueError("a permanent injury cannot be marked recovered")
    if set(injury.satisfied_treatment_conditions) != set(injury.treatment_conditions):
        raise ValueError("injury treatment prerequisites are not fully recorded")
    has_start_event = any(
        event.event_id in injury.treatment_event_ids
        and event.event_type == "부상 치료"
        and event.actor_id == character_id
        and character_id in event.related_entities
        and injury_id in event.related_entities
        and event.information_visibility != "비공개"
        and isinstance(event.conditions, dict)
        and event.conditions.get("injury_id") == injury_id
        and event.conditions.get("phase") == "시작"
        and event.conditions.get("satisfied_treatment_conditions") == injury.satisfied_treatment_conditions
        for event in state.events
    )
    if not has_start_event:
        raise ValueError("injury treatment start evidence is missing")
    start_event = next(
        event for event in state.events
        if event.event_id in injury.treatment_event_ids
        and event.event_type == "부상 치료"
        and event.actor_id == character_id
        and character_id in event.related_entities
        and injury_id in event.related_entities
        and event.information_visibility != "비공개"
        and isinstance(event.conditions, dict)
        and event.conditions.get("injury_id") == injury_id
        and event.conditions.get("phase") == "시작"
        and event.conditions.get("satisfied_treatment_conditions") == injury.satisfied_treatment_conditions
    )
    started_at = start_event.conditions.get("world_tick_shijin")
    required_duration = _treatment_duration_shijin(injury.severity)
    if isinstance(started_at, bool) or not isinstance(started_at, int) or started_at < 0:
        raise ValueError("injury treatment start time evidence is invalid")
    if current_shijin - started_at < required_duration:
        remaining = required_duration - (current_shijin - started_at)
        raise ValueError(f"minimum treatment duration has not elapsed; {remaining} shijin remaining")
    event = _treatment_event(
        state, character_id=character_id, injury=injury, event_id=event_id,
        occurred_at=occurred_at, phase="완료", conditions=injury.satisfied_treatment_conditions,
        world_tick_shijin=current_shijin,
    )
    updated = injury.model_copy(update={
        "status": "회복",
        "treatment_event_ids": [*injury.treatment_event_ids, event_id],
    })
    return _replace_injury(state, character, injuries, index, updated, event)


__all__ = ["begin_injury_treatment", "complete_injury_treatment"]
