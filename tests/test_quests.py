import pytest

from app.domain.models import CharacterRecord, GameState, QuestRecord
from app.services.quests import (
    accept_quest,
    expire_due_quest_participations,
    claim_quest_currency_reward,
    allocate_quest_shared_reward,
    record_quest_contribution,
    refresh_quest_contributions_from_evidence,
    update_quest_participation,
)


def quest_state(mode="선점", grade="B"):
    return GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[
            CharacterRecord(character_id="npc-a", name="甲"),
            CharacterRecord(character_id="npc-b", name="乙"),
        ],
        quests=[QuestRecord(
            quest_id="quest-1",
            grade=grade,
            acceptance_mode=mode,
            status="모집중",
        )],
    )


def test_exclusive_quest_reserves_first_acceptor_then_reopens_by_grade():
    state = accept_quest(
        quest_state(), quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    quest = state.quests[0]
    assert quest.reserved_by == "npc-a"
    assert quest.reopen_at_shijin == 2
    state_at_one = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": 1,
    })
    with pytest.raises(ValueError, match="still reserved"):
        accept_quest(
            state_at_one, quest_id="quest-1", character_id="npc-b", current_shijin=1
        )
    state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": 2,
    })
    joined = accept_quest(
        state, quest_id="quest-1", character_id="npc-b", current_shijin=2
    )
    assert {p.character_id for p in joined.quest_participations} == {"npc-a", "npc-b"}
    assert joined.quests[0].reserved_by == "npc-a"


def test_larger_grade_has_a_longer_exclusive_reopening_window():
    low = accept_quest(
        quest_state(grade="D"), quest_id="quest-1",
        character_id="npc-a", current_shijin=0,
    )
    high = accept_quest(
        quest_state(grade="SS"), quest_id="quest-1",
        character_id="npc-a", current_shijin=0,
    )
    assert low.quests[0].reopen_at_shijin == 1
    assert high.quests[0].reopen_at_shijin == 4


def test_reservation_owner_abandonment_releases_exclusive_quest_immediately():
    state = accept_quest(
        quest_state(), quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a",
        status="포기", current_shijin=0,
    )
    assert state.quests[0].reserved_by is None
    assert state.quests[0].reopen_at_shijin == 0
    joined = accept_quest(
        state, quest_id="quest-1", character_id="npc-b", current_shijin=0
    )
    assert joined.quests[0].reserved_by == "npc-b"


def test_cooperative_quest_accepts_multiple_participants_immediately():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-b", current_shijin=0
    )
    assert len(state.quest_participations) == 2
    assert state.quests[0].reserved_by is None


def test_game_state_rejects_invalid_contribution_data_before_quest_completion():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    payload = state.model_dump()
    payload["quest_participations"][0]["contribution"] = {
        "combat": {"damage": 101}
    }
    with pytest.raises(ValueError, match="invalid contribution data"):
        GameState.model_validate(payload)

    payload = state.model_dump()
    payload["quest_participations"][0]["contribution"] = {
        "combat": {"unknown_component": 50}
    }
    with pytest.raises(ValueError, match="unknown combat contribution components"):
        GameState.model_validate(payload)

    payload = state.model_dump()
    payload["quest_participations"][0]["contribution"] = {
        "unrecognized_category": 50
    }
    with pytest.raises(ValueError, match="unknown contribution categories"):
        GameState.model_validate(payload)


def test_contribution_recording_and_shared_reward_allocation():
    state = quest_state(mode="협력")
    for character_id in ("npc-a", "npc-b"):
        state = accept_quest(
            state, quest_id="quest-1", character_id=character_id, current_shijin=0
        )
    for component in (
        "damage", "kills", "ally_protection", "suppression",
        "dangerous_engagement", "outcome_impact",
    ):
        state = record_quest_contribution(
            state, quest_id="quest-1", character_id="npc-a",
            category=f"combat.{component}", rating=100,
        )
    state = record_quest_contribution(
        state, quest_id="quest-1", character_id="npc-b",
        category="investigation", rating=100,
    )
    allocation = allocate_quest_shared_reward(
        state, quest_id="quest-1", total_units=100
    )
    assert sum(allocation.values()) == 100
    assert allocation["npc-a"] > allocation["npc-b"]


def test_quest_state_rejects_duplicate_participation_and_unknown_references():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    payload = state.model_dump()
    payload["quest_participations"].append(payload["quest_participations"][0])
    with pytest.raises(ValueError, match="duplicate quest participation"):
        GameState.model_validate(payload)
    with pytest.raises(ValueError, match="unknown quest participant"):
        accept_quest(
            state, quest_id="quest-1", character_id="missing", current_shijin=0
        )


