"""Canonical Gregorian display clock for the game's 12 two-hour shijin."""

from app.domain.calendar import (
    START_DATETIME,
    SHIJIN_NAMES,
    calendar_datetime_for_tick,
    format_world_datetime,
    shijin_for_hour,
)
from app.domain.models import EventRecord, GameState, InjuryRecord
from app.services.npc_autonomy import advance_world_time
from app.services.injury_adjudication import (
    complication_effects_for_injury,
    treatment_prerequisites_for_complication,
)


def _require_tick(tick: int) -> int:
    if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
        raise ValueError("world tick must be a non-negative integer")
    return tick


def _validate_world_preconditions(
    world_preconditions_by_tick: dict[int, dict[str, bool]],
    *,
    first_tick: int,
    last_tick: int,
) -> dict[int, dict[str, bool]]:
    if not isinstance(world_preconditions_by_tick, dict):
        raise ValueError("world_preconditions_by_tick must be a mapping")
    validated: dict[int, dict[str, bool]] = {}
    for tick, facts in world_preconditions_by_tick.items():
        if isinstance(tick, bool) or not isinstance(tick, int):
            raise ValueError("world precondition tick keys must be integers")
        if tick < first_tick or tick > last_tick:
            raise ValueError("world precondition tick must fall within the requested time advance")
        if not isinstance(facts, dict):
            raise ValueError("world preconditions for each tick must be a mapping")
        normalized: dict[str, bool] = {}
        for key, value in facts.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("world precondition names must be non-empty strings")
            if type(value) is not bool:
                raise ValueError("world precondition values must be booleans")
            normalized[key] = value
        validated[tick] = normalized
    return validated


def _advance_shijin_status_durations(state: GameState, *, first_tick: int, last_tick: int) -> GameState:
    """Advance explicit shijin durations and explicit HP/MP per-shijin deltas."""
    if first_tick > last_tick:
        return state
    player = state.player
    npcs = list(state.npcs)
    events = list(state.events)
    characters = ([player] if player is not None else []) + npcs
    replacements = {}
    elapsed = last_tick - first_tick + 1
    for original in characters:
        character = original
        remaining_conditions = []
        for raw_condition in original.status_conditions:
            if not isinstance(raw_condition, dict):
                remaining_conditions.append(raw_condition)
                continue
            unit = raw_condition.get("duration_unit", "미정")
            if unit not in ("시진", "영구"):
                remaining_conditions.append(raw_condition)
                continue
            condition = dict(raw_condition)
            effects = condition.get("effects", {})
            if not isinstance(effects, dict):
                effects = {}
            duration = condition.get("remaining_duration") if unit == "시진" else None
            active_ticks = elapsed if unit == "영구" else min(elapsed, duration) if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0 else 0
            hp_delta = effects.get("hp_per_shijin", 0)
            mp_delta = effects.get("mp_per_shijin", 0)
            if isinstance(hp_delta, bool) or not isinstance(hp_delta, int):
                hp_delta = 0
            if isinstance(mp_delta, bool) or not isinstance(mp_delta, int):
                mp_delta = 0
            for offset in range(active_ticks):
                tick = first_tick + offset
                before_hp, before_mp = character.hp, character.mp
                update = {}
                if hp_delta:
                    if character.hp is None or character.max_hp is None:
                        raise ValueError("an explicit HP status effect requires known current and maximum HP")
                    update["hp"] = max(0, min(character.max_hp, character.hp + hp_delta))
                if mp_delta:
                    if character.mp is None or character.max_mp is None:
                        raise ValueError("an explicit MP status effect requires known current and maximum MP")
                    update["mp"] = max(0, min(character.max_mp, character.mp + mp_delta))
                if update:
                    character = character.model_copy(update=update)
                    event_id = f"status-tick:{original.character_id}:{condition['condition_id']}:{tick}"
                    if any(event.event_id == event_id for event in events):
                        raise ValueError("status tick event ID already exists")
                    events.append(EventRecord(
                        event_id=event_id,
                        occurred_at=format_world_datetime(tick),
                        location=character.location,
                        cause=f"{character.name}의 {condition.get('name', '상태 이상')} 효과",
                        related_entities=[character.character_id, condition["condition_id"]],
                        actor_id=character.character_id,
                        event_type="상태 이상 효과",
                        conditions={
                            "condition_id": condition["condition_id"],
                            "hp_delta": (character.hp - before_hp) if character.hp is not None and before_hp is not None else 0,
                            "mp_delta": (character.mp - before_mp) if character.mp is not None and before_mp is not None else 0,
                            "hp_before": before_hp,
                            "mp_before": before_mp,
                        },
                        result="명시된 시진당 HP/MP 효과 적용",
                    ))
            if unit == "영구":
                remaining_conditions.append(condition)
                continue
            if active_ticks < duration:
                condition["remaining_duration"] = duration - active_ticks
                remaining_conditions.append(condition)
                continue
            expiry_tick = first_tick + active_ticks - 1
            event_id = f"status-expiry:{original.character_id}:{condition['condition_id']}:{expiry_tick}"
            if any(event.event_id == event_id for event in events):
                raise ValueError("status expiry event ID already exists")
            events.append(EventRecord(
                event_id=event_id,
                occurred_at=format_world_datetime(expiry_tick),
                location=character.location,
                cause=f"{character.name}의 {condition.get('name', '상태 이상')} 지속시간 만료",
                related_entities=[character.character_id, condition["condition_id"]],
                actor_id=character.character_id,
                event_type="상태 이상 만료",
                conditions={
                    "condition_id": condition["condition_id"],
                    "duration_unit": "시진",
                    "expired_at_shijin": expiry_tick,
                },
                result=f"{condition.get('name', '상태 이상')}의 명시된 지속시간이 만료되어 제거됨",
            ))
        replacements[original.character_id] = character.model_copy(
            update={"status_conditions": remaining_conditions}
        )
    if player is not None:
        player = replacements[player.character_id]
    npcs = [replacements[npc.character_id] for npc in npcs]
    return GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
        "events": [event.model_dump() for event in events],
    })


