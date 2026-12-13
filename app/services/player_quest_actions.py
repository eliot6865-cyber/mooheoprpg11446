"""Player-bound quest actions over a trusted GameSession.

This adapter deliberately accepts no character_id from the caller: all quest
participation is performed as the player attached to the supplied session.
It is an internal service boundary, not an authenticated HTTP endpoint.
"""
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord, GameState
from app.services.quests import (
    accept_quest as accept_quest_in_state,
    record_quest_contribution,
    update_quest_participation,
    claim_quest_currency_reward,
    claim_quest_item_reward,
    finalize_quest,
)
from app.services.session import GameSession
from app.services.quest_evidence import evaluate_quest_objective


class PlayerQuestActions:
    """Expose existing quest primitives as atomic actions by the session player."""

    def __init__(self, session: GameSession) -> None:
        if not isinstance(session, GameSession):
            raise TypeError("session must be a trusted GameSession")
        self._session = session

    @staticmethod
    def _player_id(state: GameState) -> str:
        if state.player is None:
            raise ValueError("player character has not been created")
        return state.player.character_id

    def accept(
        self,
        quest_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Accept a quest as the player at the session's current canonical tick."""
        def transition(state: GameState) -> GameState:
            return accept_quest_in_state(
                state,
                quest_id=quest_id,
                character_id=self._player_id(state),
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def complete_from_evidence(
        self,
        quest_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Complete only the session player's participation when actor-scoped evidence is sufficient."""
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            adjudication = evaluate_quest_objective(state, quest_id, actor_id=player_id)
            if adjudication["status"] != "충족":
                raise ValueError(
                    "quest objective evidence is not sufficient: "
                    + adjudication.get("reason", "unconfirmed")
                )
            updated = update_quest_participation(
                state,
                quest_id=quest_id,
                character_id=player_id,
                status="완료",
                current_shijin=state.world_tick_shijin,
            )
            participants = [
                item for item in updated.quest_participations
                if item.quest_id == quest_id
            ]
            if participants and all(item.status not in {"수락", "진행중"} for item in participants) and any(
                item.status == "완료" for item in participants
            ):
                event = EventRecord(
                    event_id=f"quest-completed:{uuid4()}",
                    occurred_at=format_world_datetime(updated.world_tick_shijin),
                    cause="정본 퀘스트 목표 증거 충족",
                    related_entities=[quest_id, player_id],
                    event_type="퀘스트 결과",
                    result="완료",
                    quest_id=quest_id,
                    actor_id=player_id,
                )
                updated = finalize_quest(
                    updated,
                    quest_id=quest_id,
                    outcome="완료",
                    event=event,
                    current_shijin=updated.world_tick_shijin,
                )
            return updated

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def update_participation(
        self,
        quest_id: str,
        status: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Update only the player's own active participation."""
        def transition(state: GameState) -> GameState:
            return update_quest_participation(
                state,
                quest_id=quest_id,
                character_id=self._player_id(state),
                status=status,
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def claim_currency_reward(
        self,
        quest_id: str,
        *,
        total_amount_wen: int,
        payer_id: str,
        claim_id: str,
        transaction_id: str | None,
        event_id: str | None,
        occurred_at: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Claim the player's completed contribution share from an explicit reward pool."""
        def transition(state: GameState) -> GameState:
            return claim_quest_currency_reward(
                state,
                quest_id=quest_id,
                character_id=self._player_id(state),
                total_amount_wen=total_amount_wen,
                payer_id=payer_id,
                claim_id=claim_id,
                transaction_id=transaction_id,
                event_id=event_id,
                occurred_at=occurred_at,
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def claim_item_reward(
        self,
        quest_id: str,
        reward_definition_id: str,
        *,
        total_quantity: int,
        claim_id: str,
        item_id: str | None,
        event_id: str | None,
        occurred_at: str,
        location_id: str,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Claim the player's completed contribution share of a defined item pool."""
        def transition(state: GameState) -> GameState:
            return claim_quest_item_reward(
                state,
                quest_id=quest_id,
                character_id=self._player_id(state),
                reward_definition_id=reward_definition_id,
                total_quantity=total_quantity,
                claim_id=claim_id,
                item_id=item_id,
                event_id=event_id,
                occurred_at=occurred_at,
                location_id=location_id,
                current_shijin=state.world_tick_shijin,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def claim_canonical_item_reward(
        self,
        quest_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Claim every canonical shared item pool atomically, without caller-supplied reward data.

        The quest must already be finalized by a trusted adjudicator. Reward
        definitions, total quantities, recipient identity, current location,
        IDs, and timestamps are all derived server-side. Each pool uses the
        existing contribution allocator and idempotency ledger.
        """
        def transition(state: GameState) -> GameState:
            player_id = self._player_id(state)
            quest = next((item for item in state.quests if item.quest_id == quest_id), None)
            if quest is None:
                raise ValueError("unknown quest")
            rewards = quest.rewards if isinstance(quest.rewards, dict) else {}
            reward_ids = rewards.get("item_reward_definition_ids", [])
            if (
                rewards.get("distribution") != "기여도 기반 공동 지급"
                or not isinstance(reward_ids, list)
                or not reward_ids
                or any(not isinstance(item, str) or not item.strip() for item in reward_ids)
                or len(reward_ids) != len(set(reward_ids))
            ):
                raise ValueError("quest does not have valid canonical shared item reward pools")
            if quest.status != "완료":
                raise ValueError("quest must be completed before reward claims")
            participant = next(
                (
                    item for item in state.quest_participations
                    if item.quest_id == quest_id and item.character_id == player_id
                ),
                None,
            )
            if participant is None or participant.status != "완료":
                raise ValueError("only a completed player quest participant can claim a reward")
            if any(
                item.quest_id == quest_id and item.status in {"수락", "진행중"}
                for item in state.quest_participations
            ):
                raise ValueError("all quest participants must reach a terminal status before reward claims")

            templates = []
            for reward_id in reward_ids:
                template = next(
                    (item for item in state.reward_definitions if item.reward_definition_id == reward_id),
                    None,
                )
                if template is None:
                    raise ValueError("canonical quest reward definition is unavailable")
                templates.append(template)

            location = state.player.location
            location_id = location.get("location_id") if isinstance(location, dict) else location
            if not isinstance(location_id, str) or not location_id.strip():
                raise ValueError("player must have a known current location to claim the item reward")

            from app.services.rewards import distribute_integer_reward
            from app.services.quests import refresh_quest_contributions_from_evidence
            state = refresh_quest_contributions_from_evidence(state, quest_id=quest_id)
            completed = {
                item.character_id: item.contribution
                for item in state.quest_participations
                if item.quest_id == quest_id and item.status == "완료"
            }
            for template in templates:
                share = distribute_integer_reward(template.quantity, completed).get(player_id, 0)
                claim_quest_item_reward(
                    state,
                    quest_id=quest_id,
                    character_id=player_id,
                    reward_definition_id=template.reward_definition_id,
                    total_quantity=template.quantity,
                    claim_id=str(uuid4()),
                    item_id=str(uuid4()) if share > 0 else None,
                    event_id=str(uuid4()) if share > 0 else None,
                    occurred_at=format_world_datetime(state.world_tick_shijin),
                    location_id=location_id,
                    current_shijin=state.world_tick_shijin,
                )
                state = claim_quest_item_reward(
                    state,
                    quest_id=quest_id,
                    character_id=player_id,
                    reward_definition_id=template.reward_definition_id,
                    total_quantity=template.quantity,
                    claim_id=str(uuid4()),
                    item_id=str(uuid4()) if share > 0 else None,
                    event_id=str(uuid4()) if share > 0 else None,
                    occurred_at=format_world_datetime(state.world_tick_shijin),
                    location_id=location_id,
                    current_shijin=state.world_tick_shijin,
                )
            return state

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )

    def record_contribution(
        self,
        quest_id: str,
        category: str,
        rating: int | float,
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Record an explicitly supplied contribution for the player's participation."""
        def transition(state: GameState) -> GameState:
            return record_quest_contribution(
                state,
                quest_id=quest_id,
                character_id=self._player_id(state),
                category=category,
                rating=rating,
            )

        return self._session.apply(
            transition,
            expected_world_tick=expected_world_tick,
        )


__all__ = ["PlayerQuestActions"]