def test_contribution_rejects_unknown_category_and_invalid_score():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    with pytest.raises(ValueError, match="unknown quest contribution"):
        record_quest_contribution(
            state, quest_id="quest-1", character_id="npc-a",
            category="stealth", rating=10,
        )
    with pytest.raises(ValueError):
        record_quest_contribution(
            state, quest_id="quest-1", character_id="npc-a",
            category="combat.damage", rating=101,
        )



def test_completed_reservation_owner_releases_reservation_cleanly():
    state = accept_quest(
        quest_state(), quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a",
        status="완료", current_shijin=0,
    )
    assert state.quests[0].reserved_by is None
    assert state.quest_participations[0].status == "완료"


def test_completed_participant_cannot_reaccept_the_same_quest():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a",
        status="완료", current_shijin=0,
    )
    with pytest.raises(ValueError, match="completed participant"):
        accept_quest(
            state, quest_id="quest-1", character_id="npc-a", current_shijin=0
        )


def test_participation_clock_rejects_boolean_timestamp():
    state = quest_state(mode="협력")
    state = accept_quest(
        state, quest_id="quest-1", character_id="npc-a", current_shijin=0
    )
    with pytest.raises(ValueError, match="current world clock"):
        update_quest_participation(
            state, quest_id="quest-1", character_id="npc-a",
            status="진행중", current_shijin=True,
        )


def reward_claim_state():
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공", currency_wen=1000),
        npcs=[
            CharacterRecord(character_id="npc-a", name="甲"),
            CharacterRecord(character_id="npc-b", name="乙"),
        ],
        quests=[QuestRecord(quest_id="quest-1", acceptance_mode="협력", status="모집중")],
    )
    for character_id in ("npc-a", "npc-b"):
        state = accept_quest(
            state, quest_id="quest-1", character_id=character_id, current_shijin=0,
        )
    state = GameState.model_validate({**state.model_dump(), "world_tick_shijin": 3})
    state = record_quest_contribution(
        state, quest_id="quest-1", character_id="npc-a",
        category="combat.damage", rating=100,
    )
    state = record_quest_contribution(
        state, quest_id="quest-1", character_id="npc-b",
        category="investigation", rating=100,
    )
    for character_id in ("npc-a", "npc-b"):
        state = update_quest_participation(
            state, quest_id="quest-1", character_id=character_id,
            status="완료", current_shijin=3,
        )
    return GameState.model_validate({
        **state.model_dump(),
        "quests": [q.model_copy(update={"status": "완료"}).model_dump() for q in state.quests],
    })


def test_currency_reward_claim_pays_exact_contribution_share_once():
    state = reward_claim_state()
    updated = claim_quest_currency_reward(
        state, quest_id="quest-1", character_id="npc-a",
        total_amount_wen=1000, payer_id="player",
        claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
        occurred_at="서기 900년 1월 1일 묘시", current_shijin=3,
    )
    assert updated.npcs[0].currency_wen == 455
    assert updated.player.currency_wen == 545
    assert updated.quest_reward_claims[0].amount_wen == 455
    assert updated.currency_transactions[0].transaction_type == "보상"
    assert state.player.currency_wen == 1000
    second = claim_quest_currency_reward(
        updated, quest_id="quest-1", character_id="npc-b",
        total_amount_wen=1000, payer_id="player",
        claim_id="claim-b", transaction_id="tx-b", event_id="event-b",
        occurred_at="서기 900년 1월 1일 묘시", current_shijin=3,
    )
    assert second.npcs[1].currency_wen == 545
    assert second.player.currency_wen == 0
    assert sum(claim.amount_wen for claim in second.quest_reward_claims) == 1000
    with pytest.raises(ValueError, match="already been claimed"):
        claim_quest_currency_reward(
            updated, quest_id="quest-1", character_id="npc-a",
            total_amount_wen=1000, payer_id="player",
            claim_id="claim-a2", transaction_id="tx-a2", event_id="event-a2",
            occurred_at="서기 900년 1월 1일 묘시", current_shijin=3,
        )


