from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_ui_route_serves_the_29_panel_shell():
    response = client.get("/ui")
    assert response.status_code == 200
    assert "무협 RPG 베타" in response.text
    assert 'id="panel-navigation"' in response.text


def test_ui_static_assets_are_served():
    script = client.get("/static/app.js")
    stylesheet = client.get("/static/styles.css")
    assert script.status_code == 200
    assert stylesheet.status_code == 200
    assert script.text.count('["') >= 29
    assert "panel-link" in script.text


def test_ui_shell_exposes_keyboard_navigation_and_live_panel_title():
    response = client.get("/ui")
    assert 'class="skip-link" href="#main-content"' in response.text
    assert 'aria-label="29개 게임 패널"' in response.text
    assert 'id="panel-title" aria-live="polite"' in response.text
    stylesheet = client.get("/static/styles.css")
    assert ".skip-link:focus" in stylesheet.text
    assert ":focus-visible" in stylesheet.text


def test_character_roll_preview_form_is_connected_to_read_only_api():
    response = client.get("/ui")
    assert response.status_code == 200
    assert 'id="character-roll-preview-form"' in response.text
    assert 'name="talent_roll"' in response.text
    assert 'name="weapon_affinity_roll"' in response.text
    script = client.get("/static/app.js")
    assert "window.localGameEngine.previewCharacterRolls(payload)" in script.text
    assert "preview_only" in client.post(
        "/api/v1/character/roll-preview",
        json={
            "talent_roll": 100,
            "core_stat_rolls": {"STR": 50, "AGI": 50, "STA": 50, "DUR": 50, "SENSE": 50},
            "weapon_type": "검",
            "weapon_affinity_roll": 100,
        },
    ).json()


def test_market_panel_shows_reference_quote_form_and_uses_quote_api():
    response = client.get("/ui")
    assert 'id="market-quote-tool"' in response.text
    assert 'id="market-quote-form"' in response.text
    script = client.get("/static/app.js").text
    assert 'marketTool.hidden = index !== 18' in script
    assert "window.localGameEngine.marketQuote(payload)" in script


def test_market_panel_exposes_barter_value_comparison():
    response = client.get("/ui")
    assert 'id="barter-compare-form"' in response.text
    assert 'name="offered_values"' in response.text
    script = client.get("/static/app.js").text
    assert "window.localGameEngine.barterCompare(" in script


def test_ui_connects_kakao_account_and_authenticated_player_read_model():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="kakao-login"' in page.text
    assert 'id="kakao-logout"' in page.text
    assert 'id="account-status"' in page.text
    assert 'id="player-data-panel"' in page.text
    assert "window.localEngineReady" in script.text
    assert "window.localGameEngine.readPlayerView()" in script.text
    assert "renderPlayerPanel" in script.text
    assert "playerReadModel = await window.localGameEngine.readPlayerView()" in script.text

def test_player_dashboard_uses_korean_wuxia_labels_not_developer_abbreviations():
    script = client.get("/static/app.js").text
    assert 'make("span", "game-scene-kicker", "강호의 세계")' in script
    assert 'statLabels = { STR:"근력", AGI:"민첩", STA:"체력", DUR:"내구", SENSE:"감각" }' in script
    assert "THE WORLD OF WUXIA" not in script

def test_inventory_images_prefer_licensed_wuxia_manhua_weapon_illustrations():
    script = client.get("/static/app.js").text
    assert '"Chinese wuxia manhua hand drawn staff weapon prop single object white background"' in script
    assert "license:\"cc0,by,by-sa,pdm\"" in script
    assert 'license_type:"commercial"' in script
    assert "photorealistic|3d|render" in script
    assert "scorer(candidates[0]) < minimumScore" in script
    assert 'Math.max(Number(info.width||0),Number(info.height||0))>=600' in script
    assert 'Math.max(Number(item.width||0),Number(item.height||0))>=600' in script
    assert "Do not substitute a decorative placeholder or an unrelated object image." in script


