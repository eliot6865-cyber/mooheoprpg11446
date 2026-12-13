import pytest

from app.domain.models import CharacterRecord, EventRecord, GameState, QuestRecord
from app.domain.calendar import format_world_datetime
from app.services.player_quest_actions import PlayerQuestActions
from app.services.session import GameSession


def make_session():
    return GameSession(GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc", name="NPC")],
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
        )],
    ))


def test_player_quest_actions_bind_all_changes_to_session_player():
    session = make_session()
    actions = PlayerQuestActions(session)

    accepted = actions.accept("quest-1", expected_world_tick=0)
    assert [(p.character_id, p.status) for p in accepted.quest_participations] == [
        ("player", "수락")
    ]

    contributed = actions.record_contribution(
        "quest-1", "investigation", 75, expected_world_tick=0
    )
    assert contributed.quest_participations[0].contribution == {"investigation": 75}

    completed = actions.update_participation(
        "quest-1", "완료", expected_world_tick=0
    )
    assert completed.quest_participations[0].status == "완료"
    assert session.snapshot() == completed


def test_player_quest_actions_reject_missing_player_without_mutating_session():
    session = GameSession(GameState(
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
        )]
    ))
    with pytest.raises(ValueError, match="player character has not been created"):
        PlayerQuestActions(session).accept("quest-1", expected_world_tick=0)
    assert session.snapshot().quest_participations == []


def test_player_quest_actions_reject_stale_world_tick_atomically():
    session = make_session()
    with pytest.raises(ValueError, match="world clock changed"):
        PlayerQuestActions(session).accept("quest-1", expected_world_tick=1)
    assert session.snapshot().quest_participations == []


def test_player_quest_actions_do_not_accept_caller_selected_character_ids():
    actions = PlayerQuestActions(make_session())
    with pytest.raises(TypeError):
        actions.accept("quest-1", character_id="npc")


def _completed_player_quest_session(*, player_currency=0):
    from app.domain.models import RewardDefinitionRecord
    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", currency_wen=player_currency,
            location="reward-hall",
        ),
        npcs=[CharacterRecord(character_id="payer", name="지급자", currency_wen=1000)],
        quests=[QuestRecord(
            quest_id="quest-reward", acceptance_mode="협력", status="모집중",
        )],
        reward_definitions=[RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=1,
        )],
    )
    state = PlayerQuestActions(GameSession(state)).accept("quest-reward", expected_world_tick=0)
    session = GameSession(state)
    actions = PlayerQuestActions(session)
    actions.record_contribution(
        "quest-reward", "investigation", 100, expected_world_tick=0,
    )
    actions.update_participation(
        "quest-reward", "완료", expected_world_tick=0,
    )
    snapshot = session.snapshot()
    session.apply(
        lambda current: GameState.model_validate({
            **current.model_dump(),
            "quests": [
                quest.model_copy(update={"status": "완료"}).model_dump()
                for quest in current.quests
            ],
        }),
        expected_world_tick=0,
    )
    return session, actions


def test_player_quest_actions_claim_currency_reward_as_session_player():
    session, actions = _completed_player_quest_session()
    claimed = actions.claim_currency_reward(
        "quest-reward",
        total_amount_wen=500,
        payer_id="payer",
        claim_id="player-currency-claim",
        transaction_id="player-reward-tx",
        event_id="player-reward-event",
        occurred_at="서기 900년 1월 1일 자시",
        expected_world_tick=0,
    )
    assert claimed.player.currency_wen == 500
    assert claimed.npcs[0].currency_wen == 500
    assert claimed.quest_reward_claims[0].character_id == "player"
    assert session.snapshot() == claimed


def test_player_quest_actions_claim_item_reward_as_session_player():
    session, actions = _completed_player_quest_session()
    claimed = actions.claim_item_reward(
        "quest-reward",
        "reward-herb",
        total_quantity=2,
        claim_id="player-item-claim",
        item_id="player-reward-item",
        event_id="player-reward-item-event",
        occurred_at="서기 900년 1월 1일 자시",
        location_id="reward-hall",
        expected_world_tick=0,
    )
    assert len(claimed.items) == 1
    assert claimed.items[0].owner_id == "player"
    assert claimed.items[0].holder_id == "player"
    assert claimed.quest_item_reward_claims[0].character_id == "player"
    assert session.snapshot() == claimed


