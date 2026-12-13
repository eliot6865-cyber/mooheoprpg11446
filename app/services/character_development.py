"""Trusted character-development transitions for meridians, dantian and insight."""
from app.domain.models import CharacterRecord
from app.rules.calculations import calculate_max_mp
from app.services.character_progression import apply_calculated_max_mp

INSIGHT_AREAS = (
    "internal_cultivation", "sword", "saber", "spear", "fist_palm",
    "finger_claw", "lightness_footwork", "external_body",
    "combat_practice", "martial_principles",
)
CAPACITY_XP_PER_POINT = 100
INSIGHT_XP_PER_POINT = 100
REALM_CAPACITY_LIMITS = {
    "삼류": 20, "이류": 30, "일류": 40, "절정": 50,
    "초절정": 60, "화경": 70, "현경": 85, "생사경": 100,
}


def _validate_xp(gained_xp: int) -> None:
    if isinstance(gained_xp, bool) or not isinstance(gained_xp, int) or gained_xp < 0:
        raise ValueError("gained_xp must be a non-negative integer")


def apply_insight_xp(character: CharacterRecord, *, area: str, gained_xp: int) -> CharacterRecord:
    """Every 100 verified insight XP adds one point, capped at 100."""
    _validate_xp(gained_xp)
    if area not in INSIGHT_AREAS:
        raise ValueError("unknown insight area")
    current = character.insights.get(area, 1)
    current_xp = character.insight_xp.get(area, 0)
    if current >= 100 and gained_xp:
        raise ValueError("insight area has reached its maximum score")
    increase, remainder = divmod(current_xp + gained_xp, INSIGHT_XP_PER_POINT)
    next_score = min(100, current + increase)
    next_xp = 0 if next_score == 100 else remainder
    payload = character.model_dump()
    payload["insights"] = {**character.insights, area: next_score}
    payload["insight_xp"] = {**character.insight_xp, area: next_xp}
    return CharacterRecord.model_validate(payload)


def apply_meridian_dantian_xp(
    character: CharacterRecord, *, channel: str, gained_xp: int,
) -> CharacterRecord:
    """Every 100 verified training XP adds one capacity point within realm limits."""
    _validate_xp(gained_xp)
    if channel not in {"meridian", "dantian"}:
        raise ValueError("channel must be meridian or dantian")
    if character.realm not in REALM_CAPACITY_LIMITS:
        raise ValueError("known cultivation realm is required for capacity growth")
    data = dict(character.meridians_dantian)
    capacity_key = f"{channel}_capacity"
    xp_key = f"{channel}_capacity_xp"
    if capacity_key not in data:
        raise ValueError(f"{capacity_key} must be initialized before growth")
    if data.get("meridian_condition", "정상") != "정상":
        raise ValueError("damaged or obstructed meridians prevent capacity growth")
    current = data[capacity_key]
    limit = REALM_CAPACITY_LIMITS[character.realm]
    current_xp = data.get(xp_key, 0)
    if current >= limit and gained_xp:
        raise ValueError("capacity has reached the current realm limit")
    increase, remainder = divmod(current_xp + gained_xp, CAPACITY_XP_PER_POINT)
    next_capacity = min(limit, current + increase)
    next_xp = 0 if next_capacity == limit else remainder
    data[capacity_key] = next_capacity
    data[xp_key] = next_xp
    payload = character.model_dump()
    payload["meridians_dantian"] = data
    updated = CharacterRecord.model_validate(payload)
    if (
        updated.max_mp is not None
        and "meridian_capacity" in data
        and "dantian_capacity" in data
    ):
        if updated.realm_stage is None:
            raise ValueError("known cultivation substage is required to recalculate maximum MP")
        active_meditation_id = data.get("active_meditation_method_id")
        active_meditation = next(
            (
                art for art in updated.martial_arts
                if art.martial_art_id == active_meditation_id
            ),
            None,
        )
        specific_meditation_max_mp = (
            active_meditation.meditation_max_mp_override
            if active_meditation is not None else None
        )
        old_standard_max_mp = calculate_max_mp(
            character.meridians_dantian.get("meridian_capacity"),
            character.meridians_dantian.get("dantian_capacity"),
            updated.realm,
            updated.realm_stage,
            specific_meditation_max_mp,
        )
        # A selected method owns its max-MP rule; otherwise preserve legacy
        # explicit overrides and recalculate only standard-formula characters.
        if active_meditation is not None or character.max_mp == old_standard_max_mp:
            updated = apply_calculated_max_mp(
                updated,
                meridian_capacity=data["meridian_capacity"],
                dantian_capacity=data["dantian_capacity"],
                specific_meditation_max_mp=specific_meditation_max_mp,
            )
    return updated


__all__ = [
    "INSIGHT_AREAS", "CAPACITY_XP_PER_POINT", "INSIGHT_XP_PER_POINT",
    "REALM_CAPACITY_LIMITS", "apply_insight_xp", "apply_meridian_dantian_xp",
]