_INJURY_WORSENING_INTERVALS = {
    "출혈": {"경미": 12, "중상": 8, "중증": 4},
    "내상": {"경미": 18, "중상": 12, "중증": 6},
    "장기 손상": {"경미": 24, "중상": 18, "중증": 12},
}
_INJURY_SEVERITY_ORDER = ("경미", "중상", "중증", "위중")


def _advance_shijin_injury_effects(state: GameState, *, first_tick: int, last_tick: int) -> GameState:
    """Apply explicit injury HP/MP ticks and deterministic complication worsening."""
    if first_tick > last_tick:
        return state
    player = state.player
    npcs = list(state.npcs)
    events = list(state.events)
    characters = ([player] if player is not None else []) + npcs
    replacements = {}
    for original in characters:
        character = original
        updated_injuries = []
        for raw_injury in original.injuries:
            injury = InjuryRecord.model_validate(raw_injury)
            if injury.occurred_at_shijin is not None and injury.occurred_at_shijin > last_tick:
                raise ValueError("injury occurrence cannot be later than the current world tick")
            if injury.last_worsened_at_shijin is not None and injury.last_worsened_at_shijin > last_tick:
                raise ValueError("injury worsening cannot be later than the current world tick")
            if injury.status not in {"진행중", "치료중", "영구"}:
                updated_injuries.append(injury)
                continue
            for tick in range(first_tick, last_tick + 1):
                if injury.occurred_at_shijin is not None and tick <= injury.occurred_at_shijin:
                    continue
                effects = injury.effects
                hp_delta = effects.get("hp_per_shijin", 0)
                mp_delta = effects.get("mp_per_shijin", 0)
                for label, value in (("hp_per_shijin", hp_delta), ("mp_per_shijin", mp_delta)):
                    if isinstance(value, bool) or not isinstance(value, int) or value > 0:
                        raise ValueError(f"injury {label} must be a non-positive integer")
                complication = effects.get("complication")
                before_hp, before_mp = character.hp, character.mp
                update = {}
                if hp_delta:
                    if character.hp is None or character.max_hp is None:
                        raise ValueError("an explicit injury HP effect requires known current and maximum HP")
                    update["hp"] = max(0, min(character.max_hp, character.hp + hp_delta))
                if mp_delta:
                    if character.mp is None or character.max_mp is None:
                        raise ValueError("an explicit injury MP effect requires known current and maximum MP")
                    update["mp"] = max(0, min(character.max_mp, character.mp + mp_delta))
                if update:
                    character = character.model_copy(update=update)
                    event_id = f"injury-tick:{original.character_id}:{injury.injury_id}:{tick}"
                    if any(event.event_id == event_id for event in events):
                        raise ValueError("injury tick event ID already exists")
                    events.append(EventRecord(
                        event_id=event_id,
                        occurred_at=format_world_datetime(tick),
                        location=character.location,
                        cause=f"{character.name}의 {injury.name} 지속 효과",
                        related_entities=[character.character_id, injury.injury_id],
                        actor_id=character.character_id,
                        event_type="부상 효과",
                        conditions={
                            "injury_id": injury.injury_id,
                            "severity": injury.severity,
                            "hp_before": before_hp,
                            "mp_before": before_mp,
                            "hp_delta": (character.hp - before_hp) if character.hp is not None and before_hp is not None else 0,
                            "mp_delta": (character.mp - before_mp) if character.mp is not None and before_mp is not None else 0,
                        },
                        result="명시된 시진당 부상 HP/MP 효과 적용",
                    ))

                if injury.status != "진행중" or complication not in _INJURY_WORSENING_INTERVALS:
                    continue
                interval = _INJURY_WORSENING_INTERVALS[complication].get(injury.severity)
                anchor = injury.last_worsened_at_shijin
                if anchor is None:
                    anchor = injury.occurred_at_shijin
                if interval is None or anchor is None or tick - anchor < interval:
                    continue
                severity_index = _INJURY_SEVERITY_ORDER.index(injury.severity)
                severity_after = _INJURY_SEVERITY_ORDER[min(severity_index + 1, len(_INJURY_SEVERITY_ORDER) - 1)]
                incapacitated = injury.incapacitated or severity_after == "위중" or (
                    severity_after == "중증" and injury.body_part in {"머리", "몸통"}
                )
                severity_before = injury.severity
                complication_before = complication
                hp_per_shijin_before = hp_delta
                complication_after = complication_before
                hp_per_shijin_after = hp_per_shijin_before
                if injury.body_part is not None:
                    derived_complication, derived_hp_per_shijin = complication_effects_for_injury(
                        injury.body_part,
                        severity_after,
                        has_known_vitals=character.hp is not None and character.max_hp is not None,
                    )
                    if derived_complication is not None:
                        complication_after = derived_complication
                        hp_per_shijin_after = derived_hp_per_shijin
                updated_effects = dict(injury.effects)
                if complication_after is None:
                    updated_effects.pop("complication", None)
                    updated_effects.pop("hp_per_shijin", None)
                else:
                    updated_effects["complication"] = complication_after
                    if hp_per_shijin_after:
                        updated_effects["hp_per_shijin"] = hp_per_shijin_after
                    else:
                        updated_effects.pop("hp_per_shijin", None)
                affected_stat = {
                    "머리": "SENSE",
                    "몸통": "DUR",
                    "왼팔": "STR",
                    "오른팔": "STR",
                    "왼다리": "AGI",
                    "오른다리": "AGI",
                }.get(injury.body_part)
                if affected_stat is not None:
                    penalties = dict(updated_effects.get("stat_penalties", {}))
                    penalties[affected_stat] = _INJURY_SEVERITY_ORDER.index(severity_after) + 1
                    updated_effects["stat_penalties"] = penalties
                description = injury.description
                if description and complication_before and complication_after and complication_before != complication_after:
                    description = description.replace(complication_before, complication_after)
                treatment_conditions = list(injury.treatment_conditions)
                satisfied_treatment_conditions = list(injury.satisfied_treatment_conditions)
                if complication_before != complication_after:
                    old_canonical_conditions = set(treatment_prerequisites_for_complication(complication_before))
                    custom_conditions = [
                        condition for condition in treatment_conditions
                        if condition not in old_canonical_conditions
                    ]
                    treatment_conditions = [
                        *treatment_prerequisites_for_complication(complication_after),
                        *custom_conditions,
                    ]
                    satisfied_treatment_conditions = [
                        condition for condition in satisfied_treatment_conditions
                        if condition in treatment_conditions
                    ]
                injury = InjuryRecord.model_validate({
                    **injury.model_dump(),
                    "name": f"{injury.body_part} {severity_after} 부상" if injury.body_part else injury.name,
                    "description": description,
                    "severity": severity_after,
                    "effects": updated_effects,
                    "treatment_conditions": treatment_conditions,
                    "satisfied_treatment_conditions": satisfied_treatment_conditions,
                    "last_worsened_at_shijin": tick,
                    "incapacitated": incapacitated,
                })
                event_id = f"injury-worsening:{original.character_id}:{injury.injury_id}:{tick}"
                if any(event.event_id == event_id for event in events):
                    raise ValueError("injury worsening event ID already exists")
                events.append(EventRecord(
                    event_id=event_id,
                    occurred_at=format_world_datetime(tick),
                    location=character.location,
                    cause=f"{character.name}의 {injury.name} 악화",
                    related_entities=[character.character_id, injury.injury_id],
                    actor_id=character.character_id,
                    event_type="부상 악화",
                    conditions={
                        "injury_id": injury.injury_id,
                        "complication_before": complication_before,
                        "complication_after": complication_after,
                        "severity_before": severity_before,
                        "severity_after": severity_after,
                        "hp_per_shijin_before": hp_per_shijin_before,
                        "hp_per_shijin_after": hp_per_shijin_after,
                        "stat_penalties_after": updated_effects.get("stat_penalties", {}),
                        "treatment_conditions_after": treatment_conditions,
                        "worsening_interval_shijin": interval,
                        "last_worsened_at_shijin": tick,
                    },
                    result=f"{severity_before}에서 {severity_after}로 악화",
                ))
            updated_injuries.append(injury)
        updated_injury_payloads = [injury.model_dump() for injury in updated_injuries]
        if updated_injury_payloads != original.injuries:
            character = character.model_copy(update={"injuries": updated_injury_payloads})
        replacements[original.character_id] = character
    if player is not None:
        player = replacements[player.character_id]
    npcs = [replacements[npc.character_id] for npc in npcs]
    return GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump() if player is not None else None,
        "npcs": [npc.model_dump() for npc in npcs],
        "events": [event.model_dump() for event in events],
    })