def test_currency_reward_claim_rejects_incomplete_participant_and_insufficient_funds():
    state = reward_claim_state()
    incomplete = GameState.model_validate({
        **state.model_dump(),
        "quest_participations": [
            p.model_copy(update={"status": "진행중"}).model_dump()
            if p.character_id == "npc-a" else p.model_dump()
            for p in state.quest_participations
        ],
    })
    with pytest.raises(ValueError, match="completed quest participant"):
        claim_quest_currency_reward(
            incomplete, quest_id="quest-1", character_id="npc-a",
            total_amount_wen=100, payer_id="player",
            claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
            occurred_at="시각", current_shijin=3,
        )
    poor = GameState.model_validate({
        **state.model_dump(),
        "player": state.player.model_copy(update={"currency_wen": 1}).model_dump(),
    })
    with pytest.raises(ValueError, match="insufficient currency"):
        claim_quest_currency_reward(
            poor, quest_id="quest-1", character_id="npc-a",
            total_amount_wen=1000, payer_id="player",
            claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
            occurred_at="시각", current_shijin=3,
        )
    assert poor.player.currency_wen == 1
    assert poor.quest_reward_claims == []


def test_currency_reward_claim_requires_clock_and_positive_contribution():
    state = reward_claim_state()
    incomplete_quest = GameState.model_validate({
        **state.model_dump(),
        "quests": [q.model_copy(update={"status": "진행중"}).model_dump() for q in state.quests],
    })
    with pytest.raises(ValueError, match="quest must be completed"):
        claim_quest_currency_reward(
            incomplete_quest, quest_id="quest-1", character_id="npc-a",
            total_amount_wen=100, payer_id="player", claim_id="claim-x",
            transaction_id=None, event_id=None, occurred_at="시각", current_shijin=3,
        )
    with pytest.raises(ValueError, match="current world clock"):
        claim_quest_currency_reward(
            state, quest_id="quest-1", character_id="npc-a",
            total_amount_wen=100, payer_id="player",
            claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
            occurred_at="시각", current_shijin=2,
        )


def test_reward_claim_pool_cannot_change_between_recipients():
    state = reward_claim_state()
    first = claim_quest_currency_reward(
        state, quest_id="quest-1", character_id="npc-a",
        total_amount_wen=1000, payer_id="player",
        claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
        occurred_at="시각", current_shijin=3,
    )
    with pytest.raises(ValueError, match="original reward pool and payer"):
        claim_quest_currency_reward(
            first, quest_id="quest-1", character_id="npc-b",
            total_amount_wen=2000, payer_id="player",
            claim_id="claim-b", transaction_id="tx-b", event_id="event-b",
            occurred_at="시각", current_shijin=3,
        )


def test_shared_quest_item_reward_claim_distributes_template_and_records_provenance():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward
    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(reward_definition_id="reward-herb", category="영약", name="설령초", quantity=5, weight="0.2", effect={"회복": "명시된 효과"}).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    first = claim_quest_item_reward(state, quest_id="quest-1", character_id="npc-a", reward_definition_id="reward-herb", total_quantity=5, claim_id="item-claim-a", item_id="item-a", event_id="item-event-a", occurred_at="시각", location_id="reward-hall", current_shijin=3)
    assert first.items[0].quantity == 2
    assert first.items[0].source["quest_id"] == "quest-1"
    second = claim_quest_item_reward(first, quest_id="quest-1", character_id="npc-b", reward_definition_id="reward-herb", total_quantity=5, claim_id="item-claim-b", item_id="item-b", event_id="item-event-b", occurred_at="시각", location_id="reward-hall", current_shijin=3)
    assert second.items[1].quantity == 3
    assert sum(c.quantity for c in second.quest_item_reward_claims) == 5


def test_quest_item_reward_claim_rejects_duplicate_and_changed_pool():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward
    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(reward_definition_id="reward-herb", category="영약", name="설령초", quantity=1).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    first = claim_quest_item_reward(state, quest_id="quest-1", character_id="npc-a", reward_definition_id="reward-herb", total_quantity=5, claim_id="item-claim-a", item_id="item-a", event_id="item-event-a", occurred_at="시각", location_id="reward-hall", current_shijin=3)
    with pytest.raises(ValueError, match="already been claimed"):
        claim_quest_item_reward(first, quest_id="quest-1", character_id="npc-a", reward_definition_id="reward-herb", total_quantity=5, claim_id="item-claim-a2", item_id="item-a2", event_id="item-event-a2", occurred_at="시각", location_id="reward-hall", current_shijin=3)
    with pytest.raises(ValueError, match="original reward pool"):
        claim_quest_item_reward(first, quest_id="quest-1", character_id="npc-b", reward_definition_id="reward-herb", total_quantity=6, claim_id="item-claim-b", item_id="item-b", event_id="item-event-b", occurred_at="시각", location_id="reward-hall", current_shijin=3)