def test_game_art_search_uses_approved_wuxia_webtoon_directions():
    script = client.get("/static/app.js").text
    assert "Chinese wuxia webtoon elegant adult woman portrait refined purple blue hanfu" in script
    assert "Chinese wuxia webtoon calm mature adult male portrait refined blue white teal hanfu" in script
    assert "Chinese wuxia manhua elderly martial arts master portrait" in script
    assert "lively ancient village street wooden shops market illustration" in script
    assert "Chinese martial arts manual hand drawn illustrated sequence diagram" in script
    assert "license_type:\"commercial\"" in script
    assert "CC BY-NC" not in script
    assert "CC BY-ND" not in script
    assert "wuxia-rpg-item-image-v8:" in script
    assert "itemImageCache.delete(key)" in script
    assert "wuxia-rpg-character-image-v6:" in script
    assert "characterImageCache.delete(key)" in script
    assert "wuxia-rpg-context-image-v8:" in script
    assert "sceneImageCache.delete(cacheKey)" in script
    assert "location?.place || location?.location_id" in script
    assert "location?.location_name || location?.place || \"unknown-location\"" in script


def test_ui_exposes_server_loaded_starting_background_selector():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="starting-background"' in page.text
    assert 'id="starting-background-details"' in page.text
    assert "initialized.starting_backgrounds" in script.text
    assert "renderStartingBackground" in script.text
    assert "starting_backgrounds" in script.text



def test_character_setup_supports_preset_and_direct_draft_modes():
    page = client.get("/ui")
    script = client.get("/static/character-setup.js")
    assert page.status_code == 200
    assert 'src="/static/character-setup.js"' in page.text
    assert script.status_code == 200
    assert "빠른 선택 · 프리셋" in script.text
    assert "직접 설정" in script.text
    for field in ("origin", "occupation", "faction", "region", "location"):
        assert f'name="{field}"' in script.text
    assert "정합성 확인 대기" in script.text
    assert "캐릭터 생성 및 캠페인 변경 없음" in script.text



def test_family_history_and_creation_are_attached_to_the_general_chronicle_panel():
    script = client.get("/static/app.js")
    assert "familyCreateControls.hidden = index !== 27" in script.text
    assert "family_history: playerReadModel.family_history || []" in script.text
    assert "플레이어 관련 사건 및 가족·가문 기록" in script.text


def test_player_console_has_manual_refresh_and_canonical_time_actions():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="refresh-player-view"' in page.text
    assert 'id="advance-world-time"' in page.text
    assert "window.localGameEngine.readPlayerView()" in script.text
    assert "window.localGameEngine.advanceTime(1, expectedWorldTick)" in script.text
    assert "플레이 상태를 새로 불러왔습니다." in script.text


def test_additional_codex_and_personal_schedule_panels_use_safe_existing_read_models():
    script = client.get("/static/app.js").text
    assert '4: ["inventory"' in script
    assert '7: ["character_sheet.martial_arts"' in script
    assert '8: ["inventory"' in script
    assert '9: ["travel_destinations"' in script
    assert '15: ["messages"' in script
    assert '21: ["player_schedule"' in script
    assert '24: ["opportunity_journal"' in script
    assert "장비 슬롯/장착 상태는 별도 정본 필드가 없어 추정하지 않습니다." in script
    assert "NPC의 비공개 일정이나 내부 목표는 노출하지 않습니다." in script


def test_player_panel_data_uses_only_matching_canonical_panels():
    script = client.get("/static/app.js").text
    assert '25: ["opportunity_journal"' in script
    assert '27: ["chronicle"' in script
    assert "informationShareControls.hidden = index !== 26" in script
    assert "familyCreateControls.hidden = index !== 27" in script
    assert '14: ["chronicle"' not in script


def test_family_history_is_not_misplaced_in_time_and_schedule_panel():
    script = client.get("/static/app.js").text
    assert '21: ["family_history"' not in script
    assert "family_history: playerReadModel.family_history || []" in script
    assert '1: ["character_sheet.growth", "능력치·경험치·통찰"]' in script
    assert "cultivation: playerReadModel.character_sheet.cultivation" in script

def test_known_information_is_displayed_in_the_canonical_correspondence_panel():
    script = client.get("/static/app.js").text
    assert '26: ["known_information", "플레이어가 확인한 정보와 전달 가능한 정보"]' in script
    assert "informationShareControls.hidden = index !== 26" in script
    assert "populateInformationShareOptions()" in script

def test_save_panel_lists_metadata_and_offers_only_verified_restore_or_rollback():
    page = client.get("/ui")
    script = client.get("/static/app.js").text
    assert page.status_code == 200
    assert '16: ["save_records", "이 기기의 로컬 저장본과 검증 상태"]' in script
    assert "window.localGameEngine.exportSave()" in script
    assert "window.localGameEngine.importSave(await file.text())" in script
    assert "세이브 파일 가져오기" in script
    assert 'accept = "application/json,.json"' in script
    assert "외부 검증 상태: 미검증" in script
    assert "체크섬은 손상 여부 확인용입니다." in script
    assert "다른 기기에서 가져올 수 있습니다." in script
    assert "localGameEngine.importSave" in script