def test_player_can_atomically_claim_every_canonical_shared_item_reward_pool():
    from app.domain.models import RewardDefinitionRecord

    session, actions = _completed_player_quest_session()
    session.apply(lambda current: GameState.model_validate({
        **current.model_dump(),
        "quests": [
            quest.model_copy(update={"rewards": {
                "distribution": "기여도 기반 공동 지급",
                "item_reward_definition_ids": ["reward-herb", "reward-pill"],
            }}).model_dump()
            for quest in current.quests
        ],
        "reward_definitions": [
            *current.reward_definitions,
            RewardDefinitionRecord(
                reward_definition_id="reward-pill",
                category="영약",
                name="청심환",
                quantity=3,
                weight="0.05",
            ).model_dump(),
        ],
    }), expected_world_tick=0)

    claimed = actions.claim_canonical_item_reward(
        "quest-reward",
        expected_world_tick=0,
    )

    assert {
        claim.reward_definition_id: claim.total_quantity
        for claim in claimed.quest_item_reward_claims
    } == {"reward-herb": 1, "reward-pill": 3}
    assert {item.name: item.quantity for item in claimed.items} == {
        "설령초": 1,
        "청심환": 3,
    }
    assert all(item.owner_id == "player" and item.holder_id == "player" for item in claimed.items)
    assert all(item.acquisition_event_id in {event.event_id for event in claimed.events} for item in claimed.items)
    before_retry = session.snapshot()
    with pytest.raises(ValueError, match="already been claimed"):
        actions.claim_canonical_item_reward("quest-reward", expected_world_tick=0)
    assert session.snapshot() == before_retry


def test_multi_pool_canonical_reward_claim_prevalidates_all_templates_atomically():
    session, actions = _completed_player_quest_session()
    session.apply(lambda current: GameState.model_validate({
        **current.model_dump(),
        "quests": [
            quest.model_copy(update={"rewards": {
                "distribution": "기여도 기반 공동 지급",
                "item_reward_definition_ids": ["reward-herb", "missing-reward"],
            }}).model_dump()
            for quest in current.quests
        ],
    }), expected_world_tick=0)
    before = session.snapshot()
    with pytest.raises(ValueError, match="definition is unavailable"):
        actions.claim_canonical_item_reward("quest-reward", expected_world_tick=0)
    assert session.snapshot() == before


def test_player_quest_reward_claims_reject_stale_tick_without_mutating_session():
    session, actions = _completed_player_quest_session()
    before = session.snapshot()
    with pytest.raises(ValueError, match="world clock changed"):
        actions.claim_currency_reward(
            "quest-reward",
            total_amount_wen=500,
            payer_id="payer",
            claim_id="stale-claim",
            transaction_id="stale-tx",
            event_id="stale-event",
            occurred_at="시각",
            expected_world_tick=1,
        )
    assert session.snapshot() == before