def test_quest_item_reward_zero_share_creates_no_item_but_records_claim():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward
    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(reward_definition_id="reward-herb", category="영약", name="설령초", quantity=1).model_dump()],
        "quest_participations": [p.model_copy(update={"contribution": {}}).model_dump() if p.character_id == "npc-b" else p.model_dump() for p in state.quest_participations],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    result = claim_quest_item_reward(state, quest_id="quest-1", character_id="npc-b", reward_definition_id="reward-herb", total_quantity=5, claim_id="item-claim-b", item_id=None, event_id=None, occurred_at="시각", location_id="reward-hall", current_shijin=3)
    assert result.items == []
    assert result.quest_item_reward_claims[0].quantity == 0


def test_finalize_quest_requires_terminal_participants_and_records_outcome():
    from app.domain.models import EventRecord
    from app.services.quests import finalize_quest
    state = reward_claim_state()
    state = GameState.model_validate({**state.model_dump(), "quests": [q.model_copy(update={"status": "진행중"}).model_dump() for q in state.quests]})
    event = EventRecord(
        event_id="quest-result", occurred_at="서기 900년 1월 1일 진시",
        related_entities=["quest-1"], event_type="퀘스트 결과",
        result="의뢰 목표 달성",
    )
    finalized = finalize_quest(
        state, quest_id="quest-1", outcome="완료",
        event=event, current_shijin=3,
    )
    assert finalized.quests[0].status == "완료"
    assert finalized.quests[0].result == "의뢰 목표 달성"
    assert finalized.events[-1].event_id == "quest-result"
    with pytest.raises(ValueError, match="already finalized"):
        finalize_quest(finalized, quest_id="quest-1", outcome="완료", event=event, current_shijin=3)


def test_finalize_quest_rejects_active_or_unearned_completion():
    from app.domain.models import EventRecord
    from app.services.quests import finalize_quest
    state = quest_state(mode="협력")
    state = accept_quest(state, quest_id="quest-1", character_id="npc-a", current_shijin=0)
    event = EventRecord(
        event_id="quest-result", occurred_at="시각",
        related_entities=["quest-1"], event_type="퀘스트 결과", result="완료",
    )
    with pytest.raises(ValueError, match="all quest participants"):
        finalize_quest(state, quest_id="quest-1", outcome="완료", event=event, current_shijin=0)
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a", status="포기", current_shijin=0,
    )
    with pytest.raises(ValueError, match="at least one completed participant"):
        finalize_quest(state, quest_id="quest-1", outcome="완료", event=event, current_shijin=0)


def test_quest_item_reward_claim_survives_later_item_ownership_transfer():
    from app.domain.models import EventRecord, RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward
    from app.services.inventory import record_item_transfer
    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(reward_definition_id="reward-herb", category="영약", name="설령초", quantity=1).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    event = EventRecord(
        event_id="item-transfer-event", occurred_at="시각", location="reward-hall",
        related_entities=["item-a", "npc-a", "npc-b"],
        event_type="물품 소유·보유 상태 변경", result="증여",
    )
    transferred = record_item_transfer(
        claimed, item_id="item-a", event=event, transfer_kind="증여",
        new_owner_id="npc-b", new_holder_id="npc-b", new_location="reward-hall",
    )
    assert transferred.items[0].owner_id == "npc-b"
    assert transferred.quest_item_reward_claims[0].character_id == "npc-a"


def test_game_state_rejects_quest_item_claim_with_tampered_acquisition_provenance():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward
    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(reward_definition_id="reward-herb", category="영약", name="설령초", quantity=1).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    item = claimed.items[0].model_copy(update={"source": {"forged": True}})
    with pytest.raises(ValueError, match="lost its acquisition provenance"):
        GameState.model_validate({**claimed.model_dump(), "items": [item.model_dump()]})



def test_quest_item_claim_rejects_item_metadata_that_differs_from_reward_template():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward

    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=5, weight="0.2",
        ).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    forged_item = claimed.items[0].model_copy(update={"name": "가짜 영약"})
    with pytest.raises(ValueError, match="does not match its reward definition"):
        GameState.model_validate({
            **claimed.model_dump(), "items": [forged_item.model_dump()],
        })