def test_help_panel_opens_existing_combat_growth_martial_arts_and_map_panels():
    page = client.get("/ui")
    script = client.get("/static/app.js").text
    assert page.status_code == 200
    assert 'id="help-panel-controls"' in page.text
    assert 'id="help-panel-links"' in page.text
    assert '["전투 기록", 11]' in script
    assert '["상세 능력치", 1]' in script
    assert '["수련·성장", 17]' in script
    assert '["무공", 3]' in script
    assert '["지도·이동", 19]' in script
    assert 'if (playerReadModel || index === 16 || index === 28)' in script
    assert 'target.click()' in script
    assert "else playerDataPanel.hidden = true" in script

def test_quest_panel_composes_public_board_and_player_participation_journal():
    script = client.get("/static/app.js").text
    assert '13: ["quest_board", "공개 의뢰와 플레이어의 참여 기록"]' in script
    assert "available_quests: value" in script
    assert "participation_journal: playerReadModel.quest_journal || []" in script
    assert "보상 템플릿과 NPC의 비공개 단서는 표시하지 않습니다." in script

def test_world_status_panel_uses_public_world_context_only():
    script = client.get("/static/app.js").text
    assert '14: ["public_rumors", "세계에 공개된 소문과 정보"]' in script
    assert "world_clock: playerReadModel.dashboard.world_clock" in script
    assert "player_location: playerReadModel.character_sheet.identity.location" in script
    assert "public_factions: playerReadModel.faction_codex || []" in script
    assert "public_npc_profiles: playerReadModel.character_codex || []" in script
    assert "public_rumors: value" in script
    assert "NPC 비공개 이동과 세력 내부 동향은 노출하지 않습니다." in script



def test_combat_panel_exposes_server_authoritative_actions_and_pending_response_controls():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "app" / "static" / "index.html").read_text()
    script = (Path(__file__).parents[1] / "app" / "static" / "app.js").read_text()
    for control_id in (
        "combat-controls", "combat-start-form", "combat-attack-form",
        "combat-defense-form", "combat-npc-turn-form", "combat-response-form",
    ):
        assert f'id="{control_id}"' in html
    for local_action in (
        'wireCombatForm("combat-start-form", "combat_start"',
        'wireCombatForm("combat-attack-form", "combat_attack"',
        'wireCombatForm("combat-defense-form", "combat_activate_defense"',
        'wireCombatForm("combat-npc-turn-form", "combat_npc_turn"',
        'wireCombatForm("combat-response-form", "combat_respond"',
    ):
        assert local_action in script
    assert 'value="evade"' in html
    assert 'value="stand"' in html



def test_training_panel_exposes_target_and_duration_but_not_client_xp():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "app" / "static" / "index.html").read_text()
    script = (Path(__file__).parents[1] / "app" / "static" / "app.js").read_text()
    assert 'id="training-controls"' in html
    assert 'id="training-form"' in html
    assert 'name="elapsed_shijin"' in html
    assert 'runAction("train"' in script
    assert "gained_xp" not in html

def test_character_creation_ui_exposes_saved_draft_reroll_and_confirm_controls():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert 'id="character-draft-controls"' in page.text
    assert 'id="character-reroll-field"' in page.text
    assert 'id="character-reroll-button"' in page.text
    assert 'id="character-confirm-button"' in page.text
    assert "window.localGameEngine.reroll(" in script.text
    assert "window.localGameEngine.confirm(" in script.text


def test_character_draft_ui_restores_saved_form_and_exposes_server_rerolls():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert "로컬 주사위로 생성 초안 저장" in page.text
    assert "선택 항목 재굴림" in page.text
    assert "이 결과로 캐릭터 확정" in page.text
    assert "window.localGameEngine.createDraft(" in script.text
    assert "로컬 저장된 캐릭터 생성 초안 복원됨" in script.text


def test_correspondence_panel_displays_only_player_known_information_and_message_history():
    script = client.get("/static/app.js").text
    assert '26: ["known_information", "플레이어가 확인한 정보와 전달 가능한 정보"]' in script
    assert "messages: playerReadModel.messages || []" in script
    assert "본인에게 실제 발신·도착한 서신 이력" in script


