from fastapi.testclient import TestClient

from app.main import app
from app.domain.models import MartialArtRecord
from app.services.initial_world import TRAVEL_ROUTE_SEEDS

client = TestClient(app)


def test_campaign_blueprint_exposes_only_canonical_start_facts():
    response = client.get("/api/v1/campaign/blueprint")
    assert response.status_code == 200
    payload = response.json()
    assert payload["start"] == {
        "gregorian": "0900-01-01T23:00:00",
        "shijin": "자시",
        "dynasty": "당",
        "emperor": "당 소종 이엽",
        "reign": "광화 3년",
        "capital": "장안",
        "secondary_capital": "낙양",
    }
    assert payload["player_character"] == "not_created"
    assert payload["starting_location"] == "selected_by_character_background"
    assert len(payload["starting_backgrounds"]) == 8
    assert {item["background_id"] for item in payload["starting_backgrounds"]} == {
        "shaolin_outer_disciple", "wudang_outer_disciple", "huashan_outer_disciple",
        "qingcheng_outer_disciple", "family_branch", "escort_guard",
        "merchant_guard", "wandering_martial_artist",
    }
    assert payload["initial_world_state"] == "seeded_on_first_campaign_creation"


def test_runtime_readiness_does_not_claim_game_is_playable():
    response = client.get("/api/v1/runtime/readiness")
    assert response.status_code == 200
    payload = response.json()
    assert payload["api"] == "ready"
    assert payload["gameplay_session"] == "not_ready"
    assert payload["playable_beta"] is False
    assert "authenticated_account_identity" not in payload["blockers"]
    assert "player_read_api_session_binding" not in payload["blockers"]
    assert "unverified_save_restart_gate" not in payload["blockers"]
    assert "character_creation_rules_incomplete" not in payload["blockers"]
    assert "gameplay_action_api_and_ui_integration" in payload["blockers"]
    assert "정본 공동 물품 보상 수령" in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "다수 인원 전투" not in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "실제 전투 원장 기반 퀘스트 기여도 자동 산정" in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "부상·상태 이상" in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "막기·흘리기·반격" not in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "무공별 특수 전술 효과" in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert "save_validator_sidecar_execution_schedule" in payload["blockers"]
    assert "verified_save_activation_and_rollback" not in payload["blockers"]
    assert "free_deployment_persistent_storage" in payload["blockers"]
    assert "플레이어 증거 기반 퀘스트 완료" in payload["blocker_messages"]["gameplay_action_api_and_ui_integration"]
    assert set(payload["blockers"]) == set(payload["blocker_messages"])
    assert all(payload["blocker_messages"].values())
    assert "character_creation_rules_incomplete" not in payload["blocker_messages"]
    assert "NPC 10명" in payload["blocker_messages"]["campaign_initialization_from_confirmed_character"]
    assert "퀘스트" in payload["blocker_messages"]["campaign_initialization_from_confirmed_character"]


def test_character_roll_preview_uses_supplied_d100_without_committing_state():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 100,
            "core_stat_rolls": {
                "STR": 1, "AGI": 25, "STA": 50, "DUR": 75, "SENSE": 100
            },
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["committed"] is False
    assert payload["preview_only"] is True
    assert payload["talent"]["grade"] == "무학의 기재"
    assert payload["talent"]["simultaneous_meditation_method_limit"] == 4
    assert payload["core_stats"]["STR"] == {"roll": 1, "value": 1}
    assert payload["core_stats"]["SENSE"] == {"roll": 100, "value": 100}
    assert "constitution" in payload["unresolved_creation_fields"]
    assert payload["hp_preview"] == {
        "sta_component": 100,
        "final_max_hp": 200,
        "final_max_mp": 90,
        "initial_realm": "삼류",
        "initial_substage": "초입",
        "meridian_capacity": 10,
        "dantian_capacity": 10,
        "unresolved_components": [],
        "hp_formula": "100 + (STA * 2) + realm_bonus + constitution_bonus + permanent_bonus",
        "mp_formula": "50 + (경맥 용량 * 2) + (단전 용량 * 2) + 경지 보정 + 단계 보정",
        "preview_only": True,
    }


def test_character_roll_preview_rejects_incomplete_or_extra_stat_rolls():
    incomplete = client.post(
        "/api/v1/character/roll-preview",
        json={"talent_roll": 50, "core_stat_rolls": {"STR": 50}},
    )
    extra = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {
                "STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50,
                "EXTRA": 50,
            },
        },
    )
    assert incomplete.status_code == 422
    assert extra.status_code == 422


def test_character_roll_preview_rejects_boolean_and_out_of_range_d100():
    boolean = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": True,
            "core_stat_rolls": {
                "STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50
            },
        },
    )
    out_of_range = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 101,
            "core_stat_rolls": {
                "STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50
            },
        },
    )
    assert boolean.status_code == 422
    assert out_of_range.status_code == 422


def test_character_roll_preview_resolves_supplied_weapon_affinity_for_selected_weapon():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
            "weapon_type": "검",
            "weapon_affinity_roll": 100,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["weapon_affinity"] == {
        "weapon_type": "검", "roll": 100, "grade": "절대 적성",
        "modifier": {"hit_bonus_percentage_points": 4, "damage_bonus_percent": "3"},
    }
    assert "weapon_affinity" not in payload["unresolved_creation_fields"]


def test_character_roll_preview_requires_weapon_type_and_affinity_roll_together():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
            "weapon_type": "검",
        },
    )
    assert response.status_code == 422


