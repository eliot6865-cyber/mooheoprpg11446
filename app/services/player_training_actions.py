"""Server-authoritative player training over canonical world time.

The client chooses a training target and duration only. The server derives
training XP from the player's talent and per-shijin quality rolls, then applies
the existing progression transitions in the same atomic world-time action.
"""
import secrets
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord, GameState
from app.services.character_development import apply_insight_xp, apply_meridian_dantian_xp
from app.services.character_progression import apply_core_stat_xp, apply_martial_art_mastery_xp
from app.services.npc_autonomy import _character_is_unable_to_act
from app.services.session import GameSession


_TALENT_BASE_XP = {
    "범부": 6,
    "수재": 7,
    "천재": 8,
    "절세천재": 9,
    "무학의 기재": 10,
}


def _training_xp_for_roll(base_xp: int, roll: int) -> int:
    if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= 100:
        raise ValueError("training quality roll must be from 1 to 100")
    if roll <= 5:
        return 0
    if roll <= 85:
        return base_xp
    if roll <= 97:
        return base_xp + base_xp // 2
    return base_xp * 2


class PlayerTrainingActions:
    """Advance time and train only the player attached to the trusted session."""

    def __init__(self, session: GameSession) -> None:
        if not isinstance(session, GameSession):
            raise TypeError("session must be a trusted GameSession")
        self._session = session

    def train(
        self,
        training_type: str,
        target_id: str,
        *,
        elapsed_shijin: int,
        technique_id: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        allowed = {"core_stat", "martial_art", "technique", "insight", "meridian", "dantian"}
        if training_type not in allowed:
            raise ValueError("unsupported training type")
        if not isinstance(target_id, str) or not target_id.strip():
            raise ValueError("training target ID is required")
        if isinstance(elapsed_shijin, bool) or not isinstance(elapsed_shijin, int) or not 1 <= elapsed_shijin <= 12:
            raise ValueError("training duration must be from 1 to 12 shijin")
        if training_type == "technique" and not technique_id:
            raise ValueError("technique training requires a technique ID")
        if training_type != "technique" and technique_id is not None:
            raise ValueError("technique ID is only valid for technique training")

        def apply_training(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            player = state.player
            player_id = player.character_id
            if any(
                encounter.status == "진행중" and player_id in encounter.participant_ids
                for encounter in state.combat_encounters
            ):
                raise ValueError("training cannot be performed during active combat")
            if any(item.status == "이동중" for item in state.player_travels):
                raise ValueError("training cannot be performed while traveling")
            if _character_is_unable_to_act(state, player):
                raise ValueError("an incapacitated player cannot train")
            if player.talent not in _TALENT_BASE_XP:
                raise ValueError("known talent grade is required to calculate training progress")

            base_xp = _TALENT_BASE_XP[player.talent]
            rolls = [secrets.randbelow(100) + 1 for _ in range(elapsed_shijin)]
            awarded_by_tick = [_training_xp_for_roll(base_xp, roll) for roll in rolls]
            gained_xp = sum(awarded_by_tick)

            if training_type == "core_stat":
                updated_player = apply_core_stat_xp(
                    player, stat_name=target_id, gained_xp=gained_xp,
                )
                target_label = f"능력치 {target_id}"
            elif training_type in {"martial_art", "technique"}:
                updated_player = apply_martial_art_mastery_xp(
                    player, martial_art_id=target_id, gained_xp=gained_xp,
                    technique_id=technique_id,
                )
                target_label = f"무공 {target_id}" + (f" 초식 {technique_id}" if technique_id else " 전체 숙련")
            elif training_type == "insight":
                updated_player = apply_insight_xp(player, area=target_id, gained_xp=gained_xp)
                target_label = f"통찰 {target_id}"
            else:
                updated_player = apply_meridian_dantian_xp(
                    player, channel=training_type, gained_xp=gained_xp,
                )
                target_label = f"{training_type} 수련"

            location = player.location
            location_id = location if isinstance(location, str) else (
                location.get("location_id") if isinstance(location, dict) else None
            )
            event_id = f"player-training:{uuid4()}"
            event = EventRecord(
                event_id=event_id,
                occurred_at=format_world_datetime(state.world_tick_shijin),
                location=location_id,
                cause="플레이어의 자발적 수련",
                related_entities=[player_id, target_id, event_id],
                event_type="수련",
                conditions=[{
                    "training_type": training_type,
                    "target_id": target_id,
                    "technique_id": technique_id,
                    "elapsed_shijin": elapsed_shijin,
                    "talent": player.talent,
                    "base_xp_per_shijin": base_xp,
                    "quality_rolls": rolls,
                    "xp_by_shijin": awarded_by_tick,
                }],
                result=f"{target_label} {elapsed_shijin}시진 수련 · {gained_xp} XP",
            )
            return GameState.model_validate({
                **state.model_dump(),
                "player": updated_player.model_dump(),
                "events": [*state.events, event.model_dump()],
            })

        return self._session.advance_time_with_action(
            elapsed_shijin,
            apply_training,
            expected_world_tick=expected_world_tick,
        )


__all__ = ["PlayerTrainingActions"]