def test_public_character_relationship_and_faction_codex_panels_use_safe_read_models():
    script = client.get("/static/app.js").text
    assert '6: ["character_codex", "정본 공개 인물 프로필"]' in script
    assert '10: ["relationships", "플레이어가 형성한 관계·은원 기록"]' in script
    assert '12: ["faction_codex", "정본 공개 세력 목록"]' in script
    assert "숨겨진 능력치·관계·일정은 표시하지 않습니다." in script
    assert "비공개 전력·자산·내부 정보는 표시하지 않습니다." in script


def test_combat_preparation_panel_uses_player_scoped_active_encounter_projection():
    script = client.get("/static/app.js").text
    assert '22: ["combat_preparation", "진행 중 전투·내 AP/HP/MP·활성 방어·확인된 상대 정보"]' in script
    assert "숨겨진 능력치·비밀 주사위는 노출하지 않습니다." in script


def test_combat_preparation_panel_uses_player_scoped_active_encounter_projection():
    script = client.get("/static/app.js").text
    assert '22: ["combat_preparation", "진행 중 전투·내 AP/HP/MP·활성 방어·확인된 상대 정보"]' in script
    assert "숨겨진 능력치·비밀 주사위는 노출하지 않습니다." in script


def test_world_status_panel_shows_only_public_world_context():
    script = client.get("/static/app.js").text
    assert "world_clock: playerReadModel.dashboard.world_clock" in script
    assert "player_location: playerReadModel.character_sheet.identity.location" in script
    assert "public_factions: playerReadModel.faction_codex || []" in script
    assert "public_npc_profiles: playerReadModel.character_codex || []" in script
    assert "NPC 비공개 이동과 세력 내부 동향은 노출하지 않습니다." in script

def test_player_death_ui_offers_end_or_latest_predeath_verified_rollback():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="player-death-controls"' in page.text
    assert 'id="player-death-end"' in page.text
    assert 'id="player-death-restore"' in page.text
    assert "window.localGameEngine.importSave(await file.text())" in script.text
    assert "세이브 파일의 형식·체크섬·정본 버전을 확인하고 있습니다" in script.text
    assert "이전 세이브 파일 가져오기" in page.text
    assert 'playerReadModel?.player_death?.is_dead' in script.text

def test_player_death_disables_world_progress_and_all_quest_action_controls():
    script = client.get("/static/app.js")
    assert "advanceWorldTimeButton.disabled = true" in script.text
    assert 'document.getElementById("quest-abandon-controls").hidden = true' in script.text

def test_combat_start_ui_accepts_multiple_opponent_ids():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'name="opponent_ids"' in page.text
    assert 'formId === "combat-start-form"' in script.text
    assert 'document.getElementById("combat-start-opponents").selectedOptions' in script.text
    assert 'payload.opponent_ids = opponentIds' in script.text


def test_inventory_panel_gifts_only_currently_owned_and_held_item_stacks():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="inventory-transfer-controls"' in page.text
    assert 'id="inventory-transfer-form"' in page.text
    assert 'id="inventory-transfer-item"' in page.text
    assert 'id="inventory-transfer-recipient"' in page.text
    assert 'inventoryTransferControls.hidden = index !== 5' in script.text
    assert 'item.owner_id === playerId' in script.text
    assert 'item.holder_id === playerId' in script.text
    assert 'runAction("transfer_item"' in script.text
    assert 'expected_world_tick: playerReadModel.dashboard.world_clock.tick' in script.text


def test_travel_panel_offers_direct_route_choices_without_fabricating_map_coordinates():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert 'id="player-travel-destination-list"' in page.text
    assert 'id="player-travel-destination"' in page.text
    assert "direct_travel_destinations" in script.text
    assert "populatePlayerTravelDestinationOptions" in script.text
    assert "로컬 정본 엔진이 경로와 소지 중량을 기준으로 이동 시간·위치를 계산합니다." in page.text
    assert 'submitPlayerTravel("travel_start"' in script.text
    assert "expected_world_tick: playerReadModel.dashboard.world_clock.tick" in script.text


def test_first_launch_can_restore_external_save_without_creating_a_new_character():
    from pathlib import Path

    static_root = Path(__file__).parents[1] / "app" / "static"
    page = (static_root / "index.html").read_text(encoding="utf-8")
    script = (static_root / "app.js").read_text(encoding="utf-8")

    assert 'id="campaign-save-import-controls"' in page
    assert 'id="campaign-save-import-file"' in page
    assert 'id="campaign-save-import-result"' in page
    assert 'campaignSaveImportFile.addEventListener("change"' in script
    assert "window.localGameEngine.importSave(await file.text())" in script
    assert "외부 세이브 파일에서 플레이 상태 복원됨" in script
    assert "세이브 파일의 형식·체크섬·정본 버전을 확인하고 있습니다..." in script