def test_market_quote_api_returns_reference_without_settling_trade():
    response = client.post(
        "/api/v1/economy/market-quote",
        json={
            "base_price_wen": 10_000,
            "supply_index": 20,
            "demand_index": 80,
            "regional_price_index_percent": 100,
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "quote_wen": 16_000,
        "base_price_wen": 10_000,
        "supply_index": 20,
        "demand_index": 80,
        "regional_price_index_percent": 100,
        "reference_only": True,
    }


def test_market_quote_api_rejects_invalid_or_extra_fields():
    response = client.post(
        "/api/v1/economy/market-quote",
        json={"base_price_wen": True, "supply_index": 50, "demand_index": 50},
    )
    assert response.status_code == 422
    extra = client.post(
        "/api/v1/economy/market-quote",
        json={
            "base_price_wen": 100, "supply_index": 50, "demand_index": 50,
            "force_trade": True,
        },
    )
    assert extra.status_code == 422


def test_barter_compare_api_returns_value_delta_without_settling_trade():
    response = client.post(
        "/api/v1/economy/barter-compare",
        json={"offered_values_wen": [4000, 3000], "requested_values_wen": [5000]},
    )
    assert response.status_code == 200
    assert response.json() == {
        "offered_total_wen": 7000,
        "requested_total_wen": 5000,
        "offered_minus_requested_wen": 2000,
        "reference_only": True,
    }


def test_barter_compare_api_rejects_empty_nonpositive_and_boolean_values():
    for payload in (
        {"offered_values_wen": [], "requested_values_wen": [100]},
        {"offered_values_wen": [100], "requested_values_wen": [0]},
        {"offered_values_wen": [True], "requested_values_wen": [100]},
    ):
        response = client.post("/api/v1/economy/barter-compare", json=payload)
        assert response.status_code == 422



def test_random_character_roll_preview_uses_server_d100_and_never_commits(monkeypatch):
    import app.main as main

    generated = iter([99, 0, 24, 49, 74, 99, 59, *([0] * 11), 34, 79])
    monkeypatch.setattr(main.secrets, "randbelow", lambda upper: next(generated))
    response = client.post(
        "/api/v1/character/roll-preview/random",
        json={"weapon_type": "검"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["roll_source"] == "server_secure_random"
    assert payload["committed"] is False
    assert payload["preview_only"] is True
    assert payload["talent"]["roll"] == 100
    assert payload["talent"]["grade"] == "무학의 기재"
    assert {key: value["roll"] for key, value in payload["core_stats"].items()} == {
        "STR": 1, "AGI": 25, "STA": 50, "DUR": 75, "SENSE": 100,
    }
    assert payload["weapon_affinity"]["roll"] == 60
    assert len(payload["weapon_affinities"]) == 12
    assert payload["weapon_affinities"][0]["weapon_type"] == "검"
    assert payload["weapon_affinities"][0]["roll"] == 60
    assert payload["constitution_rarity"] == {
        "roll": 35, "rarity": "일반", "subtype": "평맥체",
        "attribute": "중성", "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
    }
    assert payload["yin_yang_tendency"] == {
        "roll": 80, "type": "편양", "rarity": "일반~희귀", "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
    }
    assert payload["unclassified_rolls"] == {}
    assert "constitution" not in payload["unresolved_creation_fields"]


def test_random_character_roll_preview_requires_weapon_type_and_rejects_extra_fields():
    missing = client.post("/api/v1/character/roll-preview/random", json={})
    extra = client.post(
        "/api/v1/character/roll-preview/random",
        json={"weapon_type": "검", "commit": True},
    )
    blank = client.post(
        "/api/v1/character/roll-preview/random",
        json={"weapon_type": "   "},
    )
    assert missing.status_code == 422
    assert extra.status_code == 422
    assert blank.status_code == 422



def test_character_preview_ui_exposes_server_roll_and_shared_result_renderer():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert script.status_code == 200
    assert 'id="campaign-create-card"' in page.text
    assert 'id="advance-world-time"' in page.text
    assert "window.localGameEngine.advanceTime(1, expectedWorldTick)" in script.text
    assert 'id="player-recovery-form"' in page.text
    assert 'runAction("recover"' in script.text
    assert 'id="campaign-create-form"' in page.text
    assert "window.localGameEngine.createDraft(" in script.text
    assert "window.localGameEngine.reroll(" in script.text
    assert "window.localGameEngine.confirm(" in script.text
    assert "캐릭터 생성 완료" in script.text
    assert "이 기기의 브라우저 저장소에 자동 저장" in page.text
    assert "서버 계정이나 클라우드 동기화는 사용하지 않습니다." in page.text
    assert 'id="random-character-roll"' in page.text
    assert 'id="character-roll-preview-form"' in page.text
    assert "const renderCharacterPreview" in script.text
    assert "renderCharacterPreview(payload.preview, true)" in script.text
    assert "renderCharacterPreview(result)" in script.text
    assert "window.localGameEngine.randomCharacterRollPreview(" in script.text
    assert "window.localGameEngine.previewCharacterRolls(payload)" in script.text


def test_character_preview_reports_resolved_initial_hp_and_mp():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 37, "DUR": 50, "SENSE": 50},
        },
    )
    assert response.status_code == 200
    hp = response.json()["hp_preview"]
    assert hp["sta_component"] == 74
    assert hp["final_max_hp"] == 174
    assert hp["final_max_mp"] == 90
    assert hp["initial_realm"] == "삼류"
    assert hp["initial_substage"] == "초입"
    assert hp["unresolved_components"] == []
    assert hp["preview_only"] is True