def test_player_and_npc_claim_the_same_completed_quest_reward_pools_consistently():
    from app.domain.models import EventRecord, RewardDefinitionRecord
    from app.services.quests import (
        accept_quest,
        claim_quest_currency_reward,
        claim_quest_item_reward,
        finalize_quest,
        record_quest_contribution,
        update_quest_participation,
    )

    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", currency_wen=0,
            location="reward-hall",
        ),
        npcs=[
            CharacterRecord(
                character_id="npc", name="NPC", currency_wen=0,
                location="reward-hall",
            ),
            CharacterRecord(character_id="payer", name="의뢰인", currency_wen=1000),
        ],
        quests=[QuestRecord(
            quest_id="shared-reward-quest",
            acceptance_mode="협력",
            status="모집중",
        )],
        reward_definitions=[RewardDefinitionRecord(
            reward_definition_id="shared-herb",
            category="영약",
            name="설령초",
            quantity=1,
            weight="0.1",
            status="미감정",
        )],
    )
    session = GameSession(state)
    player_actions = PlayerQuestActions(session)

    player_actions.accept("shared-reward-quest", expected_world_tick=0)
    state = accept_quest(
        session.snapshot(),
        quest_id="shared-reward-quest",
        character_id="npc",
        current_shijin=0,
    )
    session.apply(lambda _: state, expected_world_tick=0)

    player_actions.record_contribution(
        "shared-reward-quest", "investigation", 100, expected_world_tick=0,
    )
    state = record_quest_contribution(
        session.snapshot(),
        quest_id="shared-reward-quest",
        character_id="npc",
        category="combat.damage",
        rating=100,
    )
    session.apply(lambda _: state, expected_world_tick=0)

    player_actions.update_participation(
        "shared-reward-quest", "완료", expected_world_tick=0,
    )
    state = update_quest_participation(
        session.snapshot(),
        quest_id="shared-reward-quest",
        character_id="npc",
        status="완료",
        current_shijin=0,
    )
    session.apply(lambda _: state, expected_world_tick=0)

    completion_event = EventRecord(
        event_id="shared-quest-completion",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["shared-reward-quest", "player", "npc"],
        event_type="퀘스트 결과",
        result="공동 임무 완료",
    )
    state = finalize_quest(
        session.snapshot(),
        quest_id="shared-reward-quest",
        outcome="완료",
        event=completion_event,
        current_shijin=0,
    )
    session.apply(lambda _: state, expected_world_tick=0)

    player_claimed = player_actions.claim_currency_reward(
        "shared-reward-quest",
        total_amount_wen=101,
        payer_id="payer",
        claim_id="player-currency",
        transaction_id="player-currency-tx",
        event_id="player-currency-event",
        occurred_at="서기 900년 1월 1일 자시",
        expected_world_tick=0,
    )
    npc_claimed = claim_quest_currency_reward(
        player_claimed,
        quest_id="shared-reward-quest",
        character_id="npc",
        total_amount_wen=101,
        payer_id="payer",
        claim_id="npc-currency",
        transaction_id="npc-currency-tx",
        event_id="npc-currency-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    assert sum(claim.amount_wen for claim in npc_claimed.quest_reward_claims) == 101
    assert npc_claimed.player.currency_wen + npc_claimed.npcs[0].currency_wen == 101
    assert npc_claimed.npcs[1].currency_wen == 899
    session.apply(lambda _: npc_claimed, expected_world_tick=0)

    player_item_claimed = player_actions.claim_item_reward(
        "shared-reward-quest",
        "shared-herb",
        total_quantity=5,
        claim_id="player-item",
        item_id="player-herb",
        event_id="player-herb-event",
        occurred_at="서기 900년 1월 1일 자시",
        location_id="reward-hall",
        expected_world_tick=0,
    )
    npc_item_claimed = claim_quest_item_reward(
        player_item_claimed,
        quest_id="shared-reward-quest",
        character_id="npc",
        reward_definition_id="shared-herb",
        total_quantity=5,
        claim_id="npc-item",
        item_id="npc-herb",
        event_id="npc-herb-event",
        occurred_at="서기 900년 1월 1일 자시",
        location_id="reward-hall",
        current_shijin=0,
    )

    assert sum(claim.quantity for claim in npc_item_claimed.quest_item_reward_claims) == 5
    assert {item.owner_id for item in npc_item_claimed.items} == {"player", "npc"}
    assert {item.holder_id for item in npc_item_claimed.items} == {"player", "npc"}
    from app.services.player_views import get_player_inventory
    player_inventory = get_player_inventory(npc_item_claimed)
    assert [item["item_id"] for item in player_inventory["held"]] == ["player-herb"]
    assert {entry["item_id"] for entry in player_inventory["transfer_history"]} == {"player-herb"}
    assert "npc-herb" not in str(player_inventory)
    session.apply(lambda _: npc_item_claimed, expected_world_tick=0)
    assert len(session.snapshot().quest_reward_claims) == 2
    assert len(session.snapshot().quest_item_reward_claims) == 2


def _quest_with_player_evidence(*, with_npc=False):
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc", name="NPC")] if with_npc else [],
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
            objective={"evidence_requirements": [{
                "event_type": "기연 발견",
                "related_entity_id": "opportunity-1",
                "minimum_count": 1,
                "result_equals": "발견",
            }]},
        )],
    )
    session = GameSession(state)
    actions = PlayerQuestActions(session)
    actions.accept("quest-1", expected_world_tick=0)
    if with_npc:
        from app.services.quests import accept_quest
        session.apply(lambda current: accept_quest(
            current, quest_id="quest-1", character_id="npc", current_shijin=0
        ), expected_world_tick=0)
    return session, actions


def _record_player_quest_evidence(session):
    event = EventRecord(
        event_id="player-quest-evidence",
        occurred_at=format_world_datetime(0),
        related_entities=["player", "opportunity-1"],
        event_type="기연 발견",
        result="발견",
        quest_id="quest-1",
        actor_id="player",
    )
    session.apply(lambda current: GameState.model_validate({
        **current.model_dump(),
        "events": [*current.events, event],
    }), expected_world_tick=0)


def test_player_quest_completion_requires_actor_scoped_confirmed_evidence():
    session, actions = _quest_with_player_evidence()
    before = session.snapshot()
    with pytest.raises(ValueError, match="evidence is not sufficient"):
        actions.complete_from_evidence("quest-1", expected_world_tick=0)
    assert session.snapshot() == before

    _record_player_quest_evidence(session)
    completed = actions.complete_from_evidence("quest-1", expected_world_tick=0)
    assert completed.quest_participations[0].status == "완료"
    assert completed.quests[0].status == "완료"
    result_event = completed.events[-1]
    assert result_event.event_type == "퀘스트 결과"
    assert result_event.quest_id == "quest-1"
    assert result_event.actor_id == "player"


def test_player_completion_does_not_finalize_while_npc_participation_is_active():
    session, actions = _quest_with_player_evidence(with_npc=True)
    _record_player_quest_evidence(session)
    completed = actions.complete_from_evidence("quest-1", expected_world_tick=0)
    assert {p.character_id: p.status for p in completed.quest_participations} == {
        "player": "완료",
        "npc": "수락",
    }
    assert completed.quests[0].status == "진행중"
    assert not any(event.event_type == "퀘스트 결과" for event in completed.events)