def test_context_illustrations_match_their_canonical_game_panels():
    script = client.get("/static/app.js").text
    assert '0: "Chinese wuxia webtoon game background art lively ancient village street wooden shops market illustration"' in script
    assert '2: "Chinese wuxia illustrated traditional medicine clinic apothecary interior' in script
    assert '3: "Chinese martial arts manual hand drawn illustrated sequence diagram' in script
    assert '6: "Chinese wuxia manhua lively ancient Chinese street' in script
    assert '11: "Chinese wuxia duel scene hand drawn manhua panel' in script
    assert '13: "ancient Chinese jianghu mission notice board public quest postings' in script
    assert '19: "Chinese wuxia mountain pass travel road 2D illustrated background' in script
    assert '23: "traditional Chinese blacksmith workshop sword forging manhua background' in script
    assert '25: "Chinese wuxia hidden mountain temple secret realm cave entrance' in script
    assert "const topic = imageTopics[index];" in script
    assert "if (!topic) return;" in script
    assert "const relevanceTerms=topic.toLowerCase()" in script
    assert "const contextScore=relevanceTerms.reduce" in script
    assert 'query+" illustrated Chinese wuxia scene background art"' in script
    assert 'query+" illustrated ancient Chinese village street comic background art"' not in script
    assert "wuxia-rpg-context-image-v8:" in script


def test_character_portrait_gender_matching_does_not_confuse_female_with_male():
    script = client.get("/static/app.js").text
    assert r"/여성|여자|여인|\b(?:female|woman|girl)\b/i.test(gender)" in script
    assert r"/남성|남자|남인|\b(?:male|man|boy)\b/i.test(gender)" in script
    assert r"/\b(?:woman|female|lady|swordswoman)\b|武女|女俠|女侠|仕女|美人/i.test(title)" in script
    assert r"/\b(?:man|male|gentleman|swordsman|warrior)\b|俠客|侠客|武者|劍客|剑客/i.test(title)" in script
    assert "wuxia-rpg-character-image-v6:" in script


def test_character_codex_keeps_collection_key_for_portrait_rendering():
    script = client.get("/static/app.js").text
    assert 'function renderReadablePanel(value, rootKey = "")' in script
    assert "playerDataContent.append(renderReadableValue(value, rootKey));" in script
    assert "const isCharacterCollection = /character_codex|public_npc_profiles|npc_codex|character_profiles/i.test(key);" in script
    assert "if (isCharacterCollection) void attachCharacterImage(art, item);" in script

def test_recovery_panel_selects_only_known_meditation_methods():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    worker = client.get("/static/engine-worker.js")
    assert 'id="player-recovery-method"' in page.text
    assert "populatePlayerRecoveryMeditationMethods" in script.text
    assert 'meditation_method_id: activity === "meditation" ? meditationMethodId : null' in script.text
    assert 'meditation_method_id=request.get("meditation_method_id")' in worker.text


def test_free_narrative_gm_is_available_on_the_primary_gameplay_dashboard():
    script = client.get("/static/app.js").text
    stylesheet = client.get("/static/styles.css").text
    assert 'bridge.id = "gm-ai-bridge"' in script
    assert 'bridge.className = "preview-card gm-ai-bridge"' in script
    assert 'aiPanel.className = "preview-card gm-ai-chat"' in script
    assert "renderGameDashboard();" in script
    assert 'const gmBridge = helpPanelLinks.querySelector("#gm-ai-bridge")' in script
    assert "if (gmBridge) playerDataContent.append(gmBridge)" in script
    assert "body.game-active #gm-ai-bridge" in stylesheet
    assert "body.game-active #gm-ai-bridge .gm-ai-chat textarea" in stylesheet


def test_immersive_gameplay_styles_keep_small_screen_layouts():
    stylesheet = client.get("/static/styles.css").text
    assert "body.game-active #player-data-content.game-dashboard" in stylesheet
    assert "@media(max-width:600px)" in stylesheet
    assert "body.game-active .game-summary-grid {grid-template-columns:repeat(2,minmax(0,1fr));}" in stylesheet
    assert "prefers-reduced-motion:reduce" in stylesheet