def test_currency_reward_claim_requires_quest_claim_id_in_ledger_event():
    state = reward_claim_state()
    claimed = claim_quest_currency_reward(
        state, quest_id="quest-1", character_id="npc-a",
        total_amount_wen=1000, payer_id="player",
        claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
        occurred_at="시각", current_shijin=3,
    )
    event = claimed.events[-1].model_copy(update={
        "related_entities": ["quest-1", "player", "npc-a"],
    })
    with pytest.raises(ValueError, match="invalid currency event"):
        GameState.model_validate({
            **claimed.model_dump(),
            "events": [e.model_dump() if e.event_id == "event-a" else e.model_dump() for e in claimed.events[:-1]] + [event.model_dump()],
        })


def test_game_state_rejects_quest_reward_item_metadata_tampering():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward

    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=1, weight="0.2",
            effect={"회복": "명시된 효과"}, information_confidence="확인",
        ).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    for field, value in (
        ("name", "가짜 설령초"),
        ("category", "무기"),
        ("effect", {"회복": "변조된 효과"}),
        ("information_confidence", "미검증"),
    ):
        tampered = claimed.items[0].model_copy(update={field: value})
        with pytest.raises(ValueError, match="does not match its reward definition"):
            GameState.model_validate({
                **claimed.model_dump(),
                "items": [tampered.model_dump()],
            })


def test_quest_currency_and_item_claim_ids_share_one_unique_namespace():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward

    state = reward_claim_state()
    state = claim_quest_currency_reward(
        state, quest_id="quest-1", character_id="npc-a",
        total_amount_wen=100, payer_id="player",
        claim_id="shared-claim-id", transaction_id="tx-shared",
        event_id="event-shared", occurred_at="시각", current_shijin=3,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=1,
        ).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    with pytest.raises(ValueError, match="duplicate quest reward claim ID across reward types"):
        claim_quest_item_reward(
            state, quest_id="quest-1", character_id="npc-a",
            reward_definition_id="reward-herb", total_quantity=5,
            claim_id="shared-claim-id", item_id="item-shared", event_id="event-item-shared",
            occurred_at="시각", location_id="reward-hall", current_shijin=3,
        )



def test_game_state_rejects_currency_claim_amount_not_matching_contribution_share():
    state = reward_claim_state()
    claimed = claim_quest_currency_reward(
        state, quest_id="quest-1", character_id="npc-a",
        total_amount_wen=1000, payer_id="player",
        claim_id="claim-a", transaction_id="tx-a", event_id="event-a",
        occurred_at="시각", current_shijin=3,
    )
    claim = claimed.quest_reward_claims[0].model_copy(update={"amount_wen": 456})
    transaction = claimed.currency_transactions[0].model_copy(update={"amount_wen": 456})
    event = claimed.events[-1].model_copy(update={"result": "456문 지급"})
    player = claimed.player.model_copy(update={"currency_wen": 544})
    npc = claimed.npcs[0].model_copy(update={"currency_wen": 456})
    with pytest.raises(ValueError, match="does not match its contribution allocation"):
        GameState.model_validate({
            **claimed.model_dump(),
            "player": player.model_dump(),
            "npcs": [npc.model_dump(), claimed.npcs[1].model_dump()],
            "quest_reward_claims": [claim.model_dump()],
            "currency_transactions": [transaction.model_dump()],
            "events": [
                event.model_dump() if item.event_id == "event-a" else item.model_dump()
                for item in claimed.events
            ],
        })


def test_game_state_rejects_item_claim_quantity_not_matching_contribution_share():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward

    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=5, weight="0.2",
        ).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [n.model_copy(update={"location": "reward-hall"}).model_dump() for n in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    claim = claimed.quest_item_reward_claims[0].model_copy(update={"quantity": 3})
    item = claimed.items[0].model_copy(update={"quantity": 3})
    with pytest.raises(ValueError, match="does not match its contribution allocation"):
        GameState.model_validate({
            **claimed.model_dump(),
            "items": [item.model_dump()],
            "quest_item_reward_claims": [claim.model_dump()],
        })


def test_game_state_rejects_quest_item_reward_event_with_tampered_quantity():
    from app.domain.models import RewardDefinitionRecord
    from app.services.quests import claim_quest_item_reward

    state = reward_claim_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "reward_definitions": [RewardDefinitionRecord(
            reward_definition_id="reward-herb", category="영약",
            name="설령초", quantity=1,
        ).model_dump()],
        "player": state.player.model_copy(update={"location": "reward-hall"}).model_dump(),
        "npcs": [npc.model_copy(update={"location": "reward-hall"}).model_dump() for npc in state.npcs],
    })
    claimed = claim_quest_item_reward(
        state, quest_id="quest-1", character_id="npc-a",
        reward_definition_id="reward-herb", total_quantity=5,
        claim_id="item-claim-a", item_id="item-a", event_id="item-event-a",
        occurred_at="시각", location_id="reward-hall", current_shijin=3,
    )
    tampered_events = [
        event.model_copy(update={"result": "설령초 99개 지급"}).model_dump()
        if event.event_id == "item-event-a" else event.model_dump()
        for event in claimed.events
    ]
    with pytest.raises(ValueError, match="invalid event"):
        GameState.model_validate({**claimed.model_dump(), "events": tampered_events})

