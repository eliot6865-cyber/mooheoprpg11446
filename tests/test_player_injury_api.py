"""Authenticated API boundaries for player injury treatment actions."""

from fastapi.testclient import TestClient

from app.domain.models import CharacterRecord, EventRecord, GameState, ItemRecord
from app.main import app
from app.services.session import GameSession


client = TestClient(app)


def treatment_session():
    player = CharacterRecord(
        character_id="player", name="주인공", hp=80, max_hp=100,
        location="clinic",
        injuries=[{
            "injury_id": "injury-1",
            "name": "왼다리 중상 부상",
            "severity": "중상",
            "body_part": "왼다리",
            "effects": {"complication": "출혈", "hp_per_shijin": -1},
            "treatment_conditions": ["의원의 진찰", "지혈 처치"],
            "status": "진행중",
        }],
    )
    doctor = CharacterRecord(
        character_id="doctor", name="의원", hp=100, max_hp=100,
        location="clinic", occupation="의원",
    )
    session = GameSession(GameState(player=player, npcs=[doctor], world_tick_shijin=0))
    session.read_player_view = lambda: {}
    return session


def test_injury_treatment_api_records_conditions_then_starts_treatment(monkeypatch):
    session = treatment_session()
    monkeypatch.setattr("app.main.get_authenticated_game_session", lambda request: session)

    recorded = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "의원의 진찰",
            "expected_world_tick": 0,
        },
    )
    assert recorded.status_code == 200
    assert recorded.json()["recorded"] is True

    missing = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert missing.status_code == 422
    assert "lack linked event evidence" in missing.json()["detail"]

    second = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "지혈 처치",
            "expected_world_tick": 0,
        },
    )
    assert second.status_code == 200

    started = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert started.status_code == 200
    assert started.json()["treatment_started"] is True
    assert session.snapshot().player.injuries[0]["status"] == "치료중"

    too_early = client.post(
        "/api/v1/player/actions/injuries/complete-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert too_early.status_code == 422
    assert "minimum treatment duration" in too_early.json()["detail"]

    session.advance_time(6, expected_world_tick=0)
    completed = client.post(
        "/api/v1/player/actions/injuries/complete-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 6},
    )
    assert completed.status_code == 200
    assert completed.json()["treatment_completed"] is True
    assert session.snapshot().player.injuries[0]["status"] == "회복"


def test_injury_treatment_api_rejects_extra_fields_and_blank_values():
    extra = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "의원의 진찰",
            "expected_world_tick": 0,
            "satisfied_treatment_conditions": ["의원의 진찰", "지혈 처치"],
        },
    )
    blank = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": " ", "expected_world_tick": 0},
    )
    assert extra.status_code == 422
    assert blank.status_code == 422



def test_treatment_item_api_consumes_only_declared_item_and_records_condition(monkeypatch):
    session = treatment_session()
    item = ItemRecord(
        item_id="herb-1",
        category="약재",
        name="지혈 약재",
        quantity=2,
        weight=1,
        owner_id="player",
        holder_id="player",
        current_location="clinic",
        effect={"treatment_conditions": ["지혈 처치"]},
        acquisition_event_id="herb-1:acquired",
    )
    acquisition = EventRecord(
        event_id="herb-1:acquired",
        occurred_at="900-01-01T23:00",
        location="clinic",
        cause="약재 획득",
        related_entities=["player", "herb-1"],
        actor_id="player",
        event_type="물품 획득",
        result="지혈 약재 획득",
    )
    session.apply(lambda state: state.model_copy(update={
        "items": [item], "events": [*state.events, acquisition],
    }), expected_world_tick=0)
    monkeypatch.setattr("app.main.get_authenticated_game_session", lambda request: session)

    response = client.post(
        "/api/v1/player/actions/injuries/use-treatment-item",
        json={
            "injury_id": "injury-1",
            "condition": "지혈 처치",
            "item_id": "herb-1",
            "expected_world_tick": 0,
        },
    )
    assert response.status_code == 200
    assert response.json()["item_consumed"] is True
    state = session.snapshot()
    assert state.items[0].quantity == 1
    assert state.player.injuries[0]["satisfied_treatment_conditions"] == ["지혈 처치"]
    assert state.events[-1].conditions["item_id"] == "herb-1"


def test_treatment_item_api_rejects_unlisted_item_effect_without_consumption(monkeypatch):
    session = treatment_session()
    item = ItemRecord(
        item_id="wrong-herb",
        category="약재",
        name="일반 약초",
        quantity=1,
        weight=1,
        owner_id="player",
        holder_id="player",
        current_location="clinic",
        effect={"treatment_conditions": ["내상 진찰"]},
        acquisition_event_id="wrong-herb:acquired",
    )
    acquisition = EventRecord(
        event_id="wrong-herb:acquired",
        occurred_at="900-01-01T23:00",
        location="clinic",
        cause="약재 획득",
        related_entities=["player", "wrong-herb"],
        actor_id="player",
        event_type="물품 획득",
        result="일반 약초 획득",
    )
    session.apply(lambda state: state.model_copy(update={
        "items": [item], "events": [*state.events, acquisition],
    }), expected_world_tick=0)
    monkeypatch.setattr("app.main.get_authenticated_game_session", lambda request: session)

    response = client.post(
        "/api/v1/player/actions/injuries/use-treatment-item",
        json={
            "injury_id": "injury-1",
            "condition": "지혈 처치",
            "item_id": "wrong-herb",
            "expected_world_tick": 0,
        },
    )
    assert response.status_code == 422
    assert session.snapshot().items[0].quantity == 1
    assert session.snapshot().player.injuries[0].get("satisfied_treatment_conditions", []) == []
