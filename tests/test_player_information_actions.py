import pytest

from app.domain.models import CharacterRecord, EventRecord, GameState, InformationRecord, QuestParticipationRecord, QuestRecord
from app.services.player_information_actions import PlayerInformationActions
from app.services.session import GameSession


def make_session(*, recipient_location="장안", known_by=None):
    return GameSession(GameState(
        player=CharacterRecord(character_id="player", name="주인공", location="장안"),
        npcs=[CharacterRecord(character_id="npc", name="상대", location=recipient_location)],
        events=[EventRecord(
            event_id="source-event", occurred_at="서기 900년 1월 1일 자시",
            event_type="정보 원천", result="정보가 확인됨",
        )],
        information=[InformationRecord(
            information_id="source-info", subject_id="secret",
            source_event_id="source-event", confidence="확인",
            visibility="비공개", summary="주인공이 알고 있는 비밀",
            known_by=known_by if known_by is not None else ["player"],
        )],
        world_tick_shijin=3,
    ))


def event(event_id="transmission-event"):
    return EventRecord(
        event_id=event_id,
        occurred_at="서기 900년 1월 1일 축시",
        location="장안",
        related_entities=["player", "npc", "source-info"],
        event_type="정보 전달",
        result="주인공이 정보를 전달함",
    )


def test_player_information_action_binds_sender_and_records_exact_transfer():
    session = make_session()
    updated = PlayerInformationActions(session).transmit(
        "npc",
        transmission_id="player-transmission",
        source_information_id="source-info",
        mode="정확전달",
        event_id="transmission-event",
        occurred_at="서기 900년 1월 1일 축시",
        expected_world_tick=3,
    )
    assert updated.information[0].known_by == ["player", "npc"]
    assert updated.information_transmissions[0].sender_id == "player"
    assert updated.information_transmissions[0].recipient_id == "npc"
    assert updated.events[-1].event_id == "transmission-event"
    assert session.snapshot() == updated
    assert session.read_player_view()["known_information"][0]["information_id"] == "source-info"


def test_player_information_action_can_attach_public_transmission_to_quest_contribution():
    base = make_session().snapshot()
    state = GameState.model_validate({
        **base.model_dump(),
        "quests": [QuestRecord(quest_id="quest-info", objective={"evidence_requirements": []})],
        "quest_participations": [QuestParticipationRecord(
            quest_id="quest-info", character_id="player", accepted_at_shijin=3, status="수락",
        )],
    })
    updated = PlayerInformationActions(GameSession(state)).transmit(
        "npc",
        transmission_id="quest-info-transmission",
        source_information_id="source-info",
        mode="정확전달",
        event_id="quest-info-event",
        occurred_at="서기 900년 1월 1일 축시",
        quest_id="quest-info",
        expected_world_tick=3,
    )
    recorded = next(item for item in updated.events if item.event_id == "quest-info-event")
    assert recorded.quest_id == "quest-info"
    assert recorded.actor_id == "player"
    assert recorded.impact["quest_contribution_units"] == {"intelligence": 1}


def test_player_information_action_uses_existing_rumor_rules():
    updated = PlayerInformationActions(make_session()).transmit(
        "npc",
        transmission_id="player-rumor",
        source_information_id="source-info",
        mode="소문",
        event_id="transmission-event",
        occurred_at="서기 900년 1월 1일 축시",
        resulting_information_id="player-rumor-info",
        transmitted_summary="주인공이 전한 소문",
    )
    rumor = next(item for item in updated.information if item.information_id == "player-rumor-info")
    assert rumor.known_by == ["player", "npc"]
    assert rumor.visibility == "비공개"
    assert rumor.confidence == "소문"


def test_player_information_action_rejects_unknown_information_without_mutation():
    session = make_session(known_by=["npc"])
    before = session.snapshot()
    with pytest.raises(ValueError, match="sender must already know"):
        PlayerInformationActions(session).transmit(
            "npc", transmission_id="bad-transmission",
            source_information_id="source-info", mode="정확전달",
            event_id="transmission-event", occurred_at="시각",
        )
    assert session.snapshot() == before


def test_player_information_action_rejects_remote_recipient_without_mutation():
    session = make_session(recipient_location="낙양")
    before = session.snapshot()
    with pytest.raises(ValueError, match="same location"):
        PlayerInformationActions(session).transmit(
            "npc", transmission_id="remote-transmission",
            source_information_id="source-info", mode="정확전달",
            event_id="transmission-event", occurred_at="시각",
        )
    assert session.snapshot() == before


def test_player_information_action_rejects_stale_tick_and_missing_player():
    session = make_session()
    before = session.snapshot()
    with pytest.raises(ValueError, match="world clock changed"):
        PlayerInformationActions(session).transmit(
            "npc", transmission_id="stale-transmission",
            source_information_id="source-info", mode="정확전달",
            event_id="transmission-event", occurred_at="시각", expected_world_tick=2,
        )
    assert session.snapshot() == before

    empty = GameSession(GameState())
    with pytest.raises(ValueError, match="player character has not been created"):
        PlayerInformationActions(empty).transmit(
            "npc", transmission_id="no-player",
            source_information_id="source-info", mode="정확전달",
            event_id="transmission-event", occurred_at="시각",
        )