def test_character_preview_classifies_constitution_and_yin_yang_effects():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
            "constitution_roll": 1,
            "yin_yang_roll": 100,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["constitution_rarity"] == {
        "roll": 1, "rarity": "일반", "subtype": "평맥체",
        "attribute": "중성", "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
    }
    assert payload["yin_yang_tendency"] == {
        "roll": 100, "type": "음양동체", "rarity": "전설", "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
    }
    assert payload["unclassified_rolls"] == {}
    assert "constitution" not in payload["unresolved_creation_fields"]


def test_character_preview_rejects_invalid_constitution_and_yin_yang_rolls():
    base = {
        "talent_roll": 50,
        "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
    }
    for field, value in (("constitution_roll", 0), ("yin_yang_roll", 101), ("constitution_roll", True)):
        response = client.post("/api/v1/character/roll-preview", json={**base, field: value})
        assert response.status_code == 422



def test_character_preview_reports_resolution_status_without_promoting_raw_rolls():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 90,
            "core_stat_rolls": {"STR": 40, "AGI": 50, "STA": 60, "DUR": 70, "SENSE": 80},
            "weapon_type": "검",
            "weapon_affinity_roll": 75,
            "constitution_roll": 35,
            "yin_yang_roll": 80,
        },
    )
    assert response.status_code == 200
    status = response.json()["creation_field_status"]
    assert status["talent"]["status"] == "resolved"
    assert status["core_stats"]["status"] == "resolved"
    assert status["weapon_affinity"]["status"] == "resolved"
    assert status["constitution"]["status"] == "resolved"
    assert status["yin_yang"]["status"] == "resolved"
    assert status["realm_and_substage"]["status"] == "resolved"
    assert status["hp_and_mp"]["status"] == "resolved"
    assert status["meridians_and_dantian"]["status"] == "resolved"
    assert status["origin_and_starting_location"]["status"] == "unresolved"


def test_character_preview_marks_missing_weapon_affinity_and_unrolled_traits_unresolved():
    response = client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 50,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
        },
    )
    assert response.status_code == 200
    status = response.json()["creation_field_status"]
    assert status["weapon_affinity"]["status"] == "unresolved"
    assert status["constitution"]["status"] == "unresolved"
    assert status["yin_yang"]["status"] == "unresolved"



def test_public_api_does_not_expose_unbound_player_or_session_actions():
    paths = {route.path for route in app.routes}
    assert "/api/v1/player/view" in paths
    assert not any(path.startswith("/api/v1/session") for path in paths)

    mutating_routes = {
        (route.path, method)
        for route in app.routes
        for method in getattr(route, "methods", set())
        if method in {"POST", "PUT", "PATCH", "DELETE"}
    }
    assert mutating_routes == {
        ("/api/v1/campaign/initialize", "POST"),
        ("/api/v1/character-creation/draft", "POST"),
        ("/api/v1/character-creation/draft/reroll", "POST"),
        ("/api/v1/character-creation/confirm", "POST"),
        ("/api/v1/character-creation/draft", "POST"),
        ("/api/v1/character-creation/draft/reroll", "POST"),
        ("/api/v1/character-creation/confirm", "POST"),
        ("/api/v1/character-creation/draft", "POST"),
        ("/api/v1/character-creation/draft/reroll", "POST"),
        ("/api/v1/character-creation/confirm", "POST"),
        ("/api/v1/player/actions/advance-time", "POST"),
        ("/api/v1/player/actions/combat/start", "POST"),
        ("/api/v1/player/actions/combat/attack", "POST"),
        ("/api/v1/player/actions/combat/activate-defense", "POST"),
        ("/api/v1/player/actions/combat/activate-passive-defense", "POST"),
        ("/api/v1/player/actions/combat/npc-turn", "POST"),
        ("/api/v1/player/actions/combat/respond", "POST"),
        ("/api/v1/player/actions/combat/recover-status", "POST"),
        ("/api/v1/player/actions/train", "POST"),
        ("/api/v1/player/actions/opportunities/discover", "POST"),
        ("/api/v1/player/actions/opportunities/acquire", "POST"),
        ("/api/v1/player/actions/travel/start", "POST"),
        ("/api/v1/player/actions/travel/stop", "POST"),
        ("/api/v1/player/actions/recover", "POST"),
        ("/api/v1/player/actions/accept-quest", "POST"),
        ("/api/v1/player/actions/abandon-quest", "POST"),
        ("/api/v1/player/actions/complete-quest", "POST"),
        ("/api/v1/player/actions/claim-quest-item-reward", "POST"),
        ("/api/v1/player/actions/share-information", "POST"),
        ("/api/v1/player/actions/gift-currency", "POST"),
        ("/api/v1/player/actions/transfer-item", "POST"),
        ("/api/v1/player/actions/create-family", "POST"),
        ("/api/v1/player/actions/injuries/record-treatment-condition", "POST"),
        ("/api/v1/player/actions/injuries/use-treatment-item", "POST"),
        ("/api/v1/player/actions/injuries/begin-treatment", "POST"),
        ("/api/v1/player/actions/injuries/complete-treatment", "POST"),
        ("/api/v1/player/saves/{save_id}/restore", "POST"),
        ("/api/v1/player/saves/{save_id}/rollback", "POST"),
        ("/api/v1/economy/market-quote", "POST"),
        ("/api/v1/economy/barter-compare", "POST"),
        ("/api/v1/character/roll-preview", "POST"),
        ("/api/v1/character/roll-preview/random", "POST"),
        ("/api/v1/auth/logout", "POST"),
    }