def advance_world_time_on_canonical_calendar(
    state: GameState,
    *,
    elapsed_shijin: int,
    world_preconditions_by_tick: dict[int, dict[str, bool]],
) -> GameState:
    """Advance NPC/world systems using timestamps derived from the canonical start."""
    if isinstance(elapsed_shijin, bool) or not isinstance(elapsed_shijin, int) or elapsed_shijin < 0:
        raise ValueError("elapsed_shijin must be a non-negative integer")
    first_tick = state.world_tick_shijin + 1
    last_tick = state.world_tick_shijin + elapsed_shijin
    validated_preconditions = _validate_world_preconditions(
        world_preconditions_by_tick,
        first_tick=first_tick,
        last_tick=last_tick,
    )
    timestamps = {
        tick: format_world_datetime(tick)
        for tick in range(state.world_tick_shijin + 1, state.world_tick_shijin + elapsed_shijin + 1)
    }
    if elapsed_shijin == 0:
        return state

    # Keep each shijin atomic with its ongoing status/injury effects. Applying
    # all effects only after a multi-shijin advance lets NPCs act on later ticks
    # using stale HP and incapacitation state from earlier ticks.
    updated = state
    for tick in range(first_tick, last_tick + 1):
        updated = advance_world_time(
            updated,
            elapsed_shijin=1,
            occurred_at_by_tick={tick: timestamps[tick]},
            world_preconditions_by_tick={
                tick: validated_preconditions.get(tick, {}),
            },
        )
        updated = _advance_shijin_status_durations(
            updated,
            first_tick=tick,
            last_tick=tick,
        )
        updated = _advance_shijin_injury_effects(
            updated,
            first_tick=tick,
            last_tick=tick,
        )
    latest_tick = updated.world_tick_shijin
    world_state = {
        **updated.world_state,
        "last_known_datetime": format_world_datetime(latest_tick),
        "last_known_shijin": latest_tick,
    }
    return GameState.model_validate({
        **updated.model_dump(),
        "world_state": world_state,
    })


__all__ = [
    "START_DATETIME",
    "SHIJIN_NAMES",
    "calendar_datetime_for_tick",
    "shijin_for_hour",
    "format_world_datetime",
    "advance_world_time_on_canonical_calendar",
]