def test_quest_completion_derives_weighted_contributions_from_explicit_evidence():
    from app.domain.models import EventRecord
    from app.services.quests import finalize_quest

    state = quest_state(mode="협력")
    state = accept_quest(state, quest_id="quest-1", character_id="player", current_shijin=0)
    state = accept_quest(state, quest_id="quest-1", character_id="npc-a", current_shijin=0)
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="player", status="완료", current_shijin=0,
    )
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a", status="완료", current_shijin=0,
    )
    events = [
        EventRecord(
            event_id="player-intel", occurred_at="서기 900년 1월 1일 자시",
            related_entities=["quest-1", "player"], event_type="정보 수집",
            quest_id="quest-1", actor_id="player",
            impact={"quest_contribution_units": {"intelligence": 80, "investigation": 10}},
        ),
        EventRecord(
            event_id="npc-intel", occurred_at="서기 900년 1월 1일 자시",
            related_entities=["quest-1", "npc-a"], event_type="정보 수집",
            quest_id="quest-1", actor_id="npc-a",
            impact={"quest_contribution_units": {"intelligence": 20, "investigation": 90}},
        ),
        EventRecord(
            event_id="private-intel", occurred_at="서기 900년 1월 1일 자시",
            related_entities=["quest-1", "player"], event_type="정보 수집",
            quest_id="quest-1", actor_id="player", information_visibility="비공개",
            impact={"quest_contribution_units": {"intelligence": 1000}},
        ),
    ]
    state = GameState.model_validate({**state.model_dump(), "events": [e.model_dump() for e in events]})
    result = finalize_quest(
        state, quest_id="quest-1", outcome="완료",
        event=EventRecord(
            event_id="quest-result", occurred_at="서기 900년 1월 1일 자시",
            related_entities=["quest-1", "player"], event_type="퀘스트 결과",
            result="완료",
        ),
        current_shijin=0,
    )
    contributions = {p.character_id: p.contribution for p in result.quest_participations}
    assert contributions["player"]["intelligence"] == 80.0
    assert contributions["npc-a"]["intelligence"] == 20.0
    assert contributions["player"]["investigation"] == 10.0
    assert contributions["npc-a"]["investigation"] == 90.0
    assert "combat" not in contributions["player"]


def test_quest_contribution_evidence_excludes_events_before_participation_acceptance():
    from app.domain.models import EventRecord
    from app.services.quests import refresh_quest_contributions_from_evidence

    state = quest_state(mode="협력")
    state = accept_quest(state, quest_id="quest-1", character_id="player", current_shijin=0)
    state = accept_quest(state, quest_id="quest-1", character_id="npc-a", current_shijin=0)
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="player", status="완료", current_shijin=0,
    )
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="npc-a", status="완료", current_shijin=0,
    )
    participations = [
        item.model_copy(update={"accepted_at_shijin": 1}).model_dump()
        if item.character_id == "player" else item.model_dump()
        for item in state.quest_participations
    ]
    from app.domain.calendar import format_world_datetime
    events = [
        EventRecord(
            event_id=f"{actor}-early", occurred_at=format_world_datetime(0),
            related_entities=["quest-1", actor], event_type="정보 수집",
            quest_id="quest-1", actor_id=actor,
            impact={"quest_contribution_units": {"intelligence": 100}},
        )
        for actor in ("player", "npc-a")
    ]
    state = GameState.model_validate({
        **state.model_dump(), "world_tick_shijin": 2,
        "quest_participations": participations,
        "events": [event.model_dump() for event in events],
    })

    result = refresh_quest_contributions_from_evidence(state, quest_id="quest-1")
    contributions = {item.character_id: item.contribution for item in result.quest_participations}
    assert "intelligence" not in contributions["player"]
    assert contributions["npc-a"]["intelligence"] == 100.0