def test_gameplay_scene_uses_existing_wuxia_landscape_artwork():
    stylesheet = client.get("/static/styles.css").text
    artwork = client.get("/static/brand/wind-cloud-river-mountains.svg")
    assert artwork.status_code == 200
    assert 'url("/static/brand/wind-cloud-river-mountains.svg")' in stylesheet
    assert "background-size:cover" in stylesheet



def test_npc_dialogue_has_a_dedicated_reversible_screen_using_existing_gm_pipeline():
    script = client.get("/static/app.js").text
    stylesheet = client.get("/static/styles.css").text
    assert 'dialogueBackButton.className = "npc-dialogue-back"' in script
    assert 'dialogueTitle.textContent = "인물과 마주하다"' in script
    assert 'document.body.classList.add("npc-dialogue-mode")' in script
    assert 'document.body.classList.remove("npc-dialogue-mode")' in script
    assert 'body.game-active.npc-dialogue-mode #player-data-content > :not(#gm-ai-bridge)' in stylesheet
    assert 'body.game-active.npc-dialogue-mode #gm-ai-bridge .gm-ai-chat textarea' in stylesheet
    assert 'window.WuxiaGmAI.turn({' in script
    assert 'window.localGameEngine.runAction(command.action' in script



def test_all_approved_non_dashboard_panels_receive_distinct_immersive_presentations():
    script = client.get("/static/app.js").text
    stylesheet = client.get("/static/styles.css").text
    for index in range(1, 16):
        assert f'{index}: [' in script
    for index in range(16, 29):
        assert f'{index}: [' in script
    assert 'function applyPanelScene(index)' in script
    assert 'playerDataPanel.dataset.sceneIndex = String(index)' in script
    assert 'applyPanelScene(index);' in script
    assert 'applyPanelScene(16);' in script
    assert 'applyPanelScene(28);' in script
    assert 'body.game-active #player-data-panel.immersive-detail-panel' in stylesheet
    assert 'data-scene-index="11"' in stylesheet
    assert 'data-scene-index="18"' in stylesheet
    assert 'data-scene-index="22"' in stylesheet
    assert 'const sceneBody = target.querySelector(":scope > .panel-scene-content")' in script


def test_npc_dialogue_can_target_only_a_known_nearby_npc_without_changing_engine_rules():
    script = client.get("/static/app.js").text
    stylesheet = client.get("/static/styles.css").text
    assert "npcTargetSelect" not in script
    assert "player_input: playerInput" in script
    assert "NPC·아이템·무공·목적지는 이름과 의도만 자연스럽게 서술하세요." in script
    assert "resolveActionReferences" in script


def test_approved_panels_have_individual_read_model_layout_hooks():
    script = client.get("/static/app.js").text
    stylesheet = client.get("/static/styles.css").text
    assert 'playerDataContent.dataset.panelLayout = "panel-" + String(currentPanelIndex)' in script
    # The save archive (16) and help guide (28) use dedicated, non-read-model layouts.
    for index in list(range(1, 16)) + list(range(17, 28)):
        assert f'data-panel-layout="panel-{index}"' in stylesheet


def test_player_facing_entity_references_use_names_and_hide_internal_ids():
    page = client.get("/ui")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert '<select id="currency-gift-recipient" name="recipient_id"' in page.text
    assert '<select id="inventory-transfer-recipient" name="recipient_id"' in page.text
    assert '<select id="information-share-recipient" name="recipient_id"' in page.text
    assert '<select id="player-travel-destination" name="destination_location_id"' in page.text
    assert "NPC·아이템·무공·목적지는 이름과 의도만 자연스럽게 서술하세요." in script.text
    assert "resolveActionReferences" in script.text
    assert "npcTargetSelect" not in script.text
    assert "inventory: {" in script.text


def test_player_actions_never_require_manual_internal_entity_ids():
    page = client.get("/ui")
    assert page.status_code == 200
    import re
    visible_id_inputs = re.findall(
        r'<input(?=[^>]*name="[^"]*_id")(?=[^>]*type="(?!hidden)[^"]+")',
        page.text,
    )
    assert visible_id_inputs == []
    for control_id in (
        "combat-active-encounter",
        "combat-attack-target",
        "training-target",
        "training-technique",
        "quest-accept-id",
        "quest-complete-id",
        "quest-abandon-id",
        "quest-claim-id",
        "player-opportunity-id",
    ):
        assert f'id="{control_id}"' in page.text
    script = client.get("/static/app.js").text
    assert "populateCombatOptions" in script
    assert "populateTrainingOptions" in script
    assert "populateQuestAndOpportunityOptions" in script
    assert "input[name='encounter_id']" in script