def _configure_authenticated_campaign_client(monkeypatch, account_id="kakao:9001"):
    import app.main as main_module
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setattr(main_module, "_account_sessions", AccountSessionRegistry())
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie(account_id, kakao_auth.load_config()),
        path="/",
    )
    return client, main_module


def test_authenticated_campaign_creation_builds_player_and_starting_package_once(monkeypatch):
    import uuid

    client, main_module = _configure_authenticated_campaign_client(monkeypatch)
    response = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wudang_outer_disciple", "name": "검객", "age": 22, "gender": "남"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["created"] is True
    assert payload["persistence"] == "sqlite_autosave_unverified_restore_gated"
    assert payload["player"]["dashboard"]["character"]["name"] == "검객"
    assert payload["world_seed"]["npc_count"] == 10
    assert payload["world_seed"]["faction_count"] == 21
    assert main_module._account_sessions.save_count("kakao:9001") == 1
    assert payload["world_seed"]["quests"] == "preplaced_open_world_hooks"
    assert payload["world_seed"]["opportunities"] == "preplaced_hidden_opportunities_with_public_rumors"
    assert payload["world_seed"]["quest_count"] == 8
    assert payload["world_seed"]["opportunity_count"] == 16
    assert payload["world_seed"]["travel_route_count"] == len(TRAVEL_ROUTE_SEEDS) * 2

    session = main_module._account_sessions.get_or_create("kakao:9001")
    state = session.snapshot()
    ids = [
        state.player.character_id,
        state.player.martial_arts[0].martial_art_id,
        state.events[0].event_id,
        *(item.item_id for item in state.items),
    ]
    assert len(ids) == 5
    assert len(set(ids)) == 5
    assert all(uuid.UUID(value).version == 4 for value in ids)
    assert state.player.realm == "삼류"
    assert state.player.realm_stage == "초입"
    assert state.player.mp == 90
    assert len(state.items) == 2

    repeated = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wudang_outer_disciple", "name": "다른 이름", "age": 22, "gender": "남"},
    )
    assert repeated.status_code == 409
    assert session.snapshot().player.name == "검객"


def test_authenticated_player_can_advance_canonical_world_time_once_per_fresh_tick(monkeypatch):
    client, main_module = _configure_authenticated_campaign_client(monkeypatch, "kakao:9010")
    create = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wandering_martial_artist", "name": "행객", "age": 24, "gender": "남"},
    )
    assert create.status_code == 200

    advanced = client.post(
        "/api/v1/player/actions/advance-time",
        json={"elapsed_shijin": 1, "expected_world_tick": 0},
    )
    assert advanced.status_code == 200
    payload = advanced.json()
    assert payload["advanced"] is True
    assert payload["elapsed_shijin"] == 1
    assert payload["persistence"] == "sqlite_autosave_unverified_restore_gated"
    assert payload["player"]["dashboard"]["world_clock"]["tick"] == 1
    assert main_module._account_sessions.get_or_create("kakao:9010").snapshot().world_tick_shijin == 1
    assert main_module._account_sessions.save_count("kakao:9010") == 2

    stale = client.post(
        "/api/v1/player/actions/advance-time",
        json={"elapsed_shijin": 1, "expected_world_tick": 0},
    )
    assert stale.status_code == 409
    assert main_module._account_sessions.get_or_create("kakao:9010").snapshot().world_tick_shijin == 1