def test_quest_contribution_evidence_excludes_events_at_or_after_participant_deadline():
    from app.domain.models import EventRecord
    from app.domain.calendar import format_world_datetime
    from app.services.quests import refresh_quest_contributions_from_evidence

    state = quest_state(mode="협력")
    state = accept_quest(state, quest_id="quest-1", character_id="player", current_shijin=0)
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="player", status="완료", current_shijin=0,
    )
    quest = state.quests[0].model_copy(update={"deadline": 1})
    events = [
        EventRecord(
            event_id="within-deadline", occurred_at=format_world_datetime(0),
            related_entities=["quest-1", "player"], event_type="정보 수집",
            quest_id="quest-1", actor_id="player",
            impact={"quest_contribution_units": {"intelligence": 30}},
        ),
        EventRecord(
            event_id="after-deadline", occurred_at=format_world_datetime(1),
            related_entities=["quest-1", "player"], event_type="정보 수집",
            quest_id="quest-1", actor_id="player",
            impact={"quest_contribution_units": {"intelligence": 70}},
        ),
    ]
    state = GameState.model_validate({
        **state.model_dump(), "world_tick_shijin": 2,
        "quests": [quest.model_dump()],
        "events": [event.model_dump() for event in events],
    })

    result = refresh_quest_contributions_from_evidence(state, quest_id="quest-1")
    assert result.quest_participations[0].contribution["intelligence"] == 100.0


def test_quest_contribution_evidence_rejects_invalid_numeric_units():
    from app.domain.models import EventRecord
    from app.services.quests import refresh_quest_contributions_from_evidence

    state = quest_state(mode="협력")
    state = accept_quest(state, quest_id="quest-1", character_id="player", current_shijin=0)
    state = update_quest_participation(
        state, quest_id="quest-1", character_id="player", status="완료", current_shijin=0,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [EventRecord(
            event_id="bad-contribution", occurred_at="서기 900년 1월 1일 자시",
            related_entities=["quest-1", "player"], event_type="조사",
            quest_id="quest-1", actor_id="player",
            impact={"quest_contribution_units": {"investigation": -5}},
        ).model_dump()],
    })
    with pytest.raises(ValueError, match="finite and non-negative"):
        refresh_quest_contributions_from_evidence(state, quest_id="quest-1")

def test_quest_combat_damage_contribution_uses_real_quest_linked_combat_action(monkeypatch):
    from app.domain.models import MartialArtRecord, TechniqueRecord
    from app.domain.calendar import format_world_datetime
    from app.services.combat import start_combat_encounter
    from app.services.player_combat_actions import PlayerCombatActions
    from app.services.session import GameSession

    import app.services.player_combat_actions as combat_module

    player = CharacterRecord(
        character_id="player", name="주인공", realm="삼류", realm_stage="초입",
        hp=100, mp=100, max_hp=100, max_mp=100, location="yard",
        core_stats={"STR": 40, "AGI": 50, "STA": 40, "DUR": 30, "SENSE": 50},
        martial_arts=[MartialArtRecord(
            martial_art_id="player-sword", name="기초검법", category="검법",
            martial_realm_stars=1, overall_mastery_stars=1,
            techniques=[TechniqueRecord(
                technique_id="slash", name="횡베기", kind="공격",
                ap_cost=1, mp_cost=5, base_damage=20, mastery_stars=1,
            )],
        )],
    )
    npc = CharacterRecord(
        character_id="npc-a", name="상대", realm="삼류", realm_stage="초입",
        hp=100, mp=100, max_hp=100, max_mp=100, location="yard",
        core_stats={"STR": 30, "AGI": 20, "STA": 30, "DUR": 20, "SENSE": 20},
    )
    state = GameState(
        player=player, npcs=[npc],
        quests=[QuestRecord(quest_id="quest-1", acceptance_mode="협력", status="모집중")],
        world_tick_shijin=7,
    )
    state = accept_quest(state, quest_id="quest-1", character_id="player", current_shijin=7)
    state = accept_quest(state, quest_id="quest-1", character_id="npc-a", current_shijin=7)
    state = start_combat_encounter(
        state, encounter_id="quest-fight", participant_ids=["player", "npc-a"],
        turn_order=["player", "npc-a"], location_id="yard",
        occurred_at=format_world_datetime(7), current_shijin=7,
    )
    monkeypatch.setattr(combat_module.secrets, "randbelow", lambda upper: upper - 1)
    session = GameSession(state)
    fought = PlayerCombatActions(session).attack(
        encounter_id="quest-fight", target_id="npc-a",
        martial_art_id="player-sword", technique_id="slash",
        quest_id="quest-1", expected_world_tick=7,
    )
    action = fought.combat_actions[-1]
    assert action.damage > 0
    assert fought.events[-1].quest_id == "quest-1"
    assert fought.events[-1].actor_id == "player"
    fought = update_quest_participation(
        fought, quest_id="quest-1", character_id="player", status="완료", current_shijin=7,
    )
    fought = update_quest_participation(
        fought, quest_id="quest-1", character_id="npc-a", status="완료", current_shijin=7,
    )
    scored = refresh_quest_contributions_from_evidence(fought, quest_id="quest-1")
    player_participation = next(
        p for p in scored.quest_participations
        if p.quest_id == "quest-1" and p.character_id == "player"
    )
    assert player_participation.contribution["combat"]["damage"] == 100.0



