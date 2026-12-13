"""Persistent, server-authoritative character creation drafts and rerolls."""
import secrets
from uuid import uuid4

from app.domain.models import CharacterCreationDraftRecord, GameState
from app.rules.character import CHARACTER_ROLL_FIELD_DICE, apply_character_reroll
from app.services.character_creation import STARTING_BACKGROUNDS, create_initial_campaign
from app.rules.combat import WEAPON_AFFINITY_TYPES, WEAPON_AFFINITY_ROLL_FIELDS
from app.services.initial_world import initialize_canonical_world
from app.services.session import GameSession


class PlayerCharacterCreationActions:
    """Keep the player's initial rolls in the authenticated account GameSession."""

    def __init__(self, session: GameSession) -> None:
        if not isinstance(session, GameSession):
            raise TypeError("session must be a trusted GameSession")
        self._session = session

    @staticmethod
    def _rolls(background_id: str) -> dict[str, int]:
        weapon_rolls = {
            weapon_type: secrets.randbelow(100) + 1
            for weapon_type in WEAPON_AFFINITY_TYPES
        }
        background = STARTING_BACKGROUNDS[background_id]
        return {
            "talent_roll": secrets.randbelow(100) + 1,
            **{field: secrets.randbelow(100) + 1 for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            "weapon_affinity_roll": weapon_rolls[background.weapon_type],
            **{WEAPON_AFFINITY_ROLL_FIELDS[kind]: roll for kind, roll in weapon_rolls.items()},
            "constitution_roll": secrets.randbelow(1000) + 1,
            "yin_yang_roll": secrets.randbelow(100) + 1,
        }

    def create_draft(
        self,
        *,
        background_id: str,
        name: str,
        age: int,
        gender: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        if background_id not in STARTING_BACKGROUNDS:
            raise ValueError("unknown starting background")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("character name must not be blank")
        if isinstance(age, bool) or not isinstance(age, int) or age < 0:
            raise ValueError("age must be a non-negative integer")
        if not isinstance(gender, str) or not gender.strip():
            raise ValueError("gender must not be blank")

        rolls = self._rolls(background_id)

        def transition(state: GameState) -> GameState:
            if state.player is not None:
                raise ValueError("campaign already initialized for this account")
            if state.character_creation_draft is not None:
                raise ValueError("a character creation draft already exists")
            if state.npcs or state.items or state.events or state.world_state.get("initial_world_seed"):
                raise ValueError("account session is not empty")
            draft = CharacterCreationDraftRecord(
                draft_id=str(uuid4()),
                background_id=background_id,
                name=name.strip(),
                age=age,
                gender=gender.strip(),
                created_at_shijin=state.world_tick_shijin,
                rolls=rolls,
            )
            return GameState.model_validate({
                **state.model_dump(),
                "character_creation_draft": draft.model_dump(),
            })

        return self._session.apply(transition, expected_world_tick=expected_world_tick)

    def reroll(
        self,
        field: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        if field not in CHARACTER_ROLL_FIELD_DICE:
            raise ValueError("field is not an eligible character roll")

        def transition(state: GameState) -> GameState:
            draft = state.character_creation_draft
            if draft is None:
                raise ValueError("no character creation draft exists")
            if state.player is not None:
                raise ValueError("campaign already initialized for this account")
            # Validate the one-time/two-field allowance before consuming secure randomness.
            apply_character_reroll(
                draft.rolls,
                field=field,
                new_roll=1,
                rerolled_fields=draft.rerolled_fields,
            )
            new_roll = secrets.randbelow(CHARACTER_ROLL_FIELD_DICE[field]) + 1
            rolls, rerolled = apply_character_reroll(
                draft.rolls,
                field=field,
                new_roll=new_roll,
                rerolled_fields=draft.rerolled_fields,
            )
            background = STARTING_BACKGROUNDS[draft.background_id]
            selected_field = WEAPON_AFFINITY_ROLL_FIELDS[background.weapon_type]
            if field == selected_field or field == "weapon_affinity_roll":
                rolls["weapon_affinity_roll"] = new_roll
                if selected_field in rolls:
                    rolls[selected_field] = new_roll
            updated = draft.model_copy(update={
                "rolls": rolls,
                "rerolled_fields": sorted(rerolled),
            })
            return GameState.model_validate({
                **state.model_dump(),
                "character_creation_draft": updated.model_dump(),
            })

        return self._session.apply(transition, expected_world_tick=expected_world_tick)

    def confirm(self, *, expected_world_tick: int | None = None) -> GameState:
        def transition(state: GameState) -> GameState:
            draft = state.character_creation_draft
            if draft is None:
                raise ValueError("no character creation draft exists")
            if state.player is not None:
                raise ValueError("campaign already initialized for this account")
            if state.world_tick_shijin != draft.created_at_shijin:
                raise ValueError("world clock changed during character creation")
            rolls = draft.rolls
            created = create_initial_campaign(
                background_id=draft.background_id,
                name=draft.name,
                age=draft.age,
                gender=draft.gender,
                talent_roll=rolls["talent_roll"],
                core_stat_rolls={field: rolls[field] for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
                weapon_affinity_roll=rolls["weapon_affinity_roll"],
                weapon_affinity_rolls=(
                    {kind: rolls[field] for kind, field in WEAPON_AFFINITY_ROLL_FIELDS.items()}
                    if all(field in rolls for field in WEAPON_AFFINITY_ROLL_FIELDS.values())
                    else {STARTING_BACKGROUNDS[draft.background_id].weapon_type: rolls["weapon_affinity_roll"]}
                ),
                constitution_roll=rolls["constitution_roll"],
                yin_yang_roll=rolls["yin_yang_roll"],
            )
            seeded = initialize_canonical_world(created)
            return GameState.model_validate({
                **seeded.model_dump(),
                "character_creation_draft": None,
            })

        return self._session.apply(transition, expected_world_tick=expected_world_tick)


__all__ = ["PlayerCharacterCreationActions"]