def test_authenticated_player_recovery_is_atomic_and_uses_server_session_state(monkeypatch):
    client, main_module = _configure_authenticated_campaign_client(monkeypatch, "kakao:9012")
    create = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wandering_martial_artist", "name": "휴식객", "age": 24, "gender": "남"},
    )
    assert create.status_code == 200
    session = main_module._account_sessions.get_or_create("kakao:9012")
    session.apply(
        lambda state: state.model_copy(update={
            "player": state.player.model_copy(update={"hp": 10, "mp": 10})
        }),
        expected_world_tick=0,
    )
    before = session.snapshot().player
    response = client.post(
        "/api/v1/player/actions/recover",
        json={"activity": "rest", "elapsed_shijin": 2, "expected_world_tick": 0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["recovered"] is True
    assert payload["activity"] == "rest"
    assert payload["elapsed_shijin"] == 2
    assert payload["player"]["dashboard"]["world_clock"]["tick"] == 2
    after = session.snapshot().player
    assert after.hp == min(before.max_hp, 10 + max(1, int(before.max_hp * 0.02)) * 2)
    assert after.mp == min(before.max_mp, 10 + int(before.max_mp * 0.05) * 2)
    assert main_module._account_sessions.save_count("kakao:9012") == 3

    stale = client.post(
        "/api/v1/player/actions/recover",
        json={"activity": "sleep", "elapsed_shijin": 1, "expected_world_tick": 0},
    )
    assert stale.status_code == 409
    assert session.snapshot().world_tick_shijin == 2
    assert main_module._account_sessions.save_count("kakao:9012") == 3


def test_player_recovery_api_requires_authentication_player_and_valid_activity(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    unauthenticated = TestClient(app)
    payload = {"activity": "rest", "elapsed_shijin": 1, "expected_world_tick": 0}
    assert unauthenticated.post("/api/v1/player/actions/recover", json=payload).status_code == 401

    client, _ = _configure_authenticated_campaign_client(monkeypatch, "kakao:9013")
    assert client.post("/api/v1/player/actions/recover", json=payload).status_code == 409
    invalid = client.post(
        "/api/v1/player/actions/recover",
        json={**payload, "activity": "full_heal"},
    )
    assert invalid.status_code == 422
    extra = client.post(
        "/api/v1/player/actions/recover",
        json={**payload, "restore_all": True},
    )
    assert extra.status_code == 422


def test_world_time_action_requires_authentication_and_an_existing_player(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    unauthenticated = TestClient(app)
    payload = {"elapsed_shijin": 1, "expected_world_tick": 0}
    assert unauthenticated.post("/api/v1/player/actions/advance-time", json=payload).status_code == 401

    client, _ = _configure_authenticated_campaign_client(monkeypatch, "kakao:9011")
    empty = client.post("/api/v1/player/actions/advance-time", json=payload)
    assert empty.status_code == 409


def test_campaign_creation_requires_authentication_and_approved_background(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    client = TestClient(app)
    payload = {"background_id": "wudang_outer_disciple", "name": "검객", "age": 22, "gender": "남"}
    assert client.post("/api/v1/campaign/initialize", json=payload).status_code == 401

    authenticated, main_module = _configure_authenticated_campaign_client(monkeypatch, "kakao:9002")
    invalid = authenticated.post(
        "/api/v1/campaign/initialize",
        json={**payload, "background_id": "unapproved-faction"},
    )
    assert invalid.status_code == 422
    assert main_module._account_sessions.get_or_create("kakao:9002").snapshot().player is None



def test_player_travel_panel_exposes_destination_and_stop_controls():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert 'id="player-travel-controls"' in page.text
    assert 'id="player-travel-form"' in page.text
    assert 'id="player-travel-stop"' in page.text
    assert "runAction(action, {" in script.text
    assert 'name="opportunity_action" value="acquire"' in page.text
    assert 'submitPlayerTravel("travel_start"' in script.text
    assert 'submitPlayerTravel("travel_stop"' in script.text
    assert "expected_world_tick" in script.text
    assert "destination_location_id" in script.text



def test_authenticated_player_travel_api_starts_and_stops_server_selected_route(monkeypatch):
    from decimal import Decimal
    from app.domain.models import CharacterRecord, GameState
    from app.domain.npc_models import TravelRouteRecord, TravelSegmentRecord
    from app.services.session import GameSession
    import app.main as main_module

    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입", hp=100, max_hp=100,
        mp=90, max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="origin",
    )
    route = TravelRouteRecord(
        route_id="origin-destination", origin_location_id="origin",
        destination_location_id="destination",
        segments=[TravelSegmentRecord(
            origin_location_id="origin", destination_location_id="destination",
            distance_li=Decimal("20"), travel_time_shijin=2, travel_mode="육로",
        )],
    )
    session = GameSession(GameState(player=player, travel_routes=[route]))
    monkeypatch.setattr(main_module, "get_authenticated_game_session", lambda request: session)
    client = TestClient(main_module.app)

    forged = client.post("/api/v1/player/actions/travel/start", json={
        "destination_location_id": "destination", "expected_world_tick": 0,
        "travel_time_shijin": 1,
    })
    assert forged.status_code == 422
    started = client.post("/api/v1/player/actions/travel/start", json={
        "destination_location_id": "destination", "expected_world_tick": 0,
    })
    assert started.status_code == 200
    assert started.json()["player"]["player_travel"][0]["status"] == "이동중"
    duplicate = client.post("/api/v1/player/actions/travel/start", json={
        "destination_location_id": "destination", "expected_world_tick": 0,
    })
    assert duplicate.status_code == 409
    stopped = client.post("/api/v1/player/actions/travel/stop", json={
        "expected_world_tick": 0,
    })
    assert stopped.status_code == 200
    assert stopped.json()["player"]["player_travel"][0]["status"] == "중단"



def test_player_opportunity_discovery_api_requires_server_side_location_and_rejects_forgery(monkeypatch):
    from app.domain.models import CharacterRecord, GameState
    from app.domain.npc_models import OpportunityRecord
    from app.services.session import GameSession
    import app.main as main_module

    player = CharacterRecord(
        character_id="player", name="주인공", talent="수재",
        realm="삼류", realm_stage="초입", hp=100, max_hp=100,
        mp=90, max_mp=90,
        core_stats={"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        location="here",
    )
    opportunity = OpportunityRecord(
        opportunity_id="hidden-cache", location_id="here",
        available_from_shijin=0, expires_at_shijin=10,
        precondition_key="opportunity_open",
    )
    session = GameSession(GameState(player=player, opportunities=[opportunity]))
    monkeypatch.setattr(main_module, "get_authenticated_game_session", lambda request: session)
    client = TestClient(main_module.app)

    forged = client.post("/api/v1/player/actions/opportunities/discover", json={
        "opportunity_id": "hidden-cache", "expected_world_tick": 0,
        "source": "현장", "reward_id": "forged",
    })
    assert forged.status_code == 422
    response = client.post("/api/v1/player/actions/opportunities/discover", json={
        "opportunity_id": "hidden-cache", "expected_world_tick": 0,
    })
    assert response.status_code == 200
    assert response.json()["discovered"] is True
    assert response.json()["player"]["opportunity_journal"][0]["knowledge_status"] == "발견"
    acquired = client.post("/api/v1/player/actions/opportunities/acquire", json={
        "opportunity_id": "hidden-cache", "expected_world_tick": 0,
    })
    assert acquired.status_code == 200
    assert acquired.json()["acquired"] is True
    assert acquired.json()["player"]["opportunity_journal"][0]["knowledge_status"] == "획득"



def test_authenticated_character_creation_draft_reroll_and_confirm_api(monkeypatch):
    import app.services.player_character_creation_actions as actions_module

    client, _main_module = _configure_authenticated_campaign_client(monkeypatch)
    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: 49)
    forged = client.post("/api/v1/character-creation/draft", json={
        "background_id": "wudang_outer_disciple", "name": "검객",
        "age": 22, "gender": "남", "talent_roll": 100,
    })
    assert forged.status_code == 422

    created = client.post("/api/v1/character-creation/draft", json={
        "background_id": "wudang_outer_disciple", "name": "검객",
        "age": 22, "gender": "남",
    })
    assert created.status_code == 200
    assert created.json()["draft"]["rolls"]["talent_roll"] == 50
    assert created.json()["preview"]["preview_only"] is True
    assert created.json()["preview"]["background"]["starting_location"] == "무당산 일대"
    assert created.json()["preview"]["hp_preview"]["final_max_mp"] == 90
    loaded = client.get("/api/v1/character-creation/draft")
    assert loaded.status_code == 200
    assert loaded.json()["draft"]["draft_id"] == created.json()["draft"]["draft_id"]
    legacy_bypass = client.post("/api/v1/campaign/initialize", json={
        "background_id": "wudang_outer_disciple", "name": "다른 이름",
        "age": 21, "gender": "남",
    })
    assert legacy_bypass.status_code == 409

    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: 0)
    rerolled = client.post("/api/v1/character-creation/draft/reroll", json={
        "field": "talent_roll", "expected_world_tick": 0,
    })
    assert rerolled.status_code == 200
    assert rerolled.json()["draft"]["rolls"]["talent_roll"] == 1
    confirmed = client.post("/api/v1/character-creation/confirm", json={
        "expected_world_tick": 0,
    })
    assert confirmed.status_code == 200
    assert confirmed.json()["created"] is True
    assert confirmed.json()["player"]["dashboard"]["character"]["name"] == "검객"
    assert client.get("/api/v1/character-creation/draft").status_code == 409


def test_authenticated_character_creation_draft_reroll_and_confirm_api(monkeypatch):
    import app.services.player_character_creation_actions as actions_module

    client, _main_module = _configure_authenticated_campaign_client(monkeypatch)
    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: 49)
    forged = client.post("/api/v1/character-creation/draft", json={
        "background_id": "wudang_outer_disciple", "name": "검객",
        "age": 22, "gender": "남", "talent_roll": 100,
    })
    assert forged.status_code == 422

    created = client.post("/api/v1/character-creation/draft", json={
        "background_id": "wudang_outer_disciple", "name": "검객",
        "age": 22, "gender": "남",
    })
    assert created.status_code == 200
    assert created.json()["draft"]["rolls"]["talent_roll"] == 50
    assert created.json()["preview"]["preview_only"] is True
    loaded = client.get("/api/v1/character-creation/draft")
    assert loaded.status_code == 200
    assert loaded.json()["draft"]["draft_id"] == created.json()["draft"]["draft_id"]

    monkeypatch.setattr(actions_module.secrets, "randbelow", lambda upper: 0)
    rerolled = client.post("/api/v1/character-creation/draft/reroll", json={
        "field": "talent_roll", "expected_world_tick": 0,
    })
    assert rerolled.status_code == 200
    assert rerolled.json()["draft"]["rolls"]["talent_roll"] == 1
    confirmed = client.post("/api/v1/character-creation/confirm", json={
        "expected_world_tick": 0,
    })
    assert confirmed.status_code == 200
    assert confirmed.json()["created"] is True
    assert confirmed.json()["player"]["dashboard"]["character"]["name"] == "검객"
    assert client.get("/api/v1/character-creation/draft").status_code == 409



def test_authenticated_player_claims_every_canonical_completed_quest_item_reward_pool(monkeypatch):
    from app.domain.models import GameState, RewardDefinitionRecord

    client, main_module = _configure_authenticated_campaign_client(monkeypatch)
    created = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wudang_outer_disciple", "name": "검객", "age": 22, "gender": "남"},
    )
    assert created.status_code == 200
    session = main_module._account_sessions.get_or_create("kakao:9001")
    quest_id = session.snapshot().quests[0].quest_id
    reward_id = session.snapshot().quests[0].rewards["item_reward_definition_ids"][0]
    reward_name = next(
        item.name for item in session.snapshot().reward_definitions
        if item.reward_definition_id == reward_id
    )
    reward_quantity = next(
        item.quantity for item in session.snapshot().reward_definitions
        if item.reward_definition_id == reward_id
    )

    accepted = client.post(
        "/api/v1/player/actions/accept-quest",
        json={"quest_id": quest_id, "expected_world_tick": 0},
    )
    assert accepted.status_code == 200

    def adjudicate_completed_quest(state):
        quest_rows = [
            {**quest.model_dump(), "status": "완료"}
            if quest.quest_id == quest_id else quest.model_dump()
            for quest in state.quests
        ]
        participation_rows = [
            {
                **participation.model_dump(),
                "status": "완료",
                "contribution": {"investigation": 100},
            }
            if participation.quest_id == quest_id
            and participation.character_id == state.player.character_id
            else participation.model_dump()
            for participation in state.quest_participations
        ]
        return GameState.model_validate({
            **state.model_dump(),
            "player": {**state.player.model_dump(), "location": "양주"},
            "quests": quest_rows,
            "quest_participations": participation_rows,
        })

    def add_second_reward_pool(state):
        quest = next(item for item in state.quests if item.quest_id == quest_id)
        rewards = dict(quest.rewards)
        rewards["item_reward_definition_ids"] = [reward_id, "api-reward-pill"]
        return GameState.model_validate({
            **state.model_dump(),
            "quests": [
                quest.model_copy(update={"rewards": rewards}).model_dump()
                if quest.quest_id == quest_id else quest.model_dump()
                for quest in state.quests
            ],
            "reward_definitions": [
                *state.reward_definitions,
                RewardDefinitionRecord(
                    reward_definition_id="api-reward-pill",
                    category="영약",
                    name="청심환",
                    quantity=2,
                    weight="0.05",
                ).model_dump(),
            ],
        })

    session.apply(add_second_reward_pool, expected_world_tick=0)
    session.apply(adjudicate_completed_quest, expected_world_tick=0)
    response = client.post(
        "/api/v1/player/actions/claim-quest-item-reward",
        json={"quest_id": quest_id, "expected_world_tick": 0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["claimed"] is True
    assert len(payload["claims"]) == 2
    assert len(payload["items"]) == 2
    assert payload["claim"] is None
    assert payload["item"] is None
    assert {claim["reward_definition_id"] for claim in payload["claims"]} == {
        reward_id, "api-reward-pill",
    }
    assert {item["name"]: item["quantity"] for item in payload["items"]} == {
        reward_name: reward_quantity,
        "청심환": 2,
    }
    assert all(item["owner_id"] == session.snapshot().player.character_id for item in payload["items"])
    assert all(item["holder_id"] == session.snapshot().player.character_id for item in payload["items"])
    assert all(item["current_location"] == "양주" for item in payload["items"])
    assert all(item["source"]["quest_id"] == quest_id for item in payload["items"])
    assert len(session.snapshot().quest_item_reward_claims) == 2

    duplicate = client.post(
        "/api/v1/player/actions/claim-quest-item-reward",
        json={"quest_id": quest_id, "expected_world_tick": 0},
    )
    assert duplicate.status_code == 422

    forged = client.post(
        "/api/v1/player/actions/claim-quest-item-reward",
        json={
            "quest_id": quest_id,
            "expected_world_tick": 0,
            "total_quantity": 999999,
            "item_id": "client-forged-item",
        },
    )
    assert forged.status_code == 422
    assert len(session.snapshot().items) == 4


def test_quest_item_reward_claim_requires_current_world_tick_and_completed_quest(monkeypatch):
    client, main_module = _configure_authenticated_campaign_client(monkeypatch)
    created = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wudang_outer_disciple", "name": "검객", "age": 22, "gender": "남"},
    )
    assert created.status_code == 200
    session = main_module._account_sessions.get_or_create("kakao:9001")
    quest_id = session.snapshot().quests[0].quest_id

    not_completed = client.post(
        "/api/v1/player/actions/claim-quest-item-reward",
        json={"quest_id": quest_id, "expected_world_tick": 0},
    )
    assert not_completed.status_code == 422
    assert session.snapshot().quest_item_reward_claims == []

    stale = client.post(
        "/api/v1/player/actions/claim-quest-item-reward",
        json={"quest_id": quest_id, "expected_world_tick": 1},
    )
    assert stale.status_code == 409
    assert session.snapshot().quest_item_reward_claims == []


def test_quest_item_reward_claim_ui_is_connected_and_does_not_accept_reward_values():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert 'id="quest-claim-form"' in page.text
    assert "정본 물품 보상 수령" in page.text
    assert 'runAction("claim_quest_item_reward"' in script.text
    assert "expected_world_tick: playerReadModel.dashboard.world_clock.tick" in script.text


def test_authenticated_player_completes_quest_only_from_actor_scoped_evidence(monkeypatch):
    from app.domain.calendar import format_world_datetime
    from app.domain.models import EventRecord, GameState, QuestRecord
    from app.services.player_quest_actions import PlayerQuestActions

    client, main_module = _configure_authenticated_campaign_client(monkeypatch, "kakao:9099001")
    created = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wandering_martial_artist", "name": "증거 검객", "age": 22, "gender": "남"},
    )
    assert created.status_code == 200
    session = main_module._account_sessions.get_or_create("kakao:9099001")
    quest = QuestRecord(
        quest_id="api-evidence-quest",
        acceptance_mode="협력",
        status="모집중",
        objective={"evidence_requirements": [{
            "event_type": "기연 발견",
            "related_entity_id": "api-opportunity",
            "minimum_count": 1,
            "result_equals": "발견",
        }]},
    )
    session.apply(lambda state: GameState.model_validate({
        **state.model_dump(),
        "quests": [*state.quests, quest],
    }), expected_world_tick=0)
    PlayerQuestActions(session).accept("api-evidence-quest", expected_world_tick=0)
    player_id = session.snapshot().player.character_id
    evidence = EventRecord(
        event_id="api-player-quest-evidence",
        occurred_at=format_world_datetime(0),
        related_entities=[player_id, "api-opportunity"],
        event_type="기연 발견",
        result="발견",
        quest_id="api-evidence-quest",
        actor_id=player_id,
    )
    session.apply(lambda state: GameState.model_validate({
        **state.model_dump(),
        "events": [*state.events, evidence],
    }), expected_world_tick=0)

    response = client.post(
        "/api/v1/player/actions/complete-quest",
        json={"quest_id": "api-evidence-quest", "expected_world_tick": 0},
    )
    assert response.status_code == 200
    assert response.json()["completed"] is True
    assert response.json()["participant_status"] == "완료"
    assert response.json()["quest_status"] == "완료"



def test_authenticated_save_restore_and_rollback_endpoints_use_server_validation_config(monkeypatch):
    from app.domain.models import GameState, SaveRecord
    from app.domain.calendar import format_world_datetime
    from app.services.account_runtime import AccountSessionRegistry

    client, main_module = _configure_authenticated_campaign_client(monkeypatch)
    account = "kakao:9001"
    registry = AccountSessionRegistry(
        expected_rules_hash="sha256:active-canonical-rules",
        expected_validator_version="validator-1",
    )
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(world_state={"checkpoint": "verified"})
    record = SaveRecord(
        save_id="verified-api-save",
        save_version=1,
        created_at="2026-12-12T00:00:00Z",
        in_game_datetime=format_world_datetime(state.world_tick_shijin),
        rule_version="1.1",
        world_version="2.0",
        rules_hash="sha256:active-canonical-rules",
        validator_version="validator-1",
        validation_execution_id="api-validation-1",
        last_validated_at="2026-12-12T00:00:00Z",
        validation_result="검증 통과",
        state=state,
    )
    registry._store.save(account, record)

    listing = client.get("/api/v1/player/saves")
    assert listing.status_code == 200
    assert listing.json()["activation_available"] is True
    assert listing.json()["saves"][0]["validation_result"] == "검증 통과"

    restored = client.post(f"/api/v1/player/saves/{record.save_id}/restore", json={})
    assert restored.status_code == 200
    assert restored.json()["restored"] is True
    assert restored.json()["world_tick_shijin"] == 0

    session = registry.get_or_create(account)
    session.apply(lambda current: current.model_copy(update={"world_state": {"checkpoint": "newer"}}))
    rolled_back = client.post(f"/api/v1/player/saves/{record.save_id}/rollback", json={})
    assert rolled_back.status_code == 200
    assert rolled_back.json()["rolled_back"] is True
    assert rolled_back.json()["rollback_ledger_appended"] is True
    assert session.snapshot().world_state == {"checkpoint": "verified"}


def test_authenticated_save_restore_endpoint_stays_blocked_without_active_rules_hash(monkeypatch):
    from app.services.account_runtime import AccountSessionRegistry

    client, main_module = _configure_authenticated_campaign_client(monkeypatch)
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    response = client.post("/api/v1/player/saves/any-save/restore", json={})
    assert response.status_code == 503
    assert "rules hash" in response.json()["detail"]


def test_runtime_readiness_recognizes_container_sidecar_supervisor_without_claiming_beta_ready(monkeypatch):
    monkeypatch.setenv("WUXIA_SAVE_VALIDATOR_SCHEDULER_ENABLED", "true")
    response = client.get("/api/v1/runtime/readiness")
    assert response.status_code == 200
    payload = response.json()
    assert "save_validator_sidecar_execution_schedule" not in payload["blockers"]
    assert "unverified_save_restart_gate" not in payload["blockers"]
    assert "free_deployment_persistent_storage" in payload["blockers"]
    assert payload["playable_beta"] is False


def test_runtime_readiness_reports_pending_unverified_account_snapshots(monkeypatch):
    import app.main as main_module

    monkeypatch.setenv("WUXIA_SAVE_VALIDATOR_SCHEDULER_ENABLED", "true")
    monkeypatch.setattr(main_module._account_sessions, "pending_validation_count", lambda: 2)
    response = client.get("/api/v1/runtime/readiness")
    assert response.status_code == 200
    payload = response.json()
    assert "unverified_save_restart_gate" in payload["blockers"]
    assert "2개 계정" in payload["blocker_messages"]["unverified_save_restart_gate"]
    assert "save_validator_sidecar_execution_schedule" not in payload["blockers"]

def test_authenticated_meditation_api_applies_selected_method_profile(monkeypatch):
    client, main_module = _configure_authenticated_campaign_client(monkeypatch, "kakao:9024")
    create = client.post(
        "/api/v1/campaign/initialize",
        json={"background_id": "wandering_martial_artist", "name": "좌공객", "age": 24, "gender": "남"},
    )
    assert create.status_code == 200
    session = main_module._account_sessions.get_or_create("kakao:9024")
    method = MartialArtRecord(
        martial_art_id="taixu-heart", name="태허심법", category="심법",
        meditation_max_mp_override=120, meditation_recovery_per_shijin=15,
    )
    session.apply(
        lambda state: state.model_copy(update={
            "player": state.player.model_copy(update={
                "mp": 0,
                "max_mp": 90,
                "meridians_dantian": {"meridian_capacity": 10, "dantian_capacity": 10},
                "martial_arts": [method],
            })
        }),
        expected_world_tick=0,
    )
    response = client.post(
        "/api/v1/player/actions/recover",
        json={
            "activity": "meditation",
            "elapsed_shijin": 2,
            "meditation_method_id": "taixu-heart",
            "expected_world_tick": 0,
        },
    )
    assert response.status_code == 200
    assert response.json()["recovered"] is True
    character = session.snapshot().player
    assert character.max_mp == 120
    assert character.mp == 30
    assert character.meridians_dantian["active_meditation_method_id"] == "taixu-heart"