def test_exclusive_quest_participant_fails_at_deadline_and_releases_reservation():
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲")],
        quests=[QuestRecord(
            quest_id="deadline-exclusive", grade="B", acceptance_mode="선점",
            deadline=2, status="모집중",
        )],
    )
    accepted = accept_quest(
        state, quest_id="deadline-exclusive", character_id="npc-a", current_shijin=0,
    )
    at_one = GameState.model_validate({**accepted.model_dump(), "world_tick_shijin": 1})
    before_deadline = expire_due_quest_participations(
        at_one, current_shijin=1, occurred_at="서기 900년 1월 1일 축시",
    )
    assert before_deadline.quest_participations[0].status == "수락"
    assert before_deadline.events == []

    at_two = GameState.model_validate({**accepted.model_dump(), "world_tick_shijin": 2})
    expired = expire_due_quest_participations(
        at_two, current_shijin=2, occurred_at="서기 900년 1월 1일 묘시",
    )
    assert expired.quest_participations[0].status == "실패"
    assert expired.quests[0].status == "모집중"
    assert expired.quests[0].reserved_by is None
    assert expired.quests[0].reservation_started_at_shijin is None
    assert expired.quests[0].reopen_at_shijin == 2
    assert len(expired.events) == 1
    assert expired.events[0].event_type == "퀘스트 참여 결과"
    assert expired.events[0].result == "기한 만료"

    repeated = expire_due_quest_participations(
        expired, current_shijin=2, occurred_at="서기 900년 1월 1일 묘시",
    )
    assert len(repeated.events) == 1


def test_cooperative_quest_deadlines_expire_each_participant_independently():
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[
            CharacterRecord(character_id="npc-a", name="甲"),
            CharacterRecord(character_id="npc-b", name="乙"),
        ],
        quests=[QuestRecord(
            quest_id="deadline-coop", acceptance_mode="협력",
            deadline=2, status="모집중",
        )],
    )
    state = accept_quest(
        state, quest_id="deadline-coop", character_id="npc-a", current_shijin=0,
    )
    at_one = GameState.model_validate({**state.model_dump(), "world_tick_shijin": 1})
    state = accept_quest(
        at_one, quest_id="deadline-coop", character_id="npc-b", current_shijin=1,
    )
    at_two = GameState.model_validate({**state.model_dump(), "world_tick_shijin": 2})
    expired = expire_due_quest_participations(
        at_two, current_shijin=2, occurred_at="서기 900년 1월 1일 묘시",
    )
    statuses = {item.character_id: item.status for item in expired.quest_participations}
    assert statuses == {"npc-a": "실패", "npc-b": "수락"}
    assert expired.quests[0].status == "진행중"
    assert len(expired.events) == 1


@pytest.mark.parametrize("deadline", [None, True, 0, -1, "72", 1.5])
def test_invalid_or_missing_quest_deadline_does_not_expire_participation(deadline):
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        npcs=[CharacterRecord(character_id="npc-a", name="甲")],
        quests=[QuestRecord(
            quest_id="deadline-invalid", acceptance_mode="협력",
            deadline=deadline, status="모집중",
        )],
    )
    state = accept_quest(
        state, quest_id="deadline-invalid", character_id="npc-a", current_shijin=0,
    )
    at_twenty = GameState.model_validate({**state.model_dump(), "world_tick_shijin": 20})
    updated = expire_due_quest_participations(
        at_twenty, current_shijin=20, occurred_at="서기 900년 1월 2일 자시",
    )
    assert updated.quest_participations[0].status == "수락"
    assert updated.events == []
